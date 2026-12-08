"""[.mark] La fiche au fil de l'eau (plan 2026-09-23, `Labo-agent-vocal/plans/`).

Un outil, `noter_information`, que le modèle appelle à n'importe quelle étape
pour écrire ou corriger un champ de la fiche de l'appel.

Tout le dispositif vit ici, hors du moteur, pour que la prochaine montée de
version de Dograh ne rencontre que des points d'accroche courts (D39) :

- ``ReglagesFiche`` : l'interrupteur et les champs, lus dans la configuration
  de l'agent. ``None`` quand l'interrupteur est éteint : l'outil n'existe pas (D12).
- ``ecrire_dans_la_fiche`` : LE point d'écriture unique (D35). L'outil l'appelle ;
  le balayage de fin d'appel et un futur « greffier » l'appelleront. Les contrôles
  vivent ici et nulle part ailleurs, sinon deux copies divergent en silence.
- ``brancher_noter_information`` : le schéma de l'outil (D3) et son gestionnaire.
- ``montrer_la_fiche`` : l'état de la fiche (ce qui est noté) ajouté à chaque
  requête de conversation, juste avant la dernière parole de l'appelant (D14,
  D43), sans la liste de ce qui manque (A7).

🔑 Une seule relance du modèle par tour, dans tous les ordres (D40, T1.5).
Le regroupement de Pipecat NE SUFFIT PAS : il ne compte comme « en cours » qu'une
fonction déjà signalée à l'agrégateur, et la note, instantanée, finit avant que
la porte le soit -- Pipecat relance alors deux fois (prouvé par T1.4, 24/09).
``SuiviDesTours`` relève donc la composition du tour AVANT que la moindre
fonction ne démarre : dans un tour qui contient une note, seul le DERNIER
résultat du tour relance le modèle, note ou porte. Une note seule relance donc
(Mistral ne parle jamais en appelant un outil : sans relance, l'agent resterait
muet). Avec une autre fonction dans le tour, ou sans note : Pipecat, inchangé.
"""

from __future__ import annotations

import asyncio
import json
import re
import unicodedata
from collections.abc import Callable, Iterable, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import lru_cache
from typing import Any

from loguru import logger
from pipecat.adapters.schemas.function_schema import FunctionSchema
from pipecat.frames.frames import FunctionCallResultProperties
from pipecat.services.llm_service import FunctionCallParams
from rapidfuzz import fuzz

from api.services.groupe.passations import est_la_note_de_passation
from api.services.interventions_du_moteur import CLE_SORTIES_DE_L_ETAPE, est_allumee
from api.schemas.fiche_agent import (
    ChampFiche,
    OrigineChamp,
    cle_dit,
    cle_insee,
    est_un_champ_de_nom,
    verifier_champs,
)
from api.schemas.lexique_metier import normaliser_terme
from api.services.communes.base import base_si_chargee, cle_sonore, normaliser
from api.services.communes.mention import MARQUE as MARQUE_COMMUNES
from api.services.epellation.mention import MARQUE as MARQUE_EPELLATION
from api.services.lexique.analyse import SEUIL_A_CONFIRMER
from api.services.lexique.correction import MARQUE as MARQUE_LEXIQUE
from api.services.lexique.epellation import terme_epele
from api.services.nombres.lecture import lire_nombres, reecrire
from api.services.nombres.mention import MARQUE as MARQUE_NOMBRES
from api.services.nombres.voix import en_mots
from api.services.voies import base as base_voies
from api.services.voies.analyse import ARTICLES as ARTICLES_DE_VOIE
from api.services.voies.analyse import SURE as VOIE_SURE
from api.services.voies.analyse import analyser as analyser_voie
from api.services.voies.analyse import est_type as est_type_de_voie
from api.services.voies.mention import MARQUE as MARQUE_VOIES
from api.services.workflow.dates_relatives import est_une_date, lire_date
from api.services.workflow.dto import ExtractionVariableDTO

NOM_OUTIL = "noter_information"
# fiabilite-orchestration, lot 1 : la source d'une écriture faite par le résultat d'un outil
# (champ « rempli par l'outil »), distincte de « outil » (``noter_information``, le modèle).
SOURCE_ACTION = "action"
CLE_INTERRUPTEUR = "fiche_au_fil_de_leau"
CLE_CHAMPS = "fiche_champs"
CLE_ETAT = "fiche_etat"
CLE_JOURNAL = "fiche_journal"
# Les traces que les modules écrivent déjà dans la fiche de l'appel (lecture_appelant).
TRACE_COMMUNES = "communes_verifiees"
TRACE_VOIES = "voies_verifiees"
TRACE_EPELLATIONS = "epellations_lues"
TRACE_NOMBRES = "nombres_lus"
TRACE_LEXIQUE = "lexique_reconnu"
# C2 : le numéro du dernier message de l'appelant lu par les modules, et que
# chacune de leurs traces porte (`verification_communes.CLE_TOUR`, tenu égal
# par un test : importer le module des communes ici bouclerait les imports).
CLE_TOUR = "tour_appelant"

CONSIGNE_A_CONFIRMER = (
    "Noté, mais pas vérifié : fais confirmer cette information à la personne."
)
CONSIGNE_AMBIGU = (
    "Noté, mais plusieurs possibilités : demande à la personne laquelle est la bonne."
)
# Run 828 : la personne dit « Ponce-Alpes-Maxence », le module tranche Pont-Sainte-
# Maxence, la fiche l'écrit juste... et l'agent redit « Ponce-Alpes-Maxence » : depuis
# que les notes entre crochets ont disparu (D13), rien ne lui donnait l'écriture
# retenue. Le résultat de l'outil la lui rend.
# A6 (runs 830 à 837) : « quand tu redis… » s'est lu comme « redis-la » : commune
# redite six fois sur dix, refaite confirmer deux fois. La consigne dit d'abord de
# NE PAS la redire, et seulement ensuite comment l'écrire si c'est nécessaire.
CONSIGNE_ECRITURE_RETENUE = (
    "Noté sous son écriture officielle. Tu ne la redis pas et tu ne la fais pas "
    "confirmer ; si tu dois la redire plus tard, utilise cette écriture."
)
# A3 (runs 831, 835) : les descriptions des champs, lues avant par la seule
# extraction, sont sous les yeux du modèle qui parle depuis que l'outil existe ;
# « code, étage, animal » s'y est lu comme une liste de questions (« Y a-t-il un
# animal ? »), alors que le prompt de l'étape interdisait toute question d'accès.
NOTE_DESCRIPTIONS = (
    "Les descriptions des champs disent seulement ce que chaque champ contient : "
    "elles sont à lire uniquement, ce ne sont jamais des questions à poser. Ce que "
    "tu demandes à la personne, c'est le prompt de l'étape qui le dit."
)
# Lot 11 de correctifs-apres-banc-commun (F-9, K6b étendu) : la règle que le greffier a depuis le lot 3, pour
# l'outil de notes et le post-scriptum aussi (« aucune idée » noté « refusé » au run 1496). Aucun mot de métier.
REGLE_REFUS_ET_IGNORANCE = (
    "Quand la personne refuse de donner une information, écris « refusé » dans le champ, jamais une valeur. "
    "Ne pas savoir n'est pas refuser : quand elle dit qu'elle ne sait pas ou ne se souvient plus (« aucune "
    "idée », « je ne sais plus »), n'écris rien dans ce champ, ou « inconnu » s'il l'accepte ; jamais « refusé »."
)

# A5 (runs 831, 837) : un refus rendu sans consigne a poussé le modèle à faire
# confirmer SA version (« c'est bien en 2025 ? ») jusqu'à l'entendre dite : quatre
# tours pour une année au run 837, « ça casse le naturel » (Evan).
CONSIGNE_NON_DIT = (
    "Pas noté : {champs} n'a pas été dit tel quel par la personne. Note ses mots "
    "exacts ; ne lui fais pas confirmer ta version et ne repose pas la question."
)

# C1 (chantier correctifs-banc-34, run 887) : un numéro à 11 chiffres entrait dans
# la fiche. Le refus ne dit pas « pas dit tel quel » (ce serait faux, et pousserait à
# relire la version du modèle) : il fait redonner la valeur en entier.
CONSIGNE_NOMBRE_DE_CHIFFRES = (
    "Pas noté : il manque ou il y a trop de chiffres dans {champs}. Fais redonner "
    "le numéro en entier ; ne relis pas ta version."
)

# K10 (run 1507, lot 3 de correctifs-apres-banc-commun) : le greffier avait écrit un numéro de dix
# chiffres alors que la personne n'en avait dit que huit (« noté sûr »). Un numéro n'est écrit que si
# ses chiffres sont dans les paroles ; sinon le champ reste vide et on fait redonner le numéro.
RAISON_CHIFFRES_NON_DITS = "chiffres_non_dits"
_NOMBRE_DE_CHIFFRES = "nombre_de_chiffres"
CONSIGNE_CHIFFRES_MANQUANTS = (
    "Pas noté : il manque des chiffres dans {champs} (la personne n'en a pas dit assez). Fais "
    "redonner le numéro en entier ; ne le complète pas et ne relis pas ta version."
)

# C3 (PB6, run 845) : le module avait Senlis, Chamant, Avilly pour « soixante
# trois cents » ; rien n'était proposé, l'agent faisait confirmer la commune
# fausse. L'agent éteint, qui les avait, a trouvé Senlis en un tour (run 846).
CONSIGNE_A_PROPOSER = (
    "Pour {champs} : propose à la personne ces possibilités une par une, dans "
    "l'ordre, en attendant sa réponse à chacune, puis note celle qu'elle reconnaît."
)

# Écrite au mot au lot 0 (outil Dograh `e42be297`, 20 appels), reprise telle
# quelle (plan, « Description de l'outil »). ⛔ Ne pas la retoucher sans essai.
# A3 (runs 831, 835) : la dernière phrase est ajoutée ; le banc de sortie l'essaie.
DESCRIPTION_OUTIL = (
    "Note dans la fiche de l'appel une information que la personne vient de "
    "donner, ou corrige une information déjà notée. Appelle cet outil à chaque "
    "fois que la personne donne ou corrige une information, à n'importe quel "
    "moment de l'appel et quelle que soit l'étape. Il ne fait changer d'étape en "
    "aucun cas : si une sortie d'étape s'applique aussi, appelle les deux dans le "
    "même tour. Remplis uniquement les champs que la personne vient de donner, "
    "laisse les autres vides. Écris la valeur telle que la personne l'a dite, "
    "sans rien compléter ni inventer. Exemples : la personne dit « c'est à Creil, "
    "60100 » → commune = « Creil », code_postal = « 60100 ». La personne dit "
    "« non pardon, c'est au 14 rue de la République, pas au 12 » → "
    "adresse_intervention = « 14 rue de la République ». La personne dit « je suis Mme "
    "Lefèvre, L E F E V R E » → nom = « LEFEVRE ». Après l'appel de l'outil, "
    "poursuis la conversation normalement. " + NOTE_DESCRIPTIONS + " " + REGLE_REFUS_ET_IGNORANCE
)


CLE_MODE = "fiche_mode_de_note"
MODE_OUTIL = "outil"
MODE_POST_SCRIPTUM = "post_scriptum"
MODE_GREFFIER = "greffier"
# V10 (1t.2) : une seule voix. Le modèle écrit sa fiche par l'outil, la fiche d'après l'appel se relit à la fin : le greffier joue comme avant (portes dans la réponse, notices) sans appeler de second modèle.
MODE_FIN_D_APPEL = "fin_d_appel"
# Plan porte-parlee, D1 : la porte se prend dans la réponse (Postscript seulement).
CLE_PORTES_DANS_LA_REPONSE = "portes_dans_la_reponse"
# Plan mode-prise-de-notes, D1 : les modes qu'un appel peut jouer (partie 2 : le greffier).
MODES_JOUABLES = (MODE_OUTIL, MODE_POST_SCRIPTUM, MODE_GREFFIER, MODE_FIN_D_APPEL)
# Plan postscriptum-note-d-abord (Q1, Q2) : l'ordre de la réponse en Postscript.
# « porte, phrase, note » : l'ordre d'avant, gardé pour comparer. « porte, note,
# phrase » (S1) : la phrase s'écrit en sachant ce qui vient d'être noté.
CLE_ORDRE_DE_LA_REPONSE = "ordre_de_la_reponse"
ORDRE_PHRASE_PUIS_NOTE = "porte_phrase_note"
ORDRE_NOTE_PUIS_PHRASE = "porte_note_phrase"
ORDRES_JOUABLES = (ORDRE_PHRASE_PUIS_NOTE, ORDRE_NOTE_PUIS_PHRASE)
# Plan postscriptum-note-d-abord (Q2 bis, Q3) : les indices des modules de donnée,
# montrés au modèle avec l'état de la fiche, jamais écrits dans la fiche (S2).
CLE_INDICES_DES_MODULES = "indices_des_modules"
# Lot E d'agent-leger-greffier (P1).
CLE_ETIQUETTES = "etiquettes_des_etapes"
# Lot 2 d'orchestrateur-trois-cerveaux (D4) : la ligne « Déjà connu : … » collée à la question.
CLE_DEJA_CONNU = "fiche_deja_connu"
# Chantier postscriptum-et-communes, B5 : la phrase qui redemande ce que la note du même tour
# vient d'écrire n'est pas dite (« porte, note, phrase » seulement). Option par agent, éteinte.
CLE_PHRASE_SANS_REDEMANDE = "phrase_sans_redemande"
# Chantier greffier-conversation, lot E (C4, D6) : le code lance le transfert à l'arrivée.
CLE_TRANSFERT_GARANTI = "transfert_garanti"
CLE_FORMULATIONS_D_ACTION = "verite_formulations_d_action"
# Chantier schema-parcours-unique (C1) : la case « Generate the flow map » pilote aussi le
# bloc de fin d'étape unique et le retrait du bloc de prise de notes (greffier, portes dans
# la réponse). Elle remplace la case ``parcours_lisible`` du lot 4 ter de repliques-coupees.
CLE_SCHEMA_DU_PARCOURS = "generer_schema_parcours"


def _connu_et_attendu(run_configs: dict) -> bool:
    return bool(run_configs.get(CLE_ETIQUETTES)) or run_configs.get(CLE_DEJA_CONNU) is True


def _mode(run_configs: dict) -> str:
    """Le mode de prise de notes de l'agent. Sans la clé (configuration d'avant
    le réglage) : l'outil. Une valeur injouable ne coûte pas l'appel : l'outil."""
    mode = run_configs.get(CLE_MODE)
    if mode is None:
        return MODE_OUTIL
    if mode not in MODES_JOUABLES:
        logger.warning(f"[fiche] mode de prise de notes injouable : {mode!r}, outil")
        return MODE_OUTIL
    return mode


@dataclass(frozen=True)
class ReglagesFiche:
    champs: tuple[ChampFiche, ...]
    # C10 (PB12) : les termes du lexique de l'organisation, par forme comparée
    # (`normaliser_terme`), avec leur écriture officielle. Variantes comprises.
    termes_du_lexique: dict[str, str] = field(default_factory=dict)
    # Plan mode-prise-de-notes, D1 : comment la fiche s'écrit pendant l'appel.
    mode: str = MODE_OUTIL
    # V10 (1t.2) : « fin d'appel » = le mode greffier sans second modèle (``service_du_greffier`` rend ``(None, None)``).
    sans_greffier: bool = False
    # Plan porte-parlee, D1 : la porte se prend dans la réponse (Postscript ; greffier
    # depuis le lot A de greffier-conversation).
    portes_dans_la_reponse: bool = False
    # Plan postscriptum-note-d-abord : l'ordre de la réponse (Postscript seul) et les indices
    # (Postscript, et greffier depuis modules-et-cerveaux).
    ordre: str = ORDRE_PHRASE_PUIS_NOTE
    indices_des_modules: bool = False
    # S2 : les termes du lexique de type « nom » (marques…), les seuls qu'un indice
    # range au champ lu par le lexique ; un « mot du métier » (« ramoner ») jamais.
    noms_du_lexique: frozenset[str] = frozenset()
    # Lot D d'agent-leger-greffier : les noms de champs reconnus par type (« Field
    # recognition » de l'agent), pour lire les traces des modules (``fiche/traces.py``).
    motifs_des_types: dict = field(default_factory=dict)
    # Lot E d'agent-leger-greffier (P1) : les étiquettes des étapes, tous modes.
    etiquettes: bool = False
    # D4 (orchestrateur-trois-cerveaux) : « Déjà connu : nom, prénom. » avant la dernière parole de
    # l'appelant, tous modes. Éteint par défaut : aucun changement pour un agent qui ne le règle pas.
    deja_connu: bool = False
    # B5 : en « porte, note, phrase », la phrase qui redemande un champ que la note du tour
    # vient d'écrire est retenue, et le modèle reparle (une fois). Éteint : rien ne change.
    phrase_sans_redemande: bool = False
    # Lot E de greffier-conversation (C4, D6) : à l'arrivée dans une étape qui porte un
    # outil de transfert, entreprise ouverte (OUVERT), le code lance le transfert. Tous modes.
    transfert_garanti: bool = False
    # Lot 11 de correctifs-apres-banc-commun (F-3) : les participes qui disent « c'est fait », réglés à l'écran par
    # agent (``verite_formulations_d_action``) ; vide = la liste par défaut du code (``verite_des_actions``).
    formulations_d_action: tuple[str, ...] = ()
    # Le parcours lisible (greffier, portes dans la réponse), piloté par la case du schéma.
    parcours_lisible: bool = False
    # Lot 8 de builder-agent-vocal : les lignes « Sortie X : là-bas… » (``moteur_sorties_de_l_etape``), allumées par défaut.
    sorties_de_l_etape: bool = True

    @property
    def note_d_abord(self) -> bool:
        return self.mode == MODE_POST_SCRIPTUM and self.ordre == ORDRE_NOTE_PUIS_PHRASE

    @property
    def par_nom(self) -> dict[str, ChampFiche]:
        return {champ.nom: champ for champ in self.champs}

    @property
    def champs_notes(self) -> tuple[ChampFiche, ...]:
        """Les champs que le modèle, le greffier ou le balayage peuvent écrire : tous, sauf ceux
        que remplit un outil (fiabilite-orchestration, lot 1, G2)."""
        return tuple(c for c in self.champs if not c.rempli_par_outil)

    @classmethod
    def depuis(
        cls,
        run_configs: dict | None,
        *,
        is_realtime: bool = False,
        lexique: Any = None,
    ) -> ReglagesFiche | None:
        """Les réglages de l'appel, ou ``None`` : interrupteur éteint (le défaut),
        mode temps réel, ou aucun champ lisible. ``None`` = comportement d'avant."""
        run_configs = run_configs or {}
        if is_realtime or not run_configs.get(CLE_INTERRUPTEUR):
            return None
        champs = _champs_lisibles(run_configs)
        if champs is None:
            return None
        termes = _termes(lexique)
        if not termes:
            # Revue du 25/09 : sans lexique pour l'appel, un champ ``marque*``
            # dont le lecteur n'a pas été choisi garde le comportement d'avant
            # (contrôle de citation) ; sinon toute marque deviendrait non sûre.
            champs = [
                c.model_copy(update={"lecteur": "aucun"})
                if c.lecteur is None and c.lecteur_effectif == "lexique"
                else c
                for c in champs
            ]
        mode = _mode(run_configs)
        sans_greffier = mode == MODE_FIN_D_APPEL
        if sans_greffier:
            mode = MODE_GREFFIER
        ordre = _ordre_de_la_reponse(run_configs, mode)
        indices = run_configs.get(CLE_INDICES_DES_MODULES)
        return cls(
            champs=tuple(champs),
            termes_du_lexique=termes,
            mode=mode,
            sans_greffier=sans_greffier,
            motifs_des_types=_motifs_des_types(run_configs),
            # fiabilite-orchestration, lot 2 (F19) : une seule case « ce qui est connu et ce qui
            # est attendu » ; l'une ou l'autre clé allume les deux lignes.
            etiquettes=_connu_et_attendu(run_configs),
            deja_connu=_connu_et_attendu(run_configs),
            transfert_garanti=run_configs.get(CLE_TRANSFERT_GARANTI) is True,
            formulations_d_action=tuple(
                str(p).strip()
                for p in (run_configs.get(CLE_FORMULATIONS_D_ACTION) or ())
                if isinstance(p, str) and p.strip()
            ),
            parcours_lisible=(
                run_configs.get(CLE_SCHEMA_DU_PARCOURS) is True
                and mode == MODE_GREFFIER
                and _portes_dans_la_reponse(run_configs, mode)
            ),
            phrase_sans_redemande=(
                run_configs.get(CLE_PHRASE_SANS_REDEMANDE) is True
                and mode == MODE_POST_SCRIPTUM
                and ordre == ORDRE_NOTE_PUIS_PHRASE
            ),
            portes_dans_la_reponse=_portes_dans_la_reponse(run_configs, mode),
            sorties_de_l_etape=est_allumee(run_configs, CLE_SORTIES_DE_L_ETAPE),
            ordre=ordre,
            noms_du_lexique=frozenset(
                t.terme
                for t in getattr(lexique, "termes", None) or []
                if getattr(t, "type", "nom") == "nom"
            ),
            # Q2 bis, formulaire du lot 4 (Evan, 08/10) : sans la clé, allumés en
            # « porte, note, phrase », éteints dans l'ordre d'avant.
            # 🆕 modules-et-cerveaux (M1, lot 2) : en greffier aussi, la clé absente = éteints.
            indices_des_modules=(
                (
                    mode == MODE_POST_SCRIPTUM
                    and (
                        indices
                        if isinstance(indices, bool)
                        else ordre == ORDRE_NOTE_PUIS_PHRASE
                    )
                )
                or (mode == MODE_GREFFIER and indices is True)
            ),
        )


def _champs_lisibles(run_configs: dict) -> list[ChampFiche] | None:
    """Les champs de la fiche lus dans les réglages (un champ illisible est ignoré), ou ``None`` : fiche refusée ou aucun champ, l'outil n'est pas proposé."""
    champs: list[ChampFiche] = []
    for brut in run_configs.get(CLE_CHAMPS) or []:
        try:
            champs.append(ChampFiche.model_validate(brut))
        except Exception as erreur:  # noqa: BLE001 -- un champ illisible ne coûte pas l'appel
            logger.warning(f"[fiche] champ illisible ignoré : {brut!r} ({type(erreur).__name__})")
    try:
        verifier_champs(champs)
    except ValueError as erreur:
        logger.warning(f"[fiche] fiche refusée, outil non proposé : {type(erreur).__name__}")
        return None
    if not champs:
        logger.warning("[fiche] interrupteur allumé mais aucun champ : outil non proposé")
        return None
    return champs


def _ordre_de_la_reponse(run_configs: dict, mode: str) -> str:
    """Plan postscriptum-note-d-abord : l'ordre écrit à l'écran, en Postscript
    seulement. Sans la clé, hors Postscript ou injouable : l'ordre d'avant."""
    ordre = run_configs.get(CLE_ORDRE_DE_LA_REPONSE)
    if mode != MODE_POST_SCRIPTUM or ordre is None:
        return ORDRE_PHRASE_PUIS_NOTE
    if ordre not in ORDRES_JOUABLES:
        logger.warning(f"[fiche] ordre de la réponse injouable : {ordre!r}, l'ordre d'avant")
        return ORDRE_PHRASE_PUIS_NOTE
    return ordre


# Chantier greffier-conversation, lot A (D5 du 09/10, D2 du 13/10) : les modes où la porte
# se prend dans la réponse. L'outil n'en est pas : la fiche s'y écrit par un appel de fonction.
MODES_DES_PORTES_DANS_LA_REPONSE = (MODE_POST_SCRIPTUM, MODE_GREFFIER)


def _portes_dans_la_reponse(run_configs: dict, mode: str) -> bool:
    """Plan porte-parlee, D1 : allumée seulement par ``True``, en Postscript ou (lot A de
    greffier-conversation) en greffier. Sans la clé : éteinte. Écrite à la main en mode
    outil : éteinte, jamais un appel perdu (l'enregistrement le refuse, D1)."""
    if run_configs.get(CLE_PORTES_DANS_LA_REPONSE) is not True:
        return False
    if mode not in MODES_DES_PORTES_DANS_LA_REPONSE:
        logger.warning(
            f"[fiche] porte dans la réponse ignorée en mode {mode}"
        )
        return False
    return True


def estampiller_le_mode(
    runtime_configuration: dict, reglages: ReglagesFiche | None
) -> dict:
    """Plan mode-prise-de-notes : l'estampille du run dit le mode JOUÉ. Fiche
    éteinte (``None``) : aucun mode n'a été joué, rien n'est écrit.
    Plan porte-parlee : la porte dans la réponse n'est écrite que jouée, pour
    qu'un run d'un agent qui ne l'a pas garde son estampille à l'identique."""
    if reglages is not None:
        runtime_configuration[CLE_MODE] = MODE_FIN_D_APPEL if reglages.sans_greffier else reglages.mode
        if reglages.portes_dans_la_reponse:
            runtime_configuration[CLE_PORTES_DANS_LA_REPONSE] = True
        # Plan postscriptum-note-d-abord : l'ordre et les indices JOUÉS (Postscript).
        if reglages.mode == MODE_POST_SCRIPTUM:
            runtime_configuration[CLE_ORDRE_DE_LA_REPONSE] = reglages.ordre
            runtime_configuration[CLE_INDICES_DES_MODULES] = reglages.indices_des_modules
        # B5 : écrit seulement joué, comme la porte dans la réponse.
        if reglages.phrase_sans_redemande:
            runtime_configuration[CLE_PHRASE_SANS_REDEMANDE] = True
        # Lot E de greffier-conversation : de même.
        if reglages.transfert_garanti:
            runtime_configuration[CLE_TRANSFERT_GARANTI] = True
    return runtime_configuration


