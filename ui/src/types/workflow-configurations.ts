import type {
    AdresseEtablissement,
    AmbientNoiseConfigurationDefaults,
    CallDispositionOption as GeneratedCallDispositionOption,
    OrganizationAiModelConfigurationV2,
    WorkflowConfigurationDefaults as GeneratedWorkflowConfigurationDefaults,
} from "@/client/types.gen";

export type WorkflowConfigurationDefaults = GeneratedWorkflowConfigurationDefaults;

export type AmbientNoiseConfiguration = Omit<
    AmbientNoiseConfigurationDefaults,
    "enabled" | "volume"
> & {
    enabled: boolean;
    volume: number;
    storage_key?: string;
    storage_backend?: string;
    original_filename?: string;
};

export type TurnStopStrategy = NonNullable<GeneratedWorkflowConfigurationDefaults["turn_stop_strategy"]>;
export type TurnStartStrategy = NonNullable<GeneratedWorkflowConfigurationDefaults["turn_start_strategy"]>;
// [.mark] Plan mode-prise-de-notes (D1).
export type FicheModeDeNote = NonNullable<GeneratedWorkflowConfigurationDefaults["fiche_mode_de_note"]>;
// [.mark] Plan postscriptum-note-d-abord (Q1, Q2).
export type OrdreDeLaReponse = NonNullable<GeneratedWorkflowConfigurationDefaults["ordre_de_la_reponse"]>;
// [.mark] Part 2: the clerk's model block. Empty fields come from the
// conversation model; no `api_key` = the conversation's key.
export type GreffierLlm = {
    provider?: string;
    model?: string;
    temperature?: number;
    api_key?: string;
    // Lot 5 bis d'orchestrateur-trois-cerveaux (D11): the clerk asks the provider for a JSON
    // that follows the record's schema; unticked (absent) by default.
    format_garanti?: boolean;
    [cle: string]: unknown;
};
export const DEFAULT_TURN_START_MIN_WORDS = 3;
export const DEFAULT_TTS_MARKDOWN_FILTER_ENABLED = false;
// [.mark] 🔒 Every Pipecat setting this fork exposes on the agent, at the
// value the pipeline ran with BEFORE the patch.
// ⛔ They must equal the Python constants of `workflow_configurations.py`.
// The screen needs its own copy (the generated client is regenerated
// against a running backend), and two copies drift:
// `test_reglages_pipecat_tour_de_parole.py` is where the drift surfaces.
export const DEFAUTS_PIPECAT = {
    user_speech_timeout: 0.6,
    stt_ttfs_p99_latency: null,
    user_turn_stop_timeout: null,
    turn_wait_for_transcript: true,
    turn_start_use_interim: true,
    vad_confidence: 0.7,
    vad_start_secs: 0.2,
    vad_stop_secs: 0.2,
    vad_min_volume: 0.6,
    smart_turn_pre_speech_ms: 500,
    smart_turn_max_duration_secs: 8,
    audio_idle_timeout: 1,
    filter_incomplete_user_turns: false,
    incomplete_short_timeout: 5,
    incomplete_long_timeout: 10,
    audio_in_noise_filter: 'none',
    // ⚠️ The two English texts the pipeline sends today, verbatim. Translating
    // them here would be choosing a value, for every existing agent at once.
    user_idle_prompt:
        "The user has been quiet. Politely and briefly ask if they're still there in the language that the user has been speaking so far.",
    user_idle_goodbye_prompt:
        "The user has been quiet. We will be disconnecting the call now. Wish them a good day in the language that the user has been speaking so far.",
    user_idle_max_prompts: 1,
    tts_push_silence_after_stop: false,
    tts_silence_time_s: 1,
    tts_text_aggregation_mode: 'sentence',
    tts_replacements: [],
    tts_markdown_filter_enabled: false,
    // [.mark] Eteints par defaut : on les allume a la construction d'un agent
    // client, jamais avant. Aucun agent existant ne change de comportement.
    interdire_nom_appelant: false,
    interdire_civilite_appelant: false,
    // [.mark] Plan postscriptum-note-d-abord (C10): off by default.
    retirer_vocatif_appelant: false,
    relecture_des_numeros: false,
    // [.mark] passages-fiables (lot E): off by default.
    laisser_la_parole: false,
    // [.mark] builder-agent-vocal, lot 8: the engine's interventions, ALL ON by default (an agent without the key is on).
    moteur_sorties_de_l_etape: true,
    moteur_sortie_d_impasse: true,
    moteur_parole_avant_outil: true,
    moteur_main_passee: true,
    moteur_ordre_outil_puis_parole: true,
    moteur_compte_rendu_de_phrase: true,
    moteur_phrases_coupees: true,
    moteur_replique_inachevee: true,
    moteur_reponse_muette: true,
    moteur_notes_de_passation: true,
    // [.mark] SA-22 (C18): on by default (silent while every action succeeds).
    moteur_fin_apres_action_non_aboutie: true,
    // [.mark] figeage-v12 (D4): off by default.
    fiche_dans_le_systeme: false,
    // [.mark] agent-facon-tala (C8): off by default.
    fiche_forme_courte: false,
    // [.mark] agent-facon-tala (C3 bis): off by default.
    prechauffer_les_collegues: false,
    // [.mark] agent-facon-tala (C1): off by default.
    reconnaitre_un_outil_ecrit: false,
    // [.mark] passages-fiables (lots F and G): off by default.
    signaler_un_probleme: false,
    alertes_par_mail: false,
    mute_until_first_bot_complete: true,
    mute_during_function_call: true,
    mute_engine_callback: true,
    mute_first_speech: false,
    mute_always: false,
    // [.mark] E1 and E2 (decisions of Evan, 25/09/2026): the greeting is not
    // interruptible, 2 words when it is; hang up after 35 s of agent silence.
    accueil_interruptible: false,
    accueil_mots_minimum: 2,
    raccrochage_silence_agent_s: 35,
    conversion_nombres_transcription: false,
    // ⚠️ ON (decision D5 of 2026-09-16): acts only at steps that collect a town.
    verification_communes: true,
    // The names of the extraction variables that get the town check; a final *
    // means "starts with". Same rule as before the setting existed (2026-09-17).
    variables_commune: 'commune, commune_*, adresse*',
    // [.mark] Same kind of setting for the reference reader (fiche au fil de
    // l'eau, lot 2): the rule written in the code until then.
    variables_reference: 'reference*',
    // 🆕 The sounds (espeak-ng) are what the fork runs on today; the two
    // switches (L18 of 2026-09-17) exist to measure what they bring.
    sons_communes: true,
    verification_voies: true,
    lecture_epellation: true,
    // ⚠️ ON (L2 of 2026-09-16): an organization that filled a trade vocabulary
    // wants every agent to use it.
    lexique_metier: true,
    sons_lexique: true,
    // [.mark] Module Restauration, lots 4 et 5 (lot 13, M8): same defaults as the server (``schemas/workflow_configurations.py``).
    recherche_dans_une_liste: true,
    recherche_liste_seuil_retenu: 0.9,
    recherche_liste_seuil_ambigu: 0.72,
    recherche_liste_son: true,
    recherche_liste_sens: false,
    commande_sur_catalogue: true,
    commande_ordre_impose: true,
    commande_relecture_deux_temps: true,
    commande_vente_en_plus: true,
    commande_notes_libres: true,
    commande_mentions_de_remise: 1,
    commande_fois_avant_la_sortie: 3,
    reservation_fois_avant_la_sortie: 2,
    reservation_boucle_fois_avant_la_sortie: 3,
    commande_moities_prix: 'plus_chere',
    // [.mark] Module Restauration, lot 24: the tool guards, OFF unless the Restaurant settings model (or a person) switches them on.
    garde_arguments_controles: false,
    garde_echec_repete: false,
    garde_nom_d_outil: false,
    garde_une_nouvelle_tentative: false,
    garde_ecritures_en_file: false,
    garde_chiffre_sans_source: false,
    garde_fait_avant_outil: false,
    garde_confirmation_apres_reponse: false,
    garde_prevenir_action_non_aboutie: false,
} as const;

