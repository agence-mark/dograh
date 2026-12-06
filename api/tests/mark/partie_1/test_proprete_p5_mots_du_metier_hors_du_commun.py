"""[.mark] Lot propreté P5 (R-EV5) : aucun mot du métier dans les textes du mécanisme commun de la réservation et du transfert.

Règle (bonnes-pratiques-serveur, « vocabulaire du métier hors du moteur commun ») : le mécanisme commun ne garde que le générique ; une consigne qui dit « le restaurant » est un texte
du module restauration, fourni au commun au démarrage.

Client « On sera vingt-cinq samedi. » / transfert raté / le modèle reçoit « personne n'est disponible au restaurant… » : ce texte vient du module restauration, pas de ``transfert.py``.

Le contrôle lit les TEXTES (constantes de chaîne hors docstrings) de ``services/reservation/*.py`` et ``services/actions_communes/*.py`` : un commentaire ou un nom de variable n'est pas
un texte donné au modèle. Exemptions écrites, une par raison.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

API = Path(__file__).resolve().parents[3]
DOSSIERS = ("services/reservation", "services/actions_communes")
MOT = re.compile(r"restaurant", re.IGNORECASE)

# Exemptions, une raison chacune (fichier -> mots de la chaîne permis) :
# - ``moyens_de_paiement.py`` : « titre-restaurant » est le NOM d'un moyen de paiement (donnée de la caisse et de la carte), pas la désignation de l'établissement.
# - ``phrases_d_information.py`` : ``SOURCE_FICHE_DU_RESTAURANT`` n'est lue par aucun code de production (seul un test la fige) : jamais donnée au modèle ; à retirer avec son test.
EXEMPTIONS = {
    "moyens_de_paiement.py": ("titre_restaurant", "titres-restaurant", "titre-restaurant", "Titre-restaurant"),
    "phrases_d_information.py": ("D'après la fiche du restaurant",),
}


def _textes_avec_le_mot(fichier: Path) -> list[tuple[int, str]]:
    arbre = ast.parse(fichier.read_text(encoding="utf-8"))
    docstrings = {id(n.body[0].value) for n in ast.walk(arbre) if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body
                  and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    permis = EXEMPTIONS.get(fichier.name, ())
    trouves = []
    for noeud in ast.walk(arbre):
        if isinstance(noeud, ast.Constant) and isinstance(noeud.value, str) and id(noeud) not in docstrings and MOT.search(noeud.value):
            if not any(p in noeud.value for p in permis):
                trouves.append((noeud.lineno, noeud.value[:70]))
    return trouves


@pytest.mark.parametrize("fichier", [f for d in DOSSIERS for f in sorted((API / d).glob("*.py"))], ids=lambda f: f"{f.parent.name}/{f.name}")
def test_aucun_texte_du_commun_ne_dit_le_restaurant(fichier):
    assert not _textes_avec_le_mot(fichier), _textes_avec_le_mot(fichier)


def test_les_deux_fichiers_du_constat_sont_bien_controles():
    """Garde du contrôle : ``lire.py`` et ``transfert.py`` sont dans le champ (un dossier déplacé ne les ferait pas oublier)."""
    noms = {f"{f.parent.name}/{f.name}" for d in DOSSIERS for f in (API / d).glob("*.py")}
    assert {"reservation/lire.py", "actions_communes/transfert.py", "reservation/porte.py"} <= noms
