"""Service helpers for text-chat session lifecycle orchestration."""

import json
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from loguru import logger
from pipecat.utils.enums import EndTaskReason

from api.db import db_client
from api.db.models import WorkflowRunTextSessionModel
from api.db.workflow_run_text_session_client import (
    WorkflowRunTextSessionRevisionConflictError,
)
from api.enums import WorkflowRunState
from api.services.apres_appel.rappels import CLE_RAPPEL, rappels_de
from api.services.modules import crochets
from api.services.workflow.disposition_mapping import map_disposition
from api.services.workflow.text_chat_logs import (
    build_text_chat_realtime_feedback_events,
)
from api.services.workflow.text_chat_runner import (
    default_text_chat_checkpoint,
    execute_text_chat_pending_turn,
    extract_text_chat_final_disposition,
    extract_text_chat_final_variables,
    merge_text_chat_usage_info,
    normalize_text_chat_checkpoint,
)
from api.services.workflow_run_artifacts import upload_workflow_run_artifacts
from api.tasks.function_names import FunctionNames
from api.utils.transcript import generate_transcript_text

TEXT_CHAT_SESSION_VERSION = 1


class TextChatSessionRevisionConflictError(Exception):
    def __init__(self, expected_revision: int, actual_revision: int):
        self.expected_revision = expected_revision
        self.actual_revision = actual_revision
        super().__init__(
            "Text chat session revision conflict: "
            f"expected {expected_revision}, found {actual_revision}"
        )


class TextChatSessionExecutionError(Exception):
    """Raised when the assistant turn fails to execute."""


class TextChatPendingTurnLostError(Exception):
    """Raised when the pending turn disappears before persistence completes."""


class TextChatTurnNotFoundError(Exception):
    """Raised when a requested rewind cursor does not exist in the session."""


def default_text_chat_session_data() -> dict[str, Any]:
    return {
        "version": TEXT_CHAT_SESSION_VERSION,
        "status": "idle",
        "cursor_turn_id": None,
        "turns": [],
        "discarded_future": [],
        "simulator": {
            "enabled": False,
            "config": {},
        },
    }


def normalize_text_chat_session_data(
    session_data: dict[str, Any] | None,
) -> dict[str, Any]:
    normalized = {
        **default_text_chat_session_data(),
        **(session_data or {}),
    }
    normalized["turns"] = list(normalized.get("turns") or [])
    normalized["discarded_future"] = list(normalized.get("discarded_future") or [])
    simulator = normalized.get("simulator") or {}
    normalized["simulator"] = {
        "enabled": bool(simulator.get("enabled", False)),
        "config": dict(simulator.get("config") or {}),
    }
    return normalized


async def initialize_text_chat_session(
    *,
    run_id: int,
    text_session: WorkflowRunTextSessionModel,
) -> WorkflowRunTextSessionModel:
    session_data = normalize_text_chat_session_data(text_session.session_data)
    checkpoint = normalize_text_chat_checkpoint(text_session.checkpoint)

    session_data["turns"] = [build_pending_text_chat_turn(user_text=None)]
    session_data["status"] = "pending_assistant_turn"
    checkpoint["anchor_turn_id"] = latest_completed_text_chat_turn_id(
        session_data["turns"]
    )

    try:
        await db_client.update_workflow_run_text_session(
            run_id,
            session_data=session_data,
            checkpoint=checkpoint,
            expected_revision=text_session.revision,
        )
    except WorkflowRunTextSessionRevisionConflictError as e:
        raise TextChatSessionRevisionConflictError(
            expected_revision=e.expected_revision,
            actual_revision=e.actual_revision,
        ) from e

    return await _reload_text_chat_session(run_id)


