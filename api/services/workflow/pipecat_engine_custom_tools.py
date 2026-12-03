"""Custom tool management for PipecatEngine.

This module handles fetching, registering, and executing user-defined tools
during workflow execution.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from loguru import logger
from pipecat.adapters.schemas.function_schema import FunctionSchema
from pipecat.frames.frames import FunctionCallResultProperties
from pipecat.services.llm_service import FunctionCallParams
from pipecat.utils.enums import EndTaskReason

from api.services.pipecat.main_passee import muter
from api.db import db_client
from api.enums import ToolCategory, WorkflowRunMode
from api.services.annonce.constantes import OUVERT, SUR_RENDEZ_VOUS
from api.services.apres_appel.demande_de_rappel import (
    creer_gestionnaire as creer_gestionnaire_de_rappel,
)
from api.services.apres_appel.demande_de_rappel import est_un_outil_de_rappel
from api.services.integrations.connectors.catalogue import version_du_gabarit
from api.services.apres_appel.rappels import CLE_RAPPEL, ORIGINE_TRANSFERT
from api.services.groupe.prechauffage import precharge_de
from api.services.groupe.reglages_passation import (
    LIGNE_RENVOI_DEJA_ECHOUE,
    attente_de,
    chemin_du_son,
    renvoi_unique_actif,
)
from api.services.groupe.passations import (
    MESSAGE_REFUS,
    demande_de,
    est_un_outil_de_passation,
    refus_de_passation,
    tracer_passation,
)
from api.services.pipecat.audio_playback import play_audio_loop
from api.services.pipecat.reponse_avalee import noter_un_outil_de_fiche, noter_un_outil_de_passation
from api.services.pipecat.speech_playback import PlaybackOutcome, SpeechPlayback
from api.services.telephony.call_transfer_manager import get_call_transfer_manager
from api.services.actions_communes.transfert import (
    CONSIGNE_ECHEC_TRANSFERT_GRAND_GROUPE,
    CONSIGNE_ECHEC_TRANSFERT_GRAND_GROUPE_DEJA_DIT,
    CONSIGNE_ECHEC_TRANSFERT_DEMANDE_NOTEE,
    CONSIGNE_ECHEC_TRANSFERT_DEMANDE_NOTEE_DEJA_DIT,
    l_echec_est_celui_d_un_grand_groupe,
    l_echec_laisse_une_demande_non_reglee,
)
from api.services.equipe.transferts_humains import (
    ETAPE_ISSUE,
    delai_d_attente,
    detection_allumee,
    issue_du_resultat,
    masquer as masquer_cible,
    noter as noter_issue,
    phrase_du_salarie,
    un_renvoi_a_echoue,
)
from api.services.telephony.external_pbx import resolve_external_pbx_field_mappings
from api.services.telephony.factory import get_telephony_provider_for_run
from api.services.telephony.transfer_event_protocol import TransferContext
from api.services.tests_rejouables.simulation import simuler_si_rejeu
from api.services.workflow import action_non_aboutie, nom_d_outil_abime, passage_unique
from api.services.workflow.enveloppe_des_actions import envelopper_l_action
from api.services.workflow.renvoi_en_test import (
    ACCEPTE,
    REFUSE,
    attendre_la_decision,
    est_un_essai,
)
from api.services.workflow.tools.calculator import get_calculator_tools, safe_calculator
from api.services.workflow.tools.custom_tool import (
    delai_total_s,
    execute_http_tool,
    tool_to_function_schema,
)
from api.services.outils_mark.comportement import executer_avec_comportement
from api.services.outils_mark.pour_la_voix import avec_consigne_de_parole, avec_restitution, echec_pour_la_voix
from api.services.workflow.tools.transfer_resolver import (
    TransferResolutionError,
    resolve_transfer_config,
)
from api.utils.template_renderer import render_template

if TYPE_CHECKING:
    from api.services.workflow.mcp_tool_session import McpToolSession
    from api.services.workflow.pipecat_engine import PipecatEngine


_TRANSFER_PLAYBACK_START_TIMEOUT_SECS = 5.0
_TRANSFER_PLAYBACK_FINISH_TIMEOUT_SECS = 30.0
_TRANSFER_EXTERNAL_PBX_API_TIMEOUT_SECS = 30.0
_TRANSFER_POST_HANDOFF_DELAY_SECS = 4.0


POSE_PAR_LE_GABARIT = "gabarit"


def outil_du_gabarit(tool: Any) -> bool:
    """[.mark] 10B-d0 : l'outil de transfert posé par le gabarit : SEUL le marqueur ``config.pose_par`` = ``gabarit`` le désigne (écrit par le serveur : l'installation le pose,
    la route outil le garde et un client de l'API ne peut pas le poser). ``{{numero_transfert}}`` est une variable documentée pour tous les agents : elle ne désigne rien.
    Cet outil est lancé par le MODÈLE seulement : le code (transfert garanti, mise en relation figée) l'ignore ; sans numéro réglé il n'est pas montré."""
    config = (getattr(tool, "definition", None) or {}).get("config") or {}
    return config.get("pose_par") == POSE_PAR_LE_GABARIT


def _render_transfer_destination(
    destination_template: Any,
    call_context_vars: Optional[Dict[str, Any]],
    gathered_context_vars: Optional[Dict[str, Any]],
) -> str:
    """Resolve a transfer destination template into a concrete provider target."""

    initial_context = dict(call_context_vars or {})
    render_context: Dict[str, Any] = {
        **initial_context,
        "initial_context": initial_context,
        "gathered_context": dict(gathered_context_vars or {}),
    }
    rendered = render_template(destination_template, render_context)
    if rendered is None:
        return ""
    return str(rendered).strip()


def get_function_schema(
    function_name: str,
    description: str,
    *,
    properties: Dict[str, Any] | None = None,
    required: List[str] | None = None,
) -> FunctionSchema:
    """Create a FunctionSchema definition that can later be transformed into
    the provider-specific format (OpenAI, Gemini, etc.).

    The helper keeps the public signature backward-compatible – callers that
    only pass ``function_name`` and ``description`` continue to work and will
    define a parameter-less function.
    """

    return FunctionSchema(
        name=function_name,
        description=description,
        properties=properties or {},
        required=required or [],
    )


# [.mark] Lot 2 (K15) : ce que le modèle lit quand un renvoi vers un humain n'a pas abouti. Une consigne
# pour lui, jamais une phrase destinée à l'appelant ; aucun mot de métier.
CONSIGNE_ECHEC_TRANSFERT = (
    "Le transfert n'a pas abouti. Prends la demande de l'appelant pour un rappel."
)

# Marge (s) au-dessus de la durée maximale des essais d'un outil, pour l'échéance de l'appel de fonction.
MARGE_ECHEANCE_S = 5.0


class CustomToolManager:
    """Manager for custom tool registration and execution.

    This class handles:
      1. Fetching tools from the database based on tool UUIDs
      2. Converting tools to LLM function schemas
      3. Registering tool execution handlers with the LLM
      4. Executing tools when invoked by the LLM
    """

    def __init__(self, engine: "PipecatEngine", agent=None) -> None:
        self._engine = engine
        self._agent = agent or engine.active_agent

    async def _play_config_message(
        self, config: dict, *, append_to_context: bool = False
    ) -> SpeechPlayback | None:
        """Queue configured text or audio, returning its playback operation."""
        message_type = config.get("messageType", "none")
        if message_type == "audio" and config.get("audioRecordingId"):
            return await self._engine.queue_speech(
                recording_pk=int(config["audioRecordingId"]),
                append_to_context=append_to_context,
            )
        if message_type == "custom" and config.get("customMessage"):
            return await self._engine.queue_speech(
                config["customMessage"], append_to_context=append_to_context
            )
        return None

    async def _lire_outils(self, tool_uuids: list[str], organization_id: int) -> list:
        """[.mark] Lot 6 : les outils d'une étape, lus dans le cache de préchauffage de l'appel
        quand il les a déjà chargés (aucune requête), sinon en base comme avant."""
        # [.mark] SA-L3d (décision 21) : les versions d'outils figées par la version d'agent qui joue.
        versions = getattr(getattr(self._agent, "workflow", None), "outils_epingles", None)
        precharge = precharge_de(self._engine)
        if precharge is None:
            if versions:
                return await db_client.get_tools_by_uuids(tool_uuids, organization_id, versions=versions)
            return await db_client.get_tools_by_uuids(tool_uuids, organization_id)
        return await precharge.outils(
            tool_uuids, organization_id, db_client.get_tools_by_uuids, versions
        )

    async def get_organization_id(self) -> Optional[int]:
        """Get the organization ID from the engine (shared cache)."""
        return await self._engine._get_organization_id()

    async def get_tool_schemas(
        self,
        tool_uuids: list[str],
        mcp_tool_filters: Optional[dict[str, list[str]]] = None,
    ) -> list[FunctionSchema]:
        """Fetch custom tools and convert them to function schemas.

        Args:
            tool_uuids: List of tool UUIDs to fetch
            mcp_tool_filters: Optional per-node filter mapping tool_uuid → list of
                raw MCP tool names to expose. None (default) exposes all tools.
                Empty dict or entry with [] suppresses all tools for that uuid.

        Returns:
            List of FunctionSchema objects for LLM
        """
        organization_id = await self.get_organization_id()
        if not organization_id:
            logger.warning("Cannot fetch custom tools: organization_id not available")
            return []

        try:
            tools = await self._lire_outils(tool_uuids, organization_id)
            # [.mark] Chantier Partie 1, lot 6 (6.11) : les passages de l'étape en un seul outil ``passer_a``, en tête (réglage éteint par défaut).
            passages = self._passages_uniques(tools)

            schemas: list[FunctionSchema] = []
            for tool in tools:
                if tool in passages:
                    continue
                if tool.category == ToolCategory.CALCULATOR.value:
                    # Built-in calculator: return pre-defined schemas
                    for tool_def in get_calculator_tools():
                        func = tool_def["function"]
                        schemas.append(
                            get_function_schema(
                                func["name"],
                                func["description"],
                                properties=func["parameters"]["properties"],
                                required=func["parameters"]["required"],
                            )
                        )
                    continue

                # [.mark] Lot 6 (K3) : pas de transfert d'appel montré au modèle quand
                # l'entreprise est fermée (ou qu'un renvoi a déjà échoué).
                if tool.category == ToolCategory.TRANSFER_CALL.value and not self._transfert_expose(tool):
                    continue

                if tool.category == ToolCategory.MCP.value:
                    session = self._agent.mcp_sessions.get(tool.tool_uuid)
                    if session is None or not session.available:
                        logger.warning(
                            f"MCP tool '{tool.name}' ({tool.tool_uuid}) "
                            f"unavailable; skipping"
                        )
                        continue
                    allowed = (
                        None
                        if mcp_tool_filters is None
                        else set(mcp_tool_filters.get(tool.tool_uuid, []))
                    )
                    schemas.extend(session.function_schemas(allowed))
                    continue

                # [.mark] l-agent-travaille, L5: a connector's action (its declared parameters).
                if tool.category == ToolCategory.INTEGRATION.value:
                    from api.services.integrations.connectors import outil as integration
                    from api.services.modules.appel import outil_coupe_dans_l_appel

                    # [.mark] cloture-code, F8 (M4): a switched-off module leaves no tool in the call.
                    if outil_coupe_dans_l_appel(self._engine, tool):
                        continue
                    nom = tool_to_function_schema(tool)["function"]["name"]
                    # l-agent-collegue (C7): a closed list built at pick-up is read here.
                    fs = integration.schema(tool, nom, getattr(self._engine, "_call_context_vars", None), version_du_gabarit(self._agent))  # T49 : le nœud de CET agent
                    if fs is not None:
                        schemas.append(fs)
                    continue

                raw_schema = tool_to_function_schema(tool)
                function_name = raw_schema["function"]["name"]
                if est_un_outil_de_passation(tool):
                    # [.mark] Lot 1 (K1) : le cerveau sait quels outils sont des passations.
                    noter_un_outil_de_passation(getattr(self._agent, "llm", None), function_name)

                # Convert to FunctionSchema object for compatibility with update_llm_context
                func_schema = get_function_schema(
                    function_name,
                    raw_schema["function"]["description"],
                    properties=raw_schema["function"]["parameters"].get(
                        "properties", {}
                    ),
                    required=raw_schema["function"]["parameters"].get("required", []),
                )
                schemas.append(func_schema)

            if passages:
                f = passage_unique.schema(passages)["function"]
                noter_un_outil_de_passation(getattr(self._agent, "llm", None), passage_unique.NOM)
                schemas.insert(0, get_function_schema(f["name"], f["description"], properties=f["parameters"]["properties"], required=f["parameters"]["required"]))
            logger.debug(
                f"Loaded {len(schemas)} custom tools for node: "
                f"{[s.name for s in schemas]}"
            )
            return schemas

        except Exception as e:
            logger.error(f"Failed to fetch custom tools: {e}")
            return []

    async def register_handlers(
        self,
        tool_uuids: list[str],
        mcp_tool_filters: Optional[dict[str, list[str]]] = None,
    ) -> None:
        """Register custom tool execution handlers with the LLM.

        Args:
            tool_uuids: List of tool UUIDs to register handlers for
            mcp_tool_filters: Optional per-node filter mapping tool_uuid → list of
                raw MCP tool names to expose. None (default) exposes all tools.
                Empty dict or entry with [] suppresses all tools for that uuid.
        """
        organization_id = await self.get_organization_id()
        if not organization_id:
            logger.warning(
                "Cannot register custom tool handlers: organization_id not available"
            )
            return

        try:
            tools = await self._lire_outils(tool_uuids, organization_id)
            passages = self._passages_uniques(tools)
            if passages:
                self._enregistrer_le_passage_unique(passages)

            for tool in tools:
                if tool in passages:
                    continue
                if tool.category == ToolCategory.CALCULATOR.value:
                    self._register_calculator_handler()
                    logger.debug(
                        f"Registered calculator tool handler "
                        f"(tool_uuid: {tool.tool_uuid})"
                    )
                    continue

                # [.mark] SA-22 (C18) : l'outil doit-il avoir abouti avant la fin de l'appel ? (case de l'outil, sinon : il écrit)
                if tool.category != ToolCategory.MCP.value:
                    try:
                        action_non_aboutie.inscrire_l_outil(
                            self._engine, tool_to_function_schema(tool)["function"]["name"], tool
                        )
                        # [.mark] Agent fiable (17/11) : le connecteur de l'outil, pour donner son état au modèle (``etat_des_connecteurs``).
                        from api.services.workflow import etat_des_connecteurs

                        etat_des_connecteurs.inscrire_l_outil(
                            self._engine, tool_to_function_schema(tool)["function"]["name"], tool
                        )
                    except Exception:  # noqa: BLE001
                        pass

                if tool.category == ToolCategory.MCP.value:
                    session = self._agent.mcp_sessions.get(tool.tool_uuid)
                    if session is None or not session.available:
                        logger.warning(
                            f"MCP tool '{tool.name}' ({tool.tool_uuid}) "
                            f"unavailable; skipping handler registration"
                        )
                        continue
                    allowed = (
                        None
                        if mcp_tool_filters is None
                        else set(mcp_tool_filters.get(tool.tool_uuid, []))
                    )
                    mcp_schemas = session.function_schemas(allowed)
                    for fs in mcp_schemas:
                        action_non_aboutie.inscrire_l_outil(self._engine, fs.name, tool)
                    for fs in mcp_schemas:
                        self._agent.llm.register_function(
                            fs.name,
                            self._agent.bind_tool(
                                self._engine,
                                envelopper_l_action(
                                    self._engine,
                                    fs.name,
                                    # [.mark] passages-fiables (rejeu d'un test) : simulé, jamais exécuté ; hors rejeu : tel quel.
                                    simuler_si_rejeu(
                                        self._engine,
                                        tool.category,
                                        fs.name,
                                        self._create_mcp_handler(
                                            session, fs.name, (tool.definition or {}).get("config", {}) or {}
                                        ),
                                    ),
                                    self._agent,
                                ),
                                timeout_secs=session.call_timeout_secs,
                            ),
                            timeout_secs=session.call_timeout_secs,
                        )
                    logger.debug(
                        f"Registered {len(mcp_schemas)} MCP "
                        f"handlers for tool '{tool.name}' ({tool.tool_uuid})"
                    )
                    continue

                # [.mark] l-agent-travaille, L5: a connector's action. Its deadline is its own
                # (the fallback phrase is said past it); Pipecat's is a margin above.
                if tool.category == ToolCategory.INTEGRATION.value:
                    from api.services.integrations.connectors import outil as integration
                    from api.services.modules.appel import outil_coupe_dans_l_appel

                    # [.mark] cloture-code, F8 (M4): the same rule as the schemas above.
                    if outil_coupe_dans_l_appel(self._engine, tool):
                        continue
                    nom = tool_to_function_schema(tool)["function"]["name"]
                    if integration.schema(tool, nom) is None:
                        continue
                    # [.mark] Appel 2631 : le nom vu par le modèle, pour le code qui lui nomme un outil (où va la réponse, l'action à finir).
                    integration.retenir_le_nom(getattr(self._engine, "_gathered_context", None), tool, nom)
                    if integration.config_de(tool).get("action") == "fiche":
                        noter_un_outil_de_fiche(getattr(self._agent, "llm", None), nom)  # P5 : sa fiche aux arguments illisibles est refusée par la porte, jamais un tour muet
                    delai = float(integration.config_de(tool).get("delai_ms") or 5000) / 1000
                    # l-agent-collegue (L2): an internal action may transfer the call; it gets
                    # the transfer's deadline and its place as a workflow-control boundary.
                    # l-agent-collegue (L5): only an internal connector that may transfer
                    # (the team's) is a boundary; the planner's are ordinary actions.
                    interne_ = integration.connecteur_interne(tool)
                    interne = interne_ is not None and interne_.peut_transferer
                    if interne:
                        from api.services.equipe.diriger import delai_du_transfert

                        delai = delai_du_transfert(tool) - 5.0
                    self._agent.llm.register_function(
                        nom,
                        self._agent.bind_tool(
                            self._engine,
                            envelopper_l_action(
                                self._engine,
                                nom,
                                # [.mark] passages-fiables (rejeu d'un test) : simulé, jamais exécuté ; hors rejeu : tel quel.
                                simuler_si_rejeu(
                                    self._engine,
                                    tool.category,
                                    nom,
                                    integration.creer_gestionnaire(self, tool, nom),
                                    # SA-18 (C15) : une action locale d'un connecteur interne (aucun tiers) est jouée pour de vrai au rejeu.
                                    local=integration.action_locale(tool),
                                    # Partie 1, lot 6 : jouée pour de vrai aussi quand sa prise ne parle à aucun client (démo, essai).
                                    sans_tiers=integration.sans_tiers_de(self, tool),
                                ),
                                self._agent,
                                garde=not interne,
                            ),
                            # [.mark] b10e829f (lot 3 de cloture-code) : le délai de l'action
                            # reste le nôtre, jamais les 10 s par défaut de l'amont.
                            is_node_transition=interne,
                            timeout_secs=delai + 5.0,
                        ),
                        timeout_secs=delai + 5.0,
                        is_node_transition=interne,
                    )
                    integration.inscrire_l_anticipation(
                        self._engine, tool, nom, organization_id
                    )
                    continue

                schema = tool_to_function_schema(tool)
                function_name = schema["function"]["name"]

                # Create and register the handler
                handler, timeout_secs = self._create_handler(tool, function_name)
                # End-call and transfer-call tools are workflow-control
                # boundaries even though they do not necessarily select another
                # graph node. Give them the same ordering guarantees as an
                # explicit node-transition function.
                is_node_transition = tool.category in {
                    ToolCategory.END_CALL.value,
                    ToolCategory.TRANSFER_CALL.value,
                    ToolCategory.TRANSFER_AGENT.value,
                }
                self._agent.llm.register_function(
                    function_name,
                    self._agent.bind_tool(
                        self._engine,
                        handler,
                        is_node_transition=is_node_transition,
                        timeout_secs=timeout_secs,
                    ),
                    timeout_secs=timeout_secs,
                    is_node_transition=is_node_transition,
                )

                logger.debug(
                    f"Registered custom tool handler: {function_name} "
                    f"(tool_uuid: {tool.tool_uuid})"
                )

            # Lot 24 : le nom d'outil abîmé est rattaché ou refusé en clair (éteint par défaut ; jamais dans Pipecat).
            nom_d_outil_abime.installer(self._engine, self._agent.llm)

        except Exception as e:
            logger.error(f"Failed to register custom tool handlers: {e}")

    def _passages_uniques(self, tools: list[Any]) -> list[Any]:
        """Les outils de passage montrés en ``passer_a`` (réglage ``passage_unique`` de l'agent), sinon aucun. ⛔ Ne lève jamais."""
        try:
            if not passage_unique.actif(getattr(self._agent, "reglages", None)):
                return []
            return [t for t in tools if t.category == ToolCategory.TRANSFER_AGENT.value]
        except Exception:  # noqa: BLE001
            return []

    def _enregistrer_le_passage_unique(self, passages: list[Any]) -> None:
        """``passer_a`` remet l'appel au gestionnaire de passage de sa cible, tel quel ; une cible hors liste est refusée, la liste dite."""
        gestionnaires = {id(t): self._create_transfer_agent_handler(t, passage_unique.NOM) for t in passages}

        async def passer_a(function_call_params: FunctionCallParams) -> None:
            outil = passage_unique.outil_de_la_cible(passages, getattr(function_call_params, "arguments", None))
            if outil is None:
                await function_call_params.result_callback(passage_unique.refus_de_cible(passages))
                return
            await gestionnaires[id(outil)](function_call_params)

        self._agent.llm.register_function(
            passage_unique.NOM,
            self._agent.bind_tool(self._engine, passer_a, is_node_transition=True, timeout_secs=10.0),
            timeout_secs=10.0,
            is_node_transition=True,
        )

    def _create_handler(self, tool: Any, function_name: str):
        """Create a handler function for a tool based on its category.

        Args:
            tool: The ToolModel instance
            function_name: The function name used by the LLM

        Returns:
            Async handler function for the tool
        """
        timeout_secs: Optional[float] = None

        if tool.category == ToolCategory.END_CALL.value:
            handler = self._create_end_call_handler(tool, function_name)
        elif tool.category == ToolCategory.TRANSFER_AGENT.value:
            # The handler returns as soon as the handoff is accepted; the
            # handoff itself runs on an engine-owned task well past this
            # deadline.
            timeout_secs = 10.0
            handler = self._create_transfer_agent_handler(tool, function_name)
        elif tool.category == ToolCategory.TRANSFER_CALL.value:
            timeout_secs = self._transfer_handler_timeout_secs(tool)
            # [.mark] passages-fiables (rejeu d'un test) : le transfert d'appel est simulé, hors rejeu : tel quel.
            handler = simuler_si_rejeu(
                self._engine,
                tool.category,
                function_name,
                self._create_transfer_call_handler(tool, function_name),
            )
        elif est_un_outil_de_rappel(tool):
            # [.mark] agent-facon-tala, lot B1 : l'outil natif « demander un rappel » (acte local, aucun réseau).
            # R-17 (revue 2) : comme les outils voisins qui écrivent, simulé au rejeu d'un test (aucune entrée de rappel).
            handler = simuler_si_rejeu(
                self._engine,
                tool.category,
                function_name,
                creer_gestionnaire_de_rappel(self._engine, tool),
                sortant=True,
            )
        else:
            # [.mark] correctifs-apres-banc-v4, lot 3 : le délai de l'appel de fonction couvre les essais.
            # M2 (revue) : une marge au-dessus des essais, pour que la panne arrive jusqu'à la règle « un outil
            # échoue » (phrase, note, sortie) au lieu d'être coupée par l'échéance de l'appel de fonction.
            timeout_secs = delai_total_s(((tool.definition or {}).get("config", {}) or {})) + MARGE_ECHEANCE_S
            # [.mark] fiabilite-orchestration : une action, son résultat est lu (fiche).
            handler = envelopper_l_action(
                self._engine,
                function_name,
                # [.mark] passages-fiables (rejeu d'un test) : simulé, jamais exécuté ; hors rejeu : tel quel.
                simuler_si_rejeu(
                    self._engine,
                    tool.category,
                    function_name,
                    self._create_http_tool_handler(tool, function_name),
                ),
                self._agent,
            )

        return handler, timeout_secs

    def _transfer_handler_timeout_secs(self, tool: Any) -> float:
        config = (tool.definition or {}).get("config", {}) or {}
        try:
            transfer_timeout = int(config.get("timeout", 30))
        except (TypeError, ValueError):
            transfer_timeout = 30
        transfer_timeout = min(max(transfer_timeout, 5), 120)

        resolver_timeout = 0.0
        resolver = config.get("resolver")
        if config.get("destination_source", "static") == "dynamic" and isinstance(
            resolver, dict
        ):
            try:
                resolver_timeout = float(resolver.get("timeout_ms", 3000)) / 1000.0
            except (TypeError, ValueError):
                resolver_timeout = 3.0
            resolver_timeout = min(max(resolver_timeout, 0.5), 5.0)

        # The function-call deadline wraps every sequential transfer phase.
        # In particular, external-PBX handoff waits for caller-facing speech,
        # then makes a provider request (VICIdial caps this at 30s), and finally
        # allows the remote PBX to redirect the customer before local teardown.
        return (
            float(transfer_timeout)
            + resolver_timeout
            + _TRANSFER_PLAYBACK_START_TIMEOUT_SECS
            + _TRANSFER_PLAYBACK_FINISH_TIMEOUT_SECS
            + _TRANSFER_EXTERNAL_PBX_API_TIMEOUT_SECS
            + _TRANSFER_POST_HANDOFF_DELAY_SECS
        )

    def _register_calculator_handler(self) -> None:
        """Register the built-in calculator function with the LLM."""

        async def calculate_func(function_call_params: FunctionCallParams) -> None:
            logger.info("LLM Function Call EXECUTED: safe_calculator")
            logger.info(f"Arguments: {function_call_params.arguments}")
            try:
                expr = function_call_params.arguments.get("expression", "")
                result = safe_calculator(expr)
                await function_call_params.result_callback(
                    {"expression": expr, "result": result}
                )
            except Exception as e:
                await function_call_params.result_callback({"error": str(e)})

        self._agent.llm.register_function(
            "safe_calculator", self._agent.bind_tool(self._engine, calculate_func)
        )

    def _create_http_tool_handler(self, tool: Any, function_name: str):
        """Create a handler function for an HTTP API tool.

        Args:
            tool: The ToolModel instance
            function_name: The function name used by the LLM

        Returns:
            Async handler function for the HTTP API tool
        """

        async def http_tool_handler(
            function_call_params: FunctionCallParams,
        ) -> None:
            logger.info(f"HTTP Tool EXECUTED: {function_name}")
            logger.info(f"Arguments: {function_call_params.arguments}")

            try:
                config = tool.definition.get("config", {}) if tool.definition else {}
                organisation = await self.get_organization_id()

                async def appel():
                    return await execute_http_tool(
                        tool=tool,
                        arguments=function_call_params.arguments,
                        call_context_vars=self._engine._call_context_vars,
                        gathered_context_vars=self._engine._gathered_context,
                        organization_id=organisation,
                        fiche_cible=self._engine._gathered_context,
                    )

                # [.mark] U3 sexies point 3 : phrase avant (Auto, Toujours, Jamais), mode d'exécution, patience, repli.
                result = await executer_avec_comportement(
                    self._engine,
                    config,
                    function_name,
                    appel,
                    fiche=self._engine._gathered_context,
                )

                await function_call_params.result_callback(result)

            except Exception as e:
                logger.error(f"HTTP tool '{function_name}' execution failed: {e}")
                await function_call_params.result_callback(
                    echec_pour_la_voix({"status": "error", "error": str(e)}, config)
                )

        return http_tool_handler

    def _create_mcp_handler(self, session: "McpToolSession", function_name: str, config: Optional[dict] = None):
        """Create a handler that proxies an LLM function call to a live MCP
        session. Errors are returned to the LLM as structured text so the
        agent can recover verbally; the call is never crashed.

        [.mark] U3 sexies points 3 et 6 : le comportement commun de l'outil (phrase avant, patience, repli) et
        la confirmation avec l'appelant (``accord_appelant`` doit être vrai)."""
        config = config or {}

        async def mcp_tool_handler(
            function_call_params: FunctionCallParams,
        ) -> None:
            logger.info(f"MCP Tool EXECUTED: {function_name}")
            logger.info(f"Arguments: {function_call_params.arguments}")
            try:
                arguments = function_call_params.arguments or {}
                if session.demande_un_accord(function_name) and arguments.get("accord_appelant") is not True:
                    await function_call_params.result_callback(
                        {
                            "status": "confirmation_required",
                            "message": "Ask the caller for an explicit agreement first, then call again with accord_appelant true.",
                        }
                    )
                    return

                async def appel():
                    try:
                        return await session.call(function_name, arguments)
                    except Exception as e:
                        logger.error(f"MCP tool '{function_name}' failed: {e}")
                        return {"status": "error", "error": str(e)}

                result = await executer_avec_comportement(
                    self._engine, config, function_name, appel, fiche=self._engine._gathered_context
                )
                # [.mark] lot R (C6) : la consigne de parole du résultat, éteinte par défaut.
                await function_call_params.result_callback(avec_restitution(avec_consigne_de_parole(result, config), config))
            except Exception as e:
                logger.error(f"MCP tool '{function_name}' failed: {e}")
                await function_call_params.result_callback(
                    echec_pour_la_voix({"status": "error", "error": str(e)}, config)
                )

        return mcp_tool_handler

    def _create_end_call_handler(self, tool: Any, function_name: str):
        """Create a handler function for an end call tool.

        Args:
            tool: The ToolModel instance
            function_name: The function name used by the LLM

        Returns:
            Async handler function for the end call tool
        """
        # Don't run LLM after end call - we're terminating
        properties = FunctionCallResultProperties(run_llm=False)

        async def end_call_handler(
            function_call_params: FunctionCallParams,
        ) -> None:
            logger.info(f"End Call Tool EXECUTED: {function_name}")

            try:
                # Get the end call configuration
                config = tool.definition.get("config", {})

                # Handle end call reason if enabled
                end_call_reason_enabled = config.get("endCallReason", False)
                if end_call_reason_enabled:
                    raw_reason = function_call_params.arguments.get("reason")
                    reason = raw_reason.strip() if isinstance(raw_reason, str) else ""
                    if reason:
                        logger.info(f"End call reason: {reason}")
                        self._engine.set_call_disposition(reason)
                    else:
                        logger.info(
                            "No end call reason provided; using call status as "
                            "the disposition fallback"
                        )
                    call_tags = self._engine._gathered_context.get("call_tags", [])
                    if "end_call_tool" not in call_tags:
                        call_tags.append("end_call_tool")
                    self._engine._gathered_context["call_tags"] = call_tags

                # [.mark] SA-22 (C18) : une action commencée et pas aboutie bloque la fin, une fois ; le modèle répond.
                refus_de_fin = action_non_aboutie.verifier_la_fin(self._engine)
                if refus_de_fin is not None:
                    await function_call_params.result_callback(
                        refus_de_fin, properties=FunctionCallResultProperties(run_llm=True)
                    )
                    return

                # Send result callback first
                await function_call_params.result_callback(
                    {"status": "success", "action": "ending_call"},
                    properties=properties,
                )

                speech = await self._play_config_message(config)
                if speech is not None and speech.outcome not in (
                    PlaybackOutcome.FAILED,
                    PlaybackOutcome.SKIPPED,
                    PlaybackOutcome.CLOSED,
                ):
                    await speech.wait()
                    await self._engine.end_call_with_reason(
                        EndTaskReason.END_CALL.value,
                        abort_immediately=False,
                    )
                else:
                    # No message - end call immediately
                    logger.info("Ending call immediately (no goodbye message)")
                    await self._engine.end_call_with_reason(
                        EndTaskReason.END_CALL.value, abort_immediately=True
                    )

            except Exception as e:
                logger.error(f"End call tool '{function_name}' execution failed: {e}")
                # Still try to end the call even if there's an error
                await self._engine.end_call_with_reason(
                    EndTaskReason.UNEXPECTED_ERROR.value, abort_immediately=True
                )

        return end_call_handler

    def _create_transfer_agent_handler(self, tool: Any, function_name: str):
        """Create a handler that hands the live call to another Dograh agent.

        The handler's job ends the moment the handoff is accepted. Announcing,
        holding, preparing the destination and activating it all run on an
        engine-owned task: they outlast the tool's deadline, and they must
        survive the caller interrupting, which cancels the aggregator's
        ``on_context_updated`` tasks.
        """

        async def transfer_agent_handler(
            function_call_params: FunctionCallParams,
        ) -> None:
            from api.services.workflow.agent_transfer import TransferRequest

            engine = self._engine
            logger.info(f"Transfer Agent Tool EXECUTED: {function_name}")

            config = (tool.definition or {}).get("config", {}) or {}

            async def refuse(code: str, message: str) -> None:
                # No properties: the agent gets its result and generates a
                # reply, so the caller hears why nothing happened.
                logger.warning(f"Transfer via '{function_name}' refused: {code}")
                await function_call_params.result_callback(
                    {"status": "transfer_failed", "reason": code, "message": message}
                )

            if not engine.agent_transfer_enabled:
                await refuse(
                    "transfer_unavailable",
                    "Passer la main à un collègue n'est pas possible dans cet appel. "
                    "Continue d'aider la personne toi-même.",
                )
                return

            workflow_id = config.get("workflow_id")
            if not isinstance(workflow_id, int):
                await refuse(
                    "destination_misconfigured",
                    "Ce passage n'est pas réglé correctement. Continue "
                    "d'aider la personne toi-même.",
                )
                return

            # [.mark] Chantier agents-specialises (A18) : jamais vers soi-même, jamais
            # au-delà du plafond du groupe, jamais de renvoi immédiat vers le spécialisé
            # qui vient de rendre la main pour la même raison. Tracé dans ``passations``.
            refus = refus_de_passation(
                engine._gathered_context,
                engine.__dict__.get("reglages_appel"),
                de=self._agent.workflow_id or None,
                vers=workflow_id,
                raison=tool.name,
                reglages_source=getattr(self._agent, "reglages", None),
            )
            if refus is not None:
                tracer_passation(
                    engine._gathered_context,
                    de=self._agent.workflow_id or None,
                    vers=workflow_id,
                    raison=tool.name,
                    refusee=True,
                    motif=refus,
                )
                if refus == "plafond" and engine.agent_can_act(self._agent):
                    # La ligne générique entre dans le prompt de l'étape en cours.
                    node = self._agent.current_node
                    if node is not None and self._agent is engine.active_agent:
                        await engine._setup_llm_context(node)
                await refuse(f"passation_{refus}", MESSAGE_REFUS[refus])
                return

            announcement = config.get("message")
            announcement = (
                engine._format_prompt(str(announcement)) if announcement else None
            )

            request = TransferRequest(
                destination_workflow_id=workflow_id,
                # The tool's own name is what the caller-facing recovery
                # message and the run record refer to.
                destination_label=tool.name,
                origin_visit_id=self._agent.visit_id,
                announcement=announcement,
                play_greeting=config.get("play_greeting", True),
                raison=tool.name,
                # [.mark] Lot 1 (K1) : la demande de l'appelant, donnée à l'outil, voyage dans la note.
                demande=demande_de(getattr(function_call_params, "arguments", None)),
            )

            if not engine.transfer_coordinator.accept(request):
                await refuse(
                    "transfer_in_progress",
                    "Un passage est déjà en cours : attends qu'il soit fini.",
                )
                return

            context_ready = asyncio.Event()
            if engine.transfer_coordinator.start(request, context_ready=context_ready):
                # [.mark] D1 (run 1404) : l'agent qui passe la main ne parle plus, quel que
                # soit le chemin (porte écrite dans la même réponse, relance) ; rendu s'il
                # garde l'appel ou reprend la main. Seulement si la passation est partie.
                muter(getattr(self._agent, "llm", None))

            async def on_context_updated() -> None:
                # Runs once the tool result is committed to the conversation,
                # so the handoff snapshot contains it rather than racing it.
                context_ready.set()

            await function_call_params.result_callback(
                {"status": "transferring", "message": "La personne est passée à ton collègue."},
                # The caller is about to hear the transfer message and then a
                # ringer; another generation from this agent would talk over
                # both, and it is being handed off regardless of what it says.
                properties=FunctionCallResultProperties(
                    run_llm=False,
                    on_context_updated=on_context_updated,
                ),
            )

        return transfer_agent_handler

    def _noter_le_transfert_externe_reussi(self) -> None:
        """[.mark] Suites V-7 (4) : un transfert par un central externe a réussi : la marque du moteur, et l'issue « décroché » dans la fiche de l'appel (``transferts_humains``)."""
        self._engine._gathered_context["external_pbx_transferred"] = True
        noter_issue(self._engine._gathered_context, getattr(self, "_cible_transfert_humain", None) or "numero:***", "decroche")

    def _create_transfer_call_handler(self, tool: Any, function_name: str):
        """Create a handler function for a transfer call tool.

        Args:
            tool: The ToolModel instance
            function_name: The function name used by the LLM

        Returns:
            Async handler function for the transfer call tool
        """

        properties = FunctionCallResultProperties(run_llm=False)

        async def transfer_call_handler(
            function_call_params: FunctionCallParams,
        ) -> None:
            logger.info(f"Transfer Call Tool EXECUTED: {function_name}")
            # [.mark] Lot 6 (A7) : un seul renvoi vers un humain par appel. Un renvoi a déjà
            # échoué : refusé tel quel (aucun appel sortant, rien noté de plus).
            if self._renvoi_deja_echoue():
                logger.info(f"Transfer via '{function_name}' refused: renvoi_deja_echoue")
                await function_call_params.result_callback(
                    {
                        "status": "transfer_failed",
                        "reason": "renvoi_deja_echoue",
                        "message": LIGNE_RENVOI_DEJA_ECHOUE,
                    }
                )
                return
            logger.info(
                "Transfer call arguments received "
                f"argument_keys={list((function_call_params.arguments or {}).keys())}"
            )

            try:
                # Get the transfer call configuration
                config = tool.definition.get("config", {})
                destination = config.get("destination", "")
                # [.mark] Lot 5 (3 bis): who this attempt is aimed at, for the call's record
                # (a person's key when the tool says it, else the number masked).
                cible_dite = getattr(tool, "cible_transfert_humain", None)
                self._cible_transfert_humain = (
                    cible_dite if isinstance(cible_dite, str) and cible_dite else masquer_cible(destination)
                )
                timeout_seconds = config.get("timeout", 30)
                raw_call_disposition = config.get("call_disposition")
                configured_call_disposition = (
                    raw_call_disposition.strip()
                    if isinstance(raw_call_disposition, str)
                    else None
                ) or None

                workflow_run = await db_client.get_workflow_run_by_id(
                    self._engine._workflow_run_id
                )
                # [.mark] Lot D : un essai depuis l'écran simule le renvoi (plus bas) ; un
                # run du widget public garde l'échec immédiat d'avant, sans téléphonie.
                essai = await est_un_essai(workflow_run)
                if not essai and workflow_run.mode == WorkflowRunMode.TEXTCHAT.value:
                    textchat_error_result = {
                        "status": "failed",
                        "message": "I'm sorry, but call transfers are not available in text chat tests.",
                        "action": "transfer_failed",
                        "reason": "textchat_not_supported",
                    }
                    await self._handle_transfer_result(
                        textchat_error_result, function_call_params, properties
                    )
                    return
                if not essai and workflow_run.mode in [
                    WorkflowRunMode.WEBRTC.value,
                    WorkflowRunMode.SMALLWEBRTC.value,
                ]:
                    webrtc_error_result = {
                        "status": "failed",
                        "message": "I'm sorry, but call transfers are not available for web calls. Please try a telephony call.",
                        "action": "transfer_failed",
                        "reason": "webrtc_not_supported",
                    }
                    await self._handle_transfer_result(
                        webrtc_error_result, function_call_params, properties
                    )
                    return

                # Get organization ID for resolver/provider configuration
                organization_id = await self.get_organization_id()
                if not organization_id:
                    validation_error_result = {
                        "status": "failed",
                        "message": "I'm sorry, there's an issue with this call transfer. Please contact support.",
                        "action": "transfer_failed",
                        "reason": "no_organization_id",
                    }
                    await self._handle_transfer_result(
                        validation_error_result, function_call_params, properties
                    )
                    return

                external_pbx_call = (
                    getattr(workflow_run, "initial_context", None) or {}
                ).get("external_pbx_call")
                # Compatibility for calls that started before the migration.
                external_pbx_call = external_pbx_call or (
                    getattr(workflow_run, "initial_context", None) or {}
                ).get("upstream_pbx")
                destination_source = config.get("destination_source", "static")
                if external_pbx_call or destination_source == "context_mapping":
                    # Context routing and external-PBX lead-field mappings must
                    # see current conversation-derived values. This flush is
                    # repeatable because a failed transfer resumes the agent.
                    await self._engine.flush_variable_extraction()

                resolver = config.get("resolver") if isinstance(config, dict) else None
                is_dynamic_transfer = config.get(
                    "destination_source", "static"
                ) == "dynamic" and isinstance(resolver, dict)

                if is_dynamic_transfer and resolver.get("wait_message"):
                    await self._engine.queue_text_message(str(resolver["wait_message"]))

                try:
                    resolved_transfer = await resolve_transfer_config(
                        tool=tool,
                        config=config,
                        arguments=function_call_params.arguments or {},
                        call_context_vars=self._engine._call_context_vars,
                        gathered_context_vars=self._engine._gathered_context,
                        organization_id=organization_id,
                        workflow_run_id=self._engine._workflow_run_id,
                    )
                    destination = resolved_transfer.destination
                    timeout_seconds = resolved_transfer.timeout_seconds
                except TransferResolutionError as e:
                    validation_error_result = {
                        "status": "failed",
                        "message": "I'm sorry, but I couldn't find a valid destination for this transfer.",
                        "action": "transfer_failed",
                        "reason": e.reason,
                    }
                    await self._handle_transfer_result(
                        validation_error_result, function_call_params, properties
                    )
                    return

                # Validate destination phone number
                if not destination or not destination.strip():
                    validation_error_result = {
                        "status": "failed",
                        "message": "I'm sorry, but I don't have a phone number configured for the transfer. Please contact support to set up call transfer.",
                        "action": "transfer_failed",
                        "reason": "no_destination",
                    }
                    await self._handle_transfer_result(
                        validation_error_result, function_call_params, properties
                    )
                    return

                # [.mark] Lot D (chantier fiabilite-fiche-et-renvoi) : hors téléphonie
                # (clavier, casque), le testeur accepte ou refuse le renvoi ; l'agent
                # reçoit le même résultat que la téléphonie. Rien n'est composé.
                if essai:
                    await self._simuler_le_renvoi(
                        workflow_run.mode,
                        config,
                        resolved_transfer.message,
                        timeout_seconds,
                        configured_call_disposition,
                        function_call_params,
                        properties,
                    )
                    return

                provider = await get_telephony_provider_for_run(
                    workflow_run, organization_id
                )

                if resolved_transfer.message:
                    speech = await self._engine.queue_speech(resolved_transfer.message)
                else:
                    speech = await self._play_config_message(config)

                if external_pbx_call:
                    transfer_disposition = (
                        configured_call_disposition
                        or EndTaskReason.CALL_TRANSFERRED.value
                    )
                    workflow_configurations = (
                        await db_client.get_workflow_run_configurations(
                            self._engine._workflow_run_id, organization_id
                        )
                    )
                    field_updates = resolve_external_pbx_field_mappings(
                        self._engine._gathered_context,
                        workflow_configurations.get("external_pbx_field_mappings", []),
                    )
                    # The external PBX pulls the customer off our leg as soon as
                    # the transfer API returns, so the pre-transfer message has
                    # to finish playing before we make that call.
                    if speech is not None:
                        await speech.wait()
                    external_result = await provider.transfer_external_pbx_call(
                        identity=external_pbx_call,
                        destination=destination,
                        field_updates=field_updates,
                        # The PBX gets the organization's own code for a
                        # transfer, resolved through the same mapping the
                        # engine will stamp on the run a few lines below.
                        disposition=self._engine.map_disposition(transfer_disposition),
                    )
                    if external_result is not None:
                        if external_result.get("status") == "success":
                            self._noter_le_transfert_externe_reussi()   # [.mark] suites V-7 (4) : la fiche garde le transfert ET l'issue « décroché », comme l'autre chemin
                            # The PBX drops our media leg within ~100ms of the
                            # transfer API returning, so on_client_disconnected
                            # reaches end_call_with_reason long before the settle
                            # delay below is over. Stamp the disposition now, or
                            # that handler records this completed transfer as a
                            # user hangup.
                            self._engine.set_call_disposition(transfer_disposition)
                            await db_client.update_workflow_run(
                                run_id=self._engine._workflow_run_id,
                                gathered_context={
                                    "external_pbx_transferred": True,
                                    "call_disposition": transfer_disposition,
                                    "mapped_call_disposition": self._engine.map_disposition(
                                        transfer_disposition
                                    ),
                                },
                            )
                            await function_call_params.result_callback(
                                external_result, properties=properties
                            )
                            # Let VICIdial redirect the customer out of its
                            # conference before Dograh tears down the local leg.
                            await asyncio.sleep(_TRANSFER_POST_HANDOFF_DELAY_SECS)
                            await self._engine.end_call_with_reason(
                                EndTaskReason.CALL_TRANSFERRED.value,
                                abort_immediately=True,
                            )
                        else:
                            await self._handle_transfer_result(
                                {
                                    **external_result,
                                    "action": "transfer_failed",
                                },
                                function_call_params,
                                properties,
                            )
                        return

                if not provider.supports_transfers() or not provider.validate_config():
                    validation_error_result = {
                        "status": "failed",
                        "message": "I'm sorry, there's an issue with this call transfer. Please contact support.",
                        "action": "transfer_failed",
                        "reason": "provider_does_not_support_transfer",
                    }
                    await self._handle_transfer_result(
                        validation_error_result, function_call_params, properties
                    )
                    return

                original_call_sid = workflow_run.gathered_context.get("call_id")

                # Generate a unique transfer ID for tracking this transfer
                transfer_id = str(uuid.uuid4())

                # Compute conference name from original call SID
                conference_name = f"transfer-{original_call_sid}"

                # Store initial transfer context in Redis before provider call to avoid race condition
                call_transfer_manager = await get_call_transfer_manager()
                transfer_context = TransferContext(
                    transfer_id=transfer_id,
                    call_sid=None,  # Will be updated after provider response
                    target_number=destination,
                    tool_uuid=tool.tool_uuid,
                    original_call_sid=original_call_sid,
                    conference_name=conference_name,
                    initiated_at=time.time(),
                    workflow_run_id=self._engine._workflow_run_id,
                    phrase_salarie=phrase_du_salarie(self._engine._call_context_vars),
                )
                await call_transfer_manager.store_transfer_context(transfer_context)

                # Mute the pipeline
                self._engine.set_mute_pipeline(True)

                # Initiate transfer via provider with inline TwiML
                try:
                    masked_destination = (
                        f"***{destination[-4:]}" if len(destination) > 4 else "***"
                    )
                    logger.info(
                        "Transfer provider call starting "
                        f"source={resolved_transfer.source} "
                        f"resolution_id={resolved_transfer.resolution_id or ''} "
                        f"destination={masked_destination} timeout={timeout_seconds}"
                    )
                    options_de_transfert = await self._options_de_transfert(
                        provider, organization_id, transfer_context
                    )
                    transfer_result = await provider.transfer_call(
                        destination=destination,
                        transfer_id=transfer_id,
                        conference_name=conference_name,
                        timeout=timeout_seconds,
                        **options_de_transfert,
                    )
                except Exception as e:
                    logger.error(f"Transfer provider failed: {e}")
                    self._engine.set_mute_pipeline(False)
                    await call_transfer_manager.remove_transfer_context(transfer_id)
                    provider_error_result = {
                        "status": "failed",
                        "message": f"Transfer provider failed: {e}",
                        "action": "transfer_failed",
                        "reason": "provider_error",
                    }
                    await self._handle_transfer_result(
                        provider_error_result, function_call_params, properties
                    )
                    return

                call_sid = transfer_result.get("call_sid")
                logger.info(f"Transfer call initiated successfully: {call_sid}")

                # Update transfer context with actual call_sid from provider response
                transfer_context.call_sid = call_sid
                await call_transfer_manager.store_transfer_context(transfer_context)

                # Wait for status callback completion using Redis pub/sub
                logger.info(
                    "Transfer call initiated "
                    f"destination={masked_destination} transfer_id={transfer_id}, "
                    "waiting for completion..."
                )

                # Start hold music during transfer waiting period
                hold_music_stop_event = asyncio.Event()
                hold_music_task = None

                try:
                    # Use audio config for sample rate (set during pipeline setup)
                    sample_rate = (
                        self._engine._audio_config.transport_out_sample_rate
                        if self._engine._audio_config
                        else 8000
                    )

                    # [.mark] Lot 6 (A6) : réglage « attente » du principal : le son déposé, ou
                    # aucun, et si l'attente vaut pour le transfert vers un humain. Absent : la
                    # sonnerie d'avant.
                    reglage_attente = attente_de(
                        getattr(self._engine, "reglages_appel", None)
                    )
                    if reglage_attente.transfert_humain and not reglage_attente.sans_son:
                        logger.info(
                            f"Starting hold music at {sample_rate}Hz while waiting for transfer"
                        )
                        options_son = {}
                        chemin_son = await chemin_du_son(reglage_attente, sample_rate)
                        if chemin_son:
                            options_son["audio_file"] = chemin_son

                        # Start hold music as background task
                        hold_music_task = asyncio.create_task(
                            play_audio_loop(
                                stop_event=hold_music_stop_event,
                                sample_rate=sample_rate,
                                queue_frame=self._engine._transport_output.queue_frame,
                                **options_son,
                            )
                        )

                    # Wait for transfer completion using Redis pub/sub
                    logger.info("Waiting for transfer completion via Redis pub/sub...")
                    # [.mark] Revue du 16/10 : avec la détection de répondeur, l'issue arrive
                    # jusqu'à DELAI_DETECTION_S après le décroché ; l'attente en tient compte.
                    detection = bool(options_de_transfert.get("detection_repondeur"))
                    transfer_event = (
                        await call_transfer_manager.wait_for_transfer_completion(
                            transfer_id, delai_d_attente(timeout_seconds, detection)
                        )
                    )
                    if transfer_event is None and detection:
                        # [.mark] L'agent abandonne : il réserve l'issue pour que notre adresse
                        # TwiML raccroche au lieu d'ouvrir une conférence vide. Si elle l'a déjà
                        # prise, son verdict est en route : on l'attend encore un instant.
                        if not await call_transfer_manager.claim_transfer_step(
                            transfer_id, ETAPE_ISSUE
                        ):
                            transfer_event = (
                                await call_transfer_manager.wait_for_transfer_completion(
                                    transfer_id, 3
                                )
                            )

                except Exception as e:
                    logger.error(f"Error during transfer wait: {e}")
                    transfer_event = None

                finally:
                    # Cleanup hold music and pipeline state
                    # Transfer context cleanup is handled by respective transfer call strategies
                    logger.info(
                        "Transfer wait ended, cleaning up hold music and pipeline state"
                    )
                    hold_music_stop_event.set()
                    if hold_music_task:
                        await hold_music_task
                    self._engine.set_mute_pipeline(False)

                # Handle result (after cleanup)
                if transfer_event:
                    final_result = transfer_event.to_result_dict()
                    await self._handle_transfer_result(
                        final_result,
                        function_call_params,
                        properties,
                        success_disposition=configured_call_disposition,
                    )
                else:
                    logger.error(
                        f"Transfer call timed out or failed after {timeout_seconds} seconds"
                    )
                    timeout_result = {
                        "status": "failed",
                        "message": "I'm sorry, but the call is taking longer than expected to connect. The person might not be available right now. Please try calling back later.",
                        "action": "transfer_failed",
                        "reason": "timeout",
                    }
                    await self._handle_transfer_result(
                        timeout_result, function_call_params, properties
                    )

            except Exception as e:
                logger.error(
                    f"Transfer call tool '{function_name}' execution failed: {e}"
                )
                self._engine.set_mute_pipeline(False)

                # Handle generic exception with user-friendly message
                exception_result = {
                    "status": "failed",
                    "message": "I'm sorry, but something went wrong while trying to transfer your call. Please try again later or contact support if the problem persists.",
                    "action": "transfer_failed",
                    "reason": "execution_error",
                }

                await self._handle_transfer_result(
                    exception_result, function_call_params, properties
                )

        return transfer_call_handler

    async def _options_de_transfert(self, provider, organization_id: int, contexte) -> dict:
        """[.mark] Lot 5 (3 bis): what only Twilio's transfer takes -- answering-machine detection (on
        every transfer, one emergency switch), the same caller ID for the person who picks up (the
        organization's « transfer number », when it chose one), and the French sentence. Another
        provider gets nothing more than before. Never raises."""
        if getattr(provider, "PROVIDER_NAME", None) != "twilio":
            return {}
        options: dict = {"detection_repondeur": detection_allumee(), "phrase_salarie": contexte.phrase_salarie}
        try:
            from api.services.organization_preferences import get_organization_preferences

            numero = (await get_organization_preferences(organization_id)).numero_des_transferts
            # [.mark] Revue du 16/10 : contrôlé aussi au moment de l'appel, contre les numéros du
            # compte qui passe l'appel (un numéro retiré ou d'un autre compte serait refusé par
            # Twilio et le transfert perdu) ; sinon le numéro par défaut, comme avant.
            if numero and numero in (getattr(provider, "from_numbers", None) or []):
                options["from_number"] = numero
            elif numero:
                logger.warning(
                    "[.mark] Transfer number not on this Twilio account, the default caller ID is used"
                )
        except Exception as erreur:  # noqa: BLE001 -- a transfer is never lost for a caller ID
            logger.warning(f"[.mark] Transfer number not read, the default caller ID is used: {erreur!r}")
        return options

    async def _simuler_le_renvoi(
        self,
        mode: str,
        config: dict,
        message: str | None,
        timeout_seconds: float,
        success_disposition: str | None,
        function_call_params,
        properties,
    ) -> None:
        """[.mark] Lot D : le renvoi en test, décidé par le testeur.

        Même déroulé que la téléphonie : le message d'avant le transfert est dit,
        l'agent se tait pendant l'attente, puis « destinataire a décroché » (l'agent
        se retire) ou « échec » (l'agent reprend). Sans décision avant le délai de
        l'outil (D3) : échec, comme une téléphonie qui ne décroche pas.
        """
        run_id = self._engine._workflow_run_id
        delai = float(timeout_seconds or 30)
        if mode == WorkflowRunMode.TEXTCHAT.value:
            # Un tour du clavier attend au plus TEXT_CHAT_TURN_TIMEOUT_SECONDS, modèle
            # compris avant et après l'outil : l'attente garde 25 s de marge (relecture).
            from api.services.workflow.text_chat_runner import (
                TEXT_CHAT_TURN_TIMEOUT_SECONDS,
            )

            delai = min(delai, TEXT_CHAT_TURN_TIMEOUT_SECONDS - 25)
        # Même message que la téléphonie : celui du resolver quand il en donne un.
        if message:
            await self._engine.queue_speech(message)
        else:
            await self._play_config_message(config)
        self._engine.set_mute_pipeline(True)
        try:
            decision = await attendre_la_decision(run_id, delai)
        finally:
            self._engine.set_mute_pipeline(False)
        logger.info(f"[.mark] Test transfer decided: {decision or 'no decision (timeout)'}")
        if decision == ACCEPTE:
            await self._handle_transfer_result(
                {
                    "status": "success",
                    "action": "destination_answered",
                    "message": "Transfer destination answered (test)",
                    "conference_id": None,
                },
                function_call_params,
                properties,
                success_disposition=success_disposition,
            )
            return
        await self._handle_transfer_result(
            {
                "status": "failed",
                "message": "I'm sorry, but the call is taking longer than expected to connect. The person might not be available right now. Please try calling back later.",
                "action": "transfer_failed",
                "reason": "declined" if decision == REFUSE else "timeout",
            },
            function_call_params,
            properties,
        )

    def _demander_le_rappel_apres_echec(self, result: dict) -> bool:
        """[.mark] Lot 6 (K8, n° 359) : un renvoi vers le numéro de l'établissement qui n'a pas
        abouti laisse une demande À RAPPELER (même forme que ``diriger.py`` : une entrée de
        ``CLE_RAPPEL``), au lieu d'une « nouvelle demande » sans suite. Rien pour un transfert vers
        une personne de l'équipe (sa cible commence par ``personne:``, ``diriger.py`` crée la sienne)
        ni pour un essai simulé (texte, web : aucun appel n'est parti). Rend ``True`` si une demande
        a été écrite (le compte rendu au modèle le dit). ⛔ Ne lève jamais."""
        try:
            if result.get("action") != "transfer_failed":
                return False
            if result.get("reason") in ("textchat_not_supported", "webrtc_not_supported"):
                return False
            cible = getattr(self, "_cible_transfert_humain", None) or "numero:***"
            if str(cible).startswith("personne:"):
                return False
            fiche = getattr(self._engine, "_gathered_context", None)
            if not isinstance(fiche, dict):
                return False
            variables = getattr(self._engine, "_call_context_vars", None) or {}
            fiche.setdefault(CLE_RAPPEL, []).append(
                {
                    "origine": ORIGINE_TRANSFERT,
                    "mode": "rappel",
                    "numero": variables.get("caller_number") or None,
                    "raison": result.get("reason"),
                    "le": datetime.now(UTC).isoformat(),
                }
            )
            return True
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[transfert] demande de rappel non écrite : {e!r}")
            return False

    def _renvoi_deja_echoue(self) -> bool:
        """[.mark] Lot 6 (A7) : réglage « un seul renvoi par appel » allumé (vrai par défaut dans un
        groupe) et un renvoi vers un humain a déjà échoué dans cet appel."""
        reglages = getattr(self._engine, "reglages_appel", None)
        return renvoi_unique_actif(reglages) and un_renvoi_a_echoue(
            getattr(self._engine, "_gathered_context", None)
        )

    def _destination_vide(self, tool: Any) -> bool:
        """[.mark] 10B-d0 (T-d1) : la destination ÉCRITE de l'outil DU GABARIT (``outil_du_gabarit``) se rend vide dans cet appel : aucun numéro réglé.
        Tout autre outil garde son comportement d'avant la tranche, y compris une destination modèle encore vide (``{{gathered_context.num}}`` pas encore dit) : exposé, le geste dira l'échec.
        Une destination résolue à l'appel (``dynamic``, ``context_mapping``) n'est jamais jugée ici. Appelée par ``_transfert_expose``, qui ne lève jamais."""
        if not outil_du_gabarit(tool):
            return False
        config = (getattr(tool, "definition", None) or {}).get("config") or {}
        if config.get("destination_source", "static") != "static" or not str(config.get("destination") or "").strip():
            return False  # rien d'écrit : le geste dira l'échec
        rendue = _render_transfer_destination(
            config.get("destination", ""),
            getattr(self._engine, "_call_context_vars", None),
            getattr(self._engine, "_gathered_context", None),
        )
        return not rendue

    def _transfert_expose(self, tool: Any = None) -> bool:
        """[.mark] Lot 6 (K3, A7) : l'outil de transfert d'appel n'est montré au modèle que si
        l'entreprise est ouverte (ou sur rendez-vous) à cet appel et qu'aucun renvoi n'a déjà échoué
        (réglage « un seul renvoi »). Sans état d'ouverture dans l'appel (agent sans horaires) :
        exposé comme avant. 10B-d0 (T-d1) : et que sa destination écrite se rend non vide (le gabarit
        met ``{{numero_transfert}}`` : sans numéro réglé, l'outil n'existe pas, le fait ``transfert``
        vaut ``impossible``). ⛔ Ne lève jamais."""
        try:
            if self._renvoi_deja_echoue():
                return False
            if tool is not None and self._destination_vide(tool):
                return False
            variables = getattr(self._engine, "_call_context_vars", None) or {}
            etat = variables.get("etat_ouverture")
            return not etat or etat in (OUVERT, SUR_RENDEZ_VOUS)
        except Exception:  # noqa: BLE001
            return True

    async def _dire_l_echec_du_transfert(self):
        """[.mark] La règle « le transfert d'appel échoue » (éteinte par défaut) : sa phrase, le compteur
        d'échecs de l'appel et la sortie réglée (noter, transférer, raccrocher). Rend le ``Probleme`` du
        diseur (``dit`` : la phrase dite, ``issue`` : la sortie), ``None`` s'il n'y a pas de diseur.
        ⛔ Ne lève jamais."""
        try:
            from api.services.phrases.catalogue import TRANSFERT_ECHOUE
            from api.services.phrases.diseur import DiseurDePhrases

            diseur = getattr(self._engine, "phrases", None)
            if not isinstance(diseur, DiseurDePhrases):
                return None
            return await diseur.signaler_un_probleme(TRANSFERT_ECHOUE)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[transfert] phrase d'échec non dite : {e!r}")
            return None

    async def _handle_transfer_result(
        self,
        result: dict,
        function_call_params,
        properties,
        success_disposition: str | None = None,
    ):
        """Handle transfer call outcomes from any telephony provider (Twilio, ARI, etc).

        This method is provider-agnostic and processes standardized result dictionaries
        from transfer completion events, validation failures, timeouts, and errors.

        Args:
            result: Standardized result dict with keys: action, status, reason, message
            function_call_params: LLM function call parameters for response callback
            properties: Function call result properties (e.g., run_llm setting)
        """
        action = result.get("action", "")
        status = result.get("status", "")

        logger.info(f"Handling transfer result: action={action}, status={status}")

        # [.mark] Lot 5 (3 bis): the outcome of EVERY transfer to a human, in the call's record
        # (read by the one-forward-per-call rule). Never raises.
        if action in ("destination_answered", "transfer_failed"):
            noter_issue(
                getattr(self._engine, "_gathered_context", None),
                getattr(self, "_cible_transfert_humain", None) or "numero:***",
                issue_du_resultat(result),
            )
            fiche_du_transfert = getattr(self._engine, "_gathered_context", None)
            # DS-4 (reprise) : la marque de la demande non réglée est consommée par TOUT renvoi raté (comme celle de V-7) ; elle ne vaut que si la note est encore à alerter
            demande_notee = action == "transfer_failed" and l_echec_laisse_une_demande_non_reglee(fiche_du_transfert)
            # V-7 (audit, 03/12 (a)) : le transfert d'un grand groupe qui n'a pas abouti : la réservation reprend l'appel, aucune demande à rappeler n'est écrite (la reprise passe avant la demande notée)
            grand_groupe = action == "transfer_failed" and l_echec_est_celui_d_un_grand_groupe(fiche_du_transfert)
            demande_notee = demande_notee and not grand_groupe
            rappel_ecrit = not grand_groupe and not demande_notee and self._demander_le_rappel_apres_echec(result)
        else:
            rappel_ecrit = grand_groupe = demande_notee = False

        if action == "destination_answered":
            # Transfer destination answered - proceeding with bridge swap/conference join
            conference_id = result.get("conference_id")
            original_call_sid = result.get("original_call_sid")
            transfer_call_sid = result.get("transfer_call_sid")

            logger.info(
                f"Transfer destination answered! Conference/Bridge: {conference_id}, "
                f"Original: {original_call_sid}, Transfer: {transfer_call_sid}"
            )

            # Inform LLM of success and end the call (no further LLM processing needed)
            response_properties = FunctionCallResultProperties(run_llm=False)
            await function_call_params.result_callback(
                {
                    "status": "transfer_success",
                    "message": "Transfer destination answered - connecting calls",
                    "conference_id": conference_id,
                },
                properties=response_properties,
            )

            # A tool-configured disposition replaces the normal transfer_call
            # fallback only once the destination has actually answered. Stamping
            # it before teardown also prevents final extraction from replacing it.
            if success_disposition:
                self._engine.set_call_disposition(success_disposition)

            # End pipeline - providers complete bridge swap/conference join as final transfer leg
            await self._engine.end_call_with_reason(
                EndTaskReason.TRANSFER_CALL.value, abort_immediately=False
            )

        elif action == "transfer_failed":
            # Transfer failed - let LLM inform user with error details
            reason = result.get("reason", "unknown")
            logger.info(f"Transfer failed ({reason}), informing user via LLM")
            # [.mark] Lot 2 (K15) : le message du fournisseur de téléphonie (« veuillez rappeler plus
            # tard »…) était une phrase destinée à l'appelant : traduit, il était dit. Le résultat porte
            # un statut neutre et une consigne ; le message d'origine reste dans le journal.
            if result.get("message"):
                logger.info(f"Transfer failed, provider message kept out of the result: {result['message']!r}")
            echec = {"status": "transfer_failed", "reason": reason, "message": CONSIGNE_ECHEC_TRANSFERT_GRAND_GROUPE if grand_groupe else (CONSIGNE_ECHEC_TRANSFERT_DEMANDE_NOTEE if demande_notee else CONSIGNE_ECHEC_TRANSFERT)}
            # [.mark] Fiabilite-orchestration, lot 4 bis : la règle « le transfert d'appel
            # échoue » (éteinte par défaut : le modèle le dit lui-même, comme avant).
            # correctifs-apres-banc-v4 (lot 4, 4.10) : le modèle reçoit un compte rendu en français
            # (le fait, la phrase entendue, ce qui est noté, ce qui n'est plus possible) à la place de
            # la consigne anglaise d'avant ; la phrase est déjà dans l'historique, après ce résultat.
            probleme = await self._dire_l_echec_du_transfert()
            propriete = None
            if probleme is not None and (probleme.dit or probleme.issue is not None):
                from api.services.phrases.catalogue import MOTIFS, TRANSFERT_ECHOUE
                from api.services.interventions_du_moteur import CLE_COMPTE_RENDU_DE_PHRASE, intervention_du_moteur
                from api.services.phrases.compte_rendu import compte_rendu

                issue = probleme.issue
                notes = list(probleme.notes)
                if rappel_ecrit:
                    notes.append("demande de rappel enregistrée")
                interdits = list(issue.interdit) if issue is not None else []
                if self._renvoi_deja_echoue():
                    interdits.append("transférer")
                if probleme.dit:
                    echec.update(said_to_caller=probleme.dit, **({"message": CONSIGNE_ECHEC_TRANSFERT_GRAND_GROUPE_DEJA_DIT} if grand_groupe else ({"message": CONSIGNE_ECHEC_TRANSFERT_DEMANDE_NOTEE_DEJA_DIT} if demande_notee else {})))  # V-7 (3) : déjà dit, pas de « dis-le »
                compte = compte_rendu(
                    MOTIFS[TRANSFERT_ECHOUE].fait_fr,
                    dit=probleme.dit,
                    notes=notes,
                    interdits=interdits,
                    actif=intervention_du_moteur(self, CLE_COMPTE_RENDU_DE_PHRASE),
                )
                if compte:
                    echec["compte_rendu"] = compte
                if issue is not None and issue.prise_en_main:
                    propriete = FunctionCallResultProperties(run_llm=False)
                elif probleme.dit and issue is None:
                    # [.mark] Lot 2 (P12, D-6) : la phrase du code a été dite et aucune sortie réglée ne
                    # donne la main au modèle : elle parle seule, le modèle ne la redit pas. L'appelant
                    # répond, le tour suivant se joue comme d'habitude. Une sortie réglée « le modèle
                    # reprend » à l'écran garde son comportement.
                    propriete = FunctionCallResultProperties(run_llm=False)
            if propriete is not None:
                await function_call_params.result_callback(echec, properties=propriete)
                if probleme is not None and probleme.issue is not None:
                    from api.services.phrases.sorties import lancer_apres

                    lancer_apres(self._engine, probleme.issue)
            else:
                await function_call_params.result_callback(echec)
        else:
            # Unknown action, treat as generic success
            logger.warning(f"Unknown transfer action: {action}, treating as success")
            await function_call_params.result_callback(result)
