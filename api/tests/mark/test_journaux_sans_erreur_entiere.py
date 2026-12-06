"""[.mark] Clôture, lot propreté P6a (R-EV6) : un journal n'écrit jamais l'erreur entière, seulement son TYPE.

Pourquoi : si la base refuse une valeur, le message d'erreur peut la contenir (un numéro ou une adresse dictés par un client) et
elle finit dans nos journaux. Règle unique pour tout ``api/services`` : ``{type(erreur).__name__}``, jamais ``{erreur!r}``, ``{erreur}``,
``str(erreur)``, ``repr(erreur)``, ``%r``/``%s`` d'une exception, ``logger.exception(...)`` ni ``exc_info=True``.
Il n'existe pas de journal protégé dans le projet (loguru : ``diagnose=False`` mais la trace garde le message) : le type seul, donc.

Le test lit le code avec ``ast``. Une variable d'exception = le nom d'un ``except X as nom`` (et ce qui en est dérivé dans le bloc) ou un
nom reconnu (``exc``, ``erreur``, ``*_exc``, ``*_err``...). ``type(nom).__name__`` et ``nom.__class__.__name__`` sont les seules
écritures permises.

Deux listes, fermées :
- ``EXCEPTIONS_JUSTIFIEES`` : fichier + raison, aucune pour l'instant sauf si écrit ici ;
- ``A_TRAITER_EN_P6B`` : zone d'une autre copie (P3) et amont trop vaste ; chaque entrée disparaît quand son dossier est traité.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

RACINE = Path(__file__).resolve().parents[2] / "services"

# fichier (chemin relatif à api/services, avec /) -> raison. Vide tant qu'aucune exception n'est justifiée.
EXCEPTIONS_JUSTIFIEES: dict[str, str] = {
    "resume_appel/generation.py": "BudgetDuRole.message est un texte écrit par .mark (nom du rôle et plafond), jamais le texte d une erreur de base ou de fournisseur",
}

# Préfixes (dossier ou fichier) laissés à P6b : zone de P3 (fusion en cours) et amont trop vaste.
A_TRAITER_EN_P6B: dict[str, str] = {
    "alertes_agent/": "zone P3, à traiter en P6b après la fusion de P3",
    "apres_appel/": "zone P3, à traiter en P6b après la fusion de P3",
    "conservation_appels/": "zone P3, à traiter en P6b après la fusion de P3",
    "panne/": "zone P3, à traiter en P6b après la fusion de P3",
    "tri/alertes.py": "zone P3, à traiter en P6b après la fusion de P3",
    "restauration/caisse/annulation_caisse.py": "zone P3, à traiter en P6b après la fusion de P3",
    "restauration/caisse/envoi_a_la_fin.py": "zone P3, à traiter en P6b après la fusion de P3",
    "restauration/caisse/envoi_caisse.py": "zone P3, à traiter en P6b après la fusion de P3",
    "workflow/": "code de l'amont, trop vaste : proposition de suite au rapport P6a",
    "pipecat/": "code de l'amont, trop vaste : proposition de suite au rapport P6a",
}

_NIVEAUX = {"debug", "info", "warning", "warn", "error", "exception", "critical", "success", "trace", "log", "fatal"}
_BASES = {"logger", "log", "_logger", "_log", "logging", "LOGGER", "LOG"}
_ATTRIBUTS_SANS_RISQUE = {"code", "status", "status_code", "errno", "sqlstate", "pgcode"}  # un code, jamais le texte
_NOMS_D_ERREUR = re.compile(r"^(e|ex|exc|err|error|erreur|exception|exc_info|e\d|.+_(exc|err|error|erreur|exception))$")


def _est_appel_de_journal(n: ast.Call) -> bool:
    f = n.func
    if isinstance(f, ast.Name):
        return f.id == "print"
    if isinstance(f, ast.Attribute) and f.attr in _NIVEAUX:
        b = f.value
        while isinstance(b, ast.Call) and isinstance(b.func, ast.Attribute):  # logger.opt(...).error(...)
            b = b.func.value
        if isinstance(b, ast.Attribute):
            return b.attr in _BASES
        return isinstance(b, ast.Name) and b.id in _BASES
    return False


def _est_le_type_seul(n: ast.AST, noms: set[str]) -> bool:
    """type(e).__name__ ou e.__class__.__name__ : seule écriture permise."""
    if not (isinstance(n, ast.Attribute) and n.attr == "__name__"):
        return False
    v = n.value
    if isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id == "type" and len(v.args) == 1:
        return isinstance(v.args[0], ast.Name) and v.args[0].id in noms
    return isinstance(v, ast.Attribute) and v.attr == "__class__" and isinstance(v.value, ast.Name) and v.value.id in noms


def _utilise(n: ast.AST, noms: set[str]) -> bool:
    if _est_le_type_seul(n, noms):
        return False
    if isinstance(n, ast.Name):
        return n.id in noms
    if isinstance(n, ast.Attribute) and n.attr in _ATTRIBUTS_SANS_RISQUE:
        racine = n.value
        while isinstance(racine, ast.Attribute):
            racine = racine.value
        if isinstance(racine, ast.Name) and racine.id in noms:
            return False
    return any(_utilise(c, noms) for c in ast.iter_child_nodes(n))


def _derive(v: ast.AST, noms: set[str]) -> bool:
    """Une valeur qui porte le texte de l'erreur (str(e), f"{e}", e.args[0]...), pas n'importe quelle expression qui la croise."""
    if isinstance(v, (ast.Name, ast.Attribute, ast.Subscript, ast.JoinedStr, ast.BinOp)):
        return _utilise(v, noms)
    if isinstance(v, ast.IfExp):
        return _derive(v.body, noms) or _derive(v.orelse, noms)
    if isinstance(v, ast.Call):
        f = v.func
        texte = (isinstance(f, ast.Name) and f.id in {"str", "repr", "format"}) or (isinstance(f, ast.Attribute) and f.attr in {"format", "join"})
        return texte and any(_utilise(a, noms) for a in v.args)
    return False


def _noms_de_la_fonction(fonction: ast.AST) -> set[str]:
    """Noms d'exception (except ... as x, noms reconnus) et variables qui en dérivent."""
    noms: set[str] = set()
    for n in ast.walk(fonction):
        if isinstance(n, ast.ExceptHandler) and n.name:
            noms.add(n.name)
        elif isinstance(n, ast.arg) and _NOMS_D_ERREUR.match(n.arg):
            noms.add(n.arg)
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and _NOMS_D_ERREUR.match(n.id):
            noms.add(n.id)
    for _ in range(3):  # variables dérivées : msg = str(e)
        for n in ast.walk(fonction):
            if isinstance(n, ast.Assign) and _derive(n.value, noms):
                for cible in n.targets:
                    if isinstance(cible, ast.Name):
                        noms.add(cible.id)
    return noms


