"""[.mark] Tranche 10B-d0 : le transfert garanti (réglage éteint par défaut) ne contourne pas la condition de l'outil de transfert.

Une seule porte : ``CustomToolManager._transfert_expose`` (numéro réglé, ouverture, un seul renvoi). Chaque lecteur d'un outil de transfert de l'étape y passe :
- le transfert garanti (``PipecatEngine._outil_de_transfert``) n'ignore plus l'outil dont la destination se rend vide : le code ne lance rien sans numéro ;
- un test d'inventaire casse si une fonction qui lit les outils de transfert d'une étape ne passe pas par la porte.
"""

from __future__ import annotations

import ast
import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from api.services.pipecat.speech_playback import PlaybackOutcome
from api.tests.mark.test_transfert_garanti import _appels, _etats, _moteur, _moteur_fige, _porte_ecrite

NOM = "transferer_au_restaurant"


def _outil(destination: str = "{{numero_transfert}}", *, gabarit: bool = True) -> SimpleNamespace:
    """L'outil de transfert du gabarit (marqué ``pose_par`` ``gabarit``) ou, ``gabarit=False``, un outil ordinaire."""
    config = {"destination_source": "static", "destination": destination, "messageType": "none"}
    if gabarit:
        config["pose_par"] = "gabarit"
    return SimpleNamespace(
        tool_uuid="outil-de-transfert", name=NOM, description="Passe au restaurant.", category="transfer_call",
        definition={"schema_version": 1, "type": "transfer_call", "config": config},
    )


def _outil_lire() -> SimpleNamespace:
    return SimpleNamespace(tool_uuid="outil-lire", name="lire_la_commande", description="Lit.", category="integration", definition={"type": "integration", "config": {}})


def _brancher_les_vrais_lecteurs(engine, outils) -> None:
    from api.services.workflow.pipecat_engine import PipecatEngine

    engine._get_organization_id = AsyncMock(return_value=1)
    engine.lire_outils = AsyncMock(return_value=outils)
    engine._outil_de_transfert = PipecatEngine._outil_de_transfert.__get__(engine)
    engine._outil_de_transfert_a_son_message = PipecatEngine._outil_de_transfert_a_son_message.__get__(engine)


async def _moteur_avec_l_outil_du_gabarit(variables: dict, outil=None, **moteur):
    """Le vrai ``_outil_de_transfert`` du moteur (pas le faux de l'autre fichier), sur l'outil du gabarit (fiche + lire + transfert)."""
    engine = await _moteur(**moteur)
    engine._call_context_vars.update(variables)
    _brancher_les_vrais_lecteurs(engine, [_outil_lire(), outil or _outil()])
    return engine


async def _jouer_l_arrivee(engine) -> None:
    reponse = await _porte_ecrite(engine)
    engine.speech_playback.pending[reponse].finish(PlaybackOutcome.PLAYED)
    await asyncio.sleep(0.05)


@pytest.mark.asyncio
async def test_transfert_garanti_allume_sans_numero_regle_rien_ne_part():
    engine = await _moteur_avec_l_outil_du_gabarit({})
    await _jouer_l_arrivee(engine)
    assert _appels(engine) == []
    assert "lance" not in _etats(engine)


@pytest.mark.asyncio
@pytest.mark.parametrize("destination", ["{{numero_transfert}}", "+33600000000"])
async def test_l_outil_du_gabarit_n_est_jamais_lance_par_le_code_meme_avec_un_numero_regle(destination):
    """Défaut A : l'outil du gabarit est lancé par le modèle SEULEMENT. Sans cela, une commande ordinaire (« Je voudrais une pizza ») transférait dès l'arrivée."""
    engine = await _moteur_avec_l_outil_du_gabarit({"numero_transfert": "+33611223344"}, _outil(destination))
    await _jouer_l_arrivee(engine)
    assert _appels(engine) == []
    assert _etats(engine) == ["sans_outil"]


@pytest.mark.asyncio
async def test_temoin_un_agent_ordinaire_avec_transfert_garanti_transfere_toujours():
    engine = await _moteur_avec_l_outil_du_gabarit({}, _outil("+33600000000", gabarit=False))
    await _jouer_l_arrivee(engine)
    assert _appels(engine) == [NOM]
    assert _etats(engine) == ["lance"]


@pytest.mark.asyncio
@pytest.mark.parametrize("variables", [{"numero_transfert": "+33611223344"}, {}])
async def test_temoin_un_agent_ordinaire_a_la_variable_numero_transfert_sans_marqueur(variables):
    """Pas de marqueur : l'outil est celui d'un agent ordinaire. Avec un numéro, le code le lance comme avant la tranche ; sans numéro, il est montré (et le geste dira l'échec)."""
    engine = await _moteur_avec_l_outil_du_gabarit(variables, _outil(gabarit=False))
    await _jouer_l_arrivee(engine)
    assert _appels(engine) == [NOM]
    assert _etats(engine) == ["lance"]


