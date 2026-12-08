"""[.mark] Une seule voix, lot D : la barrière remplace le chiffre faux (R1, K11), le numéro, la panne, le choix dû (R4, K12) (U4, U8, U11, U12, U13, T4).

Rouges sur ``ac84bf7f5`` (lot 0) : un chiffre faux fait relancer Gemma (motif ``CHIFFRE``) au lieu d'être remplacé ; le filtre d'annonce non fondée
et l'effacement du prénom sont en place ; un choix dû que la question ne nomme pas passe ; ``outils_dits`` n'existe pas.
Chaque test cite la case de ``tables-d-etats.md`` qu'il prouve.
"""

from __future__ import annotations

import logging
from pathlib import Path

from api.services.actions_communes import conversation as CONV
from api.services.actions_communes import parole as PAROLE
from api.services.commande.etat_pour_le_modele import CLE_CONNU
from api.services.mots_dits import montant_en_lettres, numero_en_lettres
from api.services.workflow import parole_de_la_fiche as PF
from api.tests.mark.partie_1 import combinaisons as C

SERVICES = Path(__file__).resolve().parents[3] / "services"


async def _partie(monkeypatch, faire_monde, avant: list[str], dernier: list[str]):
    """``avant`` joué avec la voix de l'essai, ``dernier`` sans : le test donne lui-même la phrase de Gemma à la barrière."""
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    for nom, pas in (("D-avant", avant), ("D-dernier", dernier)):
        monkeypatch.setitem(C.RECETTES, nom, pas)
        monkeypatch.setitem(C.ATTEINT, nom, lambda p: True)
    if avant:
        assert await partie.recette("D-avant"), "recette non atteinte"
    partie.e.voix = False
    assert await partie.recette("D-dernier"), "dernier pas non joué"
    return partie


def _decider(partie, phrase: str, retour=None, **cases):
    """Le tour réel : si la question vient de naître, le premier passage la donne à Gemma (``question_nouvelle``) et Gemma redit sa phrase ; c'est ce second jet qui est jugé."""
    retour = retour or partie.e.retours[-1]
    d = PF.decider_apres_la_fiche(partie.e.fiche_de_l_appel, retour, {"a_dire": phrase, **cases})
    if d.mode == PAROLE.SECOND_PASSAGE and d.motif == "question_nouvelle":
        d = PF.decider_apres_la_fiche(partie.e.fiche_de_l_appel, retour, {"a_dire": phrase, **cases})
    return d


def _second_jet(partie, phrase: str):
    """Le tour réel d'un retour qui porte un fait à dire (fait bloquant) : le premier passage rend la main à Gemma (``decider_apres_la_fiche``), puis sa phrase est jugée par le vérificateur de la fiche
    (``VerificateurDeLaFiche.controler``) : dite telle quelle ou remise juste (aucune retenue), sinon retenue (second passage)."""
    from types import SimpleNamespace

    from api.services.workflow.verite_des_actions import Retenue  # noqa: F401

    premier = PF.decider_apres_la_fiche(partie.e.fiche_de_l_appel, partie.e.retours[-1], {})
    assert premier.mode == PAROLE.SECOND_PASSAGE, premier
    r = PF.VerificateurDeLaFiche(SimpleNamespace(_gathered_context=partie.e.fiche_de_l_appel)).controler(phrase)
    if r is None:
        return PAROLE.Decision(PAROLE.A_DIRE_SEUL, a_dire=phrase, motif="dite")
    if r.raison in (PAROLE.SUFFIXE, PAROLE.CHIFFRE_CORRIGE) and r.a_dire:
        return PAROLE.Decision(PAROLE.A_DIRE_SEUL, a_dire=r.a_dire, motif=r.raison)
    return PAROLE.Decision(PAROLE.SECOND_PASSAGE, motif=r.raison)


def _prix_unitaires(x):
    if isinstance(x, dict):
        for k, v in x.items():
            if k == "prix_unitaire" and isinstance(v, int):
                yield v
            else:
                yield from _prix_unitaires(v)
    elif isinstance(x, list):
        for v in x:
            yield from _prix_unitaires(v)


RELECTURE = (["mode:emporter", "margherita", "G24", "regina"], ["fin"])


# --------------------------------------------------------------------------- U4 : le chiffre faux remplacé, en un passage, sans rien ajouter (R1, K11)
# Cases : C-A_RELIRE × phrase de Gemma (total faux, total juste, deux prix justes) ; C-ENREGISTREE × confirmation (heure juste, heure fausse).

