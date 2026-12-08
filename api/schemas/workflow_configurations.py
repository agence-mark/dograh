import re
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from api.constants import (
    MAX_TEXT_CHAT_INACTIVITY_TIMEOUT_SECONDS,
    MIN_TEXT_CHAT_INACTIVITY_TIMEOUT_SECONDS,
    TEXT_CHAT_INACTIVITY_TIMEOUT_SECONDS,
)
from api.schemas.fiche_agent import ChampFiche, verifier_champs
from api.schemas.phrases_du_code import MAX_REGLES, ReglePhrase, verifier_regles
from api.schemas.publication import Publication
from api.schemas.securite_conversation import SecuriteConversation
from api.schemas.organization_preferences import AdresseEtablissement


def _classe_llm(fournisseur: object):
    """[.mark] La déclaration du modèle de conversation d'un fournisseur, ou ``None``
    (fournisseur absent ou inconnu : refusé plus bas, en le nommant)."""
    if not isinstance(fournisseur, str) or not fournisseur:
        return None
    from api.services.configuration.registry import REGISTRY, ServiceType

    for cle, classe in REGISTRY[ServiceType.LLM].items():
        if str(getattr(cle, "value", cle)) == fournisseur:
            return classe
    return None


def _valider_reglages_du_fournisseur(
    classe, bloc: dict, deja_verifies: set, bloc_nom: str = "greffier_llm"
) -> None:
    """[.mark] Chaque réglage du bloc du greffier, validé par le champ que le
    fournisseur déclare (type, bornes, liste fermée) : un mauvais enregistrement est
    refusé (422), jamais lu comme un greffier inutilisable au moment de l'appel.
    Une valeur vide veut dire « celle de la conversation »."""
    from pydantic import TypeAdapter, ValidationError

    for nom, valeur in bloc.items():
        if nom in deja_verifies or valeur is None or valeur == "":
            continue
        champ = classe.model_fields[nom]
        try:
            type_du_champ = (
                Annotated[champ.annotation, *champ.metadata]
                if champ.metadata
                else champ.annotation
            )
            TypeAdapter(type_du_champ).validate_python(
                valeur, strict=isinstance(valeur, bool)
            )
        except ValidationError as erreur:
            raise ValueError(
                f"{bloc_nom}.{nom}: {erreur.errors()[0].get('msg', 'invalid')}"
            ) from None


def _bloc_de_modele_valide(
    value: dict | None, bloc_nom: str, booleens_en_plus: tuple[str, ...] = ()
) -> dict | None:  # noqa: C901
    """[.mark] Un bloc de modèle au format d'une surcharge (``greffier_llm``, et depuis le lot 4
    d'orchestrateur-trois-cerveaux ``travail_llm``) : les champs de texte restent du texte, donc un
    mauvais enregistrement est refusé (422) plutôt que lu comme un cerveau inutilisable pendant
    l'appel. ``booleens_en_plus`` : des cases du bloc qui ne sont pas des réglages du fournisseur
    (lot 5 bis : ``format_garanti`` du greffier), vraies ou fausses, jamais autre chose."""
    if value is None:
        return None
    # Revue du 04/10 : seulement ce que la modale montre (un réglage se voit
    # à l'écran), et la clé en texte (un objet ferait lever le masquage).
    # [.mark] Lot C d'agent-leger-greffier (D9) : la modale montre désormais le
    # formulaire généré du fournisseur NOMMÉ dans le bloc ; ses champs (adresse,
    # réglages) sont donc acceptés, chacun validé par la déclaration du fournisseur.
    # Sans fournisseur nommé, seuls les quatre de toujours.
    base = {"provider", "model", "temperature", "api_key"}
    classe = _classe_llm(value.get("provider"))
    permis = base | set(booleens_en_plus) | (
        set(classe.model_fields) if classe is not None else set()
    )
    inconnues = sorted(set(value) - permis)
    if inconnues:
        raise ValueError(
            f"{bloc_nom} accepts provider, model, temperature, api_key and the "
            f"settings of the provider it names, not {', '.join(inconnues)}"
        )
    for cle in booleens_en_plus:
        if cle in value and value[cle] is not None and not isinstance(value[cle], bool):
            raise ValueError(f"{bloc_nom}.{cle} must be true or false")
    if classe is not None:
        _valider_reglages_du_fournisseur(
            classe, value, base | set(booleens_en_plus), bloc_nom
        )
    for cle in ("provider", "model", "api_key"):
        if cle in value and value[cle] is not None and not isinstance(value[cle], str):
            raise ValueError(f"{bloc_nom}.{cle} must be text")
    temperature = value.get("temperature")
    if temperature is not None and (
        isinstance(temperature, bool) or not isinstance(temperature, (int, float))
    ):
        raise ValueError(f"{bloc_nom}.temperature must be a number")
    fournisseur = value.get("provider")
    if fournisseur:
        from api.services.configuration.registry import ServiceProviders

        connus = {p.value for p in ServiceProviders}
        if fournisseur not in connus:
            raise ValueError(
                f"{bloc_nom}.provider '{fournisseur}' is unknown: "
                f"use one of {', '.join(sorted(connus))}"
            )
    return value


# [.mark] D5 (03/11) : 600 s, ce que l'aide de l'écran a toujours dit ; code, écran et aide disent la même chose.
DEFAULT_MAX_CALL_DURATION_SECONDS = 600
# Hard ceiling on configurable call duration. Must stay <= the concurrency
# rate limiter's stale_call_timeout (20 min): a call running past that has
# its slot purged as stale and the org concurrency limit under-counts.
MAX_CALL_DURATION_SECONDS = 1200
DEFAULT_MAX_USER_IDLE_TIMEOUT_SECONDS = 10.0
DEFAULT_SMART_TURN_STOP_SECS = 2.0
DEFAULT_TURN_START_STRATEGY = "default"
DEFAULT_TURN_START_MIN_WORDS = 3
DEFAULT_TURN_STOP_STRATEGY = "transcription"
DEFAULT_CONTEXT_COMPACTION_ENABLED = False

# [.mark] Pipecat settings this fork exposes on the agent.
#
# 🔒 Every default below reproduces the value hardcoded in the pipeline TODAY.
# An agent that fills in nothing is built exactly as it was before this patch.
# The A/B benches choose the values; a later patch moves the defaults.
#
# ⛔ The markdown filter is not installed today, so its default is OFF -- even
# though asterisks read aloud are the very reason it is exposed. Turning it on
# for everyone would be choosing a value, which is not this patch's job: it is
# turned on per agent, starting with the bench agent.
DEFAULT_TTS_MARKDOWN_FILTER_ENABLED = False

# --- Turn taking -----------------------------------------------------------
#
# 🔑 These constants are the SINGLE source of the values the pipeline runs
# with: `run_pipeline.py` reads them, and carries no literal of its own any
# more. Before this patch each of them was a literal in the pipeline, or a
# Pipecat default nobody had ever looked at.
#
# ⚠️ Their values are Pipecat's current defaults, copied here on purpose
# rather than imported. `test_reglages_pipecat_tour_de_parole.py` compares the
# two, so the day a Pipecat upgrade moves a default the test goes red and the
# change gets decided rather than absorbed in silence.
DEFAULT_USER_SPEECH_TIMEOUT = 0.6
DEFAULT_TURN_WAIT_FOR_TRANSCRIPT = True
DEFAULT_TURN_START_USE_INTERIM = True
DEFAULT_VAD_CONFIDENCE = 0.7
DEFAULT_VAD_START_SECS = 0.2
DEFAULT_VAD_STOP_SECS = 0.2
DEFAULT_VAD_MIN_VOLUME = 0.6
DEFAULT_SMART_TURN_PRE_SPEECH_MS = 500.0
DEFAULT_SMART_TURN_MAX_DURATION_SECS = 8.0
DEFAULT_AUDIO_IDLE_TIMEOUT = 1.0
DEFAULT_FILTER_INCOMPLETE_USER_TURNS = False
DEFAULT_INCOMPLETE_SHORT_TIMEOUT = 5.0
DEFAULT_INCOMPLETE_LONG_TIMEOUT = 10.0
# [.mark] Lot 3 de cloture-code (22/10) : la relance d'un tour vide de Pipecat 1.12
# (`EmptyUserTurnConfig`), active par défaut chez Pipecat, éteinte chez nous.
DEFAULT_RELANCE_TOUR_VIDE = False
# 🔒 No filter, which is today's behaviour. RNNoise is installed but off:
# a noise filter can get in the transcription's way as easily as it helps,
# and that is judged on a real phone line.
DEFAULT_AUDIO_IN_NOISE_FILTER = "none"

