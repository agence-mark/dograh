from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from loguru import logger
from pydantic import ValidationError

from api.constants import MPS_API_URL
from api.db import db_client
from api.db.models import OrganizationConfigurationModel
from api.enums import OrganizationConfigurationKey
from api.schemas.ai_model_configuration import (
    DOGRAH_DEFAULT_LANGUAGE,
    DOGRAH_DEFAULT_VOICE,
    DOGRAH_SPEED_MAX,
    DOGRAH_SPEED_MIN,
    BYOKAIModelConfiguration,
    BYOKPipelineAIModelConfiguration,
    BYOKRealtimeAIModelConfiguration,
    DograhManagedAIModelConfiguration,
    EffectiveAIModelConfiguration,
    OrganizationAIModelConfigurationV2,
    compile_ai_model_configuration_v2,
)
from api.services.cles_reference import resoudre_les_cles
from api.services.configuration.masking import (
    SERVICE_SECRET_FIELDS,
    contains_masked_key,
    mask_key,
    resolve_masked_api_keys,
)
from api.services.configuration.registry import ServiceProviders
from api.services.configuration.resolve import resolve_effective_config

AIModelConfigurationSource = Literal["organization_v2", "legacy_user_v1", "empty"]
WORKFLOW_MODEL_CONFIGURATION_V2_OVERRIDE_KEY = "model_configuration_v2_override"


@dataclass
class ResolvedAIModelConfiguration:
    effective: EffectiveAIModelConfiguration
    source: AIModelConfigurationSource
    organization_configuration: OrganizationAIModelConfigurationV2 | None = None


@dataclass
class WorkflowAIModelConfigurationMigrationResult:
    workflow_count: int = 0
    definition_count: int = 0
    workflow_ids: list[int] | None = None


async def get_resolved_ai_model_configuration(
    *,
    organization_id: int | None,
) -> ResolvedAIModelConfiguration:
    """Resolve the effective model configuration for an organization."""
    organization_configuration_row = (
        await _get_organization_ai_model_configuration_v2_row(organization_id)
    )
    organization_configuration = _parse_organization_ai_model_configuration_v2(
        organization_configuration_row,
        organization_id,
    )
    if organization_configuration is not None:
        effective = compile_ai_model_configuration_v2(organization_configuration)
        if organization_configuration_row is not None:
            effective.last_validated_at = (
                organization_configuration_row.last_validated_at
            )
        return ResolvedAIModelConfiguration(
            effective=effective,
            source="organization_v2",
            organization_configuration=organization_configuration,
        )

    return ResolvedAIModelConfiguration(
        effective=EffectiveAIModelConfiguration(),
        source="empty",
    )


async def get_effective_ai_model_configuration_for_workflow(
    *,
    organization_id: int | None,
    workflow_configurations: dict | None,
) -> EffectiveAIModelConfiguration:
    # [.mark] What a call runs with: a key of the key library chosen by reference in « Models »
    # or in the agent's settings is replaced by the key itself here, before any reader of
    # ``api_key`` (direct-et-passe-muette, lot 0 bis, P21). Screens never read through here.
    return await resoudre_les_cles(
        await _effective_for_workflow(
            organization_id=organization_id,
            workflow_configurations=workflow_configurations,
        ),
        organization_id,
        strict=False,
    )


async def _effective_for_workflow(
    *,
    organization_id: int | None,
    workflow_configurations: dict | None,
) -> EffectiveAIModelConfiguration:
    workflow_configurations = workflow_configurations or {}
    v2_override = workflow_configurations.get(
        WORKFLOW_MODEL_CONFIGURATION_V2_OVERRIDE_KEY
    )
    if v2_override:
        return compile_ai_model_configuration_v2(
            OrganizationAIModelConfigurationV2.model_validate(v2_override)
        )

    resolved_config = await get_resolved_ai_model_configuration(
        organization_id=organization_id,
    )
    overrides = workflow_configurations.get("model_overrides")
    try:
        return resolve_effective_config(resolved_config.effective, overrides)
    except ValidationError as exc:
        # [.mark] READING a stored override must never stop a call.
        #
        # 🔴 Since 2026-09-11 the merge is validated, which is what refuses an
        # invalid override at SAVE time. But an override written before that,
        # or written straight into the database, would now raise here — at the
        # start of a call — and the caller would simply get nothing.
        #
        # ⛔ Falling back to the client's own configuration, without the
        # override: the agent answers with its client's settings instead of not
        # answering at all. Same shape as `_parse_organization_ai_model_
        # configuration_v2` above, which logs and falls back rather than break.
        # Raised by the second review of 2026-09-11.
        # ⛔ `error`, not `warning`: the run goes on, but it goes on with a
        # DIFFERENT model than the agent was pinned to, and nothing on any
        # screen says so. The realistic trigger is not stale data, it is a
        # bound tightened later — that day, existing overrides stop applying in
        # silence. Raised by the third review of 2026-09-11.
        logger.error(
            f"Invalid model_overrides for organization {organization_id}: {type(exc).__name__}. "
            f"This run falls back to the organization configuration, so the "
            f"agent plays with its client's model instead of its own."
        )
        return resolve_effective_config(resolved_config.effective, None)


