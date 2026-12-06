"""[.mark] Clôture, lot propreté P6a (R-EV6) : un journal n'écrit jamais l'erreur entière, seulement son TYPE.

Pourquoi : si la base refuse une valeur, le message d'erreur peut la contenir (un numéro ou une adresse dictés par un client) et
elle finit dans nos journaux. Règle unique pour tout ``api/services`` : ``{type(erreur).__name__}``, jamais ``{erreur!r}``, ``{erreur}``,
``str(erreur)``, ``repr(erreur)``, ``%r``/``%s`` d'une exception, ``logger.exception(...)`` ni ``exc_info=True``.
Il n'existe pas de journal protégé dans le projet (loguru : ``diagnose=False`` mais la trace garde le message) : le type seul, donc.

Le test lit le code avec ``ast``. Une variable d'exception = le nom d'un ``except X as nom`` (et ce qui en est dérivé dans le bloc) ou un
nom reconnu (``exc``, ``erreur``, ``*_exc``, ``*_err``...). ``type(nom).__name__`` et ``nom.__class__.__name__`` sont les seules
écritures permises.

Deux exclusions, fermées :
- ``EXCEPTIONS_JUSTIFIEES`` : fichier + raison, aucune pour l'instant sauf si écrit ici ;
- les lignes de l'AMONT (table figée, à la ligne et non au fichier : voir plus bas). Rien d'autre n'est exclu depuis P6b.
"""

from __future__ import annotations

import ast
import json
import re
from collections import Counter
from pathlib import Path

API = Path(__file__).resolve().parents[2]
DOSSIERS = ("services", "routes")

# fichier (chemin relatif à api/services, avec /) -> raison. Vide tant qu'aucune exception n'est justifiée.
EXCEPTIONS_JUSTIFIEES: dict[str, str] = {
    "services/resume_appel/generation.py": "BudgetDuRole.message est un texte écrit par .mark (nom du rôle et plafond), jamais le texte d une erreur de base ou de fournisseur",
}

# Code de l'AMONT (Dograh d'origine, point commun 4e6cb22b) : on ne réécrit jamais une ligne de l'amont (brief du 06/12, ``git merge-tree`` contre l'amont).
# Sa pile est protégée par le journal (masquer_l_exception), son message l'est par le seul amont. P6b : l'exclusion se fait À LA LIGNE, plus au fichier :
# seul un appel de journal dont le texte (espaces réduits) est identique à un appel fautif de l'amont est exclu, et jamais s'il porte le marqueur ``[.mark]``.
# La table est figée dans ``journaux_lignes_de_l_amont.json`` (générée sans réseau par ``api/outils/figer_les_journaux_de_l_amont.py`` depuis ``git show 4e6cb22b:api/<fichier>``).
MARQUEUR_MARK = "[.mark]"
TABLE_DE_L_AMONT = Path(__file__).with_name("journaux_lignes_de_l_amont.json")


def _lignes_de_l_amont() -> dict[str, list[str]]:
    return json.loads(TABLE_DE_L_AMONT.read_text(encoding="utf-8"))


_NIVEAUX = {"debug", "info", "warning", "warn", "error", "exception", "critical", "success", "trace", "log", "fatal"}
_BASES = {"logger", "log", "_logger", "_log", "logging", "LOGGER", "LOG"}
_ATTRIBUTS_SANS_RISQUE = {"code", "status", "status_code", "errno", "sqlstate", "pgcode"}  # un code, jamais le texte
_PILES_TEXTE = {"format_exc", "format_exception", "format_exception_only", "print_exc", "print_exception", "format_stack"}
_NOMS_D_ERREUR = re.compile(r"^(?!on_)(e|ex|exc|err|error|erreur|exception|exc_info|e\d|exc_(val|value|instance)|.+_(exc|err|error|erreur|exception))$")


