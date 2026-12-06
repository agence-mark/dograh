from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from typing import TYPE_CHECKING
from urllib.parse import urlencode, urlparse, urlunparse

import aiohttp
from api.constants import MPS_API_URL
from api.errors.failure import (
    ErrorSource,
    annotate_failure_metadata,
    classify_exception,
    log_failure,
)
from api.schemas.workflow_configurations import (
    DEFAULT_TTS_MARKDOWN_FILTER_ENABLED,
    DEFAULT_TTS_PUSH_SILENCE_AFTER_STOP,
    DEFAULT_TTS_SILENCE_TIME_S,
    DEFAULT_TTS_TEXT_AGGREGATION_MODE,
)
from api.services.configuration.options import (
    DEEPGRAM_FLUX_MODELS,
    DEEPGRAM_KEYTERM_MODELS,
    GOOGLE_VERTEX_DEFAULT_LOCATION,
)
# [.mark] Lot GT (builder partie 3) : la voix Gradium.
from api.services.pipecat.gradium_voix import (
    MarkGradiumTTSService,
    reglages_gradium_voix,
)
from api.services.configuration.registry import (
    DEEPGRAM_FLUX_FIELDS,
    DEEPGRAM_STT_FIELDS,
    MISTRAL_SAMPLING_FIELDS,
    OPENAI_SAMPLING_FIELDS,
    ServiceProviders,
    SonioxSTTConfiguration,
    adresse_soniox,
    adresse_soniox_voix,
)
from api.services.configuration.plafond_lexique import plafond_du_lexique
from api.services.pipecat.borne_du_tour import CerveauBorneMixin, service_borne
from api.services.pipecat.ordre_outil_puis_parole import ordre_outil_puis_parole
from api.services.pipecat.soniox_cle_en_entete import (
    MarkSonioxSTTService,
    MarkSonioxTTSService,
)
from api.services.pipecat.appels_de_fonction_voix import (
    PhraseQuiNEstQuUnAppel,
    retirer_appels_de_fonction,
)
from api.services.pipecat.conversion_nombres import langue_agent_francaise
from api.services.pipecat.decoupage_francais import decoupage_francais_si_agent_francais
from api.services.pipecat.deepgram_endpoints import DEEPGRAM_EU_STT_BASE_URL
from api.services.pipecat.gemini_json_schema_adapter import (
    DograhGeminiJSONSchemaAdapter,
)
from api.services.lexique.ecoute import regles_de_prononciation
from api.services.panne.delai_modele import DelaiModeleMixin
from api.services.pipecat.replique_inachevee import ReflexionDeRelanceMixin
from api.services.pipecat.main_passee import MainPasseeMixin
from api.services.pipecat.texte_du_cerveau import TexteDuCerveauMixin, couvrir_le_cerveau
from api.services.pipecat.reponse_avalee import RepriseSansFluxMixin
from api.services.pipecat.responses_llm import MarkOpenAIResponsesLLMService
from api.services.pipecat.trace_modele import TraceModeleMixin
from api.services.pipecat.minimax_tts import (
    MiniMaxCachingTTSService,
    MiniMaxOwnedSessionTTSService,
)
from api.services.pipecat.mistral_adapter_mark import MarkMistralLLMAdapter
from api.services.pipecat.mistral_tts import (
    MistralRegionalTTSService,
    point_entree_mistral,
    resolve_mistral_endpoint,
)
from api.services.pipecat.balises_expression import (
    BALISES_PAR_DEFAUT,
    balises_permises,
    retirer_balises_pour_la_voix,
)
from api.services.pipecat.courriels_pour_la_voix import courriels_en_mots
from api.services.pipecat.nombres_pour_la_voix import nombres_en_mots
from api.services.pipecat.tts_cache.runtime import get_speech_cache
from api.utils.url_security import validate_user_configured_service_url
from fastapi import HTTPException
from loguru import logger

from pipecat.adapters.services.open_ai_adapter import OpenAILLMInvocationParams
from pipecat.services.assemblyai.stt import AssemblyAISTTService, AssemblyAISTTSettings
from pipecat.services.aws.llm import AWSBedrockLLMService, AWSBedrockLLMSettings
from pipecat.services.azure.llm import AzureLLMService, AzureLLMSettings
from pipecat.services.azure.stt import AzureSTTService, AzureSTTSettings
from pipecat.services.azure.tts import AzureTTSService, AzureTTSSettings
from pipecat.services.cartesia.stt import CartesiaSTTService, CartesiaSTTSettings
from pipecat.services.cartesia.tts import (
    CartesiaTTSService,
    CartesiaTTSSettings,
    GenerationConfig,
)
from pipecat.services.cartesia.turns.stt import CartesiaTurnsSTTService
from pipecat.services.deepgram.flux.stt import (
    DeepgramFluxSTTService,
    DeepgramFluxSTTSettings,
)
from pipecat.services.deepgram.stt import DeepgramSTTService, DeepgramSTTSettings
from pipecat.services.deepgram.tts import DeepgramTTSService, DeepgramTTSSettings
from pipecat.services.dograh.flux.stt import DograhFluxSTTService
from pipecat.services.dograh.llm import DograhLLMService
from pipecat.services.dograh.stt import DograhSTTService, DograhSTTSettings
from pipecat.services.dograh.tts import DograhTTSService, DograhTTSSettings
from pipecat.services.elevenlabs.stt import (
    CommitStrategy,
    ElevenLabsRealtimeSTTService,
    ElevenLabsRealtimeSTTSettings,
)
from pipecat.services.elevenlabs.tts import ElevenLabsTTSService, ElevenLabsTTSSettings
from pipecat.services.gladia.stt import GladiaSTTService, GladiaSTTSettings
from pipecat.services.google.llm import GoogleLLMService, GoogleLLMSettings
from pipecat.services.google.stt import GoogleSTTService, GoogleSTTSettings
from pipecat.services.google.tts import GoogleTTSService, GoogleTTSSettings
from pipecat.services.google.vertex.llm import (
    GoogleVertexLLMService,
    GoogleVertexLLMSettings,
)
from pipecat.services.groq.llm import GroqLLMService, GroqLLMSettings
from pipecat.services.huggingface.llm import (
    HuggingFaceLLMService,
    HuggingFaceLLMSettings,
)
from pipecat.services.huggingface.stt import (
    HuggingFaceSTTService,
    HuggingFaceSTTSettings,
)
from pipecat.services.inworld.tts import InworldTTSService, InworldTTSSettings
from pipecat.services.minimax.llm import MiniMaxLLMService
from pipecat.services.minimax.tts import MiniMaxTTSSettings
from pipecat.services.mistral.llm import MistralLLMService, MistralLLMSettings
from pipecat.services.mistral.tts import MistralTTSSettings
from pipecat.services.openai._constants import OPENAI_SAMPLE_RATE
from pipecat.services.openai.base_llm import OpenAILLMSettings
from pipecat.services.openai.llm import OpenAILLMService
from pipecat.services.openai.responses.llm import (
    OpenAIResponsesLLMSettings,
    OpenAIResponsesReasoningConfig,
)
from pipecat.services.openai.stt import (
    OpenAISTTService,
    OpenAISTTSettings,
)
from pipecat.services.openai.tts import OpenAITTSService, OpenAITTSSettings
from pipecat.services.openrouter.llm import OpenRouterLLMService, OpenRouterLLMSettings
from pipecat.services.rime.tts import RimeTTSService, RimeTTSSettings
from pipecat.services.sarvam.llm import SarvamLLMService, SarvamLLMSettings
from pipecat.services.sarvam.stt import SarvamSTTService, SarvamSTTSettings
from pipecat.services.sarvam.tts import SarvamTTSService, SarvamTTSSettings
from pipecat.services.smallest.stt import SmallestSTTService, SmallestSTTSettings
from pipecat.services.smallest.tts import SmallestTTSService, SmallestTTSSettings
from pipecat.services.speaches.llm import SpeachesLLMService, SpeachesLLMSettings
from pipecat.services.speaches.stt import SpeachesSTTService, SpeachesSTTSettings
from pipecat.services.speaches.tts import SpeachesTTSService, SpeachesTTSSettings
from pipecat.services.soniox.stt import (
    SonioxContextGeneralItem,
    SonioxContextObject,
    SonioxSTTSettings,
)
from pipecat.services.soniox.tts import SonioxTTSSettings
from pipecat.services.speechmatics.stt import (
    SpeechmaticsSTTService,
    SpeechmaticsSTTSettings,
)
from pipecat.services.tts_service import TextAggregationMode
from pipecat.services.xai.tts import XAITTSService, XAIWebsocketTTSSettings
from pipecat.transcriptions.language import Language
from pipecat.utils.text.markdown_text_filter import MarkdownTextFilter
from pipecat.utils.text.transforms.replacements import replace_text
from pipecat.utils.text.xml_function_tag_filter import XMLFunctionTagFilter

if TYPE_CHECKING:
    from api.schemas.ai_model_configuration import EffectiveAIModelConfiguration
    from api.services.pipecat.audio_config import AudioConfig


# [.mark] Lot 0 bis (D17) : la case « saisie libre » de la configuration du
# service qu'on construit, lue par `_validate_runtime_service_url` (une
# vingtaine d'appels, dont la plupart n'ont que l'adresse sous la main).
# 🔑 Posee UNE fois par la porte du produit (`_report_service_factory_failures`
# pour la transcription, la voix et le temps reel ; `create_llm_service` pour le
# cerveau), jamais recopiee a chaque appel. Remise a sa valeur a la sortie : un
# service construit « libre » ne laisse pas la porte ouverte au suivant.
_ADRESSE_LIBRE: ContextVar[bool] = ContextVar("mark_adresse_libre", default=False)


@contextmanager
def _adresse_libre_de(config):
    jeton = _ADRESSE_LIBRE.set(bool(getattr(config, "adresse_libre", False)))
    try:
        yield
    finally:
        _ADRESSE_LIBRE.reset(jeton)


def _report_service_factory_failures(
    source: ErrorSource,
    *,
    config_section: str | None = None,
    provider_argument: int | None = None,
):
    """Classify constructor failures and tag successful services for ErrorFrames."""

    def decorator(factory):
        @wraps(factory)
        def wrapped(*args, **kwargs):
            provider = None
            if config_section:
                user_config = args[0] if args else kwargs.get("user_config")
                config = getattr(user_config, config_section, None)
                provider = getattr(config, "provider", None)
            elif provider_argument is not None:
                if len(args) > provider_argument:
                    provider = args[provider_argument]
                else:
                    provider = kwargs.get("provider")

            provider_value = getattr(provider, "value", provider)
            error_owner = (
                "operator" if str(provider_value).lower() == "dograh" else "user"
            )
            try:
                if config_section:
                    with _adresse_libre_de(config):
                        service = factory(*args, **kwargs)
                else:
                    service = factory(*args, **kwargs)
            except Exception as exc:
                log_failure(
                    classify_exception(
                        exc,
                        source=source,
                        provider=provider,
                        error_owner=error_owner,
                    )
                )
                raise

            return annotate_failure_metadata(
                service,
                source=source,
                provider=provider,
                error_owner=error_owner,
            )

        return wrapped

    return decorator


# The only Flux model that reads language hints; anywhere else the connector
# logs a warning and drops them.
DEEPGRAM_FLUX_MULTILINGUAL_MODEL = "flux-general-multi"

DEEPGRAM_FLUX_LANGUAGE_HINTS = {
    "de": Language.DE,
    "en": Language.EN,
    "es": Language.ES,
    "fr": Language.FR,
    "hi": Language.HI,
    "it": Language.IT,
    "ja": Language.JA,
    "nl": Language.NL,
    "pt": Language.PT,
    "ru": Language.RU,
}


# [.mark] The settings Soniox only reads when it decides the end of the turn
# itself. ⛔ DERIVED from the declaration, never written a second time: the
# screen hides exactly the fields that carry `visible_when`, so the factory
# drops exactly those (E8). A list typed here could miss a fourth one, hidden
# on screen and still sent (family ② of 18-ajout-fournisseur.md, relecture du
# 29/09).
SONIOX_FIN_DE_TOUR_FIELDS = tuple(
    nom
    for nom, champ in SonioxSTTConfiguration.model_fields.items()
    if (champ.json_schema_extra or {}).get("visible_when") == {"endpoint_detection": True}
)


def contexte_soniox(termes: list[str] | None, description: str | None) -> SonioxContextObject:
    """[.mark] The context Soniox receives: the domain description, then the terms.

    The description goes in ``general`` under the key ``domain``, the form
    Soniox documents for « what the audio is about »
    (https://soniox.com/docs/stt/concepts/context). 🔑 The probe of the ceiling
    sends exactly this object, so what was measured is what a call sends.
    """
    return SonioxContextObject(
        general=[SonioxContextGeneralItem(key="domain", value=description)] if description else None,
        terms=list(termes) if termes else None,
    )


def _reglages_soniox(stt_config) -> dict:
    """[.mark] What Soniox is sent, read ONCE for the factory and the stamp.

    ⛔ Unset fields are left out: the connector then writes ``null`` and Soniox
    applies its own default, which is what an untouched screen means.
    ⛔ The three end-of-turn settings are dropped when Soniox does not decide
    the end of the turn: the screen hides them on that rule, so sending them
    would send values nobody can see (E8).
    """
    decide = bool(getattr(stt_config, "endpoint_detection", True))
    langue = getattr(stt_config, "language", None) or "multi"
    reglages = {
        "base_url": adresse_soniox(getattr(stt_config, "base_url", None)),
        "endpoint_detection": decide,
        "language_hints": [] if langue == "multi" else [langue],
    }
    champs = [
        "language_hints_strict",
        "enable_language_identification",
        "enable_speaker_diarization",
    ]
    if decide:
        champs += list(SONIOX_FIN_DE_TOUR_FIELDS)
    for champ in champs:
        valeur = getattr(stt_config, champ, None)
        if valeur is not None:
            reglages[champ] = valeur
    return reglages


# [.mark] Chantier voix-soniox, lot 3 : le format audio que la voix Soniox demande.
# Pose par la fabrique, jamais un reglage de l'ecran (comme pour ElevenLabs).
SONIOX_TTS_FORMAT_AUDIO = "pcm_s16le"


def _reglages_soniox_voix(tts_config) -> dict:
    """[.mark] What the Soniox VOICE is sent, read ONCE for the factory and (lot 4)
    the stamp -- the same rule as ``_reglages_soniox`` for the transcription.

    ⛔ Unset fields are left out: Pipecat then leaves them out of the stream's
    configuration message and Soniox applies its own default, which is what an
    untouched screen means (``speed``, ``reduce_silence``).
    ⛔ An emptied voice falls back to the product's default voice, never to the
    connector's own (Bryce, an English voice): a French agent must not start
    speaking with it. Same for the model and the language.
    """
    from api.services.configuration.options import (
        SONIOX_TTS_MODELS,
        SONIOX_TTS_VOIX_PAR_DEFAUT,
    )

    reglages = {
        "base_url": adresse_soniox_voix(getattr(tts_config, "base_url", None)),
        "model": (getattr(tts_config, "model", None) or "").strip() or SONIOX_TTS_MODELS[0],
        "voice": (getattr(tts_config, "voice", None) or "").strip() or SONIOX_TTS_VOIX_PAR_DEFAUT,
        "language": (getattr(tts_config, "language", None) or "").strip() or "fr",
    }
    for champ in ("speed", "reduce_silence"):
        valeur = getattr(tts_config, champ, None)
        if valeur is not None:
            reglages[champ] = valeur
    return reglages