async def append_text_chat_user_message(
    *,
    run_id: int,
    text_session: WorkflowRunTextSessionModel,
    user_text: str,
    expected_revision: int | None,
) -> WorkflowRunTextSessionModel:
    session_data = normalize_text_chat_session_data(text_session.session_data)
    checkpoint = normalize_text_chat_checkpoint(text_session.checkpoint)

    active_turns, discarded_future = truncate_text_chat_future_turns(session_data)
    active_turns.append(build_pending_text_chat_turn(user_text=user_text))

    session_data["turns"] = active_turns
    session_data["discarded_future"] = discarded_future
    session_data["cursor_turn_id"] = None
    session_data["status"] = "pending_assistant_turn"
    checkpoint["anchor_turn_id"] = latest_completed_text_chat_turn_id(active_turns)

    try:
        await db_client.update_workflow_run_text_session(
            run_id,
            session_data=session_data,
            checkpoint=checkpoint,
            expected_revision=expected_revision,
        )
    except WorkflowRunTextSessionRevisionConflictError as e:
        raise TextChatSessionRevisionConflictError(
            expected_revision=e.expected_revision,
            actual_revision=e.actual_revision,
        ) from e

    return await _reload_text_chat_session(run_id)


async def rewind_text_chat_session_state(
    *,
    run_id: int,
    text_session: WorkflowRunTextSessionModel,
    cursor_turn_id: str | None,
    expected_revision: int | None,
) -> WorkflowRunTextSessionModel:
    session_data = normalize_text_chat_session_data(text_session.session_data)
    validate_text_chat_turn_cursor(session_data, cursor_turn_id)

    session_data["cursor_turn_id"] = cursor_turn_id
    session_data["status"] = "rewound" if cursor_turn_id else "idle"

    try:
        await db_client.update_workflow_run_text_session(
            run_id,
            session_data=session_data,
            expected_revision=expected_revision,
        )
    except WorkflowRunTextSessionRevisionConflictError as e:
        raise TextChatSessionRevisionConflictError(
            expected_revision=e.expected_revision,
            actual_revision=e.actual_revision,
        ) from e

    await db_client.update_workflow_run(
        run_id,
        logs={
            "realtime_feedback_events": build_text_chat_realtime_feedback_events(
                session_data
            )
        },
    )

    return await _reload_text_chat_session(run_id)


def build_text_chat_completion_write(
    *,
    text_session: WorkflowRunTextSessionModel,
    completed_at: datetime,
    disposition: str,
    mapped_disposition: str,
    extracted: dict[str, Any],
    issue: str | None = None,
    mapped_issue: str | None = None,
    rappels_de_la_fin: list[dict] | None = None,
) -> dict[str, Any]:
    """Project one session snapshot into the completion write's arguments.

    Kept separate from ``complete_text_chat_session`` so a revision conflict can
    rebuild the write against whatever state won, instead of re-committing the
    stale snapshot the call started from.
    """
    workflow_run = text_session.workflow_run
    completed_session_data = normalize_text_chat_session_data(text_session.session_data)
    completed_session_data["status"] = "completed"

    gathered_context = workflow_run.gathered_context or {}
    call_tags = list(gathered_context.get("call_tags") or [])
    if disposition not in call_tags:
        call_tags.append(disposition)
    # [.mark] C4: the business outcome is a tag too (like a voice call's refined disposition).
    if issue and issue not in call_tags:
        call_tags.append(issue)
    # A workflow author turns an extracted variable into a call tag by naming it
    # `tag_*`; PipecatEngine.record_call_tags does this promotion on the voice
    # path, after extraction has landed.
    for key, value in extracted.items():
        if not key.startswith("tag_") or not isinstance(value, str) or not value:
            continue
        if value not in call_tags:
            call_tags.append(value)

    usage_info = dict(workflow_run.usage_info or {})
    usage_info["call_duration_seconds"] = _text_chat_duration_seconds(
        text_session,
        completed_at=completed_at,
    )

    # [.mark] 03/12 03 h 06 (o) : la transmission faite à la fin de la partie (``crochets.fin_de_l_appel`` / ``issue_de_fin``) l'est dans la COPIE de la fiche du point de reprise ; la base fusionne
    # ``gathered_context`` sur celui du dernier tour : sans ceci elle n'arrive jamais dans la fiche finale. Seule la clé des rappels est fusionnée, rien d'autre n'est touché.
    de_la_fin = rappels_de_la_fin if rappels_de_la_fin is not None else rappels_de(fiche_de_la_partie(text_session))
    fusion = _rappels_fusionnes(rappels_de(gathered_context), de_la_fin)

    return {
        "session_data": completed_session_data,
        "usage_info": usage_info,
        "gathered_context": {
            **extracted,
            **({CLE_RAPPEL: fusion} if de_la_fin else {}),
            # [.mark] C4: the business outcome when there is one; the status below stays the mechanism.
            "call_disposition": issue or disposition,
            "mapped_call_disposition": (mapped_issue if issue else None) or mapped_disposition,
            # Text chats end on an explicit completion reason rather than a
            # teardown Dograh observed, so mechanism and outcome coincide.
            "call_status": disposition,
            "call_tags": call_tags,
        },
        "logs": {
            "realtime_feedback_events": build_text_chat_realtime_feedback_events(
                completed_session_data
            )
        },
        "state": WorkflowRunState.COMPLETED.value,
    }


