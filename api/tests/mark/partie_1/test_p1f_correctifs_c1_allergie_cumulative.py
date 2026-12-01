"""[.mark] Correctifs C1 (01/12), point 17 de l'audit complet de Pierre : deux allergies dites à deux moments d'un même appel sont gardées toutes les deux.

Client « Je suis allergique aux arachides. » puis plus loin « Les noix aussi. » / avant : le champ ``allergie`` du greffier n'est pas cumulatif, la seconde note remplace la
première, « arachides » est perdue / après : le champ est cumulatif (comme ``motif``), la fiche garde « arachides ; noix aussi ». Témoin : une allergie redite ne se double pas.
"""

from __future__ import annotations

import json
from pathlib import Path

from api.services.workflow.fiche_au_fil_de_leau import cumuler

REGLAGES = Path(__file__).resolve().parents[3] / "services" / "gabarits" / "restauration" / "reglages.json"


def _champ(nom: str) -> dict:
    return next(c for c in json.loads(REGLAGES.read_text(encoding="utf-8"))["agent"]["fiche_champs"] if c["nom"] == nom)


def test_le_champ_allergie_du_greffier_est_cumulatif():
    assert _champ("allergie").get("cumulatif") is True


def test_deux_allergies_a_deux_moments_sont_gardees_toutes_les_deux():
    """Le champ cumulatif tient « arachides » puis « noix aussi » ensemble ; le champ non cumulatif n'a pas cette garde (la valeur est remplacée)."""
    assert _champ("allergie").get("cumulatif") is True
    tenu = cumuler("arachides", "noix aussi")
    assert "arachides" in tenu and "noix" in tenu, tenu


def test_temoin_une_allergie_redite_ne_se_double_pas():
    assert cumuler("arachides", "arachides") == "arachides"