# [.mark] Voix-soniox, lot 7 bis (D6 du plan conversation) : les valeurs d'AUJOURD'HUI des deux reglages
# ElevenLabs qui etaient ecrits en dur dans la requete. Un champ vide a l'ecran = ces valeurs, donc un agent qui
# n'a rien regle envoie exactement ce qu'il envoyait.
ELEVENLABS_STABILITE_PAR_DEFAUT = 0.8
ELEVENLABS_SIMILARITE_PAR_DEFAUT = 0.75


def _reglages_elevenlabs_voix(tts_config) -> dict:
    """[.mark] The ElevenLabs voice CHARACTER sent with every stream, read ONCE for the factory and the stamp.

    ``stability`` and ``similarity_boost`` always go (empty = today's 0.8 / 0.75, written here and nowhere
    else); ``style`` and ``use_speaker_boost`` only when set: left out, Pipecat leaves them out of the request,
    exactly as before this lot.
    """
    stabilite = getattr(tts_config, "stability", None)
    similarite = getattr(tts_config, "similarity_boost", None)
    reglages = {
        "stability": ELEVENLABS_STABILITE_PAR_DEFAUT if stabilite is None else stabilite,
        "similarity_boost": ELEVENLABS_SIMILARITE_PAR_DEFAUT if similarite is None else similarite,
    }
    for champ in ("style", "use_speaker_boost"):
        valeur = getattr(tts_config, champ, None)
        if valeur is not None:
            reglages[champ] = valeur
    return reglages


def _estampille_voix_elevenlabs(tts_config) -> dict:
    """[.mark] Lot 7 bis : the voice character on the call record, ONLY when the agent set one.

    An agent that set none is stamped exactly as before (same keys), so no existing record changes shape.
    """
    if all(getattr(tts_config, champ, None) is None for champ in ("stability", "similarity_boost", "style", "use_speaker_boost")):
        return {}
    return _reglages_elevenlabs_voix(tts_config)


def run_configs_avec_le_mode_de_la_voix(tts_config, run_configs: dict | None) -> dict | None:
    """[.mark] Lot 3 (D3) : the voice's own « how the text is sent » setting.

    The agent already has one (``tts_text_aggregation_mode``, every provider,
    default sentence by sentence). The Soniox voice screen has the same choice,
    so the two meet here, ONCE, before the text filters are built: they depend on
    the mode (a function call written in a sentence, the numbers in words, only
    make sense sentence by sentence).

    🔑 The agent's setting wins when it asked for something other than the
    default (the most specific, and what existed before); otherwise the voice's.
    Any other provider: the dict is returned UNCHANGED (same object).
    """
    if getattr(tts_config, "provider", None) != ServiceProviders.SONIOX.value:
        return run_configs
    mode_voix = getattr(tts_config, "text_aggregation_mode", None)
    if not mode_voix:
        return run_configs
    configs = run_configs or {}
    mode_agent = configs.get("tts_text_aggregation_mode")
    if mode_agent and str(mode_agent) != DEFAULT_TTS_TEXT_AGGREGATION_MODE:
        return run_configs
    if (mode_agent or DEFAULT_TTS_TEXT_AGGREGATION_MODE) == mode_voix:
        return run_configs
    return {**configs, "tts_text_aggregation_mode": mode_voix}


def mode_d_envoi_du_texte(tts_config, run_configs: dict | None) -> str:
    """[.mark] Lot 4/5 bis (D-10) : THE mode the text is sent to the voice in, resolved.

    🔑 The one function every reader of the mode goes through -- the text filters
    and transforms (``create_tts_service``), the name and title filter, the
    balises guard, the stamp of the call. A reader that looked only at the agent's
    setting would believe in sentence by sentence under a Soniox voice set to
    word by word on the voice screen (the defect found by the review of B).
    No voice, or another provider: the agent's own setting, as before.
    """
    configs = run_configs_avec_le_mode_de_la_voix(tts_config, run_configs) or {}
    return str(
        configs.get("tts_text_aggregation_mode") or DEFAULT_TTS_TEXT_AGGREGATION_MODE
    )


# Le nom d'origine (lot 3), gardé : les tests du lot 3 et le commentaire de la fabrique le citent.
_run_configs_avec_le_mode_de_la_voix = run_configs_avec_le_mode_de_la_voix

# [.mark] Lot 5 bis (D11) : la cle du reglage « balises d'expression permises » (liste, agent).
CLE_BALISES_PERMISES = "tts_balises_permises"


def run_configs_pour_la_voix(tts_config, run_configs: dict | None) -> dict | None:
    """[.mark] The agent's settings as the VOICE reads them, resolved ONCE for the factory.

    · the mode the text is sent in (``run_configs_avec_le_mode_de_la_voix``, D-10) ;
    · lot 5 bis (D11) : a Soniox voice reads brackets aloud when it does not know them, so it
      carries the guard by itself -- the agent that set nothing gets the default list
      (``BALISES_PAR_DEFAUT``). An agent that SET a list (empty = off, every bracket removed)
      keeps it. Another provider: untouched, the guard exists only if the agent turned it on.
    """
    configs = run_configs_avec_le_mode_de_la_voix(tts_config, run_configs)
    if getattr(tts_config, "provider", None) != ServiceProviders.SONIOX.value:
        return configs
    if (configs or {}).get(CLE_BALISES_PERMISES) is not None:
        return configs
    return {**(configs or {}), CLE_BALISES_PERMISES: list(BALISES_PAR_DEFAUT)}


def _reglages_classiques(stt_config) -> dict:
    """The classic Deepgram settings, minus the ones this MODEL replaced.

    ⛔ The model gate is not only a screen decision. `keywords` is hidden from
    the screen on nova-3, where Deepgram replaced it with keyterm prompting —
    but a client who was pinned to an older model, filled it in, then moved to
    nova-3 would keep sending it on every call. At best it is ignored; a 400
    would break every call.

    🔑 An EXCLUSION, and the SAME list the screen hides on. A white list of the
    models that accept it would drop the setting for every older model nobody
    thought to enumerate (`nova-2-finance`…), and screen and request would stop
    describing each other. Both points raised by the reviews of 2026-09-11.
    """
    reglages = collect_declared_settings(stt_config, DEEPGRAM_STT_FIELDS)
    if "keywords" in reglages and _le_modele_utilise_le_keyterm(
        getattr(stt_config, "model", None)
    ):
        del reglages["keywords"]
    return reglages


def _le_modele_utilise_le_keyterm(modele: str | None) -> bool:
    """True when Deepgram replaced `keywords` by keyterm prompting on it.

    🔑 By PREFIX, and on the SAME list the screen hides on. Two points, both
    raised on 2026-09-11: enumerating the three known nova-3 names would leave
    a future `nova-3-phonecall` out (the hole the exclusion closes on the
    nova-2 side), and using a different rule here than on screen would show a
    field whose value never goes out — worse than sending one that is ignored.

    ⛔ An unknown model is NOT filtered: we send what the client asked for
    rather than drop it in silence on a model we know nothing about.
    """
    if not modele:
        return False
    return any(modele.startswith(prefixe) for prefixe in DEEPGRAM_KEYTERM_MODELS)


def _reglages_flux(stt_config) -> dict:
    """The Flux settings, minus the ones this MODEL ignores.

    ⛔ `language_hints` is only read by the multilingual model: on
    `flux-general-en` the connector logs a warning and drops them. Keeping them
    here would make the stamp claim a run carried hints it never received --
    the same defect as `keywords`, on the neighbouring field. Raised by the
    third review of 2026-09-11.
    """
    reglages = collect_declared_settings(stt_config, DEEPGRAM_FLUX_FIELDS)
    if getattr(stt_config, "model", None) != DEEPGRAM_FLUX_MULTILINGUAL_MODEL:
        reglages.pop("language_hints", None)
    return reglages


def _resolve_deepgram_flux_language_hint(language: str | None) -> Language | None:
    """Resolve a supported BCP-47 language or locale to its Flux base language."""
    base_language = (language or "").split("-", 1)[0].lower()
    return DEEPGRAM_FLUX_LANGUAGE_HINTS.get(base_language)


def dograh_stt_uses_flux_language(language: str | None) -> bool:
    if not language or language.lower() == "multi":
        return True
    return _resolve_deepgram_flux_language_hint(language) is not None


def _resolve_elevenlabs_stt_language(
    language_code: str | None,
) -> Language | str | None:
    if not language_code or language_code == "auto":
        return None
    try:
        return Language(language_code)
    except ValueError:
        return language_code


def _elevenlabs_websocket_url(base_url: str) -> str:
    """Normalize an ElevenLabs API base URL for WebSocket clients."""
    base_url = base_url.strip()
    parsed = urlparse(base_url)
    if not parsed.netloc:
        return base_url.rstrip("/")

    websocket_scheme = {
        "http": "ws",
        "https": "wss",
    }.get(parsed.scheme, parsed.scheme)
    return urlunparse(
        parsed._replace(
            scheme=websocket_scheme,
            path=parsed.path.rstrip("/"),
        )
    )


def _elevenlabs_realtime_stt_host(base_url: str) -> str:
    """Return the host/path prefix Pipecat's ElevenLabs realtime STT expects.

    Pipecat's realtime STT service builds
    ``wss://{host}/v1/speech-to-text/realtime`` internally, so remove the scheme
    from the same normalized WebSocket URL used by ElevenLabs TTS. Preserve
    netloc (including optional ports) and any path prefix used by BYOK proxies.
    """
    websocket_url = _elevenlabs_websocket_url(base_url)
    parsed = urlparse(websocket_url)
    if parsed.netloc:
        path = parsed.path
        return f"{parsed.netloc}{path}" if path else parsed.netloc
    return websocket_url


def stt_uses_external_turns(user_config) -> bool:
    if user_config.stt.provider == ServiceProviders.DEEPGRAM.value:
        return user_config.stt.model in DEEPGRAM_FLUX_MODELS
    if user_config.stt.provider == ServiceProviders.DOGRAH.value:
        return dograh_stt_uses_flux_language(getattr(user_config.stt, "language", None))
    if user_config.stt.provider == ServiceProviders.CARTESIA.value:
        return user_config.stt.model == "ink-2"
    if user_config.stt.provider == ServiceProviders.SONIOX.value:
        # [.mark] Soniox decides the end of the turn unless switched off (D3).
        return bool(getattr(user_config.stt, "endpoint_detection", True))
    return False


class DograhMistralLLMService(CerveauBorneMixin, TraceModeleMixin, TexteDuCerveauMixin, RepriseSansFluxMixin, DelaiModeleMixin, MistralLLMService):
    """Send Mistral's ``random_seed`` in a way OpenAI's client will carry.

    ⛔ Why this class exists rather than a fix upstream: the seed never left
    the machine. Mistral reads ``random_seed`` and upstream names it correctly,
    but the call goes out through OpenAI's client library, which raises
    TypeError on any keyword outside its own signature -- before any network
    call. The resulting error is NOT fatal, so nothing surfaced: the agent
    stayed up and answered nothing at all (measured 2026-09-11, runs 112-115,
    zero tokens).

    ``extra_body`` is the SDK's own channel for provider-specific fields: it is
    passed through into the request body untouched. Mistral accepts
    ``random_seed`` there and refuses OpenAI's ``seed`` outright (HTTP 422,
    ``extra_forbidden``, verified 2026-09-11), so the name has to stay theirs.

    ⚠️ Second defect fixed in the same place: upstream only sent the parameter
    when it was truthy, so a seed of 0 was dropped in silence while the screen
    accepted it (``ge=0``). A bench pinned to seed 0 would have drawn afresh
    every time with nothing to say so.

    🔑 This is a stopgap over a genuine upstream defect, not a divergence we
    want: the fix is going upstream (Evan, 2026-09-11). Drop this class once it
    lands there -- the test that covers it goes through the factory, so it will
    keep passing either way.

    [.mark] SA-18 (C8) : ``RepriseSansFluxMixin`` comme le cerveau compatible OpenAI : sans lui, la vérité des actions (« commande enregistrée » dit sans
    outil, date ou heure sans source) et la relance d'un flux vide ne s'appliquaient pas à un agent dont le cerveau est Mistral.

    [.mark] ``adapter_class`` : un résultat d'outil final n'est plus suivi d'un ``assistant`` « » à ``prefix``
    (défaut C1, voir ``mistral_adapter_mark``).
    """

    adapter_class = MarkMistralLLMAdapter

    def __init__(self, *, prompt_cache_key: str | None = None, **kwargs):
        # [.mark] Empty means no key at all, never an empty one in the request.
        self._prompt_cache_key = prompt_cache_key or None
        super().__init__(**kwargs)
        # [.mark] L7 (PN2): the answer's delay, set by the outage fallback; unset, unchanged.
        self._mark_enregistrer_evenements()

    def build_chat_completion_params(
        self, params_from_context: OpenAILLMInvocationParams
    ) -> dict:
        params = super().build_chat_completion_params(params_from_context)
        # Move whatever upstream put at the top level, where the SDK refuses
        # it. Taking the value rather than re-deriving it keeps a seed that
        # came in through ``extra`` instead of dropping it.
        graine = params.pop("random_seed", None)
        if graine is None and isinstance(self._settings.seed, int):
            # Upstream skips a seed of 0 -- falsy, though the schema allows it.
            graine = self._settings.seed
        if graine is not None:
            params["extra_body"] = {
                **(params.get("extra_body") or {}),
                "random_seed": graine,
            }
        # [.mark] Mistral serves the start of a request from its cache ONLY when
        # the request names a cache key: without one, 0 input tokens came from
        # the cache, with one 2,560 of 2,624 and 160 ms less to the first token
        # (measured 2026-09-15). Same channel as the seed, same reason: the
        # client library refuses keywords it does not know. Absent key, request
        # unchanged -- that is every provider but Mistral, and every call that
        # is not a conversation.
        if self._prompt_cache_key:
            params["extra_body"] = {
                **(params.get("extra_body") or {}),
                "prompt_cache_key": self._prompt_cache_key,
            }
        # [.mark] ordre-outil-puis-parole (20/10) : jamais l'appelant juste après un résultat d'outil.
        return ordre_outil_puis_parole(params, self)


class DograhOpenAILLMService(
    CerveauBorneMixin,
    TraceModeleMixin,
    MainPasseeMixin,
    TexteDuCerveauMixin,
    RepriseSansFluxMixin,
    ReflexionDeRelanceMixin,
    DelaiModeleMixin,
    OpenAILLMService,
):
    """[.mark] The OpenAI-compatible conversation model (Scaleway first).

    Chantier ``agent-leger-greffier``, lot C (B7, B9): the same two .mark
    additions as ``DograhMistralLLMService`` -- the model-delay guard of the
    outage module, and the agent's prompt cache key -- for every model reached
    through the ``openai`` provider. The sampling settings and the reasoning
    effort go through pipecat's own request builder (settings and ``extra``),
    so nothing else changes. ``prompt_cache_key`` is a keyword of OpenAI's
    client library (checked by ``test_fournisseur_compatible_openai.py``), so it
    rides at the top level, unlike Mistral where it has to go in ``extra_body``.
    """

    def __init__(self, *, prompt_cache_key: str | None = None, **kwargs):
        # Empty means no key at all, never an empty one in the request.
        self._prompt_cache_key = prompt_cache_key or None
        super().__init__(**kwargs)
        self._mark_enregistrer_evenements()

    def build_chat_completion_params(
        self, params_from_context: OpenAILLMInvocationParams
    ) -> dict:
        params = super().build_chat_completion_params(params_from_context)
        if self._prompt_cache_key:
            params["prompt_cache_key"] = self._prompt_cache_key
        # [.mark] D10 de repliques-coupees : la relance d'une réplique inachevée, seule,
        # part avec la réflexion de secours de l'agent.
        params = self._mark_appliquer_le_secours(params)
        # [.mark] ordre-outil-puis-parole (20/10) : jamais l'appelant juste après un résultat d'outil.
        return ordre_outil_puis_parole(params, self)


