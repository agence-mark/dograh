"""[.mark] Plan final Partie 1, lot 9c : les aides de test de la caisse sont publiques, aucun test n'importe un nom privé d'un autre module (refus n° 6).

``_commande`` (une commande en base) et ``_branche`` (un établissement branché sur une caisse enregistrée) servaient à une dizaine de fichiers sous un nom en ``_`` : un
nom privé qu'on importe n'est plus privé. Ils sont publics là où ils sont définis, et plus aucun fichier de tests ne les importe ni ne les lit sous leur ancien nom.
"""

from __future__ import annotations

import ast
from pathlib import Path

DOSSIER_DES_TESTS = Path(__file__).resolve().parents[1]
ANCIENS_NOMS = {"_commande", "_branche"}
OU_ILS_SONT_DEFINIS = {
    "test_restauration_envoi_caisse.py": "commande_en_base",
    "test_restauration_rattrapage.py": "branche_de_la_caisse",
}


def _arbre(fichier: Path) -> ast.Module:
    return ast.parse(fichier.read_text(encoding="utf-8"), filename=str(fichier))


def _fichiers_de_tests() -> list[Path]:
    return sorted(DOSSIER_DES_TESTS.rglob("*.py"))


def test_aucun_test_n_importe_ni_ne_lit_un_nom_prive_de_la_caisse():
    trouves = []
    for fichier in _fichiers_de_tests():
        for noeud in ast.walk(_arbre(fichier)):
            if isinstance(noeud, ast.ImportFrom) and any(a.name in ANCIENS_NOMS for a in noeud.names):
                trouves.append(f"{fichier.name}:{noeud.lineno} import {[a.name for a in noeud.names if a.name in ANCIENS_NOMS]}")
            if isinstance(noeud, ast.Attribute) and noeud.attr in ANCIENS_NOMS:
                trouves.append(f"{fichier.name}:{noeud.lineno} lecture .{noeud.attr}")
    assert not trouves, trouves


def test_les_aides_sont_definies_sous_un_nom_public_la_ou_elles_vivent():
    for nom_du_fichier, nom_public in OU_ILS_SONT_DEFINIS.items():
        definies = {n.name for n in _arbre(DOSSIER_DES_TESTS / nom_du_fichier).body if isinstance(n, ast.AsyncFunctionDef | ast.FunctionDef)}
        assert nom_public in definies, (nom_du_fichier, nom_public)
        assert not definies & ANCIENS_NOMS, (nom_du_fichier, definies & ANCIENS_NOMS)