def _est_un_journal(v: ast.AST, bases: set[str]) -> bool:
    """``logger``, ``self._log``, ``logging.getLogger(...)``, ``logger.bind(...)`` : ce qui sert de journal."""
    if isinstance(v, ast.Name):
        return v.id in bases
    if isinstance(v, ast.Attribute):
        return v.attr in bases
    if isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute):
        if v.func.attr == "getLogger":
            return True
        if v.func.attr in {"bind", "opt", "patch", "contextualize"}:
            return _est_un_journal(v.func.value, bases)
    return False


def _bases_du_fichier(arbre: ast.AST) -> set[str]:
    """P6b : ``journal = logger`` ou ``self._j = logging.getLogger(...)`` : l'alias est un journal comme les autres."""
    bases = set(_BASES)
    for _ in range(2):
        for n in ast.walk(arbre):
            if isinstance(n, ast.Assign) and _est_un_journal(n.value, bases):
                for c in n.targets:
                    if isinstance(c, ast.Name):
                        bases.add(c.id)
                    elif isinstance(c, ast.Attribute):
                        bases.add(c.attr)
    return bases


def _est_appel_de_journal(n: ast.Call, bases: set[str] = _BASES) -> bool:
    f = n.func
    if isinstance(f, ast.Name):
        return f.id == "print"
    if isinstance(f, ast.Attribute) and f.attr in _NIVEAUX | {"bind", "contextualize"}:
        b = f.value
        while isinstance(b, ast.Call) and isinstance(b.func, ast.Attribute):  # logger.opt(...).error(...)
            b = b.func.value
        if isinstance(b, ast.Attribute):
            return b.attr in bases
        return isinstance(b, ast.Name) and b.id in bases
    return False


def _a_pour_base_un_journal(n: ast.Call, bases: set[str] = _BASES) -> bool:
    b = n.func.value if isinstance(n.func, ast.Attribute) else None
    return (isinstance(b, ast.Name) and b.id in bases) or (isinstance(b, ast.Attribute) and b.attr in bases)


def _nom_complet(n: ast.AST) -> str | None:
    """``e`` ou ``self.derniere`` : le nom que porte une erreur gardée dans un attribut."""
    if isinstance(n, ast.Name):
        return n.id
    if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name):
        return f"{n.value.id}.{n.attr}"
    return None


def _est_une_erreur_rendue(v: ast.AST) -> bool:
    """P6b : ``tache.exception()``, ``fut.exception()`` : l'erreur d'une tâche finie, rendue par un appel."""
    return isinstance(v, ast.Call) and isinstance(v.func, ast.Attribute) and v.func.attr == "exception" and not v.args and not (isinstance(v.func.value, ast.Name) and v.func.value.id in _BASES)


def _est_un_gather_des_erreurs(v: ast.AST) -> bool:
    """P6b : ``await asyncio.gather(..., return_exceptions=True)`` rend les erreurs elles-mêmes dans sa liste."""
    if isinstance(v, ast.Await):
        v = v.value
    if not (isinstance(v, ast.Call) and isinstance(v.func, (ast.Attribute, ast.Name))):
        return False
    nom = v.func.attr if isinstance(v.func, ast.Attribute) else v.func.id
    return nom == "gather" and any(k.arg == "return_exceptions" and not (isinstance(k.value, ast.Constant) and not k.value.value) for k in v.keywords)


def _noms_d_une_cible(c: ast.AST) -> set[str]:
    if isinstance(c, ast.Name):
        return {c.id}
    if isinstance(c, (ast.Tuple, ast.List)):
        return set().union(*[_noms_d_une_cible(x) for x in c.elts]) if c.elts else set()
    if isinstance(c, ast.Starred):
        return _noms_d_une_cible(c.value)
    return set()


