"use client";

/**
 * [.mark] Our settings of an agent, each with its control, in two languages.
 *
 * Chantier reorganisation-ecran-reglages (step 4). These settings used to be
 * drawn by six section components in the order the chantiers added them. The
 * themes now interleave them with Dograh's (the pause next to the end-of-turn
 * strategy), so each setting is declared once here and drawn wherever its
 * theme puts it.
 *
 * ⛔ D1: the CONTROL is the one the sections drew -- same element, same id,
 * same step, same bounds attributes, same way of reading what is typed (a
 * whole number for the prompt count, nothing for an empty optional field…).
 * The English texts are the sections' own; the French ones are the mockup's.
 */
import { type ReactNode, useContext } from "react";

import { ChampEtiquettes } from "@/components/mark/ChampEtiquettes";
import { Input } from "@/components/ui/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import { cn } from "@/lib/utils";
import type { WorkflowConfigurations } from "@/types/workflow-configurations";

import { attributDeLongueur, attributsDeBorne, BORNES, NOMBRE_MAX_ELEMENTS, texteHorsBornes } from "../bornes-reglages";
import { ChampReglage, ContexteLigneMaquette, decouperUnite, texteBornes } from "../ecran/ChampReglage";
import { type Texte, useLangue } from "../langue/langue";
import { Curseur } from "@/components/ui/curseur";

type Lecture = "decimal" | "decimalPositif" | "entier" | "entierPositif";

type Definition =
    | { type: "interrupteur"; id?: string; libelle: Texte; aides?: Texte[] }
    | {
          type: "nombre";
          pas: string;
          lecture: Lecture;
          libelle: Texte;
          aides?: Texte[];
          /** Empty is a value: the field sends null (two settings have two defaults). */
          facultatif?: { indication: string };
      }
    | {
          type: "choix";
          libelle: Texte;
          aides?: Texte[];
          options: Array<{ valeur: string; libelle: Texte }>;
          /** [.mark] The option that stands for « not set » (the key is sent as null): the value the setting inherits. */
          nul?: string;
      }
    | { type: "texte"; libelle: Texte; aides?: Texte[] }
    | { type: "zone"; libelle: Texte; aides?: Texte[] }
    | { type: "etiquettes"; libelle: Texte; aides?: Texte[]; indication: string };

const d = <T extends Definition>(definition: T) => definition;

/**
 * The rule the server applies to the variable names (`decouper_variables_commune`),
 * in both languages. Same test as `erreurVariablesCommune` (`SectionTranscription.tsx`).
 */
const NOM_VARIABLE = /^(?:[\p{L}\p{N}_-]+|[\p{L}\p{N}_-]{3,}\*)$/u;
export const texteErreurVariables = (texte: string | null | undefined): Texte | null => {
    const fautif = (texte ?? "")
        .split(",")
        .map((nom) => nom.trim())
        .filter((nom) => nom !== "")
        .find((nom) => !NOM_VARIABLE.test(nom));
    return fautif === undefined
        ? null
        : {
              en: `"${fautif}" is not a variable name. Use letters, digits, _ or -, separated by commas; a * only at the end of a name, after at least 3 characters.`,
              fr: `« ${fautif} » n'est pas un nom de variable. Lettres, chiffres, _ ou -, séparés par des virgules ; un * seulement en fin de nom, après au moins 3 caractères.`,
          };
};

