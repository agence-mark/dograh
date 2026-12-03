"""[.mark] Clôture du moteur, lot 3 : suites de l'audit de V-7 (choix du coordinateur 03/12 11 h 00, blocs (a) à (g) ; Pierre 03/12 10 h 50, V-7 (2)).

(a)(b) Grand groupe, transfert d'abord, personne ne répond : le modèle reçoit UNE consigne, « personne n'est disponible, reprends et prends la réservation », par l'OUTIL de transfert
       (jamais ``_handle_transfer_result`` appelé à la main) ; aucune demande à rappeler n'est écrite. Les autres transferts gardent leur consigne de rappel.
(c)    Vingt-cinq personnes (au-delà des durées réglées) = grand groupe, jamais « durée manquante », réglage éteint ou allumé, avant ou après un transfert.
(d)    Modifier vers un grand groupe suit la règle de créer : réglage allumé, transfert d'abord ; pas de place, proposition puis transfert.
(e)    Pas de place à l'heure demandée : l'horaire libre le plus proche est proposé d'abord ; le transfert seulement si le client refuse.
(f)    Un transfert raté pour un autre sujet ne déclenche pas la reprise du grand groupe ; une lecture des places après l'échec dit la reprise.

Client « Quatorze samedi à vingt heures. » / Agent « Il n'y a plus de place à vingt heures, j'en ai à vingt-deux heures, ça vous va ? » / Client « Non. » / Agent « Je vous passe le restaurant. »
"""

from __future__ import annotations

from unittest.mock import MagicMock

from api.db.bases_clients.restauration_reservation import creer_reservation
from api.enums import ToolCategory
from api.services.apres_appel.rappels import CLE_RAPPEL
from api.tests.mark.partie_1.test_cloture_l3_v7_grands_groupes import (
    MOTS, NUMERO_DU_RESTAURANT, QUATORZE, _allumer_le_passage_par_une_personne, _essai, _grande_salle, _jusqu_a_la_reservation, _occuper_la_grande_table,
)
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401
from api.tests.mark.test_diriger_vers_personne import _appeler, _essai as _decision_du_testeur, _moteur
from api.tests.mark.test_restauration_reservation import SAMEDI_20H, TEL, salle  # noqa: F401

VINGT_CINQ = {"personnes": 25, "jour": "samedi", "heure": "vingt heures", "nom": "Alice"}
MOTS_25 = "une table pour vingt-cinq samedi à vingt heures au nom d'Alice"


def _outil_de_transfert() -> MagicMock:
    outil = MagicMock()
    outil.tool_uuid, outil.name, outil.category = "u-transfert", "Transfert", ToolCategory.TRANSFER_CALL.value
    outil.definition = {"type": "transfer_call", "config": {"destination": NUMERO_DU_RESTAURANT, "timeout": 30}}
    return outil


async def _transfert_par_l_outil(essai, monkeypatch, decision: str = "refuse") -> dict:
    """Le transfert passe par l'OUTIL que le modèle appelle (le gestionnaire du moteur, mode essai : le testeur décide) ; rend ce que le modèle entend."""
    engine, gestionnaire, _ = _moteur(monkeypatch, contexte=dict(essai.ctx.appel))
    engine._gathered_context = essai.fiche_de_l_appel
    engine.reglages_appel = essai.ctx.configurations
    _decision_du_testeur(monkeypatch, decision)
    return await _appeler(gestionnaire._create_transfer_call_handler(_outil_de_transfert(), "transfert"), {})


async def _occuper_la_grande_table_jusqu_a_vingt_heures_trente(salle) -> None:
    """Quatorze personnes à vingt heures, pour une demi-heure seulement : vingt heures n'est plus libre, vingt heures trente l'est."""
    r = await creer_reservation(salle.c, salle.a, {"debut": SAMEDI_20H, "duree_minutes": 30, "couverts": 14, "prenom": "Avant", "telephone": "+33600000099", "appel_id": "avant"})
    assert r.statut == "ENREGISTREE", r


