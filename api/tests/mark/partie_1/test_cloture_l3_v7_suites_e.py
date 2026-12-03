"""[.mark] Clôture du moteur, lot 3 : deuxième reprise des suites V-7, la FAMILLE du défaut (consigne de Pierre 03/12 après-midi ; décision du coordinateur 03/12 13 h 02, P8).

Deux consignes contraires n'arrivent jamais ensemble au modèle, ni l'une avant l'autre sans fait nouveau :
- l'outil de transfert, quand personne ne décroche au transfert d'un grand groupe, ne promet pas la réservation : il renvoie à l'outil de réservation, qui seul dit « prends toi-même sa
  réservation » (elle peut se prendre) ou « le restaurant le rappelle » (elle ne peut pas) ;
- la demande à rappeler écrite (vingt-cinq, place inconnue) ne mange pas la reprise : si le client se range à un groupe qui a sa place, la reprise est dite et la réservation se prend.

Client « On sera vingt-cinq samedi à vingt heures. » / transfert raté / Agent « Personne n'est disponible pour l'instant, je note votre demande et le restaurant vous rappelle. » / Client « Bon, on
sera quatorze alors. » / Agent « Je prends votre réservation : quatorze personnes samedi à vingt heures, au nom d'Alice ? »

Vraie base, vraie porte, transfert par l'outil (le gestionnaire du moteur).
"""

from __future__ import annotations

from api.services.actions_communes.transfert import CONSIGNE_ECHEC_TRANSFERT_GRAND_GROUPE, CONSIGNE_ECHEC_TRANSFERT_GRAND_GROUPE_DEJA_DIT
from api.services.apres_appel.rappels import CLE_RAPPEL
from api.tests.mark.partie_1.test_cloture_l3_v7_grands_groupes import (
    QUATORZE, _allumer_le_passage_par_une_personne, _essai, _grande_salle, _jusqu_a_la_reservation,
)
from api.tests.mark.partie_1.test_cloture_l3_v7_suites import MOTS_25, VINGT_CINQ, _transfert_par_l_outil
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


async def test_famille_apres_le_rappel_un_groupe_qui_a_sa_place_recoit_la_reprise_et_se_reserve(salle, monkeypatch):
    """La demande à rappeler (vingt-cinq) ne mange pas la reprise : Client « Bon, on sera quatorze alors. » (la grande table est libre) : la reprise est dite et la réservation se prend."""
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    await essai.tour(MOTS_25, **VINGT_CINQ)
    await _transfert_par_l_outil(essai, monkeypatch)
    r = await essai.tour("prenez ma réservation", **VINGT_CINQ)
    assert r["raison"] == "grand_groupe_sans_place" and len(essai.fiche_de_l_appel.get(CLE_RAPPEL) or []) == 1, r
    r = await essai.tour("bon, on sera quatorze alors", **QUATORZE)
    assert r["question"]["type"] == "recapitulatif" and r["faits"].get("transfert_sans_reponse") is True and "prends toi-même" in r["a_faire"], r
    r = await _jusqu_a_la_reservation(essai, r)
    assert r["statut"] == "ENREGISTREE" and await essai.nombre_de_reservations() == 1, r
