"""Faibles du lot 4 (L4-7, L4-rouges-3) : le registre des questions et le panier lisent aussi l'ancien format d'un appel ouvert pendant un déploiement.

| Test | Case |
|---|---|
| ``test_lignes_prises_depuis_lit_l_ancien_format_en_liste`` | L4-7 (audit 2), ``registre.py`` : ``lignes_avant`` gardé en liste par un appel ouvert avant le déploiement |
| ``test_numero_donne_ou_seulement_brule`` | Q-N14 (1) : un numéro donné est périmé ; un numéro seulement brûlé par un refus ne l'est pas |
"""
from __future__ import annotations

from api.services.actions_communes import registre_des_questions as RQ
from api.services.commande import panier as P


def test_lignes_prises_depuis_lit_l_ancien_format_en_liste():
    """Un appel ouvert avant le déploiement garde ``lignes_avant`` en liste de numéros (l'ancien format) : la question de vente se juge sans planter. Client « Une
    margherita. » (ligne 1) / Agent propose un Coca / Client « Oui. » : la ligne 2 est la seule prise, la ligne 1 reste ce qu'elle était."""
    p = {"lignes": [{"n": 1, "nom": "Margherita", "quantite": 1}, {"n": 2, "nom": "Coca", "quantite": 1}]}
    assert [l["n"] for l in P.lignes_prises_depuis(p, [1])] == [2]
    assert [l["n"] for l in P.lignes_prises_depuis(p, {"1": 1})] == [2]  # le format d'aujourd'hui, inchangé


def test_numero_donne_ou_seulement_brule():
    """Q-N14 (1) : « Q-1 » est donné à la première question (une réponse qui le cite est périmée) ; « Q-7 » n'a été que brûlé par un refus (jamais donné : sa forme est jugée)."""
    p: dict = {}
    assert RQ.numero(p, "objet-a") == "Q-1"
    RQ.bruler_le_numero(p, "Q-7")
    assert RQ.numero_deja_donne(p, "Q-1") is True
    assert RQ.numero_deja_donne(p, "Q-7") is False and RQ.numero_deja_donne(p, "Q-99") is False
    assert RQ.numero(p, "objet-b") == "Q-8"  # le numéro brûlé n'est jamais redonné