def _est_le_type_seul(n: ast.AST, noms: set[str]) -> bool:
    """type(e).__name__ ou e.__class__.__name__ : seule écriture permise."""
    if not (isinstance(n, ast.Attribute) and n.attr == "__name__"):
        return False
    v = n.value
    if isinstance(v, ast.Call) and isinstance(v.func, ast.Name) and v.func.id == "type" and len(v.args) == 1:
        return _nom_complet(v.args[0]) in noms or _est_une_erreur_rendue(v.args[0])  # type(tache.exception()).__name__ : le type seul
    return isinstance(v, ast.Attribute) and v.attr == "__class__" and _nom_complet(v.value) in noms


def _utilise(n: ast.AST, noms: set[str]) -> bool:
    if _est_le_type_seul(n, noms):
        return False
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "getattr" and len(n.args) > 1:  # getattr(e, "code", None) : un code
        if isinstance(n.args[1], ast.Constant) and n.args[1].value in _ATTRIBUTS_SANS_RISQUE:
            return False
    if isinstance(n, ast.Name):
        return n.id in noms
    if _est_une_erreur_rendue(n):
        return True
    if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and f"{n.value.id}.{n.attr}" in noms:  # self.derniere = e, lu plus loin
        return True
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
    if isinstance(v, (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)):  # [str(s) for s in e.exceptions]
        return _utilise(v, noms)
    if isinstance(v, (ast.Dict, ast.List, ast.Tuple, ast.Set)):  # charge = {"err": str(e)} puis extra=charge
        return any(_derive(c, noms) for c in ast.iter_child_nodes(v) if not isinstance(c, ast.expr_context))
    if isinstance(v, ast.IfExp):
        return _derive(v.body, noms) or _derive(v.orelse, noms)
    if isinstance(v, ast.Await):
        return _est_un_gather_des_erreurs(v) or _derive(v.value, noms)
    if isinstance(v, ast.Call):
        f = v.func
        if _est_une_erreur_rendue(v) or _est_un_gather_des_erreurs(v):
            return True
        if isinstance(f, ast.Attribute) and f.attr in _PILES_TEXTE:  # traceback.format_exc() : le message est dans le texte
            return True
        if isinstance(f, ast.Attribute) and f.attr in {"exc_info", "exception"} and isinstance(f.value, ast.Name) and f.value.id == "sys":
            return True
        if isinstance(f, ast.Name) and f.id == "getattr" and v.args and _utilise(v.args[0], noms):  # getattr(e, "message", "")
            sans_risque = len(v.args) > 1 and isinstance(v.args[1], ast.Constant) and v.args[1].value in _ATTRIBUTS_SANS_RISQUE
            return not sans_risque
        texte = (isinstance(f, ast.Name) and f.id in {"str", "repr", "format"}) or (isinstance(f, ast.Attribute) and f.attr in {"format", "join"})
        return texte and any(_utilise(a, noms) for a in v.args)
    return False


def _porte_la_pile_en_texte(n: ast.AST) -> bool:
    """traceback.format_exc() ou sys.exc_info() écrits dans l'appel : le message de l'erreur y est, sans que son nom paraisse."""
    for c in ast.walk(n):
        if isinstance(c, ast.Call) and isinstance(c.func, ast.Attribute):
            if c.func.attr in _PILES_TEXTE or (c.func.attr in {"exc_info", "exception"} and isinstance(c.func.value, ast.Name) and c.func.value.id == "sys"):
                return True
    return False


def _opt_avec_exception(n: ast.Call) -> bool:
    """logger.opt(exception=...) : seule la méthode ``logger.exception`` est permise (la pile passe alors par le filtre)."""
    if not (isinstance(n.func, ast.Attribute) and n.func.attr == "opt"):
        return False
    return any(k.arg == "exception" and not (isinstance(k.value, ast.Constant) and not k.value.value) for k in n.keywords)