def cle_de_cache(workflow_id: int) -> str:
    """[.mark] The Mistral prompt cache key of an agent: ``mark-wf-<id>``.

    Per agent, not per call (decision D1 of 2026-09-15): every call of an agent
    starts with the same global prompt, so the first turn of a call can reuse
    the cache left by the previous call. ⛔ Built from the agent id alone: a key
    travels to Mistral, so it never carries anything about the caller.
    """
    return f"mark-wf-{workflow_id}"


def stamp_prompt_cache_key(
    runtime_configuration: dict, llm_config, prompt_cache_key: str | None
) -> dict:
    """[.mark] Record the cache key a run's conversation was sent with.

    There is no setting on screen for it (D7), so this stamp is the only way to
    tell afterwards whether a run could use the cache at all. Mistral only,
    exactly like ``create_llm_service`` hands the key on: a stamp on another
    provider would claim a key that never left.
    """
    if prompt_cache_key and _envoie_la_cle_de_cache(llm_config):
        runtime_configuration["llm_prompt_cache_key"] = prompt_cache_key
    return runtime_configuration


def _envoie_la_cle_de_cache(llm_config) -> bool:
    """[.mark] Mistral always; the OpenAI-compatible provider only when its
    screen asks for it (lot C d'agent-leger-greffier); nobody else."""
    fournisseur = getattr(llm_config, "provider", None)
    if fournisseur == ServiceProviders.MISTRAL.value:
        return True
    return fournisseur == ServiceProviders.OPENAI.value and bool(
        getattr(llm_config, "prompt_cache", False)
    )


class DograhGoogleLLMService(GoogleLLMService):
    adapter_class = DograhGeminiJSONSchemaAdapter


class DograhGoogleVertexLLMService(GoogleVertexLLMService):
    adapter_class = DograhGeminiJSONSchemaAdapter


