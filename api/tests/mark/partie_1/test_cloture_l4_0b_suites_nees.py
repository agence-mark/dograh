"""[.mark] L4-0b (coordinateur 04/12 13 h 42) : les suites réduites rouges de ``test_suites_tirees`` sur ``23861bc58``, après la fusion de L4-0, rejouées seules.

Même outillage que ``test_suites_tirees`` (``C.jouer`` à heure fixe ``C.OUVERTURE``), même juge (``combinaisons.py``). Une suite par test :
- E10 → G8+G6 · G32 · G32 : « mettez-en deux, et encore une margherita » ; « je répète » (refusé : un de plus ou le même ?) ; « je répète » encore. RC2 « l'article est perdu sans rien demander ».
- E4 → G11+G14 · G32 : « remplacez-la par une regina, on vide et on annule » ; « je répète ». RC2 « attendu 1 regina, réel 1 margherita ».
- E18 → G11 · G5+G24 : après le « oui » et un changement : « remplacez-la par une regina » ; « une margherita et une regina, non ». RC2 « effet du geste non déclaré ».
"""

from __future__ import annotations

import pytest

from api.tests.mark.partie_1 import combinaisons as C


@pytest.mark.parametrize("etat,suite", [
    ("E10", ("G8+G6", "G32", "G32")),
    ("E4", ("G11+G14", "G32")),
    ("E18", ("G11", "G5+G24")),
])
async def test_suite_nee_de_l4_0(faire_monde, monkeypatch, etat, suite):
    monde = await faire_monde("casa-italia")
    with C.horloge.remplacer(monde.base, C.OUVERTURE):
        r = await C.jouer(monde, monkeypatch, etat, suite)
    assert r.atteint, f"{etat} non atteint"
    assert r.joues == len(suite), r
    assert not r.fautes, r.fautes