async def test_u4_total_faux_remplace_reste_mot_pour_mot(monkeypatch, faire_monde):
    partie = await _partie(monkeypatch, faire_monde, *RELECTURE)
    total = montant_en_lettres(partie.e.p["relecture"]["total"]) if partie.e.p.get("relecture") else None
    assert total, partie.e.p.get("relecture")
    faux = "quarante-deux euros"
    phrase = f"Une margherita et une regina, ça fait {faux}, c'est bon pour vous ?"
    d = _decider(partie, phrase)
    assert d.mode == PAROLE.A_DIRE_SEUL, d  # une seule requête : jamais de relance pour un chiffre (R1)
    assert d.a_dire == phrase.replace(faux, total), d


async def test_u4_total_juste_et_deux_prix_justes_intacts(monkeypatch, faire_monde):
    partie = await _partie(monkeypatch, faire_monde, *RELECTURE)
    rel = partie.e.p["relecture"]
    total = montant_en_lettres(rel["total"])
    margherita = 1090  # le prix de la margherita normale du monde d'essai casa-italia (chiffrage relevé au lot 0)
    prix = [montant_en_lettres(margherita), montant_en_lettres(rel["total"] - margherita)]  # deux lignes, deux prix justes
    for phrase in (f"Ça fait {total}, c'est bon pour vous ?",
                   f"Une pizza à {prix[0]} et une à {prix[1]}, soit {total}, c'est bon pour vous ?"):
        partie = await _partie(monkeypatch, faire_monde, *RELECTURE)  # un tour, une phrase : une partie neuve par phrase
        la_fiche = partie.e.retours[-1]
        await partie.e.lecture(sujet="panier")  # Gemma lit le panier pour dire les prix des lignes : le retour de la lecture les admet (geste 1.6)
        d = _decider(partie, phrase, la_fiche)
        assert (d.mode, d.a_dire) == (PAROLE.A_DIRE_SEUL, phrase), (phrase, d)


ENREGISTREMENT = (["mode:emporter", "margherita", "G24", "fin", "relu_par_carte", "G23"], ["prenom"])


async def test_u4_heure_juste_intacte_heure_fausse_remplacee(monkeypatch, faire_monde):
    partie = await _partie(monkeypatch, faire_monde, *ENREGISTREMENT)
    quand = (partie.e.p.get("enregistree") or {}).get("quand_dit")
    assert quand, partie.e.p.get("enregistree")
    juste = f"C'est enregistré, Léa, ce sera prêt vers {quand}. Bonne soirée !"
    d = _decider(partie, juste)
    assert (d.mode, d.a_dire) == (PAROLE.A_DIRE_SEUL, juste), d
    faux = "vingt-trois heures cinquante" if quand != "vingt-trois heures cinquante" else "vingt-deux heures dix"
    d = _decider(partie, juste.replace(quand, faux))
    assert (d.mode, d.a_dire) == (PAROLE.A_DIRE_SEUL, juste), d  # l'heure exigée remise à sa place, rien d'ajouté


# --------------------------------------------------------------------------- U8 : la liste fermée des retenues ; T6 et T7 retirés

def test_u8_plus_de_filtre_d_annonce_ni_d_effacement_du_prenom():
    source = (SERVICES / "workflow" / "parole_de_la_fiche.py").read_text(encoding="utf-8")
    assert "def annonce_non_fondee" not in source and "ANNONCE_NON_FONDEE" not in source, "T6 : le filtre d'annonce non fondée est encore là"
    assert "def sans_le_nom" not in source, "T7 : l'effacement du prénom est encore là"


async def test_u8_merci_julie_passe_tel_quel(monkeypatch, faire_monde):
    partie = await _partie(monkeypatch, faire_monde, ["mode:emporter", "margherita", "G24", "fin", "relu_par_carte", "G23"], ["prenom"])
    phrase = "Merci Léa, c'est noté."
    d = PF.decider_apres_la_fiche(partie.e.fiche_de_l_appel, partie.e.retours[-1], {"a_dire": phrase, "prenom": "Léa"})
    assert d.a_dire is None or "Léa" in d.a_dire, d  # T7 : le prénom n'est jamais effacé de la phrase de Gemma


