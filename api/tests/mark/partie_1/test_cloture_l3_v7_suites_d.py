"""[.mark] Clôture du moteur, lot 3 : deuxième reprise des suites V-7 (audit du 03/12, défaut moyen ; décision du coordinateur 03/12, P8 et V-7 11 h 40 (1)).

La reprise « prends toi-même sa réservation » n'est donnée au modèle QUE si la réservation peut se prendre. Après un transfert d'abord raté :
- vingt-cinq personnes, durée d'une grande table non réglée (la place est INCONNUE, P8) : consigne de rappel seule, la demande à rappeler écrite une fois avec le numéro ;
- l'heure dite est prise : l'agent propose l'heure libre la plus proche, sans la reprise devant ; si le client accepte une heure libre, la réservation se prend.

Client « On sera vingt-cinq samedi à vingt heures. » / Agent « Je vous passe le restaurant. » / personne ne décroche / Agent « Personne n'est disponible pour l'instant, je note votre demande et le
restaurant vous rappelle. »
Client « Quatorze samedi. » / transfert raté / Client « À vingt heures. » / Agent « À vingt heures c'est complet, vingt heures trente vous irait ? » / Client « Oui. » / Agent « C'est réservé. »

Vraie base, vraie porte, transfert par l'outil (le gestionnaire du moteur).
"""

from __future__ import annotations

from api.services.apres_appel.rappels import CLE_RAPPEL
from api.tests.mark.partie_1.test_cloture_l3_v7_grands_groupes import (
    QUATORZE, _allumer_le_passage_par_une_personne, _essai, _grande_salle, _jusqu_a_la_reservation,
)
from api.tests.mark.partie_1.test_cloture_l3_v7_suites import (
    MOTS_25, VINGT_CINQ, _occuper_la_grande_table_jusqu_a_vingt_heures_trente, _transfert_par_l_outil,
)
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401
from api.tests.mark.test_restauration_reservation import TEL, salle  # noqa: F401

SANS_HEURE = {"personnes": 14, "jour": "samedi"}


async def test_cas_1_vingt_cinq_transfert_rate_consigne_de_rappel_seule_sans_la_reprise(salle, monkeypatch):
    """Place inconnue (durée non réglée) : jamais « prends sa réservation » devant ; la demande à rappeler est écrite une fois, avec le numéro."""
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    r = await essai.tour(MOTS_25, **VINGT_CINQ)
    assert r["raison"] == "transfert_d_abord", r
    await _transfert_par_l_outil(essai, monkeypatch)
    assert not essai.fiche_de_l_appel.get(CLE_RAPPEL)
    r = await essai.tour("prenez ma réservation", **VINGT_CINQ)
    assert r["raison"] == "grand_groupe_sans_place" and "manque" not in r, r
    assert "prends toi-même" not in r["a_faire"] and "transfert_sans_reponse" not in r["faits"], r
    assert "rappelle" in r["a_faire"] and "personne n'est disponible" in r["a_faire"], r["a_faire"]
    demandes = essai.fiche_de_l_appel.get(CLE_RAPPEL) or []
    assert len(demandes) == 1 and demandes[0]["numero"] == TEL, demandes
    r = await essai.tour("prenez ma réservation", **VINGT_CINQ)   # redit : une seule demande, jamais la reprise
    assert "prends toi-même" not in r["a_faire"], r
    assert len(essai.fiche_de_l_appel.get(CLE_RAPPEL) or []) == 1
    assert await essai.nombre_de_reservations() == 0


async def test_cas_1_la_lecture_des_places_suit_la_meme_regle(salle, monkeypatch):
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    await essai.tour(MOTS_25, **VINGT_CINQ)
    await _transfert_par_l_outil(essai, monkeypatch)
    lu = await essai.lecture(sujet="places_libres", jour="samedi", personnes=25)
    assert lu["raison"] == "grand_groupe_sans_place" and "prends toi-même" not in lu["a_faire"] and "transfert_sans_reponse" not in (lu.get("faits") or {}), lu
    assert "rappelle" in lu["a_faire"] and len(essai.fiche_de_l_appel.get(CLE_RAPPEL) or []) == 1


async def test_cas_2_transfert_rate_puis_heure_prise_l_heure_libre_est_proposee_sans_la_reprise_devant(salle, monkeypatch):
    """Client « Quatorze samedi. » / transfert raté / Client « À vingt heures. » (prise) : Agent « À vingt heures c'est complet, vingt heures trente ? » ; jamais « prends sa réservation » devant."""
    await _grande_salle(salle)
    await _occuper_la_grande_table_jusqu_a_vingt_heures_trente(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    r = await essai.tour("quatorze samedi au nom d'Alice", **SANS_HEURE, nom="Alice")
    assert r["raison"] == "transfert_d_abord", r
    await _transfert_par_l_outil(essai, monkeypatch)
    r = await essai.tour("à vingt heures", **QUATORZE)
    assert r["raison"] == "complet_a_cette_heure" and r["faits"]["horaires_libres"], r
    assert "prends toi-même" not in r["a_faire"] and "transfert_sans_reponse" not in r["faits"], r
    assert "propose" in r["a_faire"], r["a_faire"]


async def test_cas_2_le_client_accepte_l_heure_libre_la_reservation_se_prend(salle, monkeypatch):
    await _grande_salle(salle)
    await _occuper_la_grande_table_jusqu_a_vingt_heures_trente(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    await essai.tour("quatorze samedi au nom d'Alice", **SANS_HEURE, nom="Alice")
    await _transfert_par_l_outil(essai, monkeypatch)
    await essai.tour("à vingt heures", **QUATORZE)
    r = await essai.tour("oui, vingt heures trente", **{**QUATORZE, "heure": "vingt heures trente"})
    r = await _jusqu_a_la_reservation(essai, r)
    assert r["statut"] == "ENREGISTREE" and not essai.fiche_de_l_appel.get(CLE_RAPPEL), r
    assert await essai.nombre_de_reservations() == 2   # celle d'avant et la sienne