// "provisional_vad" was retired. Definitions saved before then still carry it,
// so map it onto the option the backend now resolves such a value to, rather
// than handing the select a value it has no entry for.
function coerceTurnStartStrategy(value: string): TurnStartStrategy {
    return TURN_START_STRATEGY_OPTIONS.some(o => o.value === value)
        ? (value as TurnStartStrategy)
        : 'default';
}

export const TURN_START_STRATEGY_OPTIONS: Array<{
    value: TurnStartStrategy;
    label: string;
    description: string;
}> = [
    {
        value: 'default',
        label: 'Default',
        description: 'Use the platform default: external STT turn signals when available, otherwise local VAD.',
    },
    {
        value: 'min_words',
        label: 'Minimum words',
        description: 'Wait for a minimum number of transcribed words before interrupting bot speech.',
    },
];

export interface AnswerMessage {
    text?: string;
    recording_id?: string;
    recording_pk?: number;
}

export interface AnswerSupervisorSettings {
    listening_window_ms?: number;
    human_utterance_max_ms?: number;
    machine_utterance_cap_ms?: number;
    classify_budget_ms?: number;
    screening_wait_ms?: number;
    max_screening_rearms?: number;
    voicemail_action?: 'hangup' | 'leave_message';
    voicemail_message?: AnswerMessage;
    screening_message?: AnswerMessage;
}

export interface VoicemailDetectionConfiguration extends AnswerSupervisorSettings {
    enabled: boolean;
    use_workflow_llm: boolean;
    provider?: string;
    model?: string;
    api_key?: string;
    system_prompt?: string;  // Overrides the built-in classifier instructions
}

export const DEFAULT_VOICEMAIL_DETECTION_CONFIGURATION: VoicemailDetectionConfiguration = {
    enabled: false,
    use_workflow_llm: true,
    voicemail_action: 'hangup',
};

export interface TranscriptConfiguration {
    include_end_timestamps: boolean;
}

export interface ExternalPBXFieldMapping {
    context_path: string;
    destination_field: string;
}

export type CallDispositionOption = GeneratedCallDispositionOption;

export const DEFAULT_TRANSCRIPT_CONFIGURATION: TranscriptConfiguration = {
    include_end_timestamps: false,
};