def _termes(lexique: Any) -> dict[str, str]:
    """Chaque écriture d'un terme du lexique (terme et variantes) -> le terme."""
    termes: dict[str, str] = {}
    try:
        for terme in getattr(lexique, "termes", None) or []:
            for forme in (terme.terme, *(terme.variantes or [])):
                if forme and (cle := normaliser_terme(forme)):
                    termes.setdefault(cle, terme.terme)
    except Exception as erreur:  # noqa: BLE001 -- le lexique ne coûte jamais l'appel
        logger.warning(f"[fiche] lexique illisible pour la fiche : {type(erreur).__name__}")
    return termes


# --- Le contrôle de citation (D5, précisé par D41) ---------------------------


def _mots(texte: str) -> list[str]:
    sans_accents = "".join(
        c
        for c in unicodedata.normalize("NFKD", str(texte))
        if not unicodedata.combining(c)
    )
    return re.findall(r"[a-z0-9]+", sans_accents.lower())


def _suites(mots: list[str]) -> list[str]:
    """Les mots courts consécutifs recollés : une épellation (« l e f e v r e »)
    ou des chiffres dits par paquets (« 06 12 34 56 78 », « 60 100 »)."""
    suites: list[str] = []
    courant: list[str] = []
    for mot in mots + [""]:
        if mot and (len(mot) <= 2 or mot.isdigit()):
            courant.append(mot)
            continue
        if len(courant) >= 2:
            suites.append("".join(courant))
        courant = []
    return suites


def _singulier(mot: str) -> str:
    """D8 : « places » vaut « place », « Merles » vaut « Merle » (des deux côtés)."""
    return mot[:-1] if len(mot) > 3 and mot[-1] in "sx" else mot


def est_cite(valeur: Any, paroles: Iterable[str]) -> bool:
    """Chaque mot de la valeur a-t-il été dit par l'appelant, à un moment de
    l'appel, tel que le modèle l'a lu ? Accents et casse ignorés (D41).

    D8 (chantier correctifs-modules, run 870) : la comparaison se fait aussi après
    normalisation, des deux côtés : pluriel ramené au singulier, nombres écrits en
    chiffres. « 2 place Victor Hugo » est dit dans « deux places Victor Hugo »."""
    texte = str(valeur)
    essais = [_mots(texte)]
    # Les nombres des deux façons : la personne dit « deux places », le module
    # des nombres ne le réécrit pas (« deux places » peut être un compte), le
    # modèle note « 2 place ».
    for forme in (
        _mots(_chiffres_comme_lus(texte)),
        _mots(re.sub(r"\d+", lambda m: f" {en_mots(m.group())} ", texte)),
    ):
        if forme not in essais:
            essais.append(forme)
    if not essais[0]:
        return False
    dits: set[str] = set()
    suites: list[str] = []
    for parole in paroles:
        # Plan postscriptum-note-d-abord (rejeu du 08/10, runs 1044, 1046) : la
        # transcription écrit « il y a 2 ans », le modèle note « il y a deux ans » :
        # les chiffres de la parole se lisent aussi en lettres (symétrie de D8).
        # Revue du 08/10 : nombres courts seulement (un numéro dicté n'ajoute pas
        # « cent », « mille »… aux mots dits).
        en_lettres = re.sub(
            r"(?<!\d)\d{1,4}(?!\d)", lambda m: f" {en_mots(m.group())} ", parole
        )
        for forme in dict.fromkeys((parole, _chiffres_comme_lus(parole), en_lettres)):
            mots = _mots(forme)
            dits.update(mots)
            dits.update(_singulier(m) for m in mots)
            suites.extend(_suites(mots))

    def dit(mot: str) -> bool:
        return (
            mot in dits
            or _singulier(mot) in dits
            or (len(mot) >= 2 and any(mot in suite for suite in suites))
        )

    return any(essai and all(dit(mot) for mot in essai) for essai in essais)


# D-C5 (chantier correctifs-banc-34, run 883) : à partir de ce nombre de mots, une
# valeur est une phrase, et une phrase se dit d'un tenant.
MOTS_D_UNE_PHRASE = 4


def est_dit_tel_quel(valeur: Any, paroles: Iterable[str]) -> bool:
    """Le contrôle « dit tel quel » d'un champ dicté sans module.

    D-C5 (formulaire d'Evan, 29/09) : une phrase (``MOTS_D_UNE_PHRASE`` mots ou plus)
    doit avoir tous ses mots dans UNE même réplique de l'appelant, dans n'importe
    quel ordre. Au run 883, « poêle », dit au tour 3, faisait accepter au tour 6 une
    phrase du tour 2 où il n'était pas. En dessous, la règle d'avant : chaque mot dit
    à un moment de l'appel (un nom, une référence dictés en plusieurs fois)."""
    paroles = list(paroles)
    # Revue du 29/09 : seuls les MOTS comptent (un jeton qui porte une lettre).
    # Un numéro ou une référence se dictent souvent en plusieurs répliques
    # (« c'est le 06 12 34 », « 56 78 ») : leurs chiffres gardent la règle d'avant.
    mots = [m for m in _mots(str(valeur)) if any(c.isalpha() for c in m)]
    if len(mots) < MOTS_D_UNE_PHRASE:
        return est_cite(valeur, paroles)
    return est_cite(valeur, paroles) and any(
        est_cite(" ".join(mots), [parole]) for parole in paroles
    )


# B3 (tri du 17/10, run 1442 et huit autres) : une adresse e-mail écrite ou dite en mots.
_COURRIEL_ECRIT = re.compile(r"\S+@\S+")


def paroles_sans_courriel(paroles: Iterable[str]) -> list[str]:
    """B3 : les paroles de l'appelant privées de ses adresses e-mail, écrites (« a@b.fr »)
    ou dites en mots (« paul point garnier arobase… »), lues par le module des adresses."""
    from api.services.epellation.lecture import lire as lire_les_lettres

    sans: list[str] = []
    for parole in paroles:
        texte = str(parole)
        try:
            for trouvee in sorted(
                (e for e in lire_les_lettres(texte) if e.courriel),
                key=lambda e: e.debut,
                reverse=True,
            ):
                texte = texte[: trouvee.debut] + " " + texte[trouvee.fin :]
        except Exception:  # noqa: BLE001 -- au doute, la parole reste telle quelle
            texte = str(parole)
        sans.append(_COURRIEL_ECRIT.sub(" ", texte))
    return sans


def est_deduit_d_un_courriel(valeur: Any, paroles: Iterable[str]) -> bool:
    """B3 : une valeur qui n'est « dite » que parce qu'un morceau d'une adresse e-mail
    la contient (le prénom ``paul`` tiré de « paul.garnier60 arobase… »). Un champ dicté ne
    se déduit jamais d'une autre information. Une valeur qui est elle-même une adresse n'est
    pas concernée."""
    if "@" in str(valeur):
        return False
    paroles = list(paroles)
    sans = paroles_sans_courriel(paroles)
    if sans == paroles:
        return False
    return est_dit_tel_quel(valeur, paroles) and not est_dit_tel_quel(valeur, sans)


# C13 (PB2) : les mots qui ne portent rien. Un déduit ancré sur « pour » ou
# « avec » ne serait ancré sur rien.
MOTS_VIDES = frozenset(
    {
        "alors",
        "apres",
        "assez",
        "aussi",
        "autre",
        "autres",
        "avant",
        "avec",
        "avez",
        "avoir",
        "bien",
        "cela",
        "celle",
        "celui",
        "cette",
        "ceux",
        "chez",
        "comme",
        "comment",
        "dans",
        "deja",
        "depuis",
        "donc",
        "elle",
        "elles",
        "encore",
        "entre",
        "etait",
        "etre",
        "fait",
        "leur",
        "leurs",
        "mais",
        "meme",
        "moins",
        "notre",
        "nous",
        "parce",
        "pour",
        "pourquoi",
        "quand",
        "quel",
        "quelle",
        "quelque",
        "sans",
        "sont",
        "sous",
        "tous",
        "tout",
        "toute",
        "toutes",
        "tres",
        "vers",
        "voila",
        "voici",
        "votre",
        "vous",
        "avait",
        "juste",
        "ouais",
        "merci",
        "bonjour",
    }
)


def _porteurs(texte: Any) -> set[str]:
    """Les mots porteurs d'un texte : 4 caractères ou plus, hors mots vides,
    accents et casse ignorés, pluriel ramené au singulier (« poêles » = « poêle »)."""
    porteurs = set()
    for mot in _mots(str(texte)):
        if len(mot) < 4 or mot in MOTS_VIDES:
            continue
        if len(mot) > 4 and mot[-1] in "sx":
            mot = mot[:-1]
        porteurs.add(mot)
    return porteurs


def est_ancre(valeur: Any, paroles: Iterable[str]) -> bool:
    """C13 (PB2, run 852) : un déduit contient-il au moins un mot porteur que
    l'appelant a dit ? « Maison » jamais dit n'est ancré sur rien."""
    dits: set[str] = set()
    for parole in paroles:
        dits |= _porteurs(parole)
    return bool(_porteurs(valeur) & dits)


def valeur_de_la_liste(valeur: Any, valeurs: Iterable[str]) -> str | None:
    """PB3 : la valeur déclarée que ``valeur`` désigne (casse, accents et
    ponctuation ignorés), sous sa forme déclarée ; ``None`` hors de la liste."""
    mots = _mots(str(valeur))
    return next((v for v in valeurs if mots and _mots(v) == mots), None)


@lru_cache(maxsize=1024)
def _chiffres_comme_lus(texte: str) -> str:
    """C7 (PB10, run 847) : ``texte`` avec ses nombres écrits comme le module des
    nombres les écrit dans ce que le modèle lit. La personne dit « il y a trois
    ans », le modèle lit « il y a 3 ans »... et note « il y a trois ans » : le
    contrôle de citation cherchait « trois » dans « 3 ans ». Jamais d'exception."""
    try:
        return reecrire(texte, lire_nombres(texte))
    except Exception as erreur:  # noqa: BLE001 -- un contrôle ne coûte jamais l'appel
        logger.warning(f"[fiche] nombres de la date non convertis : {type(erreur).__name__}")
        return texte


# Lot A (chantier fiabilite-fiche-et-renvoi, 01/10, run 925) : les notes que les modules
# collent au message de la personne, chacune ouverte par la marque de son module.
_NOTES_DES_MODULES = re.compile(
    r"\s*(?:"
    + "|".join(
        re.escape(marque)
        for marque in (MARQUE_LEXIQUE, MARQUE_EPELLATION, MARQUE_COMMUNES, MARQUE_NOMBRES, MARQUE_VOIES)
    )
    + r")[^\]]*\]"
)


def paroles_sans_notes(paroles: Iterable[str], fiche: dict) -> list[str]:
    """Lot A (run 925) : ce que la personne a dit, pour le contrôle « dit tel quel ».

    Les notes des modules ne sont pas des paroles : au 925, « devis » avait fait
    PROPOSER Deville par le lexique, la note portait « Deville », et le contrôle
    l'a lue comme dite. Une reconnaissance SÛRE du lexique, elle, est une parole :
    la même parole est ajoutée avec l'écriture officielle (« édile kamine » ->
    « Edilkamin »). Une proposition « à confirmer » ne compte jamais."""
    nettes = [_NOTES_DES_MODULES.sub("", str(parole)) for parole in paroles]
    # Relecture du 01/10 : la note d'épellation portait la reconstitution (« M comme
    # Marcel », « double L ») ; retirée, ce qu'elle écrit reste une parole.
    nettes += [
        str(trace["epele"]) for trace in _entrees(fiche, TRACE_EPELLATIONS) if trace.get("epele")
    ]
    for trace in _entrees(fiche, TRACE_LEXIQUE):
        if trace.get("statut") != "sure" or not trace.get("entendu") or not trace.get("terme"):
            continue
        entendu = re.compile(re.escape(str(trace["entendu"])), re.IGNORECASE)
        nettes += [entendu.sub(str(trace["terme"]), p) for p in nettes if entendu.search(p)]
    return nettes


def paroles_de_l_appelant(messages: Iterable[dict]) -> list[str]:
    """Ce que l'appelant a dit, tel que le modèle l'a lu (après la réécriture
    des modules, jamais la transcription brute : D24)."""
    paroles: list[str] = []
    for message in messages:
        if not isinstance(message, dict) or message.get("role") != "user":
            continue
        if est_la_note_de_passation(message):
            continue  # D1 : la note du code, jamais une parole de l'appelant
        contenu = message.get("content")
        if isinstance(contenu, str):
            paroles.append(contenu)
        elif isinstance(contenu, list):
            paroles.extend(
                partie.get("text", "")
                for partie in contenu
                if isinstance(partie, dict) and partie.get("type") == "text"
            )
    return paroles


def derniere_question(messages: Iterable[dict]) -> str | None:
    """C2 (run 893) : la dernière réplique de l'agent AVANT la dernière réplique de
    l'appelant, c'est-à-dire la question à laquelle il vient de répondre."""
    question: str | None = None
    vue: str | None = None
    for message in messages:
        if not isinstance(message, dict):
            continue
        contenu = message.get("content")
        if isinstance(contenu, list):
            contenu = " ".join(
                partie.get("text", "")
                for partie in contenu
                if isinstance(partie, dict) and partie.get("type") == "text"
            )
        if not isinstance(contenu, str):
            continue
        if message.get("role") == "assistant" and contenu.strip():
            vue = contenu
        elif message.get("role") == "user":
            question = vue
    return question


# --- Ce que les modules ont déjà trouvé (D23, D42) ---------------------------
#
# ⛔ L'outil ne ré-analyse rien : il reprend les traces que les modules ont
# écrites sur les phrases entières de l'appelant (« Chantilly, 60560 » tranché
# par le code postal, même si le modèle ne note que « Chantilly »).


@dataclass(frozen=True)
class Lecture:
    valeur: Any
    sure: bool
    suite: str | None = None  # "a_confirmer" | "ambigu"
    options: tuple[str, ...] = ()
    code_insee: str | None = None
    # PB5 : une trace du module correspond-elle à la valeur ? Sans trace, la
    # valeur n'est écrite que si ses mots ont été dits.
    trouvee: bool = True
    # PB13 : les codes postaux de la commune retenue.
    codes_postaux: tuple[str, ...] = ()


def _memes_mots(a: Any, b: Any) -> bool:
    mots = _mots(str(a or ""))
    return bool(mots) and mots == _mots(str(b or ""))


def _entrees(fiche: dict, cle: str) -> list[dict]:
    """Les traces d'un module, la plus récente d'abord."""
    return [t for t in reversed(fiche.get(cle) or []) if isinstance(t, dict)]


def _du_dernier_tour(fiche: dict, cle: str) -> list[dict]:
    """C2 : les traces SÛRES que le module a laissées sur le dernier message lu
    de l'appelant, la plus récente d'abord. Sans marque de tour (fiche éteinte
    à la lecture, ou traces d'avant le patch), aucune."""
    tour = fiche.get(CLE_TOUR)
    if not tour:
        return []
    return [
        t
        for t in _entrees(fiche, cle)
        if t.get("tour") == tour and t.get("statut") == "sure"
    ]


def _suite(options: tuple[str, ...]) -> str:
    return "ambigu" if len(options) > 1 else "a_confirmer"


def lire_epellation(valeur: Any, fiche: dict) -> str | None:
    """Le mot épelé que le code a lu, si la valeur est cette épellation."""
    compacte = "".join(_mots(str(valeur)))
    for trace in _entrees(fiche, TRACE_EPELLATIONS):
        epele = trace.get("epele")
        if not epele:
            continue
        if compacte and compacte in (
            "".join(_mots(trace.get("entendu") or "")),
            "".join(_mots(epele)),
        ):
            return epele
    return None


def _option_commune(proposition: dict) -> str:
    nom, dep = proposition.get("nom") or "", proposition.get("departement")
    return f"{nom} ({dep})" if dep else nom


def _commune_sure(retenue: dict) -> Lecture:
    return Lecture(
        retenue["nom"],
        True,
        code_insee=retenue.get("code_insee"),
        codes_postaux=tuple(retenue.get("codes_postaux") or ()),
    )


def _designe(valeur: Any, trace: dict) -> bool:
    """La valeur est-elle ce que la trace a entendu, ou une commune qu'elle nomme ?"""
    retenue = trace.get("commune_retenue") or {}
    noms = [
        retenue.get("nom"),
        *(p.get("nom") for p in trace.get("propositions") or [] if isinstance(p, dict)),
    ]
    return _memes_mots(valeur, trace.get("entendu")) or any(
        _memes_mots(valeur, nom) for nom in noms
    )


# Revue du 25/09 (PB4 resserré) : une trace sûre du dernier tour que la valeur
# ne désigne pas ne s'impose que si la valeur lui RESSEMBLE au son. Seuil mesuré
# sur les paires du banc : « Sans-Lisle »/« sans lice » 92, « Bouvet »/« Bovet »
# 86 passent ; « Beauvais »/Grandrû (« granulés ») 0, « Bovais-Nord »/Hanvec
# (« avec ») 20, « Liancourt »/Senlis 31 ne passent pas. Relevé par la seconde
# revue : deux vraies voisines, Chambly/Chantilly 80 et « de la gare »/« de la
# mare » 83 ; le seuil passe à 85, sous la plus basse des vraies paires (86).
SEUIL_PROCHE = 85


def _cle(texte: Any) -> str:
    return cle_sonore(normaliser(str(texte or "")))


def est_proche(valeur: Any, *noms: Any) -> bool:
    """La valeur ressemble-t-elle au son à l'un de ces noms (ce que le module a
    entendu, ce qu'il a retenu) ?"""
    cle = _cle(valeur)
    return bool(cle) and any(
        (autre := _cle(nom)) and fuzz.ratio(cle, autre) >= SEUIL_PROCHE for nom in noms
    )


def _communes_distinctes(traces: Iterable[dict]) -> dict[str, dict]:
    distinctes: dict[str, dict] = {}
    for trace in traces:
        retenue = trace["commune_retenue"]
        distinctes.setdefault(retenue.get("code_insee") or retenue["nom"], retenue)
    return distinctes


def _est_une_commune(valeur: Any) -> bool:
    """La valeur est-elle exactement le nom d'une commune de la liste (chargée) ?"""
    base = base_si_chargee()
    return base is not None and normaliser(str(valeur or "")) in base.par_nom


def lire_commune(valeur: Any, fiche: dict, paroles: Iterable[str] = ()) -> Lecture:
    """La commune que les modules ont trouvée pour cette valeur.

    C2 (PB4, run 845) : le module avait Senlis SÛRE sur « sans lice », le modèle
    a noté « Sans-Lisle », et les mots différaient : la trace était ignorée et
    une commune qui n'existe pas écrite. Désormais une trace sûre du DERNIER tour
    de l'appelant l'emporte sur ce que le modèle écrit ; plusieurs sûres et
    différentes : « ambigu ». Une trace sûre du tour que la valeur désigne passe
    d'abord (run 838 : « granulés » donnait aussi Grandrû, sûre, au même tour
    que Clermont).

    Revue du 25/09 : la trace ne s'impose que si la valeur lui ressemble au son
    (``est_proche``). Sinon elle est seulement proposée : le module a entendu
    autre chose que ce que le modèle écrit, la personne tranche. Une valeur qui
    est elle-même une commune de la liste ne se voit jamais imposer une voisine
    (Chantilly notée, Chambly entendue), et une valeur DITE par la personne
    n'est pas remplacée par une proposition sans rapport.
    """
    sures = [
        t
        for t in _du_dernier_tour(fiche, TRACE_COMMUNES)
        if (t.get("commune_retenue") or {}).get("nom")
    ]
    designee = next((t for t in sures if _designe(valeur, t)), None)
    if designee is not None:
        return _commune_sure(designee["commune_retenue"])
    # Une commune déjà tranchée SÛRE plus tôt, que la valeur désigne : le modèle
    # la renote. Run 842 : « Avec un y » donnait Hanvec (Finistère), sûre, au
    # tour d'après Beauvais ; renoter « Beauvais » à ce tour-là n'écrit pas Hanvec.
    # Revue du 25/09 : seulement si c'est la trace la PLUS RÉCENTE que la valeur
    # désigne ; une trace plus récente, même hésitante, garde le dernier mot.
    anterieure = next(
        (t for t in _entrees(fiche, TRACE_COMMUNES) if _designe(valeur, t)), None
    )
    if (
        anterieure is not None
        and anterieure.get("statut") == "sure"
        and (anterieure.get("commune_retenue") or {}).get("nom")
    ):
        return _commune_sure(anterieure["commune_retenue"])
    proches = _communes_distinctes(
        t
        for t in sures
        if not _est_une_commune(valeur)
        and est_proche(valeur, t.get("entendu"), t["commune_retenue"]["nom"])
    )
    if len(proches) == 1:
        return _commune_sure(next(iter(proches.values())))
    if proches:
        options = tuple(_option_commune(r) for r in proches.values())
        return Lecture(valeur, False, "ambigu", options, trouvee=False)
    for trace in _entrees(fiche, TRACE_COMMUNES):
        if not _designe(valeur, trace):
            continue
        retenue = trace.get("commune_retenue") or {}
        propositions = [
            p for p in trace.get("propositions") or [] if isinstance(p, dict)
        ]
        if trace.get("statut") == "sure" and retenue.get("nom"):
            return _commune_sure(retenue)
        # D4 ② (chantier correctifs-modules) : un nom de commune écrit exactement,
        # sans signe de lieu, est une recommandation ; noté, il est retenu sans question.
        if trace.get("force") == "nom":
            exacte = [p for p in propositions if _memes_mots(valeur, p.get("nom"))]
            if len(exacte) == 1:
                return _commune_sure(exacte[0])
        options = tuple(_option_commune(p) for p in propositions)
        choisie = next(
            (p for p in propositions if _memes_mots(valeur, p.get("nom"))), None
        )
        return Lecture(
            choisie["nom"] if choisie else valeur, False, _suite(options), options
        )
    # PB5 (remplace D37) : aucune trace du module pour cette valeur. Dite, elle
    # est écrite à confirmer ; sinon les communes sûres du dernier tour, qui ne
    # lui ressemblent pas, sont proposées.
    if est_cite(valeur, paroles):
        return Lecture(valeur, False, "a_confirmer", trouvee=False)
    options = tuple(_option_commune(r) for r in _communes_distinctes(sures).values())
    return Lecture(valeur, False, _suite(options), options, trouvee=False)


def lire_lexique(
    valeur: Any, fiche: dict, termes: dict[str, str], paroles: Iterable[str] = ()
) -> Lecture:
    """C10 (PB12, run 849) : « Palazzetti » transcrit « paradis éthique », noté
    « Paradis Éthique »... et écrit SÛR : une marque n'avait aucun lecteur.

    Sûre si le lexique l'a reconnue sûre (son terme officiel est écrit), ou si
    elle est exactement un terme du lexique ; sinon à confirmer. Un terme que le
    lexique a seulement PROPOSÉ (run 840 : « éthique à main » → Edilkamin ?) reste
    à confirmer même écrit tel quel.
    """
    for trace in _entrees(fiche, TRACE_LEXIQUE):
        terme = trace.get("terme")
        if not terme or not (
            _memes_mots(valeur, trace.get("entendu")) or _memes_mots(valeur, terme)
        ):
            continue
        if trace.get("statut") == "sure":
            return Lecture(terme, True)
        # D3 (chantier correctifs-modules, 28/09) : le lexique a recommandé ce
        # terme ; noté, il est retenu sans question. Seules deux marques
        # possibles font poser UNE question (runs 875, 881 : « Victa », « dite
        # camain » faisaient reconfirmer une marque juste).
        possibles = _termes_possibles(trace)
        if len(possibles) > 1:
            return Lecture(valeur, False, "ambigu", tuple(possibles))
        return Lecture(terme, True)
    officiel = termes.get(normaliser_terme(str(valeur)))
    if officiel:
        # Revue du 25/09 (PB12 resserré) : un terme du lexique n'est sûr que si
        # la personne l'a dit ; jamais dit (« Jotul » sorti du modèle), refusé.
        if _terme_dit(officiel, termes, paroles):
            return Lecture(officiel, True)
        return Lecture(officiel, False, "a_confirmer", trouvee=False)
    return Lecture(valeur, False, "a_confirmer", trouvee=False)


def _termes_possibles(trace: dict) -> list[str]:
    """Le terme retenu par le lexique et, s'il en propose un second assez proche
    pour être aussi probable, celui-là (même règle que la note du lexique)."""
    possibles = [trace["terme"]]
    for proposition in (trace.get("propositions") or [])[1:2]:
        if (
            isinstance(proposition, dict)
            and (proposition.get("score") or 0) >= SEUIL_A_CONFIRMER
            and proposition.get("terme")
            and proposition["terme"] not in possibles
        ):
            possibles.append(proposition["terme"])
    return possibles


def _terme_dit(officiel: str, termes: dict[str, str], paroles: Iterable[str]) -> bool:
    """Le terme a-t-il été dit sous l'une de ses écritures (terme ou variantes,
    comparées comme le lexique les compare) ? « Jotul » dit, « Jøtul » noté."""
    ecritures = [cle for cle, terme in termes.items() if terme == officiel]
    for parole in paroles:
        dite = f" {normaliser_terme(str(parole))} "
        if any(f" {ecriture} " in dite for ecriture in ecritures):
            return True
    return False


def _dernier_code_postal_lu(fiche: dict) -> str | None:
    """Le DERNIER code postal à cinq chiffres que le module des nombres a lu dans l'appel."""
    return next(
        (
            t.get("retenu") or t.get("ecrit")
            for t in _entrees(fiche, TRACE_NOMBRES)
            if t.get("type") == "code_postal"
            and re.fullmatch(r"\d{5}", str(t.get("retenu") or t.get("ecrit") or ""))
        ),
        None,
    )


