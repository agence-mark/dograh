"""[.mark] Combinaisons, profondeur 1 : chaque geste depuis chaque état (découpé du fichier d'origine au lot 0 des trois modules)."""

from __future__ import annotations

import pytest

from api.tests.mark.partie_1 import combinaisons as C
from api.tests.mark.partie_1.combinaisons_rapport import ecrire, lignes

pytestmark = pytest.mark.combinaisons


@pytest.mark.parametrize("etat", C.ETATS)
async def test_profondeur_1(faire_monde, monkeypatch, etat):
    """Chaque geste, seul, depuis l'état ; les règles RC1 à RC15 après le geste. Un état non atteint n'est jamais compté vert."""
    monde = await faire_monde("casa-italia")
    resultats = [await C.jouer(monde, monkeypatch, etat, (code,)) for code in C.GESTES]
    ecrire(f"profondeur-1-{etat}", C.rapport(resultats, f"profondeur 1 depuis {etat}"))
    # Un état non atteint ÉCHOUE (Pierre 15) : jamais ``skip``, jamais compté vert ; sa recette est à corriger.
    assert resultats[0].atteint, f"{etat} non atteint par sa recette sur Casa Italia (jeudi midi ; E9 : jeudi 15 h)"
    assert not lignes(resultats), "\n".join(lignes(resultats))
