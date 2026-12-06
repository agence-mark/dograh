"""[.mark] T38 : une annulation retenue par une panne de la base du client est retentée, en silence, à chaque nouvelle parole de la personne, tant que l'appel dure.

Client « Oui, annulez. » (la base tombe) / Agent « C'est annulé. » / Client « Vous fermez à quelle heure ? » (la base revient : la ligne passe à annulée à ce tour) /
Agent « À vingt-deux heures. ». Rien ne part en cuisine, même si le serveur meurt ensuite. Aucun fait neuf au modèle : il a déjà reçu ``commande_annulee`` au « oui ».

| N° | Ce qu'il prouve |
|---|---|
| R1 | le crochet ``a_chaque_tour`` existe au moteur, la restauration le déclare, il se résout en une fonction asynchrone |
| R2 | joué une fois à une parole nouvelle (l'appel, la fiche) ; ni à la relance après un outil, ni à une requête spéculative |
| R2b | un agent sans condition d'étape ni case qui porte un outil de commande reçoit les processeurs ; la commande éteinte, il reste sans processeur |
| R3 | rien n'attend : aucune connexion, aucune tâche |
| R4 | panne au « oui » : le fait ``commande_annulee``, le numéro gardé à refaire |
| R5 | base revenue, tour sans fiche : ligne ``annulee``, clé retirée ; fin d'appel et filet : rien en caisse, aucune alerte |
| R6 | base qui pend : la requête n'attend pas, la tâche est coupée au délai, la clé est gardée, la connexion est rouverte au tour d'après |
| R7 | deux tours rapprochés : une tâche ; après la réussite, un tour de plus ne fait aucune requête |
| R8 | une action tient le verrou : la retente saute son tour sans requête, et reprend au suivant |
| R9 | la ligne n'est plus ``retenue`` (partie) : rien ne change, rien en caisse |
| R10 | la fin de l'appel coupe la retente avant l'envoi en caisse ; ensuite le crochet ne démarre rien |
| R11 | au-delà du plafond, plus de tentative et une seule ligne au journal |
| R12 | voisin : le « oui » redit avant la réussite arrête la retente, la ligne est rouverte, une commande part |
| R13 | passation : le collègue (un autre cerveau, le même moteur) rattrape aussi |
| R14 | un agent par défaut sans outil de commande (outils inconnus, ou un autre outil) garde le circuit de la base, sans toucher son réglage |
| R15 | les outils de l'agent sont lus une fois (``outils_de_l_agent``), jamais à chaque requête |
| R16 | lecture des outils en panne ou trop longue : rien, journalisé sans donnée, l'appel continue (aucun processeur pour ce motif) |
| R17 | une erreur imprévue de la retente est récupérée et journalisée (son type seul), jamais « Task exception was never retrieved » |
"""

from __future__ import annotations

import asyncio
import inspect
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

from loguru import logger

from api.db.bases_clients import restauration_liaison as liaison_db
from api.services.actions_communes import conversation as CONV
from api.services.commande.moteur import changement as CH
from api.services.modules import crochets
from api.services.modules.registre import PAR_CODE
from api.services.restauration.appel_et_memoire import memoire_de_l_appel as MEMOIRE
from api.tests.mark.partie_1 import aides_de_la_commande as AC


async def _lignes(e) -> list[tuple[str, str]]:
    return [(r["numero"], r["statut"]) for r in await e.monde.c.fetch("SELECT numero::text AS numero, statut FROM mark.resto_commande WHERE appel_id = $1", str(e.ctx.run_id))]


async def _enregistree(essai_de):
    e, _ = await AC.jusqu_a_la_confirmation(essai_de)
    return e, str(e.p["enregistree"]["numero"])


async def _en_panne(*_args, **_kwargs):
    raise ConnectionError("base indisponible")


async def _oui_pendant_la_panne(e, monkeypatch) -> dict:
    """« Annulez ma commande. » / « Oui. » pendant que la base lève à la première écriture (la marque « accord retiré ») ; la base revient ensuite."""
    await e.tour("annulez ma commande", annuler_une_commande_enregistree=True)
    q = CONV.question_de(e.p)
    original = liaison_db.marquer_l_accord_retire
    monkeypatch.setattr(liaison_db, "marquer_l_accord_retire", _en_panne)
    try:
        return await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    finally:
        monkeypatch.setattr(liaison_db, "marquer_l_accord_retire", original)


