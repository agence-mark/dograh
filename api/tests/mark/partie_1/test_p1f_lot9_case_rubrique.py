"""[.mark] Plan final Partie 1, lot 9b, E9b-3 et points (d), (e), (g) de l'audit de 9a : ``rubrique`` remplie → seuls ses articles ; vide → toute la carte ;
``autre`` ou une valeur hors de la carte → toute la carte et ``rubrique_inconnue`` ; aucune racine lue (« Pizza » n'est pas « Pizzas »).

(d) une rubrique = toutes les catégories de ce nom (comparé sans espace ni casse). (e) une catégorie nommée « Autre » se lit par son nom ; la valeur fermée
``autre`` (exactement) reste « hors de la liste ». (g) sans liste au contexte la case devient un texte libre : un texte hors de la carte est dit inconnu, jamais deviné.

Client « Qu'est-ce que vous avez comme desserts ? » / ``lire(sujet="carte", rubrique="Desserts")`` / les faits : Tiramisu, Salade de fruits.
"""

from __future__ import annotations

import pytest

from api.tests.mark.partie_1.aides_lot9 import CARTE, CarteDuLot9, article, carte, lire

TOUTES = [{"nom": "Pizzas", "articles": ["Reine", "Marinara", "Forestière"]}, {"nom": "Desserts", "articles": ["Tiramisu", "Salade de fruits"]}]


async def test_la_rubrique_rend_ses_seuls_articles():
    faits = (await lire(carte(), sujet="carte", rubrique="Desserts"))["faits"]
    assert faits["rubriques"] == [TOUTES[1]] and "rubrique_inconnue" not in faits


async def test_sans_rubrique_toute_la_carte():
    faits = (await lire(carte(), sujet="carte"))["faits"]
    assert faits["rubriques"] == TOUTES and "rubrique_inconnue" not in faits


@pytest.mark.parametrize("valeur", ["autre", "Boissons", "Pizza"])
async def test_autre_ou_une_valeur_hors_de_la_carte_rend_toute_la_carte_et_le_dit(valeur):
    faits = (await lire(carte(), sujet="carte", rubrique=valeur))["faits"]
    assert faits["rubriques"] == TOUTES and faits["rubrique_inconnue"] is True


async def test_la_rubrique_seule_avec_un_autre_sujet_lit_la_carte_de_la_rubrique():
    assert (await lire(carte(), sujet="article", rubrique="Desserts"))["faits"]["rubriques"] == [TOUTES[1]]


async def test_deux_categories_du_meme_nom_sont_une_rubrique():
    source = CarteDuLot9([*[dict(a) for a in CARTE], article("Calzone", " pizzas", ingredients=["champignons"])])
    faits = (await lire(source, sujet="carte", rubrique="Pizzas"))["faits"]
    assert [r["articles"] for r in faits["rubriques"]] == [["Reine", "Marinara", "Forestière"], ["Calzone"]]
    trouves = (await lire(source, sujet="carte", contient="champignons", rubrique="Pizzas"))["faits"]["articles"]
    assert trouves == ["Reine", "Forestière", "Calzone"]


async def test_une_categorie_nommee_autre_ne_se_confond_pas_avec_la_valeur_fermee():
    source = CarteDuLot9([*[dict(a) for a in CARTE], article("Café", "Autre", ingredients=["café"])])
    faits = (await lire(source, sujet="carte", rubrique="Autre"))["faits"]
    assert faits["rubriques"] == [{"nom": "Autre", "articles": ["Café"]}] and "rubrique_inconnue" not in faits
    faits = (await lire(source, sujet="carte", rubrique="autre"))["faits"]
    assert len(faits["rubriques"]) == 3 and faits["rubrique_inconnue"] is True
