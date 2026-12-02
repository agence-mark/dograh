"""[.mark] Correctifs D2, R6 : le délai d'une zone peut être ``null`` (C2, point 29) ; le lecteur de l'écran (Réglages du restaurant) ne l'écrit jamais « null min » ni 0.
Le contrat figé le dit nullable. Garde de code (pas de navigateur ici) : le type du lecteur accepte ``null`` et le texte du délai passe par le cas « non renseigné ».
"""

from __future__ import annotations

import json
from pathlib import Path

RACINE = Path(__file__).resolve().parents[4]
ECRAN = RACINE / "ui" / "src" / "components" / "mark" / "restauration"


def test_le_type_du_lecteur_accepte_un_delai_de_zone_nul():
    assert "delai_zone: number | null;" in (ECRAN / "donnees.ts").read_text(encoding="utf-8")


def test_l_ecran_ne_dit_jamais_le_delai_de_zone_sans_le_cas_non_renseigne():
    source = (ECRAN / "reglages-restaurant.tsx").read_text(encoding="utf-8")
    assert "z.delai_zone === null ? t(" in source and "non renseigné" in source  # le délai nul passe par son propre texte, avant tout « ${z.delai_zone} min »


def test_le_contrat_fige_dit_le_delai_de_zone_nullable():
    contrat = json.loads((RACINE / "api" / "tests" / "mark" / "contrat_portail_fork.json").read_text(encoding="utf-8"))
    trouves = []

    def parcourir(x):
        if isinstance(x, dict):
            if "delai_zone" in x and isinstance(x["delai_zone"], dict):
                trouves.append(x["delai_zone"])
            for v in x.values():
                parcourir(v)
        elif isinstance(x, list):
            for v in x:
                parcourir(v)

    parcourir(contrat)
    assert trouves and all({"type": "null"} in (t.get("anyOf") or []) for t in trouves), trouves
