"""[.mark] Clôture du moteur, lot 3 : R5 du réaudit (decisions-du-coordinateur, 02/12 14 h 27) : un délai de zone à 0 (valeur d'installation) veut dire « non renseigné » ;
la donnée « frais et délai de chaque zone » n'est complète que si chaque zone porte un délai strictement positif (les frais peuvent être 0 : livraison gratuite).

Exemple : Client « Vous livrez à Saint-Jean ? » / Agent « Je vérifie » : une zone laissée à délai 0 ne doit pas faire croire que la livraison est prête en 0 minute.
"""

from __future__ import annotations

import pytest

from api.services.gabarits import formulaire as F

CLE = "zones.frais_et_delai"


def _controle(delai: int, frais: int = 0):
    return F.controler({"services": ["livraison"], "zones": [{"nom": "Centre", "minimum": 0, "frais": frais, "delai": delai}]})


def test_un_delai_de_zone_a_zero_est_un_reglage_incomplet():
    assert CLE in _controle(0).b_manquer


@pytest.mark.parametrize("delai", [1, 30])
def test_un_delai_de_zone_positif_est_complet_meme_avec_des_frais_a_zero(delai):
    assert CLE not in _controle(delai, frais=0).b_manquer