def _compter_les_marques(monkeypatch, comportement=None) -> list:
    """Chaque marque « accord retiré » demandée à la base (la première écriture de l'annulation) ; ``comportement`` : ce que fait la base à la place (panne, attente)."""
    vues: list = []
    original = liaison_db.marquer_l_accord_retire

    async def marque(*args, **kwargs):
        vues.append(args)
        return await (comportement or original)(*args, **kwargs)

    monkeypatch.setattr(liaison_db, "marquer_l_accord_retire", marque)
    return vues


async def _le_filet(e, alertes: list) -> None:
    """Le filet du rattrapage joué sur l'appel de l'essai, noté terminé sans fiche finale (le serveur mort), sa ligne vieille d'une heure ; les alertes au restaurant sont recueillies."""
    from api.db.bases_clients.restauration_commun import maintenant
    from api.services.restauration.caisse import rattrapage
    from api.services.restauration.caisse.prises.prise import poser_prise_de_test

    await e.monde.c.execute("UPDATE mark.resto_commande SET maj_le = $2::timestamptz - interval '60 minutes' WHERE appel_id = $1", str(e.ctx.run_id), await maintenant(e.monde.c))
    await e.monde.c.execute("INSERT INTO mark.resto_liaison (site_id, prise) VALUES ($1, 'test') ON CONFLICT (site_id) DO NOTHING", e.monde.a)

    async def etats_des_appels(cles: list[str], organization_id: int) -> dict:
        return {c: MEMOIRE.EtatDeLAppel(termine=True, au_clavier=False) for c in cles if c == str(e.ctx.run_id)}

    async def secours(_organisation, sujet, texte):
        alertes.append((sujet, texte))

    poser_prise_de_test(e.source.prise)
    try:
        await rattrapage.rattrapage_des_envois(bases=[(7, e.monde.base)], etats_des_appels=etats_des_appels, secours=secours)
    finally:
        poser_prise_de_test(None)


def test_r1_la_restauration_declare_a_chaque_tour():
    assert "a_chaque_tour" in crochets.CROCHETS, crochets.CROCHETS
    chemin = PAR_CODE["restauration"].a_chaque_tour
    assert chemin and inspect.iscoroutinefunction(crochets.resoudre(chemin)), chemin
    assert [m.code for m, _ in crochets.crochets_resolus("a_chaque_tour", {})] == ["restauration"]


def _neutraliser_les_passages(monkeypatch) -> None:
    from api.services.pipecat import avant_la_requete as AV
    from api.services.workflow import decideur_de_fin_de_tour as DECIDEUR
    from api.services.workflow import passage_sur_la_fiche as PASSAGE

    for cible, nom in ((PASSAGE, "avant_la_requete"), (PASSAGE, "fiche_deja_vraie_avant_la_requete"), (PASSAGE, "sinon_avant_la_requete"), (DECIDEUR, "arbitre_avant_la_requete")):
        monkeypatch.setattr(cible, nom, AsyncMock(return_value=False))

    async def forme(_moteur, _llm, trame):
        return trame

    monkeypatch.setattr(AV, "preparer_la_forme", forme)