def commune_recoupee_au_code_postal(
    valeur: Any, fiche: dict, reglages: ReglagesFiche, champ: str
) -> dict | None:
    """Chantier greffier-conversation, lot F (C6, runs 1121 et 1122) : le greffier écrit la
    commune telle qu'il l'a comprise (« Abreteuil »), que le module des communes n'a pas
    retenue ; la personne a aussi dit son code postal (60120). Parmi les communes de ce
    code, une SEULE ressemble au son à la valeur (Breteuil) : c'est elle, sûre. Aucune ou
    plusieurs : ``None``, rien ne change (le code postal propose ses communes, C3).

    Le code postal : le champ de code postal qui va avec la commune s'il est rempli,
    sinon le dernier code postal lu par le module des nombres. ⛔ Ne lève jamais."""
    try:
        base = base_si_chargee()
        if base is None or _est_vide(valeur):
            return None
        paire = _commune_et_code_postal(reglages, champ)
        code = str(fiche.get(paire[1]) or "").strip() if paire else ""
        if not re.fullmatch(r"\d{5}", code):
            code = _dernier_code_postal_lu(fiche) or ""
        if not code:
            return None
        proches = [
            c for c in base.communes_du_code_postal(code) if est_proche(valeur, c.nom)
        ]
        if len(proches) != 1:
            return None
        commune = proches[0]
        logger.info(
            f"[fiche] commune {valeur!r} recoupée au code postal {code} : {commune.nom}"
        )
        return {
            "nom": commune.nom,
            "code_insee": commune.insee,
            "codes_postaux": list(commune.cps),
        }
    except Exception as erreur:  # noqa: BLE001 -- une lecture ne coûte jamais l'appel
        logger.warning(f"[fiche] recoupement de la commune impossible : {type(erreur).__name__}")
        return None


def communes_du_code_postal_lu(fiche: dict, maximum: int = 3) -> tuple[str, ...]:
    """C3 (PB6, run 845) : les communes du DERNIER code postal que le module des
    nombres a lu dans l'appel, les plus peuplées d'abord. Au 845, « soixante
    trois cents » donnait Senlis, Chamant, Avilly : aucune n'a été proposée."""
    code = _dernier_code_postal_lu(fiche)
    if code is None:
        return ()
    base = base_si_chargee()
    if base is not None:
        return tuple(
            f"{c.nom} ({base.nom_departement(c.dep)})"
            for c in base.communes_du_code_postal(code)[:maximum]
        )
    # Sans la liste chargée : ce que le module a proposé pour ce code.
    for trace in _entrees(fiche, TRACE_COMMUNES):
        propositions = [
            p
            for p in trace.get("propositions") or []
            if isinstance(p, dict) and code in (p.get("codes_postaux") or [])
        ]
        if trace.get("code_postal_entendu") and propositions:
            return tuple(_option_commune(p) for p in propositions[:maximum])
    return ()


_MOT = re.compile(r"[^\W_]+")
_NUMERO = {"bis", "ter", "quater"}

# PB7 : les types de voie que la personne peut dire pour départager des voies
# de même nom (proposition d'Evan, 25/09), accents et casse ôtés.
TYPES_DE_VOIE = (
    "rue",
    "avenue",
    "boulevard",
    "place",
    "cite",
    "chemin",
    "impasse",
    "allee",
    "route",
    "voie",
    "quai",
    "square",
    "residence",
    "sentier",
    "passage",
    "cours",
    "faubourg",
    "hameau",
    "lotissement",
    "promenade",
    "rond point",
    "sente",
    "venelle",
    "villa",
)
_MOTS_DE_TYPE = frozenset(m for t in TYPES_DE_VOIE for m in t.split())


def _forme(mot: str) -> str:
    """C5 (PB8, runs 850, 852) : un type au pluriel vaut le singulier. La liaison
    s'entend (« quatre rues Carnau », « huit rues de Paris ») et la transcription
    l'écrit : « 4 rues Rue Carnot » sortait de la fiche."""
    mot = "".join(_mots(mot))
    if mot[-1:] in ("s", "x") and mot[:-1] in _MOTS_DE_TYPE:
        return mot[:-1]
    return mot


def _trouver(valeur: str, phrase: str) -> tuple[int, int] | None:
    """La portée (début, fin) des mots de ``phrase`` dans ``valeur``, accents
    et casse ignorés. Le numéro en tête de ``phrase`` est essayé avec et sans."""
    mots = list(_MOT.finditer(valeur))
    formes = [_forme(m.group()) for m in mots]
    cible = [_forme(m) for m in _mots(phrase)]
    essais = [cible]
    sans_numero = cible
    while sans_numero and (sans_numero[0].isdigit() or sans_numero[0] in _NUMERO):
        sans_numero = sans_numero[1:]
    if sans_numero != cible:
        essais.append(sans_numero)
    for essai in essais:
        n = len(essai)
        for i in range(len(formes) - n + 1) if n else ():
            if formes[i : i + n] == essai:
                return mots[i].start(), mots[i + n - 1].end()
    return None


def _avec_le_type_de_voie(
    valeur: str, portee: tuple[int, int], nom_officiel: str
) -> tuple[int, int]:
    """Le module note la rue entendue SANS son type (« danton ») : la portée
    s'étend aux mots qui la précèdent quand ils ouvrent le nom officiel
    (« rue » de « Rue Danton »), sinon on écrirait « 6 rue Rue Danton ».

    Chantier correctifs-apres-banc-v4, 6.1 (question n° 380) : la portée
    s'étend aussi sur le type de voie DIT et les petits mots de liaison qui
    précèdent le nom reconnu, même quand ils diffèrent du nom officiel. Avant,
    seul le début exact du nom officiel était cherché : « 12 rue Foch » contre
    « Avenue Foch » laissait la portée sur « Foch » et la fiche écrivait
    « 12 rue Avenue Foch ». Le lexique est celui du module des rues
    (``est_type``, ``ARTICLES``), jamais une liste de plus.

    On remonte mot à mot depuis la portée : un mot qui est celui du nom
    officiel attendu à cette place est pris ; un type de voie ou un mot de
    liaison est pris (il est remplacé par l'écriture officielle) ; tout autre
    mot arrête (numéro, « bis », « au », un mot d'une autre phrase). ⛔ Un
    numéro n'est pris que s'il est le mot attendu du nom officiel (« Rue du
    8 Mai 1945 ») : « 8 rue du 8 Mai » garde son numéro de maison."""
    officiel = [_forme(m) for m in _mots(nom_officiel)]
    avant = list(_MOT.finditer(valeur[: portee[0]]))
    portes = [_forme(m) for m in _mots(valeur[portee[0] : portee[1]])]
    # Les mots du nom officiel qui précèdent la partie reconnue : ceux devant
    # son alignement s'il est trouvé, sinon ceux devant ses derniers mots
    # (une partie déformée par la transcription, « joress » pour « Jaurès »).
    attendus = officiel[: max(0, len(officiel) - len(portes))]
    for rang in range(len(officiel) - len(portes), -1, -1):
        if portes and officiel[rang : rang + len(portes)] == portes:
            attendus = officiel[:rang]
            break
    debut = portee[0]
    for mot in reversed(avant):
        forme = _forme(mot.group())
        if attendus and forme == attendus[-1]:
            attendus.pop()
        elif not forme.isdigit() and (est_type_de_voie(forme) or forme in ARTICLES_DE_VOIE):
            if attendus and (
                est_type_de_voie(attendus[-1]) or attendus[-1] in ARTICLES_DE_VOIE
            ):
                attendus.pop()
        else:
            break
        debut = mot.start()
    return debut, portee[1]


def _remplacer(valeur: str, portee: tuple[int, int], par: str) -> str:
    return f"{valeur[: portee[0]]}{par}{valeur[portee[1] :]}"


def _type_et_nom(voie: str) -> tuple[str | None, tuple[str, ...]]:
    """« 11 rue Louis Blanc » -> ("rue", ("louis", "blanc")) : le type de voie
    en tête (numéro ôté, pluriel ramené), et le reste du nom."""
    mots = [_forme(m) for m in _mots(voie)]
    while mots and (mots[0].isdigit() or mots[0] in _NUMERO):
        mots.pop(0)
    for type_voie in sorted(TYPES_DE_VOIE, key=lambda t: -len(t.split())):
        tete = type_voie.split()
        if mots[: len(tete)] == tete:
            return type_voie, tuple(mots[len(tete) :])
    return None, tuple(mots)


def _meme_son(fenetre: list[str], cible: list[str]) -> bool:
    """Les mots se valent écrits, ou au son quand il tient en trois lettres ou
    plus (« places », « plasse » = place)."""
    if fenetre == cible:
        return True
    son = cle_sonore(" ".join(cible))
    return len(son) >= 3 and cle_sonore(" ".join(fenetre)) == son


# Seconde revue : en réponse à une question, « Impasse. », « c'est une rue »
# tranchent, « je serai sur place » non. La différence est grammaticale : un type
# pris dans une tournure suit une PRÉPOSITION (« sur place », « en route », « de
# passage », « au cours »). Liste fermée de la grammaire, comme ``MOTS_VIDES``.
_PREPOSITIONS = frozenset(
    {
        "a",
        "au",
        "aux",
        "sur",
        "en",
        "de",
        "d",
        "du",
        "des",
        "par",
        "pour",
        "dans",
        "vers",
        "chez",
        "sans",
        "avec",
        "sous",
        "entre",
    }
)


def type_entendu(
    type_voie: str,
    textes: Iterable[str],
    devant: Iterable[tuple[str, ...]] = (),
    *,
    reponse: bool = False,
) -> bool:
    """C4 (PB7, proposition d'Evan) : ce type de voie figure-t-il dans ces
    textes, par comparaison PHONÉTIQUE (« places », « plasse » = place) ?

    ⚠️ Un type dont le son tient en deux lettres ou moins (rue, quai, allée) ne
    se compare qu'écrit : « que » sonne comme quai, « aller » comme allée.

    Revue du 25/09 (PB7 resserré) : avec ``devant`` (les noms de la voie), le
    type ne compte que dit JUSTE DEVANT l'un d'eux. « Sur place, au 11 Louis
    Blanc » ne dit pas « place Louis Blanc » : c'est la position qui fait le
    type, pour tous les types, sans liste de mots à surveiller. En ``reponse``
    à une question, le type compte aussi seul (« Impasse. », « c'est une rue »),
    jamais pris dans une tournure après une préposition (« sur place »)."""
    cible = type_voie.split()
    noms = [list(nom) for nom in devant if nom]
    for texte in textes:
        mots = [_forme(m) for m in _mots(texte)]
        for i in range(len(mots) - len(cible) + 1):
            if not _meme_son(mots[i : i + len(cible)], cible):
                continue
            fin = i + len(cible)
            if not noms and not reponse:
                return True
            if any(_meme_son(mots[fin : fin + len(nom)], nom) for nom in noms):
                return True
            if reponse and (i == 0 or mots[i - 1] not in _PREPOSITIONS):
                return True
    return False


def choisir_par_le_type(
    valeur: str,
    options: Iterable[str],
    textes: Iterable[str],
    *,
    reponse: bool = False,
) -> str | None:
    """C4 (PB7, runs 841, 847, 852) : parmi des voies qui ne diffèrent que par
    leur type (Rue / Impasse / Cité Louis Blanc), celle dont la personne a dit le
    type ; ``None`` si aucun ou plusieurs de ces types ont été dits.

    Des options qui diffèrent aussi par le nom (Rue de Paris, Route de Paris,
    Place du Parvis) : seules comptent celles qui portent le nom de la valeur.

    ``textes`` sont les paroles de la personne, jamais la valeur du modèle. Le
    type doit y être dit juste devant le nom de la voie ; en ``reponse`` à une
    question, aussi seul : « Impasse. », « c'est une rue » tranchent alors."""
    textes = list(textes)
    groupes: dict[tuple[str, ...], list[tuple[str, str | None]]] = {}
    for option in options:
        type_voie, nom = _type_et_nom(option)
        groupes.setdefault(nom, []).append((option, type_voie))
    nom_note = _type_et_nom(valeur)[1]
    if len(groupes) == 1:
        nom, groupe = next(iter(groupes.items()))
    else:
        nom, groupe = nom_note, groupes.get(nom_note, [])
    if len(groupe) < 2:
        return None
    dits = [
        (option, type_voie)
        for option, type_voie in groupe
        if type_voie
        and type_entendu(type_voie, textes, (nom, nom_note), reponse=reponse)
    ]
    if len({type_voie for _, type_voie in dits}) != 1:
        return None
    return dits[0][0]


def _avec_un_type_dit(valeur: str, portee: tuple[int, int]) -> tuple[int, int]:
    """La portée étendue au type de voie qui la précède, quel qu'il soit : « 5
    rue Jeanne Achète », la personne ayant dit « place », devient « 5 Place
    Jeanne Hachette » et non « 5 rue Place Jeanne Hachette »."""
    avant = list(_MOT.finditer(valeur[: portee[0]]))
    for n in (2, 1):
        mots = avant[-n:] if len(avant) >= n else []
        if mots and " ".join(_forme(m.group()) for m in mots) in TYPES_DE_VOIE:
            return mots[0].start(), portee[1]
    return portee


def _meme_voie(ancienne: str, nouvelle: str, fiche: dict) -> bool:
    """Les deux valeurs désignent-elles la même voie ? Même nom (le type et le
    numéro mis à part), ou la nouvelle est une voie que le module a proposée
    pour ce que l'ancienne a entendu (« 5 places Jeanne Achète » puis « Place
    Jeanne Hachette »)."""
    type_a, nom_a = _type_et_nom(ancienne)
    type_n, nom_n = _type_et_nom(nouvelle)
    if nom_a and nom_a == nom_n and (type_a == type_n or None in (type_a, type_n)):
        return True
    for trace in _entrees(fiche, TRACE_VOIES):
        noms = [
            trace.get("voie_retenue"),
            *(
                p.get("nom")
                for p in trace.get("propositions") or []
                if isinstance(p, dict)
            ),
        ]
        noms = [n for n in noms if n]
        if any(_type_et_nom(n) == (type_n, nom_n) for n in noms) and (
            _trouver(ancienne, trace.get("entendu") or "") is not None
            or any(_trouver(ancienne, n) is not None for n in noms)
        ):
            return True
    return False


def garder_le_numero(nouvelle: Any, ancienne: Any, fiche: dict) -> Any:
    """C6 (PB9, run 847) : une voie notée SANS numéro, alors que le champ tient
    déjà la même voie AVEC un numéro, garde ce numéro. Au 847, le modèle a
    renvoyé « Place Jeanne Hachette » seule : le 5 dit par la personne a disparu."""
    if _est_vide(ancienne) or _numero(str(nouvelle)):
        return nouvelle
    numero = _numero(str(ancienne))
    if numero and _meme_voie(str(ancienne), str(nouvelle), fiche):
        return f"{numero} {nouvelle}"
    return nouvelle


def _tour_du_dernier_ambigu(fiche: dict, champ: str | None) -> int | None:
    """Le tour où ce champ a été renvoyé « ambigu », si c'est la dernière
    réponse de l'outil pour ce champ (sinon la personne ne répond plus à ça)."""
    for entree in reversed(fiche.get(CLE_JOURNAL) or []):
        if entree.get("champ") == champ:
            if entree.get("suite") != "ambigu":
                return None
            return entree.get("tour") or fiche.get(CLE_TOUR) or 0
    return None


def _numero(valeur: str) -> str:
    """Le numéro en tête d'une adresse (« 7 », « 12 bis »), ou ""."""
    mots = _MOT.findall(valeur)
    numero = []
    for mot in mots:
        if (mot.isdigit() and not numero) or (numero and mot.lower() in _NUMERO):
            numero.append(mot)
        else:
            break
    return " ".join(numero)


def _avec_le_numero(valeur: str, voie: str) -> str:
    numero = _numero(valeur)
    return f"{numero} {voie}" if numero else voie


def _voie_designee(texte: str, trace: dict) -> bool:
    """La valeur désigne-t-elle cette trace (ce qu'elle a entendu, ou une voie
    qu'elle nomme) ?"""
    noms = [
        trace.get("voie_retenue"),
        *(p.get("nom") for p in trace.get("propositions") or [] if isinstance(p, dict)),
    ]
    return _trouver(texte, trace.get("entendu") or "") is not None or any(
        n and _trouver(texte, n) is not None for n in noms
    )


def _option_du_type_dit(
    texte: str,
    propositions: tuple[str, ...],
    fiche: dict,
    paroles: Iterable[str],
    champ: str | None,
) -> str | None:
    """C4 (PB7) : l'option que le type de voie dit par la personne désigne,
    écrite SÛRE.

    En réponse à un « ambigu » (runs 841, 847 : la confirmation ne pouvait
    jamais être enregistrée), le type compte dans ce que la personne a dit
    APRÈS l'ambigu, seul ou devant le nom de la voie, jamais après une
    préposition (« sur place »). Sinon, il doit être dit juste devant le nom
    de la voie dans son dernier message. Revue du 25/09 : jamais le type écrit
    par le modèle dans sa valeur.
    """
    paroles = list(paroles)
    # La voie déjà écrite SÛRE dans ce champ, que la valeur renomme : le type a
    # été tranché par la personne à ce moment-là (run 847 : « Place Jeanne
    # Hachette » renotée seule après « 5 places Jeanne achète »).
    if champ and (fiche.get(CLE_ETAT, {}).get(champ) or {}).get("sure"):
        deja = _type_et_nom(str(fiche.get(champ) or ""))
        tranchee = next((p for p in propositions if _type_et_nom(p) == deja), None)
        if tranchee is not None and _type_et_nom(texte) == deja:
            return tranchee
        if deja[1] and _type_et_nom(texte)[1] == deja[1]:
            # Seconde revue : la personne corrige le type d'une voie déjà sûre
            # (« non, c'est une impasse ») ; son dernier message est une réponse.
            corrigee = choisir_par_le_type(
                texte, propositions, paroles[-1:], reponse=True
            )
            if corrigee is not None:
                return corrigee
    tour_ambigu = _tour_du_dernier_ambigu(fiche, champ)
    if tour_ambigu is None:
        return choisir_par_le_type(texte, propositions, paroles[-1:])
    depuis = int(fiche.get(CLE_TOUR) or 0) - int(tour_ambigu)
    reponse = paroles[-depuis:] if depuis > 0 else []
    renvoyee = next(
        (p for p in propositions if _type_et_nom(p) == _type_et_nom(texte)), None
    )
    if renvoyee is not None:
        type_voie = _type_et_nom(renvoyee)[0]
        dit = type_voie and type_entendu(
            type_voie,
            reponse,
            (_type_et_nom(renvoyee)[1],),
            reponse=True,
        )
        return renvoyee if dit else None
    return choisir_par_le_type(texte, propositions, reponse, reponse=True)


def lire_rue(
    valeur: Any, fiche: dict, paroles: Iterable[str] = (), champ: str | None = None
) -> Lecture:
    """La voie que le module a trouvée pour cette valeur.

    C2 (PB4, run 845) : une voie SÛRE trouvée sur le dernier tour de l'appelant
    est écrite, avec le numéro que le modèle a noté, quoi qu'il ait écrit de la
    voie (« 7 rue de Maud » → « 7 Rue de Meaux »). Revue du 25/09 : seulement
    si la voie notée lui ressemble au son (``est_proche``), sinon proposée.
    """
    texte = str(valeur)
    sures = [t for t in _du_dernier_tour(fiche, TRACE_VOIES) if t.get("voie_retenue")]
    # Une voie sûre du dernier tour que la valeur désigne, sinon une voie sûre
    # plus ancienne qu'elle désigne (le modèle la renote), sinon PB4.
    # Revue du 25/09 : une voie sûre plus ancienne ne compte que si c'est la
    # trace la PLUS RÉCENTE que la valeur désigne (sinon « 12 route de Paris »,
    # corrigé après « Rue de Paris » sûre, ressortait « 12 route Rue de Paris »).
    anterieure = next(
        (t for t in _entrees(fiche, TRACE_VOIES) if _voie_designee(texte, t)), None
    )
    anterieures = (
        [anterieure]
        if anterieure is not None
        and anterieure.get("statut") == "sure"
        and anterieure.get("voie_retenue")
        else []
    )
    for trace in [*sures, *anterieures]:
        portee = _trouver(texte, trace.get("entendu") or "") or _trouver(
            texte, trace["voie_retenue"]
        )
        if portee is not None:
            portee = _avec_le_type_de_voie(texte, portee, trace["voie_retenue"])
            return Lecture(_remplacer(texte, portee, trace["voie_retenue"]), True)
    # Revue du 25/09 : PB4 seulement si la voie notée ressemble au son à ce que
    # le module a entendu ou retenu (numéro et type de voie ôtés des deux côtés).
    nom_note = " ".join(_type_et_nom(texte)[1])
    voies = list(
        dict.fromkeys(
            t["voie_retenue"]
            for t in sures
            if est_proche(
                nom_note,
                " ".join(_type_et_nom(t.get("entendu") or "")[1]),
                " ".join(_type_et_nom(t["voie_retenue"])[1]),
            )
        )
    )
    if len(voies) == 1:
        return Lecture(_avec_le_numero(texte, voies[0]), True)
    if voies:
        return Lecture(texte, False, "ambigu", tuple(voies), trouvee=False)
    for trace in _entrees(fiche, TRACE_VOIES):
        retenue = trace.get("voie_retenue")
        propositions = tuple(
            p.get("nom")
            for p in trace.get("propositions") or []
            if isinstance(p, dict) and p.get("nom")
        )
        portee = _trouver(texte, trace.get("entendu") or "")
        choisie = None
        if portee is None:
            for nom in (retenue, *propositions):
                if nom and (portee := _trouver(texte, nom)) is not None:
                    choisie = nom
                    break
        if portee is None:
            continue
        if trace.get("statut") == "sure" and retenue:
            portee = _avec_le_type_de_voie(texte, portee, retenue)
            return Lecture(_remplacer(texte, portee, retenue), True)
        option = _option_du_type_dit(texte, propositions, fiche, paroles, champ)
        if option is not None:
            portee = _avec_un_type_dit(
                texte, _avec_le_type_de_voie(texte, portee, option)
            )
            return Lecture(_remplacer(texte, portee, option), True)
        nouvelle = _remplacer(texte, portee, choisie) if choisie else texte
        return Lecture(nouvelle, False, _suite(propositions), propositions)
    # PB5 (remplace D37) : aucune trace du module pour cette valeur. Dite, elle
    # est écrite à confirmer ; sinon les voies sûres du dernier tour, qui ne lui
    # ressemblent pas, sont proposées.
    if est_cite(texte, paroles):
        return Lecture(texte, False, "a_confirmer", trouvee=False)
    options = tuple(dict.fromkeys(t["voie_retenue"] for t in sures))
    return Lecture(texte, False, _suite(options), options, trouvee=False)


# --- Chantier correctifs-modules : confirmation, épellation, cumul -----------

# D6 : ce qu'une personne dit pour confirmer, en tête de sa réponse. Des mots de
# la langue, jamais d'un métier.
_OUI = (
    "oui",
    "ouais",
    "exactement",
    "exact",
    "voila",
    "tout a fait",
    "absolument",
    "effectivement",
    "bien sur",
    "c est ca",
    "c est bien ca",
    "c est exact",
    "c est bien",
)
# Ce qui fait d'un « oui » le début d'une correction (« oui mais c'est… »,
# « oui, en fait c'est… », « oui pardon, non… »).
_CORRECTION = frozenset({"non", "pas", "mais", "pardon", "plutot"})


def est_un_oui(parole: str) -> bool:
    """La personne confirme-t-elle ce qu'on vient de lui demander ?"""
    mots = _mots(parole)
    if not mots or _CORRECTION & set(mots) or "en fait" in " ".join(mots):
        return False
    debut = " ".join(mots[:4])
    return any(debut == oui or debut.startswith(oui + " ") for oui in _OUI)


def _sans_complement(texte: Any) -> str:
    """« Pont-Sainte-Maxence (Oise) » -> « Pont-Sainte-Maxence »."""
    return re.sub(r"\s*\([^)]*\)\s*$", "", str(texte or "")).strip()


def _meme_valeur(a: Any, b: Any) -> bool:
    """Mêmes mots (casse, accents, ponctuation), complément ôté, singulier."""
    mots_a = [_singulier(m) for m in _mots(_sans_complement(a))]
    return bool(mots_a) and mots_a == [
        _singulier(m) for m in _mots(_sans_complement(b))
    ]


def _deja_confirmee(fiche: dict, definition: ChampFiche, valeur: Any) -> Any:
    """D8 : la valeur SÛRE du champ, si la nouvelle la redit ; sinon ``None``."""
    if definition.cumulatif:
        return None
    etat = (fiche.get(CLE_ETAT) or {}).get(definition.nom) or {}
    ancienne = fiche.get(definition.nom)
    if etat.get("sure") and not _est_vide(ancienne) and _meme_valeur(valeur, ancienne):
        return ancienne
    return None


def _derniere_note(fiche: dict, champ: str) -> dict | None:
    return next(
        (e for e in reversed(fiche.get(CLE_JOURNAL) or []) if e.get("champ") == champ),
        None,
    )


def _proposition_de_commune(fiche: dict, option: Any) -> dict | None:
    """La commune retenue ou proposée que cette option désigne (nom, et département
    quand l'option le porte) : par le module des communes, ou par le code postal lu."""
    nom = _sans_complement(option)
    complement = re.search(r"\(([^)]*)\)\s*$", str(option))
    for trace in _entrees(fiche, TRACE_COMMUNES):
        for p in [trace.get("commune_retenue") or {}, *(trace.get("propositions") or [])]:
            if not isinstance(p, dict) or not _memes_mots(p.get("nom"), nom):
                continue
            if complement and not _memes_mots(p.get("departement"), complement.group(1)):
                continue
            return p
    # C1 (run 1019) : les communes d'un code postal sont proposées par la fiche
    # elle-même et n'entrent dans aucune trace du module des communes : celles du code
    # lu (C3), celles du code dit quand il contredit la commune (C2). Elles se
    # retrouvent dans la liste officielle, parmi les communes de CES codes seulement.
    base = base_si_chargee()
    if base is None:
        return None
    codes = [_dernier_code_postal_lu(fiche)] + [
        e.get("code_postal")
        for e in fiche.get(CLE_JOURNAL) or []
        if e.get("raison") == RAISON_COMMUNE_ETRANGERE
    ]
    for code in dict.fromkeys(c for c in codes if c):
        for commune in base.communes_du_code_postal(code):
            departement = base.nom_departement(commune.dep)
            if not _memes_mots(commune.nom, nom):
                continue
            if complement and not _memes_mots(departement, complement.group(1)):
                continue
            return {
                "nom": commune.nom,
                "code_insee": commune.insee,
                "departement": departement,
                "codes_postaux": list(commune.cps),
            }
    return None


