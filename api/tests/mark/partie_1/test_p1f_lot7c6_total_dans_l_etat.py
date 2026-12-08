"""[.mark] Lot 7b-C6, commit 2 (décision d'Evan 25/11 9 h 30) : le total est toujours un fait donné au modèle ; le CODE le dit, avec la question, juste après la phrase du modèle.

Le modèle qui dit le total, ou qui pose la question que le code pose, est retenu et relancé UNE fois (la relance du fait de C5) ; une relance qui dit encore la question n'est pas dite.
La réservation : le code vérifie que la phrase porte les personnes et l'heure (``porte_les_chiffres``). Aucun modèle : des fiches d'appel en mémoire.
"""

from __future__ import annotations

from types import SimpleNamespace

from api.services.actions_communes import parole as PAROLE
from api.services.actions_communes.barriere_des_chiffres import porte_les_chiffres
from api.services.actions_communes.repli import CLE_DU_TOUR
from api.services.commande import etat_pour_le_modele as ETAT
from api.services.commande import panier as P
from api.services.workflow import parole_de_la_fiche as PF
from api.services.workflow.cases_selon_l_etat import CLE_DES_CASES_MONTREES

TOTAL_DIT = "Cela fait vingt-quatre euros, c'est bon pour vous ?"
RELECTURE = "Alors deux Regina, sans oignons."


def _fiche_avec_relecture(total: int = 2400) -> dict:
    p = P.nouveau()
    p["lignes"] = [{"n": 1, "quantite": 2, "code": "x", "nom": "Regina"}]
    p["mode"] = "emporter"
    p["relecture"] = {"empreinte": "e", "jeton": "j", "version": 1, "total": total}
    return {P.CLE: p, CLE_DES_CASES_MONTREES: {"fiche": True}, CLE_DU_TOUR: 1, PF.CLE_DES_PAROLES: ["C'est tout."]}


def _verificateur(fiche: dict, suffixe: str | None = TOTAL_DIT) -> PF.VerificateurDeLaFiche:
    etat = PAROLE.etat_du_tour(fiche)
    etat.fiches, etat.suffixe = 1, suffixe
    PAROLE.garder(fiche, etat)
    return PF.VerificateurDeLaFiche(SimpleNamespace(_gathered_context=fiche))


def test_le_total_est_dans_l_etat_donne_au_modele():
    """Le modèle sait le total (« vingt-quatre euros ») et que c'est lui qui le dit, à la relecture, avant de demander si c'est bon (une seule voix)."""
    texte = ETAT.texte(_fiche_avec_relecture()) or ""
    assert "Total de la commande : vingt-quatre euros" in texte and "Tu le dis à la relecture" in texte


def test_pas_de_total_sans_relecture_ni_enregistrement_et_pas_pour_une_commande_annulee():
    fiche = _fiche_avec_relecture()
    fiche[P.CLE]["relecture"] = None
    assert "Total de la commande" not in (ETAT.texte(fiche) or "")
    fiche = _fiche_avec_relecture()
    fiche[P.CLE]["annulee"] = True
    assert "Total de la commande" not in (ETAT.texte(fiche) or "")


# Une seule voix (lot C) : supprimés, ``test_une_relecture_du_modele_sans_prix_ni_question_est_dite_puis_suivie_de_la_phrase_du_code``, ``test_une_relecture_qui_pose_la_question_du_code_est_retenue_et_relancee_une_fois``
# et ``test_une_relance_qui_pose_encore_la_question_laisse_dire_la_seule_phrase_du_code`` : ils jouaient le total et la question DITS PAR LE CODE après la phrase du modèle (suffixe, relance
# de la question du code). Le code ne dit plus rien : le total est une valeur exigée dans la phrase de Gemma (K1). Remplacés par les deux tests suivants.


def _verificateur_qui_exige(exiges: dict) -> PF.VerificateurDeLaFiche:
    fiche = _fiche_avec_relecture()
    etat = PAROLE.etat_du_tour(fiche)
    etat.fiches, etat.exiges = 1, exiges
    PAROLE.garder(fiche, etat)
    return PF.VerificateurDeLaFiche(SimpleNamespace(_gathered_context=fiche))


def test_une_relecture_qui_oublie_le_total_exige_est_retenue_et_relancee_avec_la_valeur():
    """Client « C'est tout. », Gemma dit « Alors deux Regina, c'est bon ? » sans le total : la phrase n'est pas dite, Gemma repasse avec la valeur exigée dans la consigne."""
    retenue = _verificateur_qui_exige({"total": "vingt-quatre euros"}).controler("Alors deux Regina, c'est bon ?")
    assert retenue is not None and retenue.raison == PAROLE.CHIFFRES_EXIGES and retenue.a_dire is None
    assert "vingt-quatre euros" in retenue.consigne


def test_une_relance_qui_oublie_encore_le_total_exige_n_est_pas_dite_et_n_en_relance_pas_une_troisieme_fois():
    """Pas de seconde relance : la phrase sans la valeur n'est pas dite (I-3) ; la phrase réglée de la panne est affaire du lot D (réservée au modèle muet)."""
    verificateur = _verificateur_qui_exige({"total": "vingt-quatre euros"})
    assert verificateur.controler("Alors deux Regina, c'est bon ?").consigne
    relance = verificateur.controler_la_relance("Deux Regina, c'est bon ?")
    assert relance is not None and not relance.consigne and relance.raison == PAROLE.CHIFFRES_EXIGES


def test_le_total_dit_par_le_modele_est_retenu_par_la_barriere_des_chiffres():
    retenue = _verificateur(_fiche_avec_relecture()).controler("Alors deux Regina, ça fait vingt-quatre euros.")
    assert retenue is not None and retenue.raison in (PAROLE.CHIFFRE, PAROLE.SANS_OUTIL, PAROLE.CE_QUE_LE_CODE_DIT) and retenue.a_dire is None


def test_un_suffixe_sans_question_ne_retient_pas_une_phrase_qui_pose_une_question():
    """Le prix d'une proposition (D33) suit une phrase qui pose la question : le code n'y change rien."""
    fiche = _fiche_avec_relecture()
    retenue = _verificateur(fiche, suffixe="Il est à deux euros.").controler("Avec ça, un Coca ?")
    assert retenue is not None and retenue.raison == PAROLE.SUFFIXE and retenue.a_dire == "Avec ça, un Coca ? Il est à deux euros."


def test_la_reservation_exige_les_personnes_et_l_heure_dans_la_phrase_du_modele():
    attendus = {"personnes": "quatre personnes", "heure": "vingt heures"}
    assert porte_les_chiffres("Samedi vingt heures pour quatre personnes, au nom de Paul : je confirme ?", attendus)
    assert not porte_les_chiffres("Samedi pour quatre personnes, au nom de Paul : je confirme ?", attendus)  # l'heure manque
    assert not porte_les_chiffres("Samedi vingt heures, au nom de Paul : je confirme ?", attendus)  # les personnes manquent
    assert porte_les_chiffres("Midi, au nom de Paul.", {"heure": "midi", "personnes": None})  # une valeur sans nombre se cherche telle quelle