def test_u8_un_chiffre_inconnu_reste_une_retenue_sans_remplacement():
    """Lot R, point 4 (D-12) : un chiffre faux n'est plus remplacé par la valeur du moteur ; la phrase est retenue (repli K11), que le moteur connaisse un montant ou non."""
    from api.services.actions_communes.barriere_des_chiffres import remplacer_les_chiffres

    for faits, retenue in (({"total": 2380}, PAROLE.CHIFFRE), ({"numero": "A-123"}, PAROLE.CHIFFRE)):
        etat = PAROLE.etat_du_tour({})
        etat.faits_du_refus = faits
        corrigee = remplacer_les_chiffres("Ça fait vingt euros, c'est bon ?", etat.executees, [], faits, PAROLE.exiges_du_moment(etat))
        assert PAROLE.phrase_libre_retenue(corrigee, etat, objet_en_cours=False, question_en_attente=False, paroles=[]) == retenue, (faits, corrigee)
    assert "RAPPELS[CHIFFRE]" not in (SERVICES / "actions_communes" / "parole.py").read_text(encoding="utf-8"), "R1 : un chiffre faux relance encore Gemma"


# --------------------------------------------------------------------------- U11 : le numéro qui s'affiche (case C-identité × phrase de Gemma)

async def test_u11_numero_affiche_juste_passe_faux_remplace_jamais_journalise(monkeypatch, faire_monde, caplog):
    partie = await _partie(monkeypatch, faire_monde, ["mode:emporter", "margherita", "G24", "fin"], ["relu_par_carte"])
    assert C.question(partie.e.p).get("type") == "numero_affiche", C.question(partie.e.p)
    numero = (partie.e.ctx.appel or {}).get("caller_number")
    assert numero, "numéro de l'appel introuvable dans l'essai"
    en_lettres = numero_en_lettres(numero)
    juste = f"Je note le {en_lettres}, c'est bien ça ?"
    d = _second_jet(partie, juste)
    assert (d.mode, d.a_dire) == (PAROLE.A_DIRE_SEUL, juste), d
    paires = en_lettres.split(", ")
    paires[-1] = "quatre-vingt-dix-neuf" if paires[-1] != "quatre-vingt-dix-neuf" else "onze"
    with caplog.at_level(logging.DEBUG):
        d = _second_jet(partie, f"Je note le {', '.join(paires)}, c'est bien ça ?")
    assert (d.mode, d.a_dire) == (PAROLE.A_DIRE_SEUL, juste), d
    assert numero[-4:] not in caplog.text and en_lettres not in caplog.text, "le numéro corrigé est journalisé"


# --------------------------------------------------------------------------- U12 : la panne = seulement aucune réponse du modèle (case * × modèle muet)

async def test_u12_deux_totaux_faux_de_suite_ni_panne_ni_relance(monkeypatch, faire_monde):
    partie = await _partie(monkeypatch, faire_monde, *RELECTURE)
    total = montant_en_lettres(partie.e.p["relecture"]["total"])
    for faux in ("quarante-deux euros", "cinquante euros"):
        d = _decider(partie, f"Ça fait {faux}, c'est bon pour vous ?")
        assert (d.mode, d.a_dire) == (PAROLE.A_DIRE_SEUL, f"Ça fait {total}, c'est bon pour vous ?"), d
        assert d.motif != "reponse_perdue", d


def test_u12_le_gardien_ecrit_l_incident_d_un_modele_muet():
    from api.services.panne import gardien as G

    assert hasattr(G, "incident_modele_muet"), "le geste de la panne du modèle (aucune réponse) n'existe pas encore"
    ev = G.incident_modele_muet()
    assert ev["type"] == "mark-panne" and ev.get("brique") == "modele" and ev.get("raison") == "aucune_reponse", ev


# --------------------------------------------------------------------------- U13 : le choix dû que la question ne nomme pas (R4, K12) (case C-EN_COURS × ligne à compléter)

async def test_u13_taille_due_non_demandee_repasse_une_fois(monkeypatch, faire_monde):
    partie = await _partie(monkeypatch, faire_monde, ["mode:emporter"], ["margherita_sans_taille"])

    d = _second_jet(partie, "C'est noté, autre chose ?")
    assert (d.mode, d.motif) == (PAROLE.SECOND_PASSAGE, PAROLE.MANQUE), d
    assert PAROLE.etat_du_tour(partie.e.fiche_de_l_appel).relance_du_fait, "la garde une relance par tour n'est pas posée"
    d = _second_jet(partie, "C'est noté, autre chose ?")
    assert d.mode == PAROLE.A_DIRE_SEUL, d  # une relance par tour, jamais deux


async def test_u13_question_qui_nomme_le_choix_dite_seule(monkeypatch, faire_monde):
    partie = await _partie(monkeypatch, faire_monde, ["mode:emporter"], ["margherita_sans_taille"])
    choix = CONV.question_de(partie.e.p)["choix"]  # les choix du monde d'essai (Normale, Mega), lus dans la question en attente : le plan disait petite, moyenne, grande
    assert len(choix) >= 2, choix
    for phrase in (f"En {choix[0]} ou {choix[1]} ?", f"Je vous la mets en {choix[1]} ?"):
        partie = await _partie(monkeypatch, faire_monde, ["mode:emporter"], ["margherita_sans_taille"])
        d = _second_jet(partie, phrase)
        assert (d.mode, d.a_dire) == (PAROLE.A_DIRE_SEUL, phrase), (phrase, d)