async def _reserver_pour(essai, salle, personnes: int):
    r = await essai.tour(f"{personnes} samedi à vingt heures au nom de Martin", personnes=personnes, jour="samedi", heure="vingt heures", nom="Martin")
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["statut"] == "ENREGISTREE", r


async def _passer_a(essai, personnes: int) -> dict:
    """« On sera quatorze » : le changement, puis le « oui » à la relecture quand elle est posée."""
    r = await essai.tour(f"on sera {personnes}", nom="Martin", personnes=personnes)
    if (r.get("question") or {}).get("type") == "recap_modif":
        r = await essai.tour("oui", nom="Martin", personnes=personnes, reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    return r


# --------------------------------------------------------------------------- (a)(b) personne ne répond : une consigne, par l'outil, sans demande à rappeler


async def test_ab_par_l_outil_de_transfert_personne_ne_repond_le_modele_entend_une_consigne_de_reprise_et_aucun_rappel_n_est_ecrit(salle, monkeypatch):
    """Client « Une table pour quatorze samedi soir. » (réglage allumé) / Agent « Je vous passe le restaurant. » / personne ne décroche / Agent « Personne n'est disponible au restaurant, je prends votre
    réservation : quatorze personnes samedi à vingt heures, au nom d'Alice ? » (dit une seule fois) / Client « Oui. » : la réservation est en base, aucune demande à rappeler."""
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    r = await essai.tour(MOTS, **QUATORZE)
    assert r["raison"] == "transfert_d_abord", r
    entendu = await _transfert_par_l_outil(essai, monkeypatch)
    message = entendu["message"].lower()
    assert "personne n'est disponible" in message and "réservation" in message and "rappel" not in message, entendu
    assert not essai.fiche_de_l_appel.get(CLE_RAPPEL), essai.fiche_de_l_appel.get(CLE_RAPPEL)
    r = await essai.tour("prenez ma réservation", **QUATORZE)
    # Attendu changé par décision (« troisième audit des suites V-7, on simplifie », coordinateur 03/12 14 h 37) : plus de reprise annoncée (ni fait ``transfert_sans_reponse``), la relecture seule ;
    # vérification qui remplace : ``test_cloture_l3_v7_suites_f.py::test_bout_en_bout_personne_ne_decroche_la_reservation_se_prend_sans_consigne_de_reprise``.
    assert r["question"]["type"] == "recapitulatif" and "transfert_sans_reponse" not in r["faits"] and "prends toi-même" not in r["a_faire"], r
    assert "dis-lui que personne" not in r["a_faire"], r["a_faire"]   # la consigne de l'outil l'a déjà dit : une seule fois
    r = await _jusqu_a_la_reservation(essai, r)
    assert r["statut"] == "ENREGISTREE" and not essai.fiche_de_l_appel.get(CLE_RAPPEL), r
    assert await essai.nombre_de_reservations() == 1


async def test_a_temoin_un_autre_transfert_garde_sa_consigne_de_rappel(salle, monkeypatch):
    """Le renvoi d'une commande ou d'un autre sujet qui échoue : « prends la demande pour un rappel » et la demande à rappeler écrite, comme avant."""
    essai = _essai(salle, monkeypatch)
    entendu = await _transfert_par_l_outil(essai, monkeypatch)
    assert "rappel" in entendu["message"].lower(), entendu
    assert essai.fiche_de_l_appel.get(CLE_RAPPEL), essai.fiche_de_l_appel


# --------------------------------------------------------------------------- (c) vingt-cinq : un grand groupe, jamais « durée manquante »


async def test_c_vingt_cinq_au_dela_des_durees_reglees_est_un_grand_groupe_reglage_eteint(salle, monkeypatch):
    """Client « On sera vingt-cinq samedi à vingt heures. » (durées réglées jusqu'à dix) / Agent « Je vous passe le restaurant. » ; jamais « durée manquante »."""
    essai = _essai(salle, monkeypatch)
    r = await essai.tour(MOTS_25, **VINGT_CINQ)
    assert r["raison"] == "grand_groupe_sans_place" and "manque" not in r and "restaurant" in r["a_faire"], r
    lu = await essai.lecture(sujet="places_libres", jour="samedi", personnes=25)
    assert lu["raison"] == "grand_groupe_sans_place" and "restaurant" in lu["a_faire"], lu
    assert await essai.nombre_de_reservations() == 0


async def test_c_vingt_cinq_apres_un_transfert_sans_reponse_reglage_allume_est_un_grand_groupe_sans_place(salle, monkeypatch):
    """Réglage allumé, personne ne répond : pas de durée pour vingt-cinq, donc pas de place : un message à l'équipe (un seul renvoi), jamais « durée manquante »."""
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    r = await essai.tour(MOTS_25, **VINGT_CINQ)
    assert r["raison"] == "transfert_d_abord", r
    await _transfert_par_l_outil(essai, monkeypatch)
    r = await essai.tour("prenez ma réservation", **VINGT_CINQ)
    # Attendu changé par décision (coordinateur 03/12, P8 et V-7 11 h 40 (1)) : place inconnue après un transfert raté = la demande à rappeler (écrite une fois, avec le numéro), plus « un message à l'équipe »
    # précédé de la reprise ; la vérification qui remplace est dans ``test_cloture_l3_v7_suites_d.py`` (cas 1).
    assert r["raison"] == "grand_groupe_sans_place" and "manque" not in r and "rappelle" in r["a_faire"] and "transf" not in r["a_faire"] and "prends toi-même" not in r["a_faire"], r


# --------------------------------------------------------------------------- (d) modifier suit la règle de créer


async def test_d_modifier_vers_un_grand_groupe_reglage_allume_passe_d_abord_par_une_personne(salle, monkeypatch):
    """Réservation de quatre ; Client « On sera quatorze. » (réglage allumé, place libre) / Agent « Je vous passe le restaurant. » ; la réservation reste à quatre."""
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    await _reserver_pour(essai, salle, 4)
    r = await _passer_a(essai, 14)
    assert r["raison"] == "transfert_d_abord" and "transf" in r["a_faire"], r
    assert await salle.c.fetchval("SELECT couverts FROM mark.resto_reservation WHERE prenom = 'Martin'") == 4


async def test_d_modifier_vers_un_grand_groupe_sans_place_aucun_horaire_le_restaurant_decide(salle, monkeypatch):
    """Réglage éteint, aucune place de la journée pour quatorze : Agent « Je vous passe le restaurant. » ; la réservation reste à deux."""
    await _grande_salle(salle)
    await _occuper_la_grande_table(salle)
    essai = _essai(salle, monkeypatch)
    await _reserver_pour(essai, salle, 2)
    r = await _passer_a(essai, 14)
    assert r["raison"] == "grand_groupe_sans_place" and "restaurant" in r["a_faire"] and "message" not in r["a_faire"], r
    assert await salle.c.fetchval("SELECT couverts FROM mark.resto_reservation WHERE prenom = 'Martin'") == 2


async def test_d_modifier_vers_un_grand_groupe_sans_place_a_cette_heure_propose_d_abord_un_autre_horaire(salle, monkeypatch):
    """La grande table est prise de vingt heures à vingt heures trente : Client « Plutôt quatorze. » / Agent « Il n'y a plus de place à vingt heures, j'en ai à vingt heures
    trente, ça vous va ? » ; le transfert seulement si le client refuse."""
    await _grande_salle(salle)
    await _occuper_la_grande_table_jusqu_a_vingt_heures_trente(salle)
    essai = _essai(salle, monkeypatch)
    await _reserver_pour(essai, salle, 2)
    r = await _passer_a(essai, 14)
    assert r["raison"] == "complet_a_cette_heure" and r["faits"]["horaires_libres"], r
    assert "propose" in r["a_faire"] and "s'il refuse" in r["a_faire"] and "outil de transfert" in r["a_faire"], r["a_faire"]


# --------------------------------------------------------------------------- (e) pas de place : l'horaire le plus proche d'abord, le transfert si le client refuse


async def test_e_pas_de_place_a_l_heure_demandee_l_horaire_libre_le_plus_proche_est_propose_avant_le_transfert(salle, monkeypatch):
    """Client « Quatorze samedi à vingt heures. » / Agent « Il n'y a plus de place à vingt heures, j'en ai à vingt heures trente, ça vous va ? » / Client « Non. » / Agent « Je vous passe le restaurant. »"""
    await _grande_salle(salle)
    await _occuper_la_grande_table_jusqu_a_vingt_heures_trente(salle)
    essai = _essai(salle, monkeypatch)
    r = await essai.tour(MOTS, **QUATORZE)
    assert r["raison"] == "complet_a_cette_heure" and r["faits"]["horaires_libres"], r
    assert "propose" in r["a_faire"] and "s'il refuse" in r["a_faire"] and "outil de transfert" in r["a_faire"], r["a_faire"]
    assert await essai.nombre_de_reservations() == 1   # seule celle d'avant


async def test_e_sans_numero_regle_le_client_qui_refuse_l_horaire_se_voit_offrir_le_message(salle, monkeypatch):
    await _grande_salle(salle)
    await _occuper_la_grande_table_jusqu_a_vingt_heures_trente(salle)
    essai = _essai(salle, monkeypatch, numero=None)
    r = await essai.tour(MOTS, **QUATORZE)
    assert r["raison"] == "complet_a_cette_heure" and "s'il refuse" in r["a_faire"] and "message" in r["a_faire"] and "outil de transfert" not in r["a_faire"], r["a_faire"]


async def test_e_aucun_horaire_libre_de_la_journee_le_transfert_est_dit_tout_de_suite(salle, monkeypatch):
    """Rien à proposer : le restaurant décide tout de suite."""
    await _grande_salle(salle)
    await _occuper_la_grande_table(salle)
    essai = _essai(salle, monkeypatch)
    r = await essai.tour(MOTS, **QUATORZE)
    assert r["raison"] == "grand_groupe_sans_place" and not r["faits"].get("horaires_libres"), r


# --------------------------------------------------------------------------- (f) un transfert raté pour un autre sujet ne déclenche pas la reprise du grand groupe


async def test_f_un_transfert_rate_pour_un_autre_sujet_ne_declenche_pas_la_reprise_du_grand_groupe(salle, monkeypatch):
    """Un renvoi pour un autre sujet a échoué plus tôt ; Client « Une table pour quatorze. » (réglage allumé) : rien n'est dit d'un transfert du grand groupe qui n'a pas eu lieu."""
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    await _transfert_par_l_outil(essai, monkeypatch)
    r = await essai.tour(MOTS, **QUATORZE)
    assert r["question"]["type"] == "recapitulatif" and "transfert_sans_reponse" not in r["faits"] and "personne n'" not in r["a_faire"], r


async def test_f_une_lecture_des_places_apres_l_echec_du_grand_groupe_dit_la_reprise(salle, monkeypatch):
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    await essai.tour(MOTS, **QUATORZE)
    await _transfert_par_l_outil(essai, monkeypatch)
    lu = await essai.lecture(sujet="places_libres", jour="samedi", personnes=14)
    # Attendu changé par décision (« troisième audit des suites V-7, on simplifie », coordinateur 03/12 14 h 37) : la lecture ne dit plus de reprise, elle dit les places ; vérification qui
    # remplace : ``test_cloture_l3_v7_suites_f.py::test_une_lecture_des_places_apres_le_transfert_rate_ne_dit_aucune_reprise``.
    assert lu["statut"] == "LU" and lu["faits"]["horaires_libres"] and "transfert_sans_reponse" not in lu["faits"] and "a_faire" not in lu, lu
    r = await essai.tour("prenez ma réservation", **QUATORZE)
    assert "transfert_sans_reponse" not in r["faits"], r