async def get_organization_ai_model_configuration_v2(
    organization_id: int | None,
) -> OrganizationAIModelConfigurationV2 | None:
    row = await _get_organization_ai_model_configuration_v2_row(organization_id)
    return _parse_organization_ai_model_configuration_v2(row, organization_id)


async def update_organization_ai_model_configuration_last_validated_at(
    organization_id: int,
) -> None:
    await db_client.mark_configuration_validated(
        organization_id,
        OrganizationConfigurationKey.MODEL_CONFIGURATION_V2.value,
    )


async def _get_organization_ai_model_configuration_v2_row(
    organization_id: int | None,
) -> OrganizationConfigurationModel | None:
    if organization_id is None:
        return None
    return await db_client.get_configuration(
        organization_id,
        OrganizationConfigurationKey.MODEL_CONFIGURATION_V2.value,
    )


def _parse_organization_ai_model_configuration_v2(
    row: OrganizationConfigurationModel | None,
    organization_id: int | None,
) -> OrganizationAIModelConfigurationV2 | None:
    if row is None or not row.value:
        return None
    try:
        return OrganizationAIModelConfigurationV2.model_validate(row.value)
    except ValidationError as exc:
        logger.warning(
            "Invalid org AI model configuration v2 for organization "
            f"{organization_id}: {type(exc).__name__}. Falling back to legacy configuration."
        )
        return None


async def upsert_organization_ai_model_configuration_v2(
    organization_id: int,
    configuration: OrganizationAIModelConfigurationV2,
) -> OrganizationAIModelConfigurationV2:
    await db_client.upsert_configuration(
        organization_id,
        OrganizationConfigurationKey.MODEL_CONFIGURATION_V2.value,
        configuration.model_dump(mode="json", exclude_none=True),
        last_validated_at=datetime.now(UTC),
    )
    return configuration


async def migrate_workflow_model_configurations_to_v2(
    *,
    organization_id: int,
    fallback_user_config: EffectiveAIModelConfiguration,
) -> WorkflowAIModelConfigurationMigrationResult:
    workflows = await db_client.list_workflows_for_model_configuration_migration(
        organization_id
    )
    workflow_updates: list[tuple[int, dict]] = []
    definition_updates: list[tuple[int, dict]] = []
    migrated_workflow_ids: set[int] = set()

    for workflow in workflows:
        base_config = fallback_user_config

        workflow_configs, workflow_changed = (
            migrate_workflow_configuration_model_override_to_v2(
                workflow.workflow_configurations,
                base_config,
            )
        )
        if workflow_changed:
            workflow_updates.append((workflow.id, workflow_configs))
            migrated_workflow_ids.add(workflow.id)

        for definition in workflow.definitions:
            definition_configs, definition_changed = (
                migrate_workflow_configuration_model_override_to_v2(
                    definition.workflow_configurations,
                    base_config,
                )
            )
            if definition_changed:
                definition_updates.append((definition.id, definition_configs))
                migrated_workflow_ids.add(workflow.id)

    if workflow_updates or definition_updates:
        await db_client.bulk_update_workflow_model_configurations(
            organization_id=organization_id,
            workflow_updates=workflow_updates,
            definition_updates=definition_updates,
        )

    return WorkflowAIModelConfigurationMigrationResult(
        workflow_count=len(migrated_workflow_ids),
        definition_count=len(definition_updates),
        workflow_ids=sorted(migrated_workflow_ids),
    )