# --------------------------------------------------------------------------- T4 : outils dits par le modèle, sur le seul gabarit restauration

def test_t4_outils_dits_lu_par_l_agent():
    from api.services.workflow import passage_unique as PU

    assert hasattr(PU, "outils_dits"), "outils_dits n'existe pas encore (K8)"
    assert PU.outils_dits({"outils_dits_par_le_modele": True}) is True
    assert PU.outils_dits({}) is False and PU.outils_dits(None) is False


def test_t4_l_enveloppe_ne_dit_plus_par_le_code_sur_ces_agents():
    source = (SERVICES / "workflow" / "enveloppe_des_actions.py").read_text(encoding="utf-8")
    pour_la_voix = (SERVICES / "outils_mark" / "pour_la_voix.py").read_text(encoding="utf-8")
    assert "outils_dits(" in pour_la_voix, "le choix du dit ne lit pas outils_dits"
    assert "dire_ou_laisser_au_modele(" in source and "reglages" in source, "l'enveloppe ne passe pas les réglages de l'agent au choix du dit"


async def test_t4_le_code_ne_dit_rien_quand_l_agent_le_demande(monkeypatch):
    """Réglage posé : le texte de l'outil est reformulé par le modèle, ``dire_par_le_code_et_rendre_la_parole`` n'est jamais appelé ; réglage absent : l'ancien chemin."""
    from api.services.outils_mark import pour_la_voix as V

    appels: list[str] = []

    async def dit_par_le_code(moteur, resultat):
        appels.append("code")
        return resultat, True

    monkeypatch.setattr(V, "dire_par_le_code_et_rendre_la_parole", dit_par_le_code)
    resultat = {"texte_a_dire": "Votre commande est notée."}
    _, rend = await V.dire_ou_laisser_au_modele(None, resultat, {"outils_dits_par_le_modele": True})
    assert appels == [] and rend is False
    _, rend = await V.dire_ou_laisser_au_modele(None, resultat, {})
    assert appels == ["code"] and rend is True


# --------------------------------------------------------------------------- U4 bis (appel 669) : une heure en lettres égale à l'heure exigée passe intacte, sans retenue ni remplacement

def test_u4_heure_en_lettres_egale_a_l_exigee_passe_intacte():
    """« Est-ce que dix heures vous convient ? » (appel 669) était retenue (motif chiffre). Table : case heure exigée = heure de la phrase."""
    from api.services.actions_communes.barriere_des_chiffres import chiffre_dans_la_phrase, porte_les_chiffres, remplacer_les_chiffres

    phrase, exiges = "Est-ce que dix heures vous convient ?", {"heure": "dix heures"}
    assert remplacer_les_chiffres(phrase, (), (), [exiges], exiges) == phrase
    assert not chiffre_dans_la_phrase(phrase, (), [], [exiges])
    assert porte_les_chiffres(phrase, exiges, [exiges])
    assert remplacer_les_chiffres("Est-ce que onze heures vous convient ?", (), (), [], exiges) == phrase  # une autre heure est remise à celle de l'état


async def test_u4_heure_en_lettres_egale_a_l_exigee_n_est_ni_retenue_ni_remplacee(monkeypatch, faire_monde):
    partie = await _partie(monkeypatch, faire_monde, *ENREGISTREMENT)
    quand = (partie.e.p.get("enregistree") or {}).get("quand_dit")
    assert quand, partie.e.p.get("enregistree")
    phrase = f"Est-ce que {quand} vous convient ?"
    d = _decider(partie, phrase)
    assert (d.mode, d.a_dire) == (PAROLE.A_DIRE_SEUL, phrase), d


# --------------------------------------------------------------------------- Règle 4 du registre : l'allergie et la donnée personnelle des tests retirés restent protégées, par un test vivant

async def test_r4_l_allergie_dite_n_est_jamais_retenue_ni_reecrite(monkeypatch, faire_monde):
    """Remplace ``test_12_l_annonce_non_fondee_ne_confond_ni_la_commande_ni_l_allergie`` et ``test_le_cas_de_pierre_12_reste_dit_et_l_allergie_reste_hors_jugement`` (filtre retiré, T6).
    Sans commande enregistrée, « J'ai bien enregistré votre allergie au lait. » est dite telle quelle (aucune retenue, aucune réécriture) et la case allergie de la fiche reste « lait »."""
    partie = await _partie(monkeypatch, faire_monde, *RELECTURE)
    partie.e.p["allergie"] = "lait"
    assert not partie.e.p.get("enregistree")
    phrase = "J'ai bien enregistré votre allergie au lait."
    d = _second_jet(partie, phrase)
    assert (d.mode, d.a_dire) == (PAROLE.A_DIRE_SEUL, phrase), d
    assert partie.e.p.get("allergie") == "lait", partie.e.p.get("allergie")


