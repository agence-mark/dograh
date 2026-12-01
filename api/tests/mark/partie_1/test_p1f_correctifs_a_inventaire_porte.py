"""[.mark] Tranche des correctifs A, T68-2 : l'inventaire de la porte qui recharge une commande retrouvée voit TOUT ``api`` (pas seulement ``services``), compte aussi
les appelants de ``commande_complete`` (le chargeur d'origine) et refuse ``trouvee_par=None`` écrit en dur.

Trois règles, une par protection (§ 14) :
- ``commande_pour_le_panier`` (la lecture pour le panier) n'est appelée que dans ``reprendre_la_commande_visee`` ;
- ``commande_complete`` n'est appelée que par la liste fermée de fichiers de la caisse et de la source ; un chargeur recopié ailleurs (``db``, ``routes``) rougit ;
- chaque appel de ``reprendre_la_commande_visee`` dit son origine (``trouvee_par=``), jamais le ``None`` littéral.
"""

from __future__ import annotations

import ast
from pathlib import Path

RACINE = Path(__file__).resolve().parents[3]  # api/
CHARGEURS_DE_LA_COMMANDE = {
    "services/restauration/source_commande.py",
    "services/restauration/caisse/annulation_caisse.py", "services/restauration/caisse/demande_non_reglee.py", "services/restauration/caisse/envoi_a_la_fin.py",
    "services/restauration/caisse/envoi_caisse.py", "services/restauration/caisse/heure_caisse.py", "services/restauration/caisse/prises/envoi.py",
    "services/restauration/caisse/prises/imprimante_cloudprnt.py", "services/restauration/caisse/tickets.py",
}


def _nom(n: ast.Call) -> str:
    f = n.func
    return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""


def ecarts(racine: Path) -> list[str]:
    """Les écarts aux trois règles dans tout ``racine`` (hors ``tests`` et ``.venv``)."""
    sortie: list[str] = []
    for chemin in racine.rglob("*.py"):
        relatif = chemin.relative_to(racine)
        if "tests" in relatif.parts or ".venv" in relatif.parts or "__pycache__" in relatif.parts:
            continue
        fichier = relatif.as_posix()
        arbre = ast.parse(chemin.read_text(encoding="utf-8"))
        for fonction in (n for n in ast.walk(arbre) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
            for appel in (n for n in ast.walk(fonction) if isinstance(n, ast.Call)):
                nom = _nom(appel)
                if nom == "commande_pour_le_panier" and fonction.name != "reprendre_la_commande_visee":
                    sortie.append(f"{fichier}:{appel.lineno} lit la commande pour le panier hors de la porte (dans {fonction.name})")
        for appel in (n for n in ast.walk(arbre) if isinstance(n, ast.Call)):
            nom = _nom(appel)
            if nom == "commande_complete" and fichier not in CHARGEURS_DE_LA_COMMANDE:
                sortie.append(f"{fichier}:{appel.lineno} charge une commande entière hors de la liste fermée des chargeurs")
            if nom == "reprendre_la_commande_visee":
                origine = next((k.value for k in appel.keywords if k.arg == "trouvee_par"), None)
                if origine is None or (isinstance(origine, ast.Constant) and origine.value is None):
                    sortie.append(f"{fichier}:{appel.lineno} reprend une commande sans dire comment elle a été trouvée (trouvee_par absent ou None)")
    return sortie


def test_inventaire_de_la_porte_sur_tout_api():
    assert ecarts(RACINE) == []


def test_un_chargeur_recopie_hors_de_services_rougit(tmp_path):
    (tmp_path / "db").mkdir()
    (tmp_path / "db" / "recopie.py").write_text(
        "async def recharger(source, p):\n    return await source.commande_pour_le_panier('1')\n\nasync def autre(c):\n    return await commande_complete(c, 1, '1')\n", encoding="utf-8"
    )
    trouves = ecarts(tmp_path)
    assert len(trouves) == 2 and all(t.startswith("db/recopie.py") for t in trouves), trouves


def test_trouvee_par_none_en_dur_rougit(tmp_path):
    (tmp_path / "services").mkdir()
    (tmp_path / "services" / "neuf.py").write_text(
        "async def a(s, p):\n    return await reprendre_la_commande_visee(s, p, '1', 'en_caisse', trouvee_par=None)\n\n"
        "async def b(s, p):\n    return await reprendre_la_commande_visee(s, p, '1', 'en_caisse')\n\n"
        "async def c(s, p, par):\n    return await reprendre_la_commande_visee(s, p, '1', 'en_caisse', trouvee_par=par)\n", encoding="utf-8"
    )
    assert len(ecarts(tmp_path)) == 2