export const CATALOGUE = {
    // ---- Écoute ------------------------------------------------------------
    conversion_nombres_transcription: d({
        type: "interrupteur",
        libelle: { en: "Write dictated numbers as digits", fr: "Écrire les nombres dictés en chiffres" },
        aides: [
            {
                en: "Rewrites the numbers the caller dictates as digits before the model reads them, and reads postal codes said both ways (\"soixante sept cent quarante\", \"soixante mille sept cent quarante\"), amounts and invoice or quote references.",
                fr: "Réécrit en chiffres les nombres dictés avant que le modèle ne les lise, et lit les codes postaux dits des deux façons (« soixante sept cent quarante », « soixante mille sept cent quarante »), les montants et les références de facture ou de devis.",
            },
            { en: "The recorded transcript keeps the caller's words.", fr: "La transcription enregistrée garde les mots de l'appelant." },
            { en: "French only. No effect in realtime mode.", fr: "Français seulement. Sans effet en mode temps réel." },
        ],
    }),
    variables_reference: d({
        type: "texte",
        libelle: { en: "Variables that trigger the reference reader", fr: "Variables qui déclenchent le lecteur de références" },
        aides: [
            {
                en: "The steps where an invoice, quote or order number is read as a reference. Same format as the town variables below. Empty: reference*. With the call record switched on, these names are matched against the record's fields instead of the step's variables.",
                fr: "Les étapes où un numéro de facture, de devis ou de commande est lu comme une référence. Même format que les variables de commune ci-dessous. Vide : reference*. Avec la fiche allumée, ces noms sont comparés aux champs de la fiche plutôt qu'aux variables de l'étape.",
            },
        ],
    }),
    // ---- Field recognition (chantier l-agent-collegue, L7; plan qualite-des-donnees, QD1) ----
    controle_donnees: d({
        type: "interrupteur",
        libelle: { en: "Check the data", fr: "Contrôler les données" },
        aides: [
            {
                en: "During the call: a phone number dictated with 9 or 11 digits is signalled to the model at a step that collects a phone (needs « Write dictated numbers as digits »). At the end of the call: the record is checked (phone, postcode and town, e-mail, date, empty fields of the steps the call went through) and the verdict written with the call, shown in « After the call » and in the request's mail (needs the agent's after-call).",
                fr: "Pendant l'appel : un numéro dicté avec 9 ou 11 chiffres est signalé au modèle à une étape qui recueille un téléphone (demande « Écrire les nombres dictés en chiffres »). En fin d'appel : la fiche est contrôlée (téléphone, code postal et commune, e-mail, date, champs vides des étapes traversées) et le verdict écrit avec l'appel, montré dans « Après l'appel » et dans le mail de la demande (demande l'après-appel de l'agent).",
            },
            {
                en: "Fields are recognised by their name. A trailing * means « starts with ». A custom list replaces the default. The check never changes a value.",
                fr: "Les champs sont reconnus par leur nom. Un * final veut dire « commence par ». Une liste personnalisée remplace le défaut. Le contrôle ne modifie jamais une valeur.",
            },
        ],
    }),
    variables_telephone: d({
        type: "texte",
        libelle: { en: "Phone fields", fr: "Champs de téléphone" },
        aides: [{ en: "Default: telephone*, tel_*, portable*, numero_telephone*, rappel_numero*.", fr: "Par défaut : telephone*, tel_*, portable*, numero_telephone*, rappel_numero*." }],
    }),
    variables_code_postal: d({
        type: "texte",
        libelle: { en: "Postcode fields", fr: "Champs de code postal" },
        aides: [{ en: "Default: code_postal*, cp_*.", fr: "Par défaut : code_postal*, cp_*." }],
    }),
    variables_courriel: d({
        type: "texte",
        libelle: { en: "Email fields", fr: "Champs d'e-mail" },
        aides: [{ en: "Default: email*, courriel*, mail*.", fr: "Par défaut : email*, courriel*, mail*." }],
    }),
    variables_date: d({
        type: "texte",
        libelle: { en: "Date fields", fr: "Champs de date" },
        aides: [{ en: "Default: date*. The town fields are those of the town check.", fr: "Par défaut : date*. Les champs de commune sont ceux de la vérification des communes." }],
    }),
    verification_communes: d({
        type: "interrupteur",
        libelle: { en: "Recognise the caller's town", fr: "Reconnaître la commune de l'appelant" },
        aides: [
            {
                en: "Matches the town the caller names against the official list of French communes before the model reads it.",
                fr: "Compare la commune nommée à la liste officielle des communes françaises avant que le modèle ne la lise.",
            },
            {
                en: "Acts only at steps that collect a town variable: commune or adresse… by default, or the names set below.",
                fr: "N'agit qu'aux étapes qui recueillent une variable de commune : commune ou adresse… par défaut, ou les noms réglés ci-dessous.",
            },
            { en: "No effect in realtime mode.", fr: "Sans effet en mode temps réel." },
        ],
    }),
    variables_commune: d({
        type: "texte",
        libelle: { en: "Variables that trigger the town check", fr: "Variables qui déclenchent la vérification" },
        aides: [
            {
                en: "Write the name of the variable that collects the town, exactly as it appears in the step of the workflow: open the step, then Variables to Extract and its Variable Name.",
                fr: "Le nom de la variable qui recueille la commune, écrit exactement comme dans l'étape du workflow : ouvrir l'étape, puis Variables to Extract et son Variable Name.",
            },
            { en: "Several names: separate them with commas.", fr: "Plusieurs noms : séparés par des virgules." },
            {
                en: "A * at the end means \"every name that starts with\": adresse* covers adresse, adresse_chantier, adresse_intervention. At least 3 characters before the *.",
                fr: "Un * en fin de nom veut dire « tout nom qui commence par » : adresse* couvre adresse, adresse_chantier, adresse_intervention. Au moins 3 caractères avant le *.",
            },
            {
                en: "Example: ville, lieu_chantier, adresse*. Capitals and spaces do not matter.",
                fr: "Exemple : ville, lieu_chantier, adresse*. Majuscules et espaces sans importance.",
            },
            {
                en: "Leave empty to go back to the default: commune, commune_*, adresse*.",
                fr: "Vide : retour au réglage par défaut, commune, commune_*, adresse*.",
            },
        ],
    }),
    sons_communes: d({
        type: "interrupteur",
        libelle: { en: "Use sounds to recognise towns", fr: "Reconnaître les communes par le son" },
        aides: [
            {
                en: "Compares how the heard words sound with how each town sounds (pronunciation library), in addition to the spelling. Turn off to compare with spelling only.",
                fr: "Compare la façon dont les mots entendus sonnent avec chaque commune (bibliothèque de prononciation), en plus de l'orthographe. Éteint : orthographe seule.",
            },
        ],
    }),
    verification_voies: d({
        type: "interrupteur",
        libelle: { en: "Check street names", fr: "Vérifier le nom de la rue" },
        aides: [
            {
                en: "Matches the street the caller names against the streets of their commune in the national address base, and tells the model the name to use.",
                fr: "Compare la rue nommée aux rues de la commune dans la base nationale des adresses, et donne au modèle le nom à utiliser.",
            },
            {
                en: "A street that is not found is spelled out once, then noted as spelled - the caller is never asked twice.",
                fr: "Une rue introuvable est épelée une fois, puis notée comme épelée : on ne redemande jamais.",
            },
        ],
    }),
    lecture_epellation: d({
        type: "interrupteur",
        libelle: { en: "Read spelled letters", fr: "Lire les lettres épelées" },
        aides: [
            {
                en: "Reads the letters a caller spells out - \"f l a m a n t\", \"F comme François\", \"deux T\", accents, e-mail addresses - and tells the model to copy them exactly.",
                fr: "Lit les lettres qu'un appelant épelle (« f l a m a n t », « F comme François », « deux T », accents, adresses e-mail) et demande au modèle de les recopier exactement.",
            },
            {
                en: "Acts at every step: a name, a street or a brand can be spelled at any moment.",
                fr: "Agit à chaque étape : un nom, une rue ou une marque peut être épelé à tout moment.",
            },
            { en: "No effect in realtime mode.", fr: "Sans effet en mode temps réel." },
        ],
    }),
    lexique_metier: d({
        type: "interrupteur",
        libelle: { en: "Use the organization's trade vocabulary", fr: "Utiliser le lexique métier de l'organisation" },
        aides: [
            {
                en: "Listens for the ticked terms, corrects misheard names before the model reads them, and applies the pronunciations to the voice.",
                fr: "Écoute les termes cochés, corrige les noms mal entendus avant que le modèle ne les lise, et applique les prononciations à la voix.",
            },
            { en: "No effect in realtime mode.", fr: "Sans effet en mode temps réel." },
        ],
    }),
    sons_lexique: d({
        type: "interrupteur",
        libelle: { en: "Use sounds to recognise names", fr: "Reconnaître les noms par le son" },
        aides: [
            {
                en: "Compares how the heard words sound with how each name of the trade vocabulary sounds, in addition to the spelling. A name found by its sound alone is asked for confirmation. Turn off to compare with spelling only.",
                fr: "Compare le son des mots entendus avec chaque nom du lexique, en plus de l'orthographe. Un nom trouvé par le son seul est confirmé auprès de l'appelant. Éteint : orthographe seule.",
            },
        ],
    }),
    audio_in_noise_filter: d({
        type: "choix",
        libelle: { en: "Clean the caller's audio", fr: "Nettoyer le son de l'appelant" },
        aides: [
            {
                en: "RNNoise is free and runs locally. ⚠️ A noise filter can get in the transcription's way as easily as it helps: judge it on a real phone line, not on a browser call.",
                fr: "RNNoise est gratuit et tourne en local. ⚠️ Un filtre de bruit peut gêner la transcription autant qu'il l'aide : à juger sur une vraie ligne téléphonique, pas sur un appel navigateur.",
            },
        ],
        options: [
            { valeur: "none", libelle: { en: "No filter", fr: "Aucun filtre" } },
            { valeur: "rnnoise", libelle: { en: "RNNoise", fr: "RNNoise" } },
        ],
    }),

    // ---- Modules : blocs réutilisables (clôture, lot B, D17) ----------------------------------------------
    blocs_mode: d({
        type: "choix",
        libelle: { en: "Reusable blocks", fr: "Blocs réutilisables" },
        aides: [
            {
                en: "How the blocks of the library ({{bloc:name}}) reach a call. Live: the call takes the latest Recipe version of each block. Frozen: publishing pins the version in Recipe at that moment, so a new Recipe changes nothing until the next publication.",
                fr: "Comment les blocs de la bibliothèque ({{bloc:nom}}) arrivent dans un appel. En direct : l'appel prend la dernière version en Recette de chaque bloc. Figé : la publication épingle la version en Recette à ce moment, une nouvelle Recette ne change rien avant la publication suivante.",
            },
            {
                en: "Not set: frozen on an agent whose live version is protected, live otherwise. A block can have its own choice on this agent (library, « Used in »), and a block written {{bloc:name@v3}} stays on that version. A change applies from the next publication.",
                fr: "Non réglé : figé sur un agent dont la version en ligne est protégée, en direct sinon. Un bloc peut avoir son propre choix sur cet agent (bibliothèque, « Utilisé dans »), et un bloc écrit {{bloc:nom@v3}} reste sur cette version. Un changement vaut à la prochaine publication.",
            },
        ],
        nul: "defaut",
        options: [
            { valeur: "defaut", libelle: { en: "Not set (follows protection)", fr: "Non réglé (selon la protection)" } },
            { valeur: "direct", libelle: { en: "Live", fr: "En direct" } },
            { valeur: "fige", libelle: { en: "Frozen at publication", fr: "Figé à la publication" } },
        ],
    }),

    // ---- Tour de parole ------------------------------------------------------
    user_speech_timeout: d({
        type: "nombre",
        pas: "0.1",
        lecture: "decimal",
        libelle: { en: "Pause before the agent answers (seconds)", fr: "Pause avant que l'agent réponde (secondes)" },
        aides: [
            {
                en: "How long the caller may pause without losing the floor. Default: 0.6 s.",
                fr: "Combien de temps l'appelant peut marquer une pause sans perdre la parole. Défaut : 0,6 s.",
            },
        ],
    }),
    stt_ttfs_p99_latency: d({
        type: "nombre",
        pas: "0.05",
        lecture: "decimal",
        facultatif: { indication: "Provider value (0.35 s for Deepgram)" },
        libelle: { en: "Transcription latency allowed (seconds)", fr: "Latence de transcription admise (secondes)" },
        aides: [
            {
                en: "Leave empty to keep the value Pipecat measured for the provider. ⚠️ That measurement was taken with the voice detector set to 0.2 s: change \"Silence before speech ends\" below without this one, and the end of turn is wrong.",
                fr: "Vide : garde la valeur mesurée par Pipecat pour le fournisseur. ⚠️ Mesurée avec le détecteur de voix à 0,2 s : changer « Silence avant la fin de la parole » sans celle-ci fausse la fin de tour.",
            },
        ],
    }),
    user_turn_stop_timeout: d({
        type: "nombre",
        pas: "0.5",
        lecture: "decimal",
        facultatif: { indication: "5 s (30 s when the transcription drives the turns)" },
        libelle: { en: "Hard ceiling on waiting for a transcript (seconds)", fr: "Plafond d'attente d'une transcription (secondes)" },
        aides: [
            {
                en: "The turn ends anyway past this. ⛔ Leave empty: this setting has TWO defaults, 5 s normally and 30 s when the transcription service drives the turns. Writing 5 s here cuts the second case to 5 s.",
                fr: "Le tour se termine de toute façon au-delà. ⛔ Laisser vide : ce réglage a DEUX valeurs par défaut, 5 s normalement et 30 s quand la transcription pilote les tours. Écrire 5 ici ramène le second cas à 5 s.",
            },
        ],
    }),
    turn_wait_for_transcript: d({
        type: "interrupteur",
        libelle: { en: "Wait for a transcript before answering", fr: "Attendre une transcription avant de répondre" },
        aides: [
            {
                en: "Off, the agent answers on silence alone: faster, but on nothing that was understood.",
                fr: "Éteint, l'agent répond sur le seul silence : plus rapide, mais sans rien avoir compris.",
            },
        ],
    }),
    turn_start_use_interim: d({
        type: "interrupteur",
        libelle: { en: "Let partial transcripts confirm the caller started", fr: "Confirmer la prise de parole avec les transcriptions partielles" },
        aides: [
            {
                en: "Off, only final transcripts count, so interruptions are detected later.",
                fr: "Éteint, seules les transcriptions finales comptent : les interruptions sont détectées plus tard.",
            },
        ],
    }),
    relance_apres_outil: d({
        type: "interrupteur",
        libelle: { en: "Reply after a tool that ends early", fr: "Répondre après un outil qui finit trop tôt" },
        aides: [
            {
                en: "When a tool (taking a note, a transition) finishes before the caller's turn has fully closed, the agent's reply is kept and sent once the turn closes. Off, the reply is lost and the agent stays silent until the caller speaks again. Only this case: a tool that ends after the turn closed was never a problem.",
                fr: "Quand un outil (une prise de notes, une porte) finit avant que le tour de l'appelant soit tout à fait fermé, la réponse de l'agent est gardée et envoyée à la fermeture du tour. Éteint, la réponse est perdue et l'agent se tait jusqu'à ce que l'appelant reparle. Seulement ce cas : un outil qui finit après la fermeture du tour n'a jamais posé de problème.",
            },
            { en: "Off by default. No effect in realtime mode.", fr: "Éteint par défaut. Sans effet en mode temps réel." },
        ],
    }),
    // [.mark] Lot 3 of cloture-code-avant-migration (Pipecat 1.12): the empty user turn.
    relance_tour_vide: d({
        type: "interrupteur",
        libelle: { en: "Ask to repeat after an unheard interruption", fr: "Faire répéter une interruption non comprise" },
        aides: [
            {
                en: "When the caller cut the agent off and nothing was transcribed, the model is told so once and asks the caller to repeat. Off (default), nothing is said, as before Pipecat 1.12.",
                fr: "Quand l'appelant a coupé l'agent et que rien n'a été transcrit, le modèle en est averti une fois et fait répéter. Éteint (défaut), rien n'est dit, comme avant Pipecat 1.12.",
            },
            {
                en: "⚠️ Pipecat's instruction is in English. No effect in realtime mode.",
                fr: "⚠️ La consigne de Pipecat est en anglais. Sans effet en mode temps réel.",
            },
        ],
    }),
    mute_until_first_bot_complete: d({
        type: "interrupteur",
        libelle: { en: "During the opening sentence", fr: "Pendant la phrase d'accueil" },
        aides: [{ en: "Keeps a greeting from being cut in half by a hello. On by default.", fr: "Évite qu'un « allô » coupe l'accueil en deux. Allumé par défaut." }],
    }),
    mute_during_function_call: d({
        type: "interrupteur",
        libelle: { en: "While the agent is running a tool", fr: "Pendant qu'un outil tourne" },
        aides: [{ en: "A transfer or a lookup is not interrupted halfway through. On by default.", fr: "Un transfert ou une recherche n'est pas interrompu à moitié. Allumé par défaut." }],
    }),
    mute_engine_callback: d({
        type: "interrupteur",
        libelle: { en: "Where the workflow says not to interrupt", fr: "Là où le workflow interdit d'interrompre" },
        aides: [{ en: "⚠️ Off, every \"do not interrupt\" set on a node is ignored, silently.", fr: "⚠️ Éteint, chaque « ne pas interrompre » posé sur une étape est ignoré, sans prévenir." }],
    }),
    mute_first_speech: d({
        type: "interrupteur",
        libelle: { en: "During the agent's very first utterance", fr: "Pendant la toute première réplique de l'agent" },
        aides: [{ en: "Narrower than the first one above: only the very first sentence. Off by default.", fr: "Plus étroit que le premier ci-dessus : seulement la toute première phrase. Éteint par défaut." }],
    }),
    mute_always: d({
        type: "interrupteur",
        libelle: { en: "Never let the caller interrupt at all", fr: "Ne jamais laisser l'appelant couper l'agent" },
        aides: [
            {
                en: "⚠️ On a phone call this is usually the wrong answer: someone made to wait out a whole answer hangs up.",
                fr: "⚠️ Au téléphone, c'est souvent la mauvaise réponse : quelqu'un obligé d'attendre la fin d'une réponse raccroche.",
            },
        ],
    }),
    accueil_interruptible: d({
        type: "interrupteur",
        libelle: { en: "Caller can cut the greeting", fr: "L'appelant peut couper l'accueil" },
        aides: [
            {
                en: "Off by default: the greeting is always heard to the end. On: the \"During the opening sentence\" protection is lifted for this agent, and the greeting stops once the caller has said the number of words below.",
                fr: "Éteint par défaut : l'accueil est toujours entendu jusqu'au bout. Allumé : la protection « Pendant la phrase d'accueil » est levée pour cet agent, et l'accueil s'arrête dès que l'appelant a dit le nombre de mots ci-dessous.",
            },
        ],
    }),
    accueil_mots_minimum: d({
        type: "nombre",
        pas: "1",
        lecture: "entier",
        libelle: { en: "Words needed to cut the greeting", fr: "Mots nécessaires pour couper l'accueil" },
        aides: [
            {
                en: "Only used when the switch above is on. 2 keeps a cough or a lone \"hello\" from cutting it.",
                fr: "Utilisé seulement quand l'interrupteur ci-dessus est allumé. 2 évite qu'une toux ou un « allô » isolé coupe l'accueil.",
            },
        ],
    }),
    vad_confidence: d({
        type: "nombre",
        pas: "0.05",
        lecture: "decimal",
        libelle: { en: "Confidence required (0 to 1)", fr: "Confiance exigée (0 à 1)" },
        aides: [{ en: "Higher misses quiet speech; lower takes background noise for a caller.", fr: "Plus haut, la voix basse est ratée ; plus bas, le bruit de fond passe pour un appelant." }],
    }),
    vad_start_secs: d({
        type: "nombre",
        pas: "0.05",
        lecture: "decimal",
        libelle: { en: "Sound before speech starts (seconds)", fr: "Son avant le début de la parole (secondes)" },
        aides: [{ en: "Range is ours: Pipecat sets no bound on this one.", fr: "Bornes fixées par nous : Pipecat n'en met aucune sur ce réglage." }],
    }),
    vad_stop_secs: d({
        type: "nombre",
        pas: "0.05",
        lecture: "decimal",
        libelle: { en: "Silence before speech ends (seconds)", fr: "Silence avant la fin de la parole (secondes)" },
        aides: [{ en: "⚠️ Tied to the transcription latency above, measured at 0.2 s.", fr: "⚠️ Lié à la latence de transcription ci-dessus, mesurée à 0,2 s." }],
    }),
    vad_min_volume: d({
        type: "nombre",
        pas: "0.05",
        lecture: "decimal",
        libelle: { en: "Minimum volume (0 to 1)", fr: "Volume minimum (0 à 1)" },
        aides: [{ en: "Below this, sound is not treated as speech.", fr: "En dessous, le son n'est pas traité comme de la parole." }],
    }),
    audio_idle_timeout: d({
        type: "nombre",
        pas: "0.5",
        lecture: "decimal",
        libelle: { en: "No audio at all before the turn ends (seconds)", fr: "Aucun son avant la fin du tour (secondes)" },
        aides: [
            {
                en: "For instance if the caller mutes their microphone mid-sentence. 0 disables it.",
                fr: "Par exemple si l'appelant coupe son micro en pleine phrase. 0 le désactive.",
            },
        ],
    }),
    smart_turn_pre_speech_ms: d({
        type: "nombre",
        pas: "50",
        lecture: "decimal",
        libelle: { en: "Audio kept before speech (milliseconds)", fr: "Son gardé avant la parole (millisecondes)" },
        aides: [{ en: "What the Smart Turn model is given ahead of the caller's first word.", fr: "Ce que le modèle Smart Turn reçoit avant le premier mot de l'appelant." }],
    }),
    smart_turn_max_duration_secs: d({
        type: "nombre",
        pas: "1",
        lecture: "decimal",
        libelle: { en: "Longest segment examined (seconds)", fr: "Segment le plus long examiné (secondes)" },
        aides: [{ en: "Beyond this, the model stops looking further back.", fr: "Au-delà, le modèle ne regarde pas plus loin en arrière." }],
    }),
    filter_incomplete_user_turns: d({
        type: "interrupteur",
        libelle: { en: "Let the model judge if the caller finished", fr: "Laisser le modèle juger si l'appelant a fini" },
        aides: [
            {
                en: "⚠️ Off by default: one extra model call per turn, not checked against Mistral, and its follow-up prompts are in English.",
                fr: "⚠️ Éteint par défaut : un appel de modèle en plus par tour, non vérifié avec Mistral, et ses relances sont en anglais.",
            },
        ],
    }),
    incomplete_short_timeout: d({
        type: "nombre",
        pas: "0.5",
        lecture: "decimal",
        libelle: { en: "Wait after a sentence cut short (seconds)", fr: "Attente après une phrase coupée (secondes)" },
        aides: [{ en: "Before the agent prompts the caller again.", fr: "Avant que l'agent relance l'appelant." }],
    }),
    incomplete_long_timeout: d({
        type: "nombre",
        pas: "0.5",
        lecture: "decimal",
        libelle: { en: "Wait after the caller asked for time (seconds)", fr: "Attente après une demande de temps (secondes)" },
        aides: [{ en: "Before the agent prompts the caller again.", fr: "Avant que l'agent relance l'appelant." }],
    }),

    // ---- Voix ------------------------------------------------------------------
    tts_markdown_filter_enabled: d({
        type: "interrupteur",
        id: "tts-markdown-filter",
        libelle: { en: "Strip markdown before speaking", fr: "Retirer la mise en forme avant de parler" },
        aides: [
            {
                en: "Without this, a model that answers with **bold** has the asterisks read out loud. It does not touch parentheses: a stage direction such as \"(one moment, I'm transferring you)\" is still spoken, and stays a matter for the prompt.",
                fr: "Sans cela, un modèle qui répond avec **gras** fait lire les astérisques. Ne touche pas aux parenthèses : une indication comme « (un instant, je vous transfère) » est encore dite, et reste l'affaire du prompt.",
            },
        ],
    }),
    tts_text_aggregation_mode: d({
        type: "choix",
        libelle: { en: "Send text to the voice", fr: "Envoyer le texte à la voix" },
        aides: [
            {
                en: "Word by word answers sooner, but it can degrade the voice depending on the provider: judge it by ear.",
                fr: "Mot par mot répond plus tôt, mais peut dégrader la voix selon le fournisseur : à juger à l'oreille.",
            },
        ],
        options: [
            { valeur: "sentence", libelle: { en: "Sentence by sentence", fr: "Phrase par phrase" } },
            { valeur: "token", libelle: { en: "Word by word", fr: "Mot par mot" } },
        ],
    }),
    tts_push_silence_after_stop: d({
        type: "interrupteur",
        libelle: { en: "Add silence after the agent speaks", fr: "Ajouter un silence après que l'agent parle" },
        aides: [
            {
                en: "Useful where a phone line clips the last syllable. Off by default: the duration below only counts once this is on.",
                fr: "Utile quand une ligne téléphonique mange la dernière syllabe. Éteint par défaut : la durée ci-dessous ne compte qu'une fois ceci allumé.",
            },
        ],
    }),
    tts_silence_time_s: d({
        type: "nombre",
        pas: "0.1",
        lecture: "decimalPositif",
        libelle: { en: "How long that silence lasts (seconds)", fr: "Durée de ce silence (secondes)" },
        aides: [
            {
                en: "Length of the silence added after each sentence, in seconds. It only counts when « Add silence after the agent speaks » is on.",
                fr: "Durée du silence ajouté après chaque phrase de l'agent, en secondes. Elle ne compte que si « Ajouter un silence après que l'agent parle » est allumé.",
            },
        ],
    }),
    interdire_nom_appelant: d({
        type: "interrupteur",
        libelle: { en: "Never say the caller's name", fr: "Ne jamais dire le nom de l'appelant" },
        aides: [
            {
                en: "The agent never speaks the caller's name, even if it knows it. Applied by the code, line by line, on what the agent is about to say.",
                fr: "L'agent ne prononce jamais le nom de l'appelant, même s'il le connaît. Appliqué par le code, ligne par ligne, sur ce que l'agent va dire.",
            },
        ],
    }),
    interdire_civilite_appelant: d({
        type: "interrupteur",
        libelle: { en: "Never say Monsieur, Madame or Mademoiselle", fr: "Ne jamais dire Monsieur, Madame ou Mademoiselle" },
        aides: [
            {
                en: "The agent never uses a title to address the caller. Applied by the code, line by line, on what the agent is about to say.",
                fr: "L'agent n'emploie jamais de civilité pour s'adresser à l'appelant. Appliqué par le code, ligne par ligne, sur ce que l'agent va dire.",
            },
        ],
    }),
    // M93: off by default.
    retirer_vocatif_appelant: d({
        type: "interrupteur",
        libelle: { en: "Never address the caller by name", fr: "Ne jamais appeler la personne par son nom" },
        aides: [
            {
                en: "Removes only the name used to address the caller (« Merci Thomas » becomes « Merci »), at the start or the end of a sentence, never in the middle. Safer than the switch above, which can break a sentence.",
                fr: "Retire seulement le nom employé pour s'adresser à la personne (« Merci Thomas » devient « Merci »), en tête ou en fin de phrase, jamais au milieu. Plus sûr que l'interrupteur du nom, qui peut casser une phrase.",
            },
        ],
    }),
    // Plan postscriptum-note-d-abord (C10, Q4): off by default.
    relecture_des_numeros: d({
        type: "interrupteur",
        libelle: { en: "Correct a phone number read back", fr: "Corriger un numéro relu" },
        aides: [
            {
                en: "Before the voice, a phone number the agent reads back is compared with the last number the caller dictated (read by our number reader). If one or two digits are wrong, missing or extra, the caller's digits are spoken. Only phone numbers, never another number the caller gave.",
                fr: "Avant la voix, un numéro de téléphone que l'agent relit est comparé au dernier numéro dicté par l'appelant (lu par notre lecteur de nombres). Si un ou deux chiffres sont faux, manquent ou sont en trop, ce sont les chiffres de l'appelant qui sont dits. Les numéros de téléphone seulement, jamais un autre numéro donné par l'appelant.",
            },
        ],
    }),
    tts_replacements: d({
        type: "etiquettes",
        indication: "SAV:S. A. V.",
        libelle: { en: "Pronunciation fixes", fr: "Corrections de prononciation" },
        aides: [
            {
                en: "Written heard:spoken, matched literally. Only the text sent to the voice changes: the conversation history keeps the original.",
                fr: "Écrit entendu:prononcé, appliqué mot pour mot. Seul le texte envoyé à la voix change : l'historique de la conversation garde l'original.",
            },
        ],
    }),

    // ---- Données de l'appel ------------------------------------------------------
    // [.mark] Lot 11 de correctifs-apres-banc-commun (F-3): the words that say « done », per agent.
    verite_formulations_d_action: d({
        type: "etiquettes",
        indication: "réservé",
        libelle: { en: "Words that say « done »", fr: "Mots qui disent « c'est fait »" },
        aides: [
            {
                en: "Under « Truth of actions » (a step's box), a reply that says one of these words (« it is booked ») with no tool result behind it is held back and the model is asked again once, without being told to call a tool. Empty: the built-in list (taken, booked, confirmed, scheduled, planned, set, validated, cancelled, moved, changed, sent). « Taken into account », « set at 240 » or « validated since 2019 » describe a state and are never held back.",
                fr: "Sous « Vérité des actions » (case d'une étape), une réplique qui dit l'un de ces mots (« c'est réservé ») sans résultat d'outil derrière est retenue et le modèle relancé une fois, sans lui ordonner d'appeler un outil. Vide : la liste par défaut (pris, réservé, confirmé, programmé, planifié, fixé, validé, annulé, déplacé, modifié, envoyé). « Pris en compte », « fixé à 240 » ou « validé depuis 2019 » décrivent un état et ne sont jamais retenus.",
            },
        ],
    }),

    // ---- Rythme de l'appel -------------------------------------------------------
    user_idle_prompt: d({
        type: "zone",
        libelle: { en: "When the caller goes quiet", fr: "Quand l'appelant se tait" },
        aides: [{ en: "Only used when the fixed sentence « The caller is silent » is off (Phrases theme): then the model prompts the caller itself.", fr: "Utilisée seulement quand la phrase fixe « L'appelant se tait » est éteinte (thème Phrases) : le modèle relance alors lui-même." }],
    }),
    user_idle_max_prompts: d({
        type: "nombre",
        pas: "1",
        lecture: "entierPositif",
        libelle: { en: "How many times before hanging up", fr: "Nombre de relances avant de raccrocher" },
        aides: [{ en: "0 hangs up on the first silence, with the goodbye below.", fr: "0 raccroche au premier silence, avec l'au revoir ci-dessous." }],
    }),
    user_idle_goodbye_prompt: d({
        type: "zone",
        libelle: { en: "Before hanging up", fr: "Avant de raccrocher" },
        aides: [{ en: "The call is hung up right after this one, whatever the model answers.", fr: "L'appel est coupé juste après, quoi que réponde le modèle." }],
    }),
    raccrochage_silence_agent_s: d({
        type: "nombre",
        pas: "1",
        lecture: "decimal",
        libelle: { en: "Hang up after the agent is silent for (seconds)", fr: "Raccrocher après un silence de l'agent de (secondes)" },
        aides: [
            {
                en: "When the agent owes an answer and nothing is heard at all. Protects the caller from a frozen agent. While a tool runs, the wait is 180 s whatever this says.",
                fr: "Quand l'agent doit une réponse et que rien n'est entendu. Protège l'appelant d'un agent figé. Pendant un outil, l'attente est de 180 s quoi qu'indique ce réglage.",
            },
        ],
    }),
    // passages-fiables (lot E): off by default.
    laisser_la_parole: d({
        type: "interrupteur",
        libelle: { en: "Let the caller take their time", fr: "Laisser l'appelant prendre son temps" },
        aides: [
            {
                en: "When the caller asks for a moment (to look something up or check), the arbiter recognises it on their words and the code grants the wait; the agent answers as usual, no tool is offered to it. During that wait the silence reminder is replaced by a gentle sentence (cause « The caller is taking their time » in the Phrases theme, with its own delay, 45 s by default) and the call is never hung up on silence. The caller speaking again lifts the wait. Off: the question is not asked.",
                fr: "Quand l'appelant demande un moment (chercher, vérifier), l'arbitre le reconnaît sur sa parole et le code accorde l'attente ; l'agent répond normalement, aucun outil ne lui est offert. Pendant cette attente, la relance de silence est remplacée par une phrase douce (motif « L'appelant prend son temps » du thème Phrases, avec son propre délai, 45 s par défaut) et l'appel n'est jamais raccroché pour silence. L'appelant qui reparle lève l'attente. Éteint : la question n'est pas posée.",
            },
        ],
    }),
    // [.mark] builder-agent-vocal, lot 8: the engine's interventions. All ON by default (an agent without the key is on).
    moteur_sorties_de_l_etape: d({
        type: "interrupteur",
        libelle: { en: "Name the first missing thing behind each exit", fr: "Nommer la première chose qui manque derrière chaque sortie" },
        aides: [
            {
                en: "For each exit of the step, a line tells the model the first thing still missing in the arrival step: the code picks the next question, the model words it. Needs « Show what is known and what is expected » (Call data). Off: those lines are not written.",
                fr: "Pour chaque sortie de l'étape, une ligne dit au modèle la première chose qui manque encore dans l'étape d'arrivée : le code choisit la question suivante, le modèle la formule. Demande « Montrer ce qui est connu et ce qui est attendu » (Données de l'appel). Éteint : ces lignes ne sont pas écrites.",
            },
        ],
    }),
    moteur_sortie_d_impasse: d({
        type: "interrupteur",
        libelle: { en: "Dead-end guard", fr: "Garde-fou d'impasse" },
        aides: [
            {
                en: "Counts the signs of a conversation going round in circles (a sentence repeated, the same request sent again, three turns with nothing new, a third entry in a step), shows the model its two notices, then at the third time says the dead-end sentence and changes step. Off: nothing is counted, shown or done.",
                fr: "Compte les signes d'une conversation qui tourne en rond (réplique redite, même demande renvoyée, trois tours sans rien de nouveau, troisième entrée dans une étape), montre au modèle ses deux notices, puis au troisième temps dit la phrase d'impasse et change d'étape. Éteint : rien n'est compté, montré ni fait.",
            },
        ],
    }),
    moteur_parole_avant_outil: d({
        type: "interrupteur",
        libelle: { en: "Do not wake the model after an instant tool that already spoke", fr: "Ne pas relancer le modèle après un outil instantané déjà annoncé" },
        aides: [
            {
                en: "A tool that returns at once does not wake the model again when the same answer had already spoken before calling it. Off: the model is always woken after such a tool and may repeat its sentence.",
                fr: "Un outil qui rend tout de suite ne relance pas le modèle quand la même réponse avait déjà parlé avant de l'appeler. Éteint : le modèle est toujours relancé après un tel outil et peut redire sa phrase.",
            },
        ],
    }),
    moteur_main_passee: d({
        type: "interrupteur",
        libelle: { en: "Silence the agent that passed the call on", fr: "Faire taire l'agent qui a passé la main" },
        aides: [
            {
                en: "Around a handover: the agent that passed the call on no longer answers, and a request that ends on the assistant's own words gets the handover note. Off: neither. ⚠️ The previous agent may then speak over the new one, and the provider may refuse the request. Groups of agents.",
                fr: "Autour d'une passation : l'agent qui a passé la main ne répond plus, et une requête qui finit par les paroles de l'assistant reçoit la note de passation. Éteint : ni l'un ni l'autre. ⚠️ L'ancien agent peut alors parler par-dessus le nouveau, et le fournisseur peut refuser la requête. Groupes d'agents.",
            },
        ],
    }),
    moteur_ordre_outil_puis_parole: d({
        type: "interrupteur",
        libelle: { en: "Put the spoken sentence after the tool result", fr: "Remettre la phrase dite après le résultat de l'outil" },
        aides: [
            {
                en: "In the copy of the request sent to the model, the sentence said before a tool is moved after the tool's result, so the caller's words never follow a tool result directly. Off: the order is sent as recorded; some providers refuse it (error 400).",
                fr: "Dans la copie de la requête envoyée au modèle, la phrase dite avant un outil est replacée après le résultat de l'outil, pour que la parole de l'appelant ne suive jamais directement un résultat d'outil. Éteint : l'ordre est envoyé tel qu'enregistré ; certains fournisseurs le refusent (erreur 400).",
            },
        ],
    }),
    moteur_compte_rendu_de_phrase: d({
        type: "interrupteur",
        libelle: { en: "Report to the model after a sentence of the code", fr: "Compte rendu au modèle après une phrase du code" },
        aides: [
            {
                en: "After a sentence said by the code, the model receives a short report in French in the tool result (what happened, what the caller heard, what is noted, what is no longer possible). Off: no report. ⚠️ Without it the model may repeat the sentence the caller has just heard.",
                fr: "Après une phrase dite par le code, le modèle reçoit dans le résultat de l'outil un court compte rendu en français (ce qui s'est passé, ce que l'appelant a entendu, ce qui est noté, ce qui n'est plus possible). Éteint : aucun compte rendu. ⚠️ Sans lui, le modèle peut redire la phrase que l'appelant vient d'entendre.",
            },
        ],
    }),
    moteur_phrases_coupees: d({
        type: "interrupteur",
        libelle: { en: "Rewrite a cut sentence for the model", fr: "Réécrire pour le modèle une phrase coupée" },
        aides: [
            {
                en: "When the caller cut off a sentence said by the code, the request sent to the model says what was actually heard. Off: the request carries the whole sentence. Phone only (nothing is cut on the keyboard).",
                fr: "Quand l'appelant a coupé une phrase dite par le code, la requête envoyée au modèle dit ce qui a réellement été entendu. Éteint : la requête porte la phrase entière. Téléphone seulement (rien ne se coupe au clavier).",
            },
        ],
    }),
    moteur_replique_inachevee: d({
        type: "interrupteur",
        libelle: { en: "Hold back an unfinished reply", fr: "Retenir une réplique inachevée" },
        aides: [
            {
                en: "Clerk mode with transitions in the reply. A reply that ends in the middle of a sentence is not spoken to its end nor kept, and the model answers once more. Off: the reply is spoken as it stands.",
                fr: "Mode greffier avec les portes dans la réponse. Une réponse qui s'arrête en pleine phrase n'est ni dite jusqu'au bout ni gardée, et le modèle répond une fois de plus. Éteint : la réponse est dite telle quelle.",
            },
        ],
    }),
    moteur_reponse_muette: d({
        type: "interrupteur",
        libelle: { en: "Ask again after a silent reply", fr: "Relancer après une réponse muette" },
        aides: [
            {
                en: "Clerk mode with transitions in the reply. A reply with no sentence and no transition (only a note, for instance) makes the model answer once more. Off: the turn stays silent.",
                fr: "Mode greffier avec les portes dans la réponse. Une réponse sans phrase ni porte (une note seule, par exemple) fait répondre le modèle une fois de plus. Éteint : le tour reste muet.",
            },
        ],
    }),
    moteur_notes_de_passation: d({
        type: "interrupteur",
        libelle: { en: "Write the handover notes", fr: "Écrire les notes de passation" },
        aides: [
            {
                en: "Groups of agents. The code writes a handover note in the prompt of the step that opens (the main agent's return, the colleague's first step). Off: the prompt is left as written. ⚠️ The colleague then no longer knows what is already noted.",
                fr: "Groupes d'agents. Le code écrit une note de passation dans le prompt de l'étape qui s'ouvre (retour de l'agent principal, première étape du collègue). Éteint : le prompt reste tel qu'écrit. ⚠️ Le collègue ne sait alors plus ce qui est déjà noté.",
            },
        ],
    }),
    // SA-22 (C18): on by default, silent while every action succeeds.
    moteur_fin_apres_action_non_aboutie: d({
        type: "interrupteur",
        libelle: { en: "Refuse once the end of a call with an unfinished action", fr: "Refuser une fois la fin d'un appel avec une action non aboutie" },
        aides: [
            {
                en: "When a tool marked « must succeed before the end of the call » (box on the tool) was called and its last result is not a success, or is still running, the first request to end the call is refused: the model finishes the action or tells the caller what happened. The second request ends the call. A « done » sentence said in that situation is held back. Nothing happens while every action succeeded. Off: the call ends as asked.",
                fr: "Quand un outil marqué « doit aboutir avant la fin de l'appel » (case sur l'outil) a été appelé et que son dernier résultat n'est pas un succès, ou tourne encore, la première demande de fin d'appel est refusée : le modèle termine l'action ou dit à l'appelant ce qui s'est passé. La seconde demande finit l'appel. Une phrase « c'est fait » dite dans ce cas est retenue. Rien ne se passe tant que toutes les actions ont abouti. Éteint : l'appel finit comme demandé.",
            },
        ],
    }),
    // figeage-v12 (D4): off by default.
    fiche_dans_le_systeme: d({
        type: "interrupteur",
        libelle: { en: "Show the record in the system instruction", fr: "Montrer la fiche dans l'instruction système" },
        aides: [
            {
                en: "Where the model reads the record's state (what is noted, what is still expected). Off: as a message of the caller, just before their last words. On: at the end of the system instruction, rebuilt for every request, which is where the model takes its orders; it stops asking again for what the record already holds. Works with any model. Takes effect on the next call.",
                fr: "L'endroit où le modèle lit l'état de la fiche (ce qui est noté, ce qui est encore attendu). Éteint : comme un message de l'appelant, juste avant ses dernières paroles. Allumé : à la fin de l'instruction système, recalculée à chaque requête, là où le modèle prend ses consignes ; il ne redemande plus ce que la fiche tient déjà. Marche avec tout modèle. Prend effet au prochain appel.",
            },
        ],
    }),
    // agent-facon-tala (C8): off by default.
    fiche_forme_courte: d({
        type: "interrupteur",
        libelle: { en: "Short record block", fr: "Bloc de fiche court" },
        aides: [
            {
                en: "What the model is told along with the record's state. Off: the block as before, with its instructions (« do not ask again », « let the caller choose »). On: the data lines only (what is noted, what is still expected, what our modules read) under a one-line heading; the instructions belong to the prompt. Use it with prompts that already say how to talk. Works with any model. Takes effect on the next call.",
                fr: "Ce que le modèle lit avec l'état de la fiche. Éteint : le bloc d'avant, avec ses consignes (« ne redemande pas », « fais choisir l'appelant »). Allumé : seulement les lignes de données (ce qui est noté, ce qui est encore attendu, ce que nos modules ont lu) sous un titre d'une ligne ; les consignes sont celles du prompt. À employer avec des prompts qui disent déjà comment parler. Marche avec tout modèle. Prend effet au prochain appel.",
            },
        ],
    }),
    // agent-facon-tala (C3 bis): off by default.
    prechauffer_les_collegues: d({
        type: "interrupteur",
        libelle: { en: "Warm up the colleagues", fr: "Préchauffer les collègues" },
        aides: [
            {
                en: "Whether the colleagues' prompts are read ahead. Off (default): nothing changes. On: at the start of the call, one minimal request per colleague of the group (one token asked, nothing said, nothing written in the conversation) carries the colleague's entry prompt with the agent's cache key, so that the real first request finds the start of that prompt already read and the handoff is shorter. Needs the colleagues to be preloaded (on by default in a group). Works with any model; a provider without a cache just receives an ordinary small request.",
                fr: "Faut-il lire à l'avance les prompts des collègues. Éteint (défaut) : rien ne change. Allumé : au début de l'appel, une requête minimale par collègue du groupe (un jeton demandé, rien de dit, rien d'écrit dans la conversation) porte le prompt d'entrée du collègue avec la clé de cache de l'agent, pour que sa vraie première requête retrouve ce début de prompt déjà lu et que la passation soit plus courte. Demande que les collègues soient préchargés (le cas par défaut dans un groupe). Marche avec tout modèle ; un fournisseur sans cache reçoit une petite requête ordinaire. Prend effet au prochain appel.",
            },
        ],
    }),
    // agent-facon-tala (C1): off by default.
    reconnaitre_un_outil_ecrit: d({
        type: "interrupteur",
        libelle: { en: "Recognise a tool written as text", fr: "Reconnaître un outil écrit en texte" },
        aides: [
            {
                en: "When the model's whole reply is only the name of one of its tools (bare, or dressed up with underscores, italics, punctuation or arguments), the reply becomes the call of that tool: it is never spoken and never kept in the history, so the model stops imitating it. A reply that holds real text besides the name is never touched. Off: the reply is kept as written. Works with any model. Takes effect on the next call.",
                fr: "Quand toute la réponse du modèle n'est que le nom d'un de ses outils (nu, ou habillé de tirets bas, d'italiques, de ponctuation ou d'arguments), la réponse devient l'appel de cet outil : elle n'est jamais dite ni gardée dans l'historique, le modèle cesse donc de l'imiter. Une réponse qui contient du vrai texte en plus du nom n'est jamais touchée. Éteint : la réponse est gardée telle qu'écrite. Marche avec tout modèle. Prend effet au prochain appel.",
            },
        ],
    }),
    // passages-fiables (lot F): off by default.
    signaler_un_probleme: d({
        type: "interrupteur",
        libelle: { en: "The agent can flag an issue", fr: "L'agent peut signaler un problème" },
        aides: [
            {
                en: "Offers the agent a tool to flag, silently, that it is lost: an ambiguous request, a rule it does not know, a failing tool. It gives a short reason and a category. Nothing is said to the caller and the call goes on; two flags at most per call. The flags, with those the code raises itself, are listed in the « To triage » page of the menu. Off: the tool is not offered.",
                fr: "Offre à l'agent un outil pour signaler, sans rien dire, qu'il est perdu : une demande ambiguë, une règle qu'il ne connaît pas, un outil qui échoue. Il donne un motif court et une catégorie. Rien n'est dit à l'appelant et l'appel continue ; deux signalements au plus par appel. Les signalements, avec ceux que le code lève lui-même, sont listés dans la page « À trier » du menu. Éteint : l'outil n'est pas offert.",
            },
        ],
    }),
    // passages-fiables (lot G): off by default (D8: the mail is not wired this week).
    alertes_par_mail: d({
        type: "interrupteur",
        libelle: { en: "Alerts by mail", fr: "Alertes par mail" },
        aides: [
            {
                en: "At the end of a call that raised alerts (call ended in error, tool failure, transfer failed), sends ONE grouped mail to the organization's notification addresses and to .mark's. The alerts are always listed in the « Alerts » page of the menu, mail or not; without a mail server nothing is sent and nothing is lost. Off: no mail.",
                fr: "À la fin d'un appel qui a levé des alertes (appel terminé en erreur, outil en échec, transfert échoué), envoie UN seul mail regroupé aux adresses de notification de l'organisation et à celles de .mark. Les alertes sont toujours listées dans la page « Alertes » du menu, mail ou non ; sans serveur de mail rien n'est envoyé et rien n'est perdu. Éteint : pas de mail.",
            },
        ],
    }),
    // ---- Module Restauration (lots 4, 5, 24 ; lot 13, M8) : la recherche dans une liste, la commande sur catalogue, les garde-fous des outils ----
    recherche_dans_une_liste: d({
        type: "interrupteur",
        libelle: { en: "Search in a closed list", fr: "Chercher dans une liste fermée" },
        aides: [
            {
                en: "Lets the agent look an item up in a closed list (the items of a menu, the brands of a trade) from what the caller says, with the transcription's mistakes: an item is picked only when it is the only one that fits, otherwise the agent asks which.",
                fr: "Laisse l'agent chercher un élément dans une liste fermée (les plats d'une carte, les marques d'un métier) d'après ce que dit l'appelant, avec les erreurs de la transcription : un élément n'est retenu que s'il est le seul à convenir, sinon l'agent demande lequel.",
            },
            { en: "No effect in realtime mode.", fr: "Sans effet en mode temps réel." },
        ],
    }),
    recherche_liste_seuil_retenu: d({
        type: "nombre",
        pas: "0.01",
        lecture: "decimal",
        libelle: { en: "Score from which an item is picked", fr: "Score à partir duquel un élément est retenu" },
        aides: [
            {
                en: "Score from which an item is picked (when it is alone to reach it). Higher = more questions, fewer mistakes. From 0.6 to 1; default 0.9.",
                fr: "Score à partir duquel un élément est retenu (quand il est seul à l'atteindre). Plus haut : plus de questions, moins d'erreurs. De 0,6 à 1 ; défaut 0,9.",
            },
        ],
    }),
    recherche_liste_seuil_ambigu: d({
        type: "nombre",
        pas: "0.01",
        lecture: "decimal",
        libelle: { en: "Score from which an item is offered as a choice", fr: "Score à partir duquel un élément est proposé au choix" },
        aides: [
            {
                en: "Score from which an item is offered as a choice (2 or 3 choices and a question). Below it, nothing is offered. From 0.5 to 0.95; default 0.72.",
                fr: "Score à partir duquel un élément est proposé au choix (2 ou 3 choix et une question). En dessous, rien n'est proposé. De 0,5 à 0,95 ; défaut 0,72.",
            },
        ],
    }),
    recherche_liste_son: d({
        type: "interrupteur",
        libelle: { en: "Use sounds to recognise items", fr: "Reconnaître les éléments par le son" },
        aides: [
            {
                en: "Compares how the heard words sound with how each item sounds, in addition to the spelling. Off: spelling only.",
                fr: "Compare le son des mots entendus avec celui de chaque élément, en plus de l'orthographe. Éteint : orthographe seule.",
            },
        ],
    }),
    recherche_liste_sens: d({
        type: "interrupteur",
        libelle: { en: "Also propose the closest in meaning", fr: "Proposer aussi les plus proches par le sens" },
        aides: [
            {
                en: "Also proposes the items closest in meaning (needs a model). It only ever proposes: it never picks an item alone.",
                fr: "Propose aussi les éléments les plus proches par le sens (demande un modèle). Il ne fait que proposer : il ne retient jamais un élément seul.",
            },
        ],
    }),
    commande_sur_catalogue: d({
        type: "interrupteur",
        libelle: { en: "Take an order on a catalogue", fr: "Prendre une commande sur un catalogue" },
        aides: [
            {
                en: "Lets the agent take an order on a closed catalogue, item by item: the code holds the prices, the compulsory choices, the maximums and the shortages; the model only chooses how to say it. Off: the order tools are not offered.",
                fr: "Laisse l'agent prendre une commande sur un catalogue fermé, article par article : le code tient les prix, les choix obligatoires, les maximums et les ruptures ; le modèle choisit seulement comment le dire. Éteint : les outils de commande ne sont pas proposés.",
            },
            { en: "No effect in realtime mode.", fr: "Sans effet en mode temps réel." },
        ],
    }),
    commande_ordre_impose: d({
        type: "interrupteur",
        libelle: { en: "Ask the zone before any item", fr: "Demander la zone avant tout article" },
        aides: [
            {
                en: "When the order mode needs a zone (delivery), the zone is asked before any item.",
                fr: "Quand le mode de commande demande une zone (livraison), la zone est demandée avant tout article.",
            },
        ],
    }),
    commande_relecture_deux_temps: d({
        type: "interrupteur",
        libelle: { en: "Read the order back in two steps", fr: "Relire la commande en deux temps" },
        aides: [
            {
                en: "The order is read back first and saved only once the caller agrees; after a change, only what changed is read again.",
                fr: "La commande est relue d'abord et enregistrée seulement quand l'appelant est d'accord ; après un changement, seul ce qui a changé est relu.",
            },
        ],
    }),
    commande_vente_en_plus: d({
        type: "interrupteur",
        libelle: { en: "Offer something more", fr: "Proposer un plus" },
        aides: [
            {
                en: "The agent offers something more once per order, before reading it back.",
                fr: "L'agent propose un supplément une fois par commande, avant la relecture.",
            },
        ],
    }),
    commande_notes_libres: d({
        type: "interrupteur",
        libelle: { en: "Accept a free note on an item", fr: "Accepter une note libre sur un article" },
        aides: [
            {
                en: "Accepts a free note on an item (« well done », « sauce on the side »): printed and sent, never priced.",
                fr: "Accepte une note libre sur un article (« bien cuite », « sauce à part ») : imprimée et envoyée, jamais chiffrée.",
            },
        ],
    }),
    commande_mentions_de_remise: d({
        type: "nombre",
        pas: "1",
        lecture: "entierPositif",
        libelle: { en: "Discount mentions per call", fr: "Mentions de remise par appel" },
        aides: [
            {
                en: "How many times per call the agent speaks of a discount of its own accord (never to a caller in a hurry or who said no). A caller's question about the offers is always answered. Zero: only on demand. From 0 to 5.",
                fr: "Combien de fois par appel l'agent parle d'une remise de lui-même (jamais à un appelant pressé ou qui a dit non). La question d'un appelant sur les offres reçoit toujours sa réponse. Zéro : seulement à la demande. De 0 à 5.",
            },
        ],
    }),
    commande_fois_avant_la_sortie: d({
        type: "nombre",
        pas: "1",
        lecture: "entierPositif",
        libelle: { en: "Repeats in an order before leaving a message", fr: "Répétitions dans une commande avant le message" },
        aides: [
            {
                en: "How many times the same refusal or the same question comes back in an order before the agent offers to leave a message for the team. From 2 to 5.",
                fr: "Combien de fois le même refus ou la même question revient dans une commande avant que l'agent propose de laisser un message à l'équipe. De 2 à 5.",
            },
        ],
    }),
    commande_moities_prix: d({
        type: "choix",
        libelle: { en: "Price of a half-and-half item", fr: "Prix d'un article moitié-moitié" },
        aides: [
            {
                en: "Price of a half-and-half item: the dearer half, the average of the halves, or the sum.",
                fr: "Prix d'un article moitié-moitié : la moitié la plus chère, la moyenne des moitiés, ou la somme.",
            },
        ],
        options: [
            { valeur: "plus_chere", libelle: { en: "The dearer half", fr: "La moitié la plus chère" } },
            { valeur: "moyenne", libelle: { en: "The average of the halves", fr: "La moyenne des moitiés" } },
            { valeur: "somme", libelle: { en: "The sum", fr: "La somme" } },
        ],
    }),
    reservation_fois_avant_la_sortie: d({
        type: "nombre",
        pas: "1",
        lecture: "entierPositif",
        libelle: { en: "Misunderstandings in a reservation before leaving a message", fr: "Incompréhensions dans une réservation avant le message" },
        aides: [
            {
                en: "How many times a choice not understood, or a search without result, comes back in a reservation before the agent offers to leave a message for the team. From 2 to 5.",
                fr: "Combien de fois un choix non compris, ou une recherche sans résultat, revient dans une réservation avant que l'agent propose de laisser un message à l'équipe. De 2 à 5.",
            },
        ],
    }),
    reservation_boucle_fois_avant_la_sortie: d({
        type: "nombre",
        pas: "1",
        lecture: "entierPositif",
        libelle: { en: "Repeats in a reservation before leaving a message", fr: "Répétitions dans une réservation avant le message" },
        aides: [
            {
                en: "How many times the same question or the same refusal comes back in a reservation, with nothing moving forward, before the agent offers to leave a message for the team. From 2 to 5.",
                fr: "Combien de fois la même question ou le même refus revient dans une réservation, sans que rien n'avance, avant que l'agent propose de laisser un message à l'équipe. De 2 à 5.",
            },
        ],
    }),
    garde_arguments_controles: d({
        type: "interrupteur",
        libelle: { en: "Check the arguments of each tool", fr: "Contrôler les arguments de chaque outil" },
        aides: [
            {
                en: "Each argument the model gives a tool is checked by schema (type, size, closed list) before the tool runs; one that makes no sense is never a raw error: the tool asks the caller to say it again. Off by default: the arguments are used as given.",
                fr: "Chaque argument que le modèle donne à un outil est contrôlé par schéma (type, taille, liste fermée) avant que l'outil ne tourne ; un argument absurde n'est jamais une erreur brute : l'outil demande à l'appelant de le redire. Éteint par défaut : les arguments sont pris tels quels.",
            },
        ],
    }),
    garde_echec_repete: d({
        type: "interrupteur",
        libelle: { en: "Stop a tool that fails the same way twice", fr: "Arrêter un outil qui échoue deux fois pareil" },
        aides: [
            {
                en: "The same tool with the same arguments that fails the same way twice in a row is no longer run: it returns another strategy (the nearest ones, rephrase the question, a call-back request). Off by default: the tool is run each time.",
                fr: "Le même outil avec les mêmes arguments qui échoue deux fois de suite de la même façon n'est plus relancé : il rend une autre stratégie (les plus proches, reformuler la question, une demande de rappel). Éteint par défaut : l'outil est relancé à chaque fois.",
            },
        ],
    }),
    garde_nom_d_outil: d({
        type: "interrupteur",
        libelle: { en: "Fix a slightly wrong tool name", fr: "Rattraper un nom d'outil légèrement faux" },
        aides: [
            {
                en: "A tool name the model wrote slightly wrong (case, accents, a prefix, a letter) is attached to the one tool it clearly means; an unknown name is refused with the list of the tools. Off by default: an unknown name does nothing.",
                fr: "Un nom d'outil que le modèle a mal écrit (casse, accents, préfixe, une lettre) est rattaché à l'unique outil qu'il désigne clairement ; un nom inconnu est refusé avec la liste des outils. Éteint par défaut : un nom inconnu ne fait rien.",
            },
        ],
    }),
    garde_une_nouvelle_tentative: d({
        type: "interrupteur",
        libelle: { en: "Try a failed read once more", fr: "Retenter une lecture en échec une fois" },
        aides: [
            {
                en: "A READ that fails because the system does not answer (outage) is run once more, and only once; a write is never run again blindly. Off by default: no new attempt.",
                fr: "Une LECTURE qui échoue parce que le système ne répond pas (panne) est relancée une fois, une seule ; une écriture n'est jamais relancée à l'aveugle. Éteint par défaut : aucune nouvelle tentative.",
            },
        ],
    }),
    garde_ecritures_en_file: d({
        type: "interrupteur",
        libelle: { en: "Queue the writes on the same object", fr: "Mettre en file les écritures sur un même objet" },
        aides: [
            {
                en: "Tools that write into the same object (the same basket, the same booking) run one after the other, even if the model calls them at the same time; reads stay parallel. Off by default: they may run together.",
                fr: "Les outils qui écrivent dans un même objet (le même panier, la même réservation) tournent l'un après l'autre, même si le modèle les appelle en même temps ; les lectures restent en parallèle. Éteint par défaut : ils peuvent tourner ensemble.",
            },
        ],
    }),
    garde_chiffre_sans_source: d({
        type: "interrupteur",
        libelle: { en: "Hold back a figure with no source", fr: "Retenir un chiffre sans source" },
        aides: [
            {
                en: "An amount or a time the agent says that no tool result of the call, nor the caller, gives is held back; the model is asked once to say it again with the exact figure. Needs the « truth of the actions » box of the step. Off by default.",
                fr: "Un montant ou une heure que l'agent dit sans qu'aucun résultat d'outil de l'appel ni l'appelant ne le donne est retenu ; le modèle est prié une fois de le redire avec le chiffre exact. Demande la case « vérité des actions » de l'étape. Éteint par défaut.",
            },
        ],
    }),
    garde_fait_avant_outil: d({
        type: "interrupteur",
        libelle: { en: "Hold back a done fact said before the tool", fr: "Retenir un fait accompli dit avant l'outil" },
        aides: [
            {
                en: "When the model speaks THEN calls a tool in the same answer, the text can only be a waiting sentence: an amount, a time or a done fact (« it is saved ») said before the result is held back. Needs the « truth of the actions » box of the step. Off by default.",
                fr: "Quand le modèle parle PUIS appelle un outil dans la même réponse, le texte ne peut être qu'une phrase d'attente : un montant, une heure ou un fait accompli (« c'est enregistré ») dit avant le résultat est retenu. Demande la case « vérité des actions » de l'étape. Éteint par défaut.",
            },
        ],
    }),
    garde_confirmation_apres_reponse: d({
        type: "interrupteur",
        libelle: { en: "Confirm only after the caller's answer", fr: "Confirmer seulement après la réponse de la personne" },
        aides: [
            {
                en: "A confirmation (« confirm ») of a tool that reads back before saving is only accepted after the caller has spoken following that read-back; called in the same turn, it is not run and the model is told to wait for the answer. Off by default.",
                fr: "La confirmation (« confirmer ») d'un outil qui relit avant d'enregistrer n'est acceptée qu'après une réplique de la personne qui suit cette relecture ; appelée dans le même tour, elle n'est pas jouée et le modèle est prié d'attendre la réponse. Éteint par défaut.",
            },
        ],
    }),
    garde_prevenir_action_non_aboutie: d({
        type: "interrupteur",
        libelle: { en: "Warn if the call ends with an unfinished action", fr: "Prévenir si l'appel finit avec une action non aboutie" },
        aides: [
            {
                en: "If the call ends anyway while a tool marked « must succeed before the end of the call » has not succeeded, an alert is written for the call (Alerts page, and the grouped mail if the agent's mail box is on). Off by default: nothing is written.",
                fr: "Si l'appel finit quand même alors qu'un outil marqué « doit aboutir avant la fin de l'appel » n'a pas abouti, une alerte est écrite pour l'appel (page Alertes, et le mail regroupé si la case mail de l'agent est allumée). Éteint par défaut : rien n'est écrit.",
            },
        ],
    }),
} as const satisfies Record<string, Definition>;