export interface ModelOverrides {
    llm?: {
        provider?: string;
        model?: string;
        api_key?: string;
        [key: string]: unknown;
    };
    tts?: {
        provider?: string;
        model?: string;
        voice?: string;
        api_key?: string;
        [key: string]: unknown;
    };
    stt?: {
        provider?: string;
        model?: string;
        api_key?: string;
        [key: string]: unknown;
    };
    realtime?: {
        provider?: string;
        model?: string;
        voice?: string;
        api_key?: string;
        [key: string]: unknown;
    };
    is_realtime?: boolean;
}

type WorkflowConfigurationBase = Omit<
    GeneratedWorkflowConfigurationDefaults,
    | "ambient_noise_configuration"
    | "max_call_duration"
    | "max_user_idle_timeout"
    | "smart_turn_stop_secs"
    | "turn_start_strategy"
    | "turn_start_min_words"
    | "turn_stop_strategy"
    | "dictionary"
    | "context_compaction_enabled"
    | "tts_cache_enabled"
    | "call_dispositions"
    | "text_chat_inactivity_timeout_seconds"
    | "external_pbx_field_mappings"
    | "external_pbx_lead_headers"
>;

/** [.mark] One field of the agent's call record (`api/schemas/fiche_agent.py`). */
export interface ChampFiche {
    nom: string;
    type: "string" | "number" | "boolean";
    origine: "dicte" | "deduit";
    description: string;
    // Empty (null): deduced from the name, as the server does.
    lecteur: "commune" | "rue" | "date" | "lexique" | "aucun" | null;
    // [.mark] PB3: the only values the field accepts. Empty (null or absent): any.
    valeurs?: string[] | null;
    // [.mark] D7 (correctifs-modules): each note is added, nothing overwritten. Absent: false.
    cumulatif?: boolean;
    // [.mark] Plan postscriptum-note-d-abord: the code copies the caller's words.
    copie_de_la_parole?: boolean;
    // [.mark] C1 (correctifs-banc-34): how many digits the value must hold. Empty (null or absent): no check.
    chiffres?: number | null;
    // [.mark] D3 (correctifs-second-banc-34): the end-of-call pass may fill it. Absent: true.
    rempli_en_fin_d_appel?: boolean;
    // [.mark] Lot 17 (fiche à plusieurs demandes): whole call, or this request. Empty (null or
    // absent): computed from the agent's settings, never written.
    portee?: "appel" | "demande" | null;
    // [.mark] fiabilite-orchestration, lot 1 (G2): the tool whose result writes this field; never
    // the model, the clerk or the end-of-call pass. Empty (null or absent): off.
    rempli_par_outil?: string | null;
    // [.mark] correctifs-apres-banc-commun, lot 8 (K16): the tool that undoes what the filling tool
    // did (cancel); its result writes the field, a failure writes nothing. Empty: off.
    annule_par_outil?: string | null;
    // [.mark] correctifs-apres-banc-v4, lot 2 (6.3): a refusal by the caller does not count as an
    // answer, the field stays missing for the step's guard. Absent: false. The screen box comes at lot 5.
    obligatoire_sans_exception?: boolean;
}

/**
 * [.mark] A record field as the server may send it: every key but the name has
 * a default in `api/schemas/fiche_agent.py`, so the generated client types
 * them optional. Completed here with exactly those defaults, so the screen
 * always handles whole fields; a value that is there is never changed.
 */
export const completerChampsFiche = <T,>(
    champs: T,
): T | ChampFiche[] => {
    if (!Array.isArray(champs)) return champs;
    return champs.map((champ: Partial<ChampFiche> & { nom: string }) => ({
        type: "string",
        origine: "dicte",
        description: "",
        lecteur: null,
        ...champ,
    })) as ChampFiche[];
};

/** [.mark] l-agent-travaille, L4: the after-call of an agent (api/schemas/apres_appel.py). */
export type SmsEnvoi = { actif: boolean; texte: string | null };

/** [.mark] L6: the SMS of the module « sms » (plan sms-recapitulatif). */
export type SmsAgent = {
    expediteur: string | null;
    appelant: SmsEnvoi;
    equipe: SmsEnvoi & { numeros: string[] };
};

/** [.mark] L7: the outage fallback of an agent (api/schemas/panne.py). */
export type PanneAgent = {
    actif: boolean;
    delai_voix_s: number;
    sonnerie_s: number;
    /** Clôture, lot C (D18): Twilio's own voice and language for the fallback sentence (advanced). */
    voix_twilio?: string;
    langue_twilio?: string;
};

export type ApresAppelAgent = {
    actif?: boolean;
    essais?: boolean;
    synthese?: boolean;
    mail?: boolean;
    modules?: string[];
    champs?: Record<string, string>;
    sms?: SmsAgent;
};

/**
 * [.mark] Lot 12 (A6): the waiting sound of the main agent and where it applies.
 * ``son``: absent = the default ringer, ``"aucun"`` = no sound, an object = a file dropped on the agent.
 */
/** [.mark] One rule of a sentence said by the code (theme Phrases), as ``api/schemas/phrases_du_code.py``. */
export interface NoteDeSortie {
    champ: string;
    valeur: string;
}

/** [.mark] « Ensuite » (correctifs-apres-banc-v4, lot 4): say, note in the record, then a final action. */
export interface SortiePhrase {
    phrases?: string[];
    noter?: NoteDeSortie | null;
    action?: "continuer" | "modele" | "transferer" | "raccrocher" | "rendre_la_main" | "aller_a_une_etape" | null;
    destination?: string | null;
}

