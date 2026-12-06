import { moduleDeLaCle } from "../modules-agent";

/**
 * [.mark] One modification per setting of the agent settings page.
 *
 * The contract between the page as it was (14 cards, `ef03ef5e`) and the page
 * in 8 themes (chantier reorganisation-ecran-reglages, decision D1: « on range,
 * on ne change pas la logique »). Step 1 played every case on the OLD cards and
 * froze what each save sent (`charges-utiles-agent.json`). From step 4 on, the
 * same cases are played on the themes, and each payload must be identical.
 *
 * A case names the card the setting came from AND the theme it goes to
 * (convention § 2). The gestures only use what both screens share: element
 * ids, accessible names, visible labels of the reused Dograh components.
 */

export type CarteOrigine =
    | "general"
    | "speech-tuning"
    | "call-record"
    | "opening-hours"
    | "business-address"
    | "models"
    | "variables"
    | "dictionary"
    | "voicemail"
    | "deployment"
    // A setting added AFTER the reorganisation (chantier correctifs-modules):
    // there was no original card. Its payload is the theme's, frozen once.
    | "ajout-mark";

export type ThemeAgent =
    | "agent"
    | "briques"
    | "ecoute"
    | "modules"
    | "tour"
    | "voix"
    | "rythme"
    | "phrases"
    | "donnees"
    | "interventions"
    | "securite"
    | "etablissement";

export type Geste =
    | { type: "interrupteur"; id: string }
    | { type: "saisir"; id?: string; libelle?: string; indication?: string; valeur: string }
    | { type: "choisir"; id: string; valeur: string }
    | { type: "etiquette"; id: string; valeur: string }
    | { type: "cliquer"; nom: string }
    | { type: "radio"; nom: string }
    // Lot 4 d'orchestrateur-trois-cerveaux: a checkbox found by (part of) its name, the tool list's.
    | { type: "case"; nom: string };

export interface CasAgent {
    id: string;
    carte: CarteOrigine;
    theme: ThemeAgent;
    /** The keys of the configuration this case changes (for the inventory). */
    cles: string[];
    gestes: Geste[];
    /**
     * [.mark] Chantier agents-specialises, lot 12: keys added to the reference configuration FOR THIS CASE
     * ONLY (a main agent has `agents_specialises`, a specialised one `agent_principal_id`). The payload is
     * then compared with THAT configuration, so every other case keeps the lone agent's reference.
     */
    config?: Record<string, unknown>;
    /**
     * True when the gestures themselves save (a button of the reused component,
     * not the card's or the theme's). Otherwise the card's / theme's button is
     * pressed after the gestures.
     */
    enregistreSeul?: boolean;
}

/** The Save button of each ORIGINAL card, as it read on `ef03ef5e`. */
export const BOUTON_DE_LA_CARTE: Record<CarteOrigine, string | null> = {
    general: "Save General Settings",
    "speech-tuning": "Save Speech Tuning",
    "call-record": "Save Call Record",
    "opening-hours": "Save Opening Hours",
    "business-address": "Save Business Address",
    models: null,
    variables: "Save Variables",
    dictionary: "Save Dictionary",
    voicemail: "Save Voicemail Settings",
    deployment: null,
    "ajout-mark": null,
};

const inter = (id: string): Geste => ({ type: "interrupteur", id });
const saisir = (id: string, valeur: string): Geste => ({ type: "saisir", id, valeur });
const choisir = (id: string, valeur: string): Geste => ({ type: "choisir", id, valeur });

const c = (
    id: string,
    carte: CarteOrigine,
    theme: ThemeAgent,
    cles: string[],
    gestes: Geste[],
    enregistreSeul = false,
    config?: Record<string, unknown>,
): CasAgent => ({ id, carte, theme, cles, gestes, enregistreSeul, ...(config ? { config } : {}) });

// [.mark] Lot 12: the configurations a group's cases start from.
const PRINCIPAL = { agents_specialises: [] };
const SPECIALISE = { agent_principal_id: 5 };