@pytest.mark.asyncio
async def test_la_mise_en_relation_figee_ignore_l_outil_du_gabarit():
    """Même défaut par l'autre chemin : le réglage « mise en relation » ne dit jamais « Je vous mets en relation » devant l'outil du gabarit."""
    engine = await _moteur_fige(etat="OUVERT")
    engine._call_context_vars.update({"numero_transfert": "+33611223344"})
    _brancher_les_vrais_lecteurs(engine, [_outil_lire(), _outil()])
    assert await engine.transfert_fige_a_l_ouverture(engine.active_agent, "etape") is None


@pytest.mark.asyncio
async def test_temoin_la_mise_en_relation_figee_sert_toujours_un_outil_ordinaire():
    engine = await _moteur_fige(etat="OUVERT")
    _brancher_les_vrais_lecteurs(engine, [_outil_lire(), _outil("+33600000000", gabarit=False)])
    assert await engine.transfert_fige_a_l_ouverture(engine.active_agent, "etape")


# --------------------------------------------------------------------------- l'inventaire : une seule porte

RACINE = Path(__file__).resolve().parents[3] / "services" / "workflow"
# Ces fonctions EXÉCUTENT ou enregistrent un outil déjà choisi : elles ne décident pas de le montrer ni de le lancer.
EXECUTENT = {"register_handlers", "_create_handler", "_handle_transfer_result"}


LA_PORTE = {"_transfert_expose", "_outil_de_transfert_montre"}


def _nomme(noeud: ast.AST) -> set[str]:
    """Ce qui désigne la catégorie : ``ToolCategory.TRANSFER_CALL`` ou la chaîne ``'transfer_call'`` comparée (une comparaison à la chaîne est un lecteur aussi)."""
    noms = {n.attr for n in ast.walk(noeud) if isinstance(n, ast.Attribute)} | {n.id for n in ast.walk(noeud) if isinstance(n, ast.Name)}
    if any(isinstance(k, ast.Constant) and k.value == "transfer_call" for c in ast.walk(noeud) if isinstance(c, ast.Compare) for k in ast.walk(c)):
        noms.add("TRANSFER_CALL")
    return noms


def _appelle_la_porte(fonction: ast.AST) -> bool:
    """Un VRAI appel (``x._transfert_expose(...)``), jamais le mot dans un commentaire, une chaîne ou une docstring."""
    for n in ast.walk(fonction):
        if isinstance(n, ast.Call):
            f = n.func
            if (isinstance(f, ast.Attribute) and f.attr in LA_PORTE) or (isinstance(f, ast.Name) and f.id in LA_PORTE):
                return True
    return False


def _lecteurs_des_outils_de_transfert() -> dict[str, bool]:
    sortie: dict[str, bool] = {}
    for fichier in ("pipecat_engine.py", "pipecat_engine_custom_tools.py"):
        source = (RACINE / fichier).read_text(encoding="utf-8")
        for n in ast.walk(ast.parse(source)):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and "TRANSFER_CALL" in _nomme(n) and n.name not in EXECUTENT:
                sortie[f"{fichier}::{n.name}"] = _appelle_la_porte(n)
    return sortie


def test_l_inventaire_voit_une_comparaison_a_la_chaine_transfer_call():
    lecteur = ast.parse("async def f(o):\n    return [t for t in o if t.category == 'transfer_call']").body[0]
    docstring = ast.parse('def f(o):\n    """transfer_call"""\n    return 1').body[0]
    assert "TRANSFER_CALL" in _nomme(lecteur)
    assert "TRANSFER_CALL" not in _nomme(docstring)


def test_l_inventaire_voit_un_appel_et_pas_un_mot_dans_un_commentaire():
    avec_appel = ast.parse("def f(x):\n    return self._transfert_expose(x)")
    avec_mot = ast.parse('def f(x):\n    """_transfert_expose"""\n    # _outil_de_transfert_montre\n    return "_transfert_expose"')
    assert _appelle_la_porte(avec_appel) is True
    assert _appelle_la_porte(avec_mot) is False


def test_tout_lecteur_d_un_outil_de_transfert_passe_par_la_porte():
    lecteurs = _lecteurs_des_outils_de_transfert()
    assert lecteurs, "l'inventaire ne voit plus aucun lecteur : il est cassé"
    assert {"pipecat_engine.py::_outil_de_transfert", "pipecat_engine_custom_tools.py::get_tool_schemas"} <= set(lecteurs)
    contournent = sorted(k for k, passe in lecteurs.items() if not passe)
    assert not contournent, f"ces fonctions lisent un outil de transfert sans passer par _transfert_expose : {contournent}"
