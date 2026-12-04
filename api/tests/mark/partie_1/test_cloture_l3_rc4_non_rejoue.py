"""[.mark] Clôture lot 3 : la suite tirée rouge du 04/12 sur dc74f834c, rejouée seule (profondeur 1 de chaque pas, rapide).

E16 → G19 · G22 · G24 · G31 : après G31 (la fiche du « non » rejouée dans le tour), RC4 disait « un « non » à « c'est bon ? » : le retour ne porte pas le fait
« version_d_avant_reste » ». Même outillage que ``test_suites_tirees`` (``C.jouer`` à heure fixe ``C.OUVERTURE``), même juge.
"""

from __future__ import annotations

from api.tests.mark.partie_1 import combinaisons as C


async def test_e16_g19_g22_g24_g31_rc4(faire_monde, monkeypatch):
    monde = await faire_monde("casa-italia")
    with C.horloge.remplacer(monde.base, C.OUVERTURE):
        r = await C.jouer(monde, monkeypatch, "E16", ("G19", "G22", "G24", "G31"))
    assert r.atteint, "E16 non atteint"
    assert not [f for f in r.fautes if f[1] == "RC4"], r.fautes
