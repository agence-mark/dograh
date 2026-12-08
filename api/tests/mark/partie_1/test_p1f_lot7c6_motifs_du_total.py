"""[.mark] Une seule voix (V1) : le code ne dit plus le total ni le numéro. Les motifs réglables du total, du numéro dicté et de la confirmation n'existent plus au catalogue.

Réécrit : ce fichier testait les variables, la rotation et l'extinction de ces motifs ; ils sont retirés (geste 2.1), il garde la preuve qu'aucun n'est resté. Aucun modèle, aucun appel.
"""

from __future__ import annotations

import pytest

from api.services.phrases import catalogue as CAT

RETIRES = (
    "total_relecture", "total_apres_correction", "total_apres_changement", "numero_dicte_relu", "numero_retenu", "numero_affiche_garde",
    "apres_enregistrement", "numero_de_commande_change", "rendu_de_monnaie", "confirmation_reglee", "variantes_frais_inconnus",
)


@pytest.mark.parametrize("motif", RETIRES)
def test_le_motif_du_code_est_retire_du_catalogue(motif):
    assert motif not in CAT.MOTIFS and motif not in CAT.PHRASES_DU_CODE


def test_l_ecran_ne_recoit_plus_aucun_motif_du_code():
    ids = {m["id"] for m in CAT.catalogue_pour_l_ecran()["motifs"]}
    assert not ids & set(RETIRES), ids & set(RETIRES)
