"""[.mark] Lot R (8c) : garde INVERSÉE du vocabulaire. Aucun fichier commun de ``api/services/`` et ``api/db/`` ne porte un mot du métier de la restauration.

Le contraire des gardes existantes (qui nomment les fichiers à surveiller) : ici tout fichier est surveillé SAUF le module du métier
(``services/restauration/``, ``services/gabarits/restauration/``, les fichiers ``db`` dont le nom contient « restauration »). Un fichier commun neuf
est donc surveillé sans qu'on y pense. Le mot est cherché partout dans le fichier : code, chaînes, commentaires, docstrings.
Les exemples d'un commentaire se donnent avec un mot neutre (chemise, veste), ou la source du métier fournit le texte.
"""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[3]  # .../api

# Les mots qui n'ont aucune raison d'être dans un module commun (le plat, l'enseigne, le texte propre à l'allergie d'un restaurant).
MOTS_DU_METIER = (
    "regina", "margherita", "calzone", "pizza", "pizzeria", "burger", "cheeseburger", "tiramisu", "bruschetta", "panini", "allergie possible",
)
_MOTIF = re.compile(r"(?<![a-z])(?:" + "|".join(MOTS_DU_METIER) + r")s?(?![a-z])")

DOSSIERS_DU_METIER = ("services/restauration/", "services/gabarits/restauration/")

# Les cas VRAIMENT légitimes : chemin relatif -> la raison. Vide aujourd'hui ; un ajout se justifie ici ET dans le registre des tests.
EXCEPTIONS: dict[str, str] = {}


def _plat(texte: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", texte.lower()) if unicodedata.category(c) != "Mn")


def fichiers_communs() -> list[Path]:
    trouves = []
    for dossier in ("services", "db"):
        for f in sorted((RACINE / dossier).rglob("*.py")):
            rel = f.relative_to(RACINE).as_posix()
            if "__pycache__" in rel or rel.startswith(DOSSIERS_DU_METIER) or "restauration" in f.name:
                continue
            trouves.append(f)
    return trouves


def mots_du_metier_dans(texte: str) -> list[tuple[int, str]]:
    return [(i, m.group(0)) for i, ligne in enumerate(texte.splitlines(), 1) for m in _MOTIF.finditer(_plat(ligne))]


def test_r8c_le_balayage_voit_les_fichiers_communs_et_pas_le_metier():
    rels = {f.relative_to(RACINE).as_posix() for f in fichiers_communs()}
    assert "services/commande/souffle.py" in rels and "services/workflow/chiffres_sans_source.py" in rels
    assert not any(r.startswith(DOSSIERS_DU_METIER) or "restauration" in Path(r).name for r in rels)
    assert len(rels) > 150, len(rels)  # un balayage qui ne voit rien ne prouve rien


def test_r8c_aucun_fichier_commun_ne_porte_un_mot_du_metier():
    trouves = []
    for f in fichiers_communs():
        rel = f.relative_to(RACINE).as_posix()
        if rel in EXCEPTIONS:
            continue
        for ligne, mot in mots_du_metier_dans(f.read_text(encoding="utf-8")):
            trouves.append(f"{rel}:{ligne} « {mot} »")
    assert not trouves, "mot du métier dans un module commun (exemple neutre, ou texte lu de la source du métier) :\n" + "\n".join(trouves[:40])


@pytest.mark.parametrize("texte", ["« deux regina »", "# une Margherita", "des Calzones", "la pizza", "Pizzeria", "allergie possible : lait", "un Burger", "des tiramisus"])
def test_r8c_la_garde_voit_un_mot_du_metier(texte):
    assert mots_du_metier_dans(texte), texte


@pytest.mark.parametrize("texte", ["une chemise", "une veste, un gilet", "pizzazz", "allergie", "un reginald"])
def test_r8c_la_garde_ne_voit_pas_un_mot_neutre(texte):
    assert not mots_du_metier_dans(texte), texte


def test_r8c_les_exceptions_existent_et_sont_justifiees():
    for rel, raison in EXCEPTIONS.items():
        assert (RACINE / rel).exists() and raison.strip(), rel