def _noeuds(portee: ast.AST):
    """Les noeuds d'une portée. Pour le module : ceux qui ne sont dans aucune fonction (chaque fonction a sa portée ; sinon un ``raison = str(e)`` d'une fonction condamnerait ``raison`` partout dans le fichier)."""
    if not isinstance(portee, ast.Module):
        yield from ast.walk(portee)
        return
    pile = [portee]
    while pile:
        n = pile.pop()
        yield n
        pile.extend(c for c in ast.iter_child_nodes(n) if not isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)))


def _noms_de_la_fonction(fonction: ast.AST, attributs: frozenset[str] = frozenset()) -> set[str]:
    """Noms d'exception (except ... as x, noms reconnus) et variables qui en dérivent. ``attributs`` : ``self.derniere`` gardés par un autre code du fichier."""
    noms: set[str] = set(attributs)
    for n in _noeuds(fonction):
        if isinstance(n, ast.ExceptHandler) and n.name:
            noms.add(n.name)
        elif isinstance(n, ast.arg) and _NOMS_D_ERREUR.match(n.arg):
            noms.add(n.arg)
        elif isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store) and _NOMS_D_ERREUR.match(n.id):
            noms.add(n.id)
    for _ in range(3):  # variables dérivées : msg = str(e), for sous in groupe.exceptions, résultats de gather(return_exceptions=True)
        for n in _noeuds(fonction):
            if isinstance(n, ast.Assign) and _derive(n.value, noms):
                for cible in n.targets:
                    noms |= _noms_d_une_cible(cible)
            elif isinstance(n, (ast.For, ast.AsyncFor)) and _utilise(n.iter, noms):
                noms |= _noms_d_une_cible(n.target)
            elif isinstance(n, ast.comprehension) and _utilise(n.iter, noms):
                noms |= _noms_d_une_cible(n.target)
    return noms


def _attributs_d_erreur(arbre: ast.AST) -> frozenset[str]:
    """P6b : ``self.derniere = e`` dans une méthode, ``self.derniere`` écrit dans une autre : l'attribut garde l'erreur."""
    trouves: set[str] = set()
    for f in [n for n in ast.walk(arbre) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        noms = _noms_de_la_fonction(f)
        for n in ast.walk(f):
            if isinstance(n, ast.Assign) and _derive(n.value, noms):
                for c in n.targets:
                    nom = _nom_complet(c) if isinstance(c, ast.Attribute) else None
                    if nom:
                        trouves.add(nom)
    return frozenset(trouves)


def _fautes_detaillees(chemin: Path) -> list[tuple[int, str]]:
    """Les appels de journal fautifs du fichier : (ligne, texte de l'appel, espaces réduits)."""
    source = chemin.read_text(encoding="utf-8")
    arbre = ast.parse(source)
    bases = _bases_du_fichier(arbre)
    attributs = _attributs_d_erreur(arbre)
    trouves: dict[int, str] = {}

    def noter(n: ast.Call) -> None:
        texte = re.sub(r"\s+", " ", ast.get_source_segment(source, n) or "")
        if len(texte) > len(trouves.get(n.lineno, "")):
            trouves[n.lineno] = texte

    portees = [n for n in ast.walk(arbre) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))] + [arbre]
    for portee in portees:
        noms = _noms_de_la_fonction(portee, attributs)
        for n in _noeuds(portee):
            if not isinstance(n, ast.Call):
                continue
            if _opt_avec_exception(n) and _a_pour_base_un_journal(n, bases):
                noter(n)
            if not _est_appel_de_journal(n, bases):
                continue
            for mot in n.keywords:
                if mot.arg == "exc_info" and not (isinstance(mot.value, ast.Constant) and not mot.value.value):
                    noter(n)
            valeurs = [*n.args, *[k.value for k in n.keywords if k.arg != "exc_info"]]
            if any(_porte_la_pile_en_texte(a) for a in valeurs) or any(_utilise(a, noms) for a in valeurs):
                noter(n)
    return sorted(trouves.items())


def _fautes_du_fichier(chemin: Path) -> list[int]:
    return [ligne for ligne, _ in _fautes_detaillees(chemin)]