export type CleCatalogue = keyof typeof CATALOGUE;

const lire = (brut: string, lecture: Lecture): number | undefined => {
    const valeur = lecture === "entier" || lecture === "entierPositif" ? parseInt(brut, 10) : parseFloat(brut);
    if (isNaN(valeur)) return undefined;
    if ((lecture === "entierPositif" || lecture === "decimalPositif") && valeur < 0) return undefined;
    return valeur;
};

/** The message a setting of the catalogue shows, or null (bounds, variable names). */
export const erreurDuReglage = (cle: CleCatalogue, valeur: unknown): Texte | null => {
    if (
        cle === "variables_commune"
        || cle === "variables_reference"
        || cle === "variables_telephone"
        || cle === "variables_code_postal"
        || cle === "variables_courriel"
        || cle === "variables_date"
    )
        return texteErreurVariables(valeur as string);
    if (typeof valeur === "number" || valeur === null || valeur === undefined) {
        return texteHorsBornes(cle, valeur as number | null | undefined);
    }
    return null;
};

/** The settings of a theme that cannot be saved, with their label and message. */
export const erreursDuCatalogue = (cles: readonly CleCatalogue[], valeurs: Record<string, unknown>) =>
    cles.flatMap((cle) => {
        const message = erreurDuReglage(cle, valeurs[cle]);
        return message ? [{ cle: cle as string, libelle: CATALOGUE[cle].libelle as Texte, message }] : [];
    });

