"""[.mark] Tranche des correctifs A, T79 : le texte de passage de la commande (version 7) dit la même chose que l'accueil repris.

Avant : le passage de la commande promettait « retrouver, changer ou annuler une commande d'un appel précédent » sans réserve, alors que l'accueil repris dit qu'une commande d'un appel
précédent que la commande vient de rendre (non retrouvée) va au service, « jamais à la commande une seconde fois » : le client était passé deux fois pour la même demande.
La source du texte de passage est ``gabarit.json`` (``passages``, une seule fois) ; la version 6 reste figée (``passages_jusqua_la_version``) et ``6.json`` identique à l'octet."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from api.services.gabarits import gabarit as G
from api.services.gabarits.restauration import textes as TX

RACINE = Path(__file__).resolve().parents[3] / "services" / "gabarits" / "restauration"
REGLE = "jamais à la commande une seconde fois"
SHA_6 = "6c6e1c47b5cbe24b66a27ae7783517d82abe18387544ee6300dd26c34f80d324"
V6_COMMANDE = "une commande à emporter ou en livraison, ce qu'elle veut manger, une question sur un plat de la carte (ce qu'il contient, son prix), ou finir ou changer la commande de cet appel."


def test_le_passage_de_la_commande_v7_dit_la_regle_de_l_accueil_repris():
    from api.tests.mark.partie_1.aides_accueil import texte_complet

    accueil_repris = texte_complet("accueil_repris")  # D2-31 : le texte rendu avec toutes les missions (le gabarit brut a des lignes d'étape en trous) ; même phrase attendue
    assert REGLE in accueil_repris, "la règle de l'accueil repris a changé : ce test de cohérence est à revoir"
    g = G.charger()
    assert g.version >= 7 and REGLE in g.passages["commande"], g.passages["commande"]
    assert "retrouver, changer ou annuler une commande d'un appel précédent" in g.passages["commande"]  # ce que la commande traite reste dit


def test_la_version_6_reste_figee_a_l_octet():
    octets = (RACINE / "textes" / "gemma-4" / "contrats" / "6.json").read_bytes().replace(bytes([13, 10]), bytes([10]))  # la fin de ligne du poste ne compte pas
    assert hashlib.sha256(octets).hexdigest() == SHA_6
    brut = json.loads((RACINE / "gabarit.json").read_text(encoding="utf-8"))
    assert brut["passages_jusqua_la_version"]["6"]["commande"] == V6_COMMANDE
    assert TX.variantes() and " cible " not in (RACINE / "textes" / "gemma-4" / "contrats" / "7.json").read_text(encoding="utf-8")  # le contrat 7 ne porte que l'en-tête de passage : rien à régénérer