async def test_r2_joue_a_la_parole_nouvelle_seulement(monkeypatch):
    from pipecat.frames.frames import LLMContextFrame
    from pipecat.processors.aggregators.llm_context import LLMContext

    from api.services.pipecat import avant_la_requete as AV
    from api.services.restauration import crochets as CROCHETS_DE_LA_RESTAURATION

    vus: list = []

    async def espion(tour):
        vus.append((tour.run_id, tour.fiche))

    monkeypatch.setattr(CROCHETS_DE_LA_RESTAURATION, "a_chaque_tour", espion, raising=False)
    _neutraliser_les_passages(monkeypatch)
    fiche: dict = {}
    moteur = SimpleNamespace(_workflow_run_id=4242, _gathered_context=fiche)
    parole = [{"role": "user", "content": "vous fermez à quelle heure ?"}]
    await AV.preparer_la_requete(moteur, object(), LLMContextFrame(context=LLMContext(messages=list(parole))))
    assert len(vus) == 1 and vus[0][0] == 4242 and vus[0][1] is fiche, vus
    apres_l_outil = [*parole, {"role": "assistant", "tool_calls": [{"id": "t1", "type": "function", "function": {"name": "fiche", "arguments": "{}"}}]},
                     {"role": "tool", "tool_call_id": "t1", "content": "{}"}]
    await AV.preparer_la_requete(moteur, object(), LLMContextFrame(context=LLMContext(messages=apres_l_outil)))
    await AV.preparer_la_requete(moteur, object(), LLMContextFrame(context=LLMContext(messages=list(parole)), speculation=True))
    assert len(vus) == 1, vus  # la relance après un outil et la requête spéculative ne le jouent pas


def _outil(connecteur: str):
    return SimpleNamespace(category="integration", definition={"config": {"connecteur": connecteur}})


class _Agent:
    def __init__(self, reglages, uuids=()):
        self.reglages, self.llm, self.visit_id = reglages, object(), "commande"
        self.workflow = SimpleNamespace(nodes={"n1": SimpleNamespace(tool_uuids=list(uuids))})


class _Moteur:
    def __init__(self):
        self.reglages_appel: dict = {}


def test_r2b_agent_qui_porte_un_outil_de_commande_a_le_crochet():
    from api.services.pipecat.avant_la_requete import autour_du_cerveau

    avant, apres = autour_du_cerveau(_Moteur(), _Agent({}), [_outil("commande")])  # un agent de commande, aucune étape qui réclame le code, aucune case
    assert avant is not None and apres is not None  # R3 prouve qu'il n'ouvre aucune connexion quand rien n'attend
    assert autour_du_cerveau(_Moteur(), _Agent({"commande_sur_catalogue": False}), [_outil("commande")]) == (None, None)  # la commande éteinte : le circuit de la base


def test_r14_agent_par_defaut_sans_outil_de_commande_circuit_de_la_base():
    from api.services.pipecat.avant_la_requete import autour_du_cerveau

    assert autour_du_cerveau(_Moteur(), _Agent({})) == (None, None)  # outils inconnus
    assert autour_du_cerveau(_Moteur(), _Agent({}), []) == (None, None)
    assert autour_du_cerveau(_Moteur(), _Agent({}), [_outil("un_autre_connecteur")]) == (None, None)


async def test_r15_outils_lus_une_fois_jamais_a_chaque_requete(monkeypatch):
    from pipecat.frames.frames import LLMContextFrame
    from pipecat.processors.aggregators.llm_context import LLMContext

    from api.services.pipecat import avant_la_requete as AV

    lus: list = []

    async def lire_outils(uuids, organisation):
        lus.append((tuple(uuids), organisation))
        return [_outil("commande")]

    async def organisation():
        return 7

    moteur = SimpleNamespace(reglages_appel={}, lire_outils=lire_outils, _get_organization_id=organisation, _workflow_run_id=4243, _gathered_context={})
    agent = _Agent({}, ("u2", "u1", "u2"))
    outils = await AV.outils_de_l_agent(moteur, agent)
    assert lus == [(("u1", "u2"), 7)] and len(outils) == 1, lus
    assert AV.autour_du_cerveau(moteur, agent, outils) != (None, None)
    _neutraliser_les_passages(monkeypatch)
    for parole in ("bonjour", "une regina", "merci"):
        await AV.preparer_la_requete(moteur, agent.llm, LLMContextFrame(context=LLMContext(messages=[{"role": "user", "content": parole}])))
    assert len(lus) == 1, lus
    assert await AV.outils_de_l_agent(moteur, _Agent({})) == [] and len(lus) == 1, "aucun outil sur les étapes : aucune lecture"


