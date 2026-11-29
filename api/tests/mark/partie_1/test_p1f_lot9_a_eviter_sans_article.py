"""[.mark] Plan final Partie 1, lot 9b, E9b-2 et point (c) de l'audit de 9a : ``a_eviter`` rempli sans ``article`` → la recherche « sans » dans la rubrique,
sans découpe du texte (``_SANS``) : un allergène → ``_chercher_ce_qui_est_sans`` ; autre chose → ``chercher_par_ingredient(contient=False)``.

Client « Une pizza sans lactose, c'est possible ? » / ``lire(sujet="allergenes", a_eviter="lait", rubrique="Pizzas")`` / les faits : la Marinara.
Point (c) : le modèle met « porc » dans ``a_eviter`` au lieu de ``regime="sans porc"`` : la liste des ingrédients ne prouve jamais qu'un article est sans porc
(le jambon de la Reine n'y est pas écrit « porc ») ; les faits disent, comme le chemin du régime, que rien n'est garanti, jamais « la Reine est sans porc ».
"""

from __future__ import annotations

import pytest

from api.tests.mark.partie_1.aides_lot9 import carte, lire


async def test_un_allergene_a_eviter_se_cherche_dans_la_rubrique():
    faits = (await lire(carte(), sujet="allergenes", a_eviter="lait", rubrique="Pizzas"))["faits"]
    assert (faits["recherche"], faits["code"], faits["categories"]) == ("sans", "lait", ["Pizzas"])
    assert faits["sans"] == ["Marinara"] and faits["contiennent"] == 2


async def test_sans_rubrique_toute_la_carte():
    faits = (await lire(carte(), sujet="allergenes", a_eviter="lait"))["faits"]
    assert faits["categories"] == [] and faits["sans"] == ["Marinara", "Salade de fruits"]


async def test_autre_chose_qu_un_allergene_se_cherche_par_ingredient():
    faits = (await lire(carte(), sujet="allergenes", a_eviter="oignons", rubrique="Pizzas"))["faits"]
    assert (faits["recherche"], faits["chose"], faits["contient"]) == ("ingredient", "oignons", False)
    assert faits["articles"] == ["Reine", "Marinara", "Forestière"]


# Audit de 9b, B1 : un mot d'un régime CONTENU dans la chose (mots entiers, casse et accents normalisés, avec les autres noms que ``LES_REGIMES`` connaît :
# vegan, kasher, cacher) rend « inconnu », jamais la Reine (jambon) « sans ». Avant la reprise, « sans porc », « viande de porc », « vegan » la promettaient.
@pytest.mark.parametrize("mot", ["porc", "du porc", "viande", "halal", "sans porc", "viande de porc", "porc et boeuf", "Sans Porc", "vegan", "kasher", "Végétarien", "végétarienne", "végétariennes", "végétalienne", "végane", "vegetarienne", "vegetariennes", "vegetalienne", "vegane"])
async def test_un_mot_d_un_regime_dans_a_eviter_ne_rend_aucun_article_garanti(mot):
    faits = (await lire(carte(), sujet="allergenes", a_eviter=mot, rubrique="Pizzas"))["faits"]
    assert faits["recherche"] == "ingredient" and faits["articles"] == [] and faits["inconnus"] == 3
    assert "regime" not in faits and "etiquete" not in faits  # aucun chemin du régime sans la case ``regime`` (E9b-6)


@pytest.mark.parametrize("mot", ["oignons", "porcini"])
async def test_un_vrai_ingredient_garde_la_recherche_sans(mot):
    """Contre-cas de B1 : un ingrédient qui n'est pas un mot d'un régime (même s'il en contient les lettres : « porcini ») garde la recherche « sans »."""
    faits = (await lire(carte(), sujet="allergenes", a_eviter=mot, rubrique="Pizzas"))["faits"]
    assert faits["recherche"] == "ingredient" and faits["inconnus"] == 0 and faits["articles"], faits