def _confirmee_par_un_oui(
    fiche: dict,
    definition: ChampFiche,
    valeur: Any,
    paroles: list[str],
    question: str | None = None,
) -> tuple[Any, Lecture | None] | None:
    """D6 (runs 869, 871, 873, 879, 881) : la valeur à écrire SÛRE, et sa lecture,
    quand le champ était à faire confirmer au tour précédent, que la personne
    vient de dire oui, et que le modèle renvoie cette valeur ou l'une des options
    proposées (avec ou sans son complément : « Pont-Sainte-Maxence (Oise) »).
    Sinon ``None`` : le chemin ordinaire décide.

    C2 (chantier correctifs-banc-34, run 893) : « au tour précédent » ne suffit pas
    quand une autre question s'intercale (la commune, puis le récapitulatif de
    l'adresse). Un oui compte aussi quand la question à laquelle il répond REDIT
    cette valeur : l'agent vient de la faire confirmer."""
    tour = fiche.get(CLE_TOUR)
    precedente = _derniere_note(fiche, definition.nom)
    if (
        not tour
        or not paroles
        or precedente is None
        or not precedente.get("suite")
        or not est_un_oui(paroles[-1])
    ):
        return None
    if precedente.get("tour") != tour - 1 and not (
        question and est_cite(valeur, [question])
    ):
        return None
    ancienne = fiche.get(definition.nom)
    etat = (fiche.get(CLE_ETAT) or {}).get(definition.nom) or {}
    tenue = ancienne if not _est_vide(ancienne) and not etat.get("sure") else None
    option = next(
        (o for o in precedente.get("options") or [] if _meme_valeur(valeur, o)), None
    )
    lecteur = definition.lecteur_effectif
    if option is not None:
        choisie = _sans_complement(option)
        if lecteur == "rue":
            return _avec_le_numero(str(tenue or valeur), choisie), None
        if lecteur == "commune":
            proposition = _proposition_de_commune(fiche, option)
            if proposition is None:
                return None
            return proposition["nom"], _commune_sure(proposition)
        return choisie, None
    for candidate in (tenue, precedente.get("valeur")):
        if _est_vide(candidate) or not _meme_valeur(valeur, candidate):
            continue
        if lecteur == "commune":
            # La liste des communes est complète : on ne confirme qu'une commune.
            proposition = _proposition_de_commune(fiche, candidate)
            if proposition is not None:
                return proposition["nom"], _commune_sure(proposition)
            if not _est_une_commune(candidate):
                return None
        # L'écriture tenue (officielle, accentuée) si seuls la casse et les
        # accents diffèrent ; sinon celle du modèle, normalisée (run 863 :
        # « 3 rues des Merles » transcrit, « 3 rue des Merles » renvoyé).
        return (candidate if _mots(str(candidate)) == _mots(str(valeur)) else valeur), None
    return None


# Chantier correctifs-modules (runs 863, 879) : au-dessus de ce score, les lettres
# que le module a lues au tour et la valeur du modèle désignent le même nom.
# « delacres »/« delattre » et « fortefaure »/« faure » passent ; deux noms sans
# rapport (« lambert »/« mcz ») non.
SEUIL_EPELLATION = 60


def epellation_du_tour(
    valeur: Any, fiche: dict, paroles: Iterable[str] = ()
) -> str | None:
    """Le mot que le module a lu épelé au DERNIER tour de l'appelant, si la valeur
    écrite par le modèle en est une autre lecture. Une valeur qui porte des
    chiffres (une référence) n'est jamais remplacée.

    Revue du 28/09 : ni une valeur de plusieurs mots (« Jean Martin » perdait son
    prénom), ni quand le mot épelé a été DIT en entier par la personne : il
    confirme alors ce mot-là (« Martine Martin, M A R T I N » écrivait le prénom
    MARTIN). Les cas réels ne le disent pas : « Delacres » épelé DELATTRE (863),
    « fort f a u r e » (879)."""
    mots = _mots(str(valeur))
    compacte = "".join(mots)
    tour = fiche.get(CLE_TOUR)
    if not tour or len(mots) != 1 or not compacte.isalpha():
        return None
    meilleur, score_max = None, 0.0
    for trace in _entrees(fiche, TRACE_EPELLATIONS):
        epele = trace.get("epele")
        if trace.get("tour") != tour or not epele:
            continue
        score = fuzz.ratio(compacte, "".join(_mots(epele)))
        if score >= SEUIL_EPELLATION and score > score_max:
            meilleur, score_max = epele, score
    # Dit en entier, comme un mot, et non lettre par lettre (``est_cite`` recolle
    # les lettres : « f a u r e » y compte pour « faure »).
    if meilleur and _mots(meilleur) != mots and any(
        "".join(_mots(meilleur)) in _mots(str(parole)) for parole in paroles
    ):
        return None
    return meilleur


# courriel-ecriture (run 1143, 14/10) : le lecteur lit une adresse dictée lettre à
# lettre (« r o u deux s e a u soixante… »), le greffier en écrit une autre lecture
# (« rou2seau60… »), sûre. L'adresse lue prime :
# - seulement la DERNIÈRE adresse lue (relecture n° 1 : jamais une plus ancienne) ;
# - sur le message où elle a été dite (même tour, ou ce message est le dernier que
#   le modèle a lu : une passe du greffier peut finir après le tour suivant), pour
#   toute écriture qui lui ressemble ;
# - ensuite, seulement contre une écriture déjà remplacée (le greffier relit tout
#   l'appel et la répète). Une autre écriture, plus tard, est une correction de la
#   personne : le chemin ordinaire décide (« non, c'est 61 » n'est jamais écrasé).
SEUIL_COURRIEL = 80
CLE_REMPLACEES = "remplacees"


def courriel_lu(
    valeur: Any,
    fiche: dict,
    reglages: ReglagesFiche,
    definition: ChampFiche,
    paroles: Sequence[str] = (),
) -> Lecture | None:
    """L'adresse mail que le lecteur a lue, si le champ est un champ courriel
    (``variables_courriel``) et que la valeur en est une autre écriture. Sûre
    seulement sans doute du lecteur ni domaine proche d'un connu ; sinon à faire
    confirmer (Evan, 13/10 : la lettre douteuse se fait confirmer). Retient dans
    la trace l'écriture remplacée, pour la reconnaître aux passes suivantes."""
    from api.services.fiche.controle import correspond

    motifs = tuple((reglages.motifs_des_types or {}).get("courriel") or ())
    texte = str(valeur).strip().lower()
    if "@" not in texte or not correspond(definition.nom, motifs):
        return None
    traces = [t for t in _entrees(fiche, TRACE_EPELLATIONS) if t.get("courriel") and t.get("epele")]
    if not traces:
        return None
    trace = traces[0]
    # Relecture n° 2 : deux champs courriel. Une adresse lue plus tôt (ou une écriture
    # qu'elle a remplacée) reste elle-même : la dernière lue ne la remplace jamais.
    if any(
        texte == str(t["epele"]).lower() or texte in (t.get(CLE_REMPLACEES) or [])
        for t in traces[1:]
    ):
        return None
    lue = str(trace["epele"])
    remplacees = trace.get(CLE_REMPLACEES) or []
    if texte != lue.lower() and texte not in remplacees:
        dite = "".join(_mots(str(trace.get("entendu") or "")))
        au_message = trace.get("tour") == fiche.get(CLE_TOUR) or (
            bool(dite) and bool(paroles) and dite in "".join(_mots(str(paroles[-1])))
        )
        if not au_message or fuzz.ratio(texte, lue.lower()) < SEUIL_COURRIEL:
            return None
        trace[CLE_REMPLACEES] = [*remplacees, texte]
    sure = not trace.get("doutes") and not trace.get("domaine_proche")
    return Lecture(lue, sure, None if sure else "a_confirmer")


def cumuler(ancienne: Any, nouvelle: Any) -> Any:
    """D7 : ce que tient un champ cumulatif après une note. La note qui reprend tout l'ancien texte le remplace ; celle qui y est déjà ne change rien ; sinon elle s'ajoute.
    C1-c (point 17 de Pierre) : « reprend » et « déjà » se jugent élément par élément, mots entiers (``note.deja_dit``, la seule comparaison des textes libres) :
    « lait » puis « lait de soja aussi » gardent les deux ; dans le doute on garde les deux."""
    from api.services.commande.note import deja_dit

    if _est_vide(ancienne):
        return nouvelle
    if deja_dit(ancienne, nouvelle):
        return nouvelle
    if deja_dit(nouvelle, ancienne):
        return ancienne
    return f"{ancienne} ; {nouvelle}"


# --- [.mark] Lot 7 (A8, K9) : un champ cumulatif à liste fermée est une LISTE de valeurs --------

SEPARATEUR_DE_LISTE = " ; "
# K4 (n° 353, 355) : ce que le greffier écrit quand la personne refuse de donner une information.
VALEUR_DE_REFUS = "refusé"


def est_une_liste_cumulative(definition: "ChampFiche | None") -> bool:
    """Un champ cumulatif dont les valeurs viennent d'une liste fermée (le motif d'un appel
    qui peut en avoir plusieurs). Les autres champs cumulatifs gardent le texte concaténé d'avant."""
    return bool(definition is not None and definition.cumulatif and definition.valeurs)


def valeurs_d_une_liste(valeur: Any) -> list[str]:
    """Les valeurs d'un champ-liste, d'où qu'elles viennent : une liste, ou un texte dont les
    valeurs sont séparées par « ; »."""
    if isinstance(valeur, (list, tuple)):
        morceaux = [str(v) for v in valeur]
    else:
        morceaux = str(valeur if valeur is not None else "").split(";")
    return [m.strip() for m in morceaux if m and m.strip()]


def cumuler_la_liste(ancienne: Any, nouvelle: Any, valeurs: Iterable[str]) -> str:
    """Ce que tient un champ-liste après une note : les valeurs déjà notées, puis les nouvelles,
    chacune contrôlée contre la liste (écrite sous sa forme déclarée), un doublon ignoré,
    séparées par « ; ». Une valeur hors liste est écartée ; rien de valable : chaîne vide."""
    valeurs = tuple(valeurs)
    gardees: list[str] = []
    for brute in [*valeurs_d_une_liste(ancienne), *valeurs_d_une_liste(nouvelle)]:
        valeur = valeur_de_la_liste(brute, valeurs)
        if valeur is not None and valeur not in gardees:
            gardees.append(valeur)
    return SEPARATEUR_DE_LISTE.join(gardees)


def _est_un_refus(valeur: Any, definition: "ChampFiche") -> bool:
    """K4, révisé le 21/10 (décision d'Evan, correctifs-apres-banc-v4) : « refusé » écrit par le
    greffier pour un refus de la personne, sur tout champ texte non cumulatif, liste fermée et nombre
    de chiffres compris ; un champ qui ne se passe jamais d'une valeur se déclare « obligatoire sans
    exception » (la garde de l'étape le garde alors manquant). Jamais une valeur inventée."""
    return (
        definition.type == "string"
        and not definition.cumulatif
        and isinstance(valeur, str)
        and valeur.strip().casefold() == VALEUR_DE_REFUS
    )


# --- Le point d'écriture unique (D35) ----------------------------------------


@dataclass(frozen=True)
class Verdict:
    champ: str
    statut: str  # "ecrit" | "refuse" | "ignore"
    raison: str | None = None
    valeur: Any = None
    suite: str | None = None  # "a_confirmer" | "ambigu" : faire confirmer
    options: tuple[str, ...] = ()


def _est_vide(valeur: Any) -> bool:
    return valeur is None or (isinstance(valeur, str) and not valeur.strip())


def lire_numero_a_plusieurs_lectures(valeur: Any, fiche: dict) -> Lecture | None:
    """C2 (chantier fiabilite-fiche-et-renvoi, run 965) : un numéro dont les mots « … cinquante quatre vingt cinq… » : les mots se lisent 50 85 ou 54 25. Le
    module des nombres rend les deux ; la valeur notée est alors à confirmer, la
    lecture du modèle d'abord, puis l'autre (D9). Jamais sûre, donc jamais « déjà
    confirmée » quand la personne redit les mêmes mots après un « non ».

    Seulement sur le DERNIER message lu de la personne, et quand la valeur est une
    des lectures ; sinon None (rien ne change)."""
    tour = fiche.get(CLE_TOUR)
    chiffres = re.sub(r"\D", "", str(valeur))
    for trace in _entrees(fiche, TRACE_NOMBRES):
        if trace.get("type") != "telephone" or (tour and trace.get("tour") not in (None, tour)):
            continue
        lectures = [str(l) for l in trace.get("lectures") or []]
        if len(lectures) > 1 and chiffres in lectures:
            options = tuple([chiffres, *(l for l in lectures if l != chiffres)])
            return Lecture(chiffres, False, "ambigu", options)
        return None
    return None


def corrige_par_paires(definition: ChampFiche, ancienne: Any, valeur: Any, paroles: list[str]) -> bool:
    """Lot C (chantier fiabilite-fiche-et-renvoi, run 937) : la personne corrige une ou
    plusieurs paires d'un numéro déjà noté (« c'est pas quarante-sept, c'est
    soixante-quatorze »), n'importe où dans le numéro. Le numéro complet du modèle
    n'est pas « dit tel quel » : seule une partie l'a été.

    Acceptée pour un champ à nombre de chiffres fixe qui a déjà une valeur, quand la
    nouvelle a autant de chiffres et que CHAQUE paire qui change a été dite dans la
    dernière réplique de la personne ; les autres paires sont celles déjà notées.
    Un numéro redit en entier passe par le contrôle d'avant (D2). ``paroles`` : la
    dernière réplique SANS les notes des modules (relecture du 01/10 : une note qui
    porte « 2025 » ne doit pas fournir une paire « dite »).

    ⚠️ Limite connue : un nombre à deux chiffres sans rapport dit dans la même
    réplique (« au 12 rue… ») suffit si le modèle l'écrit dans le numéro."""
    if not definition.chiffres or _est_vide(ancienne) or not paroles:
        return False
    avant = re.sub(r"\D", "", str(ancienne))
    apres = re.sub(r"\D", "", str(valeur))
    if len(avant) != definition.chiffres or len(apres) != definition.chiffres or avant == apres:
        return False
    dites: set[str] = set()
    for mot in _mots(_chiffres_comme_lus(paroles[-1])):
        if mot.isdigit():
            dites.add(mot)
            if len(mot) > 2 and len(mot) % 2 == 0:
                dites.update(mot[i : i + 2] for i in range(0, len(mot), 2))
    changees = [
        apres[i : i + 2] for i in range(0, len(apres), 2) if apres[i : i + 2] != avant[i : i + 2]
    ]
    return all(paire in dites for paire in changees)


def _nombre_de_chiffres(valeur: Any) -> int:
    """C1 : les chiffres de la valeur, espaces, points et signes ignorés."""
    return sum(1 for c in str(valeur) if c.isdigit())


CHIFFRES_D_UN_NUMERO_NATIONAL = 10


def numero_en_forme_nationale(valeur: str, chiffres: int) -> str:
    """F-11 : la forme nationale d'un numéro à ``chiffres`` chiffres (zéro de tête) quand il arrive avec
    l'indicatif (« +33 6 12… », « 0033 6… », « 33 6… » : un chiffre de trop après le retrait de l'indicatif)
    ou sans son zéro de tête (un chiffre de moins, premier chiffre non nul). Seulement un champ à dix chiffres
    (la numérotation nationale à zéro de tête) : un code postal à quatre chiffres ne reçoit jamais de zéro.
    Toute autre valeur : inchangée."""
    try:
        if chiffres != CHIFFRES_D_UN_NUMERO_NATIONAL:
            return valeur
        brut = re.sub(r"\D", "", valeur)
        if not brut:
            return valeur
        if brut.startswith("0033") and len(brut) == chiffres + 3:
            return "0" + brut[4:]
        if brut.startswith("33") and len(brut) == chiffres + 1 and brut[2] != "0":
            return "0" + brut[2:]
        if len(brut) == chiffres - 1 and brut[0] != "0":
            return "0" + brut
        return valeur
    except Exception:  # noqa: BLE001
        return valeur


def chiffres_dits(valeur: Any, paroles: Iterable[str]) -> bool:
    """K10 : les chiffres de ``valeur`` se suivent-ils dans ce que la personne a dit ?

    Les chiffres de ses paroles (écrits tels quels ou lus par le module des nombres) sont mis bout à
    bout, d'une réplique à l'autre (un numéro se dicte souvent en plusieurs fois) ; ceux de la valeur
    doivent y former une suite. Le zéro de tête peut manquer (« 6 12 34… ») et « plus trente-trois »
    vaut le zéro. ⛔ Ne lève jamais : au moindre doute, ``True`` (le contrôle ne coûte jamais un
    numéro juste)."""
    try:
        voulus = re.sub(r"\D", "", str(valeur))
        if not voulus:
            return True
        flux = ""
        for parole in paroles:
            flux += "".join(re.findall(r"\d+", _chiffres_comme_lus(str(parole))))
        formes = {voulus}
        if voulus.startswith("0"):
            formes.update((voulus[1:], "33" + voulus[1:]))
        return any(forme and forme in flux for forme in formes)
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[fiche] chiffres dits non comparés : {type(erreur).__name__}")
        return True


# [.mark] fiabilite-orchestration, lot 6 (R8, R9, G1 à G3 ; runs 1466 et 1468).
# Un champ qui a un lecteur (courriel, numéro, commune, rue, lexique) ne reçoit jamais ce que son
# lecteur ne sait pas lire : le « non » répondu à « avez-vous une adresse mail ? » était écrit
# dans `email`, marqué sûr, et la bonne adresse arrivait ensuite refusée (D6).
_COURRIEL_VALIDE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s.]+$")
_REPONSES_FERMEES = frozenset({"oui", "non", "ouais", "nan", "ok", "d accord"})
# Les sources qui écrivent après coup, sans que la personne ait dicté la valeur pour ce champ.
SOURCES_APRES_COUP = ("balayage", MODE_GREFFIER, MODE_POST_SCRIPTUM)


def est_un_champ_courriel(reglages: ReglagesFiche, definition: ChampFiche | None) -> bool:
    """Le champ est-il un champ courriel (``variables_courriel`` de l'agent) ? ⛔ Ne lève jamais."""
    try:
        from api.services.fiche.controle import correspond

        motifs = tuple((reglages.motifs_des_types or {}).get("courriel") or ())
        return definition is not None and correspond(definition.nom, motifs)
    except Exception:  # noqa: BLE001 -- un contrôle ne coûte jamais l'appel
        return False


def illisible_pour_son_champ(
    reglages: ReglagesFiche, definition: ChampFiche, valeur: Any
) -> str | None:
    """Pourquoi ``valeur`` n'est pas lisible par le lecteur de ce champ, ou ``None``.

    - un champ courriel ne reçoit qu'une adresse (un « oui », un « non » n'en est pas une) ;
    - un champ lu par un module de commune, de rue ou de lexique, ou à nombre de chiffres, ne
      reçoit jamais la réponse « oui » ou « non » à une question fermée.
    « refusé » (le refus de la personne, K4) reste permis."""
    if _est_vide(valeur) or not isinstance(valeur, str):
        return None
    if valeur.strip().casefold() == VALEUR_DE_REFUS:
        return None
    if est_un_champ_courriel(reglages, definition):
        return None if _COURRIEL_VALIDE.match(valeur.strip()) else "pas_un_courriel"
    if (
        definition.lecteur_effectif in ("commune", "rue", "lexique")
        or definition.chiffres
    ) and " ".join(_mots(valeur)) in _REPONSES_FERMEES:
        return "reponse_a_une_question_fermee"
    return None


def est_tire_d_un_champ_courriel(
    reglages: ReglagesFiche,
    fiche: dict,
    champ: str,
    valeur: Any,
    paroles: Iterable[str],
) -> bool:
    """R9 : la valeur n'est qu'un morceau de l'adresse mail déjà écrite dans la fiche (le nom
    ``Flamand`` tiré de ``flamand.pierre5@…``) et n'a pas été dite en dehors de l'adresse."""
    compact = "".join(c for c in str(valeur).casefold() if c.isalnum())
    if len(compact) < 3 or "@" in str(valeur):
        return False
    for autre in reglages.champs:
        if autre.nom == champ or not est_un_champ_courriel(reglages, autre):
            continue
        ecrit = str(fiche.get(autre.nom) or "")
        local = "".join(c for c in ecrit.casefold() if c.isalnum())
        if "@" in ecrit and compact in local:
            sans = paroles_sans_courriel(paroles_sans_notes(list(paroles), fiche))
            return not est_dit_tel_quel(valeur, sans)
    return False


# --- V3 et K6c : les lettres épelées d'un nom ---------------------------------------------------------
# V3 (run 1515, Pierre a raccroché) : « Marc Henry » transcrit « Henri » ; le prénom recopiait le nom,
# l'épellation H-E-N-R-Y n'y changeait rien et la garde redemandait le nom à chaque essai. À la question
# d'un champ de nom, les lettres épelées remplissent CE champ ; un autre champ de nom qui recopiait ces
# mots est corrigé. Le champ interrogé se reconnaît aux mots de son propre nom (``nom``, ``prenom``…)
# dans la dernière question de l'agent : aucun mot de métier.


def _mots_du_nom_du_champ(nom: str) -> set[str]:
    return {m for m in _mots(nom.replace("_", " ")) if len(m) >= 3}


def champ_de_nom_interroge(
    reglages: ReglagesFiche, question: str | None
) -> ChampFiche | None:
    """Le seul champ de nom dont le nom figure dans la dernière question de l'agent, sinon ``None``."""
    if not question:
        return None
    mots = set(_mots(question))
    trouves = [
        c
        for c in reglages.champs
        if est_un_champ_de_nom(c) and _mots_du_nom_du_champ(c.nom) & mots
    ]
    return trouves[0] if len(trouves) == 1 else None


def epellation_sure_du_tour(fiche: dict) -> str | None:
    """Le mot (un seul) que le module a lu épelé au dernier tour de l'appelant, sûr, hors adresse mail."""
    tour = fiche.get(CLE_TOUR)
    if not tour:
        return None
    for trace in _entrees(fiche, TRACE_EPELLATIONS):
        epele = trace.get("epele")
        if (
            epele
            and trace.get("tour") == tour
            and not trace.get("courriel")
            and not trace.get("doutes")
            and len(_mots(str(epele))) == 1
        ):
            return str(epele)
    return None


def _ressemble_a_l_epele(valeur: Any, epele: str) -> bool:
    compacte = "".join(_mots(str(valeur)))
    return bool(compacte) and fuzz.ratio(compacte, "".join(_mots(epele))) >= SEUIL_EPELLATION


def champ_ou_aller_l_epele(
    reglages: ReglagesFiche,
    fiche: dict,
    definition: ChampFiche,
    valeur: Any,
    question: str | None,
) -> tuple[str, ChampFiche] | None:
    """V3 : ``(epele, champ interrogé)`` quand ``valeur``, destinée à ``definition`` (un champ de nom),
    est une lecture du mot épelé à ce tour alors que la question portait sur un AUTRE champ de nom.
    ``None`` : rien à rediriger."""
    if not est_un_champ_de_nom(definition) or _est_vide(valeur):
        return None
    interroge = champ_de_nom_interroge(reglages, question)
    if interroge is None or interroge.nom == definition.nom:
        return None
    epele = epellation_sure_du_tour(fiche)
    if epele is None or not _ressemble_a_l_epele(valeur, epele):
        return None
    return epele, interroge


def forme_accentuee_dite(epele: str, paroles: Iterable[str]) -> str | None:
    """K6c (run 1496, « Lefevre » pour Lefèvre) : le nom épelé sans type d'accent a les mêmes lettres
    qu'une forme ACCENTUÉE dite dans l'appel : celle-ci, avec la casse de l'épellation. Sinon ``None``."""
    sans = "".join(_mots(epele))
    if not sans.isalpha():
        return None
    for parole in paroles:
        for mot in re.findall(r"[^\W\d_]+", str(parole)):
            if mot.isascii():
                continue
            if "".join(_mots(mot)) != sans:
                continue
            if epele.isupper():
                return mot.upper()
            return mot[:1].upper() + mot[1:].lower() if epele[:1].isupper() else mot.lower()
    return None


