"""[.mark] Clôture lot 3 : la suite tirée rouge du 04/12 sur 0fccbecb0, rejouée seule (profondeur 1 de chaque pas, rapide).

E10 → G8+G6 · G32 : une livraison avec une margherita ; « en fait mettez-en deux, et encore une margherita normale » (une fiche) ; puis « je répète » (la même fiche au tour
suivant). RC2 disait « panier attendu {'P-PIZZAS-TOMATE-MARGHE': 3} / réel {'P-PIZZAS-TOMATE-MARGHE': 2} ». Même outillage que ``test_suites_tirees`` (``C.jouer`` à heure fixe
``C.OUVERTURE``), même juge.
"""

from __future__ import annotations

from api.tests.mark.partie_1 import combinaisons as C


async def test_e10_g8_g6_g32_rc2(faire_monde, monkeypatch):
    monde = await faire_monde("casa-italia")
    with C.horloge.remplacer(monde.base, C.OUVERTURE):
        r = await C.jouer(monde, monkeypatch, "E10", ("G8+G6", "G32"))
    assert r.atteint, "E10 non atteint"
    assert r.joues == 2, r
    assert not [f for f in r.fautes if f[1] == "RC2"], r.fautes