async def test_r16_lecture_des_outils_en_panne_rien_l_appel_continue(monkeypatch):
    from api.services.pipecat import avant_la_requete as AV

    async def organisation():
        return 7

    async def en_panne(uuids, organisation):
        raise ConnectionError("base indisponible")

    async def pend(uuids, organisation):
        await asyncio.sleep(30)

    monkeypatch.setattr(AV, "DELAI_DE_LECTURE_DES_OUTILS_S", 0.2)
    journal: list = []
    sortie = logger.add(lambda m: journal.append(m.record["message"]), level="WARNING")
    try:
        for lire in (en_panne, pend):
            moteur = SimpleNamespace(reglages_appel={}, lire_outils=lire, _get_organization_id=organisation)
            debut = time.monotonic()
            outils = await AV.outils_de_l_agent(moteur, _Agent({}, ("u1",)))
            assert outils is None and time.monotonic() - debut < 1.0, (outils, time.monotonic() - debut)
            assert AV.autour_du_cerveau(moteur, _Agent({}, ("u1",)), outils) == (None, None)
    finally:
        logger.remove(sortie)
    assert len([m for m in journal if "tools" in m]) == 2 and "u1" not in " ".join(journal), journal


async def test_r17_erreur_imprevue_de_la_retente_recuperee(essai_de, monkeypatch):
    from api.services.restauration import crochets as CROCHETS_DE_LA_RESTAURATION

    e, numero = await _enregistree(essai_de)
    await _oui_pendant_la_panne(e, monkeypatch)
    appel = AC.appel_de_l_essai(e)

    async def imprevue(*_args, **_kwargs):
        raise KeyError(numero)

    monkeypatch.setattr(CROCHETS_DE_LA_RESTAURATION, "refaire_l_annulation", imprevue)
    journal: list = []
    sortie = logger.add(lambda m: journal.append(m.record["message"]), level="ERROR")
    try:
        await AC.tour_de_parole(e)
        await asyncio.sleep(0)  # le rappel de fin de la tâche passe
    finally:
        logger.remove(sortie)
    assert appel.retente.done() and isinstance(appel.retente.exception(), KeyError)
    assert any("KeyError" in m for m in journal) and numero not in " ".join(journal), journal


async def test_r3_rien_n_attend_aucune_requete(essai_de):
    e, _ = await _enregistree(essai_de)
    appel = AC.appel_de_l_essai(e)
    await AC.tour_de_parole(e)
    assert appel.ouvertures == 0 and appel.retente is None and appel.retentes == 0, (appel.ouvertures, appel.retente, appel.retentes)


async def test_r4_panne_au_oui_pose_la_cle(essai_de, monkeypatch):
    e, numero = await _enregistree(essai_de)
    numero_court = e.p["enregistree"]["numero_court"]
    r = await _oui_pendant_la_panne(e, monkeypatch)
    assert any((x.get("faits") or {}).get("commande_annulee") == numero_court for x in r["resultats"]), r["resultats"]
    assert e.p.get(CH.CLE_ANNULATION_A_REFAIRE) == numero, e.p.get(CH.CLE_ANNULATION_A_REFAIRE)


async def test_r5_tour_sans_fiche_rattrape(essai_de, monkeypatch):
    e, numero = await _enregistree(essai_de)
    await _oui_pendant_la_panne(e, monkeypatch)
    assert await _lignes(e) == [(numero, "retenue")], await _lignes(e)
    await AC.tour_de_parole(e)  # « Vous fermez à quelle heure ? » : la base est revenue
    assert await _lignes(e) == [(numero, "annulee")], await _lignes(e)
    assert CH.CLE_ANNULATION_A_REFAIRE not in e.p, e.p.get(CH.CLE_ANNULATION_A_REFAIRE)
    await e.finir_l_appel()
    alertes: list = []
    await _le_filet(e, alertes)  # le filet repasse quand même (serveur mort après la fin) : la ligne n'est plus retenue
    assert e.source.prise.recues == [] and alertes == [] and await _lignes(e) == [(numero, "annulee")], (e.source.prise.recues, alertes, await _lignes(e))


