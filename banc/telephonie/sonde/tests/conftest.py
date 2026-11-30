"""Met sonde/ dans le chemin d'import : les outils s'importent à plat, comme dans
l'image de la sonde (from latence import ...)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
