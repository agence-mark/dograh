"""[.mark] Clôture du moteur, lot 3 : suites du second audit de V-7 (choix du coordinateur 03/12 11 h 40, `decisions-du-coordinateur.md`, bloc « Second audit V-7, suites »).

(1) Les places se vérifient AVANT le « transfert d'abord » : aucune place dans la journée, le chemin « pas de place » (le transfert se dit, raté : rappel écrit), jamais « je prends votre réservation »
    suivi de « pas de place ».
(2) Transfert d'un grand groupe réussi : jamais l'issue « réservation abandonnée » ; le client qui raccroche pendant l'attente : une demande à rappeler est écrite.
(3) Phrase réglable « le transfert échoue » allumée : le modèle ne reçoit pas « dis-le » en plus (l'échec est dit une seule fois).

Client « Une table pour quatorze samedi à vingt heures. » (réglage allumé, aucune place de la journée) / Agent « Il n'y a pas de place, je vous passe le restaurant. »
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from api.services.apres_appel.rappels import CLE_RAPPEL
from api.services.reservation import porte as module_porte
from api.tests.mark.partie_1.test_cloture_l3_v7_grands_groupes import (
    MOTS, QUATORZE, _allumer_le_passage_par_une_personne, _essai, _grande_salle, _occuper_la_grande_table,
)
from api.tests.mark.partie_1.test_cloture_l3_v7_suites import _transfert_par_l_outil
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401
from api.tests.mark.test_restauration_reservation import SAMEDI_20H, TEL, salle  # noqa: F401


# --------------------------------------------------------------------------- (1) les places d'abord


async def test_1_reglage_allume_aucune_place_de_la_journee_le_chemin_pas_de_place_jamais_le_transfert_d_abord(salle, monkeypatch):
    """Client « Quatorze samedi à vingt heures. » (aucune place du jour) / Agent « Il n'y a pas de place pour un groupe de cette taille, je vous passe le restaurant. » ; rien n'est promis."""
    await _grande_salle(salle)
    await _occuper_la_grande_table(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    r = await essai.tour(MOTS, **QUATORZE)
    assert r["raison"] == "grand_groupe_sans_place" and "pas de place" in r["a_faire"] and "tu ne réserves rien toi-même avant" not in r["a_faire"], r
    assert (essai.fiche_de_l_appel.get("reservation_etat") or {}).get("transfert_d_abord_demande") is None   # marque absente (c'est un numéro de ligne quand elle est posée, jamais True)


async def test_1_la_lecture_des_places_suit_la_meme_regle(salle, monkeypatch):
    await _grande_salle(salle)
    await _occuper_la_grande_table(salle)
    await _allumer_le_passage_par_une_personne(salle)
    lu = await _essai(salle, monkeypatch).lecture(sujet="places_libres", jour="samedi", personnes=14)
    assert lu["raison"] == "grand_groupe_sans_place", lu


async def test_1_le_transfert_rate_apres_le_pas_de_place_laisse_une_demande_a_rappeler(salle, monkeypatch):
    """Le transfert qui suit le « pas de place » n'est pas celui d'un « transfert d'abord » : il garde sa consigne et sa demande à rappeler (11 h 27 (2)), jamais « prends la réservation »."""
    await _grande_salle(salle)
    await _occuper_la_grande_table(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    await essai.tour(MOTS, **QUATORZE)
    entendu = await _transfert_par_l_outil(essai, monkeypatch)
    assert "rappel" in entendu["message"].lower() and "réservation" not in entendu["message"].lower(), entendu
    assert essai.fiche_de_l_appel.get(CLE_RAPPEL)


async def test_1_temoin_il_y_a_de_la_place_le_transfert_reste_d_abord(salle, monkeypatch):
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    r = await _essai(salle, monkeypatch).tour(MOTS, **QUATORZE)
    assert r["raison"] == "transfert_d_abord", r


# --------------------------------------------------------------------------- (2) transfert réussi, client qui raccroche


async def test_2_transfert_d_un_grand_groupe_reussi_l_appel_ne_finit_jamais_en_reservation_abandonnee(salle, monkeypatch):
    """Client « Quatorze samedi. » / Agent « Je vous passe le restaurant. » / une personne décroche : l'appel est transféré, pas abandonné."""
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    r = await essai.tour(MOTS, **QUATORZE)
    assert r["raison"] == "transfert_d_abord", r
    await _transfert_par_l_outil(essai, monkeypatch, "accepte")
    assert module_porte.issue_de_fin_d_appel(essai.fiche_de_l_appel) != "reservation_abandonnee"


async def test_2_le_client_qui_raccroche_pendant_l_attente_laisse_une_demande_a_rappeler(salle, monkeypatch):
    """Client « Quatorze samedi. » / Agent « Je vous passe le restaurant. » / le client raccroche avant la fin de l'attente : le restaurant a une demande à rappeler avec ce qui a été dit."""
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    r = await essai.tour(MOTS, **QUATORZE)
    assert r["raison"] == "transfert_d_abord", r
    module_porte.issue_de_fin_d_appel(essai.fiche_de_l_appel)   # le geste de fin d'appel
    demandes = essai.fiche_de_l_appel.get(CLE_RAPPEL) or []
    assert len(demandes) == 1 and "14" in str(demandes[0].get("objet")), demandes
    assert await essai.nombre_de_reservations() == 0


async def test_2_temoin_un_appel_sans_transfert_demande_n_ecrit_aucun_rappel_a_la_fin(salle, monkeypatch):
    await _grande_salle(salle)
    essai = _essai(salle, monkeypatch)
    await essai.tour(MOTS, **QUATORZE)   # réglage éteint : la relecture, aucun transfert demandé
    module_porte.issue_de_fin_d_appel(essai.fiche_de_l_appel)
    assert not essai.fiche_de_l_appel.get(CLE_RAPPEL)


# --------------------------------------------------------------------------- (3) la phrase « le transfert échoue » allumée : dit une seule fois


async def test_3_phrase_du_code_allumee_le_modele_ne_recoit_pas_dis_le_en_plus_pour_un_grand_groupe():
    from api.services.reservation.moteur import CLE, TRANSFERT_D_ABORD_DEMANDE
    from api.tests.mark.test_correctifs_passations import _echec, _gestionnaire

    gestionnaire = _gestionnaire(diseur_dit="Personne n'est disponible pour le moment.")
    gestionnaire._engine._gathered_context = {CLE: {TRANSFERT_D_ABORD_DEMANDE: True}}
    rendu = AsyncMock()
    await gestionnaire._handle_transfer_result(_echec(), SimpleNamespace(result_callback=rendu), MagicMock())
    resultat = rendu.await_args.args[0]
    assert resultat["said_to_caller"] == "Personne n'est disponible pour le moment."
    assert "dis-le" not in resultat["message"].lower() and "reprends" in resultat["message"].lower(), resultat


async def test_3_temoin_sans_la_phrase_du_code_le_modele_dit_l_echec_du_grand_groupe():
    from api.services.reservation.moteur import CLE, TRANSFERT_D_ABORD_DEMANDE
    from api.tests.mark.test_correctifs_passations import _echec, _gestionnaire

    gestionnaire = _gestionnaire()
    gestionnaire._engine._gathered_context = {CLE: {TRANSFERT_D_ABORD_DEMANDE: True}}
    rendu = AsyncMock()
    await gestionnaire._handle_transfer_result(_echec(), SimpleNamespace(result_callback=rendu), MagicMock())
    assert "dis-le" in rendu.await_args.args[0]["message"].lower()