def _rappels_fusionnes(en_base: list[dict], de_la_fin: list[dict]) -> list[dict]:
    """(o) Les rappels écrits en base (fiche du dernier tour) et ceux de la fiche du point de reprise après la fin de la partie : tous gardés ; une même entrée (le même sans son horodatage) est une seule."""
    def cle(entree: dict) -> str:
        return json.dumps({k: v for k, v in entree.items() if k != "le"}, sort_keys=True, default=str)

    fusion = list(en_base)
    for entree in de_la_fin:
        pareilles = [i for i, x in enumerate(fusion) if cle(x) == cle(entree)]
        if pareilles:
            fusion[pareilles[0]] = entree
        else:
            fusion.append(entree)
    return fusion


def fiche_de_la_partie(text_session: WorkflowRunTextSessionModel) -> dict | None:
    """La fiche de l'appel du point de reprise, telle qu'elle est ; ``None`` quand le point de reprise est illisible (une fin ne dépend jamais de lui)."""
    checkpoint = text_session.checkpoint
    fiche = checkpoint.get("gathered_context") if isinstance(checkpoint, dict) else None
    return fiche if isinstance(fiche, dict) else None


async def _issue_de_la_partie(run_id: int, text_session: WorkflowRunTextSessionModel, extracted: dict) -> str | None:
    """[.mark] Lot 8a (113 bis) : un dossier commencé (commande, réservation), ni enregistré ni annulé, à la fin de la partie : « abandonné », comme à la voix (``_end_call``), par la même priorité
    écrite et AVANT le classement par le modèle (qui n'est plus appelé pour rien) ; une issue déjà posée dans la fiche n'est jamais écrasée. Avant, rien ne la posait au clavier."""
    workflow_run = text_session.workflow_run
    return crochets.issue_de_fin(fiche_de_la_partie(text_session)) or await extract_text_chat_final_disposition(
        workflow_run_id=run_id,
        workflow_id=workflow_run.workflow_id,
        organization_id=workflow_run.workflow.organization_id,
        checkpoint=text_session.checkpoint,
        session_data=normalize_text_chat_session_data(text_session.session_data),
        extracted=extracted,
    )


async def _issue_et_rappels_de_la_fin(run_id: int, text_session: WorkflowRunTextSessionModel, extracted: dict) -> tuple[str | None, str | None, list]:
    """L'issue de la partie, sa disposition, et les rappels de la fiche (o) : lus UNE fois, après la transmission de fin ; rejoués tels quels si l'écriture est refaite sur un état rechargé."""
    issue = await _issue_de_la_partie(run_id, text_session, extracted)
    rappels_de_la_fin = rappels_de(fiche_de_la_partie(text_session))
    mapped_issue = await map_disposition(text_session.workflow_run.workflow.organization_id, issue) if issue else None
    return issue, mapped_issue, rappels_de_la_fin


