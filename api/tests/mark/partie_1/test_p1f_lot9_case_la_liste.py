"""[.mark] Plan final Partie 1, lot 9b, E9b-4 : ``la_liste`` vrai → la liste des allergènes de l'article (``signalement:"liste"``), sans aucun mot lu dans
``article`` ; sans ``article`` → ``ARGUMENT_INVALIDE`` et le fait ``{"manque":"article"}``, rendu tel quel par ``lire``.

Client « Quels allergènes dans la Reine ? » / ``lire(sujet="allergenes", article="Reine", la_liste=true)`` / les faits : le lait, le gluten.
"""

from __future__ import annotations

from api.tests.mark.partie_1.aides_lot9 import carte, fiche_de, lire

FICHES = {"Reine": fiche_de("Reine", signalements=["lait", "gluten"], ingredients=["jambon"])}


async def test_la_liste_rend_les_allergenes_de_l_article():
    faits = (await lire(carte(FICHES), sujet="allergenes", article="Reine", la_liste=True))["faits"]
    assert faits["signalement"] == "liste" and faits["presents"] == ["le lait", "le gluten"]


async def test_la_liste_sans_article_dit_ce_qui_manque():
    r = await lire(carte(FICHES), sujet="allergenes", la_liste=True)
    assert r["resultats"][0]["statut_du_module"] == "ARGUMENT_INVALIDE"
    assert r["faits"] == {"manque": "article"} and "a_faire" not in r