def _hors_amont(detail: list[tuple[int, str]], table: list[str]) -> list[int]:
    """Les lignes fautives qui ne sont pas une ligne de l'amont : texte identique à l'amont et sans ``[.mark]``, sinon c'est la nôtre."""
    reste = Counter(table)
    sortie = []
    for ligne, texte in detail:
        if MARQUEUR_MARK not in texte and reste[texte] > 0:
            reste[texte] -= 1
        else:
            sortie.append(ligne)
    return sortie


def _tous_les_fichiers():
    for dossier in DOSSIERS:
        for p in sorted((API / dossier).rglob("*.py")):
            yield p.relative_to(API).as_posix(), p


def _fautes() -> dict[str, list[int]]:
    return {rel: l for rel, p in _tous_les_fichiers() if (l := _fautes_du_fichier(p))}


def _fautes_hors_amont() -> dict[str, list[int]]:
    table = _lignes_de_l_amont()
    sortie = {}
    for rel, p in _tous_les_fichiers():
        detail = _fautes_detaillees(p)
        if detail and (l := _hors_amont(detail, table.get(rel, []))):
            sortie[rel] = l
    return sortie


def test_aucun_journal_n_ecrit_l_erreur_entiere():
    hors_liste = {rel: l for rel, l in _fautes_hors_amont().items() if rel not in EXCEPTIONS_JUSTIFIEES}
    resume = "\n".join(f"{rel}: lignes {l[:8]}{'…' if len(l) > 8 else ''} ({len(l)})" for rel, l in sorted(hors_liste.items()))
    assert not hors_liste, f"{sum(len(l) for l in hors_liste.values())} journaux écrivent l'erreur entière (écrire type(erreur).__name__) :\n{resume}"


def test_les_exceptions_justifiees_ont_une_raison_et_servent_encore():
    fautes = _fautes()
    for rel, raison in EXCEPTIONS_JUSTIFIEES.items():
        assert raison.strip(), rel
        assert rel in fautes, f"{rel} n'a plus de faute : retirer l'exception"


def test_les_lignes_de_l_amont_servent_encore():
    """Une ligne de la table qui n'est plus une faute du fichier (ou un fichier disparu) sort de la table : elle ne cache rien."""
    for rel, textes in _lignes_de_l_amont().items():
        chemin = API / rel
        assert chemin.exists(), f"{rel} n'existe plus : retirer l'entrée"
        courants = Counter(t for _, t in _fautes_detaillees(chemin) if MARQUEUR_MARK not in t)
        for texte, nombre in Counter(textes).items():
            assert courants[texte] >= nombre, f"{rel} : une ligne de l'amont n'est plus une faute, retirer l'entrée : {texte[:90]}"


def test_une_ligne_mark_dans_un_fichier_de_l_amont_est_vue(tmp_path):
    """P6b, point 3 : un fichier de l'amont retouché par le fork n'est plus exclu en entier. Vu rouge : une ligne ``[.mark] {erreur!r}`` ajoutée à côté d'une ligne de l'amont."""
    amont = 'logger.error(f"Error in the upstream code: {e}")'
    ligne_de_l_amont = f"def f():\n    try:\n        pass\n    except Exception as e:\n        {amont}\n"
    f = tmp_path / "a.py"
    f.write_text(ligne_de_l_amont, encoding="utf-8")
    table = [texte for _, texte in _fautes_detaillees(f)]
    assert len(table) == 1
    assert _hors_amont(_fautes_detaillees(f), table) == []  # la ligne de l'amont reste exclue
    f.write_text(ligne_de_l_amont + '        logger.error(f"[.mark] Retouche du fork : {e!r}")\n', encoding="utf-8")
    assert len(_hors_amont(_fautes_detaillees(f), table)) == 1  # la nôtre est vue
    f.write_text(ligne_de_l_amont.replace("upstream code", "[.mark] upstream code"), encoding="utf-8")
    assert len(_hors_amont(_fautes_detaillees(f), table)) == 1  # même texte qu'à l'amont mais marqué [.mark] ou changé : c'est la nôtre
    f.write_text(ligne_de_l_amont + "        " + amont + "\n", encoding="utf-8")
    assert len(_hors_amont(_fautes_detaillees(f), table)) == 1  # une seconde ligne identique n'est pas dans la table : vue