async def test_r4_le_prenom_n_est_jamais_efface_de_la_phrase(monkeypatch, faire_monde):
    """Remplace ``test_b5_le_nom_de_la_personne_n_est_jamais_dit`` et ``test_b5_la_phrase_dite_seule_est_relue_sans_le_nom`` (effacement du prénom retiré, T7) : la donnée personnelle reste dans la phrase de Gemma, mot pour mot."""
    partie = await _partie(monkeypatch, faire_monde, *ENREGISTREMENT)
    quand = (partie.e.p.get("enregistree") or {}).get("quand_dit")
    phrase = f"Merci Léa, c'est noté, ce sera prêt vers {quand}."
    d = _second_jet(partie, phrase)
    assert (d.mode, d.a_dire) == (PAROLE.A_DIRE_SEUL, phrase), d


# --------------------------------------------------------------------------- U12 (suite) : la panne = le modèle muet deux fois, jamais une phrase retenue (case * × modèle muet)

def _un_service_arme():
    """Le geste du moteur (``poser_la_reponse_perdue``) sur un service de conversation d'essai ; le journal de l'appel est un faux qui garde les évènements."""
    from types import SimpleNamespace

    from api.services.analyse_run.incidents_appel import ATTRIBUT_JOURNAL
    from api.services.panne.garde_modele import poser_la_reponse_perdue

    evenements: list[dict] = []

    class Journal:
        async def append(self, evenement):
            evenements.append(evenement)

    moteur, llm = SimpleNamespace(), SimpleNamespace()
    setattr(moteur, ATTRIBUT_JOURNAL, Journal())
    poser_la_reponse_perdue(moteur, None, llm)
    return moteur, llm, evenements


async def test_u12_modele_muet_deux_fois_phrase_reglee_et_un_incident_en_deux_requetes_au_plus():
    import asyncio
    from types import SimpleNamespace

    from api.services.pipecat.reponse_avalee import FluxRepris, phrase_de_panne, phrase_de_repli_par_defaut

    moteur, llm, evenements = _un_service_arme()
    requetes = {"n": 1}  # la première : le flux muet

    async def flux():
        return
        yield  # pragma: no cover

    async def relancer():
        requetes["n"] += 1
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=None, tool_calls=None), finish_reason="stop")], usage=None)

    repris = FluxRepris(flux(), relancer, lambda: True, lambda: phrase_de_panne(llm))
    dit = "".join(m.choices[0].delta.content or "" for m in [m async for m in repris])
    await asyncio.gather(*getattr(moteur, "_mark_taches_de_panne", ()))
    assert dit == phrase_de_repli_par_defaut(), dit
    assert requetes["n"] <= 2, requetes
    assert len(evenements) == 1, evenements
    assert evenements[0]["type"] == "mark-panne" and evenements[0]["brique"] == "modele" and evenements[0]["raison"] == "aucune_reponse" and evenements[0]["decision"] == "phrase_reglee", evenements


async def test_u12_une_affirmation_retenue_dit_la_phrase_reglee_sans_aucun_incident():
    import asyncio

    from api.services.pipecat.reponse_avalee import RepliqueVerifiee, phrase_de_repli, phrase_de_repli_par_defaut
    from api.services.workflow.verite_des_actions import Retenue

    moteur, llm, evenements = _un_service_arme()

    async def flux():
        yield _morceau_de_texte("Je lance la commande.")

    async def relancer(_retenue):
        raise AssertionError("aucune requête de plus : la retenue n'a ni consigne ni outil")

    verifie = RepliqueVerifiee(flux(), lambda texte: Retenue("silence", "", ""), relancer, None, None, None, lambda: phrase_de_repli(llm))
    dit = "".join(m.choices[0].delta.content or "" for m in [m async for m in verifie])
    await asyncio.gather(*getattr(moteur, "_mark_taches_de_panne", ()))
    assert dit == phrase_de_repli_par_defaut(), dit
    assert evenements == [], evenements  # une phrase retenue n'est jamais une panne


def _morceau_de_texte(texte):
    from types import SimpleNamespace

    return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=texte, tool_calls=None))], usage=None)
