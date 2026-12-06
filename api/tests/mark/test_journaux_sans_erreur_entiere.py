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

API = Path(__file__).resolve().parents[2]
DOSSIERS = ("services", "routes")

# fichier (chemin relatif à api/services, avec /) -> raison. Vide tant qu'aucune exception n'est justifiée.
EXCEPTIONS_JUSTIFIEES: dict[str, str] = {
    "services/resume_appel/generation.py": "BudgetDuRole.message est un texte écrit par .mark (nom du rôle et plafond), jamais le texte d une erreur de base ou de fournisseur",
}

# Code de l'AMONT (Dograh d'origine, upstream/main, point commun 4e6cb22b) : jamais touché (brief du 06/12, git merge-tree contre l'amont = conflits de la base 7415e7322).
# Sa pile est protégée par le journal (masquer_l_exception), son message l'est par le seul amont : on ne le réécrit pas.
FICHIERS_DE_L_AMONT: tuple[str, ...] = (
    "routes/agent_stream.py",
    "routes/knowledge_base.py",
    "routes/main.py",
    "routes/organization.py",
    "routes/organization_usage.py",
    "routes/public_agent.py",
    "routes/public_download.py",
    "routes/public_embed.py",
    "routes/s3_signed_url.py",
    "routes/service_keys.py",
    "routes/telephony.py",
    "routes/turn_credentials.py",
    "routes/webrtc_signaling.py",
    "routes/workflow.py",
    "routes/workflow_recording.py",
    "services/call_concurrency/rate_limiter.py",
    "services/call_concurrency/service.py",
    "services/campaign/campaign_call_dispatcher.py",
    "services/campaign/campaign_event_protocol.py",
    "services/campaign/campaign_orchestrator.py",
    "services/campaign/circuit_breaker.py",
    "services/campaign/sources/csv.py",
    "services/configuration/ai_model_configuration.py",
    "services/filesystem/minio.py",
    "services/gen_ai/embedding/azure_openai_service.py",
    "services/gen_ai/embedding/factory.py",
    "services/gen_ai/embedding/openai_service.py",
    "services/gender/build_model.py",
    "services/gender/gender_service.py",
    "services/integrations/noveum/collector.py",
    "services/integrations/noveum/completion.py",
    "services/integrations/noveum/runtime.py",
    "services/integrations/paygent/collector.py",
    "services/integrations/paygent/completion.py",
    "services/integrations/tuner/completion.py",
    "services/observability/call_events/recorder.py",
    "services/observability/loop_exceptions.py",
    "services/organization_bootstrap.py",
    "services/organization_preferences.py",
    "services/telephony/ari_manager.py",
    "services/telephony/call_transfer_manager.py",
    "services/telephony/external_pbx_writeback.py",
    "services/telephony/providers/ari/channel_registry.py",
    "services/telephony/providers/ari/provider.py",
    "services/telephony/providers/ari/strategies.py",
    "services/telephony/providers/cloudonix/__init__.py",
    "services/telephony/providers/cloudonix/provider.py",
    "services/telephony/providers/cloudonix/routes.py",
    "services/telephony/providers/cloudonix/strategies.py",
    "services/telephony/providers/exotel/provider.py",
    "services/telephony/providers/exotel/routes.py",
    "services/telephony/providers/plivo/__init__.py",
    "services/telephony/providers/plivo/provider.py",
    "services/telephony/providers/plivo/strategies.py",
    "services/telephony/providers/telnyx/__init__.py",
    "services/telephony/providers/telnyx/provider.py",
    "services/telephony/providers/telnyx/strategies.py",
    "services/telephony/providers/twilio/provider.py",
    "services/telephony/providers/twilio/strategies.py",
    "services/telephony/providers/vobiz/__init__.py",
    "services/telephony/providers/vobiz/provider.py",
    "services/telephony/providers/vobiz/routes.py",
    "services/telephony/providers/vonage/provider.py",
    "services/tool_management.py",
    "services/user_onboarding.py",
    "services/worker_sync/protocol.py",
    "services/workflow_run_artifacts.py",
    "services/workflow_run_billing.py",
    "services/workflow_run_failure.py",
)

# Préfixes (dossier ou fichier) laissés à P6b : zone de P3 (fusion en cours) et amont trop vaste.
A_TRAITER_EN_P6B: dict[str, str] = {
    "services/alertes_agent/": "zone P3, à traiter en P6b après la fusion de P3",
    "services/apres_appel/": "zone P3, à traiter en P6b après la fusion de P3",
    "services/conservation_appels/": "zone P3, à traiter en P6b après la fusion de P3",
    "services/panne/": "zone P3, à traiter en P6b après la fusion de P3",
    "services/tri/alertes.py": "zone P3, à traiter en P6b après la fusion de P3",
    "services/restauration/caisse/annulation_caisse.py": "zone P3, à traiter en P6b après la fusion de P3",
    "services/restauration/caisse/envoi_a_la_fin.py": "zone P3, à traiter en P6b après la fusion de P3",
    "services/restauration/caisse/envoi_caisse.py": "zone P3, à traiter en P6b après la fusion de P3",
    "services/workflow/": "mélange d'amont (non touché) et de fichiers .mark : les fichiers .mark restent à traiter en P6b",
    "services/pipecat/": "mélange d'amont (non touché) et de fichiers .mark : les fichiers .mark restent à traiter en P6b",
}

