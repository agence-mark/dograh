"""[.mark] Clôture du moteur, lot 3 : deuxième reprise des suites V-7, la FAMILLE du défaut (consigne de Pierre 03/12 après-midi ; décision du coordinateur 03/12 13 h 02, P8).

Deux consignes contraires n'arrivent jamais ensemble au modèle, ni l'une avant l'autre sans fait nouveau :
- l'outil de transfert, quand personne ne décroche au transfert d'un grand groupe, ne promet pas la réservation : il renvoie à l'outil de réservation, qui seul dit « prends toi-même sa
  réservation » (elle peut se prendre) ou « le restaurant le rappelle » (elle ne peut pas) ;
- la demande à rappeler écrite (vingt-cinq, place inconnue) n'empêche pas la réservation : si le client se range à un groupe qui a sa place, la relecture est posée (sans reprise annoncée depuis
  le 03/12 14 h 37) et la réservation se prend.

Client « On sera vingt-cinq samedi à vingt heures. » / transfert raté / Agent « Personne n'est disponible pour l'instant, je note votre demande et le restaurant vous rappelle. » / Client « Bon, on
sera quatorze alors. » / Agent « Quatorze personnes samedi à vingt heures, au nom d'Alice, c'est bon ? »

Vraie base, vraie porte, transfert par l'outil (le gestionnaire du moteur).
"""

from __future__ import annotations

from api.services.restauration.consignes_des_appels import TEXTES as TEXTES_DU_METIER
from api.services.actions_communes import consignes_du_metier as C

CONSIGNE_ECHEC_TRANSFERT_GRAND_GROUPE = TEXTES_DU_METIER[C.ECHEC_TRANSFERT_GRAND_GROUPE]  # R-EV5 : le texte vit au module restauration, inchangé
CONSIGNE_ECHEC_TRANSFERT_GRAND_GROUPE_DEJA_DIT = TEXTES_DU_METIER[C.ECHEC_TRANSFERT_GRAND_GROUPE_DEJA_DIT]
from api.services.apres_appel.rappels import CLE_RAPPEL
from api.tests.mark.partie_1.test_cloture_l3_v7_grands_groupes import (
    QUATORZE, _allumer_le_passage_par_une_personne, _essai, _grande_salle, _jusqu_a_la_reservation,
)
from api.tests.mark.partie_1.test_cloture_l3_v7_suites import MOTS_25, VINGT_CINQ, _occuper_la_grande_table_jusqu_a_vingt_heures_trente, _transfert_par_l_outil
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401
from api.tests.mark.test_restauration_reservation import salle  # noqa: F401


def test_famille_la_consigne_de_l_outil_de_transfert_ne_promet_pas_la_reservation():
    """Les deux consignes du transfert raté d'un grand groupe (dite, déjà dite) : jamais « reprends toi-même sa réservation » avant que l'outil de réservation ait dit si elle peut se prendre."""
    for consigne in (CONSIGNE_ECHEC_TRANSFERT_GRAND_GROUPE, CONSIGNE_ECHEC_TRANSFERT_GRAND_GROUPE_DEJA_DIT):
        bas = consigne.lower()
        assert "toi-même sa réservation" not in bas and "ne lui promets aucune réservation" in bas and "outil de réservation" in bas, consigne
        assert "rappel" not in bas, consigne   # ni la consigne de rappel des autres transferts (audit V-7 (a))


async def test_famille_vingt_cinq_l_outil_de_transfert_ne_promet_rien_puis_la_reservation_dit_le_rappel_seul(salle, monkeypatch):
    """Client « On sera vingt-cinq samedi à vingt heures. » / personne ne décroche : ce que le modèle entend de l'outil de transfert, puis de l'outil de réservation, ne se contredit pas."""
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    r = await essai.tour(MOTS_25, **VINGT_CINQ)
    assert r["raison"] == "transfert_d_abord", r
    entendu = await _transfert_par_l_outil(essai, monkeypatch)
    assert "toi-même sa réservation" not in entendu["message"].lower(), entendu
    r = await essai.tour("prenez ma réservation", **VINGT_CINQ)
    assert "rappelle" in r["a_faire"] and "prends toi-même" not in r["a_faire"], r


