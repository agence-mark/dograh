"""[.mark] Plan final Partie 1, lot 9b, E9b-6 : aucun mot de ``article`` ni de ``a_eviter`` ne change la branche suivie. « pizzas sans lait » se cherche comme
« pizzas » (un nom d'article), « halal » dans ``a_eviter`` ne mène jamais au chemin du régime : seule la case ``regime`` y mène.

Client « Vous avez du halal ? » / le modèle met « halal » dans ``a_eviter`` / les faits ne disent aucun article halal (ni étiqueté, ni du catalogue).
"""

from __future__ import annotations

import pytest

from api.tests.mark.partie_1.aides_lot9 import carte, fiche_de, lire

FICHES = {"Reine": fiche_de("Reine", signalements=["lait"], ingredients=["jambon"], regimes=["halal"])}


@pytest.mark.parametrize("avec_des_mots, nom_seul", [("pizzas sans lait", "pizzas"), ("une pizza avec des champignons", "une pizza"), ("pizzas végétariennes", "pizzas")])
async def test_les_mots_de_l_article_ne_changent_pas_la_branche(avec_des_mots, nom_seul):
    a = await lire(carte(FICHES), sujet="article", article=avec_des_mots)
    b = await lire(carte(FICHES), sujet="article", article=nom_seul)
    assert (a["resultats"][0]["statut_du_module"], a["faits"]) == (b["resultats"][0]["statut_du_module"], b["faits"])
    assert "recherche" not in a["faits"]


async def test_halal_dans_a_eviter_sans_article_n_est_pas_le_chemin_du_regime():
    faits = (await lire(carte(FICHES), sujet="allergenes", a_eviter="halal"))["faits"]
    assert "regime" not in faits and faits.get("recherche") == "ingredient"


async def test_halal_dans_a_eviter_avec_article_n_est_pas_le_chemin_du_regime():
    faits = (await lire(carte(FICHES), sujet="allergenes", article="Reine", a_eviter="halal"))["faits"]
    assert "regime" not in faits and "etiquete" not in faits and faits["article"] == "Reine"