async def _jouer_la_fin_de_la_partie(run_id: int, text_session: WorkflowRunTextSessionModel) -> None:
    """[.mark] Lot 8a (C4) : la fin d'une partie au clavier demandée ou par inactivité (seul point d'entrée : les trois appelants passent par ``complete_text_chat_session``). Jouée UNE fois, la fin
    écrite et seulement alors (un conflit de révision n'a pas fini la partie). ⛔ Ne lève jamais."""
    workflow_run = text_session.workflow_run
    # ``run_configs`` ``None`` (aucun module écarté), comme la fin d'un tour : les appelants chargent la session sans ``definition`` (objet détaché, la lire lève).
    fin = crochets.FinDeLAppel(run_id, fiche_de_la_partie(text_session), workflow_run.workflow.organization_id, None, au_clavier=True)
    await crochets.fin_de_l_appel(fin)


async def complete_text_chat_session(
    *,
    run_id: int,
    text_session: WorkflowRunTextSessionModel,
    expected_revision: int | None,
    completion_reason: str = EndTaskReason.USER_HANGUP.value,
    completed_at: datetime | None = None,
) -> WorkflowRunTextSessionModel:
    """End a text chat and schedule its artifact and post-run work.

    The session revision and workflow-run completion are committed atomically.
    That makes an end request race safely with an in-flight message: whichever
    operation locks and updates the session first wins, and the other receives
    the normal revision conflict.

    The write is always guarded by a revision, even when the caller pins none:
    final variable extraction waits on an LLM between reading the session and
    writing it back, and an unguarded write would clobber anything committed in
    that window. A caller that pinned no revision still gets its chat ended --
    the conflict is retried once against the state that won.
    """
    workflow_run = text_session.workflow_run
    if workflow_run.is_completed:
        # Preserve the existing idempotent behavior for repeated end requests.
        await _enqueue_text_chat_completion(run_id)
        return await _reload_text_chat_session(run_id)

    completed_at = completed_at or datetime.now(UTC)
    disposition = completion_reason
    mapped_disposition = await map_disposition(
        workflow_run.workflow.organization_id, disposition
    )

    # A voice call extracts the current node's variables during engine teardown.
    # Text chat has no engine here, and a chat the user walks away from never
    # transitions, so without this the node's variables are never extracted at
    # all -- and the webhooks rendered from gathered_context ship blanks.
    extracted = await extract_text_chat_final_variables(
        workflow_run_id=run_id,
        workflow_id=workflow_run.workflow_id,
        # The organization this call was already authorized against, so the
        # helper's unscoped run read can be validated rather than trusted.
        organization_id=workflow_run.workflow.organization_id,
        checkpoint=text_session.checkpoint,
        # Completion can win while a turn is still pending, and that turn's user
        # message is only in session_data until it executes. The transcript
        # reads it from there; so must extraction.
        session_data=normalize_text_chat_session_data(text_session.session_data),
    )

    # [.mark] agent-facon-tala, C4: the business outcome at EVERY ending (hangup, inactivity, end of the
    # keyboard), from the conversation and the record, like a voice call's teardown. ``None``: the list has no
    # outcome to take, the mechanical status stays.
    issue, mapped_issue, rappels_de_la_fin = await _issue_et_rappels_de_la_fin(run_id, text_session, extracted)

    # The snapshot this write is built from was read before the extraction
    # above, which waits on an LLM for a second or more. Guard the write with
    # the revision that snapshot came from even when the caller pinned none,
    # or a message or rewind committing meanwhile is silently overwritten.
    try:
        await db_client.complete_workflow_run_text_session(
            run_id,
            expected_revision=(
                text_session.revision
                if expected_revision is None
                else expected_revision
            ),
            **build_text_chat_completion_write(
                text_session=text_session,
                completed_at=completed_at,
                disposition=disposition,
                mapped_disposition=mapped_disposition,
                extracted=extracted,
                issue=issue,
                mapped_issue=mapped_issue,
                rappels_de_la_fin=rappels_de_la_fin,
            ),
        )
    except WorkflowRunTextSessionRevisionConflictError as e:
        if expected_revision is not None:
            raise TextChatSessionRevisionConflictError(
                expected_revision=e.expected_revision,
                actual_revision=e.actual_revision,
            ) from e

        # No revision was pinned, so the caller asked to end the chat whatever
        # else lands. Honour that, but off the state that actually won rather
        # than the snapshot this call started from. `extracted` is reused: the
        # racing turn only appended to the same conversation, and a second LLM
        # round trip on an already-contended path is not worth the freshness.
        text_session = await _reload_text_chat_session(run_id)
        if text_session.workflow_run.is_completed:
            await _enqueue_text_chat_completion(run_id)
            return text_session
        try:
            await db_client.complete_workflow_run_text_session(
                run_id,
                expected_revision=text_session.revision,
                **build_text_chat_completion_write(
                    text_session=text_session,
                    completed_at=completed_at,
                    disposition=disposition,
                    mapped_disposition=mapped_disposition,
                    extracted=extracted,
                    issue=issue,
                    mapped_issue=mapped_issue,
                    rappels_de_la_fin=rappels_de_la_fin,
                ),
            )
        except WorkflowRunTextSessionRevisionConflictError as retry_error:
            # Lost twice: report it rather than retry until something sticks.
            raise TextChatSessionRevisionConflictError(
                expected_revision=retry_error.expected_revision,
                actual_revision=retry_error.actual_revision,
            ) from retry_error

    completed_session_data = normalize_text_chat_session_data(text_session.session_data)
    completed_session_data["status"] = "completed"
    feedback_events = build_text_chat_realtime_feedback_events(completed_session_data)

    await _jouer_la_fin_de_la_partie(run_id, text_session)
    await _upload_text_chat_transcript(run_id, feedback_events)
    await _enqueue_text_chat_completion(run_id)

    return await _reload_text_chat_session(run_id)


