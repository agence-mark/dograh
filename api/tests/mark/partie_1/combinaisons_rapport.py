"""[.mark] Lot 0 des trois modules : ce que les trois fichiers des combinaisons partagent (rapport, graine, lignes de faute)."""

from __future__ import annotations

import json
import os
from pathlib import Path

RAPPORT = os.environ.get("MARK_RAPPORT_COMBINAISONS")
GRAINE = int(os.environ.get("MARK_GRAINE_COMBINAISONS", "20261122"))


def ecrire(nom: str, contenu: dict) -> None:
    if RAPPORT:
        Path(RAPPORT).mkdir(parents=True, exist_ok=True)
        (Path(RAPPORT) / f"{nom}.json").write_text(json.dumps(contenu, ensure_ascii=False, indent=1), encoding="utf-8")


def lignes(resultats) -> list[str]:
    return [f"{r.etat} → {' · '.join(r.suite)} [{g}] {regle} : {detail}" for r in resultats for g, regle, detail in r.fautes]
