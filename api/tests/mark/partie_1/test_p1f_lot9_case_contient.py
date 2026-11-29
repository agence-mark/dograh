"""[.mark] Plan final Partie 1, lot 9b, E9b-1 : ``contient`` rempli sans ``article`` → la recherche par ingrédient, dans la rubrique, même avec ``sujet=carte``
(le trou de ``lire.py:33`` : la carte entière partait avant le crochet).

Client « Vous avez une pizza avec des champignons ? » / ``lire(sujet="carte", contient="champignons", rubrique="Pizzas")`` / les faits : la Reine et la Forestière.
"""

from __future__ import annotations

from api.tests.mark.partie_1.aides_lot9 import carte, lire


async def test_contient_sans_article_cherche_par_ingredient_meme_avec_sujet_carte():
    r = await lire(carte(), sujet="carte", contient="champignons", rubrique="Pizzas")
    faits = r["faits"]
    assert r["statut"] == "LU" and r["resultats"][0]["statut_du_module"] == "OK"
    assert (faits["recherche"], faits["chose"], faits["contient"]) == ("ingredient", "champignons", True)
    assert faits["articles"] == ["Reine", "Forestière"] and faits["inconnus"] == 0


async def test_contient_ne_cherche_que_dans_la_rubrique_et_partout_sans_elle():
    assert (await lire(carte(), sujet="carte", contient="kiwi", rubrique="Pizzas"))["faits"]["articles"] == []
    assert (await lire(carte(), sujet="article", contient="kiwi"))["faits"]["articles"] == ["Salade de fruits"]