# [.mark] Marker written by the agent screen next to a per-service override
# that was chosen on purpose, as opposed to one inherited from the legacy
# format. The migration below leaves marked overrides alone.
#
# 🚨 Why this exists: this migration runs on EVERY save of the organization
# configuration, not once. Without the marker, a per-service override was
# converted into a frozen copy and deleted the next time anyone touched the
# client's configuration -- and from then on the agent inherited nothing.
# Silently, with no trace on any screen. We rely on inheriting from the client,
# so a per-service override has to survive the client being edited.
DELIBERATE_PER_SERVICE_OVERRIDE_KEY = "mark_per_service_override"


def migrate_workflow_configuration_model_override_to_v2(
    workflow_configurations: dict | None,
    base_config: EffectiveAIModelConfiguration,
) -> tuple[dict, bool]:
    if not isinstance(workflow_configurations, dict):
        return {}, False

    if workflow_configurations.get(DELIBERATE_PER_SERVICE_OVERRIDE_KEY) is True:
        return copy.deepcopy(workflow_configurations), False

    migrated = copy.deepcopy(workflow_configurations)
    model_overrides = migrated.get("model_overrides")
    existing_v2_override = migrated.get(WORKFLOW_MODEL_CONFIGURATION_V2_OVERRIDE_KEY)
    if not isinstance(model_overrides, dict):
        if "model_overrides" in migrated:
            migrated.pop("model_overrides", None)
            return migrated, True
        return migrated, False

    if not existing_v2_override:
        try:
            effective = resolve_effective_config(base_config, model_overrides)
        except ValidationError as exc:
            # [.mark] This migration runs AFTER the client's configuration has
            # already been written (routes/organization.py), and outside any
            # try. An override stored before the merge was validated would
            # therefore turn every save of that client's configuration into a
            # 500 — after the write, so the save would look broken while having
            # succeeded, on every attempt.
            #
            # ⛔ The override is left exactly as it is: migrating it is a
            # convenience, refusing to save the client's configuration is not.
            # Raised by the second review of 2026-09-11.
            logger.warning(
                f"Legacy model_overrides cannot be migrated because they no "
                f"longer validate: {type(exc).__name__}. Left untouched."
            )
            return copy.deepcopy(workflow_configurations), False
        v2_override = convert_legacy_ai_model_configuration_to_v2(effective)
        migrated[WORKFLOW_MODEL_CONFIGURATION_V2_OVERRIDE_KEY] = v2_override.model_dump(
            mode="json", exclude_none=True
        )
    migrated.pop("model_overrides", None)
    return migrated, True


def merge_ai_model_configuration_v2_secrets(
    incoming: OrganizationAIModelConfigurationV2,
    existing: OrganizationAIModelConfigurationV2 | None,
) -> OrganizationAIModelConfigurationV2:
    if existing is None:
        return incoming

    incoming_dict = incoming.model_dump(mode="json", exclude_none=True)
    existing_dict = existing.model_dump(mode="json", exclude_none=True)

    if incoming_dict.get("mode") == "dograh" and existing_dict.get("mode") == "dograh":
        incoming_dograh = incoming_dict.get("dograh") or {}
        existing_dograh = existing_dict.get("dograh") or {}
        incoming_key = incoming_dograh.get("api_key")
        existing_key = existing_dograh.get("api_key")
        if incoming_key and existing_key and contains_masked_key(incoming_key):
            incoming_dograh["api_key"] = resolve_masked_api_keys(
                incoming_key,
                existing_key,
            )

    if incoming_dict.get("mode") == "byok" and existing_dict.get("mode") == "byok":
        _merge_byok_secret_fields(incoming_dict.get("byok"), existing_dict.get("byok"))

    return OrganizationAIModelConfigurationV2.model_validate(incoming_dict)


def check_for_masked_keys_in_ai_model_configuration_v2(
    configuration: OrganizationAIModelConfigurationV2,
) -> None:
    data = configuration.model_dump(mode="json", exclude_none=True)
    _raise_if_masked_secret(data)


def mask_ai_model_configuration_v2(
    configuration: OrganizationAIModelConfigurationV2 | None,
) -> dict | None:
    if configuration is None:
        return None
    data = configuration.model_dump(mode="json", exclude_none=True)
    _mask_secret_fields(data)
    return data