def _validate_runtime_service_url(url: str, field_name: str) -> None:
    try:
        validate_user_configured_service_url(
            url,
            field_name=field_name,
            schema_libre=_ADRESSE_LIBRE.get(),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e


# [.mark] Les chemins que les connecteurs Deepgram ajoutent EUX-MEMES. Un tel
# chemin present dans l'adresse configuree serait donc double.
# ⛔ Mis a jour en meme temps que les trois formes de `deepgram_endpoints.py` :
# un connecteur de plus, un chemin de plus ici.
_CHEMINS_DES_CONNECTEURS_DEEPGRAM = frozenset({"/v1/listen", "/v2/listen", "/v1/speak"})


def _deepgram_base_url(service_config) -> str:
    """Resolve the Deepgram endpoint for an STT or TTS config section.

    Deepgram's regional hosts are the only thing that decides which
    jurisdiction processes the audio, so this is the single place the value is
    normalised and checked. Everything downstream builds on the result.
    """
    base_url = (getattr(service_config, "base_url", None) or "").strip()
    if not base_url:
        # [.mark] 2026-09-16 : le repli est l'EUROPE, la ou l'amont replie sur
        # son defaut mondial. Le champ porte deja l'Europe comme valeur par
        # defaut ; ce repli couvre le cas ou il arrive VIDE (configuration
        # enregistree avant l'ouverture du champ, ou section construite sans
        # passer par le registre). Sans lui, un champ vide enverrait l'audio de
        # l'appelant aux Etats-Unis en silence.
        return DEEPGRAM_EU_STT_BASE_URL
    # Deepgram documents the regional switch as "replace api.deepgram.com with
    # api.eu.deepgram.com", so operators reasonably type a bare host. The URL
    # validator - and the SaaS SSRF checks behind it - need a scheme, so assume
    # TLS rather than reject a value that is obviously well intentioned.
    if "://" not in base_url:
        base_url = f"https://{base_url}"
    _validate_runtime_service_url(base_url, "base_url")
    base_url = base_url.rstrip("/")
    decoupee = urlparse(base_url)
    # [.mark] 2026-09-16 : une adresse NON VIDE mais sans hote (`"https://"`)
    # vaut une adresse vide, donc l'Europe.
    # 🔴 Mesure de la contre-relecture, et c'est ce qui rend cette ligne
    # necessaire : pipecat AVALE une base_url invalide et se replie sur son
    # endpoint par defaut AMERICAIN, avec une simple ligne de journal
    # (`deepgram/stt.py`). Une faute de frappe a l'enregistrement enverrait donc
    # l'audio de l'appelant aux Etats-Unis, en silence. ⛔ Normalise plutot que
    # refuse : un validateur qui refuse s'applique aussi a la LECTURE, donc il
    # transformerait une configuration deja enregistree en appel impossible.
    if not decoupee.netloc:
        return DEEPGRAM_EU_STT_BASE_URL
    # [.mark] 2026-09-16 : le chemin d'un CONNECTEUR est jete, les autres restent.
    # ⛔ Chaque connecteur ajoute le sien, donc une adresse copiee depuis la
    # documentation Flux - la forme que `deepgram_endpoints.py` documente
    # lui-meme - produirait `wss://hote/v2/listen/v2/listen` et l'agent ne
    # transcrirait plus. ⚠️ Mais pipecat documente `base_url` comme acceptant
    # un chemin, pour une instance auto-hebergee derriere un proxy a prefixe :
    # jeter TOUT chemin lui retirerait son prefixe en silence. On ne jette donc
    # que les trois chemins qu'un connecteur rajoute de toute facon.
    if decoupee.path.rstrip("/") in _CHEMINS_DES_CONNECTEURS_DEEPGRAM:
        return urlunparse(decoupee._replace(path=""))
    return base_url


def _deepgram_websocket_url(base_url: str, path: str = "") -> str:
    """Rewrite a Deepgram base URL as the WebSocket URL a service expects.

    Each Deepgram service in pipecat wants a different shape of the same host:
    ``DeepgramSTTService`` takes the base URL and derives both schemes itself,
    ``DeepgramFluxSTTService`` wants a full ``wss://host/v2/listen``, and
    ``DeepgramTTSService`` wants ``wss://host`` and appends its own path.
    Deriving all three from one configured value keeps a single source of truth
    for where audio goes. Expects the output of :func:`_deepgram_base_url`,
    which guarantees a scheme.
    """
    parsed = urlparse(base_url)
    scheme = {"http": "ws", "https": "wss"}.get(parsed.scheme, parsed.scheme)
    return urlunparse(
        parsed._replace(scheme=scheme, path=parsed.path.rstrip("/") + path)
    )


def _google_vertex_location(location: str | None, service: str) -> str:
    """Resolve the Vertex location a service will connect to.

    Vertex derives its endpoint from the location, and only the regional and
    multi-region endpoints keep processing inside a geography - global routes
    anywhere. Falling back to anything other than the configured default would
    mean an operator who left the field alone gets a region nobody chose and
    cannot see, which is the wrong answer for anyone with residency
    obligations.
    """
    resolved = (location or "").strip()
    if resolved:
        # The resolved value is reported by the caller, on the same line as the
        # service being created - one decision, one line.
        return resolved

    # Unset is the one case where nobody picked the endpoint, and the default
    # carries no residency commitment, so it gets a line of its own rather than
    # riding along with the successful cases.
    logger.warning(
        f"Google Vertex {service}: no location configured, falling back to "
        f"{GOOGLE_VERTEX_DEFAULT_LOCATION!r}, which carries no data residency "
        f"guarantee"
    )
    return GOOGLE_VERTEX_DEFAULT_LOCATION


@_report_service_factory_failures(ErrorSource.STT, config_section="stt")
def create_stt_service(
    user_config,
    audio_config: "AudioConfig",
    keyterms: list[str] | None = None,
    correlation_id: str | None = None,
    description_domaine: str | None = None,
):
    """Create and return appropriate STT service based on user configuration

    Args:
        user_config: User configuration containing STT settings
        keyterms: Optional list of keyterms for speech recognition boosting (Deepgram only)
    """
    # Resolved before the line below so that where the audio is processed is
    # recorded alongside what processes it. The endpoint decides which
    # jurisdiction transcribes the call, and that is the only record an operator
    # has that the configured region was the one actually used - but it is one
    # fact about one service, so it belongs on one line.
    is_deepgram = user_config.stt.provider == ServiceProviders.DEEPGRAM.value
    deepgram_base_url = _deepgram_base_url(user_config.stt) if is_deepgram else None

    logger.info(
        f"Creating STT service: provider={user_config.stt.provider}, "
        f"model={user_config.stt.model}"
        + (f", endpoint={deepgram_base_url}" if deepgram_base_url else "")
    )

    if is_deepgram:
        if user_config.stt.model in DEEPGRAM_FLUX_MODELS:
            # [.mark] The three thresholds used to be literals here (3000, 0.7,
            # 0.5), chosen by nobody: they arrived on 2026-01-23 inside a
            # commit about a pipecat version bump. They are now declared on the
            # configuration with those same values as defaults, so this reads
            # the same request out of a field instead of out of a literal.
            reglages = _reglages_flux(user_config.stt)
            # ⛔ The connector wants Language enums, not the codes the screen
            # stores, so this one is converted rather than forwarded.
            indications = reglages.pop("language_hints", None)
            settings_kwargs = {
                "model": user_config.stt.model,
                # ⛔ Fed by the agent's Dictionary, never by the client's
                # configuration: it is rewritten on every call.
                "keyterm": keyterms or [],
                **reglages,
            }
            if user_config.stt.model == DEEPGRAM_FLUX_MULTILINGUAL_MODEL:
                language = getattr(user_config.stt, "language", None)
                # A configured list wins; left empty, the hint is derived from
                # the chosen language, which is what happened before.
                # [.mark] La derivation passe desormais par l'aide de l'amont,
                # qui gere aussi les locales ("fr-FR" -> "fr").
                hints = [
                    DEEPGRAM_FLUX_LANGUAGE_HINTS[code]
                    for code in (indications or [])
                    if code in DEEPGRAM_FLUX_LANGUAGE_HINTS
                ]
                if not hints:
                    language_hint = _resolve_deepgram_flux_language_hint(language)
                    hints = [language_hint] if language_hint else []
                if hints:
                    settings_kwargs["language_hints"] = hints

            return DeepgramFluxSTTService(
                api_key=user_config.stt.api_key,
                # Flux takes the complete WebSocket URL, path included, unlike
                # the classic connector which takes a host and derives the rest.
                # [.mark] 2026-09-16 (decision d'Evan) : l'adresse configuree
                # est RESPECTEE ; l'Europe n'est plus imposee, elle est le
                # defaut du champ et le repli de `_deepgram_base_url`.
                url=_deepgram_websocket_url(deepgram_base_url, "/v2/listen"),
                mip_opt_out=True,
                settings=DeepgramFluxSTTSettings(**settings_kwargs),
                should_interrupt=False,  # Let UserAggregator take care of sending InterruptionFrame
                sample_rate=audio_config.transport_in_sample_rate,
            )

        # Other models than flux
        # Use language from user config, defaulting to "multi" for multilingual support
        language = getattr(user_config.stt, "language", None) or "multi"
        # [.mark] `endpointing=100` and `profanity_filter=False` used to be
        # literals here, chosen by nobody: they arrived on 2025-11-21 inside a
        # commit about embedded website domains. They are now declared on the
        # configuration with those same values as defaults, so an empty screen
        # produces the request it produced before, field by field.
        return DeepgramSTTService(
            api_key=user_config.stt.api_key,
            # Takes the host and derives the wss and https URLs itself.
            # [.mark] 2026-09-16 : adresse configuree respectee, Europe par defaut.
            base_url=deepgram_base_url,
            mip_opt_out=True,
            settings=DeepgramSTTSettings(
                language=language,
                model=user_config.stt.model,
                # ⛔ Fed by the agent's Dictionary, never by the client's
                # configuration: it is rewritten on every call.
                keyterm=keyterms or [],
                **_reglages_classiques(user_config.stt),
            ),
            should_interrupt=False,  # Let UserAggregator take care of sending InterruptionFrame
            sample_rate=audio_config.transport_in_sample_rate,
        )
    elif user_config.stt.provider == ServiceProviders.OPENAI.value:
        kwargs = {}
        base_url = getattr(user_config.stt, "base_url", None)
        if base_url:
            _validate_runtime_service_url(base_url, "base_url")
            kwargs["base_url"] = base_url
        return OpenAISTTService(
            api_key=user_config.stt.api_key,
            settings=OpenAISTTSettings(model=user_config.stt.model),
            should_interrupt=False,  # Let UserAggregator own interruption confirmation.
            **kwargs,
        )
    elif user_config.stt.provider == ServiceProviders.GOOGLE.value:
        language = getattr(user_config.stt, "language", None) or "en-US"
        location = getattr(user_config.stt, "location", None) or "global"
        credentials = getattr(user_config.stt, "credentials", None)

        settings_kwargs = {"model": user_config.stt.model}
        try:
            settings_kwargs["languages"] = [Language(language)]
        except ValueError:
            settings_kwargs["language_codes"] = [language]

        return GoogleSTTService(
            credentials=credentials,
            location=location,
            settings=GoogleSTTSettings(**settings_kwargs),
            sample_rate=audio_config.transport_in_sample_rate,
        )
    elif user_config.stt.provider == ServiceProviders.CARTESIA.value:
        if user_config.stt.model == "ink-2":
            return CartesiaTurnsSTTService(
                api_key=user_config.stt.api_key,
                should_interrupt=False,  # Let UserAggregator emit interruption frames.
                sample_rate=audio_config.transport_in_sample_rate,
            )

        language = getattr(user_config.stt, "language", None) or "en"
        return CartesiaSTTService(
            api_key=user_config.stt.api_key,
            settings=CartesiaSTTSettings(
                model=user_config.stt.model,
                language=language,
            ),
            sample_rate=audio_config.transport_in_sample_rate,
        )
    elif user_config.stt.provider == ServiceProviders.DOGRAH.value:
        base_url = MPS_API_URL.replace("http://", "ws://").replace("https://", "wss://")
        language = getattr(user_config.stt, "language", None) or "multi"

        if dograh_stt_uses_flux_language(language):
            # Dograh's Flux proxy only supports multilingual auto-detect and the
            # same language hint subset as Deepgram Flux multilingual.
            settings_kwargs = {
                "model": "flux-general-multi",
                "eot_timeout_ms": 3000,
                "eot_threshold": 0.7,
                "eager_eot_threshold": 0.5,
                "keyterm": keyterms or [],
            }
            language_hint = _resolve_deepgram_flux_language_hint(language)
            if language_hint:
                settings_kwargs["language_hints"] = [language_hint]
            return DograhFluxSTTService(
                base_url=base_url,
                api_key=user_config.stt.api_key,
                correlation_id=correlation_id,
                settings=DeepgramFluxSTTSettings(**settings_kwargs),
                should_interrupt=False,  # external turn strategies own interruption
                sample_rate=audio_config.transport_in_sample_rate,
            )

        return DograhSTTService(
            base_url=base_url,
            api_key=user_config.stt.api_key,
            correlation_id=correlation_id,
            settings=DograhSTTSettings(
                model=user_config.stt.model,
                language=language,
            ),
            keyterms=keyterms,
            sample_rate=audio_config.transport_in_sample_rate,
        )
    elif user_config.stt.provider == ServiceProviders.SARVAM.value:
        language = getattr(user_config.stt, "language", None)
        language_mapping = {
            "bn-IN": Language.BN_IN,
            "gu-IN": Language.GU_IN,
            "hi-IN": Language.HI_IN,
            "kn-IN": Language.KN_IN,
            "ml-IN": Language.ML_IN,
            "mr-IN": Language.MR_IN,
            "ta-IN": Language.TA_IN,
            "te-IN": Language.TE_IN,
            "pa-IN": Language.PA_IN,
            "od-IN": Language.OR_IN,
            "en-IN": Language.EN_IN,
            "as-IN": Language.AS_IN,
            "ur-IN": Language.UR_IN,
            "kok-IN": Language.KOK_IN,
            "mai-IN": Language.MAI_IN,
            "sd-IN": Language.SD_IN,
        }
        if not language or language == "unknown":
            pipecat_language = None
        elif language in language_mapping:
            pipecat_language = language_mapping[language]
        else:
            # Unmapped BCP-47 codes pass through; Sarvam accepts them per https://docs.sarvam.ai/api-reference-docs/speech-to-text/transcribe
            pipecat_language = language
        return SarvamSTTService(
            api_key=user_config.stt.api_key,
            settings=SarvamSTTSettings(
                model=user_config.stt.model,
                language=pipecat_language,
            ),
            sample_rate=audio_config.transport_in_sample_rate,
        )
    elif user_config.stt.provider == ServiceProviders.SPEACHES.value:
        language = getattr(user_config.stt, "language", None)
        _validate_runtime_service_url(user_config.stt.base_url, "base_url")
        return SpeachesSTTService(
            base_url=user_config.stt.base_url,
            api_key=user_config.stt.api_key or "none",
            settings=SpeachesSTTSettings(
                model=user_config.stt.model,
                language=language,
            ),
            sample_rate=audio_config.transport_in_sample_rate,
        )
    elif user_config.stt.provider == ServiceProviders.HUGGINGFACE.value:
        base_url = (
            getattr(user_config.stt, "base_url", None)
            or "https://router.huggingface.co/hf-inference"
        )
        _validate_runtime_service_url(base_url, "base_url")
        return HuggingFaceSTTService(
            api_key=user_config.stt.api_key,
            base_url=base_url,
            bill_to=getattr(user_config.stt, "bill_to", None),
            settings=HuggingFaceSTTSettings(
                model=user_config.stt.model,
                return_timestamps=getattr(user_config.stt, "return_timestamps", False),
            ),
            sample_rate=audio_config.transport_in_sample_rate,
        )
    elif user_config.stt.provider == ServiceProviders.ASSEMBLYAI.value:
        language = getattr(user_config.stt, "language", None)
        settings_kwargs = {"model": user_config.stt.model, "language": language}
        if keyterms:
            settings_kwargs["keyterms_prompt"] = keyterms
        return AssemblyAISTTService(
            api_key=user_config.stt.api_key,
            settings=AssemblyAISTTSettings(**settings_kwargs),
            sample_rate=audio_config.transport_in_sample_rate,
        )
    elif user_config.stt.provider == ServiceProviders.SONIOX.value:
        # [.mark] Chantier exposition-soniox. Upstream builds Soniox with
        # `vad_force_turn_endpoint=True` (its end of turn switched off) and the
        # global address; ours follows the configuration, Europe by default.
        reglages = _reglages_soniox(user_config.stt)
        adresse = reglages.pop("base_url")
        _validate_runtime_service_url(adresse, "base_url")
        decide = reglages.pop("endpoint_detection")
        langues = reglages.pop("language_hints")
        settings_kwargs = {"model": user_config.stt.model, **reglages}
        if langues:
            settings_kwargs["language_hints"] = [Language(code) for code in langues]
        # ⛔ The list of terms, and the domain description (Q5, 2026-10-02),
        # leave only once Soniox has a declared ceiling (rule Q1 of the
        # lexicon, question n° 250) -- even if they are handed over. Both are
        # already measured against it by `construire_liste_ecoutee`.
        if (keyterms or description_domaine) and plafond_du_lexique(
            user_config.stt.provider, user_config.stt.model
        ):
            settings_kwargs["context"] = contexte_soniox(keyterms, description_domaine)
        # [.mark] D19 : la cle part aussi dans l'en-tete de connexion (voir la classe).
        return MarkSonioxSTTService(
            api_key=user_config.stt.api_key,
            url=adresse,
            settings=SonioxSTTSettings(**settings_kwargs),
            vad_force_turn_endpoint=not decide,
            sample_rate=audio_config.transport_in_sample_rate,
        )
    elif user_config.stt.provider == ServiceProviders.GLADIA.value:
        from pipecat.services.gladia.config import LanguageConfig

        language = getattr(user_config.stt, "language", None) or "en"
        settings_kwargs = {
            "model": user_config.stt.model,
            "language_config": LanguageConfig(
                languages=[language], code_switching=False
            ),
        }
        return GladiaSTTService(
            api_key=user_config.stt.api_key,
            settings=GladiaSTTSettings(**settings_kwargs),
            sample_rate=audio_config.transport_in_sample_rate,
        )
    elif user_config.stt.provider == ServiceProviders.SPEECHMATICS.value:
        from pipecat.services.speechmatics.stt import (
            AdditionalVocabEntry,
            Model,
            TurnDetectionMode,
        )

        language = getattr(user_config.stt, "language", None) or "en"
        # Saved configurations may still use the legacy operating-point names.
        model = user_config.stt.model
        if model in ("standard", "enhanced"):
            model = Model.LINDEN_1.value
        # Convert keyterms to AdditionalVocabEntry objects for Speechmatics
        additional_vocab = []
        if keyterms:
            additional_vocab = [AdditionalVocabEntry(content=term) for term in keyterms]
        return SpeechmaticsSTTService(
            api_key=user_config.stt.api_key,
            settings=SpeechmaticsSTTSettings(
                language=language,
                model=model,
                turn_detection_mode=TurnDetectionMode.EXTERNAL,
                additional_vocab=additional_vocab,
            ),
            sample_rate=audio_config.transport_in_sample_rate,
        )
    elif user_config.stt.provider == ServiceProviders.AZURE_SPEECH.value:
        from pipecat.transcriptions.language import Language as PipecatLanguage

        language_code = getattr(user_config.stt, "language", None) or "en-US"
        region = getattr(user_config.stt, "region", None) or "eastus"
        try:
            pipecat_language = PipecatLanguage(language_code)
        except ValueError:
            pipecat_language = language_code
        return AzureSTTService(
            api_key=user_config.stt.api_key,
            region=region,
            settings=AzureSTTSettings(language=pipecat_language),
            sample_rate=audio_config.transport_in_sample_rate,
        )
    elif user_config.stt.provider == ServiceProviders.SMALLEST.value:
        language_code = getattr(user_config.stt, "language", None) or "en"
        try:
            pipecat_language = Language(language_code)
        except ValueError:
            pipecat_language = Language.EN
        return SmallestSTTService(
            api_key=user_config.stt.api_key,
            settings=SmallestSTTSettings(
                model=user_config.stt.model,
                language=pipecat_language,
            ),
            sample_rate=audio_config.transport_in_sample_rate,
        )
    elif user_config.stt.provider == ServiceProviders.ELEVENLABS.value:
        language_code = getattr(user_config.stt, "language", None)
        pipecat_language = _resolve_elevenlabs_stt_language(language_code)

        _validate_runtime_service_url(user_config.stt.base_url, "base_url")
        elevenlabs_host = _elevenlabs_realtime_stt_host(user_config.stt.base_url)

        return ElevenLabsRealtimeSTTService(
            api_key=user_config.stt.api_key,
            base_url=elevenlabs_host,
            commit_strategy=CommitStrategy.VAD,
            settings=ElevenLabsRealtimeSTTSettings(
                model=user_config.stt.model,
                language=pipecat_language,
            ),
            should_interrupt=False,
            sample_rate=audio_config.transport_in_sample_rate,
        )
    else:
        raise HTTPException(
            status_code=400, detail=f"Invalid STT provider {user_config.stt.provider}"
        )


def construire_filtres_de_texte_voix(run_configs: dict | None = None) -> list:
    """[.mark] Build the text filters the voice service runs its text through.

    🔑 ONE collection point, not seventeen. Every provider branch below used to
    carry its own ``text_filters=[xml_function_tag_filter]`` literal; a setting
    added branch by branch would apply to whichever provider whoever added it
    happened to think of, and a provider added later would silently get none of
    them. The branches now receive the list this function produces.

    ⛔ Order matters and is not alphabetical: the function-tag filter comes
    first so the markdown filter never sees a half-stripped tool call.

    ⚠️ What this does NOT fix: a parenthesised stage direction --
    "(one moment, I'm transferring you)" -- is still spoken. Filtering
    parentheses would eat the useful ones too, so it stays a matter for the
    prompt and the dedicated node.
    """
    run_configs = run_configs or {}
    filtres = [XMLFunctionTagFilter()]
    if run_configs.get(
        "tts_markdown_filter_enabled", DEFAULT_TTS_MARKDOWN_FILTER_ENABLED
    ):
        filtres.append(MarkdownTextFilter())
    # C14 (patch du banc, run 852) : une phrase qui n'est qu'un appel de fonction
    # écrit n'est jamais dite. En DERNIER (revue du 25/09) : il juge la phrase
    # telle qu'elle partirait à la voix, balisage déjà retiré ; placé avant le
    # markdown, « **demande_entretien()** » passait et la voix recevait un vide.
    filtres.append(PhraseQuiNEstQuUnAppel())
    return filtres


def construire_remplacements_de_voix(
    run_configs: dict | None = None, langue_francaise: bool = False, lexique=None
) -> list:
    """[.mark] Build the pronunciation replacements for the voice.

    Entries are written ``heard:spoken`` on screen -- "SAV:S. A. V." -- and are
    matched LITERALLY.

    ⛔ Pipecat's ``replace_text`` treats its patterns as regular expressions,
    and this screen is filled in by people running a business, not by
    engineers: a dot typed in "M." would match any character, and "(" would
    raise ``re.error`` at the first call of the day. Each pattern is escaped,
    so what is typed is what is replaced.

    ⛔ An entry with no colon, or with an empty left side, is skipped rather
    than guessed at: a replacement of the empty string would rewrite every
    single character of the answer.

    🆕 The organization's trade vocabulary is said the same way (L8 of
    2026-09-16): ONE table, the agent winning on the same word, and for every
    entry -- the agent's included -- case is ignored and only whole words are
    replaced. ``api/services/lexique/ecoute.py`` builds it.

    ⚠️ This changes only the text sent to the voice. The conversation history
    the model sees keeps the original, which is what makes it safe to bend
    spelling for pronunciation.

    🔑 A French agent also gets its e-mail addresses (plan courriel-dicte, lot 2)
    then its numbers written in words, AFTER the replacements (plan
    voix-et-communes, V1): what is typed on screen applies
    to the text as the model wrote it. Sentence aggregation only; see
    ``nombres_pour_la_voix.py`` for why a transform and not a filter.
    """
    run_configs = run_configs or {}
    regles = regles_de_prononciation(run_configs, lexique)
    transformations = [("*", replace_text(regles))] if regles else []
    mode = run_configs.get("tts_text_aggregation_mode") or DEFAULT_TTS_TEXT_AGGREGATION_MODE
    if langue_francaise and str(mode) == "sentence":
        # 🆕 courriel-dicte, lot 2 : une adresse dite en mots, AVANT les nombres (ses
        # chiffres sont ensuite dits par eux).
        transformations.append(("*", courriels_en_mots))
        transformations.append(("*", nombres_en_mots))
    # [.mark] Voix-soniox, lot 5 bis (D11) : APRES les nombres en mots, juste avant la voix, tout
    # crochet hors de la liste permise est retire du texte envoye. Pose seulement quand le reglage
    # existe (la voix Soniox le porte d'office, voir `run_configs_pour_la_voix`) : un agent qui n'a
    # rien allume garde son texte tel quel. Phrase par phrase : mot a mot, un crochet arrive en morceaux.
    balises = run_configs.get(CLE_BALISES_PERMISES)
    if balises is not None and str(mode) == "sentence":
        transformations.append(("*", retirer_balises_pour_la_voix(balises)))
    return transformations


def reglages_de_voix_communs(
    run_configs: dict | None = None, langue_francaise: bool = False, lexique=None
) -> dict:
    """[.mark] The voice arguments every provider branch receives.

    🔑 The same collection point as the text filters, for the same reason:
    seventeen branches, and a setting wired branch by branch reaches the ones
    whoever wired it thought of.

    🚨 ``silence_time_s`` was passed as a literal 1.0 on sixteen branches and
    did nothing at all: Pipecat pushes that silence only when
    ``push_silence_after_stop`` is on, and nothing ever turned it on. Both are
    forwarded now, the switch off by default -- which is today's behaviour.
    """
    # ⛔ `None` vaut "pas rempli", jamais une valeur -- la même défense que
    # `collecter_reglages_tour_de_parole`. Les configurations stockées portent
    # des nuls JSON explicites pour les clés jamais touchées, et `float(None)`
    # ou `TextAggregationMode(None)` tueraient l'appel à la construction de la
    # voix. L'asymétrie entre les deux points de collecte a été relevée par la
    # relecture indépendante du 14/09.
    run_configs = run_configs or {}

    def _valeur(cle, defaut):
        valeur = run_configs.get(cle)
        return defaut if valeur is None else valeur

    mode = _valeur("tts_text_aggregation_mode", DEFAULT_TTS_TEXT_AGGREGATION_MODE)
    # C14 (patch du banc, run 852) : un appel de fonction écrit dans une phrase
    # n'est jamais dit ; EN PREMIER, avant qu'un remplacement ne le touche.
    # Phrase par phrase seulement : mot à mot, il arrive en morceaux.
    retrait = [("*", retirer_appels_de_fonction)] if str(mode) == "sentence" else []
    return {
        "text_filters": construire_filtres_de_texte_voix(run_configs),
        "text_transforms": retrait
        + construire_remplacements_de_voix(run_configs, langue_francaise, lexique),
        "text_aggregation_mode": TextAggregationMode(
            _valeur("tts_text_aggregation_mode", DEFAULT_TTS_TEXT_AGGREGATION_MODE)
        ),
        "push_silence_after_stop": bool(
            _valeur("tts_push_silence_after_stop", DEFAULT_TTS_PUSH_SILENCE_AFTER_STOP)
        ),
        "silence_time_s": float(
            _valeur("tts_silence_time_s", DEFAULT_TTS_SILENCE_TIME_S)
        ),
    }


# ⛔ Le décorateur appartient à create_tts_service, PAS aux fonctions de
# collecte au-dessus. Décroché le 14/09 en insérant celles-ci juste après lui,
# et rattrapé par la relecture indépendante : sans lui, un échec de
# construction de la voix n'est plus classé ni journalisé, et le service ne
# porte plus la métadonnée qui attribue la faute au client ou à .mark.
# ⚠️ Aucun test ne pouvait le voir : `inspect.getsource` suit `__wrapped__`.
@_report_service_factory_failures(ErrorSource.TTS, config_section="tts")
# [.mark] Lot 8 de cloture-code-avant-migration : un agent français découpe ses phrases en français (jamais
# après « M. » ou « Dr. »). Décorateur INTÉRIEUR : `getsource` suit `__wrapped__` jusqu'au corps.
@decoupage_francais_si_agent_francais
def create_tts_service(
    user_config,
    audio_config: "AudioConfig",
    correlation_id: str | None = None,
    *,
    organization_id: int | None = None,
    tts_cache_enabled: bool = False,
    # [.mark] After upstream's parameters and keyword-only, like them.
    run_configs: dict | None = None,
    lexique=None,
):
    """Create and return appropriate TTS service based on user configuration

    Args:
        user_config: User configuration containing TTS settings
        audio_config: Pipeline and transport audio configuration.
        correlation_id: Managed model services correlation ID.
        organization_id: Trusted tenant scope for TTS caching.
        tts_cache_enabled: Whether the workflow enables caching for supported providers.
    """
    # Synthesis carries the same residency question as transcription - the text
    # sent for speaking is drawn from the conversation - so the endpoint is
    # resolved up front and reported on the creation line.
    is_deepgram = user_config.tts.provider == ServiceProviders.DEEPGRAM.value
    deepgram_base_url = _deepgram_base_url(user_config.tts) if is_deepgram else None

    logger.info(
        f"Creating TTS service: provider={user_config.tts.provider}, "
        f"model={user_config.tts.model}"
        + (f", endpoint={deepgram_base_url}" if deepgram_base_url else "")
    )
    # Everything the agent configured about its voice, in one dict splatted
    # into every provider branch below.
    voix = reglages_de_voix_communs(
        # [.mark] Lot 3 : le mode d'envoi du texte de la voix Soniox, lot 5 bis : ses balises (autre voix : inchange).
        run_configs_pour_la_voix(user_config.tts, run_configs),
        langue_francaise=langue_agent_francaise(getattr(user_config, "stt", None)),
        lexique=lexique,
    )

    # [.mark] Lot 8 : la langue posée sur la voix d'un agent français (ElevenLabs, Mistral). Vide sinon.
    langue_de_la_voix = (
        {"language": "fr"}
        if langue_agent_francaise(getattr(user_config, "stt", None))
        else {}
    )

    # ⛔ [.mark] L'affectation `xml_function_tag_filter = XMLFunctionTagFilter()`
    # de l'amont est RETIREE ici, et rien n'est perdu : le filtre de balises
    # d'appel d'outil est construit par `construire_filtres_de_texte_voix`, en
    # PREMIERE position, et arrive dans les 17 branches par `**voix`. L'amont le
    # posait branche par branche (16 fois) ; nous avons un point de collecte
    # unique depuis le 14/09, precisement pour qu'une branche ajoutee plus tard
    # ne s'en retrouve pas privee en silence.
    if is_deepgram:
        return DeepgramTTSService(
            api_key=user_config.tts.api_key,
            # Wants wss://host with no path; it appends /v1/speak itself.
            # [.mark] 2026-09-16 : adresse configuree respectee, Europe par defaut.
            base_url=_deepgram_websocket_url(deepgram_base_url),
            mip_opt_out=True,
            settings=DeepgramTTSSettings(voice=user_config.tts.voice),
            skip_aggregator_types=["recording_router", "recording"],
            **voix,
        )
    elif user_config.tts.provider == ServiceProviders.MISTRAL.value:
        base_url = getattr(user_config.tts, "base_url", None)
        if base_url:
            _validate_runtime_service_url(base_url, "base_url")
        mistral_server, mistral_server_url = resolve_mistral_endpoint(base_url)
        return MistralRegionalTTSService(
            api_key=user_config.tts.api_key,
            # Pipecat's own wrapper never forwards an endpoint, so the SDK would
            # fall back to the global one whatever the organisation configured.
            server=mistral_server,
            server_url=mistral_server_url,
            # Voxtral emits 24 kHz PCM and resamples internally to whatever
            # rate is asked for. Telephony transports run at 8 kHz, so the
            # transport rate must be passed explicitly.
            sample_rate=audio_config.transport_out_sample_rate,
            settings=MistralTTSSettings(
                model=getattr(user_config.tts, "model", None)
                or "voxtral-mini-tts-latest",
                voice=getattr(user_config.tts, "voice", None) or "fr_marie_neutral",
                **langue_de_la_voix,
            ),
            skip_aggregator_types=["recording_router", "recording"],
            **voix,
        )
    elif user_config.tts.provider == ServiceProviders.OPENAI.value:
        kwargs = {}
        base_url = getattr(user_config.tts, "base_url", None)
        if base_url:
            _validate_runtime_service_url(base_url, "base_url")
            kwargs["base_url"] = base_url
        return OpenAITTSService(
            api_key=user_config.tts.api_key,
            sample_rate=OPENAI_SAMPLE_RATE,
            settings=OpenAITTSSettings(model=user_config.tts.model),
            skip_aggregator_types=["recording_router", "recording"],
            **voix,
            **kwargs,
        )
    elif user_config.tts.provider == ServiceProviders.GOOGLE.value:
        model = getattr(user_config.tts, "model", None) or "chirp_3_hd"
        language = getattr(user_config.tts, "language", None) or "en-US"
        voice = getattr(user_config.tts, "voice", None) or "en-US-Chirp3-HD-Charon"
        speed = getattr(user_config.tts, "speed", None)
        location = getattr(user_config.tts, "location", None) or None
        credentials = getattr(user_config.tts, "credentials", None)

        settings_kwargs = {
            "model": model,
            "voice": voice,
            "language": language,
        }
        if speed is not None and speed != 1.0:
            settings_kwargs["speaking_rate"] = speed

        return GoogleTTSService(
            credentials=credentials,
            location=location,
            settings=GoogleTTSSettings(**settings_kwargs),
            skip_aggregator_types=["recording_router", "recording"],
            **voix,
        )
    elif user_config.tts.provider == ServiceProviders.ELEVENLABS.value:
        # [.mark] Backward compatible with older configuration "Name - voice_id".
        # Moved into `_voix_jouee` so the stamp and the request read the same
        # value: §5.4, a stamp assembled apart from the request drifts from it.
        voice_id = _voix_jouee(user_config.tts) or user_config.tts.voice
        # ElevenLabs TTS consumes the full normalized WebSocket URL. Realtime
        # STT uses the same normalization before adapting it to Pipecat's
        # scheme-less base_url contract.
        _validate_runtime_service_url(user_config.tts.base_url, "base_url")
        elevenlabs_url = _elevenlabs_websocket_url(user_config.tts.base_url)
        return ElevenLabsTTSService(
            reconnect_on_error=False,
            api_key=user_config.tts.api_key,
            url=elevenlabs_url,
            settings=ElevenLabsTTSSettings(
                voice=voice_id,
                model=user_config.tts.model,
                speed=user_config.tts.speed,
                # [.mark] Lot 7 bis : stability / similarity_boost (0.8 / 0.75 when empty), style and
                # use_speaker_boost (only when set) come from the screen; same read as the stamp.
                **_reglages_elevenlabs_voix(user_config.tts),
                # [.mark] Lot 8 : `language_code=fr` part au fournisseur pour un agent français.
                **langue_de_la_voix,
            ),
            skip_aggregator_types=["recording_router", "recording"],
            **voix,
        )
    elif user_config.tts.provider == ServiceProviders.CARTESIA.value:
        speed = getattr(user_config.tts, "speed", None)
        volume = getattr(user_config.tts, "volume", None)
        gen_config_kwargs = {}
        if speed and speed != 1.0:
            gen_config_kwargs["speed"] = speed
        if volume and volume != 1.0:
            gen_config_kwargs["volume"] = volume
        generation_config = (
            GenerationConfig(**gen_config_kwargs) if gen_config_kwargs else None
        )
        language = getattr(user_config.tts, "language", None) or "en"
        return CartesiaTTSService(
            api_key=user_config.tts.api_key,
            settings=CartesiaTTSSettings(
                voice=user_config.tts.voice,
                model=user_config.tts.model,
                language=language,
                **(
                    {"generation_config": generation_config}
                    if generation_config
                    else {}
                ),
            ),
            skip_aggregator_types=["recording_router", "recording"],
            **voix,
        )
    elif user_config.tts.provider == ServiceProviders.INWORLD.value:
        voice = getattr(user_config.tts, "voice", None) or "Ashley"
        model = getattr(user_config.tts, "model", None) or "inworld-tts-2"
        speed = getattr(user_config.tts, "speed", None)
        language = getattr(user_config.tts, "language", None) or "en-US"
        delivery_mode = getattr(user_config.tts, "delivery_mode", None) or "BALANCED"
        return InworldTTSService(
            api_key=user_config.tts.api_key,
            settings=InworldTTSSettings(
                voice=voice,
                model=model,
                language=language,
                speaking_rate=speed,
                delivery_mode=delivery_mode,
            ),
            skip_aggregator_types=["recording_router", "recording"],
            **voix,
        )
    elif user_config.tts.provider == ServiceProviders.DOGRAH.value:
        # Convert HTTP URL to WebSocket URL for TTS
        base_url = MPS_API_URL.replace("http://", "ws://").replace("https://", "wss://")
        return DograhTTSService(
            base_url=base_url,
            api_key=user_config.tts.api_key,
            correlation_id=correlation_id,
            settings=DograhTTSSettings(
                model=user_config.tts.model,
                voice=user_config.tts.voice,
                speed=user_config.tts.speed,
            ),
            skip_aggregator_types=["recording_router", "recording"],
            **voix,
        )
    elif user_config.tts.provider == ServiceProviders.CAMB.value:
        from pipecat.services.camb.tts import CambTTSService

        voice_id = int(getattr(user_config.tts, "voice", None) or "147320")
        language = getattr(user_config.tts, "language", None) or "en-us"
        tts = CambTTSService(
            api_key=user_config.tts.api_key,
            voice_id=voice_id,
            model=user_config.tts.model,
            **voix,
            skip_aggregator_types=["recording_router", "recording"],
        )
        # Set language directly as BCP-47 code (bypasses Language enum conversion)
        tts._settings.language = language
        return tts
    elif user_config.tts.provider == ServiceProviders.SPEACHES.value:
        _validate_runtime_service_url(user_config.tts.base_url, "base_url")
        return SpeachesTTSService(
            base_url=user_config.tts.base_url,
            api_key=user_config.tts.api_key or "none",
            settings=SpeachesTTSSettings(
                model=user_config.tts.model,
                voice=user_config.tts.voice,
                speed=user_config.tts.speed,
            ),
            skip_aggregator_types=["recording_router", "recording"],
            **voix,
        )
    elif user_config.tts.provider == ServiceProviders.RIME.value:
        speed = getattr(user_config.tts, "speed", None)
        language_code = getattr(user_config.tts, "language", None) or "en"
        rime_language_mapping = {
            "en": Language.EN,
            "de": Language.DE,
            "fr": Language.FR,
            "es": Language.ES,
            "hi": Language.HI,
        }
        pipecat_language = rime_language_mapping.get(language_code, Language.EN)
        settings_kwargs = {
            "voice": user_config.tts.voice,
            "model": user_config.tts.model,
            "language": pipecat_language,
        }
        if speed and speed != 1.0:
            settings_kwargs["speedAlpha"] = speed
        return RimeTTSService(
            api_key=user_config.tts.api_key,
            settings=RimeTTSSettings(**settings_kwargs),
            skip_aggregator_types=["recording_router", "recording"],
            **voix,
        )
    elif user_config.tts.provider == ServiceProviders.SARVAM.value:
        # Map Sarvam language code to pipecat Language enum for TTS
        language_mapping = {
            "bn-IN": Language.BN,
            "en-IN": Language.EN,
            "gu-IN": Language.GU,
            "hi-IN": Language.HI,
            "kn-IN": Language.KN,
            "ml-IN": Language.ML,
            "mr-IN": Language.MR,
            "od-IN": Language.OR,
            "pa-IN": Language.PA,
            "ta-IN": Language.TA,
            "te-IN": Language.TE,
        }
        language = getattr(user_config.tts, "language", None)
        pipecat_language = language_mapping.get(language, Language.HI)

        # [.mark] Même fonction que l'estampille (§5.4) ; le repli reste ici,
        # il appartient à la branche et n'a pas à être recopié ailleurs.
        voice = _voix_jouee(user_config.tts) or "anushka"
        speed = getattr(user_config.tts, "speed", None)
        settings_kwargs = {
            "model": user_config.tts.model,
            "voice": voice,
            "language": pipecat_language,
        }
        if speed and speed != 1.0:
            settings_kwargs["pace"] = speed
        return SarvamTTSService(
            api_key=user_config.tts.api_key,
            settings=SarvamTTSSettings(**settings_kwargs),
            skip_aggregator_types=["recording_router", "recording"],
            **voix,
        )
    elif user_config.tts.provider == ServiceProviders.MINIMAX.value:
        group_id = getattr(user_config.tts, "group_id", None)
        if not group_id:
            raise HTTPException(
                status_code=400,
                detail="MiniMax TTS requires a group_id. Configure it in your TTS settings.",
            )
        voice = getattr(user_config.tts, "voice", None) or "English_Graceful_Lady"
        speed = getattr(user_config.tts, "speed", None) or 1.0

        # Pipecat appends "?GroupId=..." to base_url as-is, so /t2a_v2 must
        # already be in the path.
        base_url = (
            getattr(user_config.tts, "base_url", None)
            or "https://api.minimax.io/v1/t2a_v2"
        ).rstrip("/")
        if not base_url.endswith("/t2a_v2"):
            base_url = f"{base_url}/t2a_v2"
        _validate_runtime_service_url(base_url, "base_url")

        cache = get_speech_cache(organization_id, enabled=tts_cache_enabled)
        service_type = (
            MiniMaxCachingTTSService if cache else MiniMaxOwnedSessionTTSService
        )
        cache_kwargs = (
            {"speech_cache": cache, "organization_id": organization_id} if cache else {}
        )
        session = aiohttp.ClientSession()
        return service_type(
            api_key=user_config.tts.api_key,
            group_id=group_id,
            base_url=base_url,
            aiohttp_session=session,
            **cache_kwargs,
            settings=MiniMaxTTSSettings(
                model=user_config.tts.model,
                voice=voice,
                speed=speed,
            ),
            skip_aggregator_types=["recording_router", "recording"],
            **voix,
        )
    elif user_config.tts.provider == ServiceProviders.AZURE_SPEECH.value:
        region = getattr(user_config.tts, "region", None) or "eastus"
        voice = getattr(user_config.tts, "voice", None) or "en-US-AriaNeural"
        language = getattr(user_config.tts, "language", None) or "en-US"
        speed = getattr(user_config.tts, "speed", None) or 1.0
        # Map speed multiplier (0.5–2.0) to Azure SSML rate string (e.g. "1.25")
        rate = str(speed) if speed != 1.0 else None
        settings_kwargs: dict = {
            "voice": voice,
            "language": language,
        }
        if rate:
            settings_kwargs["rate"] = rate
        return AzureTTSService(
            api_key=user_config.tts.api_key,
            region=region,
            settings=AzureTTSSettings(**settings_kwargs),
            skip_aggregator_types=["recording_router", "recording"],
            **voix,
        )
    elif user_config.tts.provider == ServiceProviders.SMALLEST.value:
        language_code = getattr(user_config.tts, "language", None) or "en"
        try:
            pipecat_language = Language(language_code)
        except ValueError:
            pipecat_language = Language.EN
        speed = getattr(user_config.tts, "speed", None)
        model = user_config.tts.model.replace("lightning-v", "lightning_v")
        settings_kwargs = SmallestTTSSettings(
            model=model,
            voice=user_config.tts.voice,
            language=pipecat_language,
        )
        if speed and speed != 1.0:
            settings_kwargs.speed = speed
        return SmallestTTSService(
            api_key=user_config.tts.api_key,
            settings=settings_kwargs,
            skip_aggregator_types=["recording_router", "recording"],
            **voix,
        )
    elif user_config.tts.provider == ServiceProviders.XAI.value:
        voice = getattr(user_config.tts, "voice", None) or "eve"
        language_code = getattr(user_config.tts, "language", None) or "en"
        if language_code.lower() == "auto":
            pipecat_language = "auto"
        else:
            try:
                pipecat_language = Language(language_code)
            except ValueError:
                pipecat_language = Language.EN
        return XAITTSService(
            api_key=user_config.tts.api_key,
            settings=XAIWebsocketTTSSettings(
                voice=voice,
                language=pipecat_language,
            ),
            skip_aggregator_types=["recording_router", "recording"],
            **voix,
        )
    elif user_config.tts.provider == ServiceProviders.SONIOX.value:
        # [.mark] Chantier voix-soniox, lot 3. Pipecat's connector takes `url` (not
        # `base_url`) and a settings object ; ours follows the configuration, Europe
        # by default (D6). The key also leaves in the connection header (D19, see
        # the class). Format and rate are set HERE, never on screen: PCM 16 bits at
        # the transport's rate, so nothing is resampled on a telephone line.
        # The mode of sending the text came in through `voix` (see
        # `_run_configs_avec_le_mode_de_la_voix`).
        reglages = _reglages_soniox_voix(user_config.tts)
        adresse = reglages.pop("base_url")
        _validate_runtime_service_url(adresse, "base_url")
        reglages["language"] = Language(reglages["language"])
        return MarkSonioxTTSService(
            api_key=user_config.tts.api_key,
            url=adresse,
            audio_format=SONIOX_TTS_FORMAT_AUDIO,
            sample_rate=audio_config.transport_out_sample_rate,
            settings=SonioxTTSSettings(**reglages),
            skip_aggregator_types=["recording_router", "recording"],
            **voix,
        )
    elif user_config.tts.provider == ServiceProviders.GRADIUM.value:
        # [.mark] Lot GT (builder partie 3). `reglages_gradium_voix` est LA fonction que lisent aussi l'estampille
        # et les tests : l'ecran, la requete et la fiche d'appel ne peuvent pas se contredire. Le service est la
        # sous-classe du fork (format du telephone, `json_config` en objet, sessions de 300 s), jamais une copie.
        reglages = reglages_gradium_voix(
            user_config.tts, audio_config.transport_out_sample_rate
        )
        adresse = reglages["base_url"]
        _validate_runtime_service_url(adresse, "base_url")
        json_config = {"temp": reglages["temp"], "rewrite_rules": reglages["rewrite_rules"]}
        if "padding_bonus" in reglages:
            json_config["padding_bonus"] = reglages["padding_bonus"]
        return MarkGradiumTTSService(
            api_key=user_config.tts.api_key,
            url=adresse,
            output_format=reglages["output_format"],
            sample_rate=reglages["sample_rate"],
            reglages_json=json_config,
            pronunciation_id=reglages.get("pronunciation_id"),
            settings=MarkGradiumTTSService.Settings(
                model=reglages["model"], voice=reglages["voice"]
            ),
            skip_aggregator_types=["recording_router", "recording"],
            **voix,
        )
    elif user_config.tts.provider == ServiceProviders.LMNT.value:
        raise ValueError(
            "LMNT is no longer available. Please select another TTS provider."
        )
    elif user_config.tts.provider == ServiceProviders.SPEECHIFY.value:
        # SpeechifyHttpTTSService ships in upstream pipecat; imported lazily so
        # this module keeps loading on pipecat checkouts that predate it.
        try:
            from api.services.pipecat.speechify_tts import (
                SpeechifyOwnedSessionTTSService,
            )

            from pipecat.services.speechify.tts import SpeechifyTTSSettings
        except ModuleNotFoundError as e:
            missing = e.name or ""
            if missing != "pipecat.services.speechify" and not missing.startswith(
                "pipecat.services.speechify."
            ):
                raise
            raise HTTPException(
                status_code=400,
                detail=(
                    "Speechify TTS requires a pipecat build that includes "
                    "pipecat.services.speechify; the installed pipecat does not."
                ),
            ) from e

        voice = getattr(user_config.tts, "voice", None) or "beatrice_32"
        model = getattr(user_config.tts, "model", None) or "simba-3.2"
        language_code = getattr(user_config.tts, "language", None) or "en"
        language: Language | str
        try:
            language = Language(language_code)
        except ValueError:
            # The config allows custom language codes; codes the pipecat enum
            # doesn't model (e.g. "en-ZA") are sent to Speechify verbatim
            # rather than silently replaced with English.
            language = language_code
        session = aiohttp.ClientSession()
        return SpeechifyOwnedSessionTTSService(
            api_key=user_config.tts.api_key,
            aiohttp_session=session,
            sample_rate=audio_config.transport_out_sample_rate,
            settings=SpeechifyTTSSettings(
                voice=voice,
                model=model,
                language=language,
            ),
            skip_aggregator_types=["recording_router", "recording"],
            **voix,
        )
    else:
        raise HTTPException(
            status_code=400, detail=f"Invalid TTS provider {user_config.tts.provider}"
        )


def _migrate_deprecated_google_model(model: str) -> str:
    """Google removed the ``gemini-2.0-flash*`` models. Transparently upgrade
    any stored config that still references them to the 2.5 equivalent so old
    user configurations keep working instead of failing at runtime."""
    if model and model.startswith("gemini-2.0-flash"):
        migrated = model.replace("gemini-2.0-", "gemini-2.5-", 1)
        logger.warning(
            f"Google model '{model}' is no longer supported; using '{migrated}' instead"
        )
        return migrated
    return model


def collect_declared_settings(service_config, fields: tuple[str, ...]) -> dict:
    """Collect the settings that are declared AND filled in.

    One collection point rather than one parameter per setting: upstream adds
    three lines and one more argument to this shared function for every field,
    which is fine for one and unwieldy for nineteen.

    ⛔ A field left empty is left OUT of the returned dict, never passed as
    None. That is what keeps the default request byte-for-byte identical to the
    one sent before these fields existed, here and for every other provider.

    🔑 The guard reads the CONFIGURATION, where "not set" is ``None``, and not
    the connector's settings object, where "not set" is a ``NOT_GIVEN``
    sentinel that ``is not None`` would happily let through. Handing that
    sentinel to a connector is how a setting ends up in a request as the string
    "not_given".
    """
    if service_config is None:
        return {}
    settings = {}
    for field in fields:
        value = getattr(service_config, field, None)
        if value is not None:
            settings[field] = value
    return settings


# Kept under its old name for the Mistral call sites, which read as "sampling"
# at their end. Same function: the collection rule is not provider-specific.
collect_sampling_settings = collect_declared_settings


def stamp_sampling_settings(runtime_configuration: dict, llm_config) -> dict:
    """Record the sampling settings this run was actually played with.

    Providers and models are already stamped on every run; the sampling
    settings were not, so a recorded call could not say what temperature or
    seed produced it. Without that, a bench result is an anecdote: it cannot be
    replayed, and nothing catches a setting that changed between two runs.

    This also closes an asymmetry in where settings live. A setting held on the
    agent is versioned with it; the same setting held on the organization is
    overwritten in place with no history at all. Stamped on the run, it is
    traceable either way.
    """
    # ⚠️ Read on every provider, not only Mistral: MiniMax and Sarvam declare a
    # temperature of their own, and it is genuinely the one they run with, so
    # stamping it is correct. What would be wrong is claiming the stamp is
    # exhaustive:
    #   · a provider that declares nothing is stamped with nothing rather than
    #     with an empty record — an empty record would read as "played with no
    #     settings", which is false: OpenAI still receives the 0.1 hardcoded
    #     in this file;
    #   · ⛔ a REALTIME call is not stamped at all. Both callers hand over
    #     `user_config.llm`, and the realtime configurations (which carry their
    #     own temperature) live under `user_config.realtime`. Two realtime calls
    #     played at two temperatures stay indistinguishable after the fact.
    sampling = collect_sampling_settings(llm_config, MISTRAL_SAMPLING_FIELDS)
    # [.mark] Lot C d'agent-leger-greffier: the reasoning effort decides the
    # delay before the voice on a reasoning model; a run must say which it had.
    effort = getattr(llm_config, "reasoning_effort", None)
    if effort:
        sampling["reasoning_effort"] = effort
    # [.mark] Orchestrateur-trois-cerveaux, lot 1: a run must say which API it was played
    # through. Stamped only when it is not the usual one (a stamp for the default would
    # change every existing record).
    if getattr(llm_config, "api", "chat_completions") == "responses":
        sampling["api"] = "responses"
    if sampling:
        runtime_configuration["llm_sampling"] = sampling
    return runtime_configuration


def stamp_transcription_settings(runtime_configuration: dict, stt_config) -> dict:
    """Record the transcription settings this run was actually played with.

    Same reason as the sampling settings above: a setting held on the
    organization is overwritten in place with no history at all, so a call
    recorded yesterday cannot say which ``endpointing`` produced it. And
    ``endpointing`` is the setting that decides when the agent takes the floor,
    which is the first thing anyone listening to a recording will question.

    ⚠️ Stamped where it informs, and nowhere else. The keyboard bench
    (``text_chat_runner``) does not transcribe anything, so stamping a
    transcription there would record settings that played no part in the run --
    a stamp that lies is worse than no stamp.

    ⛔ Which family is stamped follows the MODEL, exactly as the factory
    chooses which connector to build. Stamping both would claim the run was
    played with five Flux thresholds it never saw.
    """
    if stt_config is None:
        return runtime_configuration
    # 🔑 Built by the SAME function that builds the request, not by a parallel
    # collection. A stamp assembled apart drifts from what went out: measured
    # on 2026-09-11, it carried `keywords` on nova-3 while the request did not.
    # ⛔ "A stamp that lies is worse than no stamp" is written three lines
    # below; it has to be true of this function too. Raised by the second
    # review of 2026-09-11.
    if getattr(stt_config, "provider", None) == ServiceProviders.SONIOX.value:
        reglages = _reglages_soniox(stt_config)
    elif getattr(stt_config, "model", None) in DEEPGRAM_FLUX_MODELS:
        reglages = _reglages_flux(stt_config)
    else:
        reglages = _reglages_classiques(stt_config)
    if reglages:
        runtime_configuration["stt_settings"] = reglages
    return runtime_configuration


def _voix_jouee(tts_config) -> str | None:
    """[.mark] The voice identifier the provider really receives.

    🔑 Shared with the factory rather than re-derived here: §5.4 of
    ``18-ajout-fournisseur.md`` says the stamp and the request go through the
    SAME function, because a stamp assembled apart drifts from what went out.
    ElevenLabs is the one provider whose configured value is transformed --
    legacy configurations carry ``"Name - voice_id"`` and only the identifier
    is sent -- so stamping the configured string would attribute to the call a
    voice name the provider never saw.

    Sarvam is the second: it lowercases the voice before sending it, so a stamp
    that kept the capital would attribute to the call a voice the provider
    never received. Same defect, one field over -- family ② of §7, the case
    corrected instead of the motive. Raised by the independent review of
    2026-09-22.

    ⛔ What this deliberately does NOT do: reproduce the per-branch fallbacks
    ("Ashley" for Inworld, "anushka" for Sarvam, "eve" for xAI...). They apply
    when the configuration declares nothing, and a second list of them would be
    exactly the parallel collection §5.4 forbids -- it would go stale the day a
    branch changes its fallback, and stamp a voice that was never played. A
    configuration that declares no voice is stamped with none.
    """
    voix = (getattr(tts_config, "voice", None) or "").strip()
    if not voix:
        return None
    fournisseur = getattr(tts_config, "provider", None)
    if fournisseur == ServiceProviders.ELEVENLABS.value:
        # Backward compatible with older configuration "Name - voice_id"
        try:
            return voix.split(" - ")[1]
        except IndexError:
            return voix
    if fournisseur == ServiceProviders.SARVAM.value:
        return voix.lower()
    return voix


def _point_entree_voix(tts_config) -> str | None:
    """[.mark] The HOST the spoken text was sent to.

    🚨 RESOLVED for the two providers whose empty field means something other
    than "nowhere", and each through the very function that builds ITS request,
    so the stamp cannot drift from what went out:

    · **Deepgram** -- :func:`_deepgram_base_url`, which falls back to Europe;
    · **Mistral** -- :func:`point_entree_mistral`, whose empty field falls back
      to the GLOBAL endpoint. It is our production voice, and EU processing is
      a contractual condition rather than a preference, so this is the single
      most important thing this stamp records.

    ⚠️ For the fifteen other providers this is the address AS CONFIGURED, and
    the docstring says so rather than promising more: their branches add paths
    (MiniMax appends ``/t2a_v2``), read an address from the environment
    (Dograh) or decide the jurisdiction by a region rather than a URL (Google,
    Azure). Reproducing those transforms here would be the parallel list §5.4
    forbids; claiming they are resolved would be the lie §7 ② warns about.

    ⛔ Read an absent ``endpoint`` as "the configuration declared none", never
    as "the call reached no endpoint".
    """
    fournisseur = getattr(tts_config, "provider", None)
    if fournisseur == ServiceProviders.DEEPGRAM.value:
        # The very function the factory calls three lines before building the
        # request, so the two cannot drift. The host is stamped, while the
        # request goes out on `wss://` with the connector's own path appended.
        return _deepgram_base_url(tts_config)
    if fournisseur == ServiceProviders.MISTRAL.value:
        return point_entree_mistral(getattr(tts_config, "base_url", None))
    adresse = (getattr(tts_config, "base_url", None) or "").strip()
    return adresse or None


def _estampille_voix_soniox(tts_config, run_configs: dict | None) -> dict:
    """[.mark] Lot 4 : what a call played with the Soniox voice says about it.

    🔑 ``_reglages_soniox_voix`` is the function the factory calls to build the request, and the
    mode of sending the text and the balises list come out of ``run_configs_pour_la_voix``, the one
    the factory reads too (D-10). The address goes under ``endpoint`` like every other voice.
    ⛔ ``speed`` and ``reduce_silence`` are stamped only when the request carries them.
    """
    demandes = _reglages_soniox_voix(tts_config)
    estampille = {
        "voice": demandes["voice"],
        "endpoint": demandes["base_url"],
        "language": demandes["language"],
    }
    for champ in ("speed", "reduce_silence"):
        if champ in demandes:
            estampille[champ] = demandes[champ]
    configs = run_configs_pour_la_voix(tts_config, run_configs) or {}
    estampille["text_aggregation_mode"] = mode_d_envoi_du_texte(tts_config, run_configs)
    balises = configs.get(CLE_BALISES_PERMISES)
    if balises is not None:
        estampille["balises_permises"] = list(balises)
    return estampille


def balises_du_cerveau(tts_config, run_configs: dict | None) -> tuple[str, ...]:
    """[.mark] Lot 5 ter (D29) : les balises d'expression que le CERVEAU peut écrire jusqu'à la voix.

    🔑 Lues par les MÊMES fonctions que l'estampille et le garde-fou de la voix
    (``run_configs_pour_la_voix``, ``mode_d_envoi_du_texte``), jamais une copie : ce que le cerveau
    laisse passer est exactement ce que le garde-fou de la voix laissera passer.
    Voix Soniox et phrase par phrase seulement ; sinon (autre voix, mot à mot, pas de voix) : ``()``
    et ``texte_du_cerveau.py`` retire tout crochet, comme avant."""
    if getattr(tts_config, "provider", None) != ServiceProviders.SONIOX.value:
        return ()
    if mode_d_envoi_du_texte(tts_config, run_configs) != "sentence":
        return ()
    configs = run_configs_pour_la_voix(tts_config, run_configs) or {}
    return tuple(sorted(balises_permises(configs.get(CLE_BALISES_PERMISES))))


def poser_les_balises_du_cerveau(llm, tts_config, run_configs: dict | None):
    """[.mark] Lot 5 ter : donne au modèle de CONVERSATION la liste de ``balises_du_cerveau`` (attribut lu
    par ``TexteDuCerveauMixin``). Ne lève jamais ; rend le modèle."""
    try:
        llm.balises_du_cerveau = balises_du_cerveau(tts_config, run_configs)
    except Exception as erreur:  # noqa: BLE001 -- l'appel doit continuer, balises retirées comme avant
        logger.warning(f"[.mark] Balises du cerveau non posées : {type(erreur).__name__}")
    return llm


def stamp_voice_settings(
    runtime_configuration: dict, tts_config, run_configs: dict | None = None
) -> dict:
    """[.mark] Record the voice this run was actually played with.

    A run already stamps ``tts_provider`` and ``tts_model``, but neither the
    voice nor the endpoint -- so two voices of the same provider are
    indistinguishable after the fact, and no voice bench is verifiable. Six
    Voxtral emotions share one model name, and the lab measured on 2026-09-21
    that the expressive one is precisely the one that drifts; ``aura-2-helena``
    against ``aura-2-thalia`` is the next comparison to be made.

    That is the §5.4 trap of ``18-ajout-fournisseur.md``: a recorded call that
    cannot say what produced it turns every later comparison into an anecdote.

    ⚠️ Stamped where it informs, and nowhere else. The keyboard bench
    (``text_chat_runner``) makes nobody speak, and a realtime call has no
    separate synthesis service at all -- stamping a voice in either place would
    record one that played no part in the run, and a stamp that lies is worse
    than no stamp.

    ⛔ A provider that declares nothing is stamped with nothing rather than
    with an empty record: an empty record would read as "played with no voice",
    which is false -- the factory still hands a fallback to several providers.
    """
    if tts_config is None:
        return runtime_configuration
    reglages = {}
    if getattr(tts_config, "provider", None) == ServiceProviders.GRADIUM.value:
        # [.mark] Lot GT : lu par la MEME fonction que la requete (voir la branche de `create_tts_service`).
        demandes = reglages_gradium_voix(tts_config)
        reglages.update(
            {
                champ: demandes[champ]
                for champ in ("voice", "temp", "rewrite_rules", "padding_bonus", "pronunciation_id")
                if champ in demandes
            }
        )
        reglages["endpoint"] = demandes["base_url"]
        reglages["output_format"] = getattr(tts_config, "output_format", None) or "auto"
    elif getattr(tts_config, "provider", None) == ServiceProviders.SONIOX.value:
        # [.mark] Voix-soniox, lot 4 : fournisseur (deja estampille par l'appelant), adresse appelee et
        # reglages, lus par la MEME fonction que celle qui construit la requete (jamais recalcules a
        # part : une voix videe est estampillee « Mathieu », celle qui est jouee).
        reglages.update(_estampille_voix_soniox(tts_config, run_configs))
    else:
        voix = _voix_jouee(tts_config)
        if voix:
            reglages["voice"] = voix
        point_entree = _point_entree_voix(tts_config)
        if point_entree:
            reglages["endpoint"] = point_entree
        if getattr(tts_config, "provider", None) == ServiceProviders.ELEVENLABS.value:
            reglages.update(_estampille_voix_elevenlabs(tts_config))
    if reglages:
        runtime_configuration["tts_settings"] = reglages
    return runtime_configuration


# The Pipecat settings worth recording on a run: the ones that decide how the
# agent takes the floor, how it speaks, and when it stops listening.
#
# ⛔ An explicit list, not "every key of the configuration". A run stamped with
# the whole configuration would carry secrets, per-service overrides and
# whatever a later patch adds, and nobody would notice.
REGLAGES_PIPECAT_ESTAMPILLES = (
    "user_speech_timeout",
    "stt_ttfs_p99_latency",
    "user_turn_stop_timeout",
    "turn_wait_for_transcript",
    "turn_start_use_interim",
    "vad_confidence",
    "vad_start_secs",
    "vad_stop_secs",
    "vad_min_volume",
    "smart_turn_pre_speech_ms",
    "smart_turn_max_duration_secs",
    "audio_idle_timeout",
    "filter_incomplete_user_turns",
    "incomplete_short_timeout",
    "incomplete_long_timeout",
    # [.mark] Lot 3 de cloture-code (Pipecat 1.12) : la relance d'un tour vide.
    "relance_tour_vide",
    "audio_in_noise_filter",
    "tts_markdown_filter_enabled",
    "tts_push_silence_after_stop",
    "tts_silence_time_s",
    "tts_text_aggregation_mode",
    "tts_replacements",
    # Upstream's speech cache (MiniMax only, 4e6cb22b). Off by default.
    "tts_cache_enabled",
    "user_idle_max_prompts",
    "mute_until_first_bot_complete",
    "mute_during_function_call",
    "mute_engine_callback",
    "mute_first_speech",
    "mute_always",
    # [.mark] E1 and E2 (25/09/2026)
    "accueil_interruptible",
    "accueil_mots_minimum",
    "raccrochage_silence_agent_s",
    "conversion_nombres_transcription",
    "verification_communes",
    "variables_commune",
    "variables_reference",
    "fiche_au_fil_de_leau",
    "fiche_champs",
    "lexique_metier",
    "sons_communes",
    "sons_lexique",
    # [.mark] Module Restauration, lot 4 : la recherche dans une liste fermée.
    "recherche_dans_une_liste",
    "recherche_liste_seuil_retenu",
    "recherche_liste_seuil_ambigu",
    "recherche_liste_son",
    "recherche_liste_sens",
    # [.mark] Module Restauration, lot 5 : la commande sur catalogue (registre des modules, dans son ordre).
    "commande_sur_catalogue",
    "commande_ordre_impose",
    "commande_relecture_deux_temps",
    "commande_vente_en_plus",
    "commande_notes_libres",
    "commande_mentions_de_remise",
    "commande_fois_avant_la_sortie",
    "reservation_fois_avant_la_sortie",
    "reservation_boucle_fois_avant_la_sortie",
    "commande_moities_prix",
    # [.mark] Lot 4 du chantier langwatch-et-fenetre-du-run (ticket Pipecat 5960).
    "relance_apres_outil",
    # [.mark] Voix-soniox, lot 5 bis (D11) : la liste des balises d'expression permises. Estampillee
    # RESOLUE (voir `stamp_pipeline_settings`) ; `None` = l'agent n'a rien regle et la voix n'en porte pas.
    "tts_balises_permises",
)


def stamp_pipeline_settings(
    runtime_configuration: dict,
    run_configs: dict,
    *,
    user_turn_stop_timeout: float | None = None,
    tts_config=None,
) -> dict:
    """[.mark] Record the Pipecat settings this run was actually played with.

    Same reason as the two stamps above: without it, a recorded call cannot say
    which pause, which detector or which mute strategies produced it, and an
    A/B result is an anecdote rather than a measurement.

    🔑 The EFFECTIVE values, defaults included -- not only what the client
    filled in. A run stamped with "nothing configured" would be unreadable six
    weeks later, once a patch has moved the defaults: the question is always
    "what did THIS call run with", never "what was left blank".

    ⛔ Voice calls only. The keyboard bench goes through neither the
    transcription, nor the voice, nor the turn strategies, so stamping these
    settings there would describe settings that played no part -- and a stamp
    that lies is worse than no stamp. That is why this function is called from
    the pipeline and not from ``text_chat_runner``.

    ⚠️ The idle PROMPTS themselves are deliberately not stamped: they are free
    text, they can be long, and what matters after the fact is how many times
    the agent asked before hanging up, which is.

    🚨 ``user_turn_stop_timeout`` is passed in RESOLVED, and that is not a
    detail. It is the one setting whose default depends on the mode (5 s, or
    30 s when the transcription drives the turns), so the schema leaves it
    empty -- and the screen tells people to leave it empty. Read off the
    schema like the others, it would stamp ``null`` on very nearly every call,
    which is exactly the "what was left blank" this function refuses to
    record. Two A/B branches running 5 s and 30 s would then be indis-
    tinguishable afterwards. Found by the counter-review of 2026-09-14, on the
    correction of an earlier defect.
    """
    from api.schemas.workflow_configurations import WorkflowConfigurationDefaults

    # [.mark] Voix-soniox : les reglages de l'agent tels que la VOIX les lit (mode d'envoi du texte
    # retenu, D-18, et liste des balises, D-21) : la fiche dit ce qui a ete joue, pas le seul reglage d'agent.
    resolus = run_configs_pour_la_voix(tts_config, run_configs) or run_configs
    # 🔑 Resolved through the schema, so a run stamps the same value the
    # pipeline read -- including for a key the client never touched.
    effectifs = WorkflowConfigurationDefaults.model_validate(resolus or {})
    reglages = {cle: getattr(effectifs, cle) for cle in REGLAGES_PIPECAT_ESTAMPILLES}
    # [.mark] La fiche est une liste d'objets : écrite en JSON, comme en base.
    reglages["fiche_champs"] = [
        champ.model_dump(mode="json") for champ in effectifs.fiche_champs
    ]
    if user_turn_stop_timeout is not None:
        reglages["user_turn_stop_timeout"] = user_turn_stop_timeout
    runtime_configuration["pipeline_settings"] = reglages
    return runtime_configuration


# [.mark] Orchestrateur-trois-cerveaux, lot 1: the sampling settings the Responses API has
# no field for. They ride in ``extra_body`` only when the screen sets them; the provider takes
# or ignores them, and a request with none set carries nothing.
_REGLAGES_HORS_RESPONSES = ("seed", "frequency_penalty", "presence_penalty")


def _creer_le_service_responses(
    *,
    api_key: str,
    model: str,
    base_url: str | None,
    sampling: dict | None,
    reasoning_effort: str | None,
    prompt_cache_key: str | None,
) -> MarkOpenAIResponsesLLMService:
    """[.mark] The OpenAI-compatible conversation model reached through the Responses API."""
    reglages = {"temperature": 0.1, **(sampling or {})}
    parametres: dict = {"model": model, "temperature": reglages["temperature"]}
    if "top_p" in reglages:
        parametres["top_p"] = reglages["top_p"]
    if "max_tokens" in reglages:
        parametres["max_completion_tokens"] = reglages["max_tokens"]
    if reasoning_effort:
        parametres["reasoning"] = OpenAIResponsesReasoningConfig(effort=reasoning_effort)
    hors_responses = {
        cle: reglages[cle] for cle in _REGLAGES_HORS_RESPONSES if cle in reglages
    }
    kwargs = {"base_url": base_url} if base_url else {}
    return MarkOpenAIResponsesLLMService(
        api_key=api_key,
        settings=OpenAIResponsesLLMSettings(**parametres),
        prompt_cache_key=prompt_cache_key,
        extra_body=hors_responses,
        **kwargs,
    )


@_report_service_factory_failures(ErrorSource.LLM, provider_argument=0)
def create_llm_service_from_provider(
    provider: str,
    model: str,
    api_key: str | None,
    *,
    correlation_id: str | None = None,
    base_url: str | None = None,
    endpoint: str | None = None,
    aws_access_key: str | None = None,
    aws_secret_key: str | None = None,
    aws_region: str | None = None,
    project_id: str | None = None,
    location: str | None = None,
    credentials: str | None = None,
    temperature: float | None = None,
    bill_to: str | None = None,
    usage_context: str | None = None,
    sampling: dict | None = None,
    prompt_cache_key: str | None = None,
    reasoning_effort: str | None = None,
    openai_prompt_cache_key: str | None = None,
    api: str | None = None,
):
    """Create an LLM service from explicit provider/model/api_key.

    Also used by create_llm_service which extracts these from user_config.

    Args:
        usage_context: Optional tag describing what the LLM instance is used for
            (e.g. "voicemail_detection"). Sent as request metadata by the Dograh
            provider; ignored by other providers.
        sampling: Sampling settings collected from the configuration
            (temperature, seed, max_tokens...). Empty or absent means the
            request keeps the values hardcoded below, unchanged.
        prompt_cache_key: [.mark] Mistral's prompt cache key (``cle_de_cache``).
            Used by Mistral only, ignored by every other provider (D5).
        reasoning_effort: [.mark] OpenAI-compatible provider only (lot C).
        openai_prompt_cache_key: [.mark] The same key for the OpenAI-compatible
            provider, apart so that D5 stays true: only ``create_llm_service``
            hands it on, and only when the provider's screen asks for it (lot C).
        api: [.mark] OpenAI-compatible provider only (orchestrateur-trois-cerveaux, lot 1):
            ``"responses"`` builds the Responses API service; anything else (absent
            included) builds the chat completions one, exactly as before.
    """
    # Vertex builds its endpoint from the location, so it is part of what this
    # service is, not a separate event. Resolved here to keep it on one line.
    vertex_location = (
        _google_vertex_location(location, "LLM")
        if provider == ServiceProviders.GOOGLE_VERTEX.value
        else None
    )

    logger.info(
        f"Creating LLM service: provider={provider}, model={model}"
        + (f", location={vertex_location}" if vertex_location else "")
    )

    if provider in (
        ServiceProviders.OPENAI.value,
        ServiceProviders.ATLASCLOUD.value,
    ):
        kwargs = {}
        if base_url:
            _validate_runtime_service_url(base_url, "base_url")
            kwargs["base_url"] = base_url
        # [.mark] Lot 1 d'orchestrateur-trois-cerveaux (D11, D19): the screen asks for the
        # Responses API. Every brain built here (conversation, scribe, background work)
        # follows, since they all come through this factory.
        if api == "responses" and provider == ServiceProviders.OPENAI.value:
            return _creer_le_service_responses(
                api_key=api_key,
                model=model,
                base_url=kwargs.get("base_url"),
                sampling=sampling,
                reasoning_effort=reasoning_effort,
                prompt_cache_key=openai_prompt_cache_key,
            )
        # [.mark] Lot C d'agent-leger-greffier (B7): the reasoning effort set on
        # screen wins; empty, "gpt-5" keeps its "minimal" and the others send none.
        if "gpt-5" in model:
            return DograhOpenAILLMService(
                api_key=api_key,
                settings=OpenAILLMSettings(
                    model=model,
                    extra={
                        "reasoning_effort": reasoning_effort or "minimal",
                        "verbosity": "low",
                    },
                ),
                prompt_cache_key=openai_prompt_cache_key,
                **kwargs,
            )
        # 0.1 stays the default temperature; a configured value replaces it.
        openai_settings = {"temperature": 0.1, **(sampling or {})}
        extra = {"reasoning_effort": reasoning_effort} if reasoning_effort else {}
        return DograhOpenAILLMService(
            api_key=api_key,
            settings=OpenAILLMSettings(model=model, extra=extra, **openai_settings),
            prompt_cache_key=openai_prompt_cache_key,
            **kwargs,
        )
    elif provider == ServiceProviders.MISTRAL.value:
        # Deliberately NOT routed through OpenAILLMService with a base_url:
        # MistralLLMService overrides run_function_calls to filter tool calls
        # that already have results. Mistral detects tool calls from the whole
        # message history rather than the stream, so without that override
        # every function call would execute twice.
        kwargs = {}
        if base_url:
            _validate_runtime_service_url(base_url, "base_url")
            kwargs["base_url"] = base_url
        # 0.1 stays the default temperature; a configured value replaces it.
        # Any other setting only appears here once someone has filled it in.
        mistral_settings = {"temperature": 0.1, **(sampling or {})}
        return DograhMistralLLMService(
            api_key=api_key,
            settings=MistralLLMSettings(model=model, **mistral_settings),
            prompt_cache_key=prompt_cache_key,
            **kwargs,
        )
    elif provider == ServiceProviders.GROQ.value:
        return service_borne(GroqLLMService)(
            api_key=api_key,
            settings=GroqLLMSettings(model=model, temperature=0.1),
        )
    elif provider == ServiceProviders.OPENROUTER.value:
        kwargs = {}
        if base_url:
            _validate_runtime_service_url(base_url, "base_url")
            kwargs["base_url"] = base_url
        return service_borne(OpenRouterLLMService)(
            api_key=api_key,
            settings=OpenRouterLLMSettings(model=model, temperature=0.1),
            **kwargs,
        )
    elif provider == ServiceProviders.GOOGLE.value:
        model = _migrate_deprecated_google_model(model)
        return DograhGoogleLLMService(
            api_key=api_key,
            settings=GoogleLLMSettings(
                model=model,
                temperature=0.1,
                # Pipecat executes tools; the SDK should return their calls.
                extra={"automatic_function_calling": {"disable": True}},
            ),
        )
    elif provider == ServiceProviders.GOOGLE_VERTEX.value:
        return DograhGoogleVertexLLMService(
            credentials=credentials,
            project_id=project_id,
            location=vertex_location,
            settings=GoogleVertexLLMSettings(
                model=model,
                temperature=0.1,
                extra={"automatic_function_calling": {"disable": True}},
            ),
        )
    elif provider == ServiceProviders.AZURE.value:
        if endpoint:
            _validate_runtime_service_url(endpoint, "endpoint")
        return service_borne(AzureLLMService)(
            api_key=api_key,
            endpoint=endpoint,
            settings=AzureLLMSettings(model=model, temperature=0.1),
        )
    elif provider == ServiceProviders.DOGRAH.value:
        return service_borne(DograhLLMService)(
            base_url=f"{MPS_API_URL}/api/v1/llm",
            api_key=api_key,
            correlation_id=correlation_id,
            usage_context=usage_context,
            settings=OpenAILLMSettings(model=model),
        )
    elif provider == ServiceProviders.AWS_BEDROCK.value:
        return AWSBedrockLLMService(
            aws_access_key=aws_access_key,
            aws_secret_key=aws_secret_key,
            aws_region=aws_region,
            settings=AWSBedrockLLMSettings(model=model),
        )
    elif provider == ServiceProviders.SPEACHES.value:
        base_url = base_url or "http://localhost:11434/v1"
        _validate_runtime_service_url(base_url, "base_url")
        return service_borne(SpeachesLLMService)(
            base_url=base_url,
            api_key=api_key or "none",
            settings=SpeachesLLMSettings(model=model),
        )
    elif provider == ServiceProviders.HUGGINGFACE.value:
        base_url = base_url or "https://router.huggingface.co/v1"
        _validate_runtime_service_url(base_url, "base_url")
        return service_borne(HuggingFaceLLMService)(
            api_key=api_key,
            base_url=base_url,
            bill_to=bill_to,
            settings=HuggingFaceLLMSettings(model=model, temperature=0.1),
        )
    elif provider == ServiceProviders.MINIMAX.value:
        base_url = base_url or "https://api.minimax.io/v1"
        _validate_runtime_service_url(base_url, "base_url")
        return service_borne(MiniMaxLLMService)(
            api_key=api_key,
            base_url=base_url,
            settings=MiniMaxLLMService.Settings(
                model=model,
                temperature=temperature if temperature is not None else 1.0,
            ),
        )
    elif provider == ServiceProviders.SARVAM.value:
        return service_borne(SarvamLLMService)(
            api_key=api_key,
            settings=SarvamLLMSettings(
                model=model,
                temperature=temperature if temperature is not None else 0.5,
            ),
        )
    else:
        raise HTTPException(status_code=400, detail=f"Invalid LLM provider {provider}")


@_report_service_factory_failures(ErrorSource.LLM, config_section="realtime")
def create_realtime_llm_service(user_config, audio_config: "AudioConfig"):
    """Create a realtime (speech-to-speech) LLM service that handles STT+LLM+TTS.

    These services bypass separate STT/TTS and handle audio directly via
    a bidirectional WebSocket connection. Reads from user_config.realtime.
    """
    realtime_config = user_config.realtime
    provider = realtime_config.provider
    model = realtime_config.model
    api_key = realtime_config.api_key
    voice = getattr(realtime_config, "voice", None)
    language = getattr(realtime_config, "language", None)

    vertex_location = (
        _google_vertex_location(getattr(realtime_config, "location", None), "Realtime")
        if provider == ServiceProviders.GOOGLE_VERTEX_REALTIME.value
        else None
    )

    logger.info(
        f"Creating realtime LLM service: provider={provider}, model={model}, "
        f"voice={voice}, language={language}"
        + (f", location={vertex_location}" if vertex_location else "")
    )

    if provider == ServiceProviders.OPENAI_REALTIME.value and model == "gpt-live-1":
        from api.services.pipecat.realtime.openai_live import DograhOpenAILiveLLMService

        return DograhOpenAILiveLLMService(
            api_key=api_key,
            backend_model=realtime_config.backend_model,
            settings=DograhOpenAILiveLLMService.Settings(
                model=model,
                voice=voice or "marin",
            ),
        )
    elif provider == ServiceProviders.OPENAI_REALTIME.value:
        from api.services.pipecat.realtime.openai_realtime import (
            DograhOpenAIRealtimeLLMService,
        )

        from pipecat.services.openai.realtime.events import (
            AudioConfiguration,
            AudioInput,
            AudioOutput,
            InputAudioTranscription,
            SessionProperties,
        )

        # Pin the transcription language when configured. Without it the model
        # auto-detects per utterance, which misfires on short/noisy telephony
        # audio (e.g. Portuguese transcribed as English or Chinese).
        transcription_kwargs = {}
        if language:
            transcription_kwargs["language"] = language

        return DograhOpenAIRealtimeLLMService(
            api_key=api_key,
            settings=DograhOpenAIRealtimeLLMService.Settings(
                model=model,
                session_properties=SessionProperties(
                    audio=AudioConfiguration(
                        input=AudioInput(
                            transcription=InputAudioTranscription(
                                **transcription_kwargs
                            ),
                        ),
                        output=AudioOutput(
                            voice=voice or "alloy",
                        ),
                    ),
                ),
            ),
        )
    elif provider == ServiceProviders.GROK_REALTIME.value:
        from api.services.pipecat.realtime.grok_realtime import (
            DograhGrokRealtimeLLMService,
        )

        from pipecat.services.xai.realtime.events import (
            AudioConfiguration,
            AudioInput,
            InputAudioTranscription,
            SessionProperties,
        )

        grok_voice = voice or "ara"
        if grok_voice.lower() in {"ara", "rex", "sal", "eve", "leo"}:
            grok_voice = grok_voice.lower()

        return DograhGrokRealtimeLLMService(
            api_key=api_key,
            settings=DograhGrokRealtimeLLMService.Settings(
                model=model,
                session_properties=SessionProperties(
                    voice=grok_voice,
                    audio=AudioConfiguration(
                        input=AudioInput(
                            transcription=InputAudioTranscription(),
                        ),
                    ),
                ),
            ),
        )
    elif provider == ServiceProviders.ULTRAVOX_REALTIME.value:
        from api.services.pipecat.realtime.ultravox_realtime import (
            DograhUltravoxOneShotInputParams,
            DograhUltravoxRealtimeLLMService,
        )

        return DograhUltravoxRealtimeLLMService(
            params=DograhUltravoxOneShotInputParams(
                api_key=api_key,
                model=model,
                voice=voice,
                output_medium="voice",
            ),
            settings=DograhUltravoxRealtimeLLMService.Settings(
                model=model,
                output_medium="voice",
            ),
        )
    elif provider == ServiceProviders.AWS_NOVA_SONIC.value:
        from api.services.pipecat.realtime.aws_nova_sonic import (
            DograhAWSNovaSonicLLMService,
        )

        from pipecat.services.aws.nova_sonic.llm import AudioConfig as NovaAudioConfig

        return DograhAWSNovaSonicLLMService(
            secret_access_key=realtime_config.aws_secret_key,
            access_key_id=realtime_config.aws_access_key,
            session_token=realtime_config.aws_session_token or None,
            region=realtime_config.aws_region,
            audio_config=NovaAudioConfig(
                input_sample_rate=audio_config.transport_in_sample_rate,
                output_sample_rate=audio_config.transport_out_sample_rate,
            ),
            settings=DograhAWSNovaSonicLLMService.Settings(
                model=model,
                voice=voice or "matthew",
                endpointing_sensitivity=realtime_config.endpointing_sensitivity,
                temperature=realtime_config.temperature,
                max_tokens=realtime_config.max_tokens,
                top_p=realtime_config.top_p,
            ),
        )
    elif provider == ServiceProviders.GOOGLE_REALTIME.value:
        from api.services.pipecat.realtime.gemini_live import (
            DograhGeminiLiveLLMService,
        )

        # Gemini Live enables input/output audio transcription by default
        # in its _connect() method — no need to configure it explicitly.
        settings_kwargs = {
            "model": model,
            "voice": voice or "Puck",
        }
        if language:
            settings_kwargs["language"] = language
        return DograhGeminiLiveLLMService(
            api_key=api_key,
            settings=DograhGeminiLiveLLMService.Settings(**settings_kwargs),
        )
    elif provider == ServiceProviders.GOOGLE_VERTEX_REALTIME.value:
        from api.services.pipecat.realtime.gemini_live_vertex import (
            DograhGeminiLiveVertexLLMService,
        )

        project_id = getattr(realtime_config, "project_id", None)
        credentials = getattr(realtime_config, "credentials", None)

        settings_kwargs = {
            "model": model,
            "voice": voice or "Charon",
        }
        if language:
            settings_kwargs["language"] = language
        return DograhGeminiLiveVertexLLMService(
            credentials=credentials,
            project_id=project_id,
            location=vertex_location,
            settings=DograhGeminiLiveVertexLLMService.Settings(**settings_kwargs),
        )
    elif provider == ServiceProviders.AZURE_REALTIME.value:
        from api.services.pipecat.realtime.azure_realtime import (
            DograhAzureRealtimeLLMService,
        )

        from pipecat.services.openai.realtime.events import (
            AudioConfiguration,
            AudioInput,
            AudioOutput,
            InputAudioTranscription,
            SessionProperties,
        )

        endpoint = getattr(realtime_config, "endpoint", None) or ""
        if not endpoint:
            raise HTTPException(
                status_code=400,
                detail="Azure Realtime requires an endpoint.",
            )
        _validate_runtime_service_url(endpoint, "endpoint")
        api_version = getattr(realtime_config, "api_version", None) or "v1"
        parsed_endpoint = urlparse(endpoint)
        if api_version == "v1":
            # Azure's GA Realtime API uses the deployment name as `model` and
            # deliberately has no date-based api-version query parameter.
            path = "/openai/v1/realtime"
            query = urlencode({"model": model})
        else:
            # Preserve explicitly configured preview deployments while users
            # migrate. Microsoft deprecated this protocol on April 30, 2026.
            path = "/openai/realtime"
            query = urlencode({"api-version": api_version, "deployment": model})
        wss_url = urlunparse(
            (
                "wss",
                parsed_endpoint.netloc,
                path,
                "",
                query,
                "",
            )
        )
        return DograhAzureRealtimeLLMService(
            api_key=api_key,
            base_url=wss_url,
            settings=DograhAzureRealtimeLLMService.Settings(
                model=model,
                session_properties=SessionProperties(
                    audio=AudioConfiguration(
                        input=AudioInput(
                            transcription=InputAudioTranscription(),
                        ),
                        output=AudioOutput(
                            voice=voice or "alloy",
                        ),
                    ),
                ),
            ),
        )
    else:
        raise HTTPException(
            status_code=400, detail=f"Invalid realtime LLM provider {provider}"
        )


def create_llm_service(
    user_config,
    correlation_id: str | None = None,
    usage_context: str | None = None,
    prompt_cache_key: str | None = None,
):
    """Create and return appropriate LLM service based on user configuration.

    ``prompt_cache_key`` [.mark]: handed on to Mistral, and to the
    OpenAI-compatible provider when its screen asks for it; every other
    provider is built exactly as before, whatever is passed.
    """
    provider = user_config.llm.provider
    model = user_config.llm.model
    api_key = user_config.llm.api_key

    kwargs = {}
    if provider in (
        ServiceProviders.OPENAI.value,
        ServiceProviders.ATLASCLOUD.value,
    ):
        kwargs["base_url"] = user_config.llm.base_url
        # [.mark] Lot C d'agent-leger-greffier: what the OpenAI screen declares
        # (Atlas Cloud declares none of it, so its request stays as before).
        kwargs["sampling"] = collect_sampling_settings(
            user_config.llm, OPENAI_SAMPLING_FIELDS
        )
        kwargs["reasoning_effort"] = getattr(user_config.llm, "reasoning_effort", None)
        if _envoie_la_cle_de_cache(user_config.llm):
            kwargs["openai_prompt_cache_key"] = prompt_cache_key
        # [.mark] Lot 1 d'orchestrateur-trois-cerveaux: the API of the provider (Atlas Cloud
        # declares none, so it stays on chat completions).
        kwargs["api"] = getattr(user_config.llm, "api", None)
    elif provider == ServiceProviders.MISTRAL.value:
        kwargs["base_url"] = user_config.llm.base_url
        kwargs["sampling"] = collect_sampling_settings(
            user_config.llm, MISTRAL_SAMPLING_FIELDS
        )
        kwargs["prompt_cache_key"] = prompt_cache_key
    elif provider == ServiceProviders.OPENROUTER.value:
        kwargs["base_url"] = user_config.llm.base_url
    elif provider == ServiceProviders.AZURE.value:
        kwargs["endpoint"] = user_config.llm.endpoint
    elif provider == ServiceProviders.SPEACHES.value:
        kwargs["base_url"] = user_config.llm.base_url
    elif provider == ServiceProviders.HUGGINGFACE.value:
        kwargs["base_url"] = user_config.llm.base_url
        kwargs["bill_to"] = user_config.llm.bill_to
    elif provider == ServiceProviders.AWS_BEDROCK.value:
        kwargs["aws_access_key"] = user_config.llm.aws_access_key
        kwargs["aws_secret_key"] = user_config.llm.aws_secret_key
        kwargs["aws_region"] = user_config.llm.aws_region
    elif provider == ServiceProviders.GOOGLE_VERTEX.value:
        kwargs["project_id"] = user_config.llm.project_id
        kwargs["location"] = user_config.llm.location
        kwargs["credentials"] = user_config.llm.credentials
    elif provider == ServiceProviders.MINIMAX.value:
        kwargs["base_url"] = user_config.llm.base_url
        kwargs["temperature"] = user_config.llm.temperature
    elif provider == ServiceProviders.SARVAM.value:
        kwargs["temperature"] = user_config.llm.temperature

    # [.mark] Lot 0 bis (D17) : la case « saisie libre » du cerveau.
    with _adresse_libre_de(user_config.llm):
        llm = create_llm_service_from_provider(
            provider,
            model,
            api_key,
            correlation_id=correlation_id,
            usage_context=usage_context,
            **kwargs,
        )
    # [.mark] agent-facon-tala (C1) : le texte du cerveau est nettoyé pour TOUT fournisseur de conversation.
    # Chantier Partie 1, lot 6 (D51) : une nouvelle tentative au plus et un délai par passe (posés à la création du client, voir ``borne_du_tour``).
    return couvrir_le_cerveau(llm)


def create_llm_service_with_model_override(
    user_config: "EffectiveAIModelConfiguration",
    model_override: str | None,
    correlation_id: str | None = None,
    usage_context: str | None = None,
):
    """Create an LLM service with an optional model override.

    The copied configuration is delegated to ``create_llm_service`` so provider-
    specific settings continue to be extracted in one place.
    """
    if model_override is None:
        return create_llm_service(
            user_config,
            correlation_id=correlation_id,
            usage_context=usage_context,
        )

    if user_config.llm is None:
        raise ValueError("Cannot override the model without an LLM configuration")

    llm_config = user_config.llm.model_copy(update={"model": model_override})
    overridden_config = user_config.model_copy(update={"llm": llm_config})
    return create_llm_service(
        overridden_config,
        correlation_id=correlation_id,
        usage_context=usage_context,
    )
