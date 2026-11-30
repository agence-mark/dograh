"""Building an :class:`AgentRuntime` for one visit to one workflow.

Call setup creates the first runtime and attaches its child worker here.
Transfers build later runtimes under the hold ringer, using the destination's
pinned definition and model configuration. Both use the same generation stage.

Everything call-scoped -- transport, recording, recognition, the shared
context, the call timer, and (since lot 3 of orchestrateur-trois-cerveaux, D7)
THE VOICE -- stays on the call pipeline and is never rebuilt.
What this creates is one agent's own LLM client and the child worker that runs
its generation stage. A later agent speaks with the call's voice: no TTS client
is opened at a handoff, so the connection time of a voice is no longer part of
the time a handoff takes. [.mark] Divergence assumed with upstream
(fc76383c, "in its own voice"), declared in ``tests/mark/divergences_amont.py``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from loguru import logger

from api.db import db_client
from api.services.configuration.registry import ServiceProviders
from api.services.pipecat.agent_generation_processor import (
    AgentGenerationProcessor,
)
from api.services.pipecat.audio_config import AudioConfig
from api.services.pipecat.pipeline_builder import (
    build_agent_generation_pipeline,
    create_agent_worker,
)
from api.services.pipecat.recording_router_processor import RecordingRouterProcessor
from api.services.pipecat.filtre_nom_civilite import creer_filtre_nom_civilite
from api.services.interventions_du_moteur import brancher_les_interventions
from api.services.phrases.coupures import brancher_les_coupures
from api.services.pipecat.trace_modele import brancher_la_trace
from api.services.pipecat.service_factory import (
    cle_de_cache,
    create_llm_service,
    poser_les_balises_du_cerveau,
    stamp_prompt_cache_key,
    stamp_sampling_settings,
    stamp_voice_settings,
)
from api.services.groupe.postes import Postes
from api.services.groupe.prechauffage import (
    ChargeAgent,
    Precharge,
    uuids_des_outils,
)
from api.services.workflow.agent_runtime import AgentRuntime, new_visit_id
from api.services.workflow.dto import ReactFlowDTO
from api.services.workflow.run_creation import definition_to_run
from api.services.workflow.workflow_graph import WorkflowGraph
from pipecat.observers.base_observer import BaseObserver
from pipecat.pipeline.worker import PipelineWorker


class AgentBuildError(Exception):
    """A destination agent could not be built.

    Carries a machine-readable reason so a failed transfer can report why
    without leaking configuration detail to the caller.
    """

    def __init__(self, reason: str, message: str):
        super().__init__(message)
        self.reason = reason
        self.message = message


@dataclass(frozen=True)
class AgentGenerationCallbacks:
    """Per-visit callbacks wired into an agent's generation stage."""

    generation_started: Callable[[], Any]
    llm_text_frame: Callable[[str], Any]


def _estampiller_agent(
    runtime_configuration: dict,
    user_config,
    workflow_id: int,
    voix_de_l_appel=None,
    run_configs: dict | None = None,
):
    """[.mark] The same stamps as the call's first agent (run_pipeline): what
    this agent's sampling and cache key were, readable after the call.

    Lot 3 (D7): the VOICE stamp describes the voice of the CALL, not the one this
    agent's screen would have chosen -- it is not played any more. ``voix_de_l_appel``
    is the call's voice configuration (the first agent's ``user_config.tts``); None
    (a factory built without one) keeps the agent's own, as before."""
    voix = voix_de_l_appel if voix_de_l_appel is not None else user_config.tts
    runtime_configuration["tts_provider"] = voix.provider
    runtime_configuration["tts_model"] = voix.model
    stamp_sampling_settings(runtime_configuration, user_config.llm)
    stamp_voice_settings(runtime_configuration, voix, run_configs)
    stamp_prompt_cache_key(
        runtime_configuration, user_config.llm, cle_de_cache(workflow_id)
    )
    return runtime_configuration


