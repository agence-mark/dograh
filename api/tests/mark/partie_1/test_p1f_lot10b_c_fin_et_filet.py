"""[.mark] Tranche 10B-c : la fonction unique de la fin d'appel et du filet, pour un changement et pour une annulation demandée (X7, X14, X15, garde 7).

Ce qui part en caisse se décide à la fin de l'appel, ou au filet du rattrapage quand la fin n'a pas eu lieu : UNE fonction (``envoyer_la_commande_retenue`` pour une neuve
qui « remplace », ``regler_les_annulations_demandees`` pour une marque d'annulation), le même verrou et les mêmes essais que l'envoi et l'annulation existants.

Ex. Client « Ajoutez une regina. » / … / la cuisine a déjà fini la L12 (relue prête, réponse HubRise 313d « awaiting_collection ») : la neuve n'est pas envoyée, le restaurant
est alerté ; le modèle n'a rien dit de faux (« sans garantie »).

| N° | Test | Ce qu'il prouve |
|---|---|---|
| X7 | ``test_changement_et_filet_un_seul_envoi`` | filet puis fin d'appel (ou l'inverse) sur la même neuve, changée deux fois : un envoi, la dernière version |
| X14 | ``test_changement_rejoue_sans_double`` | caisse en panne : la neuve est rejouée par l'envoi, l'ancienne « à dire » aussi ; un geste chacune ; alerte au 5e essai, une fois |
| X15 | ``test_relecture_chez_la_caisse_a_la_fin`` | ancienne relue prête : l'annulation demandée part avec une alerte ; une neuve est annulée, rien envoyé, avec une alerte |
| garde 7 | ``test_annulation_demandee_ne_part_plus`` | une commande marquée que l'envoi veut reprendre : rien ne part ; réglée une fois, au filet, quand la fin n'a pas eu lieu |
| audit (panne) | ``test_remplacee_jamais_reprise_tant_que_la_neuve_tient`` | deux pannes (l'ancienne puis la neuve) : le rattrapage ne reprend que la neuve ; la neuve en échec, l'ancienne redevient envoyable |
"""

from __future__ import annotations

import uuid

import pytest

from api.services.actions_communes import conversation as CONV
from api.services.restauration.appel_et_memoire import memoire_de_l_appel as MEMOIRE
from api.services.restauration.caisse import envoi_a_la_fin as FIN
from api.services.restauration.caisse.prises.capacites import Relecture
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import (
    CASE_ANNULER,
    REGINA,
    changer,
    alertes_de_la_raison,
    ligne,
    lignes_de_l_appel,
    premiere_commande,
    retrouver,
    second_appel,
)
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")


def _alertes(monkeypatch) -> list[tuple[str, str]]:
    """Les messages de secours au restaurant (le mail de ``notifier``), recueillis."""
    from api.services.apres_appel import notification

    vues: list[tuple[str, str]] = []

    async def notifier(_organisation, sujet, texte, *, portee: str = "tous"):  # A-3 : le secours dit sa portée (décor)
        vues.append((sujet, texte))

    monkeypatch.setattr(notification, "notifier", notifier)
    return vues


async def _le_filet(e, termine: bool = True) -> None:
    """Le filet du rattrapage sur l'appel de l'essai, noté terminé sans fiche finale (serveur mort), ses lignes vieilles d'une heure. ``termine=False`` : une partie au
    clavier encore ouverte (à la voix, une heure après le dernier « oui », l'appel est fini même non noté : ``rattrapage.appel_fini``)."""
    from api.db.bases_clients.restauration_commun import maintenant
    from api.services.restauration.caisse import rattrapage
    from api.services.restauration.caisse.prises.prise import poser_prise_de_test

    await e.monde.c.execute("UPDATE mark.resto_commande SET maj_le = $2::timestamptz - interval '60 minutes', accord_donne_le = $2::timestamptz - interval '60 minutes', "
                            "annulation_demandee_le = $2::timestamptz - interval '60 minutes' WHERE appel_id = $1 OR annulation_demandee_par = $1",
                            str(e.ctx.run_id), await maintenant(e.monde.c))
    await e.monde.c.execute("INSERT INTO mark.resto_liaison (site_id, prise) VALUES ($1, 'test') ON CONFLICT (site_id) DO NOTHING", e.monde.a)

    async def etats_des_appels(cles: list[str], organization_id: int) -> dict:
        return {c: MEMOIRE.EtatDeLAppel(termine=termine, au_clavier=not termine) for c in cles if c == str(e.ctx.run_id)}

    async def secours(_organisation, sujet, texte):
        pass

    poser_prise_de_test(e.source.prise)
    try:
        await rattrapage.rattrapage_des_envois(bases=[(7, e.monde.base)], etats_des_appels=etats_des_appels, secours=secours)
    finally:
        poser_prise_de_test(None)