export interface ReglePhrase {
    motif: string;
    portee?: "groupe" | "agent" | "etape";
    etape?: string | null;
    /** The step's node identifier: renaming the step keeps its rules (lot 4). */
    etape_id?: string | null;
    /** The tools a tool cause aims at; empty: all. */
    outils?: string[];
    variantes?: string[];
    ordre?: "tournees" | "dans_l_ordre";
    delai_s?: number | null;
    redite_s?: number | null;
    max_par_attente?: number | null;
    max_par_appel?: number | null;
    ensuite?: SortiePhrase;
    texte_de_l_agent?: boolean;
    active?: boolean;
}

export interface AttenteDuGroupe {
    son?: "aucun" | { storage_key: string; storage_backend: string; original_filename?: string } | null;
    duree_min_s?: number | null;
    passation?: boolean;
    transfert_humain?: boolean;
    phrase_pont?: string | null;
    delai_phrase_pont_s?: number | null;
}

export interface ConsigneDeSecurite {
    actif?: boolean;
    phrase?: string;
}

/** [.mark] U11: see `api/schemas/publication.py`. */
export type PositionControle = "eteint" | "previent" | "bloque";
export interface PublicationAgent {
    controles?: Partial<Record<"tests_obligatoires" | "bilan_du_prompt" | "liste_vocale" | "attaques" | "garde_fous" | "variables" | "briques" | "outils" | "sans_effet" | "sortie_d_impasse" | "deux_webhooks" | "valeur_en_dur" | "verbe_ecran" | "action_sans_outil" | "sortie_non_citee", PositionControle>> & {
        /** K5: only off or warns, never blocks. */
        poids_agent?: "eteint" | "previent";
        /** T5 and T6 (lot 26): only off or warns, never blocks. */
        systeme_sans_outil?: "eteint" | "previent";
        description_d_outil?: "eteint" | "previent";
    };
    deploiement?: { actif?: boolean };
}

/** [.mark] U3 quinquies (E68): see `api/schemas/securite_conversation.py`. */
export interface SecuriteConversation {
    manipulation?: ConsigneDeSecurite;
    confidentialite?: ConsigneDeSecurite;
    role?: ConsigneDeSecurite;
    urgence?: ConsigneDeSecurite & { transfert?: boolean };
    jamais?: { outils?: boolean; recitation?: boolean; mots?: number; phrase?: string };
    ecoute?: {
        actif?: boolean;
        sensibilite?: "prudente" | "normale" | "large";
        sur_manipulation?: "rappel" | "noter";
        sur_detresse?: "urgence" | "noter";
        consigne?: string;
    };
    marquer?: boolean;
    /** [.mark] L3e: the emergency safeguard of the code (words and phrases, no model call), off by default. */
    garde_urgence?: { actif?: boolean; numero?: string; mots_en_plus?: string[] };
}