/** One setting of the catalogue, drawn with its control (the sections' own). */
export const Reglage = ({
    cle,
    valeur,
    onChange,
    desactive = false,
    note = null,
    apres,
}: {
    cle: CleCatalogue;
    valeur: unknown;
    onChange: (valeur: unknown) => void;
    desactive?: boolean;
    note?: Texte | null;
    /** Something the section showed right under this control (a warning…). */
    apres?: ReactNode;
}) => {
    const definition: Definition = CATALOGUE[cle];
    const { t } = useLangue();
    const dansFenetre = useContext(ContexteLigneMaquette);
    const erreur = erreurDuReglage(cle, valeur);
    const commun = {
        cle,
        libelle: definition.libelle,
        aides: definition.aides ?? [],
        erreur,
        note,
    };

    switch (definition.type) {
        case "interrupteur": {
            const id = definition.id ?? cle;
            return (
                <ChampReglage {...commun} idControle={id} disposition="ligne">
                    <Switch id={id} checked={Boolean(valeur)} disabled={desactive} onCheckedChange={(coche) => onChange(coche)} />
                </ChampReglage>
            );
        }
        case "nombre": {
            const facultatif = definition.facultatif;
            const borne = BORNES[cle];
            const unite = decouperUnite(t(definition.libelle)).unite;
            const champ = (
                <Input
                    id={cle}
                    type="number"
                    step={definition.pas}
                    disabled={desactive}
                    placeholder={facultatif?.indication}
                    {...attributsDeBorne(cle)}
                    aria-invalid={erreur ? true : undefined}
                    value={facultatif ? ((valeur as number | null) ?? "") : (valeur as number)}
                    onChange={(e) => {
                        const brut = e.target.value;
                        if (facultatif && brut === "") {
                            onChange(null);
                            return;
                        }
                        const lu = lire(brut, definition.lecture);
                        if (lu !== undefined) onChange(lu);
                    }}
                    className={dansFenetre ? "h-8 w-20 border-transparent bg-transparent px-1 text-right text-lg font-semibold tabular-nums shadow-none md:text-lg" : undefined}
                />
            );
            if (!dansFenetre) {
                return (
                    <ChampReglage {...commun} idControle={cle} bornes={texteBornes(cle, Boolean(facultatif))}>
                        {champ}
                        {apres}
                    </ChampReglage>
                );
            }
            // K3 (maquette `Reglage`, nombre borné) : la valeur en grand à droite avec son unité, un curseur dessous.
            const pas = Number(definition.pas) || 1;
            const courant = typeof valeur === "number" ? valeur : (borne?.min ?? 0);
            return (
                <ChampReglage
                    {...commun}
                    idControle={cle}
                    bornes={texteBornes(cle, Boolean(facultatif))}
                    disposition="ligne"
                    sous={
                        <>
                            {borne && (
                                <div className="pt-1">
                                    <Curseur
                                        aria-label={t(definition.libelle)}
                                        min={borne.min}
                                        max={borne.max}
                                        step={pas}
                                        value={Math.min(Math.max(courant, borne.min), borne.max)}
                                        disabled={desactive}
                                        onChange={(e) => onChange(Number(e.target.value))}
                                        className="w-full"
                                    />
                                    <div className="flex justify-between text-[10px] text-muted-foreground">
                                        <span>{borne.min}</span>
                                        <span>{borne.max}</span>
                                    </div>
                                </div>
                            )}
                            {apres}
                        </>
                    }
                >
                    <span className="inline-flex items-center">
                        {champ}
                        {unite && <span className="ml-0.5 text-xs text-muted-foreground">{unite}</span>}
                    </span>
                </ChampReglage>
            );
        }
        case "choix":
            return (
                <ChampReglage {...commun} idControle={cle}>
                    {dansFenetre && definition.options.length <= 3 ? (
                        <Segments
                            cle={cle}
                            valeur={((valeur as string | null | undefined) ?? definition.nul) as string}
                            options={definition.options}
                            onChange={(v) => onChange(v === definition.nul ? null : v)}
                            desactive={desactive}
                        />
                    ) : (
                        <OptionsTraduites
                            cle={cle}
                            valeur={((valeur as string | null | undefined) ?? definition.nul) as string}
                            options={definition.options}
                            onChange={(v) => onChange(v === definition.nul ? null : v)}
                        />
                    )}
                </ChampReglage>
            );
        case "texte":
            return (
                <ChampReglage {...commun} idControle={cle}>
                    <Input
                        id={cle}
                        {...attributDeLongueur(cle)}
                        aria-invalid={erreur ? true : undefined}
                        value={(valeur as string) ?? ""}
                        onChange={(e) => onChange(e.target.value)}
                    />
                </ChampReglage>
            );
        case "zone":
            return (
                <ChampReglage {...commun} idControle={cle}>
                    <Textarea
                        id={cle}
                        {...attributDeLongueur(cle)}
                        rows={3}
                        value={(valeur as string) ?? ""}
                        onChange={(e) => onChange(e.target.value)}
                    />
                </ChampReglage>
            );
        case "etiquettes":
            return (
                <ChampReglage {...commun} idControle={cle}>
                    <ChampEtiquettes
                        id={cle}
                        valeurs={(valeur as string[]) ?? []}
                        onChange={(valeurs) => onChange(valeurs)}
                        placeholder={definition.indication}
                        maxElements={NOMBRE_MAX_ELEMENTS[cle]}
                    />
                </ChampReglage>
            );
    }
};

