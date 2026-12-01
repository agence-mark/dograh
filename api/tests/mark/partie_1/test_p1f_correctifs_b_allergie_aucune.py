"""[.mark] Tranche des correctifs B (01/12), D5 (suite de T78) : « aucune allergie », « pas d'allergie » et « aucun » ne sont jamais écrits en note, comme « aucune ».

Une seule liste des formes « aucune » (``note.est_aucune``), lue par la note de la commande, la réunion des allergies et la brique de l'allergie. Une vraie allergie est toujours gardée,
même quand elle contient le mot (« aucune, sauf noix »)."""

from __future__ import annotations

import pytest

from api.services.commande.briques.consigne_d_allergie import brique_inf6_repeter_et_noter as brique
from api.services.commande.note import composer_la_note_de_commande, est_aucune, reunir_les_allergies

FORMES_AUCUNE = ("aucune", "Aucune.", "aucun", "Aucun !", "aucune allergie", "Aucune allergie.", "pas d'allergie", "Pas d'allergie", "pas d’allergie", "pas d'allergies", "aucunes allergies", "sans allergie")
VRAIES_ALLERGIES = ("noix", "arachide", "aucune, sauf noix", "allergique aux noix", "gluten")


@pytest.mark.parametrize("dit", FORMES_AUCUNE)
def test_d5_chaque_forme_aucune_n_est_pas_une_note(dit):
    assert est_aucune(dit), dit
    assert composer_la_note_de_commande([], {"allergie": dit}) is None, dit
    assert brique("Prévenez la cuisine", dit)["note"] is None, dit
    assert reunir_les_allergies(dit, None) is None and reunir_les_allergies(None, dit) is None, dit


@pytest.mark.parametrize("dit", VRAIES_ALLERGIES)
def test_d5_une_vraie_allergie_est_toujours_gardee(dit):
    assert not est_aucune(dit), dit
    assert composer_la_note_de_commande([], {"allergie": dit}) == f"Allergie : {dit}", dit
    assert brique("x", dit)["note"] == f"Allergie : {dit}", dit
    assert reunir_les_allergies(dit, None) == dit


def test_d5_aucune_allergie_a_cote_d_une_vraie_ne_la_masque_pas():
    assert reunir_les_allergies("aucune allergie", "noix") == "noix"
    assert reunir_les_allergies("noix", "pas d'allergie") == "noix"
