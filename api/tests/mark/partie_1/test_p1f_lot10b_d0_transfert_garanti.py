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
from api.tests.mark.test_transfert_garanti import _appels, _etats, _moteur, _porte_ecrite

NOM = "transferer_au_restaurant"


def _outil() -> SimpleNamespace:
    return SimpleNamespace(
        tool_uuid="outil-de-transfert", name=NOM, description="Passe au restaurant.", category="transfer_call",
        definition={"schema_version": 1, "type": "transfer_call", "config": {"destination_source": "static", "destination": "{{numero_transfert}}", "messageType": "none"}},
    )


async def _moteur_avec_l_outil_du_gabarit(variables: dict):
    """Le vrai ``_outil_de_transfert`` du moteur (pas le faux de l'autre fichier), sur l'outil du gabarit."""
    from api.services.workflow.pipecat_engine import PipecatEngine

    engine = await _moteur()
    engine._call_context_vars.update(variables)
    engine._get_organization_id = AsyncMock(return_value=1)
    engine.lire_outils = AsyncMock(return_value=[_outil()])
    engine._outil_de_transfert = PipecatEngine._outil_de_transfert.__get__(engine)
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
async def test_transfert_garanti_allume_avec_un_numero_regle_le_code_lance_l_outil():
    """Le test précédent ne passe pas à vide : avec un numéro réglé, le même chemin lance l'outil."""
    engine = await _moteur_avec_l_outil_du_gabarit({"numero_transfert": "+33611223344"})
    await _jouer_l_arrivee(engine)
    assert _appels(engine) == [NOM]
    assert _etats(engine) == ["lance"]


# --------------------------------------------------------------------------- l'inventaire : une seule porte

RACINE = Path(__file__).resolve().parents[3] / "services" / "workflow"
# Ces fonctions EXÉCUTENT ou enregistrent un outil déjà choisi : elles ne décident pas de le montrer ni de le lancer.
EXECUTENT = {"register_handlers", "_create_handler", "_handle_transfer_result"}


def _lecteurs_des_outils_de_transfert() -> dict[str, bool]:
    sortie: dict[str, bool] = {}
    for fichier in ("pipecat_engine.py", "pipecat_engine_custom_tools.py"):
        source = (RACINE / fichier).read_text(encoding="utf-8")
        for n in ast.walk(ast.parse(source)):
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                corps = ast.get_source_segment(source, n) or ""
                if "TRANSFER_CALL" in corps and n.name not in EXECUTENT:
                    sortie[f"{fichier}::{n.name}"] = "_transfert_expose" in corps or "_outil_de_transfert_montre" in corps
    return sortie


def test_tout_lecteur_d_un_outil_de_transfert_passe_par_la_porte():
    lecteurs = _lecteurs_des_outils_de_transfert()
    assert lecteurs, "l'inventaire ne voit plus aucun lecteur : il est cassé"
    assert {"pipecat_engine.py::_outil_de_transfert", "pipecat_engine_custom_tools.py::get_tool_schemas"} <= set(lecteurs)
    contournent = sorted(k for k, passe in lecteurs.items() if not passe)
    assert not contournent, f"ces fonctions lisent un outil de transfert sans passer par _transfert_expose : {contournent}"
