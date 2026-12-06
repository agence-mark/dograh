"""[.mark] Plan final Partie 1, lot 9c : plus aucune tâche de fond d'envoi ne peut survivre à un test et polluer le parcours de commande.

Le parcours (``test_restauration_commande_parcours``) échouait dans la suite entière seulement (« This Connection is closed », ``PendingRollbackError``) : une tâche d'envoi laissée en vie
par un test d'avant, tenue dans un ensemble au niveau du module, tournait sur la connexion d'un test suivant. Ce mécanisme a été supprimé par ``863a3afde`` (lot 8b-1a : l'envoi part
à la fin de l'appel, dans la boucle du test).

Ce que la garde prouve : ni ``source_commande.py`` ni ``envoi_a_la_fin.py`` ne tiennent un ensemble ou un dictionnaire de tâches au niveau du module, ni ne lancent de ``create_task``.
Ce qu'elle ne prouve pas : la contagion après d'autres tests en échec ; elle se vérifie par la suite entière en fin de chantier.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

RACINE = Path(__file__).resolve().parents[3] / "services" / "restauration"
MODULES_GARDES = (RACINE / "source_commande.py", RACINE / "caisse" / "envoi_a_la_fin.py")


def _defauts(source: str) -> list[str]:
    """Les tâches de fond d'un module : un ``create_task`` / ``ensure_future`` n'importe où, un nom de tâches (``set``, ``dict`` ou ``{}``) au niveau du module."""
    trouves = []
    arbre = ast.parse(source)
    for noeud in ast.walk(arbre):
        if isinstance(noeud, ast.Call):
            f = noeud.func
            nom = f.attr if isinstance(f, ast.Attribute) else getattr(f, "id", "")
            if nom in ("create_task", "ensure_future"):
                trouves.append(f"ligne {noeud.lineno} : {nom}")
    for noeud in arbre.body:
        cibles = noeud.targets if isinstance(noeud, ast.Assign) else [noeud.target] if isinstance(noeud, ast.AnnAssign) else []
        valeur = getattr(noeud, "value", None)
        collection = isinstance(valeur, ast.Set | ast.Dict) or (isinstance(valeur, ast.Call) and getattr(valeur.func, "id", "") in ("set", "dict", "WeakSet"))
        if collection and any(isinstance(c, ast.Name) and "tache" in c.id.lower() for c in cibles):
            trouves.append(f"ligne {noeud.lineno} : ensemble de tâches au niveau du module")
    return trouves


@pytest.mark.parametrize("module", MODULES_GARDES, ids=lambda m: m.name)
def test_aucune_tache_de_fond_dans_l_envoi_de_la_commande(module):
    assert module.exists(), module
    assert _defauts(module.read_text(encoding="utf-8")) == []


def test_la_garde_refuse_un_module_qui_garde_des_taches():
    fautif = "import asyncio\n_TACHES: set = set()\n\nasync def envoyer():\n    t = asyncio.create_task(envoyer())\n    _TACHES.add(t)\n"
    defauts = _defauts(fautif)
    assert any("create_task" in d for d in defauts) and any("ensemble de tâches" in d for d in defauts), defauts