class AgentRuntimeFactory:
    """Creates agent runtimes against one call's resources."""

    def __init__(
        self,
        *,
        organization_id: int,
        workflow_run_id: int,
        call_worker: PipelineWorker,
        audio_config: AudioConfig | None,
        callbacks_factory: Callable[[str], AgentGenerationCallbacks],
        fetch_recording_audio: Callable[..., Any] | None = None,
        has_recordings: bool = False,
        mps_correlation_id: str | None = None,
        on_agent_error: Callable[[AgentRuntime, Any], Any] | None = None,
        use_draft: bool = False,
        observers: list[BaseObserver] | None = None,
        # [.mark] Keyword-only like every argument here. A later agent is built
        # like the first one: the organization's trade vocabulary for its
        # voice, and the call's live variables for its name filter. None keeps
        # upstream's behaviour.
        lexique_metier: Any = None,
        variables_appel: Callable[[], dict] | None = None,
        contexte_appel: Callable[[], dict] | None = None,
        # [.mark] Chantier agents-specialises (lot 3) : le processeur de prise de notes
        # de la fiche de l'APPEL, pour le sous-circuit d'un agent appelé. None = avant.
        traitement_de_la_fiche: Callable[[AgentRuntime], Any] | None = None,
        # [.mark] Chantier agents-specialises (lot 6) : le cache de préchauffage de l'appel
        # (définitions, graphes, configurations de modèles, outils). None = aucun cache,
        # chaque agent appelé se construit comme avant.
        precharge: Precharge | None = None,
        # [.mark] Lot 3 (D7) : la configuration de la voix de l'APPEL (celle du premier
        # agent), pour l'estampille d'un agent appelé. None = la sienne, comme avant.
        voix_de_l_appel: Any = None,
        # [.mark] fiabilite-orchestration, lot 8 (R12) : le moteur de l'appel, pour brancher la
        # trace du modèle sur le service de chaque agent construit (case de l'agent). None = sans.
        moteur_de_l_appel: Callable[[], Any] | None = None,
    ):
        self._moteur_de_l_appel = moteur_de_l_appel
        self._voix_de_l_appel = voix_de_l_appel
        self.precharge = precharge
        # [.mark] fiabilite-orchestration, lot 3 (F5) : les connexions de l'appel, partagées entre
        # agents au même fournisseur (même adresse, même clé).
        self.postes = Postes(noter=self._noter_connexion_modele)
        self._traitement_de_la_fiche = traitement_de_la_fiche
        self._lexique_metier = lexique_metier
        self._variables_appel = variables_appel or (lambda: {})
        self._contexte_appel = contexte_appel or (lambda: {})
        self._on_agent_error = on_agent_error
        self._use_draft = use_draft
        self._organization_id = organization_id
        self._workflow_run_id = workflow_run_id
        self._call_worker = call_worker
        self._audio_config = audio_config
        self._callbacks_factory = callbacks_factory
        self._fetch_recording_audio = fetch_recording_audio
        self._has_recordings = has_recordings
        self._mps_correlation_id = mps_correlation_id
        self._observers = observers

    def _noter_connexion_modele(self, evenement: dict) -> None:
        """Lot 9 (F11) : une connexion au modèle ouverte ou reprise, rangée dans la fiche de l'appel
        (``mark_connexions_modele``). Ne lève jamais."""
        try:
            moteur = self._moteur_de_l_appel() if self._moteur_de_l_appel else None
            fiche = getattr(moteur, "_gathered_context", None)
            if isinstance(fiche, dict):
                fiche.setdefault("mark_connexions_modele", []).append(evenement)
        except Exception:  # noqa: BLE001
            pass

    @property
    def organization_id(self) -> int:
        """The organization every agent in this call must belong to."""
        return self._organization_id

    async def resolve_destination(self, workflow_id: int) -> tuple[Any, Any]:
        """Look up a destination workflow and pin the definition to run.

        Scoped to the call's organization: a workflow id that belongs to
        another tenant resolves to nothing, exactly as if it did not exist.
        Version selection follows the call it joins, so a call testing the
        first agent's draft transfers to the destination's draft too.
        """
        workflow = await db_client.get_workflow(
            workflow_id, organization_id=self._organization_id
        )
        if not workflow:
            raise AgentBuildError(
                "destination_not_found",
                f"No workflow {workflow_id} in organization {self._organization_id}",
            )

        # Unscoped by itself, but the lookup above already established that
        # this workflow belongs to the call's organization.
        # [.mark] SE-8 : le transfert suit le déploiement progressif, clé = l'appel qui transfère.
        from api.services.publication.deploiement import cle_appel

        definition = await definition_to_run(
            db_client, workflow, use_draft=self._use_draft, cle_de_repartition=cle_appel(self._workflow_run_id)
        )
        if definition is None or not definition.workflow_json:
            raise AgentBuildError(
                "destination_not_published",
                f"Workflow {workflow_id} has no published definition to run",
            )
        return workflow, definition

    async def prechauffer(self, workflow_id: int, *, lire_outils=None) -> None:
        """[.mark] Lot 6 : charge à l'avance ce que ``build`` lira en base pour ``workflow_id``,
        SANS construire de runtime : aucun service de modèle ni de voix, aucun worker, aucune
        connexion. Rien n'entre dans le cache en cas d'erreur (la passation construira alors
        comme avant) ; l'erreur remonte à l'appelant, qui la trace.

        Raises:
            AgentBuildError: cible absente de l'organisation ou sans version publiée.
        """
        precharge = self.precharge
        if precharge is None or workflow_id in precharge.agents:
            return
        workflow, definition = await self.resolve_destination(workflow_id)
        run_configs = definition.workflow_configurations or {}

        from api.services.configuration.ai_model_configuration import (
            get_effective_ai_model_configuration_for_workflow,
        )

        user_config = await get_effective_ai_model_configuration_for_workflow(
            organization_id=self._organization_id,
            workflow_configurations=run_configs,
        )
        dto = ReactFlowDTO.model_validate(definition.workflow_json)
        if lire_outils is not None:
            await precharge.outils(
                uuids_des_outils(dto),
                self._organization_id,
                lire_outils,
                getattr(definition, "outils_epingles", None),
            )
        precharge.agents[workflow_id] = ChargeAgent(
            workflow=workflow, definition=definition, user_config=user_config, dto=dto
        )

    async def build(
        self,
        *,
        workflow_id: int,
        visit_id: str | None = None,
    ) -> AgentRuntime:
        """Build and attach a child worker for one visit to ``workflow_id``.

        The worker starts inactive and is added under the call worker, so its
        lifetime follows the call: it is torn down with the call even if the
        engine never activates it.

        Raises:
            AgentBuildError: The destination cannot host an in-call visit.
        """
        visit_id = visit_id or new_visit_id()
        # [.mark] Lot 6 : ce qu'un préchauffage a déjà lu pour cette cible (jamais un service).
        charge = self.precharge.agents.get(workflow_id) if self.precharge else None
        if charge is not None:
            workflow, definition, user_config = (
                charge.workflow,
                charge.definition,
                charge.user_config,
            )
            run_configs = definition.workflow_configurations or {}
        else:
            workflow, definition = await self.resolve_destination(workflow_id)
            run_configs = definition.workflow_configurations or {}

            from api.services.configuration.ai_model_configuration import (
                get_effective_ai_model_configuration_for_workflow,
            )

            user_config = await get_effective_ai_model_configuration_for_workflow(
                organization_id=self._organization_id,
                workflow_configurations=run_configs,
            )

        if user_config.is_realtime and user_config.realtime is not None:
            # A realtime destination is a different pipeline shape, not a
            # different set of services: it has no STT or TTS stage for the
            # call pipeline to feed. Reject it rather than half-building it.
            raise AgentBuildError(
                "destination_is_realtime",
                f"Workflow {workflow_id} runs a speech-to-speech model, which "
                "cannot take over a cascade call",
            )

        workflow_graph = WorkflowGraph(
            charge.dto
            if charge is not None
            else ReactFlowDTO.model_validate(definition.workflow_json),
            skip_instance_constraints_for={"trigger"},
            outils_epingles=getattr(definition, "outils_epingles", None),
        )

        # [.mark] The call's first agent builds its model with its own cache key
        # (run_pipeline); so does this one. NO voice is created here (lot 3, D7):
        # the TTS (its voice settings and the organization's pronunciations) belongs
        # to the call pipeline and speaks for every agent. ``lexique_metier`` stays
        # accepted by the constructor for the callers that pass it.
        llm = create_llm_service(
            user_config,
            correlation_id=self._mps_correlation_id,
            prompt_cache_key=cle_de_cache(workflow_id),
        )
        # [.mark] Voix-soniox, lot 5 ter (D29) : les balises du cerveau, sous la voix DE L'APPEL.
        poser_les_balises_du_cerveau(
            llm,
            self._voix_de_l_appel if self._voix_de_l_appel is not None else user_config.tts,
            run_configs,
        )
        # [.mark] Lot 8 de builder-agent-vocal : les interrupteurs des interventions du moteur, ceux de CET agent.
        brancher_les_interventions(llm, run_configs)
        # [.mark] Lot 8 (R12) : la trace du modèle suit l'agent appelé (case de CET agent), avant la
        # prise de notes ci-dessous qui lit la trace du moteur. Ne lève jamais.
        if self._moteur_de_l_appel is not None:
            # D20 (voix-soniox) : les phrases du code coupées, avant la trace (qui voit la requête telle qu'elle part).
            brancher_les_coupures(self._moteur_de_l_appel(), llm)
            brancher_la_trace(self._moteur_de_l_appel(), llm, run_configs, workflow.name)
        # Same client policy as the run setup: the conversation LLM also
        # serves out-of-band inference, and extraction gets a separately
        # tagged client only where the run would have created one, so a
        # handoff does not quietly double this agent's provider connections.
        needs_extraction_llm = workflow_graph.uses_variable_extraction() or bool(
            (run_configs.get("call_dispositions") or [])
        )
        inference_llm = llm
        variable_extraction_llm = (
            create_llm_service(
                user_config,
                correlation_id=self._mps_correlation_id,
                usage_context="variable_extraction",
            )
            if needs_extraction_llm
            and user_config.llm.provider == ServiceProviders.DOGRAH.value
            else llm
        )
        # [.mark] fiabilite-orchestration, lot 3 (F5) : même fournisseur, même connexion.
        self.postes.partager(llm, workflow.name)
        if variable_extraction_llm is not llm:
            self.postes.partager(variable_extraction_llm, workflow.name)

        recording_router = None
        if self._has_recordings and self._fetch_recording_audio is not None:
            # Starts disabled until destination node preparation determines
            # whether its formatted prompt uses recording response mode.
            recording_router = RecordingRouterProcessor(
                audio_sample_rate=(
                    self._audio_config.pipeline_sample_rate
                    if self._audio_config
                    else 16000
                ),
                fetch_recording_audio=self._fetch_recording_audio,
            )

        runtime = AgentRuntime(
            visit_id=visit_id,
            workflow_id=workflow_id,
            definition_id=definition.id,
            workflow_name=workflow.name,
            workflow=workflow_graph,
            llm=llm,
            inference_llm=inference_llm,
            variable_extraction_llm=variable_extraction_llm,
            tts=None,  # [.mark] lot 3 : la voix est celle de l'appel
            recording_router=recording_router,
            user_config=user_config,
            runtime_configuration=_estampiller_agent(
                {
                    "stt_provider": user_config.stt.provider,
                    "stt_model": user_config.stt.model,
                    "tts_provider": user_config.tts.provider,
                    "tts_model": user_config.tts.model,
                    "llm_provider": user_config.llm.provider,
                    "llm_model": user_config.llm.model,
                },
                user_config,
                workflow_id,
                self._voix_de_l_appel,
                run_configs,
            ),
            is_child=True,
            entered_at=None,
            # [.mark] This agent's own switches, the call's live variables.
            filtre_nom_civilite=creer_filtre_nom_civilite(
                run_configs,
                self._variables_appel,
                self._contexte_appel,
                # [.mark] Voix-soniox (D-10) : le mode d'envoi est celui de la VOIX DE L'APPEL.
                voix=self._voix_de_l_appel
                if self._voix_de_l_appel is not None
                else user_config.tts,
            ),
            # [.mark] Chantier agents-specialises : ses réglages (groupe, plafond).
            reglages=dict(run_configs),
        )
        if self._traitement_de_la_fiche is not None:
            # [.mark] Lot 3 : la fiche suit l'agent appelé, jusque dans son sous-circuit.
            runtime.post_scriptum = self._traitement_de_la_fiche(runtime)
        try:
            await self.attach(runtime)
        except BaseException:
            await runtime.abort("preparation cancelled")
            raise
        logger.info(
            f"[transfer] built agent visit {visit_id} for workflow {workflow_id} "
            f"({workflow.name}) definition={definition.id} "
            f"v{definition.version_number}/{definition.status} "
            f"llm={user_config.llm.provider}/{user_config.llm.model} "
            "(voice: the call's)"
        )
        return runtime

    async def attach(self, runtime: AgentRuntime) -> None:
        """Give ``runtime`` a worker of its own and start it under the call.

        Separate from building the services so the call's first agent can be
        attached once the call pipeline is running: a child's spans join the
        call's conversation trace, and that trace only exists from the moment
        the call pipeline starts.
        """
        if runtime.worker is not None or runtime.retired:
            return

        callbacks = self._callbacks_factory(runtime.visit_id)
        generation_callbacks = AgentGenerationProcessor(
            generation_started_callback=callbacks.generation_started,
            llm_text_frame_callback=callbacks.llm_text_frame,
        )
        # [.mark] passages-fiables : l'option 2 et la notice d'un tour, par les trames autour du cerveau (tout service).
        from api.services.pipecat.avant_la_requete import (
            autour_du_cerveau,
            outils_de_l_agent,
        )

        moteur = self._moteur_de_l_appel() if self._moteur_de_l_appel else None
        # [.mark] T38 : les outils de ses étapes, lus une fois à l'attache (le préchauffage les sert) : ils disent les modules qu'il porte
        outils = await outils_de_l_agent(moteur, runtime) if moteur is not None else None
        pipeline = build_agent_generation_pipeline(
            runtime.llm,
            generation_callbacks,
            recording_router=runtime.recording_router,
            filtre_nom_civilite=runtime.filtre_nom_civilite,  # [.mark]
            post_scriptum=runtime.post_scriptum,  # [.mark]
            autour_du_cerveau=autour_du_cerveau(moteur, runtime, outils),  # [.mark]
        )
        call_tracing_context = getattr(self._call_worker, "_tracing_context", None)
        if call_tracing_context is None:
            # Not fatal -- the call runs fine untraced -- but it is invisible
            # from the trace itself, which comes out with turns and no
            # generations inside them rather than with anything missing.
            logger.warning(
                f"[transfer] visit {runtime.visit_id} attached without the call's "
                "tracing context; this agent's LLM and TTS will emit no spans"
            )
        runtime.worker = create_agent_worker(
            pipeline,
            name=runtime.visit_id,
            audio_config=self._audio_config,
            call_tracing_context=call_tracing_context,
            call_worker_name=self._call_worker.name,
            observers=self._observers,
        )

        if self._on_agent_error is not None:
            # An agent's errors stay inside its own worker, so the call
            # pipeline's termination funnel never sees them. That is
            # deliberate: only the engine knows whether the failing agent is
            # the one talking to the caller.
            @runtime.worker.event_handler("on_pipeline_error")
            async def _on_agent_pipeline_error(_worker, frame):
                await self._on_agent_error(runtime, frame)

        # Children inherit the call worker's lifetime: the runner starts this
        # one right away and tears it down with the call, so an agent prepared
        # for a transfer that never commits cannot outlive the call.
        await self._call_worker.add_workers(runtime.worker)