def _recues(e, numero: str) -> list[dict]:
    return [c for c in e.source.prise.recues if str(c["numero"]) == numero]


# --------------------------------------------------------------------------- X7


@pytest.mark.parametrize("ordre", ["filet_puis_fin", "fin_puis_filet"])
async def test_changement_et_filet_un_seul_envoi(essai_de, ordre):
    e1, ancienne, _ = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await changer(e2)
    await e2.tour("et une margherita mega aussi", ajouter=[{"article": "margherita", "quantite": 1, "variante": "Mega"}])  # la neuve, réécrite à sa place
    neuve = await lignes_de_l_appel(e2)
    assert len(neuve) == 1, neuve
    numero = str(neuve[0]["numero"])
    for geste in ordre.split("_puis_"):
        await (_le_filet(e2) if geste == "filet" else e2.finir_l_appel())
    recues = _recues(e2, numero)
    assert len(recues) == 1, recues
    assert len(recues[0]["lignes"]) == 3, recues[0]["lignes"]  # la dernière version : margherita, regina, margherita mega
    assert (await ligne(e2, ancienne))["statut"] == "annulee" and e2.source.prise.annulees == [ancienne]


# --------------------------------------------------------------------------- X14


async def test_changement_rejoue_sans_double(essai_de, monkeypatch):
    from api.services.restauration.caisse.annulation_caisse import dire_l_annulation
    from api.services.restauration.caisse.envoi_caisse import envoyer_la_commande

    alertes = _alertes(monkeypatch)
    e1, ancienne, court = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await changer(e2)
    prise = e2.source.prise
    prise.profil = "panne"
    await e2.finir_l_appel()
    numero = str((await lignes_de_l_appel(e2))[0]["numero"])
    assert _recues(e2, numero) == [] and (await ligne(e2, ancienne))["statut"] != "annulee"

    prise.profil = "tout_va_bien"
    essais_d_annulation = []

    async def annulation_en_panne(n, ref_fournisseur=None):
        essais_d_annulation.append(str(n))
        raise ConnectionError("caisse injoignable")

    prise.faire_annuler = annulation_en_panne
    await e2.monde.c.execute("INSERT INTO mark.resto_liaison (site_id, prise) VALUES ($1, 'test') ON CONFLICT (site_id) DO NOTHING", e2.monde.a)
    from api.services.restauration.caisse.prises.prise import poser_prise_de_test

    poser_prise_de_test(prise)
    from api.tests.mark.partie_1.porte_essai import ORGANISATION_D_ESSAI

    # Décor (A-3 suite, décision du 03/12 13 h 07) : un appel d'une organisation ; sans elle, l'alerte du restaurant n'a pas de destinataire et reste au journal
    try:
        for _ in range(2):  # la reprise de l'envoi, rejouée : un seul envoi, une seule annulation demandée
            await envoyer_la_commande(ORGANISATION_D_ESSAI, e2.monde.base, e2.monde.a, numero, connexion=e2.monde.c)
        assert len(_recues(e2, numero)) == 1 and essais_d_annulation == [ancienne], essais_d_annulation
        assert (await ligne(e2, ancienne))["statut"] == "annulee" and (await ligne(e2, ancienne))["annulation_a_dire_le"] is not None
        for _ in range(5):  # la reprise espacée de l'annulation à dire (K5) : alerte au 5e essai raté, une fois
            await dire_l_annulation(e2.monde.c, ORGANISATION_D_ESSAI, e2.monde.a, prise, ancienne)
    finally:
        poser_prise_de_test(None)
    assert len(essais_d_annulation) == 6
    perdues = [s for s, _ in alertes if court in s and "annul" in s.lower()]
    assert len(perdues) == 1, alertes


# --------------------------------------------------------------------------- X15


@pytest.mark.parametrize("cas", ["annulation_demandee", "changement"])
async def test_relecture_chez_la_caisse_a_la_fin(essai_de, monkeypatch, cas):
    alertes = _alertes(monkeypatch)
    e1, ancienne, court = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    prise = e2.source.prise

    async def relue_prete(numero, ref_fournisseur=None):  # 313d : HubRise « awaiting_collection »
        return Relecture("prete", ref_fournisseur or f"T-{str(numero)[:8]}", False)

    if cas == "changement":
        await changer(e2)
    else:
        await retrouver(e2)
        await e2.tour("j'annule ma commande", **{CASE_ANNULER: True})
        q = CONV.question_de(e2.p)
        await e2.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    prise.faire_relire = relue_prete
    envoyees = len(prise.recues)
    await e2.finir_l_appel()
    if cas == "changement":
        neuve = (await lignes_de_l_appel(e2))[0]
        assert neuve["statut"] == "annulee" and len(prise.recues) == envoyees, neuve  # rien envoyé
        assert (await ligne(e2, ancienne))["statut"] != "annulee" and prise.annulees == []
        raison = FIN.RAISON_PRETE_CHANGEE
    else:
        assert prise.annulees == [ancienne] and (await ligne(e2, ancienne))["statut"] == "annulee"  # l'annulation part quand même (contrat § 3)
        raison = FIN.RAISON_PRETE_ANNULEE
    assert alertes_de_la_raison(alertes, raison, court), alertes


