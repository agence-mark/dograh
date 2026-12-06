"""[.mark] Plan final Partie 1, lot 9b, E9b-3 et points (d), (e), (g) de l'audit de 9a : ``rubrique`` remplie → seuls ses articles ; vide → toute la carte ;
``autre`` ou une valeur hors de la carte → toute la carte et ``rubrique_inconnue`` ; aucune racine lue, mais le même mot au singulier ou sans majuscule est la rubrique (« Pizza » est « Pizzas », coordinateur 05/12 20 h 44).

(d) une rubrique = toutes les catégories de ce nom (comparé sans espace ni casse, et au singulier comme au pluriel). (e) une catégorie nommée « Autre » se lit par son nom ; la valeur fermée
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


@pytest.mark.parametrize("valeur", ["autre", "Boissons", "Pâtes"])
async def test_autre_ou_une_valeur_hors_de_la_carte_rend_toute_la_carte_et_le_dit(valeur):
    faits = (await lire(carte(), sujet="carte", rubrique=valeur))["faits"]
    assert faits["rubriques"] == TOUTES and faits["rubrique_inconnue"] is True


async def test_pizza_au_singulier_est_la_rubrique_pizzas():
    """Attendu changé par décision (coordinateur 05/12 20 h 44, L4-9 rubrique reconnue) : « Pizza » était hors de la carte (« aucune racine lue ») ; c'est le même mot que
    « Pizzas », la rubrique est retenue. Remplace la valeur ``Pizza`` du test ci-dessus, où « Pâtes » garde un mot sans rapport."""
    faits = (await lire(carte(), sujet="carte", rubrique="Pizza"))["faits"]
    assert faits["rubriques"] == [TOUTES[0]] and "rubrique_inconnue" not in faits


@pytest.mark.parametrize("valeur", ["dessert", "DESSERT", "desserts", " Desserts "])
async def test_le_meme_mot_au_singulier_ou_sans_majuscule_lit_la_rubrique(valeur):
    """Coordinateur 05/12 20 h 44 (L4-9, rubrique reconnue) : même mot sans majuscule ou au singulier, ce n'est pas deviner : la carte de la rubrique, rien d'inconnu."""
    faits = (await lire(carte(), sujet="carte", rubrique=valeur))["faits"]
    assert faits["rubriques"] == [TOUTES[1]] and "rubrique_inconnue" not in faits


async def test_un_mot_sans_rapport_reste_inconnu():
    """Coordinateur 05/12 20 h 44 : « pâtes » n'a rien à voir avec une rubrique : toute la carte, et le fait le dit."""
    faits = (await lire(carte(), sujet="carte", rubrique="pâtes"))["faits"]
    assert faits["rubriques"] == TOUTES and faits["rubrique_inconnue"] is True


async def test_le_meme_mot_au_singulier_limite_la_recherche_par_ingredient():
    """Coordinateur 05/12 20 h 44, ``chercher_par_ingredient`` : « pizza » est la rubrique Pizzas, rien d'inconnu."""
    faits = (await lire(carte(), sujet="carte", contient="champignons", rubrique="pizza"))["faits"]
    assert faits["articles"] == ["Reine", "Forestière"] and "rubrique_inconnue" not in faits


async def test_le_meme_mot_au_singulier_limite_le_sans_allergene():
    """Coordinateur 05/12 20 h 44, ``_chercher_ce_qui_est_sans`` : « pizza » limite aux Pizzas (la Salade de fruits, sans lait, n'y est pas)."""
    faits = (await lire(carte(), sujet="allergenes", a_eviter="lait", rubrique="pizza"))["faits"]
    assert faits["categories"] == ["Pizzas"] and faits["sans"] == ["Marinara"] and "rubrique_inconnue" not in faits


async def test_le_meme_mot_au_singulier_limite_le_regime():
    """Coordinateur 05/12 20 h 44, ``_regime_du_catalogue`` : « dessert » limite aux Desserts (la Forestière, végétarienne, n'y est pas)."""
    faits = (await lire(carte(), sujet="allergenes", regime="végétarien", rubrique="dessert"))["faits"]
    assert faits["articles"] == ["Tiramisu", "Salade de fruits"] and "rubrique_inconnue" not in faits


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


@pytest.mark.parametrize("valeur", ["pate", "Pates", "PÂTE", "pâtes"])
async def test_le_meme_mot_sans_accent_est_la_rubrique_pates(valeur):
    """Faible L4-9 (audit 3) : l'accent n'est pas une devinette, même famille que « pizza » et « Pizzas » (coordinateur 05/12 20 h 44) : « pate » lit la rubrique « Pâtes »,
    rien d'inconnu."""
    source = CarteDuLot9([*[dict(a) for a in CARTE], article("Carbonara", "Pâtes", ingredients=["lardons"])])
    faits = (await lire(source, sujet="carte", rubrique=valeur))["faits"]
    assert faits["rubriques"] == [{"nom": "Pâtes", "articles": ["Carbonara"]}] and "rubrique_inconnue" not in faits