def _session_data_with_completed_turn(
    text_session: WorkflowRunTextSessionModel, execution: Any
) -> dict[str, Any]:
    """The session data with its pending turn closed by the execution's result."""
    completed_session_data = normalize_text_chat_session_data(text_session.session_data)
    completed_turns = list(completed_session_data.get("turns") or [])
    if not completed_turns or completed_turns[-1].get("status") != "pending":
        raise TextChatPendingTurnLostError(
            "Text chat session lost its pending turn before completion"
        )

    completed_turns[-1]["status"] = "completed"
    completed_turns[-1]["assistant_message"] = (
        {
            "text": execution.assistant_text,
            "created_at": execution.assistant_created_at,
        }
        if execution.assistant_text
        else None
    )
    completed_turns[-1]["events"] = execution.events
    completed_turns[-1]["usage"] = execution.usage
    completed_turns[-1]["checkpoint_after_turn"] = execution.checkpoint
    completed_session_data["turns"] = completed_turns
    completed_session_data["status"] = "completed" if execution.is_completed else "idle"
    return completed_session_data


async def _gathered_context_after_the_call(
    *,
    workflow_id: int,
    run_id: int,
    text_session: WorkflowRunTextSessionModel,
    execution: Any,
    session_data: dict[str, Any],
) -> dict[str, Any]:
    """[.mark] V10 (1t.7) : une seule voix, la fiche d'après l'appel est relue aussi quand l'AGENT clôt (un appel au téléphone la relit à son raccrochage),
    comme ``complete_text_chat_session`` le fait quand la personne s'en va. Ne lève jamais."""
    extracted = await extract_text_chat_final_variables(
        workflow_run_id=run_id,
        workflow_id=workflow_id,
        organization_id=text_session.workflow_run.workflow.organization_id,
        checkpoint=execution.checkpoint,
        session_data=session_data,
    )
    return {**(execution.gathered_context or {}), **extracted}