def ecrire_dans_la_fiche(
    fiche: dict,
    reglages: ReglagesFiche,
    champ: str,
    valeur: Any,
    *,
    sure: bool = True,
    source: str = "outil",
    paroles: Iterable[str] = (),
    seulement_si_vide: bool = False,
    jour: datetime | None = None,
    question: str | None = None,
) -> Verdict:
    """Écrit un champ dans la fiche de l'appel, ou dit pourquoi non.

    Chaque champ est traité seul. Chaque écriture et chaque refus sont
    consignés, avec leur raison, dans le journal de la fiche et les logs.

    Contrôle « a-t-il été dit ? » en deux régimes (D24) : un champ lu par un
    module (commune, rue) doit correspondre à ce que le module a trouvé, sinon il
    est écrit NON SÛR et à faire confirmer (D37) ; un champ sans module doit
    figurer dans ce que l'appelant a dit (D41). Une épellation lue par le code
    est écrite telle qu'épelée, pour tout champ dicté. Un champ de date (D46)
    reçoit la date calculée à partir des mots dits, qui sont gardés à côté.
    """
    definition = reglages.par_nom.get(champ)
    if isinstance(valeur, str):
        valeur = valeur.strip()
    paroles = list(paroles)
    if (
        definition is not None
        and source != SOURCE_ACTION
        and (cible := champ_ou_aller_l_epele(reglages, fiche, definition, valeur, question)) is not None
    ):
        # V3 : les lettres épelées à la question d'un champ de nom vont dans CE champ ; l'autre champ
        # de nom qui recopiait les mêmes mots est corrigé (vidé : la passe suivante le réécrit).
        epele, interroge = cible
        if not _est_vide(fiche.get(champ)) and _ressemble_a_l_epele(fiche[champ], epele):
            fiche.pop(champ, None)
            (fiche.get(CLE_ETAT) or {}).pop(champ, None)
            (fiche.get("extracted_variables") or {}).pop(champ, None)
        ecrire_dans_la_fiche(
            fiche,
            reglages,
            interroge.nom,
            epele,
            sure=sure,
            source=source,
            paroles=paroles,
            seulement_si_vide=seulement_si_vide,
            jour=jour,
            question=question,
        )
        raison = f"epele_pour_{interroge.nom}"
        fiche.setdefault(CLE_JOURNAL, []).append(
            {
                "champ": champ,
                "valeur": valeur,
                "statut": "refuse",
                "raison": raison,
                "source": source,
                "sure": sure,
            }
        )
        logger.info(f"[fiche] {source} {champ} -> refuse ({raison})")
        return Verdict(champ, "refuse", raison, valeur)
    paroles = list(paroles)
    if (
        definition is not None
        and not _est_vide(fiche.get(champ))
        and illisible_pour_son_champ(reglages, definition, fiche[champ])
    ):
        # Lot 6 (R8) : D6 ne protège qu'une valeur lue valide. Une valeur que le lecteur du
        # champ ne sait pas lire (écrite avant ce contrôle) ne reste pas « sûre ».
        (fiche.get(CLE_ETAT) or {}).pop(champ, None)
    lecture: Lecture | None = None
    dit: str | None = None
    pas_une_date = False
    # courriel-ecriture : l'adresse lue remplace l'écriture du modèle AVANT D8 et D6,
    # pour qu'un « oui » la rende sûre même si le modèle garde son écriture (relecture n° 1).
    courriel = (
        courriel_lu(valeur, fiche, reglages, definition, paroles)
        if definition is not None
        and definition.origine == OrigineChamp.dicte
        and not _est_vide(valeur)
        else None
    )
    if courriel is not None:
        valeur = courriel.valeur
    # [.mark] Lot 11 de correctifs-apres-banc-commun (F-11) : un numéro dit sans son zéro de tête ou avec
    # l'indicatif (« plus trente-trois six… ») reprend sa forme nationale avant tout contrôle ; ses chiffres
    # doivent toujours avoir été dits (K10 lit déjà ces deux formes de la parole).
    if definition is not None and definition.chiffres and isinstance(valeur, str):
        valeur = numero_en_forme_nationale(valeur, definition.chiffres)
    # [.mark] Lot 7 (A8, K9) : un champ cumulatif à liste fermée reçoit une ou plusieurs valeurs de
    # la liste (« a ; b ») ; chacune est contrôlée contre la liste, un doublon est ignoré.
    liste_lue = False
    if est_une_liste_cumulative(definition) and not _est_vide(valeur):
        retenues = cumuler_la_liste(None, valeur, definition.valeurs)
        if retenues:
            valeur, liste_lue = retenues, True

    if definition is None:
        verdict = Verdict(champ, "refuse", "champ_inconnu")
    elif definition.rempli_par_outil and source != SOURCE_ACTION:
        # fiabilite-orchestration, lot 1 (G2) : seul le résultat de l'outil déclaré l'écrit.
        verdict = Verdict(champ, "refuse", "rempli_par_l_outil", valeur)
    elif _est_vide(valeur):
        verdict = Verdict(champ, "ignore", "valeur_vide")
    elif _est_un_refus(valeur, definition):
        # K4 (révisé 21/10) : un refus de la personne s'écrit « refusé », tel quel (jamais une
        # valeur), avant le contrôle de la liste fermée et du nombre de chiffres.
        valeur = VALEUR_DE_REFUS
        verdict = _ecrire(fiche, champ, valeur, True, source, seulement_si_vide, None)
    elif (
        definition.valeurs
        and not liste_lue
        and valeur_de_la_liste(valeur, definition.valeurs) is None
    ):
        # PB3 : hors de la liste fermée, d'où que vienne la valeur.
        verdict = Verdict(champ, "refuse", "hors_liste", valeur)
    elif definition.chiffres and _nombre_de_chiffres(valeur) != definition.chiffres:
        # C1 : d'où que vienne la valeur (outil, passe de fin d'appel).
        verdict = Verdict(champ, "refuse", "nombre_de_chiffres", valeur)
    elif (pas_lisible := illisible_pour_son_champ(reglages, definition, valeur)) is not None:
        # Lot 6 (R8, G1) : jamais écrite (ni sûre), d'où qu'elle vienne.
        verdict = Verdict(champ, "refuse", pas_lisible, valeur)
    elif (deja := _deja_confirmee(fiche, definition, valeur)) is not None:
        # D8 : une valeur confirmée, renvoyée, n'est jamais redemandée.
        valeur = deja
        verdict = Verdict(champ, "ecrit", "deja_confirmee", valeur)
    elif (
        confirmee := _confirmee_par_un_oui(
            fiche, definition, valeur, paroles, question
        )
    ) is not None:
        # D6 : la personne vient de dire oui à la valeur qu'on lui faisait confirmer.
        valeur, lecture = confirmee
        sure = True
        verdict = replace(
            _ecrire(fiche, champ, valeur, True, source, seulement_si_vide, lecture),
            raison="confirmee_par_la_personne",
        )
    else:
        if definition.valeurs and not liste_lue:
            valeur = valeur_de_la_liste(valeur, definition.valeurs)
        epele = (
            lire_epellation(valeur, fiche)
            if definition.origine == OrigineChamp.dicte
            else None
        )
        if (
            not epele
            and definition.origine == OrigineChamp.dicte
            and definition.lecteur_effectif == "aucun"
            and definition.type == "string"
        ):
            # Runs 863, 879 : le module a lu l'épellation de ce tour, le modèle
            # a écrit autre chose (« DELACRES », « FORTEFAURE ») : la lecture prime.
            epele = epellation_du_tour(valeur, fiche, paroles)
        if epele:
            valeur = epele
            # K6c : épelé sans type d'accent, mêmes lettres qu'une forme accentuée dite dans l'appel.
            if (accentuee := forme_accentuee_dite(epele, paroles_sans_notes(paroles, fiche))) is not None:
                valeur = accentuee
        # Q6 (plan « le lexique », 26/09) : des lettres épelées qui SONT un terme
        # du lexique désignent ce terme -- une marque, jamais un nom (run 803 :
        # « c'est un M C Z » écrivait `nom = Mcz` à la place de Caron).
        terme_du_lexique = terme_epele(epele, reglages.termes_du_lexique)
        if terme_du_lexique and definition.lecteur_effectif == "lexique":
            valeur = terme_du_lexique
        if definition.lecteur_effectif == "commune":
            lecture = lire_commune(valeur, fiche, paroles)
            if not lecture.sure and source == MODE_GREFFIER:
                # Lot F de greffier-conversation (C6) : recoupée avec le code postal.
                recoupee = commune_recoupee_au_code_postal(valeur, fiche, reglages, champ)
                if recoupee is not None:
                    lecture = _commune_sure(recoupee)
        elif definition.lecteur_effectif == "rue":
            lecture = lire_rue(valeur, fiche, paroles, champ)
        elif definition.lecteur_effectif == "lexique":
            lecture = lire_lexique(valeur, fiche, reglages.termes_du_lexique, paroles)
        elif definition.chiffres:
            # C2 : un numéro que les mots disent de plusieurs façons.
            lecture = lire_numero_a_plusieurs_lectures(valeur, fiche)
        if lecture is None:
            # courriel-ecriture (run 1143) : l'adresse lue, sûre ou à faire confirmer.
            lecture = courriel
        if lecture is not None:
            valeur, sure = lecture.valeur, sure and lecture.sure
            if definition.lecteur_effectif == "rue":
                valeur = garder_le_numero(valeur, fiche.get(champ), fiche)
            if (
                not lecture.trouvee
                and definition.lecteur_effectif == "commune"
                and (proposees := communes_du_code_postal_lu(fiche))
            ):
                # C3 (PB6) : rien trouvé, mais un code postal a été lu. Ses
                # communes passent avant les communes sûres sans rapport (revue).
                options = proposees + tuple(
                    o for o in lecture.options if o not in proposees
                )
                lecture = replace(lecture, suite="a_proposer", options=options)
            elif not lecture.trouvee and lecture.options:
                # C2 : plusieurs voies ou communes sûres au même tour.
                lecture = replace(lecture, suite="a_proposer")
        if definition.lecteur_effectif == "date" and not epele:
            date = lire_date(str(valeur), paroles, jour)
            pas_une_date = date is None and not est_une_date(str(valeur), jour)
            # « 2025 » trouvé dans ses paroles, ou « l'année dernière » dit tel quel.
            if date and (
                date.depuis_les_paroles
                or est_cite(valeur, paroles)
                or est_cite(_chiffres_comme_lus(str(valeur)), paroles)
            ):
                valeur, dit = date.valeur, date.dit
        if terme_du_lexique and est_un_champ_de_nom(definition):
            # Q6 : un champ de nom (``nom*``, ``prenom*``, sans lecteur) ne reçoit
            # jamais une marque épelée ; la valeur déjà écrite reste. Les autres
            # champs sans lecteur (``modele``, ``fabricant``…) la reçoivent
            # (relecture du 26/09).
            verdict = Verdict(champ, "refuse", "terme_du_lexique_epele", valeur)
        elif pas_une_date:
            # C8 (PB11, run 852) : « annuel » dans `dernier_entretien`.
            verdict = Verdict(champ, "refuse", "pas_une_date", valeur)
        elif (
            # K10 : un numéro à chiffres fixes dont les chiffres ne sont pas dans la parole de
            # l'appelant (huit chiffres dits, dix écrits) : champ vide, on fait redonner le numéro.
            lecture is None
            and definition.chiffres
            and definition.origine == OrigineChamp.dicte
            and source != SOURCE_ACTION
            and (dites := paroles_sans_notes(paroles, fiche))
            and not chiffres_dits(valeur, dites)
            and not corrige_par_paires(definition, fiche.get(champ), valeur, dites[-1:])
        ):
            verdict = Verdict(champ, "refuse", RAISON_CHIFFRES_NON_DITS, valeur)
        elif (
            lecture is not None
            and not lecture.trouvee
            and not est_cite(valeur, paroles)
        ):
            # PB5 (run 845) : « Liancourt », ni dit ni trouvé, était écrit « à
            # confirmer » (D37) et l'agent faisait confirmer une commune inventée.
            verdict = Verdict(
                champ, "refuse", "non_dit", valeur, lecture.suite, lecture.options
            )
        elif (
            lecture is None
            and not epele
            and dit is None
            and definition.origine == OrigineChamp.dicte
            # D7 : un champ cumulatif n'est pas comparé aux mots exacts.
            and not definition.cumulatif
            # Revue du 25/09 : un oui/non n'est jamais « dit » tel quel (la
            # personne ne prononce pas « true ») ; il se juge comme un déduit.
            and definition.type != "boolean"
            # D-C5 : une phrase se dit dans une même réplique.
            # Lot A : comparé aux paroles, jamais aux notes des modules.
            and not est_dit_tel_quel(valeur, paroles_sans_notes(paroles, fiche))
            # Lot C : la correction d'une ou plusieurs paires d'un numéro déjà noté.
            and not corrige_par_paires(definition, fiche.get(champ), valeur, paroles_sans_notes(paroles[-1:], fiche))
            # Lot 11 (F-11) : un numéro à chiffres fixes se juge sur ses CHIFFRES dits (K10 : zéro de tête absent,
            # « plus trente-trois »), pas sur sa forme écrite, remise en forme nationale plus haut.
            and not (definition.chiffres and chiffres_dits(valeur, paroles_sans_notes(paroles, fiche)))
        ):
            verdict = Verdict(champ, "refuse", "non_dit", valeur)
        elif (
            # Lot 6 (R9, G3) : le balayage et le post-scriptum comme le greffier.
            source in SOURCES_APRES_COUP
            and lecture is None
            and not epele
            and dit is None
            and definition.origine == OrigineChamp.dicte
            and not definition.cumulatif
            and definition.type == "string"
            # B3 : un champ dicté n'est jamais déduit d'une adresse e-mail (le prénom
            # ``paul`` tiré de « paul.garnier60 arobase… »), ni d'un autre champ qui la porte.
            and (
                est_deduit_d_un_courriel(valeur, paroles_sans_notes(paroles, fiche))
                or est_tire_d_un_champ_courriel(reglages, fiche, champ, valeur, paroles)
            )
        ):
            verdict = Verdict(champ, "refuse", "non_dit", valeur)
        else:
            if liste_lue:
                # Lot 7 : une liste de valeurs, jamais le texte concaténé d'avant.
                valeur = cumuler_la_liste(fiche.get(champ), valeur, definition.valeurs)
            elif definition.cumulatif:
                valeur = cumuler(fiche.get(champ), valeur)
            verdict = _ecrire(
                fiche, champ, valeur, sure, source, seulement_si_vide, lecture
            )
            if verdict.statut == "ecrit" and definition.lecteur_effectif == "date":
                extraites = fiche.setdefault("extracted_variables", {})
                if dit is not None:
                    fiche[cle_dit(champ)] = extraites[cle_dit(champ)] = dit
                else:
                    # Une date écrite telle que dite ne garde pas les mots d'une autre.
                    fiche.pop(cle_dit(champ), None)
                    extraites.pop(cle_dit(champ), None)

    fiche.setdefault(CLE_JOURNAL, []).append(
        {
            "champ": champ,
            "valeur": valeur,
            "statut": verdict.statut,
            "raison": verdict.raison,
            "source": source,
            "sure": sure,
            **({"suite": verdict.suite} if verdict.suite else {}),
            # D6 : les possibilités proposées, pour reconnaître celle que la
            # personne confirme au tour suivant.
            **({"options": list(verdict.options)} if verdict.options else {}),
            **({"dit": dit} if dit is not None else {}),
            # C4 : le tour de l'appelant, pour lire « ce qu'il a dit depuis ».
            **({"tour": fiche[CLE_TOUR]} if fiche.get(CLE_TOUR) else {}),
        }
    )
    # Relevé par la revue du 25/09 : la valeur (nom, téléphone, adresse de
    # l'appelant) ne part pas dans les journaux de Railway en `info`. Le journal
    # de la fiche, rangé avec l'appel, suffit à la traçabilité ; la valeur ne
    # s'écrit qu'en `debug`, comme les valeurs extraites de l'amont.
    logger.info(
        f"[fiche] {source} {champ} -> {verdict.statut}"
        + (f" ({verdict.raison})" if verdict.raison else "")
        + (f" [{verdict.suite}]" if verdict.suite else "")
    )
    logger.debug(f"[fiche] {source} {champ}={valeur!r}")
    if (
        verdict.statut == "ecrit"
        and definition is not None
        and definition.lecteur_effectif == "commune"
        and sure
        and lecture is not None
    ):
        # Après la commune dans le journal : c'est elle qui donne le code.
        _code_postal_de_la_commune(fiche, reglages, champ, lecture)
    if verdict.statut == "ecrit":
        # C2 (run 1018) : après chaque écriture, quel qu'en soit l'auteur (outil,
        # passe de fin d'appel), un code postal étranger à la commune sûre est relevé.
        _controler_le_code_postal(
            fiche, reglages, champ, confirme=verdict.raison == "confirmee_par_la_personne"
        )
    return verdict


@dataclass(frozen=True)
class RueARelire:
    """C2 : une rue « à confirmer » à relire dans les rues d'une commune devenue sûre."""

    champ: str
    texte: str
    insee: str
    commune: str | None


def rues_a_relire(fiche: dict, reglages: ReglagesFiche) -> list[RueARelire]:
    """C2 (chantier correctifs-banc-34, run 893) : les rues à relire quand la
    commune devient sûre. Rapide, dans la boucle de l'appel.

    La rue n'est lue par le module qu'au tour où une commune SÛRE est connue ; une
    rue dite avec une commune entendue de travers (« Lyon-Cours »), puis la commune
    confirmée au tour suivant, n'était jamais relue. ⚠️ Exception assumée à « l'outil
    ne ré-analyse rien » (D23) : la phrase est celle que le modèle a notée, la base
    est celle du module, et seul un verdict SÛR écrit quelque chose.

    Une seule commune déclarée dans la fiche, sinon rien (on ne sait pas laquelle vaut).
    """
    communes = [c.nom for c in reglages.champs if c.lecteur_effectif == "commune"]
    if len(communes) != 1:
        return []
    commune = communes[0]
    etat = fiche.get(CLE_ETAT) or {}
    insee = fiche.get(cle_insee(commune))
    if not insee or not (etat.get(commune) or {}).get("sure"):
        return []
    return [
        RueARelire(
            champ.nom,
            str(fiche.get(champ.nom)),
            str(insee),
            str(fiche.get(commune) or "") or None,
        )
        for champ in reglages.champs
        if champ.lecteur_effectif == "rue"
        and not _est_vide(fiche.get(champ.nom))
        and not (etat.get(champ.nom) or {}).get("sure")
    ]


def analyser_les_rues(rues: list[RueARelire]) -> list[tuple[RueARelire, str]]:
    """C2 : le CALCUL seul, bloquant (base des rues), à lancer hors de la boucle.
    Rend chaque rue trouvée SÛRE avec son écriture officielle. N'écrit rien
    (revue du 29/09 : la fiche ne s'écrit que dans la boucle de l'appel)."""
    trouvees: list[tuple[RueARelire, str]] = []
    for rue in rues:
        try:
            detection = analyser_voie(
                rue.texte, base_voies.voies_de(rue.insee), rue.commune
            )
        except Exception as erreur:  # noqa: BLE001 -- une relecture ne coûte jamais l'appel
            logger.warning(f"[fiche] rue non relue : {type(erreur).__name__}")
            continue
        if detection.statut != VOIE_SURE or not detection.retenue:
            continue
        portee = _trouver(rue.texte, detection.entendu or "") or _trouver(
            rue.texte, detection.retenue
        )
        if portee is None:
            continue
        portee = _avec_le_type_de_voie(rue.texte, portee, detection.retenue)
        trouvees.append((rue, _remplacer(rue.texte, portee, detection.retenue)))
    return trouvees


def ecrire_les_rues_relues(
    fiche: dict, reglages: ReglagesFiche, trouvees: list[tuple[RueARelire, str]]
) -> dict[str, str]:
    """C2 : l'écriture, de retour dans la boucle, seulement si rien n'a bougé
    pendant le calcul (même commune, même rue, toujours non sûre)."""
    relues: dict[str, str] = {}
    encore = {(r.champ, r.texte, r.insee) for r in rues_a_relire(fiche, reglages)}
    for rue, nouvelle in trouvees:
        if (rue.champ, rue.texte, rue.insee) not in encore:
            logger.info(
                f"[fiche] rue {rue.champ} non réécrite : la fiche a changé pendant la relecture"
            )
            continue
        verdict = _ecrire(fiche, rue.champ, nouvelle, True, "rue", False, None)
        fiche.setdefault(CLE_JOURNAL, []).append(
            {
                "champ": rue.champ,
                "valeur": nouvelle,
                "statut": verdict.statut,
                "raison": "rue_relue_apres_la_commune",
                "source": "rue",
                "sure": True,
                **({"tour": fiche[CLE_TOUR]} if fiche.get(CLE_TOUR) else {}),
            }
        )
        logger.info(f"[fiche] rue {rue.champ} -> {verdict.statut} (relue après la commune)")
        if verdict.statut == "ecrit":
            relues[rue.champ] = nouvelle
    return relues


def _code_postal_de_la_commune(
    fiche: dict, reglages: ReglagesFiche, champ: str, lecture: Lecture
) -> None:
    """C12 (PB13, run 851) : une commune écrite SÛRE qui n'a qu'un code postal le
    donne à son champ de code postal (``commune…`` -> ``code_postal…``, même
    suite) s'il est vide ou non sûr. Au 851, Compiègne était sûre et le code
    postal, jamais dit, restait vide. ⛔ Un code postal sûr n'est jamais écrasé."""
    # Revue du 25/09 : un champ à lecteur « commune » nommé autrement (« ville »)
    # n'a pas de champ de code postal qui lui corresponde.
    if len(lecture.codes_postaux) != 1 or not champ.startswith("commune"):
        return
    cible = "code_postal" + champ[len("commune") :]
    if cible not in reglages.par_nom:
        return
    if (fiche.get(CLE_ETAT, {}).get(cible) or {}).get("sure"):
        return
    code = lecture.codes_postaux[0]
    verdict = _ecrire(fiche, cible, code, True, "commune", False, None)
    fiche.setdefault(CLE_JOURNAL, []).append(
        {
            "champ": cible,
            "valeur": code,
            "statut": verdict.statut,
            "raison": "code_postal_unique_de_la_commune",
            "source": "commune",
            "sure": True,
        }
    )
    logger.info(f"[fiche] commune {cible} -> {verdict.statut} (code postal unique)")


# C2 (run 1018, décisions Q2 et Q3 du 02/10) : la raison écrite au journal quand un
# code postal n'appartient pas à la commune sûre.
RAISON_CODE_POSTAL_ETRANGER = "code_postal_etranger_a_la_commune"
# C2, décision d'Evan du 02/10 après le rejeu (run 967 : commune retenue fausse, code
# juste) : le code ne sait pas lequel des deux est faux, la commune est relevée aussi.
RAISON_COMMUNE_ETRANGERE = "commune_etrangere_au_code_postal"
RAISONS_INCOHERENCE = (RAISON_CODE_POSTAL_ETRANGER, RAISON_COMMUNE_ETRANGERE)
# Posé dans l'état d'un champ que C2 a fait douter, retiré quand la paire redevient cohérente.
INCOHERENT = "incoherent"


def _commune_et_code_postal(reglages: ReglagesFiche, champ: str) -> tuple[str, str] | None:
    """La paire (champ de commune, champ de code postal) que ce champ forme, sur la même
    convention de nom que C12 (``commune…`` <-> ``code_postal…``), ou ``None``."""
    if champ.startswith("code_postal"):
        commune, code = "commune" + champ[len("code_postal") :], champ
    elif champ.startswith("commune"):
        commune, code = champ, "code_postal" + champ[len("commune") :]
    else:
        return None
    definition = reglages.par_nom.get(commune)
    if (
        definition is None
        or definition.lecteur_effectif != "commune"
        or code not in reglages.par_nom
    ):
        return None
    return commune, code


def _codes_postaux_de_la_commune_sure(fiche: dict, commune: str) -> tuple[str, ...]:
    """Les codes postaux de la commune écrite SÛRE, ou que C2 seul a fait douter (liste
    officielle, sinon la trace du module qui l'a retenue). Vide quand la commune n'est
    pas sûre pour une autre raison, ou reste inconnue."""
    etat = (fiche.get(CLE_ETAT) or {}).get(commune) or {}
    if not (etat.get("sure") or etat.get(INCOHERENT)):
        return ()
    insee = fiche.get(cle_insee(commune))
    if not insee:
        return ()
    base = base_si_chargee()
    if base is not None and (i := base.par_insee.get(str(insee))) is not None:
        return tuple(base.communes[i].cps)
    for trace in _entrees(fiche, TRACE_COMMUNES):
        retenue = trace.get("commune_retenue") or {}
        if isinstance(retenue, dict) and str(retenue.get("code_insee")) == str(insee):
            return tuple(retenue.get("codes_postaux") or ())
    return ()


def _communes_du_code(code: str, maximum: int = 3) -> tuple[str, ...]:
    """Les communes de ce code postal dans la liste officielle, les plus peuplées
    d'abord, écrites comme la fiche les propose : « Nom (Département) »."""
    base = base_si_chargee()
    if base is None:
        return ()
    return tuple(
        f"{c.nom} ({base.nom_departement(c.dep)})"
        for c in base.communes_du_code_postal(code)[:maximum]
    )


def _relever(
    fiche: dict,
    champ: str,
    raison: str,
    source: str,
    options: list[str],
    reproposer: bool = False,
    **en_plus,
) -> None:
    """Fait douter ce champ (C2) et, sauf si cette valeur a déjà été relevée (Q3 : pas de
    boucle), écrit au journal la question à poser avec ses possibilités (D6).
    ``reproposer`` : la personne vient de confirmer l'autre champ de la paire, la
    question n'est plus la même (relecture du 03/10)."""
    etat = fiche.setdefault(CLE_ETAT, {})
    etat[champ] = {**(etat.get(champ) or {}), "sure": False, INCOHERENT: True}
    valeur = fiche.get(champ)
    if not reproposer and any(
        e.get("champ") == champ
        and e.get("raison") == raison
        and _mots(str(e.get("valeur") or "")) == _mots(str(valeur or ""))
        for e in fiche.get(CLE_JOURNAL) or []
    ):
        return
    fiche.setdefault(CLE_JOURNAL, []).append(
        {
            "champ": champ,
            "valeur": valeur,
            "statut": "a_confirmer",
            "raison": raison,
            "source": source,
            "sure": False,
            "suite": "a_proposer",
            "options": options,
            **en_plus,
            **({"tour": fiche[CLE_TOUR]} if fiche.get(CLE_TOUR) else {}),
        }
    )
    logger.info(f"[fiche] {champ} : commune et code postal incompatibles, à confirmer")


