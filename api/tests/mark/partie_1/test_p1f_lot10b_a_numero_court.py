"""[.mark] Lot 10B-a (X21 socle) : le numéro court dit au client part en caisse (``collection_code``), pour que le ticket porte le même.

Mini-dialogue : le client dit « C'est la commande L12, vous l'avez ? » : en caisse, le ticket HubRise porte L12.

| Test | Ce qu'il prouve |
|---|---|
| ``test_numero_court_part_en_caisse`` | la commande qui porte ``numero_court`` envoie ``collection_code`` (même champ que la demande enregistrée 310) ; sans numéro court, aucune clé ; ``private_ref`` reste notre numéro ; la caisse de démo garde le numéro comme HubRise |
"""

from __future__ import annotations

import json
from pathlib import Path

from api.services.restauration.caisse.caisse_demo.moteur import _ordre_complet
from api.services.restauration.caisse.prises import hubrise_traduction as ht

REPONSES = Path(__file__).parent.parent / "reponses_hubrise" / "10b"


def _commande(**plus) -> dict:
    base = {
        "numero": "mark-10b-L12", "mode": "emporter", "client": {"prenom": "Essai 10B"},
        "lignes": [{"code_caisse": "REINE-S", "nom": "Reine (Test)", "prix_unitaire": 1250, "quantite": 1}],
    }
    return {**base, **plus}


def test_numero_court_part_en_caisse():
    enregistree = json.loads((REPONSES / "310-numero-court.json").read_text(encoding="utf-8"))
    corps = ht.commande_vers_hubrise(_commande(numero_court="L12"))
    assert corps["collection_code"] == enregistree["demande"]["corps"]["collection_code"] == "L12"
    assert corps["private_ref"] == "mark-10b-L12"  # l'anti-doublon reste notre numéro, jamais le numéro court

    for sans in (_commande(), _commande(numero_court=None), _commande(numero_court="")):
        assert "collection_code" not in ht.commande_vers_hubrise(sans)

    # La caisse de démo relit le numéro comme HubRise (310) et n'en invente pas.
    restaurant = {"point_de_vente": "w8xvp-0"}
    assert _ordre_complet(restaurant, corps, "g25qexq", "2026-11-29T22:23:35+01:00")["collection_code"] == "L12"
    sans_numero = ht.commande_vers_hubrise(_commande())
    assert _ordre_complet(restaurant, sans_numero, "g25qexq", "2026-11-29T22:23:35+01:00")["collection_code"] is None
