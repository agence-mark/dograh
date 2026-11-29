"""[.mark] Plan final Partie 1, lot 9a (E9a-4, E9a-5) : ``lire.rubrique`` et ``lire.regime`` sont des listes fermées construites au décroché.

La rubrique est une catégorie de la carte de l'appel (lue sur la carte déjà chargée, aucune requête de plus) ; le régime est l'un de ceux du code (``LES_REGIMES``, une
constante) ; chaque liste finit par « autre ». ``contrat.py`` n'importe pas le métier : les listes lui arrivent par ``listes_du_contexte``.
"""

from __future__ import annotations

from api.db.bases_clients.restauration_carte import carte_du_restaurant
from api.db.bases_clients.restauration_commun import maintenant
from api.schemas import noms_reserves
from api.services.commande import contrat as K
from api.services.integrations.connectors.outil import propriete_json
from api.services.restauration import source_commande as S
from api.services.restauration.appel_et_memoire.appel import Lieu
from api.services.restauration.caisse.prises.prise_essai import PriseTest
from api.services.restauration.carte_et_allergenes.signalements import LES_REGIMES


def test_les_deux_listes_sont_nommees_et_reservees():
    assert K.LISTES["lire.rubrique"] == "commande_rubriques"
    assert K.LISTES["lire.regime"] == "commande_regimes"
    assert {"commande_rubriques", "commande_regimes"} <= noms_reserves.NOMS_RESERVES


def test_listes_du_contexte_range_les_rubriques_et_les_regimes_avec_autre():
    listes = K.listes_du_contexte(["emporter"], ["especes"], [], rubriques=["Pizzas", "Desserts"], regimes=["halal"])
    assert listes["commande_rubriques"] == ["Pizzas", "Desserts", "autre"]
    assert listes["commande_regimes"] == ["halal", "autre"]
    assert set(K.listes_du_contexte([], [], [])) >= {"commande_rubriques", "commande_regimes"}  # l'appel à trois reste valable


def test_le_modele_voit_les_deux_listes_fermees_de_l_appel():
    listes = K.listes_du_contexte([], [], [], rubriques=["Pizzas"], regimes=["halal"])
    cases = {p.nom: propriete_json(p, listes) for p in K.parametres_de_la_lecture()}
    assert cases["rubrique"]["enum"] == ["Pizzas", "autre"]
    assert cases["regime"]["enum"] == ["halal", "autre"]
    assert "enum" not in cases["contient"] and "enum" not in cases["la_liste"]


def test_les_rubriques_sont_les_categories_de_la_carte_sans_doublon():
    carte = {"categories": [{"nom": "Pizzas"}, {"nom": "Desserts"}, {"nom": "Pizzas"}, {"nom": " "}]}
    assert S.rubriques_de_la_carte(carte) == ["Pizzas", "Desserts"]


def test_les_regimes_proposes_sont_ceux_du_code():
    assert S.regimes_proposes() == [dit for dit, _ in LES_REGIMES]


async def test_le_chargement_de_l_appel_range_les_deux_listes(faire_monde):
    monde = await faire_monde("casa-italia")
    source = S.SourceClasseur(monde.c, Lieu(monde.base, monde.a, 1), nom_prise="test", prise=PriseTest())
    listes, _ = await source.charger_pour_l_appel()
    carte = await carte_du_restaurant(monde.c, monde.a, await maintenant(monde.c))  # la carte chargée de l'appel, avec son ordre
    attendues = S.rubriques_de_la_carte(carte)
    assert attendues and listes["commande_rubriques"] == [*attendues, "autre"]
    assert {"Pizzas base tomate", "Desserts", "Boissons"} <= set(listes["commande_rubriques"])  # écrites en dur : la carte de casa-italia, pas la fonction testée
    assert listes["commande_regimes"] == [*S.regimes_proposes(), "autre"]
