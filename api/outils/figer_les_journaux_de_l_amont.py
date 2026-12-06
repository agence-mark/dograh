"""[.mark] Fige la table des appels de journal de l'AMONT qui écrivent l'erreur entière (R-EV6, lot propreté P6b).

Le test ``tests/mark/test_journaux_sans_erreur_entiere.py`` exclut ces appels, À LA LIGNE : un appel fautif dont le texte (espaces réduits) est identique à un appel
fautif de la base d'amont (``4e6cb22b``, point commun avec ``upstream/main``) et qui ne porte pas ``[.mark]``. Tout le reste est vu.

Sans réseau : ``git show 4e6cb22b:api/<fichier>`` suffit. À relancer (depuis ``api``) seulement à une montée de version de l'amont :
``python outils/figer_les_journaux_de_l_amont.py`` réécrit ``tests/mark/journaux_lignes_de_l_amont.json``.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

API = Path(__file__).resolve().parents[1]
BASE = "4e6cb22b"
TEST = API / "tests" / "mark" / "test_journaux_sans_erreur_entiere.py"


def _charger_le_detecteur():
    spec = importlib.util.spec_from_file_location("detecteur_des_journaux", TEST)
    module = importlib.util.module_from_spec(spec)
    sys.modules["detecteur_des_journaux"] = module
    spec.loader.exec_module(module)
    return module


def main() -> int:
    d = _charger_le_detecteur()
    table: dict[str, list[str]] = {}
    with tempfile.TemporaryDirectory() as tmp:
        for rel, chemin in d._tous_les_fichiers():
            courant = [t for _, t in d._fautes_detaillees(chemin) if d.MARQUEUR_MARK not in t]
            if not courant:
                continue
            git = subprocess.run(["git", "show", f"{BASE}:api/{rel}"], capture_output=True, cwd=API)
            if git.returncode != 0:
                continue  # fichier .mark : aucune ligne d'amont
            copie = Path(tmp) / "base.py"
            copie.write_bytes(git.stdout)
            base = Counter(t for _, t in d._fautes_detaillees(copie))
            communes = list((Counter(courant) & base).elements())
            if communes:
                table[rel] = sorted(communes)
    d.TABLE_DE_L_AMONT.write_text(json.dumps(table, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(f"{sum(len(v) for v in table.values())} appels de l'amont dans {len(table)} fichiers -> {d.TABLE_DE_L_AMONT.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