def _controler_le_code_postal(
    fiche: dict, reglages: ReglagesFiche, champ: str, confirme: bool = False
) -> None:
    """C2 : un code postal qui n'est pas l'un des codes de la commune sûre. Le code ne
    sait pas lequel des deux est faux (run 1018 : le code ; run 967 : la commune) :
    décision d'Evan du 02/10, **les deux** deviennent « à confirmer ». Le code avec les
    codes de la commune (Q2), la commune avec les communes du code dit. Un code qui
    n'appartient à aucune commune est seul en cause : la commune reste sûre.
    ⛔ Aucune valeur dite n'est écrasée : la personne tranche. Q3 : une valeur déjà
    relevée et redite n'est plus proposée (pas de boucle), elle reste « à confirmer ».
    Quand la paire redevient cohérente (un oui à l'une des possibilités), ce que C2
    avait fait douter redevient sûr. ``confirme`` : ce champ vient d'être confirmé
    par un oui de la personne ; il reste sûr, seul l'autre est relevé, et reproposé
    (relecture du 03/10 : une commune à plusieurs codes confirmée restait à confirmer)."""
    paire = _commune_et_code_postal(reglages, champ)
    if paire is None:
        return
    commune, cible = paire
    code = re.sub(r"\s", "", str(fiche.get(cible) or ""))
    if not re.fullmatch(r"\d{5}", code):
        return
    codes = _codes_postaux_de_la_commune_sure(fiche, commune)
    if not codes:
        return
    etat = fiche.setdefault(CLE_ETAT, {})
    if code in codes:
        for douteux in (commune, cible):
            if (etat.get(douteux) or {}).get(INCOHERENT):
                etat[douteux] = {**etat[douteux], "sure": True, INCOHERENT: False}
        return
    garde = champ if confirme else None
    if garde != cible:
        _relever(
            fiche, cible, RAISON_CODE_POSTAL_ETRANGER, commune, list(codes[:3]), reproposer=confirme
        )
    communes = _communes_du_code(code)
    if communes and garde != commune:
        _relever(
            fiche,
            commune,
            RAISON_COMMUNE_ETRANGERE,
            cible,
            list(communes),
            reproposer=confirme,
            code_postal=code,
        )


def codes_postaux_releves(fiche: dict, depuis: int) -> list[dict]:
    """C2 : les champs relevés incohérents (code postal, commune) depuis cette position
    du journal, à proposer à la personne dans la réponse de l'outil. Seulement ceux qui
    le sont ENCORE à la fin de la note, avec la même valeur : une commune et un code
    corrigés dans la même note passent incohérents le temps d'écrire l'un, puis
    redeviennent cohérents (relecture du 03/10). Le dernier relevé d'un champ compte."""
    etat = fiche.get(CLE_ETAT) or {}
    releves: dict[str, dict] = {}
    for e in (fiche.get(CLE_JOURNAL) or [])[depuis:]:
        if e.get("raison") not in RAISONS_INCOHERENCE:
            continue
        champ = e["champ"]
        if not (etat.get(champ) or {}).get(INCOHERENT):
            continue
        if _mots(str(e.get("valeur") or "")) != _mots(str(fiche.get(champ) or "")):
            continue
        releves[champ] = {"champ": champ, "valeur": e.get("valeur"), "options": list(e.get("options") or [])}
    return list(releves.values())


def _ecrire(
    fiche: dict,
    champ: str,
    valeur: Any,
    sure: bool,
    source: str,
    seulement_si_vide: bool,
    lecture: Lecture | None,
) -> Verdict:
    etat = fiche.setdefault(CLE_ETAT, {})
    precedent = etat.get(champ)
    if seulement_si_vide and not _est_vide(fiche.get(champ)):
        return Verdict(champ, "ignore", "deja_rempli", valeur)
    if precedent and precedent.get("sure") and not sure:
        # D6 : une valeur non sûre n'écrase jamais une valeur sûre.
        return Verdict(champ, "refuse", "non_sure_sur_sure", valeur)
    extraites = fiche.setdefault("extracted_variables", {})
    fiche[champ] = extraites[champ] = valeur
    etat[champ] = {"sure": sure, "source": source}
    if lecture is not None and lecture.code_insee and sure:
        fiche[cle_insee(champ)] = extraites[cle_insee(champ)] = lecture.code_insee
    elif lecture is not None:
        # Une commune non sûre ne garde pas le code d'une autre.
        fiche.pop(cle_insee(champ), None)
        extraites.pop(cle_insee(champ), None)
    return Verdict(
        champ,
        "ecrit",
        valeur=valeur,
        suite=None if sure else (lecture.suite if lecture else None),
        options=lecture.options if lecture and not sure else (),
    )


# --- Le balayage de fin d'appel (D11) ----------------------------------------

# A4 (runs 828 à 837, 10 sur 10) : le balayage remplissait les champs déduits de
# ce qui ne leur correspond pas (`symptome` = « il fonctionne normalement », ou la
# phrase d'appel recopiée ; `type_logement` inventé). Un champ déduit n'a pas de
# contrôle de citation (D4) : la consigne est seule à le tenir, plus la règle de
# code ci-dessous contre la recopie d'un autre champ.
CONSIGNE_BALAYAGE = (
    "Remplis une variable seulement si la personne a donné, pendant l'appel, "
    "l'information que la variable décrit. Une phrase qui dit le contraire ou "
    "qui parle d'autre chose ne la remplit pas : « tout fonctionne » ne décrit "
    "aucun problème. Ne mets jamais la même phrase dans deux variables. Recopie "
    "ses mots, sans rien compléter ni déduire. Dans le doute, ne mets pas la "
    "variable."
)


def _est_un_morceau(mots: list[str], dans: list[str]) -> bool:
    """D-C3bis : ``mots`` se lit d'un seul tenant dans ``dans``."""
    n = len(mots)
    return any(dans[i : i + n] == mots for i in range(len(dans) - n + 1))


def _recopie_d_un_autre_champ(
    reglages: ReglagesFiche, fiche: dict, champ: str, valeur: Any
) -> str | None:
    """A4 : le champ déjà rempli dont cette valeur est la recopie, ou ``None``.
    Run 837 : `symptome` = le verbatim de la demande, mot pour mot.

    C1 (PB1, banc du 25/09) : recopie = la MÊME suite de mots (casse, accents,
    ponctuation ignorés), plus une inclusion. « poêle à granulés », contenu dans
    le motif « Panne sur un poêle à granulés », était refusé : `appareil`,
    `symptome`, `degre_urgence`, `projet` perdus sur 6 des 8 runs allumés."""
    mots = _mots(str(valeur))
    if not mots:
        return None
    # V3 : un nom épelé n'est jamais la recopie d'un autre champ (« Henry » épelé, « Henri » dans le prénom).
    if any(
        trace.get("epele") and not trace.get("courriel") and _ressemble_a_l_epele(valeur, str(trace["epele"]))
        for trace in _entrees(fiche, TRACE_EPELLATIONS)
    ):
        return None
    # B2 (run 1049, lot D d'agent-leger-greffier) : une valeur de la liste fermée du
    # champ n'est jamais une recopie (`degre_urgence` = « panne » refusé parce que le
    # motif disait « panne ») : la liste la tient déjà.
    definition = reglages.par_nom.get(champ)
    if definition is not None and definition.valeurs and any(
        _mots(str(v)) == mots for v in definition.valeurs
    ):
        return None
    for autre in reglages.champs:
        if autre.nom == champ or _est_vide(fiche.get(autre.nom)):
            continue
        mots_de_l_autre = _mots(str(fiche[autre.nom]))
        if mots == mots_de_l_autre:
            return autre.nom
        # D-C3bis (formulaire d'Evan, 29/09, runs 864, 873, 883, 892) : une PHRASE
        # DÉDUITE qui est un MORCEAU d'un seul tenant d'un champ DICTÉ est une
        # recopie des mots de la personne, pas un résumé (le symptôme rempli avec la
        # demande tronquée). Resserrée au rejeu, trois vraies valeurs gardées : entre
        # deux déduits (le motif du 875 dans le symptôme), entre deux dictés
        # (l'appelant du 884 dans la demande), et un résumé dont les mots sont dans
        # la demande sans en être un morceau (le projet du 845). En dessous d'une
        # phrase, l'inclusion reste permise (PB1 : « poêle à granulés » dans le motif).
        if (
            len(mots) >= MOTS_D_UNE_PHRASE
            and reglages.par_nom[champ].origine == OrigineChamp.deduit
            and autre.origine == OrigineChamp.dicte
            and _est_un_morceau(mots, mots_de_l_autre)
        ):
            return autre.nom
    return None


def _refus_d_un_deduit(
    reglages: ReglagesFiche,
    fiche: dict,
    champ: ChampFiche,
    valeur: Any,
    paroles: list[str],
) -> str | None:
    """Pourquoi le balayage refuse ce déduit, ou ``None``.

    C13 (PB2, run 852 : `type_logement` = « Maison », jamais dit) : un déduit
    doit contenir au moins un mot porteur que l'appelant a dit. Exemptés : un
    oui/non (la personne ne dit pas « true »), et un champ à liste fermée (PB3),
    que la liste tient déjà.
    """
    copie = _recopie_d_un_autre_champ(reglages, fiche, champ.nom, valeur)
    if copie:
        return f"recopie_de_{copie}"
    if champ.type == "boolean" or champ.valeurs:
        return None
    if not est_ancre(valeur, paroles):
        return "non_ancre"
    return None


def _reponse_a_un_autre_champ(
    reglages: ReglagesFiche, fiche: dict, champ: ChampFiche, valeur: Any
) -> str | None:
    """G3 (run 1466) : le champ dicté qui est une PHRASE (``verbatim_demande`` = « jeudi prochain,
    si c'est possible ») n'est que la réplique où la personne répondait à une autre question :
    ses mots porteurs sont, à un près, ceux d'un autre champ déjà rempli (le jour). Rend le nom
    de ce champ, ou ``None``. Une réplique qui expose autre chose (au moins deux mots porteurs
    à elle) n'est jamais refusée ; le contrôle ne lit que des champs, jamais un mot de métier."""
    if (
        len(_mots(str(valeur))) < MOTS_D_UNE_PHRASE
        or champ.origine != OrigineChamp.dicte
        or champ.type != "string"
        or champ.valeurs
    ):
        return None
    porteurs = _porteurs(valeur)
    couverts: dict[str, set[str]] = {}
    for autre in reglages.champs:
        if autre.nom == champ.nom or _est_vide(fiche.get(autre.nom)):
            continue
        # Seul un champ DONT TOUS les mots sont dans la phrase compte (la phrase est alors sa
        # réponse, plus quelques mots) : un champ plus long qui contient la phrase (la demande
        # dont « j'appelle pour mon père » est un morceau, run 884) ne la couvre jamais.
        for texte in (fiche[autre.nom], fiche.get(cle_dit(autre.nom))):
            propres = _porteurs(texte) if texte else set()
            if propres and propres <= porteurs:
                couverts.setdefault(autre.nom, set()).update(propres)
    if not couverts:
        return None
    tous = set().union(*couverts.values())
    reste = porteurs - tous
    if (len(tous) >= 2 and len(reste) <= 1) or (not reste and tous):
        return max(couverts, key=lambda nom: len(couverts[nom]))
    return None


def _refus_du_balayage(
    reglages: ReglagesFiche,
    fiche: dict,
    champ: ChampFiche,
    valeur: Any,
    paroles: list[str],
) -> str | None:
    """Pourquoi le balayage refuse cette valeur, ou ``None``.

    D9 (chantier correctifs-modules, runs 864, 865, 870, 879 à 881) : la passe ne
    remplit un champ vide ni avec la valeur déjà notée dans un AUTRE champ (la
    référence de facture recopiée dans la commande, le code postal dans la
    commune), ni, pour un champ qui a sa liste (le lexique, les communes), avec
    une valeur que cette liste ne reconnaît pas (« insert » dans la marque).
    Un déduit garde en plus ses règles (C13).
    """
    if champ.origine == OrigineChamp.deduit:
        return _refus_d_un_deduit(reglages, fiche, champ, valeur, paroles)
    if champ.valeurs:
        # D-C3 (formulaire d'Evan, 29/09, runs 881 et 893) : un champ DICTÉ à liste
        # (« oui » / « non ») ne s'écrit qu'au moment de la réponse, par l'outil. La
        # passe de fin n'a plus la question sous les yeux : un « oui » dit à autre
        # chose y devenait la réponse.
        return "dicte_a_liste_hors_outil"
    copie = _recopie_d_un_autre_champ(reglages, fiche, champ.nom, valeur)
    if copie:
        return f"recopie_de_{copie}"
    # Lot 6 (G3) : la phrase prise sur la réplique qui répondait à un autre champ.
    if (reponse := _reponse_a_un_autre_champ(reglages, fiche, champ, valeur)) is not None:
        return f"reponse_a_{reponse}"
    lecteur = champ.lecteur_effectif
    if lecteur == "lexique":
        lecture = lire_lexique(valeur, fiche, reglages.termes_du_lexique, paroles)
        if not lecture.sure and valeur_de_la_liste(valeur, tuple(reglages.termes_du_lexique.values())) is None:
            return "hors_de_sa_liste"
    elif lecteur == "commune":
        lecture = lire_commune(valeur, fiche, paroles)
        if not lecture.trouvee and not _est_une_commune(valeur):
            return "hors_de_sa_liste"
    return None


def _marquer_les_numeros_en_conflit(reglages: ReglagesFiche, fiche: dict) -> None:
    """A8 : en fin d'appel, un numéro qui diffère encore du dernier numéro dicté
    devient NON SÛR, et le journal dit pourquoi. Le balayage n'écrase jamais un
    champ rempli (D11) : c'est au magasin de trancher, pas au code."""
    for champ, dernier in numeros_en_conflit(reglages, fiche):
        etat = fiche.setdefault(CLE_ETAT, {}).setdefault(champ, {})
        etat["sure"] = False
        journal = fiche.setdefault(CLE_JOURNAL, [])
        # Revue du 25/09 : le balayage repasse à chaque vidage (routage d'un
        # transfert compris) ; un même conflit ne s'écrit qu'une fois.
        if any(
            e.get("statut") == "a_verifier"
            and e.get("champ") == champ
            and e.get("dernier_dicte") == dernier
            for e in journal
        ):
            continue
        journal.append(
            {
                "champ": champ,
                "valeur": fiche.get(champ),
                "statut": "a_verifier",
                "raison": "autre_numero_dicte_en_dernier",
                "dernier_dicte": dernier,
                "source": "balayage",
                "sure": False,
            }
        )
        logger.warning(
            f"[fiche] {champ} diffère du dernier numéro dicté : marqué à vérifier"
        )


def _motifs_des_types(run_configs: dict | None) -> dict:
    """Lot D d'agent-leger-greffier : les noms reconnus par type, lus comme le reste
    (une valeur illisible = le défaut). Jamais une exception : ``{}`` au pire."""
    try:
        from api.services.fiche.reconnaissance import tous_les_noms

        motifs = dict(tous_les_noms(run_configs))
    except Exception as erreur:  # noqa: BLE001 -- la fiche passe avant
        logger.warning(f"[fiche] reconnaissance des champs illisible : {type(erreur).__name__}")
        return {}
    # Lot D de greffier-conversation (C3) : les références (« References », réglage
    # ``variables_reference`` de l'agent), pour les confirmations critiques.
    try:
        from api.schemas.workflow_configurations import (
            DEFAULT_VARIABLES_REFERENCE,
            decouper_variables_commune,
        )

        motifs[TYPE_REFERENCE] = decouper_variables_commune(
            (run_configs or {}).get("variables_reference"), DEFAULT_VARIABLES_REFERENCE
        )
    except Exception as erreur:  # noqa: BLE001 -- la fiche passe avant
        logger.warning(f"[fiche] noms des références illisibles : {type(erreur).__name__}")
    return motifs


# Lot D de greffier-conversation (C3, D5 du 13/10) : ce que le code fait confirmer, tout
# secteur, tout mode de note : le critique, l'adresse non reconnue, toute valeur ambiguë.
# Le reste « à confirmer » (une marque reconnue d'un seul son, un appareil) est noté tel
# qu'entendu, sans question à la personne.
TYPE_REFERENCE = "reference"
TYPES_CRITIQUES = ("telephone", "courriel", TYPE_REFERENCE)
LECTEURS_D_ADRESSE = ("commune", "rue")


def _forme_lisible(reglages: ReglagesFiche, champ: ChampFiche, valeur: Any) -> Any:
    """🆕 modules-et-cerveaux (M1, lot 3) : la valeur telle que le modèle la relit. Un champ
    de téléphone (``variables_telephone`` de l'agent) de dix chiffres est montré par paires
    (« 07 50 85 78 72 ») ; la valeur stockée ne change pas. Le reste, tel quel."""
    try:
        from api.services.fiche.controle import correspond
        from api.services.nombres.lecture import telephone_par_paires

        motifs = tuple((reglages.motifs_des_types or {}).get("telephone") or ())
        if isinstance(valeur, str) and correspond(champ.nom, motifs):
            return telephone_par_paires(valeur) or valeur
    except Exception as erreur:  # noqa: BLE001 -- l'état ne coûte jamais l'appel
        logger.warning(f"[fiche] forme lisible non calculée : {type(erreur).__name__}")
    return valeur


def champ_critique(reglages: ReglagesFiche, nom: str) -> bool:
    """Le nom de la personne, un téléphone, une adresse e-mail, une référence : reconnus
    par les réglages de l'agent (champ de nom, ``variables_telephone``,
    ``variables_courriel``, ``variables_reference``), jamais par un nom écrit ici."""
    champ = reglages.par_nom.get(nom)
    if champ is None:
        return False
    if est_un_champ_de_nom(champ):
        return True
    from api.services.fiche.controle import correspond

    motifs = reglages.motifs_des_types or {}
    return any(correspond(nom, tuple(motifs.get(t) or ())) for t in TYPES_CRITIQUES)


def est_une_adresse(reglages: ReglagesFiche, champ: ChampFiche) -> bool:
    """Une commune ou une rue : par son lecteur, par son nom (``commune*``, ``adresse*``,
    ``rue*``), ou par les noms de communes réglés pour l'agent (``variables_commune``)."""
    from api.schemas.fiche_agent import lecteur_par_defaut
    from api.services.fiche.controle import correspond

    return (
        champ.lecteur_effectif in LECTEURS_D_ADRESSE
        or lecteur_par_defaut(champ.nom) in LECTEURS_D_ADRESSE
        or correspond(champ.nom, tuple((reglages.motifs_des_types or {}).get("commune") or ()))
    )


def confirmation_critique(reglages: ReglagesFiche, entree: dict) -> bool:
    """Une valeur « à confirmer » que l'agent fait confirmer : un champ critique ; une
    adresse (commune ou rue) non reconnue, comme avant (Evan, 13/10 : le module des
    communes ne change pas) ; toute valeur ambiguë, plusieurs possibilités (Evan, 13/10 :
    la règle du 28/09 « deux marques possibles = une question » est gardée). Un champ
    inconnu : gardé (au doute, on fait confirmer, comme avant)."""
    nom = entree.get("champ")
    champ = reglages.par_nom.get(nom)
    if champ is None or entree.get("options"):
        return True
    if est_une_adresse(reglages, champ):
        return True
    return champ_critique(reglages, nom)


def a_faire_confirmer(reglages: ReglagesFiche, nom: str, etat: dict) -> bool:
    """L'état de la fiche : une valeur non sûre est montrée « À confirmer » si elle est
    critique ou si c'est une adresse (commune ou rue), comme avant ; sinon elle est
    montrée notée, telle qu'entendue."""
    champ = reglages.par_nom.get(nom)
    if champ is None:
        return True
    if est_une_adresse(reglages, champ):
        return True
    return champ_critique(reglages, nom)


def ecrire_depuis_les_traces(
    reglages: ReglagesFiche, fiche: dict, paroles: Iterable[str]
) -> dict:
    """Lot D d'agent-leger-greffier : les champs encore vides que les modules de lecture
    ont établis (valeurs sûres, ``fiche/traces.py``), écrits par le point d'écriture
    unique, donc avec ses contrôles. Sans requête au modèle."""
    from api.services.fiche.traces import valeurs_des_traces

    ecrits = {}
    for nom, valeur in valeurs_des_traces(reglages, fiche).items():
        champ = reglages.par_nom.get(nom)
        if champ is None or not champ.rempli_en_fin_d_appel or not _est_vide(fiche.get(nom)):
            continue
        verdict = ecrire_dans_la_fiche(
            fiche,
            reglages,
            nom,
            valeur,
            source="traces",
            paroles=paroles,
            seulement_si_vide=True,
        )
        if verdict.statut == "ecrit":
            ecrits[nom] = verdict.valeur
    return ecrits


async def balayer_la_fiche(
    reglages: ReglagesFiche,
    extraire: Callable[[list[ExtractionVariableDTO], str], Any],
    fiche: dict,
    messages: Iterable[dict],
) -> dict:
    """Le filet contre l'oubli d'appeler l'outil : relit la conversation pour les
    SEULS champs restés vides, et les écrit par le point d'écriture unique, donc
    avec les mêmes contrôles (D35). N'écrase jamais ce que l'outil a écrit.

    Lot D d'agent-leger-greffier : les traces des modules d'abord (sans modèle), puis
    la passe sur ce qui reste vide."""
    # [.mark] Lot 17 (fiche à plusieurs demandes) : avec des demandes closes, la relecture de toute
    # la conversation ne remplit que les champs « appel » (elle retrouverait, dans les premiers
    # tours, les valeurs des demandes closes). Sans demande close : les mêmes réglages.
    from api.services.fiche.demandes import champs_hors_demandes_closes

    reglages = champs_hors_demandes_closes(reglages, fiche)
    _marquer_les_numeros_en_conflit(reglages, fiche)
    messages = list(messages)
    depuis_les_traces = ecrire_depuis_les_traces(
        reglages, fiche, paroles_de_l_appelant(messages)
    )
    # D3 (correctifs-second-banc-34) : un champ décoché « rempli en fin d'appel »
    # n'est même pas demandé à la passe.
    vides = [
        c
        for c in reglages.champs
        if c.rempli_en_fin_d_appel and _est_vide(fiche.get(c.nom))
    ]
    if not vides:
        return depuis_les_traces
    trouve = await extraire(
        [
            # D9 (chantier correctifs-modules) : les valeurs des listes fermées,
            # comme l'outil les montre (run 866 : l'urgence rendue hors liste).
            ExtractionVariableDTO(
                name=c.nom, type=c.type, prompt=_propriete(c)["description"]
            )
            for c in vides
        ],
        CONSIGNE_BALAYAGE,
    )
    if not isinstance(trouve, dict):
        return depuis_les_traces
    paroles = paroles_de_l_appelant(messages)
    ecrits = dict(depuis_les_traces)
    for champ in vides:
        if champ.nom not in trouve:
            continue
        refus = (
            _refus_du_balayage(reglages, fiche, champ, trouve[champ.nom], paroles)
            if not _est_vide(trouve[champ.nom])
            else None
        )
        if refus:
            fiche.setdefault(CLE_JOURNAL, []).append(
                {
                    "champ": champ.nom,
                    "valeur": trouve[champ.nom],
                    "statut": "refuse",
                    "raison": refus,
                    "source": "balayage",
                    "sure": True,
                }
            )
            logger.info(f"[fiche] balayage {champ.nom} refusé ({refus})")
            continue
        verdict = ecrire_dans_la_fiche(
            fiche,
            reglages,
            champ.nom,
            trouve[champ.nom],
            source="balayage",
            paroles=paroles,
            seulement_si_vide=True,
        )
        if verdict.statut == "ecrit":
            ecrits[champ.nom] = verdict.valeur
    return ecrits


# --- Une seule relance par tour ----------------------------------------------


@dataclass
class _Tour:
    restants: set[str]
    avec_autre: bool
    avec_porte: bool = False
    question_posee: bool = False


class SuiviDesTours:
    """La composition de chaque tour de fonctions qui contient une note,
    relevée à son départ."""

    def __init__(self, est_porte: Callable[[str], bool]):
        self._est_porte = est_porte
        self._tours: dict[str, _Tour] = {}
        # Tout identifiant déjà vu, pour toujours : Mistral redétecte un appel
        # déjà joué dans la réponse suivante (filtre de son service), et `relance`
        # l'a déjà retiré de `_tours`. Sans ce registre, [note redétectée, porte]
        # formait un tour neuf dont la note ne répondrait jamais : la porte ne
        # relançait pas, agent muet (relevé par la revue du 25/09).
        self._vus: set[str] = set()
        # A1 : le texte que la réponse en cours a déjà envoyé à la voix, et les
        # appels dont la réponse contenait une question.
        self.texte_de_la_reponse = ""
        self._apres_une_question: set[str] = set()

    def reponse_commencee(self) -> None:
        self.texte_de_la_reponse = ""

    def appels_emis(self, appels: Iterable[Any]) -> None:
        """La réponse du modèle s'achève sur ces appels : a-t-elle posé une
        question à voix haute avant eux ?"""
        appels = list(appels)
        # Seul un lot qui contient une note est concerné (et le registre ne
        # garde rien d'autre).
        if "?" in self.texte_de_la_reponse and any(
            a.function_name == NOM_OUTIL for a in appels
        ):
            self._apres_une_question.update(a.tool_call_id for a in appels)
        self.texte_de_la_reponse = ""

    def enregistrer(self, appels: Iterable[Any]) -> None:
        # Mistral redétecte les appels déjà joués (filtre du service) : un
        # identifiant déjà connu garde son tour.
        nouveaux = [a for a in appels if a.tool_call_id not in self._vus]
        self._vus.update(a.tool_call_id for a in nouveaux)
        if not any(a.function_name == NOM_OUTIL for a in nouveaux):
            return
        tour = _Tour(
            restants={a.tool_call_id for a in nouveaux},
            avec_autre=any(
                a.function_name != NOM_OUTIL and not self._est_porte(a.function_name)
                for a in nouveaux
            ),
            avec_porte=any(self._est_porte(a.function_name) for a in nouveaux),
            question_posee=any(
                a.tool_call_id in self._apres_une_question for a in nouveaux
            ),
        )
        self._apres_une_question.difference_update(a.tool_call_id for a in nouveaux)
        for appel in nouveaux:
            self._tours[appel.tool_call_id] = tour

    def relance(self, tool_call_id: str) -> bool | None:
        """``True`` pour le dernier résultat du tour, ``False`` pour les autres,
        ``None`` hors d'un tour à note (le comportement de Pipecat, inchangé).

        Pipecat, quand plusieurs résultats se suivent, ne relance que sur le
        dernier arrivé : c'est donc lui, note ou porte, qui doit porter la relance.
        """
        tour = self._tours.pop(tool_call_id, None)
        if tour is None or tour.avec_autre:
            return None
        tour.restants.discard(tool_call_id)
        if tour.question_posee and not tour.avec_porte:
            # A1 (runs 832, 837) : le modèle a posé sa question ET noté dans la
            # même réponse. Relancé, il reparlait sans attendre la réponse : deux
            # questions d'affilée, une porte prise avant la réponse. On attend.
            return False
        return not tour.restants