def convert_legacy_ai_model_configuration_to_v2(
    configuration: EffectiveAIModelConfiguration,
) -> OrganizationAIModelConfigurationV2:
    dograh_key = _first_dograh_api_key(configuration)
    if dograh_key:
        return _convert_any_dograh_legacy_configuration(configuration, dograh_key)

    if configuration.is_realtime:
        if configuration.realtime is None or configuration.llm is None:
            raise ValueError("Realtime legacy configuration is incomplete")
        return OrganizationAIModelConfigurationV2(
            mode="byok",
            byok=BYOKAIModelConfiguration(
                mode="realtime",
                realtime=BYOKRealtimeAIModelConfiguration(
                    realtime=configuration.realtime,
                    llm=configuration.llm,
                    embeddings=configuration.embeddings,
                ),
            ),
        )

    if (
        configuration.llm is None
        or configuration.tts is None
        or configuration.stt is None
    ):
        raise ValueError("Pipeline legacy configuration is incomplete")
    return OrganizationAIModelConfigurationV2(
        mode="byok",
        byok=BYOKAIModelConfiguration(
            mode="pipeline",
            pipeline=BYOKPipelineAIModelConfiguration(
                llm=configuration.llm,
                tts=configuration.tts,
                stt=configuration.stt,
                embeddings=configuration.embeddings,
            ),
        ),
    )


def dograh_embeddings_base_url() -> str:
    # AsyncOpenAI appends "/embeddings"; MPS exposes that under /api/v1/llm.
    return f"{MPS_API_URL}/api/v1/llm"


def apply_managed_embeddings_base_url(
    *,
    provider: str | None,
    base_url: str | None,
) -> str | None:
    if provider == ServiceProviders.DOGRAH.value or provider == ServiceProviders.DOGRAH:
        return dograh_embeddings_base_url()
    return base_url


def _merge_byok_secret_fields(incoming_byok: dict | None, existing_byok: dict | None):
    """[.mark] Partie 3, lot 13 (SE-24, M-2) : l'organisation garde DEUX configurations, la chaîne (``pipeline``) et le temps réel
    (``realtime``) ; ``mode`` dit laquelle est active. Pour chacune : si l'enregistrement la porte et qu'elle existe déjà, ses clés
    masquées retrouvent les vraies ; si l'enregistrement ne la porte pas, l'ancienne est GARDÉE telle quelle (basculer ou régler
    l'une ne fait jamais perdre la voix ni la transcription de l'autre)."""
    if not isinstance(incoming_byok, dict) or not isinstance(existing_byok, dict):
        return
    for bloc, section_names in BLOCS_BYOK.items():
        existant = existing_byok.get(bloc)
        if not isinstance(existant, dict):
            continue
        entrant = incoming_byok.get(bloc)
        if entrant is None:
            incoming_byok[bloc] = copy.deepcopy(existant)
            continue
        if not isinstance(entrant, dict):
            continue
        for section_name in section_names:
            incoming_section = entrant.get(section_name)
            existing_section = existant.get(section_name)
            if isinstance(incoming_section, dict) and isinstance(existing_section, dict):
                _merge_service_secret_fields(incoming_section, existing_section)


# Les deux configurations que garde l'organisation, et leurs briques.
BLOCS_BYOK: dict[str, tuple[str, ...]] = {
    "pipeline": ("llm", "tts", "stt", "embeddings"),
    "realtime": ("realtime", "llm", "embeddings"),
}


def configurations_inactives_modifiees(
    nouvelle: OrganizationAIModelConfigurationV2,
    ancienne: OrganizationAIModelConfigurationV2 | None,
) -> list[EffectiveAIModelConfiguration]:
    """La configuration NON active que cet enregistrement a changé (ou posé), compilée pour être testée chez le fournisseur : on ne
    teste que ce qui change, jamais une configuration au repos à chaque enregistrement."""
    if nouvelle.mode != "byok" or nouvelle.byok is None:
        return []
    sortie = []
    for bloc in BLOCS_BYOK:
        if bloc == nouvelle.byok.mode:
            continue
        contenu = getattr(nouvelle.byok, bloc)
        if contenu is None:
            continue
        avant = getattr(ancienne.byok, bloc) if ancienne is not None and ancienne.byok is not None else None
        if avant is not None and avant.model_dump(mode="json") == contenu.model_dump(mode="json"):
            continue
        sortie.append(
            compile_ai_model_configuration_v2(
                OrganizationAIModelConfigurationV2(
                    mode="byok", byok=BYOKAIModelConfiguration(mode=bloc, **{bloc: contenu})
                )
            )
        )
    return sortie