_NIVEAUX = {"debug", "info", "warning", "warn", "error", "exception", "critical", "success", "trace", "log", "fatal"}
_BASES = {"logger", "log", "_logger", "_log", "logging", "LOGGER", "LOG"}
_ATTRIBUTS_SANS_RISQUE = {"code", "status", "status_code", "errno", "sqlstate", "pgcode"}  # un code, jamais le texte
_PILES_TEXTE = {"format_exc", "format_exception", "format_exception_only", "print_exc", "print_exception", "format_stack"}
_NOMS_D_ERREUR = re.compile(r"^(?!on_)(e|ex|exc|err|error|erreur|exception|exc_info|e\d|.+_(exc|err|error|erreur|exception))$")


def _est_appel_de_journal(n: ast.Call) -> bool:
    f = n.func
    if isinstance(f, ast.Name):
        return f.id == "print"
    if isinstance(f, ast.Attribute) and f.attr in _NIVEAUX | {"bind", "contextualize"}:
        b = f.value
        while isinstance(b, ast.Call) and isinstance(b.func, ast.Attribute):  # logger.opt(...).error(...)
            b = b.func.value
        if isinstance(b, ast.Attribute):
            return b.attr in _BASES
        return isinstance(b, ast.Name) and b.id in _BASES
    return False


def _a_pour_base_un_journal(n: ast.Call) -> bool:
    b = n.func.value if isinstance(n.func, ast.Attribute) else None
    return (isinstance(b, ast.Name) and b.id in _BASES) or (isinstance(b, ast.Attribute) and b.attr in _BASES)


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
    if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "getattr" and len(n.args) > 1:  # getattr(e, "code", None) : un code
        if isinstance(n.args[1], ast.Constant) and n.args[1].value in _ATTRIBUTS_SANS_RISQUE:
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
    if isinstance(v, (ast.Dict, ast.List, ast.Tuple, ast.Set)):  # charge = {"err": str(e)} puis extra=charge
        return any(_derive(c, noms) for c in ast.iter_child_nodes(v) if not isinstance(c, ast.expr_context))
    if isinstance(v, ast.IfExp):
        return _derive(v.body, noms) or _derive(v.orelse, noms)
    if isinstance(v, ast.Call):
        f = v.func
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
            if not isinstance(n, ast.Call):
                continue
            if _opt_avec_exception(n) and _a_pour_base_un_journal(n):
                lignes.add(n.lineno)
            if not _est_appel_de_journal(n):
                continue
            for mot in n.keywords:
                if mot.arg == "exc_info" and not (isinstance(mot.value, ast.Constant) and not mot.value.value):
                    lignes.add(n.lineno)
            valeurs = [*n.args, *[k.value for k in n.keywords if k.arg != "exc_info"]]
            if any(_porte_la_pile_en_texte(a) for a in valeurs) or (noms and any(_utilise(a, noms) for a in valeurs)):
                lignes.add(n.lineno)
    return sorted(lignes)


def _tous_les_fichiers():
    for dossier in DOSSIERS:
        for p in sorted((API / dossier).rglob("*.py")):
            yield p.relative_to(API).as_posix(), p


def _fautes() -> dict[str, list[int]]:
    return {rel: l for rel, p in _tous_les_fichiers() if (l := _fautes_du_fichier(p))}


def test_aucun_journal_n_ecrit_l_erreur_entiere():
    fautes = _fautes()
    hors_liste = {
        rel: l
        for rel, l in fautes.items()
        if rel not in EXCEPTIONS_JUSTIFIEES and rel not in FICHIERS_DE_L_AMONT and not any(rel == pre or (pre.endswith("/") and rel.startswith(pre)) for pre in A_TRAITER_EN_P6B)
    }
    resume = "\n".join(f"{rel}: lignes {l[:8]}{'…' if len(l) > 8 else ''} ({len(l)})" for rel, l in sorted(hors_liste.items()))
    assert not hors_liste, f"{sum(len(l) for l in hors_liste.values())} journaux écrivent l'erreur entière (écrire type(erreur).__name__) :\n{resume}"


def test_les_exceptions_justifiees_ont_une_raison_et_servent_encore():
    fautes = _fautes()
    for rel, raison in EXCEPTIONS_JUSTIFIEES.items():
        assert raison.strip(), rel
        assert rel in fautes, f"{rel} n'a plus de faute : retirer l'exception"


def test_les_fichiers_de_l_amont_servent_encore():
    """Une entrée qui n'a plus de faute (ou qui n'existe plus) sort de la liste : elle ne cache rien."""
    fautes = _fautes()
    for rel in FICHIERS_DE_L_AMONT:
        assert rel in fautes, f"{rel} n'a plus de faute : retirer l'entrée"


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