# --------------------------------------------------------------------------- garde 7


async def test_annulation_demandee_ne_part_plus(essai_de, monkeypatch):
    from api.services.restauration.caisse.envoi_caisse import envoyer_la_commande

    e1, ancienne, _ = await premiere_commande(essai_de, envoyer=False)
    e1.source.prise.profil = "panne"
    await e1.finir_l_appel()  # l'envoi a raté : l'ancienne est à reprendre
    assert (await ligne(e1, ancienne))["statut"] == "envoyee"
    e2 = await second_appel(e1)
    e2.source.prise.profil = "tout_va_bien"
    await retrouver(e2)
    await e2.tour("j'annule ma commande", **{CASE_ANNULER: True})
    q = CONV.question_de(e2.p)
    await e2.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    assert (await ligne(e2, ancienne))["annulation_demandee_par"] == str(e2.ctx.run_id)

    await envoyer_la_commande(None, e2.monde.base, e2.monde.a, ancienne, connexion=e2.monde.c)  # la reprise de l'envoi : marquée, elle ne part plus
    assert _recues(e2, ancienne) == []

    await _le_filet(e2, termine=False)  # l'appel n'est pas fini : rien n'est réglé
    assert (await ligne(e2, ancienne))["statut"] == "envoyee"
    for _ in range(2):  # fini sans sa fin (serveur mort) : le filet la règle, une fois
        await _le_filet(e2)
    assert (await ligne(e2, ancienne))["statut"] == "annulee"
    assert e2.source.prise.annulees == [ancienne] and _recues(e2, ancienne) == []


# --------------------------------------------------------------------------- audit 10b-c, risque « l'ancienne repart avant la neuve après une panne »


async def test_remplacee_jamais_reprise_tant_que_la_neuve_tient(essai_de):
    """Ex. L12 partie sans réponse (caisse en panne) ; le client rappelle, ajoute une regina ; la neuve tombe aussi en panne / avant : au rattrapage, L12 repart d'abord
    (l'ancien ticket, puis le nouveau marqué, puis l'annulation) / après : seule la neuve est reprise ; si elle tombe en échec, L12 redevient envoyable."""
    from api.db.bases_clients import restauration_liaison as LIAISON
    from api.db.bases_clients.restauration_commun import maintenant
    from api.services.restauration.caisse.envoi_caisse import envoyer_la_commande

    e1, ancienne, _ = await premiere_commande(essai_de, envoyer=False)
    e1.source.prise.profil = "panne"
    await e1.finir_l_appel()
    assert (await ligne(e1, ancienne))["statut"] == "envoyee"
    e2 = await second_appel(e1)
    await changer(e2)
    await e2.finir_l_appel()  # la caisse est toujours en panne : la neuve est à reprendre
    neuve = str((await lignes_de_l_appel(e2))[0]["numero"])
    assert (await ligne(e2, neuve))["statut"] == "envoyee" and (await ligne(e2, ancienne))["statut"] == "envoyee"

    c, site = e2.monde.c, e2.monde.a
    await c.execute("UPDATE mark.resto_commande SET maj_le = $2::timestamptz - interval '60 minutes', accord_donne_le = $2::timestamptz - interval '60 minutes', "
                    "annulation_demandee_le = $2::timestamptz - interval '60 minutes', dernier_essai_le = $2::timestamptz - interval '60 minutes' WHERE site_id = $1", site, await maintenant(c))
    a_reprendre = await LIAISON.commandes_a_reprendre(c, site)
    assert neuve in a_reprendre and ancienne not in a_reprendre, a_reprendre
    e2.source.prise.profil = "tout_va_bien"
    await envoyer_la_commande(None, e2.monde.base, site, ancienne, connexion=c)  # l'envoi lui-même la saute aussi
    assert _recues(e2, ancienne) == []

    await c.execute("UPDATE mark.resto_commande SET statut = 'echec' WHERE numero = $1", uuid.UUID(neuve))
    assert ancienne in await LIAISON.commandes_a_reprendre(c, site)  # la neuve ne tient plus : l'ancienne n'est jamais perdue