export const CAS_AGENT: CasAgent[] = [
    // ---- General (Dograh) -------------------------------------------------
    c("nom", "general", "agent", ["name"], [saisir("workflow_name", "Accueil modifié")]),
    c("schema-parcours", "ajout-mark", "agent", ["generer_schema_parcours"], [inter("generer_schema_parcours")]),
    c("empecher-boucles", "ajout-mark", "agent", ["empecher_boucles"], [inter("empecher_boucles")]),
    // Chantier repliques-coupees, lot 6 bis (D16): the model request trace, frozen once.
    c("trace-requetes-modele", "ajout-mark", "agent", ["trace_requetes_modele"], [inter("trace_requetes_modele")]),
    // Chantier schema-parcours-unique (C2, C6): the retry reasoning, Agent theme, always shown.
    c("reflexion-de-relance", "ajout-mark", "agent", ["reflexion_de_relance"], [choisir("reflexion_de_relance", "low")]),
    c("ambiance", "general", "voix", ["ambient_noise_configuration.enabled"], [inter("ambient-noise-enabled")]),
    c("ambiance-volume", "general", "voix", ["ambient_noise_configuration.volume"], [saisir("ambient-volume", "0.7")]),
    c("fin-de-tour", "general", "tour", ["turn_stop_strategy"], [choisir("turn_stop_strategy", "transcription")]),
    c("smart-turn-delai", "general", "tour", ["smart_turn_stop_secs"], [saisir("smart_turn_stop_secs", "3")]),
    c("interruption", "general", "tour", ["turn_start_strategy"], [choisir("turn_start_strategy", "default")]),
    c("interruption-mots", "general", "tour", ["turn_start_min_words"], [saisir("turn_start_min_words", "5")]),
    c("transcription-horodatee", "general", "donnees", ["transcript_configuration.include_end_timestamps"], [inter("transcript-end-timestamps-enabled")]),
    c("compaction", "general", "donnees", ["context_compaction_enabled"], [inter("context-compaction-enabled")]),
    c("cache-voix", "general", "voix", ["tts_cache_enabled"], [inter("tts-cache-enabled")]),
    c("issues-eteintes", "general", "donnees", ["call_dispositions"], [inter("call-disposition-extraction-enabled")]),
    c("duree-max", "general", "rythme", ["max_call_duration"], [saisir("max_call_duration", "900")]),
    c("silence-relance", "general", "rythme", ["max_user_idle_timeout"], [saisir("max_user_idle_timeout", "15")]),
    c("pbx-correspondance", "general", "donnees", ["external_pbx_field_mappings"], [
        { type: "saisir", libelle: "Gathered context field 1", valeur: "urgence" },
    ]),
    c("pbx-prospect", "general", "donnees", ["external_pbx_lead_headers"], [
        { type: "saisir", libelle: "External PBX lead field 1", valeur: " last_name " },
    ]),

    // ---- Speech Tuning (.mark) --------------------------------------------
    // cloture-code, F8 (M4): these cards moved to the theme « Modules » (one sub-menu each, opened first:
    // `AUTOUR_DU_CAS`); the payloads frozen on the page as it was stay the contract.
    c("nombres", "speech-tuning", "modules", ["conversion_nombres_transcription"], [inter("conversion_nombres_transcription")]),
    c("variables-reference", "speech-tuning", "modules", ["variables_reference"], [saisir("variables_reference", "reference*, facture")]),
    // Chantier l-agent-collegue, L7 (QD1): « Field recognition », frozen once.
    c("controle-donnees", "ajout-mark", "modules", ["controle_donnees"], [inter("controle_donnees")]),
    c("variables-telephone", "ajout-mark", "modules", ["controle_donnees", "variables_telephone"], [inter("controle_donnees"), saisir("variables_telephone", "portable, telephone*")]),
    c("variables-code-postal", "ajout-mark", "modules", ["controle_donnees", "variables_code_postal"], [inter("controle_donnees"), saisir("variables_code_postal", "cp")]),
    c("variables-courriel", "ajout-mark", "modules", ["controle_donnees", "variables_courriel"], [inter("controle_donnees"), saisir("variables_courriel", "mail_contact")]),
    c("variables-date", "ajout-mark", "modules", ["controle_donnees", "variables_date"], [inter("controle_donnees"), saisir("variables_date", "date*, jour_*")]),
    c("communes", "speech-tuning", "modules", ["verification_communes"], [inter("verification_communes")]),
    c("variables-commune", "speech-tuning", "modules", ["variables_commune"], [saisir("variables_commune", "ville, adresse*")]),
    c("sons-communes", "speech-tuning", "modules", ["sons_communes"], [inter("sons_communes")]),
    c("voies", "speech-tuning", "modules", ["verification_voies"], [inter("verification_voies")]),
    c("epellation", "speech-tuning", "modules", ["lecture_epellation"], [inter("lecture_epellation")]),
    c("lexique", "speech-tuning", "modules", ["lexique_metier"], [inter("lexique_metier")]),
    c("sons-lexique", "speech-tuning", "modules", ["sons_lexique"], [inter("sons_lexique")]),
    // Module Restauration, lots 4 et 5 (lot 13, M8) : frozen once. Each case opens its module first (`AUTOUR_DU_CAS`).
    c("recherche-liste", "ajout-mark", "modules", ["recherche_dans_une_liste"], [inter("recherche_dans_une_liste")]),
    c("recherche-liste-son", "ajout-mark", "modules", ["recherche_liste_son"], [inter("recherche_liste_son")]),
    c("recherche-liste-sens", "ajout-mark", "modules", ["recherche_liste_sens"], [inter("recherche_liste_sens")]),
    c("commande-catalogue", "ajout-mark", "modules", ["commande_sur_catalogue"], [inter("commande_sur_catalogue")]),
    c("commande-ordre-impose", "ajout-mark", "modules", ["commande_ordre_impose"], [inter("commande_ordre_impose")]),
    c("commande-relecture", "ajout-mark", "modules", ["commande_relecture_deux_temps"], [inter("commande_relecture_deux_temps")]),
    c("commande-vente-en-plus", "ajout-mark", "modules", ["commande_vente_en_plus"], [inter("commande_vente_en_plus")]),
    c("commande-notes-libres", "ajout-mark", "modules", ["commande_notes_libres"], [inter("commande_notes_libres")]),
    c("recherche-liste-seuil-retenu", "ajout-mark", "modules", ["recherche_liste_seuil_retenu"], [saisir("recherche_liste_seuil_retenu", "0.85")]),
    c("recherche-liste-seuil-ambigu", "ajout-mark", "modules", ["recherche_liste_seuil_ambigu"], [saisir("recherche_liste_seuil_ambigu", "0.7")]),
    c("commande-mentions-remise", "ajout-mark", "modules", ["commande_mentions_de_remise"], [saisir("commande_mentions_de_remise", "2")]),
    c("commande-fois-sortie", "ajout-mark", "modules", ["commande_fois_avant_la_sortie"], [saisir("commande_fois_avant_la_sortie", "4")]),
    c("reservation-fois-sortie", "ajout-mark", "modules", ["reservation_fois_avant_la_sortie"], [saisir("reservation_fois_avant_la_sortie", "4")]),
    c("reservation-boucle-fois-sortie", "ajout-mark", "modules", ["reservation_boucle_fois_avant_la_sortie"], [saisir("reservation_boucle_fois_avant_la_sortie", "4")]),
    c("commande-moities-prix", "ajout-mark", "modules", ["commande_moities_prix"], [choisir("commande_moities_prix", "moyenne")]),
    // Module Restauration, lot 24 (lot 13, M8) : the tool guards, « Engine interventions », frozen once.
    c("garde-arguments", "ajout-mark", "interventions", ["garde_arguments_controles"], [inter("garde_arguments_controles")]),
    c("garde-echec-repete", "ajout-mark", "interventions", ["garde_echec_repete"], [inter("garde_echec_repete")]),
    c("garde-nom-d-outil", "ajout-mark", "interventions", ["garde_nom_d_outil"], [inter("garde_nom_d_outil")]),
    c("garde-nouvelle-tentative", "ajout-mark", "interventions", ["garde_une_nouvelle_tentative"], [inter("garde_une_nouvelle_tentative")]),
    c("garde-ecritures-en-file", "ajout-mark", "interventions", ["garde_ecritures_en_file"], [inter("garde_ecritures_en_file")]),
    c("garde-chiffre-sans-source", "ajout-mark", "interventions", ["garde_chiffre_sans_source"], [inter("garde_chiffre_sans_source")]),
    c("garde-fait-avant-outil", "ajout-mark", "interventions", ["garde_fait_avant_outil"], [inter("garde_fait_avant_outil")]),
    c("garde-confirmation-apres-reponse", "ajout-mark", "interventions", ["garde_confirmation_apres_reponse"], [inter("garde_confirmation_apres_reponse")]),
    c("garde-prevenir-action-non-aboutie", "ajout-mark", "interventions", ["garde_prevenir_action_non_aboutie"], [inter("garde_prevenir_action_non_aboutie")]),
    c("bruit-entree", "speech-tuning", "ecoute", ["audio_in_noise_filter"], [choisir("audio_in_noise_filter", "rnnoise")]),
    c("pause", "speech-tuning", "tour", ["user_speech_timeout"], [saisir("user_speech_timeout", "0.8")]),
    c("latence-transcription", "speech-tuning", "tour", ["stt_ttfs_p99_latency"], [saisir("stt_ttfs_p99_latency", "0.4")]),
    c("plafond-transcription", "speech-tuning", "tour", ["user_turn_stop_timeout"], [saisir("user_turn_stop_timeout", "6")]),
    c("attendre-transcription", "speech-tuning", "tour", ["turn_wait_for_transcript"], [inter("turn_wait_for_transcript")]),
    c("transcriptions-partielles", "speech-tuning", "tour", ["turn_start_use_interim"], [inter("turn_start_use_interim")]),
    c("vad-confiance", "speech-tuning", "tour", ["vad_confidence"], [saisir("vad_confidence", "0.6")]),
    c("vad-debut", "speech-tuning", "tour", ["vad_start_secs"], [saisir("vad_start_secs", "0.3")]),
    c("vad-fin", "speech-tuning", "tour", ["vad_stop_secs"], [saisir("vad_stop_secs", "0.3")]),
    c("vad-volume", "speech-tuning", "tour", ["vad_min_volume"], [saisir("vad_min_volume", "0.5")]),
    c("aucun-son", "speech-tuning", "tour", ["audio_idle_timeout"], [saisir("audio_idle_timeout", "2")]),
    c("smart-turn-avant", "speech-tuning", "tour", ["smart_turn_pre_speech_ms"], [saisir("smart_turn_pre_speech_ms", "600")]),
    c("smart-turn-duree", "speech-tuning", "tour", ["smart_turn_max_duration_secs"], [saisir("smart_turn_max_duration_secs", "10")]),
    c("phrase-inachevee", "speech-tuning", "tour", ["filter_incomplete_user_turns"], [inter("filter_incomplete_user_turns")]),
    c("attente-coupee", "speech-tuning", "tour", ["incomplete_short_timeout"], [saisir("incomplete_short_timeout", "6")]),
    c("attente-temps", "speech-tuning", "tour", ["incomplete_long_timeout"], [saisir("incomplete_long_timeout", "12")]),
    c("muet-outil", "speech-tuning", "tour", ["mute_during_function_call"], [inter("mute_during_function_call")]),
    c("relance-outil", "ajout-mark", "interventions", ["relance_apres_outil"], [inter("relance_apres_outil")]),
    c("tour-vide", "ajout-mark", "tour", ["relance_tour_vide"], [inter("relance_tour_vide")]),
    c("muet-workflow", "speech-tuning", "tour", ["mute_engine_callback"], [inter("mute_engine_callback")]),
    c("muet-toujours", "speech-tuning", "tour", ["mute_always"], [inter("mute_always")]),
    // builder-agent-vocal, lot 8: the engine interventions (on by default; the gesture switches one OFF).
    c("sorties-de-l-etape", "ajout-mark", "interventions", ["moteur_sorties_de_l_etape"], [inter("moteur_sorties_de_l_etape")]),
    c("sortie-d-impasse", "ajout-mark", "interventions", ["moteur_sortie_d_impasse"], [inter("moteur_sortie_d_impasse")]),
    c("parole-avant-outil", "ajout-mark", "interventions", ["moteur_parole_avant_outil"], [inter("moteur_parole_avant_outil")]),
    c("main-passee", "ajout-mark", "interventions", ["moteur_main_passee"], [inter("moteur_main_passee")]),
    c("ordre-outil-puis-parole", "ajout-mark", "interventions", ["moteur_ordre_outil_puis_parole"], [inter("moteur_ordre_outil_puis_parole")]),
    c("compte-rendu-de-phrase", "ajout-mark", "interventions", ["moteur_compte_rendu_de_phrase"], [inter("moteur_compte_rendu_de_phrase")]),
    c("phrases-coupees", "ajout-mark", "interventions", ["moteur_phrases_coupees"], [inter("moteur_phrases_coupees")]),
    c("replique-inachevee", "ajout-mark", "interventions", ["moteur_replique_inachevee"], [inter("moteur_replique_inachevee")]),
    c("reponse-muette", "ajout-mark", "interventions", ["moteur_reponse_muette"], [inter("moteur_reponse_muette")]),
    c("notes-de-passation", "ajout-mark", "interventions", ["moteur_notes_de_passation"], [inter("moteur_notes_de_passation")]),
    c("fin-apres-action-non-aboutie", "ajout-mark", "interventions", ["moteur_fin_apres_action_non_aboutie"], [inter("moteur_fin_apres_action_non_aboutie")]),
    c("raccrochage-agent", "speech-tuning", "rythme", ["raccrochage_silence_agent_s"], [saisir("raccrochage_silence_agent_s", "40")]),
    // passages-fiables (lot E): added after the reorganisation, frozen once.
    c("laisser-la-parole", "ajout-mark", "interventions", ["laisser_la_parole"], [inter("laisser_la_parole")]),
    c("relance-texte", "speech-tuning", "rythme", ["user_idle_prompt"], [saisir("user_idle_prompt", "Relance modifiée.")]),
    c("relances-nombre", "speech-tuning", "rythme", ["user_idle_max_prompts"], [saisir("user_idle_max_prompts", "3")]),
    c("au-revoir", "speech-tuning", "rythme", ["user_idle_goodbye_prompt"], [saisir("user_idle_goodbye_prompt", "Au revoir modifié.")]),
    c("markdown", "speech-tuning", "voix", ["tts_markdown_filter_enabled"], [inter("tts-markdown-filter")]),
    c("envoi-voix", "speech-tuning", "voix", ["tts_text_aggregation_mode"], [choisir("tts_text_aggregation_mode", "token")]),
    c("silence-apres", "speech-tuning", "voix", ["tts_push_silence_after_stop"], [inter("tts_push_silence_after_stop")]),
    c("silence-duree", "speech-tuning", "voix", ["tts_silence_time_s"], [saisir("tts_silence_time_s", "2")]),
    c("nom-appelant", "speech-tuning", "voix", ["interdire_nom_appelant"], [inter("interdire_nom_appelant")]),
    c("civilite", "speech-tuning", "voix", ["interdire_civilite_appelant"], [inter("interdire_civilite_appelant")]),
    // Plan postscriptum-note-d-abord (C10): added after the reorganisation, frozen once.
    c("relecture-des-numeros", "ajout-mark", "voix", ["relecture_des_numeros"], [inter("relecture_des_numeros")]),
    // M93: added after the reorganisation, frozen once.
    c("vocatif-appelant", "ajout-mark", "voix", ["retirer_vocatif_appelant"], [inter("retirer_vocatif_appelant")]),
    c("prononciation", "speech-tuning", "voix", ["tts_replacements"], [{ type: "etiquette", id: "tts_replacements", valeur: "RGE:R. G. E." }]),
    // Chantier voix-soniox, lot 7 (D11, D21): a card that opens a centred modal ; the tag typed in the modal's list,
    // « Apply », then the theme's save. Added after the reorganisation, frozen once.
    c("balises-permises", "ajout-mark", "voix", ["tts_balises_permises"], [
        { type: "cliquer", nom: "Allowed expression tags : The voice's default" },
        { type: "etiquette", id: "tts_balises_permises", valeur: "warm" },
        { type: "cliquer", nom: "Apply" },
    ]),

    // ---- Call Record (.mark) -----------------------------------------------
    c("fiche", "call-record", "donnees", ["fiche_au_fil_de_leau"], [inter("fiche_au_fil_de_leau")]),
    // Plan mode-prise-de-notes (lot 6): added after the reorganisation, frozen once.
    c("mode-de-note", "ajout-mark", "donnees", ["fiche_mode_de_note"], [choisir("fiche_mode_de_note", "post_scriptum")]),
    // Plan porte-parlee (lot 6): the box only shows in Postscript, frozen once.
    c("portes-dans-la-reponse", "ajout-mark", "donnees", ["fiche_mode_de_note", "portes_dans_la_reponse"], [
        choisir("fiche_mode_de_note", "post_scriptum"),
        inter("portes_dans_la_reponse"),
    ]),
    // Plan postscriptum-note-d-abord (lot 2): both only show in Postscript, frozen once.
    c("ordre-de-la-reponse", "ajout-mark", "donnees", ["fiche_mode_de_note", "ordre_de_la_reponse"], [
        choisir("fiche_mode_de_note", "post_scriptum"),
        choisir("ordre_de_la_reponse", "porte_note_phrase"),
    ]),
    c("indices-des-modules", "ajout-mark", "donnees", ["fiche_mode_de_note", "indices_des_modules"], [
        choisir("fiche_mode_de_note", "post_scriptum"),
        inter("indices_des_modules"),
    ]),
    // modules-et-cerveaux (lot 2, M1): the hints in clerk mode, off when absent, frozen once.
    c("indices-des-modules-greffier", "ajout-mark", "donnees", ["fiche_mode_de_note", "indices_des_modules"], [
        choisir("fiche_mode_de_note", "greffier"),
        inter("indices_des_modules"),
    ]),
    // Lot 2 d'orchestrateur-trois-cerveaux (D4): the line « Known: … », frozen once ; fiabilite-orchestration,
    // lot 2 (F19): the same box now writes « Still expected » too (the step labels' box is gone).
    c("fiche-deja-connu", "ajout-mark", "donnees", ["etiquettes_des_etapes", "fiche_deja_connu"], [inter("fiche_deja_connu")]),
    // figeage-v12 (D4): added after the reorganisation, frozen once.
    c("fiche-dans-le-systeme", "ajout-mark", "donnees", ["fiche_dans_le_systeme"], [inter("fiche_dans_le_systeme")]),
    // agent-facon-tala (C8): added after the reorganisation, frozen once.
    c("fiche-forme-courte", "ajout-mark", "donnees", ["fiche_forme_courte"], [inter("fiche_forme_courte")]),
    // agent-facon-tala (C3 bis): added after the reorganisation, frozen once.
    c("prechauffer-les-collegues", "ajout-mark", "donnees", ["prechauffer_les_collegues"], [inter("prechauffer_les_collegues")]),
    // agent-facon-tala (C1): added after the reorganisation, frozen once.
    c("outil-ecrit-en-texte", "ajout-mark", "donnees", ["reconnaitre_un_outil_ecrit"], [inter("reconnaitre_un_outil_ecrit")]),
    // greffier-conversation, lot E (C4, D6).
    // Lot 11 de correctifs-apres-banc-commun (F-3).
    c("formulations-d-action", "ajout-mark", "donnees", ["verite_formulations_d_action"], [
        { type: "etiquette", id: "verite_formulations_d_action", valeur: "enregistré" },
    ]),
    // Chantier postscriptum-et-communes, B5: only shown in Postscript, « Transition, note, reply ».
    c("phrase-sans-redemande", "ajout-mark", "donnees", ["fiche_mode_de_note", "ordre_de_la_reponse", "phrase_sans_redemande"], [
        choisir("fiche_mode_de_note", "post_scriptum"),
        choisir("ordre_de_la_reponse", "porte_note_phrase"),
        inter("phrase_sans_redemande"),
    ]),
    // Lot 4 d'orchestrateur-trois-cerveaux (D13): « Background work », theme Services (« Briques »), whose
    // parts save at once. Each case starts from an agent whose switch is on, except the switch's own.
    c("travail-actif", "ajout-mark", "briques", ["travail_actif"], [inter("travail_actif")], true),
    c("travail-modele", "ajout-mark", "briques", ["travail_llm", "travail_consigne"], [
        { type: "cliquer", nom: "Configure the background brain" },
        saisir("travail_provider", "mistral"),
        saisir("travail_model", "mistral-small-2603"),
        saisir("travail_api_key", "cle-de-reference"),
        saisir("travail_consigne", "Fais la demande."),
        { type: "cliquer", nom: "Save the background brain" },
    ], true, { travail_actif: true }),
    // fiabilite-orchestration, lot 4 (F20, F26): the guard delay and the fallback brains.
    c("garde-delai", "ajout-mark", "briques", ["delai_garde_modele_s"], [
        saisir("delai_garde_modele_s", "6"),
        { type: "cliquer", nom: "Save the guard delay" },
    ], true),
    // Lot « façon Tala par motif » (T3): the thresholds of the brain.
    c("taille-plafond", "ajout-mark", "briques", ["cerveau_plafond_prompt"], [
        saisir("cerveau_plafond_prompt", "6000"),
        { type: "cliquer", nom: "Save the longest prompt" },
    ], true),
    c("taille-poids", "ajout-mark", "briques", ["cerveau_poids_max"], [
        saisir("cerveau_poids_max", "9000"),
        { type: "cliquer", nom: "Save the heaviest reply" },
    ], true),
    c("garde-repli", "ajout-mark", "briques", ["cerveau_de_repli"], [
        { type: "cliquer", nom: "Configure the fallback brain" },
        saisir("repli_provider", "mistral"),
        saisir("repli_model", "mistral-large-2512"),
        { type: "cliquer", nom: "Save the fallback brain" },
    ], true),
    c("travail-repli", "ajout-mark", "briques", ["travail_llm_repli"], [
        { type: "cliquer", nom: "Configure the background fallback brain" },
        saisir("travail_repli_provider", "mistral"),
        saisir("travail_repli_model", "mistral-small-2603"),
        { type: "cliquer", nom: "Save the fallback brain" },
    ], true, { travail_actif: true }),
    c("travail-outils", "ajout-mark", "briques", ["travail_outils"], [
        // K2b : les outils sont des pastilles ; la liste à cocher s'ouvre par « + outil ».
        { type: "cliquer", nom: "+ tool" },
        { type: "case", nom: "Chercher un créneau" },
    ], true, { travail_actif: true }),
    c("travail-delai", "ajout-mark", "briques", ["travail_delai_max_s"], [
        saisir("travail_delai_max_s", "90"),
        { type: "cliquer", nom: "Save the duration" },
    ], true, { travail_actif: true }),
    // Chantier l-agent-travaille, L4 (A6): the after-call of the agent, frozen once.
    c("apres-appel", "ajout-mark", "donnees", ["apres_appel"], [inter("apres_appel_actif")]),
    // Chantier l-agent-collegue, L1 (C5): the team known to the agent, frozen once.
    // cloture-code, F8 (M4): both moved to the theme « Modules ».
    c("equipe-connue", "ajout-mark", "modules", ["equipe_connue"], [inter("equipe_connue")]),
    // Chantier l-agent-collegue, L6 (V7): the caller's verification, frozen once.
    c("verification-appelant", "ajout-mark", "modules", ["verification_appelant"], [inter("verification_appelant")]),
    // Chantier l-agent-travaille, L7: the outage fallback of the agent, frozen once.
    c("panne", "ajout-mark", "etablissement", ["panne"], [inter("panne_actif")]),
    // Plan mode-prise-de-notes, part 2: the clerk's dialog, frozen once.
    c("greffier", "ajout-mark", "donnees", ["fiche_mode_de_note", "greffier_llm"], [
        choisir("fiche_mode_de_note", "greffier"),
        { type: "cliquer", nom: "Configure the clerk" },
        // Lot C d'agent-leger-greffier (D9): the provider's generated form.
        saisir("greffier_provider", "mistral"),
        saisir("greffier_model", "mistral-small-2603"),
        saisir("greffier_api_key", "cle-de-reference"),
        { type: "cliquer", nom: "Done" },
    ]),
    // Lot 5 bis d'orchestrateur-trois-cerveaux (D1, D2, D11): the box lives in the clerk's block.
    c("greffier-format-garanti", "ajout-mark", "donnees", ["fiche_mode_de_note", "greffier_llm"], [
        choisir("fiche_mode_de_note", "greffier"),
        { type: "cliquer", nom: "Configure the clerk" },
        inter("greffier_format_garanti"),
        { type: "cliquer", nom: "Done" },
    ]),
    // passages-fiables, lot B: the arbiter's brain, same dialog as the clerk's, frozen once.
    c("arbitre", "ajout-mark", "donnees", ["arbitre_llm"], [
        { type: "cliquer", nom: "Configure the arbiter" },
        saisir("arbitre_provider", "mistral"),
        saisir("arbitre_model", "mistral-small-2603"),
        saisir("arbitre_api_key", "cle-de-reference"),
        { type: "cliquer", nom: "Done" },
    ]),
    // passages-fiables, lots F and G: added after the reorganisation, frozen once.
    c("signaler-un-probleme", "ajout-mark", "donnees", ["signaler_un_probleme"], [inter("signaler_un_probleme")]),
    c("alertes-par-mail", "ajout-mark", "donnees", ["alertes_par_mail"], [inter("alertes_par_mail")]),
    c("greffier-consigne", "ajout-mark", "donnees", ["fiche_mode_de_note", "greffier_consigne"], [
        choisir("fiche_mode_de_note", "greffier"),
        { type: "cliquer", nom: "Configure the clerk" },
        saisir("greffier_consigne", "Tu tiens la fiche."),
        { type: "cliquer", nom: "Done" },
    ]),
    c("fiche-champ", "call-record", "donnees", ["fiche_champs"], [
        { type: "cliquer", nom: "Edit fields" },
        saisir("fiche_nom_0", "nom_appelant"),
        { type: "cliquer", nom: "Done" },
    ]),

    // ---- Opening Hours, Business Address (.mark) ---------------------------
    c("horaires", "opening-hours", "etablissement", ["horaires_ouverture"], [
        saisir("horaires_ouverture", "lundi : 9:00-18:00\nmardi : 9:00-18:00\nmercredi : 9:00-18:00\njeudi : 9:00-18:00\nvendredi : 9:00-18:00\nsamedi : fermé\ndimanche : fermé"),
    ]),
    c("adresse-voie", "business-address", "etablissement", ["adresse_etablissement"], [saisir("agent-business-address-voie", "7 rue Neuve")]),
    c("adresse-organisation", "business-address", "etablissement", ["adresse_etablissement"], [
        { type: "cliquer", nom: "Use the organization's address" },
    ], true),
    // Chantier agents-specialises, lot 11 (F1): the fiche the agent chose, frozen once.
    c("fiche-de-lagent", "ajout-mark", "etablissement", ["etablissement_id"], [choisir("etablissement_id", "creil")]),

    // Chantier agents-specialises, lot 12 (A5, A6, A7, A10, A18): the group's settings, frozen once. A main
    // agent's theme Agent (« Specialised agents »), its theme Voice (« Waiting »), a specialised agent's brain.
    c("agents-prechauffage", "ajout-mark", "agent", ["prechauffage_agents"], [inter("prechauffage_agents")], false, PRINCIPAL),
    c("agents-sans-resume", "ajout-mark", "agent", ["passation_sans_resume_jusqua"], [saisir("passation_sans_resume_jusqua", "60")], false, PRINCIPAL),
    c("agents-renvoi-unique", "ajout-mark", "agent", ["un_seul_renvoi_par_appel"], [inter("un_seul_renvoi_par_appel")], false, PRINCIPAL),
    c("agents-plafond", "ajout-mark", "agent", ["passations_max_par_appel"], [saisir("passations_max_par_appel", "8")], false, PRINCIPAL),
    // Lot 2 d'orchestrateur-trois-cerveaux (B2): its own part, so the group's payload above is unchanged.
    c("agents-filet-de-fin", "ajout-mark", "agent", ["filet_de_fin"], [inter("filet_de_fin")], false, PRINCIPAL),
    c("attente", "ajout-mark", "voix", ["attente"], [
        saisir("attente_duree_min_s", "2.5"),
        inter("attente_transfert_humain"),
    ], false, PRINCIPAL),
    // fiabilite-orchestration, lot 4 bis (F17): the bridge phrase and the sentence before a call transfer
    // moved to the theme Phrases, as rules (`phrases_regles`).
    // correctifs-apres-banc-v4, lot 5: the theme Phrases redone (a card per rule, « Add a sentence » in two steps).
    c("phrases-groupe", "ajout-mark", "phrases", ["phrases_regles"], [
        { type: "cliquer", nom: "Add a sentence" },
        { type: "cliquer", nom: "A colleague takes over" },
        choisir("phrase_endroit", "groupe"),
        saisir("phrase_variante_0", "Un instant."),
        saisir("phrase_delai", "3"),
        { type: "cliquer", nom: "Add" },
    ], false, PRINCIPAL),
    c("phrases-agent", "ajout-mark", "phrases", ["phrases_regles"], [
        { type: "cliquer", nom: "Add a sentence" },
        { type: "cliquer", nom: "The caller is silent" },
        saisir("phrase_variante_1", ""),
        inter("phrase_active"),
        { type: "cliquer", nom: "Add" },
    ]),
    c("phrases-pause", "ajout-mark", "phrases", ["phrases_repos_s"], [saisir("phrases_repos_s", "5")]),
    // Clôture, SA-2 (D17): the agent's choice for the reusable blocks (« Safety » theme, a card own to each agent).
    c("blocs-mode", "ajout-mark", "securite", ["blocs_mode"], [choisir("blocs_mode", "fige")]),
    c("cerveau-propre", "ajout-mark", "briques", ["cerveau_propre"], [inter("cerveau_propre")], true, SPECIALISE),

    // ---- Model Overrides (Dograh + .mark) ---------------------------------
    c("configuration-organisation", "models", "briques", ["model_overrides", "model_configuration_v2_override"], [
        { type: "cliquer", nom: "Save Organization Configuration" },
    ], true),
    c("configuration-complete", "models", "briques", ["model_configuration_v2_override"], [
        inter("workflow-model-v2-override"),
        { type: "cliquer", nom: "Save Model Override" },
    ], true),
    c("par-service", "models", "briques", ["model_overrides"], [
        { type: "cliquer", nom: "Save Per-Service Override" },
    ], true),
    c("par-service-retire", "models", "briques", ["model_overrides"], [
        inter("per-service-override-toggle"),
        { type: "cliquer", nom: "Remove the saved per-service override" },
    ], true),

    // ---- Template Variables, Dictionary (Dograh) -----------------------------
    c("variable-ajoutee", "variables", "agent", ["template_context_variables"], [
        saisir("var-key", "ville_siege"),
        saisir("var-value", "Beauvais"),
        { type: "cliquer", nom: "Add Variable" },
    ]),
    c("variable-en-cours", "variables", "agent", ["template_context_variables"], [
        saisir("var-key", "telephone"),
        saisir("var-value", "0344000000"),
    ]),
    c("dictionnaire", "dictionary", "ecoute", ["dictionary"], [
        { type: "saisir", indication: "Enter words separated by comma (e.g. billing department, tretinoin)", valeur: "poêle à granulés, insert, tubage" },
    ]),

    // ---- Voicemail & Screening (Dograh) ------------------------------------
    c("messagerie", "voicemail", "etablissement", ["voicemail_detection.enabled"], [inter("voicemail-enabled")]),
    c("messagerie-message", "voicemail", "etablissement", ["voicemail_detection.voicemail_action", "voicemail_detection.voicemail_message"], [
        { type: "radio", nom: "Leave a message" },
        { type: "saisir", libelle: "Voicemail message", valeur: "Bonjour, rappelez-nous." },
    ]),
    c("messagerie-filtrage", "voicemail", "etablissement", ["voicemail_detection.screening_message"], [
        { type: "saisir", libelle: "Screening message", valeur: "Bonjour, ici le standard." },
    ]),
    c("messagerie-attente", "voicemail", "etablissement", ["voicemail_detection.screening_wait_ms"], [
        { type: "saisir", libelle: "Screening wait (seconds)", valeur: "20" },
    ]),
    c("messagerie-modele", "voicemail", "etablissement", ["voicemail_detection.use_workflow_llm"], [inter("voicemail-use-workflow-llm")]),
    c("messagerie-consignes", "voicemail", "etablissement", ["voicemail_detection.system_prompt"], [
        saisir("voicemail-system-prompt", "Consignes du classificateur modifiées."),
    ]),

    // ---- Add to Website (Dograh dialog, reused) -----------------------------
    c("module-site", "deployment", "agent", ["embed"], [
        { type: "cliquer", nom: "Configure Widget" },
        { type: "cliquer", nom: "Stub: save widget" },
    ], true),
];