async def execute_pending_text_chat_turn(
    *,
    workflow_id: int,
    run_id: int,
    text_session: WorkflowRunTextSessionModel,
) -> WorkflowRunTextSessionModel:
    """Execute the current pending assistant turn and persist its side effects."""
    session_data = normalize_text_chat_session_data(text_session.session_data)
    checkpoint = normalize_text_chat_checkpoint(text_session.checkpoint)

    try:
        execution = await execute_text_chat_pending_turn(
            workflow_run_id=run_id,
            workflow_id=workflow_id,
            session_data=session_data,
            checkpoint=checkpoint,
        )
    except Exception as e:
        await _mark_pending_turn_failed(
            run_id=run_id,
            text_session=text_session,
            error_message=str(e),
        )
        raise TextChatSessionExecutionError(
            f"Failed to execute text chat assistant turn: {e}"
        ) from e

    completed_session_data = _session_data_with_completed_turn(text_session, execution)

    completed_at = datetime.now(UTC)
    existing_usage_info = text_session.workflow_run.usage_info or {}
    merged_usage_info = merge_text_chat_usage_info(existing_usage_info, execution.usage)
    merged_usage_info["call_duration_seconds"] = _text_chat_duration_seconds(
        text_session,
        completed_at=completed_at,
    )
    feedback_events = build_text_chat_realtime_feedback_events(completed_session_data)
    text_chat_logs = {"realtime_feedback_events": feedback_events}

    gathered_context = execution.gathered_context
    if execution.is_completed:
        gathered_context = await _gathered_context_after_the_call(
            workflow_id=workflow_id, run_id=run_id, text_session=text_session,
            execution=execution, session_data=completed_session_data,
        )

    try:
        if execution.is_completed:
            await db_client.complete_workflow_run_text_session(
                run_id,
                session_data=completed_session_data,
                checkpoint=execution.checkpoint,
                expected_revision=text_session.revision,
                usage_info=merged_usage_info,
                initial_context=execution.initial_context,
                gathered_context=gathered_context,
                logs=text_chat_logs,
                state=execution.state,
            )
        else:
            await db_client.update_workflow_run_text_session(
                run_id,
                session_data=completed_session_data,
                checkpoint=execution.checkpoint,
                expected_revision=text_session.revision,
            )
    except WorkflowRunTextSessionRevisionConflictError as e:
        raise TextChatSessionRevisionConflictError(
            expected_revision=e.expected_revision,
            actual_revision=e.actual_revision,
        ) from e

    if execution.is_completed:
        await _upload_text_chat_transcript(run_id, feedback_events)
        await _enqueue_text_chat_completion(run_id)
    else:
        await db_client.update_workflow_run(
            run_id,
            initial_context=execution.initial_context,
            usage_info=merged_usage_info,
            gathered_context=execution.gathered_context,
            logs=text_chat_logs,
            state=execution.state,
            is_completed=False,
        )

    return await _reload_text_chat_session(run_id)


def validate_text_chat_turn_cursor(
    session_data: dict[str, Any],
    cursor_turn_id: str | None,
) -> None:
    if cursor_turn_id is None:
        return
    if not any(turn.get("id") == cursor_turn_id for turn in session_data["turns"]):
        raise TextChatTurnNotFoundError("Turn not found in text chat session")