async def test_famille_apres_le_rappel_un_groupe_qui_a_sa_place_est_relu_sans_reprise_annoncee_et_se_reserve(salle, monkeypatch):
    """La demande à rappeler (vingt-cinq) n'empêche pas la réservation : Client « Bon, on sera quatorze alors. » (la grande table est libre) : la relecture seule, sans reprise annoncée
    (coordinateur 03/12 14 h 37), puis la réservation se prend."""
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    await essai.tour(MOTS_25, **VINGT_CINQ)
    await _transfert_par_l_outil(essai, monkeypatch)
    r = await essai.tour("prenez ma réservation", **VINGT_CINQ)
    assert r["raison"] == "grand_groupe_sans_place" and len(essai.fiche_de_l_appel.get(CLE_RAPPEL) or []) == 1, r
    r = await essai.tour("bon, on sera quatorze alors", **QUATORZE)
    # Attendu changé par décision (« troisième audit des suites V-7, on simplifie », coordinateur 03/12 14 h 37) : plus de reprise annoncée, la relecture seule (le retour de l'outil dit la suite) ;
    # vérification qui remplace : ``test_cloture_l3_v7_suites_f.py`` (bout en bout sans consigne de reprise).
    assert r["question"]["type"] == "recapitulatif" and "transfert_sans_reponse" not in r["faits"] and "prends toi-même" not in r["a_faire"], r
    r = await _jusqu_a_la_reservation(essai, r)
    assert r["statut"] == "ENREGISTREE" and await essai.nombre_de_reservations() == 1, r


# --------------------------------------------------------------------------- témoins de la famille (cas 2 de la décision du 03/12 13 h 02)


async def test_temoin_cas_2_heure_prise_apres_l_echec_le_client_qui_refuse_se_voit_offrir_le_message_jamais_un_second_transfert(salle, monkeypatch):
    """Client « Quatorze samedi. » / transfert raté / Client « À vingt heures. » (prise) : l'heure libre est proposée ; s'il refuse, le message à l'équipe (le transfert a déjà échoué, un seul
    renvoi), jamais « je vous passe le restaurant », jamais la reprise devant."""
    await _grande_salle(salle)
    await _occuper_la_grande_table_jusqu_a_vingt_heures_trente(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    await essai.tour("quatorze samedi au nom d'Alice", personnes=14, jour="samedi", nom="Alice")
    await _transfert_par_l_outil(essai, monkeypatch)
    r = await essai.tour("à vingt heures", **QUATORZE)
    assert r["raison"] == "complet_a_cette_heure" and "s'il refuse" in r["a_faire"] and "message" in r["a_faire"], r["a_faire"]
    assert "outil de transfert" not in r["a_faire"] and "prends toi-même" not in r["a_faire"], r["a_faire"]


async def test_temoin_cas_2_le_client_accepte_l_heure_libre_la_relecture_seule_sans_reprise_annoncee(salle, monkeypatch):
    """Le client accepte l'heure libre : la relecture de vingt heures trente, seule, sans reprise annoncée (coordinateur 03/12 14 h 37), puis la réservation, sans demande à rappeler."""
    await _grande_salle(salle)
    await _occuper_la_grande_table_jusqu_a_vingt_heures_trente(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    await essai.tour("quatorze samedi au nom d'Alice", personnes=14, jour="samedi", nom="Alice")
    await _transfert_par_l_outil(essai, monkeypatch)
    await essai.tour("à vingt heures", **QUATORZE)
    r = await essai.tour("oui, vingt heures trente", **{**QUATORZE, "heure": "vingt heures trente"})
    # Attendu changé par décision (« troisième audit des suites V-7, on simplifie », coordinateur 03/12 14 h 37) : plus de reprise annoncée, la relecture seule ;
    # vérification qui remplace : ``test_cloture_l3_v7_suites_f.py`` (bout en bout sans consigne de reprise).
    assert r["question"]["type"] == "recapitulatif" and "transfert_sans_reponse" not in r["faits"] and "prends toi-même" not in r["a_faire"], r
    r = await _jusqu_a_la_reservation(essai, r)
    assert r["statut"] == "ENREGISTREE" and "transfert_sans_reponse" not in r["faits"] and not essai.fiche_de_l_appel.get(CLE_RAPPEL), r
