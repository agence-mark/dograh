"""[.mark] Clôture lot 4 : les suites réduites rouges de ``test_suites_tirees`` sur ``3569fc1ec`` (rejeu du 04/12 16 h 59), rejouées seules.

Même outillage que ``test_suites_tirees`` (``C.jouer`` à heure fixe ``C.OUVERTURE``), même juge (``combinaisons.py``). Une suite par test :
- E18 → G11 · G7+G24 : commande enregistrée, quantité changée à deux ; « remplacez-la par une regina » ; « enlevez la première, non ». RC2 « effet du geste non déclaré ».
- E2 → G6 · G31 · G13 : livraison, panier vide ; « encore une margherita normale » ; la même fiche rejouée dans le tour ; « annulez tout ». RC6 « trois fois la même chose ».
"""

from __future__ import annotations

import pytest

from api.tests.mark.partie_1 import combinaisons as C


@pytest.mark.parametrize("etat,suite", [
    ("E18", ("G11", "G7+G24")),
    ("E2", ("G6", "G31", "G13")),
])
async def test_suite_rouge_sur_3569(faire_monde, monkeypatch, etat, suite):
    monde = await faire_monde("casa-italia")
    with C.horloge.remplacer(monde.base, C.OUVERTURE):
        r = await C.jouer(monde, monkeypatch, etat, suite)
    assert r.atteint, f"{etat} non atteint"
    assert r.joues == len(suite), r
    assert not r.fautes, r.fautes