# --- Transcription ----------------------------------------------------------
#
# 🔒 Off, which is today's behaviour: the model reads the transcript as the
# transcription service wrote it. Turned on per agent (decision of 2026-09-15).
DEFAULT_CONVERSION_NOMBRES_TRANSCRIPTION = False
# ⚠️ ON, unlike the switch above (decision D5 of 2026-09-16): it only acts at
# steps that collect a `commune` or `adresse…` variable, and it was decided for
# every agent, so an agent that never collects a town is unaffected.
DEFAULT_VERIFICATION_COMMUNES = True
# [.mark] The sounds (espeak-ng) are on by default: they are what the fork runs
# on today. The two switches (L18) exist to measure what they bring, without
# touching the code (off = the mode already used when the library is absent).
DEFAULT_SONS_COMMUNES = True
DEFAULT_SONS_LEXIQUE = True
# [.mark] Module Restauration, lot 4: the closed-list search. On by default like the other modules (a module an agent does not
# carry has no tool, so the switch changes nothing for it). The sound layer is on (local, nothing costly); the meaning layer is
# OFF by default (it asks a model) and only ever PROPOSES, never retains. The two thresholds are build settings of .mark.
DEFAULT_RECHERCHE_DANS_UNE_LISTE = True
DEFAULT_RECHERCHE_LISTE_SEUIL_RETENU = 0.90
DEFAULT_RECHERCHE_LISTE_SEUIL_AMBIGU = 0.72
DEFAULT_RECHERCHE_LISTE_SON = True
DEFAULT_RECHERCHE_LISTE_SENS = False
# [.mark] Module Restauration, lot 5: the order on a catalogue (module « Commande », a common mechanism). On by default like the other
# modules (an agent without its tools is not touched). Build settings of .mark: the zone before the items when the mode needs one,
# the two-step reading, one extra-sale offer per call, free notes on a line, and the price rule of a half-and-half item (T-06).
DEFAULT_COMMANDE_SUR_CATALOGUE = True
DEFAULT_COMMANDE_ORDRE_IMPOSE = True
DEFAULT_COMMANDE_RELECTURE_DEUX_TEMPS = True
DEFAULT_COMMANDE_VENTE_EN_PLUS = True
DEFAULT_COMMANDE_NOTES_LIBRES = True
DEFAULT_COMMANDE_MOITIES_PRIX = "plus_chere"
# Lot 7 (T-08, Evan 13/11): how many times the agent speaks of a discount of its own accord per call (a caller's question is always answered).
DEFAULT_COMMANDE_MENTIONS_DE_REMISE = 1
# Lot 7b (M6) : combien de fois la même chose se redit avant la sortie (message à l'équipe), UNE clé par métier ; ces valeurs sont les seules, le code les lit ici.
DEFAULT_COMMANDE_FOIS_AVANT_LA_SORTIE = 3
DEFAULT_RESERVATION_FOIS_AVANT_LA_SORTIE = 2
DEFAULT_RESERVATION_BOUCLE_FOIS_AVANT_LA_SORTIE = 3  # la même chose redite sans que la réservation avance : 3, comme la commande
# [.mark] Q11 of the plan adresses-et-epellation (Evan, 2026-09-22): both ON by
# default. The street check only acts at the steps that already trigger the town
# check, and the spelling reader only reports what a caller actually spelled —
# neither changes an agent that meets neither case.
DEFAULT_VERIFICATION_VOIES = True
DEFAULT_LECTURE_EPELLATION = True
# [.mark] The trade vocabulary is on by default (L2): an organization that filled
# one wants every agent to use it; the switch is there to measure without it.
DEFAULT_LEXIQUE_METIER = True
# 🔒 The rule written in the code until 2026-09-17, now a setting: a client
# whose variable is called `ville` or `lieu_chantier` gets the check without a
# patch. Absent, null or blank = this value, so no existing agent changes.
DEFAULT_VARIABLES_COMMUNE = "commune, commune_*, adresse*"
# One name: letters, digits, `_` or `-`, with an optional final `*` meaning
# "every name that starts with". A lone `*` would match every step, and « a* »
# every variable starting with « a » (review of 2026-09-17): at least 3
# characters before the `*`.
_NOM_VARIABLE_COMMUNE = re.compile(r"^(?:[\w-]+|[\w-]{3,}\*)$")


# [.mark] Same kind of setting for the reference reader (plan fiche-au-fil-de-leau,
# lot 2, D9). 🔒 Reproduces the rule written in the code until then: a variable
# whose name starts with `reference`.
DEFAULT_VARIABLES_REFERENCE = "reference*"

# [.mark] Chantier l-agent-collegue, L7 (plan qualite-des-donnees, QD1): the fields recognised by
# their NAME for the record's check and the phone read during the call. Same grammar as above.
DEFAULT_VARIABLES_TELEPHONE = "telephone*, tel_*, portable*, numero_telephone*, rappel_numero*"
DEFAULT_VARIABLES_CODE_POSTAL = "code_postal*, cp_*"
DEFAULT_VARIABLES_COURRIEL = "email*, courriel*, mail*"
DEFAULT_VARIABLES_DATE = "date*"
VARIABLES_RECONNUES = {
    "variables_telephone": DEFAULT_VARIABLES_TELEPHONE,
    "variables_code_postal": DEFAULT_VARIABLES_CODE_POSTAL,
    "variables_courriel": DEFAULT_VARIABLES_COURRIEL,
    "variables_date": DEFAULT_VARIABLES_DATE,
}


def decouper_variables_commune(
    valeur: str | None, defaut: str = DEFAULT_VARIABLES_COMMUNE
) -> tuple[str, ...]:
    """``"Ville, adresse*"`` -> ``("ville", "adresse*")``. Blank -> the default.

    Case and spaces around a name do not count, empty items (a trailing comma)
    are ignored. ⛔ Raises ``ValueError`` naming the first invalid name.
    """
    if valeur is None or not valeur.strip():
        valeur = defaut
    noms = tuple(nom.strip().lower() for nom in valeur.split(",") if nom.strip())
    for nom in noms:
        if not _NOM_VARIABLE_COMMUNE.match(nom):
            raise ValueError(
                f"'{nom}' is not a variable name. Use letters, digits, _ or -, "
                "separated by commas; a * is allowed only at the end of a name, after at least 3 characters."
            )
    return noms


# --- Opening hours ----------------------------------------------------------
#
# 🔒 Empty, which is today's behaviour: nothing is computed and nothing is
# injected into the call context (decision D6 of 2026-09-15).
DEFAULT_HORAIRES_OUVERTURE = None

# --- Business address -------------------------------------------------------
#
# 🔒 Empty: the agent uses its organization's address (decision D2 of
# 2026-09-16), and without one nothing is injected.
DEFAULT_ADRESSE_ETABLISSEMENT = None

# --- Idle prompts ----------------------------------------------------------
#
# ⚠️ These two texts are the ones the pipeline sends TODAY, in English, copied
# verbatim. They are INSTRUCTIONS handed to the model, not sentences spoken as
# written: the model answers in the caller's language.
DEFAULT_USER_IDLE_PROMPT = (
    "The user has been quiet. Politely and briefly ask if they're still there "
    "in the language that the user has been speaking so far."
)
DEFAULT_USER_IDLE_GOODBYE_PROMPT = (
    "The user has been quiet. We will be disconnecting the call now. Wish them "
    "a good day in the language that the user has been speaking so far."
)
# One prompt, then the goodbye and the hang-up: today's behaviour.
DEFAULT_USER_IDLE_MAX_PROMPTS = 1

# --- Voice ------------------------------------------------------------------
#
# 🚨 Measured on 2026-09-14, and it changes what this lot could expose:
# ``silence_time_s=1.0`` is passed on sixteen of the seventeen voice branches
# and has NO EFFECT AT ALL. Pipecat only pushes that silence when
# ``push_silence_after_stop`` is True, and nothing in Dograh -- or in Pipecat
# itself -- ever sets it. So the duration alone would be a setting that does
# nothing: worse than no setting, because someone would raise it, hear no
# change, and stop trusting the screen.
#
# 🔒 The switch is therefore exposed WITH the duration, and it is OFF by
# default -- which is exactly today's behaviour, since the silence is not
# pushed today either.
DEFAULT_TTS_PUSH_SILENCE_AFTER_STOP = False
DEFAULT_TTS_SILENCE_TIME_S = 1.0
DEFAULT_TTS_TEXT_AGGREGATION_MODE = "sentence"

# --- Muting the caller's microphone -----------------------------------
#
# The three that run today, and the two Pipecat offers that Dograh never
# built. 🔒 Defaults reproduce today exactly: three on, two off.
DEFAULT_MUTE_UNTIL_FIRST_BOT_COMPLETE = True
DEFAULT_MUTE_DURING_FUNCTION_CALL = True
DEFAULT_MUTE_ENGINE_CALLBACK = True
DEFAULT_MUTE_FIRST_SPEECH = False
DEFAULT_MUTE_ALWAYS = False
# [.mark] Decisions of Evan, 25/09/2026 (upstream rise to 4e6cb22b), E1 and E2.
DEFAULT_ACCUEIL_INTERRUPTIBLE = False
DEFAULT_ACCUEIL_MOTS_MINIMUM = 2
DEFAULT_RACCROCHAGE_SILENCE_AGENT_S = 35.0
MAX_CALL_DISPOSITIONS = 50
MAX_CALL_DISPOSITION_CODE_LENGTH = 64
MAX_CALL_DISPOSITION_DESCRIPTION_LENGTH = 1_000
MAX_CALL_DISPOSITION_DESCRIPTIONS_TOTAL_LENGTH = 4_000