/** K3 (maquette `Reglage`, choix court) : des segments dans une pastille grise, le choisi en blanc. */
export const Segments = ({
    cle,
    valeur,
    options,
    onChange,
    desactive,
}: {
    cle: string;
    valeur: string;
    options: Array<{ valeur: string; libelle: Texte }>;
    onChange: (valeur: unknown) => void;
    desactive: boolean;
}) => {
    const { t } = useLangue();
    return (
        <div id={cle} role="radiogroup" className="inline-flex rounded-xl bg-muted p-1">
            {options.map((option) => (
                <button
                    key={option.valeur}
                    type="button"
                    role="radio"
                    data-valeur={option.valeur}
                    aria-checked={valeur === option.valeur}
                    disabled={desactive}
                    onClick={() => onChange(option.valeur)}
                    className={cn(
                        "cursor-pointer rounded-lg px-3 py-1.5 text-sm hover:font-medium",
                        valeur === option.valeur ? "bg-background font-medium shadow-sm" : "text-muted-foreground",
                    )}
                >
                    {t(option.libelle)}
                </button>
            ))}
        </div>
    );
};

const OptionsTraduites = ({
    cle,
    valeur,
    options,
    onChange,
}: {
    cle: string;
    valeur: string;
    options: Array<{ valeur: string; libelle: Texte }>;
    onChange: (valeur: unknown) => void;
}) => {
    const { t } = useLangue();
    return (
        <Select value={valeur} onValueChange={(v) => onChange(v)}>
            <SelectTrigger id={cle}>
                <SelectValue />
            </SelectTrigger>
            <SelectContent>
                {options.map((option) => (
                    <SelectItem key={option.valeur} value={option.valeur}>
                        {t(option.libelle)}
                    </SelectItem>
                ))}
            </SelectContent>
        </Select>
    );
};

/** The settings of the catalogue a configuration carries, read as the sections read them. */
export const extraire = <K extends CleCatalogue>(configurations: WorkflowConfigurations, cles: readonly K[]) =>
    Object.fromEntries(
        cles.map((cle) => [
            cle,
            cle === "tts_replacements"
                ? ((configurations as Record<string, unknown>)[cle] ?? [])
                : (configurations as Record<string, unknown>)[cle],
        ]),
    ) as Record<K, unknown>;
