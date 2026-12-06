"""[.mark] L4-0, reprise (coordinateur 04/12 12 h 44, T34 de Pierre 27/11 10 h 49 : comparaison sur les articles seuls) : la fiche qui recommence, redite au tour suivant.

E10 → G12+G1 · G32 : une livraison avec une margherita ; « on recommence tout, une regina normale » (une fiche, le vidage confirmé) ; puis « je répète » (la même fiche au tour
suivant). Client « On recommence tout, une regina. » … « On recommence tout, une regina. » / Agent « Une deuxième regina, ou c'était la même ? » : la fiche redite est refusée
(``fiche_identique_au_tour_d_avant``), rien n'est vidé ni ajouté, le modèle demande. Même outillage que ``test_suites_tirees`` (``C.jouer`` à heure fixe ``C.OUVERTURE``), même juge.
"""

from __future__ import annotations

from api.tests.mark.partie_1 import combinaisons as C


async def test_e10_g12_g1_g32_la_fiche_qui_recommence_redite_est_refusee(faire_monde, monkeypatch):
    monde = await faire_monde("casa-italia")
    with C.horloge.remplacer(monde.base, C.OUVERTURE):
        r = await C.jouer(monde, monkeypatch, "E10", ("G12+G1", "G32"))
    assert r.atteint, "E10 non atteint"
    assert r.joues == 2, r
    assert not r.fautes, r.fautes