export type WorkflowConfigurations = WorkflowConfigurationBase & {
    ambient_noise_configuration: AmbientNoiseConfiguration;
    max_call_duration: number;  // Maximum call duration in seconds
    max_user_idle_timeout: number;  // Maximum user idle time in seconds
    smart_turn_stop_secs: number;  // Timeout in seconds for incomplete turn detection
    turn_start_strategy: TurnStartStrategy;  // Strategy for detecting start of user turn/interruption
    turn_start_min_words: number;  // Minimum transcribed words required for minimum-word interruptions
    turn_stop_strategy: TurnStopStrategy;  // Strategy for detecting end of user turn
    dictionary?: string;  // Comma-separated words for voice agent to listen for
    voicemail_detection?: VoicemailDetectionConfiguration;
    transcript_configuration: TranscriptConfiguration;
    context_compaction_enabled: boolean;  // Summarize context on node transitions to remove stale tool calls
    tts_cache_enabled: boolean;
    call_dispositions: CallDispositionOption[];  // Allowed terminal business outcomes
    text_chat_inactivity_timeout_seconds?: number;  // End inactive text chats after this many seconds
    external_pbx_field_mappings: ExternalPBXFieldMapping[];
    external_pbx_lead_headers: string[];  // Extra lead fields to capture from the inbound INVITE
    model_overrides?: ModelOverrides;  // Per-workflow model configuration overrides
    // [.mark] Opening hours in the readable French format. Empty (null): no
    // opening state is computed at call start, exactly as before.
    horaires_ouverture?: string | null;
    // [.mark] Business address for this agent. Empty (null): the organization's
    // address is used.
    adresse_etablissement?: AdresseEtablissement | null;
    // [.mark] Chantier agents-specialises, lot 11 (F1): the fiche this agent serves, chosen in its theme « Business ».
    // Absent or null: an agent without a fiche, which behaves as before.
    etablissement_id?: string | null;
    // [.mark] Chantier agents-specialises, lots 2 and 10 (A10): set on a specialised agent by the group routes,
    // read by the screen only (a specialised agent serves the establishment of the call).
    agent_principal_id?: number | null;
    // [.mark] Chantier agents-specialises, lots 10 and 12 (A5, A6, A7, A10, A18): the settings of a GROUP,
    // carried by its main agent (copied into its specialised agents at each save of the main agent).
    // Absent means the default of a group (see the screen) or, for a lone agent, the behaviour of before.
    agents_specialises?: number[];
    passations_max_par_appel?: number | null;
    passation_sans_resume_jusqua?: number | null;
    prechauffage_agents?: boolean | null;
    un_seul_renvoi_par_appel?: boolean | null;
    attente?: AttenteDuGroupe | null;
    // [.mark] The sentence the code itself says when a called agent arrives on a step that transfers the call
    // to a person (business open), before the transfer starts. Empty or absent: the model speaks, as before.
    transfert_humain?: { phrase_mise_en_relation?: string | null } | null;
    // [.mark] Lot 12 (A10): a specialised agent that keeps its OWN brain instead of the main agent's.
    cerveau_propre?: boolean;
    // [.mark] The call record filled by the noter_information tool (fiche au
    // fil de l'eau). Off by default: the tool is not offered at all.
    fiche_au_fil_de_leau?: boolean;
    // [.mark] Plan mode-prise-de-notes: how the record is written. Absent means
    // the tool, the behaviour of before.
    fiche_mode_de_note?: FicheModeDeNote;
    // [.mark] Plan porte-parlee: transitions taken inside the reply. Postscript
    // only; absent means off, the behaviour of before.
    portes_dans_la_reponse?: boolean;
    // [.mark] Plan postscriptum-note-d-abord: the order of the reply in Postscript.
    // Absent means the order of before (transition, reply, note).
    ordre_de_la_reponse?: OrdreDeLaReponse | null;
    // [.mark] Plan postscriptum-note-d-abord: our readers' hints shown to the model.
    // Postscript only; absent means on.
    indices_des_modules?: boolean | null;
    // [.mark] Lot E d'agent-leger-greffier (P1): the steps' field labels, every mode.
    etiquettes_des_etapes?: boolean;
    // [.mark] Lot 2 d'orchestrateur-trois-cerveaux (D4): « Known: name, town » next to the question.
    fiche_deja_connu?: boolean;
    // [.mark] figeage-v12 (D4): the record's state at the end of the system instruction, not as a caller message.
    fiche_dans_le_systeme?: boolean;
    // [.mark] agent-facon-tala (C8): the record's block without its instructions (the prompt carries them).
    fiche_forme_courte?: boolean;
    // [.mark] agent-facon-tala (C1): a reply that is only a tool name becomes the call of that tool.
    // [.mark] agent-facon-tala (C3 bis): the colleagues' prompts read ahead at the start of the call (cache warm-up).
    prechauffer_les_collegues?: boolean;
    reconnaitre_un_outil_ecrit?: boolean;
    // [.mark] Lot 2 d'orchestrateur-trois-cerveaux (B2): the end-of-call safety net of a specialised agent.
    filet_de_fin?: boolean;
    // [.mark] greffier-conversation, lot E (C4): the code launches the transfer on arrival.
    transfert_garanti?: boolean;
    // [.mark] Chantier repliques-coupees, D1: the model trace (Agent theme, Diagnostic; test agents).
    trace_requetes_modele?: boolean;
    // [.mark] Chantier repliques-coupees, D10: the reasoning effort of the retry of a cut reply.
    reflexion_de_relance?: "none" | "minimal" | "low" | "medium" | "high" | null;
    // [.mark] Chantier postscriptum-et-communes, B5: Postscript, « note, reply » order only.
    phrase_sans_redemande?: boolean;
    // [.mark] Chantier langwatch-et-fenetre-du-run, lot 4 (Pipecat ticket 5960):
    // the model's reply after a tool is kept when the result beats the end of the
    // caller's turn. Absent means off, Pipecat's behaviour.
    relance_apres_outil?: boolean;
    // [.mark] Lot 3 of cloture-code-avant-migration (Pipecat 1.12): ask the caller to repeat
    // after an interruption nothing was transcribed from. Absent means off, as before 1.12.
    relance_tour_vide?: boolean;
    // [.mark] Chantier l-agent-travaille, L4 (A6): what this agent does after the call.
    // Absent or off: nothing is written or sent, the behaviour of before.
    apres_appel?: ApresAppelAgent | null;
    // [.mark] L7: the outage fallback of the agent (off by default).
    panne?: Partial<PanneAgent> | null;
    // [.mark] Chantier l-agent-collegue, L1 (C5): the team given to the agent as
    // {{equipe}} at pick-up. Absent means off, the behaviour of before.
    equipe_connue?: boolean;
    // [.mark] Chantier l-agent-collegue, L6 (V7): the caller's verification and the record's
    // reading, for this agent. Absent means off, the behaviour of before.
    verification_appelant?: boolean;
    // [.mark] Chantier l-agent-collegue, L7 (QD1): « Check the data » and the fields recognised by
    // their name. Absent means off and the defaults, the behaviour of before.
    controle_donnees?: boolean;
    variables_telephone?: string;
    variables_code_postal?: string;
    variables_courriel?: string;
    variables_date?: string;
    // [.mark] Part 2: the clerk's model, shaped like a model override (its key
    // comes back masked and is restored on save), and its instructions (absent:
    // the generic ones written in the code).
    greffier_llm?: GreffierLlm | null;
    // [.mark] passages-fiables (lot B): the arbiter's model block, same shape as the clerk's (no `format_garanti`).
    arbitre_llm?: GreffierLlm | null;
    greffier_consigne?: string | null;
    // [.mark] Lot 4 d'orchestrateur-trois-cerveaux (D13): the background brain of this agent. Five keys,
    // all off or empty by default (the agent plays the call of before). Its model is shaped like the
    // clerk's (key masked, restored on save).
    travail_actif?: boolean;
    travail_llm?: GreffierLlm | null;
    travail_consigne?: string | null;
    travail_outils?: string[];
    travail_delai_max_s?: number;
    // [.mark] fiabilite-orchestration, lot 4 (F20, F26, C5): the model guard and the fallback brains.
    delai_garde_modele_s?: number | null;
    /** Lot « façon Tala par motif » (T3): the size the brain handles, in characters. Empty = no threshold. */
    cerveau_plafond_prompt?: number | null;
    cerveau_poids_max?: number | null;
    cerveau_de_repli?: GreffierLlm | null;
    travail_llm_repli?: GreffierLlm | null;
    // [.mark] fiabilite-orchestration, lot 4 bis (F15, F17, F18, F23): the rules of the sentences said by the code.
    phrases_regles?: ReglePhrase[] | null;
    // [.mark] correctifs-apres-banc-v4, lot 4 (4.6): the one common setting of the theme Phrases.
    phrases_repos_s?: number | null;
    fiche_champs?: ChampFiche[];
    // [.mark] Chantier correctifs-modules, lot 4 bis: write the flow map into the
    // prompts at every save. Off by default: the save is unchanged.
    generer_schema_parcours?: boolean;
    // [.mark] Clôture, lot C: forbid loops between steps (the graph editor refuses a link that closes a cycle). Off by default.
    empecher_boucles?: boolean;
    // [.mark] Pipecat settings this fork exposes on the agent. Every default
    // reproduces the value the pipeline hardcodes TODAY: an agent that fills in
    // nothing behaves exactly as before.
    tts_markdown_filter_enabled: boolean;  // Strip markdown before the text reaches the voice
    tts_push_silence_after_stop: boolean;  // Off until now: the duration below did nothing
    tts_silence_time_s: number;
    tts_text_aggregation_mode: 'sentence' | 'token';
    tts_replacements: string[];  // heard:spoken, matched literally
    interdire_nom_appelant: boolean;  // [.mark] ne jamais PRONONCER le nom de l'appelant
    interdire_civilite_appelant: boolean;  // [.mark] ni sa civilite
    // [.mark] voix-soniox, lot 7 (D21): the expression tags allowed before the voice, without brackets.
    // `null` or absent = the voice's own default; `[]` = every bracket removed.
    tts_balises_permises?: string[] | null;
    retirer_vocatif_appelant?: boolean;  // [.mark] M93: only the name used to address the caller
    relecture_des_numeros?: boolean;  // [.mark] C10: a read-back phone number corrected by the code
    // [.mark] U3 quinquies (E68): the safety of the conversation, three layers, all off by default.
    securite_conversation?: SecuriteConversation | null;
    /** [.mark] Clôture, lot B (D17): reusable blocks live ("direct") or frozen at publication ("fige"); empty = frozen on a protected agent. */
    blocs_mode?: "direct" | "fige" | null;
    /** [.mark] D17: the same choice per block (slug), stronger than the agent's. */
    blocs_modes?: Record<string, "direct" | "fige"> | null;
    publication?: PublicationAgent | null;  // [.mark] U11: the checks before publishing, the progressive deployment
    laisser_la_parole?: boolean;  // [.mark] passages-fiables E: the agent can let the caller take their time
    moteur_sorties_de_l_etape?: boolean;  // [.mark] builder-agent-vocal lot 8: engine intervention, on unless false
    moteur_sortie_d_impasse?: boolean;  // [.mark] builder-agent-vocal lot 8: engine intervention, on unless false
    moteur_parole_avant_outil?: boolean;  // [.mark] builder-agent-vocal lot 8: engine intervention, on unless false
    moteur_main_passee?: boolean;  // [.mark] builder-agent-vocal lot 8: engine intervention, on unless false
    moteur_ordre_outil_puis_parole?: boolean;  // [.mark] builder-agent-vocal lot 8: engine intervention, on unless false
    moteur_compte_rendu_de_phrase?: boolean;  // [.mark] builder-agent-vocal lot 8: engine intervention, on unless false
    moteur_phrases_coupees?: boolean;  // [.mark] builder-agent-vocal lot 8: engine intervention, on unless false
    moteur_replique_inachevee?: boolean;  // [.mark] builder-agent-vocal lot 8: engine intervention, on unless false
    moteur_reponse_muette?: boolean;  // [.mark] builder-agent-vocal lot 8: engine intervention, on unless false
    moteur_notes_de_passation?: boolean;  // [.mark] builder-agent-vocal lot 8: engine intervention, on unless false
    moteur_fin_apres_action_non_aboutie?: boolean;  // [.mark] SA-22 (C18): the end of the call is refused once while an action has not succeeded, on unless false
    signaler_un_probleme?: boolean;  // [.mark] passages-fiables F: the agent can flag, silently, that it is lost
    alertes_par_mail?: boolean;  // [.mark] passages-fiables G: one grouped mail per call that raised alerts
    mute_until_first_bot_complete: boolean;
    mute_during_function_call: boolean;
    mute_engine_callback: boolean;
    mute_first_speech: boolean;
    mute_always: boolean;
    accueil_interruptible: boolean;  // [.mark] E1: the caller can cut the greeting
    accueil_mots_minimum: number;  // [.mark] E1: words needed to cut it
    raccrochage_silence_agent_s: number;  // [.mark] E2: agent silence before hanging up
    conversion_nombres_transcription: boolean;  // Dictated numbers reach the model as digits
    verification_communes: boolean;  // Town the caller names checked against the list of communes
    variables_commune: string;  // Extraction variables that trigger it, comma separated, final * = starts with
    variables_reference: string;  // Same, for the reference reader (invoice, quote, order numbers)
    sons_communes: boolean;  // The pronunciation library used to recognise towns
    verification_voies: boolean;  // Street the caller names checked against the streets of their commune
    lecture_epellation: boolean;  // Letters the caller spells out, read and copied exactly
    lexique_metier: boolean;  // The organization's trade vocabulary: listened for, corrected, pronounced
    sons_lexique: boolean;  // The pronunciation library used to recognise the trade names
    recherche_dans_une_liste: boolean;  // [.mark] Closed-list search (menu items, brands of a trade)
    recherche_liste_seuil_retenu: number;  // Score from which an item is picked
    recherche_liste_seuil_ambigu: number;  // Score from which an item is offered as a choice
    recherche_liste_son: boolean;  // Sounds compared in addition to the spelling
    recherche_liste_sens: boolean;  // Items closest in meaning proposed too
    commande_sur_catalogue: boolean;  // Order taken on a closed catalogue
    commande_ordre_impose: boolean;  // Zone asked before any item
    commande_relecture_deux_temps: boolean;  // Read back first, saved once the caller agrees
    commande_vente_en_plus: boolean;  // One offer of something more per order
    commande_notes_libres: boolean;  // Free note on an item
    commande_mentions_de_remise: number;  // Mentions of a discount per call
    commande_fois_avant_la_sortie: number;  // Repeats in an order before offering a message
    reservation_fois_avant_la_sortie: number;  // Misunderstandings in a reservation before offering a message
    reservation_boucle_fois_avant_la_sortie: number;  // Repeats in a reservation before offering a message
    commande_moities_prix: 'plus_chere' | 'moyenne' | 'somme';  // Price of a half-and-half item
    garde_arguments_controles: boolean;  // [.mark] Tool guards (lot 24), off by default
    garde_echec_repete: boolean;
    garde_nom_d_outil: boolean;
    garde_une_nouvelle_tentative: boolean;
    garde_ecritures_en_file: boolean;
    garde_chiffre_sans_source: boolean;
    garde_fait_avant_outil: boolean;
    garde_confirmation_apres_reponse: boolean;
    garde_prevenir_action_non_aboutie: boolean;
    user_speech_timeout: number;  // Seconds the caller may pause before the agent answers
    stt_ttfs_p99_latency: number | null;  // Empty = the value Pipecat measured for the provider
    user_turn_stop_timeout: number | null;  // Empty = 5 s, or 30 s in external-turn mode
    turn_wait_for_transcript: boolean;
    turn_start_use_interim: boolean;
    vad_confidence: number;
    vad_start_secs: number;
    vad_stop_secs: number;
    vad_min_volume: number;
    smart_turn_pre_speech_ms: number;
    smart_turn_max_duration_secs: number;
    audio_idle_timeout: number;
    filter_incomplete_user_turns: boolean;
    incomplete_short_timeout: number;
    incomplete_long_timeout: number;
    audio_in_noise_filter: 'none' | 'rnnoise';
    user_idle_prompt: string;
    user_idle_goodbye_prompt: string;
    user_idle_max_prompts: number;
    model_configuration_v2_override?: OrganizationAiModelConfigurationV2;  // Full v2 model configuration override
    [key: string]: unknown;  // Allow additional properties for future configurations
};