async def test_r6_base_qui_pend_tour_non_retarde(essai_de, monkeypatch):
    e, numero = await _enregistree(essai_de)
    await _oui_pendant_la_panne(e, monkeypatch)
    appel = AC.appel_de_l_essai(e)

    async def pend(*_args, **_kwargs):
        await asyncio.sleep(30)

    original = liaison_db.marquer_l_accord_retire
    monkeypatch.setattr(liaison_db, "marquer_l_accord_retire", pend)
    debut = time.monotonic()
    await AC.tour_de_parole(e, attendre=False)
    assert time.monotonic() - debut < 0.3, time.monotonic() - debut  # la requête au modèle part sans attendre la retente
    tache = appel.retente
    assert tache is not None and not tache.done()
    await asyncio.wait({tache}, timeout=5.0)
    duree = time.monotonic() - debut
    assert tache.done() and 0.8 < duree < 2.5, (tache.done(), duree)  # coupée au délai (1 s)
    assert e.p.get(CH.CLE_ANNULATION_A_REFAIRE) == numero and await _lignes(e) == [(numero, "retenue")], (e.p.get(CH.CLE_ANNULATION_A_REFAIRE), await _lignes(e))
    assert appel.connexion.is_closed(), "la connexion coupée en vol est abandonnée"
    monkeypatch.setattr(liaison_db, "marquer_l_accord_retire", original)
    await AC.tour_de_parole(e)  # la base répond de nouveau
    assert appel.reouvertures == 1 and await _lignes(e) == [(numero, "annulee")], (appel.reouvertures, await _lignes(e))


async def test_r7_une_tache_rien_de_double(essai_de, monkeypatch):
    e, numero = await _enregistree(essai_de)
    await _oui_pendant_la_panne(e, monkeypatch)
    appel = AC.appel_de_l_essai(e)
    marques = _compter_les_marques(monkeypatch)
    await AC.tour_de_parole(e, "vous fermez à quelle heure ?", attendre=False)
    premiere = appel.retente
    await AC.tour_de_parole(e, "et le dimanche ?", attendre=False)  # le tour suivant arrive avant la fin de la première tentative
    assert appel.retente is premiere, "une seule tâche à la fois"
    await asyncio.wait({premiere}, timeout=5.0)
    assert len(marques) == 1 and await _lignes(e) == [(numero, "annulee")], (marques, await _lignes(e))
    await AC.tour_de_parole(e, "merci")
    assert len(marques) == 1 and appel.ouvertures == 1 and appel.retentes == 1, (marques, appel.ouvertures, appel.retentes)


async def test_r8_saute_son_tour_pendant_l_action(essai_de, monkeypatch):
    e, numero = await _enregistree(essai_de)
    await _oui_pendant_la_panne(e, monkeypatch)
    appel = AC.appel_de_l_essai(e)
    marques = _compter_les_marques(monkeypatch)
    async with appel.verrou:  # une fiche est en cours : elle tient le verrou de l'appel
        debut = time.monotonic()
        await AC.tour_de_parole(e)
        assert time.monotonic() - debut < 0.3, time.monotonic() - debut  # rien n'attend le verrou
    assert marques == [] and appel.ouvertures == 0 and e.p.get(CH.CLE_ANNULATION_A_REFAIRE) == numero, (marques, appel.ouvertures)
    await AC.tour_de_parole(e)
    assert len(marques) == 1 and await _lignes(e) == [(numero, "annulee")], (marques, await _lignes(e))


async def test_r9_ligne_partie_jamais_annulee(essai_de, monkeypatch):
    e, numero = await _enregistree(essai_de)
    await _oui_pendant_la_panne(e, monkeypatch)
    await e.monde.c.execute("UPDATE mark.resto_commande SET statut = 'nouvelle', dernier_essai_le = now() WHERE appel_id = $1", str(e.ctx.run_id))  # la ligne est partie entre-temps décor (clôture lot 1) : l'horloge que le statut exige (063)
    await AC.tour_de_parole(e)
    assert await _lignes(e) == [(numero, "nouvelle")] and e.source.prise.recues == [] and e.source.prise.annulees == [], (await _lignes(e), e.source.prise.annulees)
    assert CH.CLE_ANNULATION_A_REFAIRE not in e.p, "le refus de la base finit la tentative"