def basculer_le_mode(
    configuration: OrganizationAIModelConfigurationV2, mode: Literal["pipeline", "realtime"]
) -> OrganizationAIModelConfigurationV2:
    """Rend ``mode`` actif SANS toucher à aucune des deux configurations. ``ValueError`` quand la configuration visée n'est pas réglée."""
    if configuration.mode != "byok" or configuration.byok is None:
        raise ValueError("Only an organization on its own keys keeps two configurations.")
    if getattr(configuration.byok, mode) is None:
        raise ValueError(f"The {'realtime' if mode == 'realtime' else 'chain'} configuration is not set yet.")
    donnees = configuration.model_dump(mode="json", exclude_none=True)
    donnees["byok"]["mode"] = mode
    return OrganizationAIModelConfigurationV2.model_validate(donnees)


def _merge_service_secret_fields(incoming: dict, existing: dict):
    if (
        incoming.get("provider") is not None
        and existing.get("provider") is not None
        and incoming.get("provider") != existing.get("provider")
    ):
        return
    for secret_field in SERVICE_SECRET_FIELDS:
        if secret_field not in existing:
            continue
        incoming_secret = incoming.get(secret_field)
        existing_secret = existing[secret_field]
        if incoming_secret is None:
            incoming[secret_field] = existing_secret
        elif contains_masked_key(incoming_secret):
            incoming[secret_field] = resolve_masked_api_keys(
                incoming_secret,
                existing_secret,
            )


def _raise_if_masked_secret(value):
    if isinstance(value, dict):
        for key, nested in value.items():
            if key in SERVICE_SECRET_FIELDS and contains_masked_key(nested):
                raise ValueError(
                    f"The {key} appears to be masked. Please provide the actual "
                    "value, not the masked value."
                )
            _raise_if_masked_secret(nested)
    elif isinstance(value, list):
        for item in value:
            _raise_if_masked_secret(item)


def _mask_secret_fields(value):
    if isinstance(value, dict):
        for key, nested in list(value.items()):
            if key in SERVICE_SECRET_FIELDS and nested:
                value[key] = _mask_secret_value(nested)
            else:
                _mask_secret_fields(nested)
    elif isinstance(value, list):
        for item in value:
            _mask_secret_fields(item)


def _mask_secret_value(value):
    if isinstance(value, list):
        return [mask_key(item) for item in value]
    return mask_key(value)


def _convert_any_dograh_legacy_configuration(
    configuration: EffectiveAIModelConfiguration,
    dograh_key: str,
) -> OrganizationAIModelConfigurationV2:
    speed = getattr(configuration.tts, "speed", 1.0)
    try:
        speed = float(speed)
    except (TypeError, ValueError):
        speed = 1.0
    if not DOGRAH_SPEED_MIN <= speed <= DOGRAH_SPEED_MAX:
        speed = 1.0
    return OrganizationAIModelConfigurationV2(
        mode="dograh",
        dograh=DograhManagedAIModelConfiguration(
            api_key=dograh_key,
            voice=getattr(configuration.tts, "voice", DOGRAH_DEFAULT_VOICE)
            or DOGRAH_DEFAULT_VOICE,
            speed=speed,
            language=getattr(configuration.stt, "language", DOGRAH_DEFAULT_LANGUAGE)
            or DOGRAH_DEFAULT_LANGUAGE,
        ),
    )


def _first_dograh_api_key(configuration: EffectiveAIModelConfiguration) -> str | None:
    for service in (
        configuration.llm,
        configuration.tts,
        configuration.stt,
        configuration.embeddings,
        configuration.realtime,
    ):
        if service is None or _provider(service) != ServiceProviders.DOGRAH:
            continue
        try:
            return _single_api_key(service)
        except ValueError:
            continue
    return None


def _provider(service):
    return getattr(service, "provider", None)


def _single_api_key(service) -> str:
    if hasattr(service, "get_all_api_keys"):
        keys = service.get_all_api_keys()
        if len(keys) != 1:
            raise ValueError("Expected exactly one API key")
        return keys[0]
    key = getattr(service, "api_key", None)
    if not key:
        raise ValueError("Expected an API key")
    return key
