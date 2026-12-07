"""[.mark] Lot propreté, revue (point 7) : ``porte.A_FAIRE_DES_FAITS`` rend le texte du métier par TOUTES ses lectures, pas seulement ``[]``.

Exemple : le métier inscrit sa consigne « frais inconnus » ; un code qui lit ``.get("frais_inconnus")``, ``.items()``, ``.values()`` ou ``dict(...)`` doit lire la même, jamais le neutre.
"""

from __future__ import annotations

import pytest

from api.services.actions_communes import consignes_du_metier as C
from api.services.commande import porte

INSCRIT = "texte inscrit par le métier"


@pytest.fixture(autouse=True)
def _metier_inscrit():
    avant, averti = dict(C._DU_METIER), C._AVERTI
    C._DU_METIER[C.A_FAIRE_FRAIS_INCONNUS] = INSCRIT
    yield
    C._DU_METIER.clear()
    C._DU_METIER.update(avant)
    C._AVERTI = averti


def test_get_rend_le_texte_du_metier():
    assert porte.A_FAIRE_DES_FAITS["frais_inconnus"] == INSCRIT
    assert porte.A_FAIRE_DES_FAITS.get("frais_inconnus") == INSCRIT
    assert porte.A_FAIRE_DES_FAITS.get("fait_qui_n_existe_pas", "défaut") == "défaut"


def test_items_values_et_dict_rendent_le_texte_du_metier():
    assert dict(porte.A_FAIRE_DES_FAITS.items())["frais_inconnus"] == INSCRIT
    assert INSCRIT in list(porte.A_FAIRE_DES_FAITS.values())
    assert dict(porte.A_FAIRE_DES_FAITS)["frais_inconnus"] == INSCRIT
    assert C.NEUTRES[C.A_FAIRE_FRAIS_INCONNUS] not in list(porte.A_FAIRE_DES_FAITS.values())