async def test_r10_fin_de_l_appel_coupe_la_retente(essai_de, monkeypatch):
    from api.services.restauration import crochets as CROCHETS_DE_LA_RESTAURATION

    e, numero = await _enregistree(essai_de)
    await _oui_pendant_la_panne(e, monkeypatch)
    appel = AC.appel_de_l_essai(e)

    async def pend(*_args, **_kwargs):
        await asyncio.sleep(30)

    monkeypatch.setattr(liaison_db, "marquer_l_accord_retire", pend)
    await AC.tour_de_parole(e, attendre=False)
    tache = appel.retente
    await asyncio.sleep(0.05)
    assert not tache.done()
    envoi_vu: list = []
    original = CROCHETS_DE_LA_RESTAURATION.envoyer_la_commande_de_l_appel

    async def envoi(*args, **kwargs):
        envoi_vu.append(tache.done())
        return await original(*args, **kwargs)

    monkeypatch.setattr(CROCHETS_DE_LA_RESTAURATION, "envoyer_la_commande_de_l_appel", envoi)
    debut = time.monotonic()
    await e.finir_l_appel()
    assert envoi_vu == [True] and tache.cancelled() and time.monotonic() - debut < 0.9, (envoi_vu, tache, time.monotonic() - debut)  # coupée avant l'envoi, sans attendre son délai
    assert MEMOIRE.appel_ouvert(e.ctx.run_id) is None and e.source.prise.recues == [], e.source.prise.recues
    await crochets.a_chaque_tour(crochets.TourDeParole(e.ctx.run_id, e.fiche_de_l_appel))  # une parole après la fin (rien ne la suit en vrai)
    assert MEMOIRE.appel_ouvert(e.ctx.run_id) is None and appel.retente is tache, "plus rien ne démarre"


async def test_r11_plafond_de_tentatives(essai_de, monkeypatch):
    from api.services.restauration import crochets as CROCHETS_DE_LA_RESTAURATION

    e, numero = await _enregistree(essai_de)
    await _oui_pendant_la_panne(e, monkeypatch)
    marques = _compter_les_marques(monkeypatch, _en_panne)
    journal: list = []
    sortie = logger.add(lambda m: journal.append(m.record["message"]), level="WARNING")
    try:
        for _ in range(CROCHETS_DE_LA_RESTAURATION.RETENTES_PAR_APPEL + 3):
            await AC.tour_de_parole(e)
    finally:
        logger.remove(sortie)
    assert len(marques) == CROCHETS_DE_LA_RESTAURATION.RETENTES_PAR_APPEL == 10, len(marques)
    assert len([m for m in journal if "no more retries" in m]) == 1, journal
    assert e.p.get(CH.CLE_ANNULATION_A_REFAIRE) == numero and numero not in " ".join(journal), "la clé reste pour la fin de l'appel ; le journal ne porte aucun numéro"


async def test_r12_nouveau_oui_arrete_la_retente(essai_de, monkeypatch):
    """« Annulez. » / « Oui. » (la base tombe) / « Finalement, une regina. » ... « Oui. » : la ligne est rouverte sous le même numéro avant toute retente ; la retente ne l'annule
    pas, la clé est retirée sans requête, une commande part à la fin."""
    e, numero = await _enregistree(essai_de)
    await _oui_pendant_la_panne(e, monkeypatch)
    await AC.premier_article(e, "regina")
    await AC.refuser_la_proposition(e)
    await AC.jusqu_a_l_enregistrement(e, prenom="Léa", telephone="0612345678")
    marques = _compter_les_marques(monkeypatch)
    await AC.tour_de_parole(e)
    assert marques == [] and CH.CLE_ANNULATION_A_REFAIRE not in e.p and await _lignes(e) == [(numero, "retenue")], (marques, await _lignes(e))
    await e.finir_l_appel()
    assert len(e.source.prise.recues) == 1 and [s for _, s in await _lignes(e)] == ["acceptee"], (e.source.prise.recues, await _lignes(e))


async def test_r13_le_collegue_rattrape(essai_de, monkeypatch):
    """Passation après le « oui » : l'agent collègue a son cerveau, le moteur et la fiche sont ceux de l'appel ; sa première parole rattrape l'annulation."""
    e, numero = await _enregistree(essai_de)
    await _oui_pendant_la_panne(e, monkeypatch)
    await AC.tour_de_parole(e, "je voudrais réserver une table", llm=object())
    assert await _lignes(e) == [(numero, "annulee")], await _lignes(e)
