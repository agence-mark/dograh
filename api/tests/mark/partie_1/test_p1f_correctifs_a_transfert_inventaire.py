"""[.mark] Tranche des correctifs A, T70 : l'inventaire du transfert garanti voit TOUT ``services/workflow`` et exige ce qui compte vraiment.

L'inventaire de 10B-d0 ne lisait que ``pipecat_engine.py`` et ``pipecat_engine_custom_tools.py`` et se contentait d'un appel de la porte, n'importe lequel. Quatre règles, une par
défaut possible (les mutations m3, m4, m6, m8 de la contre-vérification ``rejeux-10b-d0/reverif2``) :
- toute fonction qui lit les outils de transfert, dans N'IMPORTE QUEL fichier du dossier, appelle la porte AVEC l'outil (m3 : ``_transfert_expose()`` sans argument ne protège rien) et se sert du résultat ;
- tout appel de ``_outil_de_transfert_montre`` par le code dit ``par_le_code=True`` (m4 : sans lui, une commande ordinaire transfère dès l'arrivée) ;
- un nouveau fichier du dossier qui lit ces outils rougit (m6) ; une constante qui porte la chaîne ``transfer_call`` compte comme le mot lui-même (m8)."""

from __future__ import annotations

import ast
from pathlib import Path

from api.tests.mark.partie_1.test_p1f_lot10b_d0_transfert_garanti import EXECUTENT, LA_PORTE

RACINE = Path(__file__).resolve().parents[3] / "services" / "workflow"
# Deux fonctions lisent la catégorie sans décider de montrer ni de lancer l'outil (exemptions écrites et justifiées ; toute autre est un écart).
SANS_DECISION = {
    "issue_reservee.py::codes_reserves": "réserve des codes d'issue : ne montre ni ne lance aucun outil",
    "tools/custom_tool.py::tool_to_function_schema": "convertit un outil déjà choisi en schéma : la porte est en amont (``get_tool_schemas``)",
}


def _constantes_de_la_categorie(arbre: ast.AST) -> set[str]:
    """Les noms (module ou classe) qui valent la chaîne ``transfer_call`` : un alias (m8) désigne la catégorie comme le mot."""
    return {t.id for n in ast.walk(arbre) if isinstance(n, ast.Assign) and isinstance(n.value, ast.Constant) and n.value.value == "transfer_call" for t in n.targets if isinstance(t, ast.Name)}


def _lit_la_categorie(fonction: ast.AST, alias: set[str]) -> bool:
    noms = {n.attr for n in ast.walk(fonction) if isinstance(n, ast.Attribute)} | {n.id for n in ast.walk(fonction) if isinstance(n, ast.Name)}
    chaine = any(isinstance(k, ast.Constant) and k.value == "transfer_call" for c in ast.walk(fonction) if isinstance(c, (ast.Compare, ast.Tuple, ast.List, ast.Set)) for k in ast.walk(c))
    return "TRANSFER_CALL" in noms or bool(noms & alias) or chaine


def _nom(appel: ast.Call) -> str:
    f = appel.func
    return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""


def ecarts(racine: Path) -> list[str]:
    sortie: list[str] = []
    for chemin in sorted(racine.rglob("*.py")):
        arbre = ast.parse(chemin.read_text(encoding="utf-8"))
        nom_du_fichier = chemin.relative_to(racine).as_posix()
        alias = _constantes_de_la_categorie(arbre)
        seuls = {id(e.value) for e in ast.walk(arbre) if isinstance(e, ast.Expr)}  # un appel dont le résultat est jeté
        for fonction in (n for n in ast.walk(arbre) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
            appels = [n for n in ast.walk(fonction) if isinstance(n, ast.Call)]
            for appel in appels:
                if _nom(appel) == "_outil_de_transfert_montre" and fonction.name != "_outil_de_transfert_montre":
                    voulu = next((k.value for k in appel.keywords if k.arg == "par_le_code"), None)
                    if not (isinstance(voulu, ast.Constant) and voulu.value is True):
                        sortie.append(f"{nom_du_fichier}::{fonction.name} lance par le code sans par_le_code=True")
            if f"{nom_du_fichier}::{fonction.name}" in SANS_DECISION or fonction.name in EXECUTENT or fonction.name in LA_PORTE or not _lit_la_categorie(fonction, alias):
                continue
            portes = [a for a in appels if _nom(a) in LA_PORTE and (a.args or a.keywords) and id(a) not in seuls]
            if not portes:
                sortie.append(f"{nom_du_fichier}::{fonction.name} lit un outil de transfert sans passer par la porte (avec l'outil, résultat utilisé)")
    return sortie


def test_tout_le_dossier_workflow_passe_par_la_porte_avec_l_outil():
    assert ecarts(RACINE) == []


def _copie_avec(tmp_path: Path, nom: str, ajout: str) -> list[str]:
    (tmp_path / nom).write_text(ajout, encoding="utf-8")
    return ecarts(tmp_path)


L = "class _X:\n    async def nouveau(self, o, t):\n"


def test_m3_la_porte_appelee_sans_l_outil_rougit(tmp_path):
    assert _copie_avec(tmp_path, "a.py", "from api.enums import ToolCategory\n" + L + "        return [x for x in o if x.category == ToolCategory.TRANSFER_CALL.value and self._custom_tool_manager._transfert_expose()]\n")


def test_m4_le_lancement_par_le_code_sans_par_le_code_rougit(tmp_path):
    assert _copie_avec(tmp_path, "a.py", "from api.enums import ToolCategory\n" + L + "        return [x for x in o if x.category == ToolCategory.TRANSFER_CALL.value and self._outil_de_transfert_montre(x)]\n")


def test_m6_un_nouveau_fichier_du_dossier_rougit(tmp_path):
    assert _copie_avec(tmp_path, "pipecat_engine_nouveau.py", "from api.enums import ToolCategory\ndef lire(o):\n    return [t for t in o if t.category == ToolCategory.TRANSFER_CALL.value]\n")


def test_m8_une_constante_alias_rougit(tmp_path):
    assert _copie_avec(tmp_path, "a.py", "CAT = 'transfer_call'\n" + L + "        return [x for x in o if x.category == CAT]\n")


def test_la_bonne_forme_ne_rougit_pas(tmp_path):
    assert _copie_avec(tmp_path, "a.py", "from api.enums import ToolCategory\n" + L + "        return [x for x in o if x.category == ToolCategory.TRANSFER_CALL.value and self._outil_de_transfert_montre(x, par_le_code=True)]\n") == []
