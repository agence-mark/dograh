"""[.mark] Combinaisons longues : profondeur 2, fusions de deux, suites tirées : avant chaque déploiement (découpé du fichier d'origine au lot 0 des trois modules)."""

from __future__ import annotations

import os

import pytest

from api.tests.mark.partie_1 import combinaisons as C
from api.tests.mark.partie_1.combinaisons_rapport import GRAINE, ecrire, lignes

pytestmark = pytest.mark.combinaisons


@pytest.mark.combinaisons_longues
@pytest.mark.parametrize("etat", C.ETATS)
async def test_profondeur_2(faire_monde, monkeypatch, etat):
    monde = await faire_monde("casa-italia")
    codes = list(C.GESTES)
    resultats = [await C.jouer(monde, monkeypatch, etat, (a, b)) for a in codes for b in codes]
    ecrire(f"profondeur-2-{etat}", C.rapport(resultats, f"profondeur 2 depuis {etat}"))
    assert resultats[0].atteint, f"{etat} non atteint"
    assert not lignes(resultats), "\n".join(lignes(resultats)[:60])


@pytest.mark.combinaisons_longues
@pytest.mark.parametrize("etat", C.ETATS)
async def test_fusions_de_deux(faire_monde, monkeypatch, etat):
    monde = await faire_monde("casa-italia")
    codes = [g.code for g in C.FUSIONNABLES]
    resultats = [await C.jouer(monde, monkeypatch, etat, (f"{a}+{b}",)) for i, a in enumerate(codes) for b in codes[i + 1:]]
    ecrire(f"fusions-{etat}", C.rapport(resultats, f"deux gestes fusionnés depuis {etat}"))
    assert resultats[0].atteint, f"{etat} non atteint"
    assert not lignes(resultats), "\n".join(lignes(resultats)[:60])


@pytest.mark.combinaisons_longues
async def test_suites_tirees(faire_monde, monkeypatch):
    """2 000 suites de 6 gestes, graine écrite ; chaque suite rouge est réduite à la plus courte qui reste rouge (gardée au rapport comme cas fixe). T47 : à heure fixe
    (``C.OUVERTURE``), le résultat ne dépend plus de l'heure du lancement."""
    monde = await faire_monde("casa-italia")
    resultats, reduites = [], []
    with C.horloge.remplacer(monde.base, C.OUVERTURE):
        for etat, suite in C.tirer(GRAINE, int(os.environ.get("MARK_NOMBRE_DE_SUITES", "2000")), 6):
            r = await C.jouer(monde, monkeypatch, etat, suite)
            resultats.append(r)
            if r.fautes and len(reduites) < 25:
                reduites.append(await C.reduire(monde, monkeypatch, r))
    ecrire("suites-tirees", {**C.rapport(resultats, "suites tirées", GRAINE), "reduites": lignes(reduites)})
    assert not lignes(resultats), "\n".join(lignes(reduites)[:60])