def truncate_text_chat_future_turns(
    session_data: dict[str, Any],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    cursor_turn_id = session_data.get("cursor_turn_id")
    turns = list(session_data.get("turns") or [])
    discarded_future = list(session_data.get("discarded_future") or [])

    if cursor_turn_id is None:
        return turns, discarded_future

    for index, turn in enumerate(turns):
        if turn.get("id") == cursor_turn_id:
            active_turns = turns[: index + 1]
            future_turns = turns[index + 1 :]
            if future_turns:
                discarded_future.append(
                    {
                        "rewound_from_turn_id": cursor_turn_id,
                        "discarded_at": datetime.now(UTC).isoformat(),
                        "turns": future_turns,
                    }
                )
            return active_turns, discarded_future

    raise TextChatTurnNotFoundError("Turn not found in text chat session")


def latest_completed_text_chat_turn_id(turns: list[dict[str, Any]]) -> str | None:
    for turn in reversed(turns):
        if turn.get("status") == "completed":
            return turn.get("id")
    return None


def build_pending_text_chat_turn(*, user_text: str | None) -> dict[str, Any]:
    now = datetime.now(UTC).isoformat()
    return {
        "id": f"turn_{uuid4().hex[:12]}",
        "status": "pending",
        "created_at": now,
        "user_message": (
            {
                "text": user_text,
                "created_at": now,
            }
            if user_text is not None
            else None
        ),
        "assistant_message": None,
        "events": [],
        "usage": {},
    }


async def _mark_pending_turn_failed(
    *,
    run_id: int,
    text_session: WorkflowRunTextSessionModel,
    error_message: str,
) -> None:
    failed_session_data = normalize_text_chat_session_data(text_session.session_data)
    failed_turns = list(failed_session_data.get("turns") or [])
    if not failed_turns or failed_turns[-1].get("status") != "pending":
        return

    failed_turns[-1]["status"] = "failed"
    failed_turns[-1]["events"] = [
        *(failed_turns[-1].get("events") or []),
        {
            "type": "execution_error",
            "created_at": datetime.now(UTC).isoformat(),
            "payload": {"message": error_message},
        },
    ]
    failed_session_data["turns"] = failed_turns
    failed_session_data["status"] = "error"
    try:
        await db_client.update_workflow_run_text_session(
            run_id,
            session_data=failed_session_data,
            expected_revision=text_session.revision,
        )
    except WorkflowRunTextSessionRevisionConflictError:
        return


async def _enqueue_text_chat_completion(run_id: int) -> None:
    """Schedule integrations, webhooks, and billing for a completed text chat."""
    # Imported lazily so API route imports do not eagerly load the ARQ worker
    # task graph.
    from api.tasks.arq import enqueue_job

    await enqueue_job(
        FunctionNames.PROCESS_WORKFLOW_COMPLETION,
        run_id,
        _job_id=f"workflow-completion-{run_id}",
    )


def _text_chat_duration_seconds(
    text_session: WorkflowRunTextSessionModel,
    *,
    completed_at: datetime,
) -> float:
    """Wall-clock duration from text-session creation through completion."""
    started_at = getattr(text_session, "created_at", None) or getattr(
        text_session.workflow_run,
        "created_at",
        None,
    )
    if started_at is None:
        return 0.0
    if started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=UTC)
    if completed_at.tzinfo is None:
        completed_at = completed_at.replace(tzinfo=UTC)
    return max(0.0, (completed_at - started_at).total_seconds())


async def _upload_text_chat_transcript(
    run_id: int,
    feedback_events: list[dict[str, Any]],
) -> None:
    """Persist the text transcript before webhooks render their payload."""
    transcript_text = generate_transcript_text(feedback_events)
    if not transcript_text:
        logger.debug(
            f"No text-chat transcript events for run {run_id}; skipping upload"
        )
        return
    try:
        await upload_workflow_run_artifacts(
            run_id,
            transcript_text=transcript_text,
        )
    except Exception as e:  # noqa: BLE001 - artifact failure must not block webhooks
        logger.error(f"Failed to upload text-chat transcript for run {run_id}: {e}")


async def _reload_text_chat_session(run_id: int) -> WorkflowRunTextSessionModel:
    organization_id = await db_client.get_organization_id_by_workflow_run_id(run_id)
    if organization_id is None:
        raise TextChatSessionExecutionError(
            "Workflow run organization not found after update"
        )
    updated_text_session = await db_client.get_workflow_run_text_session(
        run_id,
        organization_id=organization_id,
    )
    if updated_text_session is None:
        raise TextChatSessionExecutionError("Text chat session not found after update")
    return updated_text_session


__all__ = [
    "TEXT_CHAT_SESSION_VERSION",
    "TextChatTurnNotFoundError",
    "append_text_chat_user_message",
    "build_pending_text_chat_turn",
    "complete_text_chat_session",
    "TextChatPendingTurnLostError",
    "TextChatSessionExecutionError",
    "TextChatSessionRevisionConflictError",
    "default_text_chat_checkpoint",
    "default_text_chat_session_data",
    "execute_pending_text_chat_turn",
    "initialize_text_chat_session",
    "latest_completed_text_chat_turn_id",
    "normalize_text_chat_checkpoint",
    "normalize_text_chat_session_data",
    "rewind_text_chat_session_state",
    "truncate_text_chat_future_turns",
    "validate_text_chat_turn_cursor",
]