const FALLBACK_WORKFLOW_CONFIGURATIONS: WorkflowConfigurations = {
    ambient_noise_configuration: {
        enabled: false,
        volume: 0.3
    },
    max_call_duration: 600,
    max_user_idle_timeout: 10,  // 10 seconds
    smart_turn_stop_secs: 2,  // 2 seconds
    turn_start_strategy: 'default',  // Default to platform-chosen user turn start detection
    turn_start_min_words: DEFAULT_TURN_START_MIN_WORDS,
    turn_stop_strategy: 'transcription',  // Default to transcription-based detection
    dictionary: '',
    transcript_configuration: DEFAULT_TRANSCRIPT_CONFIGURATION,
    context_compaction_enabled: false,
    tts_cache_enabled: false,
    call_dispositions: [],
    external_pbx_field_mappings: [],
    external_pbx_lead_headers: [],
    ...DEFAUTS_PIPECAT,
    // ⛔ Re-stated mutable: DEFAUTS_PIPECAT is `as const` so its empty array
    // is readonly, and the configuration type this fallback feeds is not.
    tts_replacements: [],
};

// ⛔ Mutable: DEFAUTS_PIPECAT is `as const`, so its list default is readonly,
// and the configuration type this feeds is not.
type ReglagesPipecatResolus = {
    -readonly [K in keyof typeof DEFAUTS_PIPECAT]: K extends "tts_replacements"
        ? string[]
        // Free text: its default must not narrow the type to that one literal.
        : K extends "variables_commune" | "variables_reference"
          ? string
          : (typeof DEFAUTS_PIPECAT)[K];
};