def _fautes_du_fichier(chemin: Path) -> list[int]:
    arbre = ast.parse(chemin.read_text(encoding="utf-8"))
    lignes: set[int] = set()
    portees = [n for n in ast.walk(arbre) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))] + [arbre]
    for portee in portees:
        noms = _noms_de_la_fonction(portee)
        for n in ast.walk(portee):
            if not (isinstance(n, ast.Call) and _est_appel_de_journal(n)):
                continue
            if isinstance(n.func, ast.Attribute) and n.func.attr == "exception":
                lignes.add(n.lineno)
            for mot in n.keywords:
                if mot.arg == "exc_info" and not (isinstance(mot.value, ast.Constant) and not mot.value.value):
                    lignes.add(n.lineno)
            if noms and any(_utilise(a, noms) for a in [*n.args, *[k.value for k in n.keywords if k.arg != "exc_info"]]):
                lignes.add(n.lineno)
    return sorted(lignes)


def _tous_les_fichiers():
    for p in sorted(RACINE.rglob("*.py")):
        yield p.relative_to(RACINE).as_posix(), p


def _fautes() -> dict[str, list[int]]:
    return {rel: l for rel, p in _tous_les_fichiers() if (l := _fautes_du_fichier(p))}


def test_aucun_journal_n_ecrit_l_erreur_entiere():
    fautes = _fautes()
    hors_liste = {
        rel: l
        for rel, l in fautes.items()
        if rel not in EXCEPTIONS_JUSTIFIEES and not any(rel == pre or (pre.endswith("/") and rel.startswith(pre)) for pre in A_TRAITER_EN_P6B)
    }
    resume = "\n".join(f"{rel}: lignes {l[:8]}{'…' if len(l) > 8 else ''} ({len(l)})" for rel, l in sorted(hors_liste.items()))
    assert not hors_liste, f"{sum(len(l) for l in hors_liste.values())} journaux écrivent l'erreur entière (écrire type(erreur).__name__) :\n{resume}"


def test_les_exceptions_justifiees_ont_une_raison_et_servent_encore():
    fautes = _fautes()
    for rel, raison in EXCEPTIONS_JUSTIFIEES.items():
        assert raison.strip(), rel
        assert rel in fautes, f"{rel} n'a plus de faute : retirer l'exception"


def test_le_detecteur_voit_les_formes_interdites(tmp_path):
    """Le détecteur est branché : vu rouge sur chaque forme, vert sur le type seul."""
    mauvais = [
        'logger.error(f"x {e!r}")',
        'logger.error(f"x {e}")',
        'logger.error("x " + str(e))',
        'logger.warning("x %r", e)',
        'logger.error(f"x {repr(e)}")',
        "logger.exception('x')",
        "logger.error('x', exc_info=True)",
        'msg = str(e)\n        logger.error(f"x {msg}")',
        'print(f"x {e}")',
        # P6a bis : les formes ratées du premier inventaire (audit du 06/12)
        'logger.error(traceback.format_exc())',
        'trace = traceback.format_exc()\n        logger.error(f"x {trace}")',
        'logger.opt(exception=e).error("x")',
        'logger.opt(exception=True).warning("x")',
        'logger.error(f"x {sys.exc_info()}")',
        'info = sys.exc_info()\n        logger.error("x", extra={"i": info})',
        'texte = getattr(e, "message", "")\n        logger.error(f"x {texte}")',
        'logger.error("x", extra={"err": str(e)})',
        'charge = {"err": str(e)}\n        logger.error("x", extra=charge)',
        'logger.bind(err=str(e)).error("x")',
        'logger.bind(err=e).error("x")',
    ]
    for corps in mauvais:
        f = tmp_path / "m.py"
        f.write_text(f"def f():\n    try:\n        pass\n    except Exception as e:\n        {corps}\n", encoding="utf-8")
        assert _fautes_du_fichier(f), corps
    f = tmp_path / "b.py"
    f.write_text('def f():\n    try:\n        pass\n    except Exception as e:\n        logger.error(f"x {type(e).__name__} {e.__class__.__name__}")\n', encoding="utf-8")
    assert _fautes_du_fichier(f) == []
