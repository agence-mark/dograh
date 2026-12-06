"""[.mark] Plan final Partie 1, lot 9b, E9b-8 et points (f), (g) de l'audit de 9a : ``regime`` rempli → le chemin du régime (sans article
``_regime_du_catalogue``, limité à la rubrique ; avec article ``_regime_dit``) ; ``autre`` → renvoi au restaurant (D22).

(f) la valeur de la case se lie à son étiquette (``CODE_DU_REGIME``) par égalité exacte, jamais par l'expression de ``regime_dit`` : la source qui les donne
n'est plus lue. (g) sans liste au contexte la case est un texte libre : une valeur hors de ``LES_REGIMES`` est dite inconnue (``regime_inconnu``), jamais devinée.

Client « Vous avez des desserts végétariens ? » / ``lire(sujet="allergenes", regime="végétarien", rubrique="Desserts")`` / les faits : Tiramisu, Salade de fruits.
"""

from __future__ import annotations

import pytest

from api.tests.mark.partie_1.aides_lot9 import CARTE, CarteDuLot9, carte, fiche_de, lire

FICHES = {"Tiramisu": fiche_de("Tiramisu", signalements=["lait"], ingredients=["mascarpone"], regimes=["vegetarien"])}


class SansLectureDuRegime(CarteDuLot9):
    def regime_dit(self, texte):
        raise AssertionError("le régime vient de la case, jamais d'un texte lu")

    def regime_code(self, texte):
        raise AssertionError("le régime vient de la case, jamais d'un texte lu")


async def test_un_regime_sans_article_rend_les_articles_etiquetes_de_la_rubrique():
    faits = (await lire(carte(), sujet="allergenes", regime="végétarien", rubrique="Desserts"))["faits"]
    assert (faits["recherche"], faits["regime"], faits["renseigne"]) == ("sans", "végétarien", True)
    assert faits["articles"] == ["Tiramisu", "Salade de fruits"] and faits["autres_a_confirmer"] is True


async def test_un_regime_sans_rubrique_toute_la_carte():
    assert (await lire(carte(), sujet="carte", regime="végétarien"))["faits"]["articles"] == ["Forestière", "Tiramisu", "Salade de fruits"]


async def test_un_regime_avec_article_lit_l_etiquette_de_l_article():
    faits = (await lire(carte(FICHES), sujet="allergenes", regime="végétarien", article="Tiramisu"))["faits"]
    assert faits == {"article": "Tiramisu", "regime": "végétarien", "etiquete": True}


@pytest.mark.parametrize("valeur", ["autre", "vegan", "Végétarien"])
async def test_autre_ou_une_valeur_hors_de_la_liste_renvoie_au_restaurant(valeur):
    faits = (await lire(carte(), sujet="allergenes", regime=valeur))["faits"]
    assert faits["signalement"] == "renvoye_au_restaurant" and faits["equipe_confirme"] is True
    assert faits["regime_inconnu"] is True and "articles" not in faits and "etiquete" not in faits


async def test_le_regime_se_lie_a_son_etiquette_sans_lire_de_texte():
    source = SansLectureDuRegime([dict(a) for a in CARTE], FICHES)
    assert (await lire(source, sujet="allergenes", regime="végétalien"))["faits"]["articles"] == ["Salade de fruits"]
    assert (await lire(source, sujet="allergenes", regime="végétarien", article="Tiramisu"))["faits"]["etiquete"] is True