function resoudreReglagesPipecat(
    configurations?: Partial<WorkflowConfigurations> | null,
    defaults?: WorkflowConfigurationDefaults | null,
): ReglagesPipecatResolus {
    const resolus = {} as Record<string, unknown>;
    for (const cle of Object.keys(DEFAUTS_PIPECAT)) {
        const surAgent = (configurations as Record<string, unknown> | null | undefined)?.[cle];
        const surOrganisation = (defaults as Record<string, unknown> | null | undefined)?.[cle];
        resolus[cle] =
            surAgent
            ?? surOrganisation
            ?? DEFAUTS_PIPECAT[cle as keyof ReglagesPipecatResolus];
    }
    return resolus as ReglagesPipecatResolus;
}

export function resolveWorkflowConfigurations(
    configurations?: Partial<WorkflowConfigurations> | null,
    defaults?: WorkflowConfigurationDefaults | null,
): WorkflowConfigurations {
    return {
        ...FALLBACK_WORKFLOW_CONFIGURATIONS,
        ...defaults,
        ...configurations,
        ambient_noise_configuration: {
            ...FALLBACK_WORKFLOW_CONFIGURATIONS.ambient_noise_configuration,
            ...defaults?.ambient_noise_configuration,
            ...configurations?.ambient_noise_configuration,
        },
        max_call_duration:
            configurations?.max_call_duration
            ?? defaults?.max_call_duration
            ?? FALLBACK_WORKFLOW_CONFIGURATIONS.max_call_duration,
        max_user_idle_timeout:
            configurations?.max_user_idle_timeout
            ?? defaults?.max_user_idle_timeout
            ?? FALLBACK_WORKFLOW_CONFIGURATIONS.max_user_idle_timeout,
        smart_turn_stop_secs:
            configurations?.smart_turn_stop_secs
            ?? defaults?.smart_turn_stop_secs
            ?? FALLBACK_WORKFLOW_CONFIGURATIONS.smart_turn_stop_secs,
        turn_start_strategy: coerceTurnStartStrategy(
            configurations?.turn_start_strategy
            ?? defaults?.turn_start_strategy
            ?? FALLBACK_WORKFLOW_CONFIGURATIONS.turn_start_strategy,
        ),
        turn_start_min_words:
            configurations?.turn_start_min_words
            ?? defaults?.turn_start_min_words
            ?? FALLBACK_WORKFLOW_CONFIGURATIONS.turn_start_min_words,
        turn_stop_strategy:
            configurations?.turn_stop_strategy
            ?? defaults?.turn_stop_strategy
            ?? FALLBACK_WORKFLOW_CONFIGURATIONS.turn_stop_strategy,
        dictionary:
            configurations?.dictionary
            ?? defaults?.dictionary
            ?? FALLBACK_WORKFLOW_CONFIGURATIONS.dictionary,
        context_compaction_enabled:
            configurations?.context_compaction_enabled
            ?? defaults?.context_compaction_enabled
            ?? FALLBACK_WORKFLOW_CONFIGURATIONS.context_compaction_enabled,
        tts_cache_enabled:
            configurations?.tts_cache_enabled
            ?? defaults?.tts_cache_enabled
            ?? FALLBACK_WORKFLOW_CONFIGURATIONS.tts_cache_enabled,
        call_dispositions:
            configurations?.call_dispositions
            ?? defaults?.call_dispositions
            ?? FALLBACK_WORKFLOW_CONFIGURATIONS.call_dispositions,
        text_chat_inactivity_timeout_seconds:
            configurations?.text_chat_inactivity_timeout_seconds
            ?? defaults?.text_chat_inactivity_timeout_seconds,
        external_pbx_field_mappings:
            configurations?.external_pbx_field_mappings
            ?? defaults?.external_pbx_field_mappings
            ?? FALLBACK_WORKFLOW_CONFIGURATIONS.external_pbx_field_mappings,
        external_pbx_lead_headers:
            configurations?.external_pbx_lead_headers
            // Cast until `npm run generate-client` runs against a backend
            // carrying this field; the generated defaults type predates it.
            ?? (defaults?.external_pbx_lead_headers as string[] | undefined)
            ?? FALLBACK_WORKFLOW_CONFIGURATIONS.external_pbx_lead_headers,
        // [.mark] ⛔ `??`, not a spread: a stored configuration carries explicit
        // JSON nulls for keys the client never touched, and spreading them would
        // draw an empty field where the pipeline runs a value.
        ...resoudreReglagesPipecat(configurations, defaults),
        // [.mark] Same value the spreads above chose, completed field by field.
        fiche_champs: completerChampsFiche(
            { ...defaults, ...configurations }.fiche_champs,
        ) as ChampFiche[] | undefined,
        transcript_configuration: {
            ...DEFAULT_TRANSCRIPT_CONFIGURATION,
            ...(defaults?.transcript_configuration as Partial<TranscriptConfiguration> | undefined),
            ...(configurations?.transcript_configuration as Partial<TranscriptConfiguration> | undefined),
        },
    };
}
