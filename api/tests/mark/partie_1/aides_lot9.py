"""[.mark] Plan final Partie 1, lot 9b : les aides communes des tests de la lecture par cases (une carte d'essai sans réseau, et ``lire`` joué avec le métier branché).

La carte d'essai porte des catégories nommées comme une vraie carte (« Pizzas », « Desserts ») ; ``carte_a_lire`` rend ses rubriques (``voir_la_carte``) ; les régimes
étiquetés se lisent dans ``regimes`` de chaque article (comme le catalogue de la restauration).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from api.services.commande import lire as L
from api.services.modules import crochets
from api.services.restauration.carte_et_allergenes import signalements as SIG
from api.tests.mark.partie_1.aides_signal import Carte, article_de_carte

REGLES = SimpleNamespace()


def panier() -> dict[str, Any]:
    return {"mode": "sur_place", "lignes": []}


def article(nom: str, categorie: str, *, signalements: list[str] | None = None, ingredients: list[str] | None = None, regimes: list[str] | None = None) -> dict[str, Any]:
    return {**article_de_carte(nom, signalements, ingredients, categorie=categorie), "regimes": regimes}


class CarteDuLot9(Carte):
    """La carte d'essai, plus ce que ``voir_la_carte`` lit (les rubriques, dans l'ordre des articles) ; une fiche par nom d'article ; le régime lu dans un texte comme la vraie
    source (``signalements.regime_dit``) : l'ancien routage qui lisait « halal » dans un texte s'y verrait."""

    def regime_dit(self, texte):
        return SIG.regime_dit(texte)

    def regime_code(self, texte):
        return SIG.regime_code(texte)

    def __init__(self, articles: list[dict[str, Any]], fiches: dict[str, dict[str, Any]] | None = None):
        super().__init__(articles)
        self.fiches = fiches or {}

    async def carte_a_lire(self, mode):
        rubriques: dict[str, list[str]] = {}
        for a in self.articles:
            rubriques.setdefault(a["categorie"], []).append(a["nom"])
        return {"rubriques": [{"nom": n, "articles": noms} for n, noms in rubriques.items()]}

    async def article(self, nom, mode):
        return self.fiches.get(nom)


def fiche_de(nom: str, *, signalements: list[str] | None = None, ingredients: list[str] | None = None, regimes: list[str] | None = None) -> dict[str, Any]:
    return {"nom": nom, "ingredients": ingredients or [], "signalements": None if signalements is None else [{"code": c} for c in signalements],
            "declinaisons": [], "groupes": [], "regimes": regimes, "signalements_libelles": {"lait": "le lait", "gluten": "le gluten"}}


CARTE = [
    article("Reine", "Pizzas", signalements=["lait", "gluten"], ingredients=["jambon", "champignons"]),
    article("Marinara", "Pizzas", signalements=["gluten"], ingredients=["tomate", "ail"]),
    article("Forestière", "Pizzas", signalements=["lait", "gluten"], ingredients=["champignons", "crème"], regimes=["vegetarien"]),
    article("Tiramisu", "Desserts", signalements=["lait", "oeufs"], ingredients=["mascarpone", "café"], regimes=["vegetarien"]),
    article("Salade de fruits", "Desserts", signalements=[], ingredients=["fraise", "kiwi"], regimes=["vegetalien", "vegetarien"]),
]


def carte(fiches: dict[str, dict[str, Any]] | None = None) -> CarteDuLot9:
    return CarteDuLot9([dict(a) for a in CARTE], fiches)


async def lire(source: Any, **arguments: Any) -> dict[str, Any]:
    """``lire`` de la commande, tel que la porte l'appelle (le dictionnaire des cases), avec le métier branché comme au démarrage."""
    crochets.au_demarrage()
    return await L.lire(source, panier(), REGLES, arguments)