/** The theme's title in English: its save button reads « Save <title> » (step 4 on). */
export const TITRE_ANGLAIS_DU_THEME: Record<ThemeAgent, string> = {
    agent: "Agent",
    briques: "Services",
    ecoute: "Listening",
    modules: "Modules",
    tour: "Turn taking",
    voix: "Voice",
    rythme: "Call pacing",
    phrases: "Phrases",
    donnees: "Call data",
    interventions: "Engine interventions",
    securite: "Safety",
    etablissement: "Business",
};

/**
 * What the themes add around a case's gestures, and only that: a list now
 * edited in a dialog (convention E4) is opened first and closed with « Done »
 * after. The gestures themselves are the step-1 ones, untouched.
 */
export const AUTOUR_DU_CAS: Record<string, { avant: Geste[]; apres: Geste[] }> = {
    "pbx-correspondance": { avant: [{ type: "cliquer", nom: "Edit field mappings" }], apres: [{ type: "cliquer", nom: "Done" }] },
    "pbx-prospect": { avant: [{ type: "cliquer", nom: "Edit lead fields" }], apres: [{ type: "cliquer", nom: "Done" }] },
    "variable-ajoutee": { avant: [{ type: "cliquer", nom: "Manage test values" }], apres: [{ type: "cliquer", nom: "Done" }] },
    "variable-en-cours": { avant: [{ type: "cliquer", nom: "Manage test values" }], apres: [{ type: "cliquer", nom: "Done" }] },
    // cloture-code, F8 (M4): a card moved to « Modules » sits in its module's sub-menu, opened first.
    ...Object.fromEntries(
        CAS_AGENT.filter((cas) => cas.theme === "modules").map((cas) => [
            cas.id,
            { avant: [{ type: "cliquer", nom: moduleDeLaCle(cas.cles[0])?.titre.en ?? "" } as Geste], apres: [] },
        ]),
    ),
};