# Les méthodes du service du modèle que la fiche enveloppe (dont trois privées,
# propres à la copie de Pipecat de Dograh). Une montée de Pipecat qui en renomme
# une coupe une correction en silence : un test les vérifie sur le vrai service.
ACCROCHES_A1 = ("_process_context", "_push_llm_text", "_run_or_defer_function_calls")
ACCROCHES = (
    "run_function_calls",
    "get_chat_completions",
    "build_chat_completion_params",
    "_function_is_node_transition",
    *ACCROCHES_A1,
)


def suivre_les_tours(llm: Any) -> SuiviDesTours:
    """Branche le suivi sur le service du modèle, AVANT l'exécution des fonctions.

    ⚠️ L'événement ``on_function_calls_started`` de Pipecat part dans une tâche à
    part : il peut arriver après les fonctions. D'où l'enveloppe synchrone.
    """

    def est_porte(nom: str) -> bool:
        return bool(llm._function_is_node_transition(nom))

    suivi = SuiviDesTours(est_porte)
    lancer = llm.run_function_calls

    async def run_function_calls(function_calls):
        suivi.enregistrer(function_calls or [])
        return await lancer(function_calls)

    llm.run_function_calls = run_function_calls

    # A1 : ce que la réponse a dit avant ses appels. Trois points d'accroche du
    # service OpenAI de Pipecat, dont Mistral hérite ; absents (autre
    # fournisseur, ou montée de Pipecat qui les a renommés), rien n'est su et la
    # relance reste celle de D40 -- et on le DIT, pour ne pas le découvrir en appel.
    # ⚠️ Tenu par `test_les_points_d_accroche_existent_chez_mistral`.
    if not all(hasattr(llm, nom) for nom in ACCROCHES_A1):
        logger.warning(
            f"[fiche] {type(llm).__name__} sans {', '.join(ACCROCHES_A1)} : "
            "l'agent pourra reparler après une question posée en notant (A1)"
        )
    else:
        traiter = llm._process_context
        pousser = llm._push_llm_text
        emettre = llm._run_or_defer_function_calls

        async def _process_context(context):
            suivi.reponse_commencee()
            return await traiter(context)

        async def _push_llm_text(text):
            suivi.texte_de_la_reponse += text
            return await pousser(text)

        async def _run_or_defer_function_calls(function_calls, **kwargs):
            suivi.appels_emis(function_calls or [])
            return await emettre(function_calls, **kwargs)

        llm._process_context = _process_context
        llm._push_llm_text = _push_llm_text
        llm._run_or_defer_function_calls = _run_or_defer_function_calls
    return suivi


# --- L'outil -----------------------------------------------------------------


def _propriete(champ: ChampFiche) -> dict:
    """Le paramètre de l'outil pour ce champ.

    Chantier correctifs-modules (runs 863, 866 à 868) : les valeurs d'une liste
    fermée sont montrées à qui écrit, depuis la déclaration du champ (« poêle »
    refusé hors liste, jamais redemandé ; l'urgence jamais notée)."""
    description = champ.description or champ.nom
    if champ.chiffres:
        # C1 : le nombre attendu, sous les yeux de qui écrit.
        description = f"{description} Exactement {champ.chiffres} chiffres."
    if not champ.valeurs:
        return {"type": champ.type, "description": description}
    if champ.cumulatif:
        # Lot 7 (A8) : plusieurs valeurs de la liste possibles, elles s'ajoutent.
        description = (
            f"{description} Plusieurs valeurs possibles : elles s'ajoutent les unes aux "
            "autres (une valeur de la liste par ajout)."
        )
    if champ.type != "string":
        # Revue du 28/09 : ``enum`` porte des chaînes ; sur un nombre ou un oui/non,
        # le schéma deviendrait incohérent. La description garde les valeurs.
        return {
            "type": champ.type,
            "description": f"{description} Valeurs permises : {', '.join(champ.valeurs)}.",
        }
    return {
        "type": champ.type,
        "description": f"{description} Valeurs permises : {', '.join(champ.valeurs)}.",
        "enum": list(champ.valeurs),
    }


def schema_outil(reglages: ReglagesFiche) -> FunctionSchema:
    """Un paramètre facultatif par champ de la fiche (D3)."""
    return FunctionSchema(
        name=NOM_OUTIL,
        description=DESCRIPTION_OUTIL,
        properties={champ.nom: _propriete(champ) for champ in reglages.champs_notes},
        required=[],
    )


@dataclass
class Note:
    """Ce qu'une note a fait dans la fiche, champ par champ (plan
    mode-prise-de-notes, lot 2) : la matière de la réponse de l'outil, et des
    notices que l'état de la fiche montre dans les modes sans outil."""

    ecrits: list[str] = field(default_factory=list)
    retenus: dict[str, Any] = field(default_factory=dict)
    refuses: list[dict] = field(default_factory=list)
    a_confirmer: list[dict] = field(default_factory=list)
    a_proposer: list[dict] = field(default_factory=list)


async def noter(
    fiche: Callable[[], dict],
    reglages: ReglagesFiche,
    champs: dict[str, Any],
    *,
    paroles: list[str],
    question: str | None,
    source: str = "outil",
) -> Note:
    """Écrit une note (des champs et leurs valeurs) par le point d'écriture
    unique, puis relit les rues après une commune et relève les codes postaux
    étrangers (C2). Plan mode-prise-de-notes, lot 2 : extrait tel quel du
    gestionnaire de l'outil, pour que l'outil, le post-scriptum et le greffier
    passent par UNE seule copie de ces contrôles. La ``source`` va au journal.

    Lève si un module lève : à l'appelant de ne pas en faire perdre l'appel."""
    note = Note()
    ecrits, retenus, refuses = note.ecrits, note.retenus, note.refuses
    a_confirmer: list[dict] = []
    a_proposer: list[dict] = []
    # C2 : où commence ce que cette note ajoute au journal.
    debut_du_journal = len(fiche().get(CLE_JOURNAL) or [])
    # C2 (relecture du 03/10) : une commune peut redevenir sûre sans être
    # écrite (un oui au code la rend cohérente) ; elle fait relire la rue aussi.
    communes = [c.nom for c in reglages.champs if c.lecteur_effectif == "commune"]
    sures_avant = {
        c for c in communes if ((fiche().get(CLE_ETAT) or {}).get(c) or {}).get("sure")
    }
    # Plusieurs notes d'un même tour : appliquées dans l'ordre d'arrivée,
    # chaque champ seul.
    for champ, valeur in champs.items():
        definition = reglages.par_nom.get(champ)
        if (
            definition is not None
            and definition.copie_de_la_parole
            and reglages.mode == MODE_POST_SCRIPTUM
            and paroles
            # Revue du 08/10 : seulement sur le signe ; une valeur écrite par le
            # modèle (notée en retard, après « oui c'est ça ») est gardée.
            and str(valeur).strip() == "="
        ):
            # Piste de latence : les mots exacts de sa dernière réplique, sans les
            # notes des modules ; le modèle n'a écrit que « = » (ou autre chose).
            dernieres = paroles_sans_notes(paroles[-1:], fiche())
            if dernieres and dernieres[-1].strip():
                valeur = dernieres[-1].strip()
        verdict = ecrire_dans_la_fiche(
            fiche(),
            reglages,
            champ,
            valeur,
            source=source,
            paroles=paroles,
            question=question,
        )
        if verdict.statut == "ecrit":
            ecrits.append(champ)
            if _mots(str(verdict.valeur)) != _mots(str(valeur)):
                # Le module a changé l'écriture (commune, rue, épellation).
                retenus[champ] = verdict.valeur
            if verdict.suite == "a_proposer":
                a_proposer.append(
                    {
                        "champ": champ,
                        "valeur": verdict.valeur,
                        "options": list(verdict.options),
                    }
                )
            elif verdict.suite:
                a_confirmer.append(
                    {
                        "champ": champ,
                        "valeur": verdict.valeur,
                        **({"options": list(verdict.options)} if verdict.options else {}),
                    }
                )
        elif verdict.statut == "refuse":
            refuses.append(
                {"champ": champ, "raison": verdict.raison}
                if verdict.raison not in (_NOMBRE_DE_CHIFFRES, RAISON_CHIFFRES_NON_DITS)
                else {
                    "champ": champ,
                    "raison": verdict.raison,
                    "chiffres_attendus": reglages.par_nom[champ].chiffres,
                }
            )
            if verdict.options:
                a_proposer.append({"champ": champ, "options": list(verdict.options)})
    if source == MODE_GREFFIER:
        # Lot F de greffier-conversation (C6) : le greffier rend la commune avant le code
        # postal, ou le code postal à une passe suivante, et ne réécrit pas une commune
        # inchangée. Une commune non sûre dont le code postal vient d'être écrit est relue.
        for commune in communes:
            paire = _commune_et_code_postal(reglages, commune)
            valeur = fiche().get(commune)
            if (
                paire is None
                or paire[1] not in ecrits
                or _est_vide(valeur)
                or ((fiche().get(CLE_ETAT) or {}).get(commune) or {}).get("sure")
                or commune_recoupee_au_code_postal(valeur, fiche(), reglages, commune) is None
            ):
                continue
            verdict = ecrire_dans_la_fiche(
                fiche(),
                reglages,
                commune,
                valeur,
                source=source,
                paroles=paroles,
                question=question,
            )
            if verdict.statut == "ecrit":
                retenus[commune] = verdict.valeur
                a_confirmer = [c for c in a_confirmer if c["champ"] != commune]
                a_proposer = [p for p in a_proposer if p["champ"] != commune]
                if commune not in ecrits:
                    ecrits.append(commune)
    redevenues_sures = any(
        c not in sures_avant and ((fiche().get(CLE_ETAT) or {}).get(c) or {}).get("sure")
        for c in communes
    )
    if redevenues_sures or any(
        c in reglages.par_nom and reglages.par_nom[c].lecteur_effectif == "commune"
        for c in ecrits
    ):
        # C2 : une commune vient d'être écrite ; la rue notée avant elle
        # est relue dans ses rues, hors de la boucle de l'appel (base).
        a_relire = rues_a_relire(fiche(), reglages)
        trouvees = (
            await asyncio.to_thread(analyser_les_rues, a_relire) if a_relire else []
        )
        for champ, relue in ecrire_les_rues_relues(fiche(), reglages, trouvees).items():
            retenus[champ] = relue
            a_confirmer = [c for c in a_confirmer if c["champ"] != champ]
            if champ not in ecrits:
                ecrits.append(champ)
    # C2 (run 1018) : un code postal étranger à la commune sûre est proposé à
    # la personne, avec les codes de la commune (Q2).
    for releve in codes_postaux_releves(fiche(), debut_du_journal):
        a_confirmer = [c for c in a_confirmer if c["champ"] != releve["champ"]]
        a_proposer = [p for p in a_proposer if p["champ"] != releve["champ"]]
        a_proposer.append(releve)
    # Lot D de greffier-conversation (C3) : seul le critique est à faire confirmer.
    note.a_confirmer = [c for c in a_confirmer if confirmation_critique(reglages, c)]
    note.a_proposer = a_proposer
    # [.mark] l-agent-travaille, L5 (D17): an anticipated action whose fields just landed.
    # Never raises (a note is never lost to an anticipation).
    if ecrits:
        from api.services.integrations.connectors.anticipation import apres_une_note

        apres_une_note(fiche())
    return note


def reponse_de_l_outil(note: Note) -> dict:
    """Le résultat que l'outil rend au modèle pour cette note : statut, détail
    et consignes (D7, A2, C3). Extrait tel quel du gestionnaire (lot 2)."""
    ecrits, retenus, refuses = note.ecrits, note.retenus, note.refuses
    a_confirmer, a_proposer = note.a_confirmer, note.a_proposer
    resultat: dict = {"statut": "note" if ecrits else "rien_note"}
    # A2 (run 832) : une consigne ne remplace plus l'autre. Commune
    # retenue ET adresse à confirmer dans la même note : les deux.
    consignes: list[str] = []
    if ecrits:
        resultat["ecrits"] = ecrits
    if a_confirmer:
        # D7 : c'est le modèle, relancé, qui pose la question.
        ambigu = any("options" in c for c in a_confirmer)
        resultat["statut"] = "ambigu" if ambigu else "a_confirmer"
        resultat["a_confirmer"] = a_confirmer
        consignes.append(CONSIGNE_AMBIGU if ambigu else CONSIGNE_A_CONFIRMER)
    if retenus:
        resultat["ecriture_retenue"] = retenus
        consignes.append(
            f"Pour {', '.join(retenus)} : {CONSIGNE_ECRITURE_RETENUE}"
            if a_confirmer
            else CONSIGNE_ECRITURE_RETENUE
        )
    if a_proposer:
        # C3 (PB6) : les possibilités, à proposer une par une.
        resultat["a_proposer"] = a_proposer
        # Revue du 25/09 : ce qui a été noté reste « note ».
        if resultat["statut"] == "rien_note":
            resultat["statut"] = "a_proposer"
        consignes.append(
            CONSIGNE_A_PROPOSER.format(champs=", ".join(p["champ"] for p in a_proposer))
        )
    proposes = {p["champ"] for p in a_proposer}
    non_dits = [
        r["champ"]
        for r in refuses
        if r["raison"] == "non_dit" and r["champ"] not in proposes
    ]
    if non_dits:
        consignes.append(CONSIGNE_NON_DIT.format(champs=", ".join(non_dits)))
    sans_chiffres = [r["champ"] for r in refuses if r["raison"] == RAISON_CHIFFRES_NON_DITS]
    if sans_chiffres:
        consignes.append(CONSIGNE_CHIFFRES_MANQUANTS.format(champs=", ".join(sans_chiffres)))
    mal_comptes = [r["champ"] for r in refuses if r["raison"] == _NOMBRE_DE_CHIFFRES]
    if mal_comptes:
        consignes.append(
            CONSIGNE_NOMBRE_DE_CHIFFRES.format(champs=", ".join(mal_comptes))
        )
    if consignes:
        resultat["consigne"] = " ".join(consignes)
    if refuses:
        resultat["refuses"] = refuses
    return resultat


def creer_gestionnaire(
    reglages: ReglagesFiche,
    fiche: Callable[[], dict],
    messages: Callable[[], Iterable[dict]],
    suivi: SuiviDesTours | None = None,
):
    async def noter_information(params: FunctionCallParams) -> None:
        try:
            lus = list(messages())
            note = await noter(
                fiche,
                reglages,
                dict(params.arguments or {}),
                paroles=paroles_de_l_appelant(lus),
                # C2 (run 893) : la question à laquelle la personne vient de répondre.
                question=derniere_question(lus),
            )
            resultat = reponse_de_l_outil(note)
        except Exception as erreur:  # noqa: BLE001 -- une note ne coûte jamais l'appel
            logger.error(f"[fiche] {NOM_OUTIL} a échoué : {type(erreur).__name__}")
            resultat = {"statut": "erreur"}
        # Une seule relance par tour : voir l'en-tête du module.
        relance = suivi.relance(params.tool_call_id) if suivi else None
        await params.result_callback(
            resultat,
            properties=None
            if relance is None
            else FunctionCallResultProperties(run_llm=relance),
        )

    return noter_information


# --- Les consignes de mode (plan mode-prise-de-notes, lot 3) ------------------

# D6 : fixé dans le code, jamais réglable. Celui du rejeu du 04/10 (128 tours sur 128).
SEPARATEUR = "|||"
DEBUT_PRISE_DE_NOTES, FIN_PRISE_DE_NOTES = "<prise_de_notes>", "</prise_de_notes>"

# La consigne du rejeu du 04/10 (`agents/nuances-de-feu/essais/2026-10-04-voie-b-post-scriptum`),
# reprise au mot, plus ce que l'outil disait déjà au modèle (écrire tel que dit,
# NOTE_DESCRIPTIONS). ⛔ Aucun mot de métier : les champs viennent de la fiche de l'agent.
CONSIGNE_POST_SCRIPTUM = (
    "# Ta réponse, à chaque tour : deux parties, toujours dans cet ordre\n"
    "1. Ce que tu dis à la personne : une ou deux phrases parlées, comme "
    "d'habitude. Rien d'autre.\n"
    "2. À la ligne, le séparateur {separateur} seul, puis ta note : un objet JSON "
    "dont les clés sont des noms de champs ci-dessous et les valeurs ce que la "
    "personne vient de dire ou de corriger DANS CE TOUR (ou plus tôt, si ça manque "
    "encore à la fiche). S'il n'y a rien à noter, écris {{}} après le séparateur.\n"
    "Jamais de JSON ni de nom de champ avant le séparateur. Jamais de texte après "
    "la note. La note n'est pas lue à la personne. Écris chaque valeur telle que la "
    "personne l'a dite, sans rien compléter ni inventer.\n\n"
    "# Les champs de la fiche\n"
    "{champs}\n"
    "{note_descriptions}"
)

# Plan postscriptum-note-d-abord (S1) : la note AVANT la phrase. La voix attend la
# fin de la note ; la phrase s'écrit en sachant ce qui vient d'être noté (cause du
# banc du 07/10 : la question était choisie sur la fiche d'avant le tour).
CONSIGNE_POST_SCRIPTUM_NOTE_D_ABORD = (
    "# Ta réponse, à chaque tour : ta note d'abord, puis ta phrase\n"
    "1. Ta note, en premier : un objet JSON sur une seule ligne, sans bloc de code, "
    "dont les clés sont des noms de champs ci-dessous. Tu y écris tout ce que la dernière réplique de la personne apporte "
    "à la fiche : ce qu'elle donne, ce qu'elle corrige, et ce qu'elle confirme (à un "
    "« oui » sur une proposition, ou sur une valeur que la fiche montre « à "
    "confirmer », cette valeur, en entier). "
    "Une information se note dans la réplique où elle est dite, même si tu vas la "
    "relire ou la faire confirmer ensuite : la relecture vient après la note, jamais "
    "à sa place. Tu n'attends jamais la fin d'une étape pour noter. Ce qu'elle a dit "
    "plus tôt et qui manque encore à la fiche s'écrit aussi ; ce que la fiche porte "
    "déjà et qui n'a pas changé ne se réécrit jamais (ta note est courte : seulement "
    "ce qui change). {{}} seulement quand sa "
    "réplique n'apporte rien à la fiche.\n"
    "2. À la ligne, le séparateur {separateur} seul, puis ce que tu dis à la "
    "personne : une ou deux phrases parlées. Ta phrase s'écrit comme si ta note "
    "était déjà dans la fiche : ce que tu viens de noter est acquis, et ce que la "
    "personne vient de faire (donner, épeler, relire, confirmer) est fait. Tu ne le "
    "redemandes pas ; tu ne le fais confirmer que si une consigne de l'étape le "
    "demande.\n"
    "Jamais de JSON, de nom de champ ni de commentaire entre parenthèses après le "
    "séparateur : tout ce qui le suit est dit à voix haute. La note n'est pas lue à "
    "la personne. Écris chaque valeur telle que la personne l'a dite, sans rien "
    "compléter ni inventer.\n\n"
    "# Les champs de la fiche\n"
    "{champs}\n"
    "{note_descriptions}"
)


# Piste de latence : un champ que le code recopie des mots de l'appelant.
COPIE_DE_LA_PAROLE = (
    ' (pour ce champ, écris seulement "=" : le code recopie les mots exacts de sa '
    "réplique)"
)

# Règle de standardisation (Evan, 08/10) : un champ cumulatif (D7) s'allonge,
# chaque note s'ajoute ; en note d'abord, le modèle n'écrit que ce qui s'ajoute
# (une note plus courte avant la voix). Vaut pour tout champ cumulatif.
CUMULATIF_EN_POST_SCRIPTUM = (
    " (champ cumulatif : ta note s'ajoute à ce qui est déjà noté ; écris seulement "
    "ce qui est nouveau, jamais ce qui y est déjà)"
)


# Plan mode-prise-de-notes, partie 2 : ce que l'agent sait du greffier. Il ne
# note rien et n'appelle rien pour la fiche ; il voit ce qui est écrit (état).
CONSIGNE_AGENT_DU_GREFFIER = (
    "La fiche de l'appel est tenue à côté de toi par un greffier, qui écoute la "
    "conversation : tu ne notes rien toi-même et tu n'appelles aucun outil pour la "
    "remplir. Tu parles. Ce qui est déjà écrit dans la fiche t'est montré, avec ce "
    "qu'il faut faire confirmer à la personne."
)

# Une seule voix (V10) : en mode « fin d'appel » il n'y a pas de greffier ; la fiche est relevée par le code à la fin de l'appel.
CONSIGNE_AGENT_FIN_D_APPEL = (
    "La fiche de l'appel est relevée par le code à la fin de l'appel : tu ne notes rien toi-même et tu n'appelles aucun outil "
    "pour la remplir. Tu parles."
)


def consigne_du_mode(reglages: ReglagesFiche | None) -> str | None:
    """D3 : le bloc que le CODE ajoute à la fin du prompt système selon le mode,
    pour que les prompts de l'agent restent neutres (« tu le notes »). Calculé à
    chaque étape, jamais enregistré : rien à retirer en revenant à l'outil, et
    fixe pendant l'appel (le début de la requête ne bouge pas, cache intact).

    Outil : rien (le comportement d'avant, la description de l'outil suffit).
    Greffier : la fiche est tenue à côté de l'agent, il parle seulement.
    Greffier, parcours lisible (lot 4 ter de repliques-coupees) : rien. L'agent n'a aucun
    outil de note et le message « Fiche de l'appel » dit déjà qu'elle est tenue par le
    greffier : le bloc répétait ce que la situation dit."""
    if reglages is not None and reglages.mode == MODE_GREFFIER:
        if reglages.parcours_lisible:
            return None
        consigne = CONSIGNE_AGENT_FIN_D_APPEL if reglages.sans_greffier else CONSIGNE_AGENT_DU_GREFFIER
        return "\n".join([DEBUT_PRISE_DE_NOTES, consigne, FIN_PRISE_DE_NOTES])
    if reglages is None or reglages.mode != MODE_POST_SCRIPTUM:
        return None
    champs = "\n".join(
        f"- {champ.nom} : {_propriete(champ)['description']}"
        + (COPIE_DE_LA_PAROLE if champ.copie_de_la_parole else "")
        + (
            CUMULATIF_EN_POST_SCRIPTUM
            if champ.cumulatif and reglages.note_d_abord
            else ""
        )
        for champ in reglages.champs
    )
    consigne = (
        CONSIGNE_POST_SCRIPTUM_NOTE_D_ABORD
        if reglages.note_d_abord
        else CONSIGNE_POST_SCRIPTUM
    )
    if reglages.note_d_abord and reglages.portes_dans_la_reponse:
        # Une porte prise : sa ligne « → » d'abord, puis la note (Q1).
        consigne = consigne.replace(
            "1. Ta note, en premier",
            "0. Si tu prends une porte, sa ligne « → » vient tout en haut (voir les "
            "portes plus bas).\n1. Puis ta note",
            1,
        )
    return "\n".join(
        [
            DEBUT_PRISE_DE_NOTES,
            consigne.format(
                separateur=SEPARATEUR,
                champs=champs,
                # Lot 11 (F-9) : la règle du refus et de l'ignorance, comme le greffier et l'outil.
                note_descriptions=NOTE_DESCRIPTIONS + "\n" + REGLE_REFUS_ET_IGNORANCE,
            ),
            FIN_PRISE_DE_NOTES,
        ]
    )


@dataclass
class Notices:
    """D4 : dans un mode sans outil, ce que la dernière note demande au modèle
    (à confirmer, à proposer, refusé), montré au tour suivant par l'état de la
    fiche. Chaque note remplace la précédente ; une réponse sans note l'efface."""

    derniere: dict | None = None

    def retenir(self, note: Note | None) -> None:
        self.derniere = reponse_de_l_outil(note) if note is not None else None


# Ce que l'outil rend au modèle et qui lui demande quelque chose : les mêmes clés,
# les mêmes consignes (D4). « statut » et « ecrits » sont déjà dits par l'état.
CLES_DES_NOTICES = ("a_confirmer", "ecriture_retenue", "a_proposer", "refuses", "consigne")


ENTETE_NOTICES = "Retour de ta dernière note : "
# Partie 2 : en mode greffier, ce n'est pas l'agent qui a noté.
ENTETE_NOTICES_GREFFIER = "Retour de la dernière note du greffier : "


def _ligne_des_notices(
    notices: Notices | None, entete: str = ENTETE_NOTICES
) -> str | None:
    if notices is None or not notices.derniere:
        return None
    retour = {c: notices.derniere[c] for c in CLES_DES_NOTICES if c in notices.derniere}
    if not retour:
        return None
    return entete + json.dumps(retour, ensure_ascii=False)


# Le délai laissé aux notes encore en cours (post-scriptum, greffier) avant la
# passe de fin. Le greffier attend la réponse d'un second modèle : plus long.
DELAI_DES_NOTES_EN_COURS = 3.0
DELAI_DU_GREFFIER = 15.0


def delai_des_notes(reglages: ReglagesFiche | None) -> float:
    """Combien attendre les notes encore en cours, selon le mode joué."""
    if reglages is not None and reglages.mode == MODE_GREFFIER and not reglages.sans_greffier:
        return DELAI_DU_GREFFIER
    return DELAI_DES_NOTES_EN_COURS