class CallDispositionOption(BaseModel):
    """One business outcome the terminal classifier may select."""

    code: str = Field(
        min_length=1,
        max_length=MAX_CALL_DISPOSITION_CODE_LENGTH,
        pattern=r"^[A-Za-z][A-Za-z0-9_-]*$",
        description="Stable code recorded when this outcome is selected.",
    )
    description: str = Field(
        min_length=1,
        max_length=MAX_CALL_DISPOSITION_DESCRIPTION_LENGTH,
        description="Business criteria for selecting this disposition.",
    )

    @field_validator("code", "description", mode="before")
    @classmethod
    def strip_text(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


DEFAULT_CALL_DISPOSITION_OPTIONS: tuple[CallDispositionOption, ...] = (
    CallDispositionOption(
        code="qualified",
        description="The call achieved the workflow's primary goal.",
    ),
    CallDispositionOption(
        code="not_interested",
        description="The person clearly declined the offer or said they are not interested.",
    ),
    CallDispositionOption(
        code="wrong_number",
        description="The call reached the wrong person or an incorrect phone number.",
    ),
    CallDispositionOption(
        code="voicemail_detected",
        description="The call reached voicemail or an answering machine instead of a person.",
    ),
    CallDispositionOption(
        code="do_not_call",
        description="The person explicitly asked not to be contacted again.",
    ),
    CallDispositionOption(
        code="callback_requested",
        description="The person asked to be contacted again at a later time.",
    ),
)


def get_default_call_disposition_options() -> list[CallDispositionOption]:
    """Return fresh copies of the built-in terminal outcome catalog."""
    return [option.model_copy(deep=True) for option in DEFAULT_CALL_DISPOSITION_OPTIONS]


class ExternalPBXFieldMapping(BaseModel):
    """Map one gathered-context value to a provider-native field."""

    context_path: str = Field(min_length=1, max_length=255)
    destination_field: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$")

    @field_validator("context_path", mode="before")
    @classmethod
    def strip_context_path(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("destination_field", mode="before")
    @classmethod
    def strip_destination_field(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


# Extra lead fields to capture from the inbound INVITE, named without the
# provider's header prefix (``first_name`` -> ``X-VICIDIAL-first_name``). Each
# entry costs one ARI round trip during call setup, so the set is configured
# explicitly per workflow rather than enumerated off the INVITE.
MAX_EXTERNAL_PBX_LEAD_HEADERS = 50

ExternalPBXLeadHeader = Annotated[
    str, StringConstraints(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
]


class AmbientNoiseConfigurationDefaults(BaseModel):
    model_config = ConfigDict(extra="allow")

    enabled: bool = False
    volume: float = 0.3


class WorkflowConfigurationDefaults(BaseModel):
    model_config = ConfigDict(extra="allow")

    @model_validator(mode="before")
    @classmethod
    def _treat_null_as_unset(cls, data):
        # Stored configs (and older clients) carry explicit JSON nulls for
        # keys the user never configured; dropping them lets the field
        # defaults apply instead of failing validation.
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if v is not None}
        return data

    ambient_noise_configuration: AmbientNoiseConfigurationDefaults = Field(
        default_factory=AmbientNoiseConfigurationDefaults
    )
    max_call_duration: int = Field(
        default=DEFAULT_MAX_CALL_DURATION_SECONDS,
        gt=0,
        le=MAX_CALL_DURATION_SECONDS,
    )
    max_user_idle_timeout: float = DEFAULT_MAX_USER_IDLE_TIMEOUT_SECONDS
    smart_turn_stop_secs: float = DEFAULT_SMART_TURN_STOP_SECS
    turn_start_strategy: Literal["default", "min_words"] = DEFAULT_TURN_START_STRATEGY
    turn_start_min_words: int = DEFAULT_TURN_START_MIN_WORDS
    turn_stop_strategy: Literal["transcription", "turn_analyzer"] = (
        DEFAULT_TURN_STOP_STRATEGY
    )
    dictionary: str = ""
    context_compaction_enabled: bool = DEFAULT_CONTEXT_COMPACTION_ENABLED
    # --- Turn taking. Every default reproduces today's behaviour. ---
    #
    # ⚠️ These settings have no effect when the transcription service drives
    # the turns itself (Deepgram Flux, Cartesia ink-2) or in realtime mode:
    # the pipeline does not build these strategies at all. The screen hides
    # the whole section in that case rather than showing values that play no
    # part.
    user_speech_timeout: float = Field(
        default=DEFAULT_USER_SPEECH_TIMEOUT,
        gt=0,
        le=10,
        description=(
            "Seconds the caller may pause before the agent takes the floor. "
            "The single setting that most decides whether the agent cuts "
            "people off or leaves a silence. Pipecat has never had a screen "
            "for it: 0.6 s is its own default, chosen by nobody here."
        ),
    )
    stt_ttfs_p99_latency: float | None = Field(
        default=None,
        gt=0,
        le=10,
        description=(
            "Seconds the pipeline allows the transcription to deliver its "
            "final text after the caller stops. Empty means the value Pipecat "
            "measured for the provider (0.35 s for Deepgram). ⚠️ That "
            "measurement was taken with a voice detector set to 0.2 s: change "
            "the detector below without this, and the end of turn is wrong."
        ),
    )
    user_turn_stop_timeout: float | None = Field(
        default=None,
        gt=0,
        le=60,
        description=(
            "Hard ceiling on the wait for a transcript before the turn ends "
            "anyway. Empty means the value the pipeline picks for this agent: "
            "5 s normally, 30 s when the transcription service drives the "
            "turns itself. ⛔ This setting has TWO defaults, not one -- "
            "writing 5 s into it silently cuts a Flux agent from 30 s to 5 s."
        ),
    )
    turn_wait_for_transcript: bool = Field(
        default=DEFAULT_TURN_WAIT_FOR_TRANSCRIPT,
        description=(
            "Require at least one transcript before ending the caller's turn. "
            "Turn it off and the agent answers on silence alone, faster but "
            "on nothing that was understood."
        ),
    )
    turn_start_use_interim: bool = Field(
        default=DEFAULT_TURN_START_USE_INTERIM,
        description=(
            "Let partial transcripts, not just final ones, confirm that the "
            "caller has started speaking."
        ),
    )
    # ⚠️ Silero's own bounds: confidence and min_volume are normalised 0-1.
    # ⛔ The two durations carry no bound at the source; the wide range below
    # is ours and is flagged as such in the description rather than passed off
    # as Pipecat's.
    vad_confidence: float = Field(
        default=DEFAULT_VAD_CONFIDENCE,
        ge=0,
        le=1,
        description=(
            "How sure the voice detector must be that it is hearing speech. "
            "Higher misses quiet speech; lower takes background noise for a "
            "caller."
        ),
    )
    vad_start_secs: float = Field(
        default=DEFAULT_VAD_START_SECS,
        gt=0,
        le=5,
        description=(
            "Seconds of sound before the detector calls it speech. Range is "
            "ours: Pipecat sets no bound."
        ),
    )
    vad_stop_secs: float = Field(
        default=DEFAULT_VAD_STOP_SECS,
        gt=0,
        le=5,
        description=(
            "Seconds of silence before the detector calls the speech over. "
            "⚠️ Tied to the transcription latency above, which was measured "
            "at 0.2 s. Range is ours: Pipecat sets no bound."
        ),
    )
    vad_min_volume: float = Field(
        default=DEFAULT_VAD_MIN_VOLUME,
        ge=0,
        le=1,
        description="Volume below which sound is not considered speech.",
    )
    smart_turn_pre_speech_ms: float = Field(
        default=DEFAULT_SMART_TURN_PRE_SPEECH_MS,
        ge=0,
        le=5000,
        description=(
            "Milliseconds of audio kept before the caller starts speaking, "
            "for the Smart Turn model. Only used when end of turn is set to "
            "Smart Turn."
        ),
    )
    smart_turn_max_duration_secs: float = Field(
        default=DEFAULT_SMART_TURN_MAX_DURATION_SECS,
        gt=0,
        le=60,
        description=(
            "Longest audio segment the Smart Turn model examines. Only used "
            "when end of turn is set to Smart Turn."
        ),
    )
    audio_idle_timeout: float = Field(
        default=DEFAULT_AUDIO_IDLE_TIMEOUT,
        ge=0,
        le=30,
        description=(
            "Seconds without any audio at all before the caller is considered "
            "to have stopped speaking, for instance if they mute their "
            "microphone mid-sentence. 0 disables it."
        ),
    )
    # ⚠️ DEPRECATED UPSTREAM since Pipecat 1.2.0, removed in 2.0.0
    # (`llm_response_universal.py`). Exposed anyway, because it is off by
    # default and an A/B may still want to try it -- but it will disappear on
    # a version bump, taking the two timeouts below with it. Written here so
    # that day is a decision and not a surprise. Raised by the review of
    # 2026-09-14; tracked as question n° 131.
    filter_incomplete_user_turns: bool = Field(
        default=DEFAULT_FILTER_INCOMPLETE_USER_TURNS,
        description=(
            "Ask the model itself whether the caller has finished their "
            "sentence. ⚠️ Off by default: it costs one extra model call per "
            "turn, it has not been checked against Mistral, and its follow-up "
            "prompts are in English in Pipecat. ⚠️ Deprecated upstream: it "
            "will disappear on a Pipecat major upgrade."
        ),
    )
    incomplete_short_timeout: float = Field(
        default=DEFAULT_INCOMPLETE_SHORT_TIMEOUT,
        gt=0,
        le=60,
        description=(
            "Seconds before prompting when the model judged the caller was "
            "cut off mid-sentence. Only used when the setting above is on."
        ),
    )
    incomplete_long_timeout: float = Field(
        default=DEFAULT_INCOMPLETE_LONG_TIMEOUT,
        gt=0,
        le=120,
        description=(
            "Seconds before prompting when the model judged the caller asked "
            "for time to think. Only used when the setting above is on."
        ),
    )
    # [.mark] Lot 3 de cloture-code-avant-migration (Pipecat 1.12, 22/10) : le tour vide.
    relance_tour_vide: bool = Field(
        default=DEFAULT_RELANCE_TOUR_VIDE,
        description=(
            "When the caller cut the agent off and nothing was transcribed (a "
            "cough, noise, speech the transcription missed), the model is told so "
            "once and asks the caller to repeat. Pipecat 1.12 turns this on by "
            "default; off (default here): nothing is said, the behaviour of "
            "before. ⚠️ Pipecat's instruction is in English and sent with the "
            "developer role (converted to user for Mistral)."
        ),
    )
    user_idle_prompt: str = Field(
        default=DEFAULT_USER_IDLE_PROMPT,
        max_length=2000,
        description=(
            "What the agent is told to do when the caller goes quiet. ⚠️ An "
            "instruction given to the model, not a sentence spoken word for "
            "word: the model answers in the caller's language."
        ),
    )
    user_idle_goodbye_prompt: str = Field(
        default=DEFAULT_USER_IDLE_GOODBYE_PROMPT,
        max_length=2000,
        description=(
            "What the agent is told to do on the last prompt, just before the "
            "call is hung up. Same thing: an instruction, not a script."
        ),
    )
    user_idle_max_prompts: int = Field(
        default=DEFAULT_USER_IDLE_MAX_PROMPTS,
        ge=0,
        le=10,
        description=(
            "How many times the agent checks whether the caller is still "
            "there before saying goodbye and hanging up. 0 hangs up on the "
            "first silence, with the goodbye."
        ),
    )
    audio_in_noise_filter: Literal["none", "rnnoise"] = Field(
        default=DEFAULT_AUDIO_IN_NOISE_FILTER,
        description=(
            "Clean the caller's audio before it is transcribed. RNNoise is "
            "free and runs locally. ⚠️ A noise filter can just as easily get "
            "in the transcription's way: it is judged on a real phone line, "
            "not on a browser call."
        ),
    )
    conversion_nombres_transcription: bool = Field(
        default=DEFAULT_CONVERSION_NOMBRES_TRANSCRIPTION,
        description=(
            "Rewrites the numbers the caller dictates as digits before the model "
            "reads them, and reads postal codes said both ways (\"soixante sept "
            "cent quarante\", \"soixante mille sept cent quarante\"), amounts and "
            "invoice or quote references. The recorded transcript keeps the "
            "caller's words. French only. No effect in realtime mode."
        ),
    )
    verification_communes: bool = Field(
        default=DEFAULT_VERIFICATION_COMMUNES,
        description=(
            "Matches the town the caller names against the official list of "
            "French communes before the model reads it. Acts only at steps that "
            "collect a `commune` or `adresse…` variable. No effect in realtime mode."
        ),
    )
    sons_communes: bool = Field(
        default=DEFAULT_SONS_COMMUNES,
        description=(
            "Compares how the heard words sound with how each town sounds "
            "(pronunciation library), in addition to the spelling. Off: spelling only."
        ),
    )
    verification_voies: bool = Field(
        default=DEFAULT_VERIFICATION_VOIES,
        description=(
            "Matches the street the caller names against the streets of their "
            "commune in the national address base, and tells the model the name "
            "to use. Needs the town check: without a commune there is no list of "
            "streets to search. Acts at the same steps. A street that is not "
            "found is spelled out once, never asked again. No effect in realtime "
            "mode."
        ),
    )
    lecture_epellation: bool = Field(
        default=DEFAULT_LECTURE_EPELLATION,
        description=(
            "Reads the letters a caller spells out (\"f l a m a n t\", \"F comme "
            "François\", \"deux T\", accents, e-mail addresses) and tells the "
            "model to copy them exactly. Acts at every step: a name, a street, a "
            "brand or an address can be spelled at any moment. No effect in "
            "realtime mode."
        ),
    )
    sons_lexique: bool = Field(
        default=DEFAULT_SONS_LEXIQUE,
        description=(
            "Compares how the heard words sound with how each name of the trade "
            "vocabulary sounds, in addition to the spelling. A name found by its "
            "sound alone is asked for confirmation. Off: spelling only."
        ),
    )
    recherche_dans_une_liste: bool = Field(
        default=DEFAULT_RECHERCHE_DANS_UNE_LISTE,
        description=(
            "Lets the agent look an item up in a closed list (the items of a menu, the brands of a trade) from what the "
            "caller says, with the transcription's mistakes: an item is picked only when it is the only one that fits, "
            "otherwise the agent asks which. No effect in realtime mode."
        ),
    )
    recherche_liste_seuil_retenu: float = Field(
        default=DEFAULT_RECHERCHE_LISTE_SEUIL_RETENU,
        ge=0.6,
        le=1.0,
        description="Score from which an item is picked (when it is alone to reach it). Higher = more questions, fewer mistakes.",
    )
    recherche_liste_seuil_ambigu: float = Field(
        default=DEFAULT_RECHERCHE_LISTE_SEUIL_AMBIGU,
        ge=0.5,
        le=0.95,
        description="Score from which an item is offered as a choice (2 or 3 choices and a question). Below it, nothing is offered.",
    )
    recherche_liste_son: bool = Field(
        default=DEFAULT_RECHERCHE_LISTE_SON,
        description="Compares how the heard words sound with how each item sounds, in addition to the spelling. Off: spelling only.",
    )
    recherche_liste_sens: bool = Field(
        default=DEFAULT_RECHERCHE_LISTE_SENS,
        description="Also proposes the items closest in meaning (needs a model). It only ever proposes: it never picks an item alone.",
    )
    commande_sur_catalogue: bool = Field(
        default=DEFAULT_COMMANDE_SUR_CATALOGUE,
        description=(
            "Lets the agent take an order on a closed catalogue, item by item: the code holds the prices, the compulsory choices, the "
            "maximums and the shortages; the model only chooses how to say it. No effect in realtime mode."
        ),
    )
    commande_ordre_impose: bool = Field(
        default=DEFAULT_COMMANDE_ORDRE_IMPOSE,
        description="When the order mode needs a zone (delivery), the zone is asked before any item.",
    )
    commande_relecture_deux_temps: bool = Field(
        default=DEFAULT_COMMANDE_RELECTURE_DEUX_TEMPS,
        description="The order is read back first and saved only once the caller agrees; after a change, only what changed is read again.",
    )
    commande_vente_en_plus: bool = Field(
        default=DEFAULT_COMMANDE_VENTE_EN_PLUS,
        description="The agent offers something more once per order, before reading it back.",
    )
    commande_notes_libres: bool = Field(
        default=DEFAULT_COMMANDE_NOTES_LIBRES,
        description="Accepts a free note on an item (« well done », « sauce on the side »): printed and sent, never priced.",
    )
    # [.mark] Module Restauration, lot 24 : les garde-fous des OUTILS (``services/integrations/connectors/garde.py``). ÉTEINTS par défaut :
    # seul `true` les allume (le modèle de réglages Restauration les allume ; un autre agent n'est pas touché).
    garde_arguments_controles: bool = Field(
        default=False,
        description=(
            "Each argument the model gives a tool is checked by schema (type, size, closed list) before the tool runs; one that makes no sense "
            "is never a raw error: the tool asks the caller to say it again. Off: the arguments are used as given."
        ),
    )
    garde_echec_repete: bool = Field(
        default=False,
        description=(
            "The same tool with the same arguments that fails the same way twice in a row is no longer run: it returns another strategy "
            "(the nearest ones, rephrase the question, a call-back request). Off: the tool is run each time."
        ),
    )
    garde_nom_d_outil: bool = Field(
        default=False,
        description=(
            "A tool name the model wrote slightly wrong (case, accents, a prefix, a letter) is attached to the one tool it clearly means; "
            "an unknown name is refused with the list of the tools. Off: an unknown name does nothing, as before."
        ),
    )
    garde_une_nouvelle_tentative: bool = Field(
        default=False,
        description=(
            "A READ that fails because the system does not answer (outage) is run once more, and only once; a write is never run again blindly. "
            "Off: no new attempt."
        ),
    )
    garde_ecritures_en_file: bool = Field(
        default=False,
        description=(
            "Tools that write into the same object (the same basket, the same booking) run one after the other, even if the model calls them "
            "at the same time; reads stay parallel. Off: they may run together."
        ),
    )
    garde_chiffre_sans_source: bool = Field(
        default=False,
        description=(
            "An amount or a time the agent says that no tool result of the call, nor the caller, gives is held back; the model is asked once to say it again with "
            "the exact figure. Needs the « truth of the actions » box of the step. Off: nothing is checked."
        ),
    )
    garde_fait_avant_outil: bool = Field(
        default=False,
        description=(
            "When the model speaks THEN calls a tool in the same answer, the text can only be a waiting sentence: an amount, a time or a done fact (« it is saved ») "
            "said before the result is held back. Needs the « truth of the actions » box of the step. Off: nothing is checked."
        ),
    )
    garde_confirmation_apres_reponse: bool = Field(
        default=False,
        description=(
            "A confirmation (« confirm ») of a tool that reads back before saving is only accepted after the caller has spoken follow"
            "ing that read-back; called in the same turn, it is not run and the model is told to wait for the answer. Off: the confirmation runs as soon as the model calls it."
        ),
    )
    garde_prevenir_action_non_aboutie: bool = Field(
        default=False,
        description=(
            "If the call ends anyway while a tool marked « must succeed before the end » has not succeeded, an alert is written for the call "
            "(Alerts page, grouped mail if the agent's mail box is on). Off: nothing is written."
        ),
    )
    commande_mentions_de_remise: int = Field(
        default=DEFAULT_COMMANDE_MENTIONS_DE_REMISE,
        ge=0,
        le=5,
        description=(
            "How many times per call the agent speaks of a discount of its own accord (never to a caller in a hurry or who said no). "
            "A caller's question about the offers is always answered. Zero: only on demand."
        ),
    )
    commande_fois_avant_la_sortie: int = Field(
        default=DEFAULT_COMMANDE_FOIS_AVANT_LA_SORTIE,
        ge=2,
        le=5,
        description=(
            "How many times the same refusal or the same question comes back in an order before the agent offers to leave a message for the team."
        ),
    )
    reservation_fois_avant_la_sortie: int = Field(
        default=DEFAULT_RESERVATION_FOIS_AVANT_LA_SORTIE,
        ge=2,
        le=5,
        description=(
            "How many times a choice not understood, or a search without result, comes back in a reservation before the agent offers to leave a message for the team."
        ),
    )
    reservation_boucle_fois_avant_la_sortie: int = Field(
        default=DEFAULT_RESERVATION_BOUCLE_FOIS_AVANT_LA_SORTIE,
        ge=2,
        le=5,
        description=(
            "How many times the same question or the same refusal comes back in a reservation, with nothing moving forward, before the agent offers to leave a message for the team."
        ),
    )
    commande_moities_prix: Literal["plus_chere", "moyenne", "somme"] = Field(
        default=DEFAULT_COMMANDE_MOITIES_PRIX,
        description="Price of a half-and-half item: the dearer half, the average of the halves, or the sum.",
    )
    lexique_metier: bool = Field(
        default=DEFAULT_LEXIQUE_METIER,
        description=(
            "Uses the organization's trade vocabulary: listens for the ticked "
            "terms, corrects misheard names before the model reads them, and "
            "applies their pronunciations to the voice. No effect in realtime mode."
        ),
    )
    variables_commune: str = Field(
        default=DEFAULT_VARIABLES_COMMUNE,
        max_length=500,
        description=(
            "The extraction variables that trigger the town check, separated by "
            "commas. A final * means every name that starts with it (adresse* "
            "covers adresse_chantier). Case and spaces do not count. Empty: "
            "commune, commune_*, adresse*."
        ),
    )
    variables_reference: str = Field(
        default=DEFAULT_VARIABLES_REFERENCE,
        max_length=500,
        description=(
            "The extraction variables that trigger the reference reader (invoice, "
            "quote or order numbers), same format as above. Empty: reference*."
        ),
    )
    # [.mark] Chantier l-agent-collegue, L7 (qualite-des-donnees, lots 2 to 4; Q-1, Q-2): off by
    # default (X2). On: a phone dictated with a digit too many or too few is said to the model at a
    # step that collects a phone, and the record is checked at the end of the call (signalled,
    # never corrected, QD8).
    controle_donnees: bool = Field(
        default=False,
        description=(
            "Checks the data: during the call, a phone number dictated with 9 or 11 digits is "
            "signalled to the model at a step that collects a phone; at the end of the call the "
            "record is checked (phone, postcode and town, e-mail, date, empty fields of the steps "
            "the call went through) and the verdict written with the call. Never changes a value. "
            "Off: as before."
        ),
    )
    variables_telephone: str = Field(
        default=DEFAULT_VARIABLES_TELEPHONE, max_length=500,
        description="Phone fields, same format as the town variables. Empty: the default.",
    )
    variables_code_postal: str = Field(
        default=DEFAULT_VARIABLES_CODE_POSTAL, max_length=500,
        description="Postcode fields, same format. Empty: the default.",
    )
    variables_courriel: str = Field(
        default=DEFAULT_VARIABLES_COURRIEL, max_length=500,
        description="E-mail fields, same format. Empty: the default.",
    )
    variables_date: str = Field(
        default=DEFAULT_VARIABLES_DATE, max_length=500,
        description="Date fields, same format. Empty: the default.",
    )
    horaires_ouverture: str | None = Field(
        default=DEFAULT_HORAIRES_OUVERTURE,
        max_length=4000,
        description=(
            "Opening hours in the readable French format. Computes etat_ouverture, "
            "reouverture, horaires_ouverture and annonce_ouverture at call start. "
            "The last one is the sentence to say when picking up, empty when the "
            "business is reachable; use it in the start node greeting as "
            "{{initial_context.annonce_ouverture}}. Empty: nothing is computed."
        ),
    )
    adresse_etablissement: AdresseEtablissement | None = Field(
        default=DEFAULT_ADRESSE_ETABLISSEMENT,
        description=(
            "Business address for this agent. Leave empty to use the "
            "organization's address. Given to the agent as "
            "{{adresse_etablissement}}; the street is not used to recognise towns."
        ),
    )
    mute_until_first_bot_complete: bool = Field(
        default=DEFAULT_MUTE_UNTIL_FIRST_BOT_COMPLETE,
        description=(
            "Keep the caller from interrupting the agent's opening sentence. "
            "On until now, and this is the one that keeps a greeting from "
            "being cut in half by a hello."
        ),
    )
    # [.mark] E1 (decision of Evan, 25/09/2026): upstream 4e6cb22b lets the
    # caller cut the greeting after 2 words. Here it is a setting, OFF by
    # default: off, the opening sentence is protected exactly as before.
    accueil_interruptible: bool = Field(
        default=DEFAULT_ACCUEIL_INTERRUPTIBLE,
        description=(
            "Let the caller cut the agent's greeting by speaking. Off: the "
            "greeting is always heard to the end, as until now. On: the "
            "protection of the opening sentence above is lifted for this agent, "
            "and the greeting stops once the caller has said the number of "
            "words below."
        ),
    )
    accueil_mots_minimum: int = Field(
        default=DEFAULT_ACCUEIL_MOTS_MINIMUM,
        ge=1,
        le=10,
        description=(
            "How many words the caller must say to cut the greeting. Only "
            "used when the switch above is on. 2 keeps a cough or a lone "
            "'hello' from cutting it."
        ),
    )
    # [.mark] E2 (decision of Evan, 25/09/2026): upstream's call monitor hangs
    # up when the agent owes an answer and no sound comes out for 35 s.
    raccrochage_silence_agent_s: float = Field(
        default=DEFAULT_RACCROCHAGE_SILENCE_AGENT_S,
        ge=10,
        le=120,
        description=(
            "Seconds the call waits for the agent's answer, with no sound at "
            "all, before hanging up. Protects the caller from a frozen agent. "
            "While a tool runs, the wait is 180 s whatever this says."
        ),
    )
    mute_during_function_call: bool = Field(
        default=DEFAULT_MUTE_DURING_FUNCTION_CALL,
        description=(
            "Keep the caller from interrupting while the agent is running a "
            "tool, such as a transfer or a lookup."
        ),
    )
    mute_engine_callback: bool = Field(
        default=DEFAULT_MUTE_ENGINE_CALLBACK,
        description=(
            "Follow the workflow's own rule about which nodes may be "
            "interrupted. ⚠️ Turning it off ignores every 'do not interrupt' "
            "set on a node, and does it silently."
        ),
    )
    mute_first_speech: bool = Field(
        default=DEFAULT_MUTE_FIRST_SPEECH,
        description=(
            "Keep the caller from interrupting during the agent's very first "
            "utterance. Narrower than the first setting above, and never used "
            "until now."
        ),
    )
    mute_always: bool = Field(
        default=DEFAULT_MUTE_ALWAYS,
        description=(
            "The caller can never interrupt the agent at all. ⚠️ On a phone "
            "call this is usually the wrong answer: someone who has to wait "
            "out a whole answer hangs up."
        ),
    )
    tts_push_silence_after_stop: bool = Field(
        default=DEFAULT_TTS_PUSH_SILENCE_AFTER_STOP,
        description=(
            "Add a moment of silence after the agent finishes speaking. Off "
            "today, which is why the duration below currently changes "
            "nothing. Useful where a phone line clips the last syllable."
        ),
    )
    tts_silence_time_s: float = Field(
        default=DEFAULT_TTS_SILENCE_TIME_S,
        ge=0,
        le=10,
        description=(
            "How long that silence lasts. ⚠️ Only used when the switch above "
            "is on."
        ),
    )
    tts_text_aggregation_mode: Literal["sentence", "token"] = Field(
        default=DEFAULT_TTS_TEXT_AGGREGATION_MODE,
        description=(
            "Send the text to the voice sentence by sentence, or word by word "
            "as the model writes it. Word by word answers sooner, but it can "
            "degrade the voice depending on the provider: judge it by ear."
        ),
    )
    interdire_nom_appelant: bool = Field(
        default=False,
        description=(
            "Stop the agent from SAYING the caller's family name out loud. "
            "Enforced in code rather than by the prompt, which never held: "
            "five rewrites in two days still left the name spoken in 2 voice "
            "runs out of 5. ⚠️ Only works when the text is sent to the voice "
            "sentence by sentence (see the aggregation mode above): word by "
            "word, a name is split across frames and the filter stays inert. "
            "The name is still written to the call record and the transcript "
            "-- this filters what is spoken, never what is noted. A SPELLED "
            "name is deliberately left alone, so have the agent confirm a name "
            "by spelling it, never by saying it."
        ),
    )
    publication: Publication | None = Field(
        default=None,
        description=(
            "[.mark] U11, the publication: each check of the « Before publishing » window on three positions (off, warns, blocks) "
            "and the progressive deployment (off by default: a publication is for all calls). Empty: the code's defaults, "
            "which are the guard that was already there."
        ),
    )
    blocs_mode: Literal["direct", "fige"] | None = Field(
        default=None,
        description=(
            "[.mark] Reusable blocks ({{bloc:x}} without @vN): follow the latest proven version live ('direct') or freeze it at "
            "publication ('fige'). Empty: frozen on a protected agent, live otherwise. A change applies from the next publication."
        ),
    )
    blocs_modes: dict[Annotated[str, StringConstraints(min_length=1, max_length=120)], Literal["direct", "fige"]] | None = Field(
        default=None,
        max_length=200,
        description="[.mark] The same choice for one block of this agent (by slug); it overrides the agent's choice.",
    )
    securite_conversation: SecuriteConversation | None = Field(
        default=None,
        description=(
            "[.mark] The safety of the conversation, three layers, all generic and each with a switch, all off by default: "
            "safety instructions added after the prompt (manipulation, confidentiality, role, vital emergency); two guards on the reply "
            "before the voice (a tool name, braces, brackets and {{...}} removed; a reply that copies N consecutive words of the "
            "agent's own instructions replaced); a classifier of the caller, in parallel, never awaited. Same behaviour by phone "
            "and by keyboard."
        ),
    )
    interdire_civilite_appelant: bool = Field(
        default=False,
        description=(
            "Stop the agent from saying Monsieur, Madame or Mademoiselle. "
            "Same mechanism and same limits as the switch above. Independent "
            "of it: either can be used alone."
        ),
    )
    # [.mark] M93 : le seul vocatif (« Merci Thomas » → « Merci »), en tête ou en fin de phrase. Éteint par défaut.
    retirer_vocatif_appelant: bool = Field(
        default=False,
        description=(
            "Remove only the caller's name used to address him (« Merci Thomas » → « Merci »), at the start or the end "
            "of a sentence, never in the middle (« C'est noté pour Thomas » stays whole). Use it instead of the switch "
            "above, which can break a sentence. Same limit: sentence by sentence only."
        ),
    )
    # [.mark] Plan postscriptum-note-d-abord (C10, Q4) : la relecture d'un numéro,
    # corrigée par le code avant la voix. Éteinte par défaut (option par agent).
    relecture_des_numeros: bool = Field(
        default=False,
        description=(
            "Before the voice, a phone number the agent reads back is compared with the last number the caller dictated, as read by our number reader; if a digit differs, the caller's digits are spoken instead. Only phone numbers, sentence by sentence. Off (default): the agent's read-back as written."
        ),
    )
    # [.mark] passages-fiables (lot E) : laisser la parole.
    laisser_la_parole: bool = Field(
        default=False,
        description=(
            "When the caller asks for a moment (to look something up or check), the arbiter recognises it on their "
            "words and the code grants the wait; the agent answers as usual. While it waits, the silence reminder is "
            "replaced by a gentle sentence (a rule of the sentence catalogue, with its own delay, default 45 s) and "
            "the call is never hung up on silence. The caller speaking again lifts the wait. No tool is offered to "
            "the agent. Off (default): the question is not asked."
        ),
    )
    # [.mark] figeage-v12 (D4) : l'état de la fiche dans l'instruction système.
    fiche_dans_le_systeme: bool = Field(
        default=False,
        description=(
            "Where the record's state (what is noted, what is still expected) is shown to the model. Off (default): "
            "as a message of the caller, just before their last words. On: at the end of the system instruction, "
            "rebuilt for every request, which is where the model takes its orders (measured: a model that asked again "
            "for what the record held read it there). Works with any model."
        ),
    )
    # [.mark] agent-facon-tala (C8) : la forme courte du bloc de la fiche.
    fiche_forme_courte: bool = Field(
        default=False,
        description=(
            "How much the model is told along with the record's state. Off (default): the block as before, with its "
            "instructions (\"do not ask again\", \"let the caller choose\"). On: the data lines only (what is noted, "
            "what is still expected, what the modules read) under a one-line heading; the instructions are the prompt's "
            "own. Works with any model."
        ),
    )
    # [.mark] agent-facon-tala (C3 bis) : préchauffer le cache du prompt des collègues.
    prechauffer_les_collegues: bool = Field(
        default=False,
        description=(
            "Whether the colleagues' prompts are read ahead. Off (default): nothing changes. On: at the start of the call, one minimal request per colleague of the group (one token asked, nothing said, nothing written in the conversation) carries the colleague's entry prompt with the agent's cache key, so that the real first request finds the start of that prompt already read and the handoff is shorter. Needs the colleagues to be preloaded (on by default in a group). Works with any model; a provider without a cache just receives an ordinary small request."
        ),
    )
    # [.mark] agent-facon-tala (C1) : l'outil écrit en texte.
    reconnaitre_un_outil_ecrit: bool = Field(
        default=False,
        description=(
            "What happens when the model's whole reply is only the name of one of its tools (bare or dressed up: "
            "underscores, italics, punctuation, arguments). Off (default): the reply is kept as written. On: the reply "
            "becomes the call of that tool, never spoken and never kept in the history. A reply that holds real text "
            "besides the name is never touched. Works with any model."
        ),
    )
    # [.mark] passages-fiables (lot F) : le signalement par l'agent.
    signaler_un_probleme: bool = Field(
        default=False,
        description=(
            "Offers the agent a tool to flag, silently, that it is lost (an ambiguous request, a rule it does not know, "
            "a failing tool): a short reason and a category. Nothing is said to the caller and the call goes on; two "
            "flags at most per call. The flags are read after the call in the « To triage » page. Off (default): the "
            "tool is not offered."
        ),
    )
    # [.mark] passages-fiables (lot G) : le mail regroupé des alertes de l'appel.
    alertes_par_mail: bool = Field(
        default=False,
        description=(
            "At the end of a call that raised alerts (call ended in error, tool failure, transfer failed), sends ONE "
            "grouped mail to the organization's notification addresses and to .mark's. The alerts are always listed in "
            "the « Alerts » page; without a mail server the mail is simply not sent. Off (default): no mail."
        ),
    )
    # [.mark] Chantier correctifs-modules, lot 4 bis : le schéma du parcours. Chantier
    # schema-parcours-unique (C1) : une seule case, la carte des rôles et la fin d'étape.
    generer_schema_parcours: bool = Field(
        default=False,
        description=(
            "At every save, write the flow map at the end of the global prompt: each step "
            "with its role (the line under « # Ta mission ici » of its prompt). Clerk mode "
            "with transitions in the reply: during the call, each step ends with one block "
            "(where the agent is, how to move on, each way out with its condition and "
            "arrival sentence) and the note-taking block is dropped. Other modes: 'Tu es ici' "
            "with the step's name at the end of each step's prompt. The blocks are replaced "
            "at each save, never stacked. Off: blocks left by an earlier save are removed, "
            "nothing else changes."
        ),
    )
    # [.mark] Clôture, lot C (partie 3, sous-lot 20) : « Empêcher les boucles » est un réglage de l'agent, plus une préférence du navigateur.
    empecher_boucles: bool = Field(
        default=False,
        description=(
            "[.mark] Forbid loops between the steps of the graph: linking two steps so that a cycle closes is refused, and the cycles "
            "already there are pointed out. Off by default. It guards the DRAWING of the graph; the call engine is unchanged."
        ),
    )
    # [.mark] La fiche au fil de l'eau (plan 2026-09-23, lots 1 et suivants).
    fiche_au_fil_de_leau: bool = Field(
        default=False,
        description=(
            "Give the model a noter_information tool it can call at any step to "
            "write or correct a field of the call record below. Off: the tool "
            "is not offered at all and the agent behaves exactly as before. On: "
            "the step-by-step extraction is switched off, the record is filled "
            "by the tool. No effect in realtime mode."
        ),
    )
    # [.mark] Plan mode-prise-de-notes (04/10), D1 : comment la fiche s'écrit.
    # « outil » = le comportement d'avant, le défaut ; une configuration sans la
    # clé est lue « outil » (``ReglagesFiche.depuis``).
    fiche_mode_de_note: Literal["outil", "post_scriptum", "greffier", "fin_d_appel"] = Field(
        default="outil",
        description=(
            "How the call record is written, when it is on. Tool (default): the "
            "model calls noter_information, then speaks in a second pass. "
            "Postscript: the model speaks, then writes its note after a separator "
            "in the same answer; the note is never spoken. Clerk: a second model "
            "keeps the record alongside the agent, the agent only speaks. End of call: "
            "no second model; the agent writes the record with its tool and the "
            "record is read once more when the call ends."
        ),
    )
    # [.mark] Chantier langwatch-et-fenetre-du-run, lot 4 (ticket Pipecat 5960) :
    # la relance du modèle après un outil n'est plus perdue quand le résultat
    # devance la fin de tour. Éteinte par défaut ; mode cascade seulement.
    relance_apres_outil: bool = Field(
        default=False,
        description=(
            "Pipecat ticket 5960. When a tool result reaches the agent before the "
            "caller's turn has closed, the model's reply is kept and sent once the "
            "turn closes, instead of being lost (the agent then stays silent until "
            "the caller speaks again). Off (default): Pipecat's behaviour. No effect "
            "in realtime mode."
        ),
    )
    # [.mark] Plan porte-parlee (05/10), D1 : la porte se prend dans la réponse.
    # Éteinte par défaut ; une configuration sans la clé est lue éteinte. Jouée
    # en Postscript et en greffier (lot A de greffier-conversation), refusée à
    # l'enregistrement en mode outil (D1).
    portes_dans_la_reponse: bool = Field(
        default=False,
        description=(
            "Postscript and Clerk modes. The agent takes a transition inside its reply and "
            "already speaks the next step's first reply: no silence between steps. "
            "Off (default): transitions stay function calls, as before."
        ),
    )
    # [.mark] Plan postscriptum-note-d-abord (Q1, Q2) : l'ordre de la réponse en
    # Postscript. Absent : l'ordre d'avant (porte, phrase, note). Refusé hors
    # Postscript à l'enregistrement, comme la porte dans la réponse.
    ordre_de_la_reponse: Literal["porte_phrase_note", "porte_note_phrase"] | None = Field(
        default=None,
        description=(
            "Postscript only. 'porte_note_phrase': the agent writes its note before "
            "its sentence, so the sentence knows what was just noted (no question "
            "asked again). 'porte_phrase_note' (default): the sentence first, then "
            "the note."
        ),
    )
    # [.mark] Plan postscriptum-note-d-abord (Q2 bis, Q3) : les indices des modules,
    # montrés au modèle, jamais écrits dans la fiche. Absent : allumés (Q2 bis).
    # [.mark] Lot E d'agent-leger-greffier (P1, D7) : les étiquettes de champs des étapes.
    # Allumé, le code souffle au modèle, à chaque tour, le prochain champ manquant de
    # l'étape (une suggestion, jamais un ordre). Tous les modes de prise de notes.
    etiquettes_des_etapes: bool = Field(
        default=False,
        description=(
            "Each step lists the record fields it gathers, in order of priority; at "
            "each turn the code reminds the model of the next missing ones, as a "
            "suggestion it may set aside. Every note-taking mode. Off (default): "
            "the steps' field lists are kept but nothing is shown to the model."
        ),
    )
    # [.mark] Lot 2 d'orchestrateur-trois-cerveaux (B2, D5) : le filet de fin d'appel d'un collègue.
    filet_de_fin: bool = Field(
        default=False,
        description=(
            "Safety net for a specialised agent: when its reply holds a closing phrase "
            "(\"goodbye\", \"have a nice day\"...) and it took no exit, the code takes the "
            "exit that hands the call back to the main agent, which closes the call. The "
            "phrases are the organization's \"formules_de_fin\" sentence. Off (default): "
            "nothing is done, as before."
        ),
    )
    # [.mark] Lot 2 d'orchestrateur-trois-cerveaux (D4) : la ligne « Déjà connu ».
    fiche_deja_connu: bool = Field(
        default=False,
        description=(
            "Next to the question, a short line names the record fields already known "
            "(names only, never the values): \"Known: name, first name, town\". "
            "Every note-taking mode. Off (default): nothing is shown."
        ),
    )
    # [.mark] Chantier greffier-conversation, lot E (C4, D6 du 13/10) : le transfert garanti.
    transfert_garanti: bool = Field(
        default=False,
        description=(
            "When the agent arrives in a step that carries a call transfer tool and the "
            "business is OPEN, the code launches the transfer itself once the step's "
            "first reply has been said, instead of waiting for the model to call it. "
            "Every note-taking mode. Off (default): the model decides, as before."
        ),
    )
    # [.mark] Lot 11 de correctifs-apres-banc-commun (F-3) : les participes qui disent « c'est fait », pour la case
    # « Vérité des actions » des étapes ; vide = la liste par défaut du code (``verite_des_actions.PARTICIPES_D_ACTION``).
    verite_formulations_d_action: list[str] = Field(
        default_factory=list,
        max_length=50,
        description=(
            "Past participles that say an action is done (booked, confirmed, cancelled...), "
            "checked by the « Truth of actions » box of the steps: a reply that says one of them "
            "with no tool result behind it is held back and the model asked again once. Empty "
            "(default): the built-in list. Needs the call record."
        ),
    )
    # [.mark] Chantier repliques-coupees, D1 : la trace du cerveau, à l'écran depuis le lot 6 bis (agents d'essai).
    trace_requetes_modele: bool = Field(
        default=False,
        description=(
            "Test agents only (Agent theme, Diagnostic). About 20 KB per answer. Each answer the conversation model is asked for "
            "is recorded in the run (requetes_modele): the exact request (messages, tools, "
            "settings, never a key), every piece of the stream with its finish reason and "
            "arrival time, the token count, how the stream ended, and what was spoken. "
            "Off (default): nothing is recorded and nothing changes."
        ),
    )
    # [.mark] Chantier repliques-coupees, D10 : la réflexion de la relance d'une réplique inachevée.
    reflexion_de_relance: Literal["none", "minimal", "low", "medium", "high"] | None = Field(
        default=None,
        description=(
            "OpenAI-compatible provider, Clerk mode with transitions in the reply (Agent theme). When an answer ends in the middle of a "
            "sentence, it is never spoken and the model answers once more; that single retry "
            "is sent with this reasoning effort (e.g. 'low' when the agent runs with 'none'). "
            "Empty (default): the retry uses the agent's usual setting."
        ),
    )
    # [.mark] Chantier postscriptum-et-communes, B5 : un filet contre la question redemandée.
    phrase_sans_redemande: bool = Field(
        default=False,
        description=(
            "Postscript, 'note, sentence' order only. When the note of a turn has written a "
            "record field and the sentence asks for that same field again, the sentence is "
            "not spoken and the model answers once more. The sentence then waits for its end "
            "before it is spoken. When unsure, the sentence is spoken. Off (default): "
            "nothing changes."
        ),
    )
    indices_des_modules: bool | None = Field(
        default=None,
        description=(
            "Postscript and clerk modes. Our data readers (list values, trade names, towns, "
            "numbers, spellings) tell the model what they recognised in the caller's "
            "last words; nothing is written in the record. Empty: on in Postscript "
            "('note, sentence' order), off otherwise."
        ),
    )
    # [.mark] Lot 8 de builder-agent-vocal : les interrupteurs des interventions du moteur. Chacun est ALLUMÉ par défaut
    # (clé absente = comportement d'avant) ; seul `false` éteint. Voir `services/interventions_du_moteur.py`.
    moteur_sorties_de_l_etape: bool = Field(
        default=True,
        description=(
            "For each exit of the step, a line tells the model the first thing still missing in the arrival step (the code picks the next question, the model words it). Needs the « known and expected » box. Off: those lines are not written."
        ),
    )
    moteur_sortie_d_impasse: bool = Field(
        default=True,
        description=(
            "The dead-end guard: counts the signs of a conversation going round in circles, shows the model its two notices, then at the third time says the dead-end sentence and changes step. Off: nothing is counted, shown or done."
        ),
    )
    moteur_parole_avant_outil: bool = Field(
        default=True,
        description=(
            "A tool that returns at once does not wake the model again when the same answer had already spoken before calling it. Off: the model is always woken after such a tool (it may repeat its sentence)."
        ),
    )
    moteur_main_passee: bool = Field(
        default=True,
        description=(
            "Around a handover: the agent that passed the call on stops answering, and a request that ends on the assistant gets the handover note. Off: neither. ⚠️ Depends on the handover: the previous agent may speak over the new one, and the provider may refuse the request."
        ),
    )
    moteur_ordre_outil_puis_parole: bool = Field(
        default=True,
        description=(
            "In the copy of the request sent to the model, the sentence said before a tool is moved after the result of the tool, so the caller never follows a tool result directly. Off: the order is sent as recorded (some providers refuse it)."
        ),
    )
    moteur_compte_rendu_de_phrase: bool = Field(
        default=True,
        description=(
            "After a sentence said by the code, the model receives in the tool result a short report in French (what happened, what the caller heard, what is noted, what is no longer possible). Off: no report. ⚠️ Without it the model may repeat the sentence the caller just heard."
        ),
    )
    moteur_phrases_coupees: bool = Field(
        default=True,
        description=(
            "A sentence of the code the caller cut off is rewritten in the request sent to the model, so it knows what was actually heard. Off: the request carries the full sentence."
        ),
    )
    moteur_replique_inachevee: bool = Field(
        default=True,
        description=(
            "Clerk mode with transitions in the reply. A reply that ends in the middle of a sentence is not spoken to its end nor kept, and the model answers once more. Off: the reply is spoken as it stands."
        ),
    )
    moteur_reponse_muette: bool = Field(
        default=True,
        description=(
            "Clerk mode with transitions in the reply. A reply with no sentence and no transition (only a note, for instance) makes the model answer once more. Off: the turn stays silent."
        ),
    )
    moteur_notes_de_passation: bool = Field(
        default=True,
        description=(
            "Group of agents. The code writes a handover note in the prompt of the step that opens (return of the main agent, first step of a colleague). Off: the prompt is left as written. ⚠️ The colleague no longer knows what is already noted."
        ),
    )
    moteur_fin_apres_action_non_aboutie: bool = Field(
        default=True,
        description=(
            "When a tool marked « must succeed before the end » was called and its last result is not a success (or it is still running), "
            "the first request to end the call is refused once: the model is told that an action did not succeed and finishes it or says "
            "what happened. The second request ends the call. Silent when every action succeeded. Off: the call ends as asked."
        ),
    )
    # [.mark] Plan mode-prise-de-notes, partie 2 (D8, D10) : le greffier. Son
    # modèle, au format d'une surcharge de modèle (`model_overrides.llm`) : clé
    # absente = celle de la conversation ; clé masquée dans les réponses de l'API
    # et remise à sa valeur à l'enregistrement, comme les surcharges (Evan, 04/10).
    greffier_llm: dict | None = Field(
        default=None,
        description=(
            "The clerk's model, when the note-taking mode is Clerk: provider, model, "
            "settings and its own API key. Empty fields come from the conversation "
            "model; an empty key uses the conversation's key (and its rate limit)."
        ),
    )
    # [.mark] passages-fiables (lot B) : le cerveau de l'arbitre du passage d'étape, sur le modèle exact du greffier.
    arbitre_llm: dict | None = Field(
        default=None,
        description=(
            "The arbiter's model (the separate small model that decides, in parallel, whether the "
            "conversation calls for an exit of the step): provider, model, settings and its own API key. "
            "Empty: the clerk's model, else the conversation model. An empty key uses the conversation's "
            "key (and its rate limit)."
        ),
    )
    greffier_consigne: str | None = Field(
        default=None,
        max_length=20000,
        description=(
            "The clerk's instructions. Empty: the generic instructions written in "
            "the code. The record's fields and the expected answer format are "
            "always added by the code."
        ),
    )
    # [.mark] Lot 4 d'orchestrateur-trois-cerveaux (D8, D10, D13) : le cerveau de fond. Cinq
    # réglages PAR AGENT, tous éteints ou vides par défaut (un agent sans réglage joue
    # exactement l'appel d'avant : aucun outil « confier », aucun worker).
    travail_actif: bool = Field(
        default=False,
        description=(
            "Background work. On: the agent can hand a request to a second brain that "
            "works with tools while the conversation goes on, then gets its result back. "
            "Off (default): nothing changes."
        ),
    )
    travail_llm: dict | None = Field(
        default=None,
        description=(
            "The background brain's model: provider, model, settings and its own API "
            "key. Empty fields come from the conversation model; an empty key uses the "
            "conversation's key."
        ),
    )
    travail_consigne: str | None = Field(
        default=None,
        max_length=20000,
        description=(
            "The background brain's instructions. Empty (default): none are added by "
            "the code, to be written with the team."
        ),
    )
    travail_outils: list[str] = Field(
        default_factory=list,
        max_length=60,
        description=(
            "The tools the background brain may use (tool UUIDs of the organization). "
            "Call transfers and the end of the call are never given to it."
        ),
    )
    travail_delai_max_s: int = Field(
        default=60,
        ge=5,
        le=300,
        description="How long the background brain may work on one request, in seconds.",
    )
    # [.mark] Chantier fiabilite-orchestration, lot 4 (F20, F26, C5) : la garde du modèle, pour tous
    # les agents (mode panne ou non), et le cerveau de repli, outil de DÉPANNAGE (aucun par défaut).
    delai_garde_modele_s: float | None = Field(
        default=None,
        ge=1.0,
        le=30.0,
        description=(
            "Model guard delay: past it without the model's first words, the code says its "
            "« model is slow » sentence and tries again (at the fallback brain if one is set). "
            "Empty: 4 s."
        ),
    )
    cerveau_de_repli: dict | None = Field(
        default=None,
        description=(
            "Fallback brain, a troubleshooting tool, never part of a standard setup: when the "
            "model is past its guard delay, the second try goes to this model (an OpenAI-"
            "compatible provider), with the agent's tools and record. Empty (default): none."
        ),
    )
    travail_llm_repli: dict | None = Field(
        default=None,
        description=(
            "Fallback brain of the background brain (troubleshooting only). Empty: none."
        ),
    )
    # [.mark] Lot « façon Tala par motif » (T3) : la taille que le cerveau supporte. Saisie libre, VIDE = aucun seuil (aucun
    # fournisseur ne la communique : elle se mesure au banc). Ils suivent le cerveau (recopiés tant qu'il est rattaché, figés avec lui
    # par un modèle de réglages).
    cerveau_plafond_prompt: int | None = Field(
        default=None,
        ge=1,
        le=1000000,
        description=(
            "Largest prompt (in characters) the brain handles well. A longer prompt is only a warning at publication. "
            "Empty: no threshold, the check stays silent."
        ),
    )
    cerveau_poids_max: int | None = Field(
        default=None,
        ge=1,
        le=1000000,
        description=(
            "Heaviest reply (general prompt + step prompt + conditions of its exits, in characters) the brain handles well. "
            "Above it a step is only flagged. Empty: no threshold, the weight is shown as a plain figure."
        ),
    )
    # [.mark] Chantier fiabilite-orchestration (F15, F18, F23) : les règles des phrases dites par le
    # code (motif, endroit, variantes, délai, activée). Vide : les défauts du catalogue (zéro perte).
    phrases_regles: list[ReglePhrase] = Field(
        default_factory=list,
        max_length=MAX_REGLES,
        description=(
            "Sentences said by the code, without the model: one rule per cause and place "
            "(group, agent or step), one to three sentences, a delay when the cause has one."
        ),
    )
    # [.mark] Chantier correctifs-apres-banc-v4 (lot 4, 4.6) : le seul réglage commun du thème Phrases.
    phrases_repos_s: float | None = Field(
        default=None,
        ge=1,
        le=10,
        description=(
            "Minimum pause between two waiting sentences said by the code, in seconds (set on the "
            "main agent). Empty: 3 s, as before."
        ),
    )
    fiche_champs: list[ChampFiche] = Field(
        default_factory=list,
        max_length=60,
        description=(
            "The fields of the call record the tool can write: name, type, "
            "dictated or deduced, and a hint for the model. A dictated value "
            "is written only if the caller said it."
        ),
    )
    tts_replacements: list[str] = Field(
        default_factory=list,
        max_length=200,
        description=(
            "Words the voice mispronounces, written as heard:spoken -- for "
            "instance SAV:S. A. V. Matched literally, not as a pattern, and "
            "applied to the text sent to the voice only: the conversation "
            "history keeps the original."
        ),
    )
    # [.mark] Chantier voix-soniox, lot 5 bis (D11) : les balises d'expression permises.
    tts_balises_permises: list[str] | None = Field(
        default=None,
        max_length=30,
        description=(
            "Expression tags allowed in the text sent to the voice, written without brackets "
            "(warm, calm, slowly, pause). Any other passage between square brackets is removed "
            "before the voice: an unknown tag can be read out loud. Empty list: every bracket is "
            "removed. Not filled in (default): the Soniox voice uses warm, calm, slowly and pause, "
            "any other voice sends its text as written. Under the Soniox voice the model itself may "
            "write a tag of this list (any other bracket it writes is removed, as before). Sentence "
            "by sentence only. Applies to the "
            "text sent to the voice. Under a voice that times each word (Soniox, ElevenLabs) the "
            "conversation history is rebuilt from what was said, so it keeps the allowed tags; "
            "brackets are never shown in the transcript or read by the call record."
        ),
    )
    tts_markdown_filter_enabled: bool = Field(
        default=DEFAULT_TTS_MARKDOWN_FILTER_ENABLED,
        description=(
            "Strip markdown formatting before the text reaches the voice. "
            "Without it, a model that answers with **bold** has the asterisks "
            "read out loud. Does not touch parentheses: a stage direction like "
            "(one moment) is still spoken, and stays a matter for the prompt."
        ),
    )
    tts_cache_enabled: bool = Field(
        default=False,
        description="Reuse generated speech for repeated phrases. Supports MiniMax TTS.",
    )
    # [.mark] Chantier l-agent-travaille, L4 (A6) : l'après-appel de cet agent, éteint par
    # défaut (X2). Un dict ici et non le modèle ``ApresAppelAgent`` : ce schéma est relu à la
    # mise en place de l'appel, une levée y tuerait l'appel ; il est vérifié à
    # l'ENREGISTREMENT (``UpdateWorkflowRequest``) et lu sans jamais lever
    # (``reglages_de_lagent``). Format : ``api/schemas/apres_appel.py``.
    apres_appel: dict | None = Field(
        default=None,
        description=(
            "After the call: write each call in the client's database, summarise it, "
            "mail the request, and run the organization's modules this agent uses. "
            "Empty or off: nothing is written or sent, the agent behaves exactly as before."
        ),
    )
    # [.mark] Chantier l-agent-travaille, L7 : le repli en cas de panne de cet agent, éteint
    # par défaut (X2). Un dict pour la même raison que ``apres_appel`` ; vérifié à
    # l'enregistrement, lu sans lever (``panne_de_lagent``). Format : ``api/schemas/panne.py``.
    panne: dict | None = Field(
        default=None,
        description=(
            "Outage fallback: when a part of the agent fails, Twilio hands the call to the "
            "establishment's second number or promises a call-back. Empty or off: as before."
        ),
    )
    # [.mark] Chantier l-agent-collegue, L1 (C5) : l'équipe connue de l'agent, éteinte par
    # défaut (X2). Lue au décroché par ``services/equipe/appel.py``.
    equipe_connue: bool = Field(
        default=False,
        description=(
            "Gives the agent the team of the establishment called, as {{equipe}}: first name, "
            "last name, role and what each person takes care of; a phone number or an e-mail "
            "only where the client allowed it. Also gives the summary the names to spell. "
            "Off: the agent knows no one, exactly as before."
        ),
    )
    # [.mark] Chantier l-agent-collegue, L6 (V7) : la vérification de l'appelant, éteinte par
    # défaut (X2). Lue par les actions ``dossier`` (``services/verification``).
    verification_appelant: bool = Field(
        default=False,
        description=(
            "Lets the actions « verify the caller » and « read the record » run for this agent, "
            "with the factors and levels of the organization (theme « Caller verification »). "
            "Off: they answer that verification is unavailable and nothing of a record is read."
        ),
    )
    call_dispositions: list[CallDispositionOption] = Field(
        default_factory=list,
        max_length=MAX_CALL_DISPOSITIONS,
        description=(
            "Allowed business outcomes for terminal call classification. Each "
            "entry defines the exact stored code and the criteria for selecting it."
        ),
    )
    text_chat_inactivity_timeout_seconds: int = Field(
        default=TEXT_CHAT_INACTIVITY_TIMEOUT_SECONDS,
        ge=MIN_TEXT_CHAT_INACTIVITY_TIMEOUT_SECONDS,
        le=MAX_TEXT_CHAT_INACTIVITY_TIMEOUT_SECONDS,
    )
    external_pbx_field_mappings: list[ExternalPBXFieldMapping] = Field(
        default_factory=list,
        max_length=100,
    )
    external_pbx_lead_headers: list[ExternalPBXLeadHeader] = Field(
        default_factory=list,
        max_length=MAX_EXTERNAL_PBX_LEAD_HEADERS,
    )

    @field_validator("turn_start_strategy", mode="before")
    @classmethod
    def _coerce_retired_turn_start_strategy(cls, value: object) -> object:
        # "provisional_vad" was retired. The runtime already reads this key off
        # the raw dict and falls through to the default for anything it does not
        # recognise, so a row the data migration missed still runs correctly —
        # this keeps such a row loadable (and re-savable) through the API too.
        if value == "provisional_vad":
            return DEFAULT_TURN_START_STRATEGY
        return value

    @field_validator("call_dispositions")
    @classmethod
    def validate_call_dispositions(
        cls, value: list[CallDispositionOption]
    ) -> list[CallDispositionOption]:
        seen: set[str] = set()
        for option in value:
            normalized_code = option.code.casefold()
            if normalized_code in seen:
                raise ValueError("call disposition codes must be unique")
            seen.add(normalized_code)

        total_description_length = sum(len(option.description) for option in value)
        if total_description_length > MAX_CALL_DISPOSITION_DESCRIPTIONS_TOTAL_LENGTH:
            raise ValueError(
                "call disposition descriptions must total at most "
                f"{MAX_CALL_DISPOSITION_DESCRIPTIONS_TOTAL_LENGTH} characters"
            )
        return value

    @field_validator("fiche_champs")
    @classmethod
    def fiche_champs_valides(cls, value: list[ChampFiche]) -> list[ChampFiche]:
        """[.mark] A reserved or duplicated field name is refused (422 on save)."""
        return verifier_champs(value)

    @field_validator("greffier_llm")
    @classmethod
    def greffier_llm_valide(cls, value: dict | None) -> dict | None:
        """[.mark] The clerk's model block, the shape of a model override: text
        fields stay text, so a bad save is refused (422) rather than read as
        an unusable clerk at call time."""
        return _bloc_de_modele_valide(value, "greffier_llm", ("format_garanti",))

    @field_validator("arbitre_llm")
    @classmethod
    def arbitre_llm_valide(cls, value: dict | None) -> dict | None:
        """[.mark] The arbiter's model block, the shape of a model override (same checks as the clerk's)."""
        return _bloc_de_modele_valide(value, "arbitre_llm")

    @field_validator("phrases_regles")
    @classmethod
    def phrases_regles_valides(cls, value: list[ReglePhrase]) -> list[ReglePhrase]:
        """[.mark] fiabilite-orchestration : deux règles du même motif au même endroit = 422."""
        return verifier_regles(value)

    @field_validator("cerveau_de_repli")
    @classmethod
    def cerveau_de_repli_valide(cls, value: dict | None) -> dict | None:
        """[.mark] fiabilite-orchestration, lot 4 : même bloc que le cerveau de fond."""
        return _bloc_de_modele_valide(value, "cerveau_de_repli")

    @field_validator("travail_llm_repli")
    @classmethod
    def travail_llm_repli_valide(cls, value: dict | None) -> dict | None:
        return _bloc_de_modele_valide(value, "travail_llm_repli")

    @field_validator("travail_llm")
    @classmethod
    def travail_llm_valide(cls, value: dict | None) -> dict | None:
        """[.mark] Lot 4 d'orchestrateur-trois-cerveaux (D10) : le modèle du cerveau de fond,
        même bloc et mêmes contrôles que celui du greffier."""
        return _bloc_de_modele_valide(value, "travail_llm")

    @field_validator("travail_outils")
    @classmethod
    def travail_outils_valides(cls, value: list[str]) -> list[str]:
        """[.mark] Lot 4 : des identifiants d'outils en texte, sans doublon (ordre gardé)."""
        propres: list[str] = []
        for uuid in value:
            if not isinstance(uuid, str) or not uuid.strip():
                raise ValueError("travail_outils must be a list of tool identifiers")
            if uuid.strip() not in propres:
                propres.append(uuid.strip())
        return propres

    @field_validator("variables_commune", mode="before")
    @classmethod
    def variables_commune_valides(cls, value: object) -> object:
        """[.mark] Blank means the default; an invalid name is refused (422 on save).

        Safe to raise here, unlike the opening hours: at call time the key is
        read ALONE (``verification_communes.variables_commune``), and an
        unreadable value falls back to the default with a warning.
        """
        if isinstance(value, str):
            if not value.strip():
                return DEFAULT_VARIABLES_COMMUNE
            decouper_variables_commune(value)
            return value.strip()
        return value

    @field_validator("variables_reference", mode="before")
    @classmethod
    def variables_reference_valides(cls, value: object) -> object:
        """[.mark] Blank means the default; an invalid name is refused (422 on save)."""
        if isinstance(value, str):
            if not value.strip():
                return DEFAULT_VARIABLES_REFERENCE
            decouper_variables_commune(value, DEFAULT_VARIABLES_REFERENCE)
            return value.strip()
        return value

    @field_validator(*VARIABLES_RECONNUES, mode="before")
    @classmethod
    def variables_reconnues_valides(cls, value: object, info) -> object:
        """[.mark] L7 (QD1): blank means the default; an invalid name is refused (422 on save)."""
        if isinstance(value, str):
            defaut = VARIABLES_RECONNUES[info.field_name]
            if not value.strip():
                return defaut
            decouper_variables_commune(value, defaut)
            return value.strip()
        return value

    @field_validator("horaires_ouverture")
    @classmethod
    def horaires_vides_a_none(cls, value: str | None) -> str | None:
        """[.mark] Blank means "no hours". Never raises.

        ⛔ The GRAMMAR is not checked here, on purpose. This model is also read
        at call set-up on the whole configuration (``service_factory.py``; the
        number conversion's switch did too until 2026-09-15): a validator raising here would kill the call
        on invalid hours stored by hand, which is the opposite of D9. Found by
        the review of 2026-09-15. The grammar is checked on the SAVE route
        (``UpdateWorkflowRequest`` in ``routes/workflow.py``), and at call
        set-up ``injecter_etat_ouverture`` logs and injects nothing.
        """
        if value is None or not value.strip():
            return None
        return value

    @field_validator("external_pbx_lead_headers", mode="before")
    @classmethod
    def strip_lead_headers(cls, value: object) -> object:
        """Trim and de-duplicate while preserving the configured order."""
        if not isinstance(value, list):
            return value
        cleaned: list[str] = []
        for item in value:
            name = item.strip() if isinstance(item, str) else item
            if name and name not in cleaned:
                cleaned.append(name)
        return cleaned


class TextChatInactivityTimeoutConstraints(BaseModel):
    """Backend-owned timeout metadata consumed by generated API clients."""

    default_seconds: int = TEXT_CHAT_INACTIVITY_TIMEOUT_SECONDS
    minimum_seconds: int = MIN_TEXT_CHAT_INACTIVITY_TIMEOUT_SECONDS
    maximum_seconds: int = MAX_TEXT_CHAT_INACTIVITY_TIMEOUT_SECONDS


def get_default_workflow_configurations() -> WorkflowConfigurationDefaults:
    return WorkflowConfigurationDefaults()