def test_le_detecteur_ne_signale_pas_un_code_ni_un_rappel(tmp_path):
    """Faux positifs vus le 06/12 : ``e.code`` (un code, jamais le texte) et un paramètre ``on_error`` (un rappel, pas une erreur)."""
    bons = [
        'logger.error(f"x {e.code} {e.status_code}")',
        'logger.error("x %s", getattr(e, "code", None))',
        'logger.error(f"x {on_error}")',
    ]
    for corps in bons:
        f = tmp_path / "b.py"
        f.write_text("def f(on_error=None):" + chr(10) + "    try:" + chr(10) + "        pass" + chr(10) + "    except Exception as e:" + chr(10) + "        " + corps + chr(10), encoding="utf-8")
        assert _fautes_du_fichier(f) == [], corps


def test_le_detecteur_voit_les_formes_interdites(tmp_path):
    """Le détecteur est branché : vu rouge sur chaque forme, vert sur le type seul."""
    mauvais = [
        'logger.error(f"x {e!r}")',
        'logger.error(f"x {e}")',
        'logger.error("x " + str(e))',
        'logger.warning("x %r", e)',
        'logger.error(f"x {repr(e)}")',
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
    f = tmp_path / "e.py"
    f.write_text("def f():\n    try:\n        pass\n    except Exception as e:\n        logger.exception(f'x {e}')\n", encoding="utf-8")
    assert _fautes_du_fichier(f), "logger.exception avec le message de l'erreur écrit"
    f = tmp_path / "b.py"
    f.write_text('def f():\n    try:\n        pass\n    except Exception as e:\n        logger.error(f"x {type(e).__name__} {e.__class__.__name__}")\n', encoding="utf-8")
    assert _fautes_du_fichier(f) == []


def test_logger_exception_est_permis_sans_l_erreur_dans_le_message(tmp_path):
    """R-EV6 : la pile passe par le journal protégé (``masquer_l_exception``) ; seul le message de l'erreur reste interdit."""
    f = tmp_path / "p.py"
    f.write_text("def f():" + chr(10) + "    try:" + chr(10) + "        pass" + chr(10) + "    except Exception:" + chr(10) + "        logger.exception('[.mark] base en panne')" + chr(10), encoding="utf-8")
    assert _fautes_du_fichier(f) == []


def _enveloppe(corps: str) -> str:
    """Un fichier d'essai : le corps (écrit à 4 espaces) est posé dans le ``except`` d'une fonction."""
    tete = "def f(exc_val=None, fut=None):" + chr(10) + "    try:" + chr(10) + "        pass" + chr(10) + "    except Exception as e:" + chr(10) + "        "
    return tete + corps.replace(chr(10) + "    ", chr(10) + "        ") + chr(10)


def test_le_detecteur_voit_les_formes_ratees_du_premier_inventaire(tmp_path):
    """P6b, point 5 : formes que l'inventaire de P6a laissait passer ; chacune vue rouge."""
    mauvais = {
        "exception() d'une tâche": 'tache = asyncio.create_task(x())\n    erreur_de_la_tache = tache.exception()\n    logger.error(f"x {erreur_de_la_tache}")',
        "exception() d'un futur, direct": 'logger.error(f"x {fut.exception()}")',
        "exception() d'un futur, variable": 'cause = fut.exception()\n    logger.warning("x %s", cause)',
        "gather(return_exceptions=True), boucle": 'resultats = await asyncio.gather(a(), b(), return_exceptions=True)\n    for r in resultats:\n        logger.error(f"x {r}")',
        "gather(return_exceptions=True), dépaquetage": 'a, b = await asyncio.gather(x(), y(), return_exceptions=True)\n    logger.error(f"x {b}")',
        "exc_val d'une sortie": 'logger.error(f"x {exc_val}")',
        "alias du journal": 'journal = logger\n    journal.error(f"x {e!r}")',
        "alias getLogger": 'self_log = logging.getLogger("x")\n    self_log.warning(f"x {e}")',
        "erreur gardée dans un attribut": 'self.derniere = e\n    logger.error(f"x {self.derniere}")',
        "sous-erreurs d'un groupe": 'for sous in e.exceptions:\n        logger.error(f"x {sous!r}")',
        "sous-erreurs, compréhension": 'textes = [str(s) for s in e.exceptions]\n    logger.error("x", extra={"t": textes})',
    }
    for nom, corps in mauvais.items():
        f = tmp_path / "m.py"
        f.write_text(_enveloppe(corps), encoding="utf-8")
        assert _fautes_du_fichier(f), nom


def test_l_attribut_garde_par_un_autre_code_du_fichier_est_vu(tmp_path):
    """``self.derniere = e`` dans une méthode, journalisé dans une autre."""
    f = tmp_path / "a.py"
    f.write_text(
        "class C:\n    def garde(self):\n        try:\n            pass\n        except Exception as e:\n            self.derniere = e\n"
        "    def dit(self):\n        logger.error(f'x {self.derniere}')\n",
        encoding="utf-8",
    )
    assert _fautes_du_fichier(f) == [8]


def test_les_formes_ratees_ne_gonflent_pas_les_faux_positifs(tmp_path):
    """Le type seul reste permis sur chaque forme neuve ; un résultat de gather() sans erreurs ou une sortie sans exc_val ne sonne pas."""
    bons = [
        'resultats = await asyncio.gather(a(), b(), return_exceptions=True)\n    for r in resultats:\n        logger.error(f"x {type(r).__name__}")',
        'cause = fut.exception()\n    logger.warning("x %s", type(cause).__name__)',
        'resultats = await asyncio.gather(a(), b())\n    logger.info(f"x {resultats}")',
        'journal = logger\n    journal.error(f"x {type(e).__name__}")',
        'self.derniere = e\n    logger.error(f"x {type(self.derniere).__name__}")',
        'for sous in e.exceptions:\n        logger.error(f"x {type(sous).__name__}")',
        'logger.exception("x")',
    ]
    for corps in bons:
        f = tmp_path / "b.py"
        f.write_text("def f():\n    try:\n        pass\n    except Exception as e:\n        " + corps.replace("\n    ", "\n        ") + "\n", encoding="utf-8")
        assert _fautes_du_fichier(f) == [], corps


def test_une_variable_d_une_autre_fonction_ne_condamne_pas_le_fichier(tmp_path):
    """Faux positifs du 07/12 : ``raison = str(e)`` dans une fonction rendait ``raison`` fautif dans toutes les autres du fichier."""
    f = tmp_path / "a.py"
    f.write_text(
        "def a():\n    try:\n        pass\n    except Exception as e:\n        raison = str(e)\n        return raison\n"
        "def b(raison, verdict):\n    logger.info(f'x {raison} {verdict.statut}')\n"
        "logger.info(f'x {raison}')\n",
        encoding="utf-8",
    )
    assert _fautes_du_fichier(f) == []


def test_le_type_d_une_erreur_rendue_est_permis(tmp_path):
    f = tmp_path / "a.py"
    f.write_text("def f(tache):\n    logger.error(f'x {type(tache.exception()).__name__}')\n", encoding="utf-8")
    assert _fautes_du_fichier(f) == []
    f.write_text("def f(tache):\n    logger.error(f'x {tache.exception()!r}')\n", encoding="utf-8")
    assert _fautes_du_fichier(f) == [2]