async def attendre_les_notes(
    notes_en_cours: set[asyncio.Task], delai: float = DELAI_DES_NOTES_EN_COURS
) -> None:
    """Avant la passe de fin : laisser finir une note encore en cours, au plus
    ``delai``. Rien n'est annulé (relecture du 04/10) : une note plus lente
    finit après la passe, qui ne remplit que les champs vides."""
    en_cours = [t for t in notes_en_cours if not t.done()]
    if not en_cours:
        return
    _, restantes = await asyncio.wait(en_cours, timeout=delai)
    if restantes:
        logger.warning(
            "[fiche] note encore en cours : la passe de fin part sans l'attendre, "
            "la note finira après elle"
        )


def brancher_noter_information(
    reglages: ReglagesFiche,
    llm: Any,
    fiche: Callable[[], dict],
    messages: Callable[[], Iterable[dict]],
    suivi: SuiviDesTours | None = None,
) -> FunctionSchema:
    """Enregistre le gestionnaire auprès du modèle et rend le schéma à proposer."""
    llm.register_function(
        NOM_OUTIL, creer_gestionnaire(reglages, fiche, messages, suivi)
    )
    return schema_outil(reglages)


# --- Montrer la fiche au modèle (D14, D43) -----------------------------------

ENTETE_ETAT = (
    "[Fiche de l'appel : pour toi seulement, tu ne la lis jamais à voix haute. "
    "Elle se remplit par noter_information.]"
)
# Plan mode-prise-de-notes, lot 3 : « par noter_information » n'est vrai qu'en mode outil.
ENTETE_ETAT_POST_SCRIPTUM = (
    "[Fiche de l'appel : pour toi seulement, tu ne la lis jamais à voix haute. "
    f"Elle se remplit par tes notes après {SEPARATEUR}.]"
)


ENTETE_ETAT_GREFFIER = (
    "[Fiche de l'appel : pour toi seulement, tu ne la lis jamais à voix haute. "
    "Elle est tenue par le greffier.]"
)


ENTETE_ETAT_FIN_D_APPEL = (
    "[Fiche de l'appel : pour toi seulement, tu ne la lis jamais à voix haute. "
    "Elle est relevée par le code à la fin de l'appel.]"
)


ENTETE_ETAT_NOTE_D_ABORD = (
    "[Fiche de l'appel : pour toi seulement, tu ne la lis jamais à voix haute. "
    f"Elle se remplit par tes notes, écrites avant {SEPARATEUR}. Elle montre ce qui "
    "était noté AVANT la dernière réplique de la personne : ce que cette réplique "
    "contient n'y est pas encore, c'est ta note qui l'y met.]"
)
# S1 : le retour d'une note arrive au tour suivant, sa phrase déjà dite.
ENTETE_NOTICES_NOTE_D_ABORD = (
    "Retour de ta note précédente (ta phrase était déjà dite ; n'en tiens compte "
    "que si c'est encore utile) : "
)


def entete_etat(reglages: ReglagesFiche) -> str:
    if reglages.note_d_abord:
        return ENTETE_ETAT_NOTE_D_ABORD
    if reglages.mode == MODE_POST_SCRIPTUM:
        return ENTETE_ETAT_POST_SCRIPTUM
    if reglages.mode == MODE_GREFFIER:
        return ENTETE_ETAT_FIN_D_APPEL if reglages.sans_greffier else ENTETE_ETAT_GREFFIER
    return ENTETE_ETAT


LONGUEUR_MAX_VALEUR = 120


def _abregee(valeur: Any) -> str:
    texte = " ".join(str(valeur).split())
    if len(texte) > LONGUEUR_MAX_VALEUR:
        texte = texte[: LONGUEUR_MAX_VALEUR - 1].rstrip() + "…"
    return f"« {texte} »"


# Un numéro de téléphone français tel que la fiche l'écrit : 0 puis 9 chiffres,
# espaces ou points permis. Une référence « F0612345678 » n'en est pas un.
_TELEPHONE = re.compile(r"0[1-9](?:[ .]?\d){8}")


def _chiffres(valeur: Any) -> str:
    return "".join(c for c in str(valeur) if c.isdigit())


def _par_paires(chiffres: str) -> str:
    return " ".join(chiffres[i : i + 2] for i in range(0, len(chiffres), 2))


def numeros_en_conflit(reglages: ReglagesFiche, fiche: dict) -> list[tuple[str, str]]:
    """A8 (run 837) : les champs qui gardent un numéro de téléphone différent du
    DERNIER numéro que la personne a dicté, selon le module des nombres :
    [(champ, dernier numéro dicté)].

    Au run 837, la personne corrige « soixante-huit » en « soixante-dix-huit »,
    l'agent relit le bon numéro… et ne le note jamais : la fiche sort fausse.

    Resserré par la revue du 25/09 : seul compte un champ qui tient un numéro
    de téléphone, et qui est UN numéro dicté plus tôt. Deux champs téléphone
    remplis (fixe et portable) : on ne sait pas lequel corriger, rien n'est dit.
    Une référence ou une facture à dix chiffres n'est pas un téléphone.
    """
    dictes = [
        _chiffres(t.get("ecrit"))
        for t in fiche.get(TRACE_NOMBRES) or []
        if t.get("type") == "telephone"
    ]
    dictes = [d for d in dictes if len(d) == 10]
    if not dictes:
        return []
    dernier, anciens = dictes[-1], set(dictes[:-1])
    telephones = [
        (champ.nom, _chiffres(fiche[champ.nom]))
        for champ in reglages.champs
        if _TELEPHONE.fullmatch(str(fiche.get(champ.nom) or "").strip())
    ]
    if len(telephones) != 1:
        return []
    champ, chiffres = telephones[0]
    if chiffres != dernier and chiffres in anciens:
        return [(champ, dernier)]
    return []


# Les étiquettes des lignes du bloc de fiche que le code écrit au modèle. Une seule écriture, lue aussi
# par le filtre de la voix (``etiquettes_du_bloc``) : un modèle qui imite le bloc ne le fait pas lire.
LIBELLE_NOTE = "Noté : "
LIBELLE_A_CONFIRMER = "À confirmer : "
LIBELLE_ATTENTION = "Attention : "


def etiquettes_du_bloc() -> tuple[str, ...]:
    """correctifs-apres-banc-v4, lot 2 (6.5) : les étiquettes des lignes internes que le code montre au
    modèle (bloc de fiche, lignes « Déjà connu » et « Encore attendu », note de passation), sans
    leur « : ». Lues dans les constantes qui servent à ÉCRIRE ces lignes, jamais recopiées."""
    from api.services.groupe import notes

    ecrites = (
        LIBELLE_NOTE,
        LIBELLE_A_CONFIRMER,
        LIBELLE_ATTENTION,
        notes.LIBELLE_CONNU,
        notes.LIBELLE_ATTENDU,
        notes.LIBELLE_MOTIF,
        notes.LIBELLE_FAIT,
        notes.LIBELLE_ATTENTE,
    )
    return tuple(dict.fromkeys(e.strip().rstrip(":").strip() for e in ecrites))


def etat_de_la_fiche(
    reglages: ReglagesFiche,
    fiche: dict,
    notices: Notices | None = None,
    parole: str | None = None,
) -> str | None:
    """Ce que le modèle a déjà, sûr ou à faire confirmer, dans l'ordre des
    champs de la fiche. ``None`` tant que rien n'est noté.

    Plan mode-prise-de-notes (D4) : sans outil, la note est vérifiée APRÈS que
    la phrase est partie ; ce que la vérification demande (``notices``) est donc
    montré ici, au tour suivant, avec les consignes que l'outil aurait rendues.

    ⛔ Pas de liste de ce qui manque (A7, run 835) : sous les yeux de l'accueil,
    « Manque : numero_dicte, commune… » s'est lu comme une liste de questions,
    et l'accueil a mené tout l'appel. Ce qu'une étape demande reste à son prompt.
    """
    etat = fiche.get(CLE_ETAT) or {}
    notes, a_confirmer = [], []
    for champ in reglages.champs:
        valeur = fiche.get(champ.nom)
        if _est_vide(valeur):
            continue
        if est_une_liste_cumulative(champ):
            # Lot 7 (K9) : « rend ce champ comme une liste à qui la lit ».
            ligne = f"{champ.nom} = [{', '.join(valeurs_d_une_liste(valeur))}]"
        else:
            ligne = f"{champ.nom} = {_abregee(_forme_lisible(reglages, champ, valeur))}"
        # Une valeur sans état n'a pas été écrite par la fiche : on ne la dit
        # pas sûre. Lot D de greffier-conversation (C3) : une valeur non sûre qui
        # n'est pas critique est montrée notée (telle qu'entendue), sans question.
        etat_du_champ = etat.get(champ.nom) or {}
        if etat_du_champ.get("sure") or not a_faire_confirmer(
            reglages, champ.nom, etat_du_champ
        ):
            notes.append(ligne)
        else:
            a_confirmer.append(ligne)
    retour = _ligne_des_notices(
        notices,
        ENTETE_NOTICES_GREFFIER
        if reglages.mode == MODE_GREFFIER and not reglages.sans_greffier
        else ENTETE_NOTICES_NOTE_D_ABORD
        if reglages.note_d_abord
        else ENTETE_NOTICES,
    )
    # [.mark] Lot 17 : les demandes déjà closes de l'appel, en lecture (rien sans passation).
    from api.services.fiche.demandes import lignes_pour_le_modele

    closes = lignes_pour_le_modele(fiche)
    if not (notes or a_confirmer or retour or closes):
        return None
    lignes = [entete_etat(reglages)]
    if notes:
        lignes.append(LIBELLE_NOTE + " ; ".join(notes))
    if a_confirmer:
        lignes.append(LIBELLE_A_CONFIRMER + " ; ".join(a_confirmer))
    lignes.extend(closes)
    for champ, dernier in numeros_en_conflit(reglages, fiche):
        lignes.append(
            f"{LIBELLE_ATTENTION}le dernier numéro dicté par la personne est "
            f"{_par_paires(dernier)}, la fiche a un autre numéro dans {champ}. "
            "Si c'est une correction, note le nouveau numéro."
        )
    if retour:
        lignes.append(retour)
    if reglages.mode == MODE_GREFFIER and not reglages.sans_greffier:
        lignes.extend(
            _confirmations_du_greffier(reglages, fiche, a_confirmer, retour, parole)
        )
    return "\n".join(lignes)


# courriel-confirmation (run 1144, 14/10, mode greffier) : l'adresse lue avec un doute
# était juste dans la fiche, « à confirmer », mais l'agent n'a rien fait confirmer.
# Le greffier écrit APRÈS la réponse du tour : sa consigne arrivait un tour trop tard,
# l'agent avait déjà pris sa porte ; puis une passe vide l'effaçait.
CONSIGNE_EPELLATION_DOUTEUSE = (
    "À faire confirmer maintenant, avant de prendre une porte : la personne vient "
    "d'épeler « {epele} ». Relis-le-lui et demande si c'est bien ça."
)


def _epellations_douteuses_du_tour(fiche: dict) -> list[str]:
    """Ce que le lecteur a épelé AU TOUR MÊME avec un doute (ou un domaine proche d'un
    connu), dans l'ordre dit. Un terme du lexique épelé est déjà fixé : jamais relu."""
    tour = fiche.get(CLE_TOUR)
    if not tour:
        return []
    return list(
        dict.fromkeys(
            str(t["epele"])
            for t in reversed(_entrees(fiche, TRACE_EPELLATIONS))
            if t.get("tour") == tour
            and t.get("epele")
            and not t.get("terme_du_lexique")
            and (t.get("doutes") or t.get("domaine_proche"))
        )
    )


def _a_confirmer_depuis_peu(reglages: ReglagesFiche, fiche: dict) -> bool:
    """Un champ que l'agent doit faire confirmer, écrit à ce tour ou au précédent.
    Borné (relecture) : un « oui » que le code ne reconnaît pas ne fait pas redemander
    à chaque tour jusqu'à la fin de l'appel."""
    tour = fiche.get(CLE_TOUR)
    if not tour:
        return False
    etat = fiche.get(CLE_ETAT) or {}
    for champ in reglages.champs:
        etat_du_champ = etat.get(champ.nom) or {}
        if (
            _est_vide(fiche.get(champ.nom))
            or etat_du_champ.get("sure")
            or not a_faire_confirmer(reglages, champ.nom, etat_du_champ)
        ):
            continue
        note = _derniere_note(fiche, champ.nom)
        if note and note.get("suite") and note.get("tour") in (tour, tour - 1):
            return True
    return False


def confirmation_en_attente(reglages: ReglagesFiche, fiche: dict) -> bool:
    """Mode greffier : l'agent a quelque chose à faire confirmer maintenant. Le souffle
    de l'étape ne dit alors pas « prends ta porte » (relecture : au run 1144, la porte
    a été prise sans confirmation)."""
    return reglages.mode == MODE_GREFFIER and not reglages.sans_greffier and bool(
        _epellations_douteuses_du_tour(fiche) or _a_confirmer_depuis_peu(reglages, fiche)
    )


def _confirmations_du_greffier(
    reglages: ReglagesFiche,
    fiche: dict,
    a_confirmer: list[str],
    retour: str | None,
    parole: str | None,
) -> list[str]:
    """Mode greffier seulement. ① Au tour même, ce que le lecteur a lu avec un doute :
    le code le sait avant que l'agent réponde. ② La consigne de confirmation, gardée
    quand la dernière passe du greffier n'a rien noté (elle effaçait la notice), mais
    seulement pour un champ écrit depuis peu, et jamais quand la personne vient de dire
    oui (le greffier ne l'a pas encore écrit sûr : l'agent redemanderait)."""
    lignes = [
        CONSIGNE_EPELLATION_DOUTEUSE.format(epele=epele)
        for epele in _epellations_douteuses_du_tour(fiche)
        if not any(f"« {epele} »" in ligne for ligne in a_confirmer)
    ]
    if (
        a_confirmer
        and not retour
        and not (parole and est_un_oui(parole))
        and _a_confirmer_depuis_peu(reglages, fiche)
    ):
        lignes.append(CONSIGNE_A_CONFIRMER)
    return lignes


# Lot C de greffier-conversation (C2) : une suggestion comme les autres souffles.
# fiabilite-orchestration, lot 2 (C4) : raccourci. (La consigne « suggestion » qui l'accompagnait est supprimée au lot 6 de la partie 1, G05.)
SOUFFLE_ETAPE_COMPLETE = (
    "Tout ce que cette étape demande est déjà obtenu : prends ta porte."
)
# Chantier Partie 1, lot 6 (G05) : la consigne qui disait des lignes du code qu'elles sont « des suggestions » est supprimée ; un fait du code
# est un fait (méthode § 5 : l'état injecté est la moitié du contrat).


def souffle_de_l_etape(
    reglages: ReglagesFiche,
    fiche: dict,
    champs_etape: Iterable[str],
    a_des_portes: bool = True,
) -> str | None:
    """Lot E d'agent-leger-greffier (P1, D7) : les champs manquants de l'étape, dans son
    ordre de priorité (fiabilite-orchestration, lot 2 : tous, « Encore attendu : … ») ; ``None`` sans étiquettes ou
    case éteinte. Chantier greffier-conversation, lot C (C2, D4) : quand TOUT ce que
    l'étape demande est obtenu, le souffle le dit (« prends ta porte ») au lieu de se
    taire : l'agent ne récite plus et ne pose plus dans l'étape les questions d'une autre.

    ⛔ Une suggestion, jamais un ordre (Evan, 09/10) : la conversation passe avant.
    ⛔ Pas la liste de tout ce qui manque (A7, run 835) : seulement l'étape en cours.
    Ce qu'un module a déjà lu au tour même (traces sûres) compte comme obtenu : en
    mode greffier la fiche a un tour de retard, et le modèle redemanderait."""
    if not reglages.etiquettes:
        return None
    from api.services.fiche.traces import valeurs_des_traces
    from api.services.groupe.notes import ligne_encore_attendu

    lues = valeurs_des_traces(reglages, fiche)
    connus = reglages.par_nom
    de_l_etape = [nom for nom in champs_etape if nom in connus]
    if not de_l_etape:
        return None
    # fiabilite-orchestration, lot 2 (F9) : « Encore attendu : … », toute la liste manquante, au
    # format de « Déjà connu » (la consigne « suggestion » est écrite une fois dans le prompt, C4).
    attendu = ligne_encore_attendu(reglages, fiche, de_l_etape, lues)
    if attendu:
        return attendu
    # Revue du 13/10 : jamais « prends ta porte » dans une étape qui n'en a pas.
    # courriel-confirmation : ni quand l'agent a quelque chose à faire confirmer.
    if not a_des_portes or confirmation_en_attente(reglages, fiche):
        return None
    return SOUFFLE_ETAPE_COMPLETE


CLE_FICHE_FORME_COURTE = "fiche_forme_courte"
# agent-facon-tala (C8) : l'en-tête du bloc en forme courte (il garde le début que ``DEBUT_ENTETE_FICHE`` retire si le modèle le recopie).
ENTETE_ETAT_COURT = "[Fiche de l'appel : pour toi seulement.]"
ENTETE_INDICES_COURT = "Lu par nos modules dans sa dernière réplique : "


def en_forme_courte(texte: str | None) -> str | None:
    """agent-facon-tala (C8) : le bloc de l'état sans les consignes que les prompts au gabarit de Tala portent eux-mêmes
    (« ne redemande pas », « fais alors choisir », « elle est tenue par le greffier… ») : l'en-tête et l'en-tête des indices
    sont réduits, les lignes de données (Noté, À confirmer, Encore attendu, Déjà connu) restent telles quelles. Le texte du
    bloc d'avant n'est touché que par la case de l'agent. ⛔ Ne lève jamais."""
    try:
        if not texte:
            return texte
        from api.services.workflow import indices_des_modules as indices

        for long in (
            ENTETE_ETAT,
            ENTETE_ETAT_POST_SCRIPTUM,
            ENTETE_ETAT_GREFFIER,
            ENTETE_ETAT_FIN_D_APPEL,
            ENTETE_ETAT_NOTE_D_ABORD,
        ):
            texte = texte.replace(long, ENTETE_ETAT_COURT)
        for long in (indices.ENTETE_INDICES, indices.ENTETE_INDICES_GREFFIER):
            texte = texte.replace(long, ENTETE_INDICES_COURT)
        return texte
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[fiche] forme courte non appliquée : {type(erreur).__name__}")
        return texte


def etat_avec_les_indices(
    reglages: ReglagesFiche,
    fiche: dict,
    notices: Notices | None,
    messages: Iterable[dict],
    champs_etape: Iterable[str] = (),
    a_des_portes: bool = True,
    sorties: Iterable[tuple[str, Any]] = (),
    courte: bool = False,
) -> str | None:
    """L'état de la fiche, plus (S2, case allumée) les indices des modules sur la
    dernière parole de l'appelant. Les indices seuls suffisent à montrer l'état.
    Lot E d'agent-leger-greffier : plus, case allumée, le souffle de l'étape."""
    from api.services.workflow.indices_des_modules import indices_des_modules

    champs_etape = tuple(champs_etape or ())

    parole = next(
        (
            m.get("content")
            for m in reversed(list(messages))
            if m.get("role") == "user"
            and isinstance(m.get("content"), str)
            and not est_la_note_de_passation(m)
        ),
        None,
    )
    texte = etat_de_la_fiche(reglages, fiche, notices, parole)
    souffle = souffle_de_l_etape(reglages, fiche, champs_etape, a_des_portes)
    if souffle:
        texte = f"{texte or entete_etat(reglages)}\n{souffle}"
    # D4 (orchestrateur-trois-cerveaux) : la ligne « Déjà connu », juste après le souffle (son
    # complément), pour tout agent qui allume la case. Jamais la valeur, seulement les noms.
    if reglages.deja_connu:
        from api.services.fiche.traces import valeurs_des_traces
        from api.services.groupe.notes import ligne_deja_connu

        connu = ligne_deja_connu(
            reglages, fiche, champs_etape, valeurs_des_traces(reglages, fiche)
        )
        if connu:
            texte = f"{texte or entete_etat(reglages)}\n{connu}"
    # fiabilite-de-la-conversation, lot C (C2) : sous chaque sortie vers une étape du même agent, la première chose
    # qui manque là-bas (même case que « Encore attendu »).
    from api.services.workflow.sorties_de_l_etape import lignes_des_sorties

    for ligne in lignes_des_sorties(reglages, fiche, sorties):
        texte = f"{texte or entete_etat(reglages)}\n{ligne}"
    indices = indices_des_modules(reglages, parole, fiche, fiche.get(CLE_TOUR))
    if indices:
        texte = f"{texte or entete_etat(reglages)}\n{indices}"
    # fiabilite-de-la-conversation, lot C (C4) : « il manque des chiffres », au tour même (les traces des nombres du
    # tour), sans attendre la note du greffier.
    from api.services.workflow.indices_des_modules import consigne_chiffres_manquants

    chiffres = consigne_chiffres_manquants(
        reglages, fiche, fiche.get(CLE_TOUR), (notices.derniere if notices is not None else None), champs_etape
    )
    if chiffres:
        texte = f"{texte or entete_etat(reglages)}\n{chiffres}"
    return en_forme_courte(texte) if courte else texte


def inserer_l_etat(messages: list, texte: str) -> list:
    """D43 : juste avant la dernière parole de l'appelant, dans une COPIE de la
    liste. Sans parole de l'appelant (l'accueil), rien n'est ajouté."""
    for i in range(len(messages) - 1, -1, -1):
        if messages[i].get("role") == "user" and not est_la_note_de_passation(messages[i]):
            return [*messages[:i], {"role": "user", "content": texte}, *messages[i:]]
    return messages


def montrer_la_fiche(
    llm: Any,
    reglages: ReglagesFiche,
    fiche: Callable[[], dict],
    notices: Notices | None = None,
    champs_etape: Callable[[], Iterable[str]] | None = None,
    a_des_portes: Callable[[], bool] | None = None,
    sorties: Callable[[], Iterable[tuple[str, Any]]] | None = None,
    forme_courte: Callable[[], bool] | None = None,
) -> bool:
    """Ajoute l'état de la fiche à chaque requête de CONVERSATION du modèle.

    🔑 Rien n'entre dans l'historique ni dans le prompt système (D14, T6.2) :
    l'état est calculé à la requête, sur la fiche du moment (T6.1), puis oublié.
    Le début de la requête ne change donc pas, et le cache le sert toujours.

    ⚠️ Les relectures hors conversation (balayage, extraction) passent par le
    même constructeur de requête sur le même objet : seule une requête née de
    ``get_chat_completions`` est marquée, par une variable de contexte propre à
    la tâche en cours.
    """
    def etat_pour(messages: Iterable[dict]) -> str | None:
        # Chantier Partie 1, lot 6 (G04, Q17) : une étape qui porte la fiche a UN bloc d'état, celui du connecteur, dans l'instruction système
        # (``etat_des_connecteurs``) ; la fiche de l'appel n'y est montrée ni comme une parole de la personne, ni en second bloc.
        from api.services.workflow.parole_de_la_fiche import porte_la_fiche

        if porte_la_fiche(fiche()):
            return None
        return etat_avec_les_indices(
            reglages,
            fiche(),
            notices,
            messages,
            champs_etape() if champs_etape else (),
            a_des_portes() if a_des_portes else True,
            sorties() if sorties else (),
            # agent-facon-tala (C8) : la case « fiche courte » de l'agent qui parle, lue à chaque requête.
            bool(forme_courte()) if forme_courte else False,
        )

    if not (
        hasattr(llm, "get_chat_completions")
        and hasattr(llm, "build_chat_completion_params")
    ):
        # [.mark] figeage-v12 (D4) : une autre famille (service Pipecat générique, sans requête de chat completions) garde le
        # constructeur de l'état, retrouvé par le processeur posé autour du cerveau (``fiche_dans_le_systeme``) : son
        # instruction système se compose par l'API de Pipecat. Un service qui n'a pas non plus cette composition n'est pas
        # touché (contrat de ``test_un_service_sans_requete_de_conversation_n_est_pas_touche``).
        if hasattr(llm, "_compose_system_instruction"):
            setattr(llm, "_mark_etat_de_la_fiche", etat_pour)
        logger.warning(
            "[fiche] service sans requête de conversation : fiche non montrée"
        )
        return False
    # [.mark] figeage-v12 (D4) : le constructeur du texte de l'état, quelle que soit la famille du service.
    setattr(llm, "_mark_etat_de_la_fiche", etat_pour)
    en_conversation: ContextVar[bool] = ContextVar(
        "fiche_en_conversation", default=False
    )
    obtenir = llm.get_chat_completions
    construire = llm.build_chat_completion_params

    async def get_chat_completions(context):
        jeton = en_conversation.set(True)
        try:
            return await obtenir(context)
        finally:
            en_conversation.reset(jeton)

    def build_chat_completion_params(params_from_context):
        params = construire(params_from_context)
        # figeage-v12 (D4) : case « fiche dans le système » allumée et bloc rangé pour CETTE requête : l'état est déjà dans
        # l'instruction système, il n'est pas répété comme un message de la personne.
        if en_conversation.get() and not getattr(llm, "_mark_fiche_en_systeme", False):
            try:
                # Lot 1 d'orchestrateur-trois-cerveaux : l'API Responses range la conversation
                # dans ``input`` (mêmes éléments rôle + contenu) ; chat completions, dans ``messages``.
                cle = "messages" if "messages" in params else "input"
                texte = etat_pour(params[cle])
                if texte:
                    params[cle] = inserer_l_etat(list(params[cle]), texte)
            except Exception as erreur:  # noqa: BLE001 -- l'état ne coûte jamais l'appel
                logger.error(f"[fiche] état non montré : {type(erreur).__name__}")
        return params

    llm.get_chat_completions = get_chat_completions
    llm.build_chat_completion_params = build_chat_completion_params
    # agent-facon-tala (C8) : la trace photographie la requête par-dessus cette enveloppe, même posée après elle.
    from api.services.pipecat.trace_modele import remettre_la_trace_en_dernier

    remettre_la_trace_en_dernier(llm)
    return True
