"""[.mark] Tranche « allergies » du mini audit de Pierre (30/11, points 2 et 3) : la recherche par ``a_eviter`` sans article.

Point 2 : une chose hors des quatorze allergènes (« kiwi ») garde la recherche par ingrédient mais rend le fait ``a_confirmer_par_l_equipe`` (le même fait que pour un
article précis, A4) : le code donne le fait, le modèle dit les mots.
Point 3 : le réglage « allergies renvoyées au restaurant » est lu avant toute recherche par ``a_eviter`` : ``renvoye_au_restaurant``, aucun article rendu.

Client « Vous avez quoi sans kiwi ? Je suis allergique. » / ``lire(sujet="allergenes", a_eviter="kiwi")`` / le fait : à confirmer par l'équipe (l'agent le passe au restaurant).
"""

from __future__ import annotations

import pytest

from api.tests.mark.partie_1.aides_lot9 import CARTE, CarteDuLot9, carte, lire


class CarteQuiRenvoie(CarteDuLot9):
    """Une carte dont le restaurant renvoie toute question d'allergène vers lui (D22)."""

    async def regles_d_information(self):
        return {"allergies_renvoyees_au_restaurant": True}


def carte_qui_renvoie() -> CarteQuiRenvoie:
    return CarteQuiRenvoie([dict(a) for a in CARTE])


async def test_une_chose_hors_des_quatorze_garde_la_recherche_et_reste_a_confirmer():
    faits = (await lire(carte(), sujet="allergenes", a_eviter="kiwi"))["faits"]
    assert (faits["recherche"], faits["chose"], faits["contient"]) == ("ingredient", "kiwi", False)
    assert faits["a_confirmer_par_l_equipe"] is True


async def test_sans_oignons_garde_sa_liste():
    faits = (await lire(carte(), sujet="allergenes", a_eviter="oignons", rubrique="Pizzas"))["faits"]
    assert faits["articles"] == ["Reine", "Marinara", "Forestière"] and faits["inconnus"] == 0


async def test_un_allergene_reconnu_reste_comme_avant_reglage_eteint():
    faits = (await lire(carte(), sujet="allergenes", a_eviter="lait", rubrique="Pizzas"))["faits"]
    assert (faits["recherche"], faits["sans"], faits["contiennent"]) == ("sans", ["Marinara"], 2)
    assert "a_confirmer_par_l_equipe" not in faits and "signalement" not in faits


@pytest.mark.parametrize("mot", ["lait", "kiwi", "oignons"])
async def test_reglage_allume_le_renvoi_passe_avant_toute_recherche(mot):
    faits = (await lire(carte_qui_renvoie(), sujet="allergenes", a_eviter=mot))["faits"]
    assert faits["signalement"] == "renvoye_au_restaurant" and faits["equipe_confirme"] is True
    assert not {"sans", "articles", "recherche", "contiennent"} & faits.keys()


async def test_reglage_allume_ne_change_pas_la_recherche_par_ingredient_ni_la_rubrique():
    """Le voisin : la case ``contient`` (« avec du kiwi ») n'est pas une recherche d'allergie, elle ne bouge pas."""
    faits = (await lire(carte_qui_renvoie(), sujet="allergenes", contient="champignons", rubrique="Pizzas"))["faits"]
    assert faits["recherche"] == "ingredient" and faits["articles"] == ["Reine", "Forestière"]
