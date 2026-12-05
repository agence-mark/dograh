"""[.mark] L4-7 (ajout du coordinateur, 05/12 06 h 45) : le geste G37 (« non non, juste ça » : refus sec et case ``presse``, L4-6) fusionné avec un autre geste.

Rouges trouvés par les tests longs (``test_combinaisons_longues.py::test_fusions_de_deux`` [E4], [E13], [E15]) : « E4 → G11+G37 RC2 : effet du geste sur le panier
non déclaré ». La case ``presse`` coupe la vente et ne touche jamais au panier (décision 11 d'Evan, V-1, F13 « refus sec ou client pressé ») : sans question en attente,
G37 ne répond à rien ; l'effet de l'autre geste sur le panier reste le seul. Un test court (jamais les tests longs) : chaque geste fusionnable fusionné avec G37,
depuis les trois états des rouges.
"""

from __future__ import annotations

import pytest

from api.tests.mark.partie_1 import combinaisons as C
from api.tests.mark.partie_1.combinaisons_rapport import lignes

pytestmark = pytest.mark.combinaisons


@pytest.mark.parametrize("etat", ["E4", "E13", "E15"])
async def test_g37_fusionne_garde_l_effet_de_l_autre_geste(faire_monde, monkeypatch, etat):
    """Client « Remplacez-la par une regina, non non, juste ça. » (aucune question en attente) : la regina remplace la margherita, la vente est coupée ; le juge déclare
    cet effet (RC2), et toute la famille : G37 avec chaque geste fusionnable."""
    monde = await faire_monde("casa-italia")
    resultats = [await C.jouer(monde, monkeypatch, etat, (f"{code}+G37",)) for code in [g.code for g in C.FUSIONNABLES] if code != "G37"]
    assert resultats[0].atteint, f"{etat} non atteint"
    assert not lignes(resultats), "\n".join(lignes(resultats)[:40])
