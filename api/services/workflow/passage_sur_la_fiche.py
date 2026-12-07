"""[.mark] passages-fiables, lot A : le passage d'étape sur la fiche.

Le petit modèle qui parle décide mal seul d'un passage d'étape (il en saute ou en double une sur trois). Ici le **code**
passe quand la fiche le permet, à la manière de Retell (des conditions sur des variables, sans modèle, d'abord) :

- une étape de **collecte** passe quand tous ses champs sont obtenus et que rien n'est « à confirmer » ;
- une porte peut porter une **condition sur la fiche** : « étape complète » ou « champ = valeur » (« refusé » compris) ;
  les conditions sont lues dans l'ordre de l'écran, la première vraie gagne.

Réglages dans le JSON de l'étape (``qui_decide_du_passage``, ``moment_du_passage``, ``delai_du_passage``) et de la porte
(``condition_sur_la_fiche``), aucune migration. ``agent`` (le défaut) = comportement d'avant, à l'octet : ni condition
lue, ni crochet posé. Une étape de collecte dont une porte n'a pas de condition donne « étape complète » à la
**première** porte sans condition seulement (prudence : une porte de sortie ou de refus n'est jamais prise d'elle-même).

Ce module ne décide pas **quand** : c'est le décideur de fin de tour (``decideur_de_fin_de_tour.py``) qui l'appelle, avec
le jeton de visite d'étape. Il porte aussi :

- **la notice d'un tour** : l'étape d'arrivée d'un passage fait par le code reçoit, sur sa première requête, le compte
  rendu « ce qui vient de se passer… L'appelant a entendu : « … ». Ne la répète pas. » (dans une copie du contexte de
  CETTE requête, jamais dans l'historique) ;
- **l'option 2** (et, figeage-v12, « attendre à chaque tour ») : sur une étape réglée « attendre le dernier champ », quand un seul champ manque, la requête de l'agent
  attend (au plus le délai) la passe du greffier sur la dernière parole ; si la condition devient vraie, le passage a
  lieu **avant** que l'agent parle, et l'étape d'arrivée parle directement. Sauf vers une fin, un retour au principal
  ou un transfert garanti : l'option 1 joue alors ;
- la trace ``passages_par_le_code`` dans le run.

Aucun mot de métier. ⛔ Ne lève jamais : un passage manqué ne coûte jamais l'appel (l'agent garde la main).
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any

from loguru import logger

from api.services.fiche.traces import CLE_TOUR

CLE_PASSAGES = "passages_par_le_code"
DELAI_PAR_DEFAUT = 1.5
DELAI_MAX = 10.0  # borne côté serveur (l'écran la propose déjà)
SEUIL_PAR_DEFAUT = 0.8
RAISON_FICHE = "fiche"
RAISON_ARBITRE = "arbitre"

AGENT, COLLECTE, CHOIX, LIBRE = "agent", "collecte", "choix", "libre"
APRES_LA_REPONSE, ATTENDRE_LE_DERNIER_CHAMP = "apres_la_reponse", "attendre_le_dernier_champ"
# figeage-v12 (D4) : la fiche a un tour de retard (le greffier part EN MÊME TEMPS que la requête de l'agent, jamais avant) ;
# sur une étape de collecte réglée ainsi, la requête attend la passe du greffier sur la dernière parole à CHAQUE tour.
ATTENDRE_A_CHAQUE_TOUR = "attendre_a_chaque_tour"

# Le fait du compte rendu de la notice d'un tour (une consigne au modèle, jamais dite à l'appelant).
FAIT_DU_PASSAGE = "le code est passé à l'étape suivante, parce que la fiche ou la conversation le demandait"


@dataclass(frozen=True)
class Reglages:
    """Les réglages de passage d'une étape, lus dans son JSON."""

    qui: str = AGENT
    moment: str = APRES_LA_REPONSE
    delai: float = DELAI_PAR_DEFAUT
    arbitre: bool = False
    seuil: float = SEUIL_PAR_DEFAUT

    @property
    def le_code_lit_la_fiche(self) -> bool:
        return self.qui != AGENT

    @property
    def option_2(self) -> bool:
        return self.qui == COLLECTE and self.moment == ATTENDRE_LE_DERNIER_CHAMP

    @property
    def attend_a_chaque_tour(self) -> bool:
        return self.qui == COLLECTE and self.moment == ATTENDRE_A_CHAQUE_TOUR

    @property
    def attend_le_greffier(self) -> bool:
        """La requête de l'agent attend la passe du greffier sur la dernière parole (option 2, ou chaque tour)."""
        return self.option_2 or self.attend_a_chaque_tour


def reglages_du_passage(noeud: Any) -> Reglages:
    """Les réglages de l'étape ``noeud`` ; sans réglage (ou illisible) : ``agent``, tout éteint. ⛔ Ne lève jamais."""
    try:
        donnees = getattr(noeud, "data", None)
        qui = getattr(donnees, "qui_decide_du_passage", None) or AGENT
        if qui not in (AGENT, COLLECTE, CHOIX, LIBRE):
            qui = AGENT
        moment = getattr(donnees, "moment_du_passage", None) or APRES_LA_REPONSE
        delai = getattr(donnees, "delai_du_passage", None)
        arbitre = getattr(donnees, "arbitre", None)
        seuil = getattr(donnees, "seuil_de_l_arbitre", None)
        return Reglages(
            qui=qui,
            moment=moment,
            delai=(
                min(float(delai), DELAI_MAX)
                if isinstance(delai, (int, float)) and not isinstance(delai, bool) and delai > 0
                else DELAI_PAR_DEFAUT
            ),
            # Éteint par défaut, allumé par défaut sur les types « choix » et « libre ».
            arbitre=bool(arbitre) if isinstance(arbitre, bool) else qui in (CHOIX, LIBRE),
            seuil=float(seuil) if isinstance(seuil, (int, float)) and 0 <= seuil <= 1 else SEUIL_PAR_DEFAUT,
        )
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[passage] réglages illisibles, l'agent garde la main : {type(erreur).__name__}")
        return Reglages()


def l_etape_reclame_le_code(noeud: Any) -> bool:
    """Le code a quelque chose à regarder dans cette étape (conditions sur la fiche ou arbitre) ?"""
    r = reglages_du_passage(noeud)
    return r.le_code_lit_la_fiche or r.arbitre


# ---------------------------------------------------------------------------------------------------------
# Les conditions
# ---------------------------------------------------------------------------------------------------------


def _fiche(moteur: Any) -> dict:
    fiche = getattr(moteur, "_gathered_context", None)
    return fiche if isinstance(fiche, dict) else {}


def etape_complete(moteur: Any, noeud: Any) -> bool:
    """Tous les champs actifs de la liste de l'étape sont obtenus (``champs_attendus`` vide, un champ lu par un module
    compte) ET aucun n'est « à confirmer » (``fiche_etat[champ].sure`` faux). Une étape sans liste de champs n'est jamais
    complète. ⛔ Ne lève jamais (dans le doute : fausse)."""
    try:
        reglages = getattr(moteur, "_fiche", None)
        fiche = _fiche(moteur)
        if reglages is None or not tuple(getattr(noeud, "champs_etape", None) or ()):
            return False
        from api.services.fiche.traces import valeurs_des_traces
        from api.services.groupe.notes import champs_attendus
        from api.services.workflow.champs_conditionnels import champs_actifs
        from api.services.workflow.fiche_au_fil_de_leau import CLE_ETAT

        actifs = champs_actifs(noeud, fiche)
        if champs_attendus(reglages, fiche, actifs, valeurs_des_traces(reglages, fiche)):
            return False
        etat = fiche.get(CLE_ETAT) or {}
        return not any(isinstance(etat.get(c), dict) and etat[c].get("sure") is False for c in actifs)
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[passage] étape complète illisible : {type(erreur).__name__}")
        return False


def _condition_de(arete: Any) -> Any:
    condition = getattr(getattr(arete, "data", None), "condition_sur_la_fiche", None)
    return condition if lecture_de_la_porte(arete) is not None else None


def lecture_de_la_porte(arete: Any) -> dict | None:
    """La lecture de la condition écrite sur la porte (sous-lot 21 : ``conditions_de_porte.lecture_de``), ou ``None``.
    Sans champ nouveau : la lecture d'avant, au bit près. ⛔ Ne lève jamais."""
    from api.services.workflow.conditions_de_porte import lecture_de

    return lecture_de(getattr(getattr(arete, "data", None), "condition_sur_la_fiche", None))


def _champ_vaut(moteur: Any, champ: str, vaut: Any) -> bool:
    from api.services.groupe.passations import condition_tenue
    from api.services.workflow.fiche_au_fil_de_leau import CLE_ETAT

    fiche = _fiche(moteur)
    if not condition_tenue(champ, vaut, fiche):
        return False
    etat = (fiche.get(CLE_ETAT) or {}).get(champ)
    return not (isinstance(etat, dict) and etat.get("sure") is False)


def portes_a_condition(noeud: Any) -> list[tuple[Any, dict]]:
    """Les portes de l'étape qui portent une condition sur la fiche, dans l'ordre de l'écran, avec leur lecture : ``{type:
    etape_complete}`` ou ``{type: champ, champ, vaut}`` ; sous-lot 21 : ``{type: regles, ...}`` ou ``{type: toujours}``.
    Une étape de collecte donne « étape complète » à la première porte sans condition. La porte « sinon » n'y est pas
    (``porte_sinon``). Vide pour une étape ``agent``."""
    from api.services.workflow.conditions_de_porte import T_SINON

    r = reglages_du_passage(noeud)
    if not r.le_code_lit_la_fiche:
        return []
    lues: list[tuple[Any, dict]] = []
    implicite_donnee = False
    for arete in getattr(noeud, "out_edges", None) or ():
        lecture = lecture_de_la_porte(arete)
        if lecture is not None:
            if lecture["type"] != T_SINON:
                lues.append((arete, lecture))
        elif r.qui == COLLECTE and not implicite_donnee:
            implicite_donnee = True
            lues.append((arete, {"type": "etape_complete", "implicite": True}))
    return lues


def porte_sinon(noeud: Any) -> Any | None:
    """Sous-lot 21 : la porte « sinon » de l'étape (la première de l'écran), sur une étape où le code lit les portes ;
    ``None`` sinon. ⛔ Ne lève jamais."""
    try:
        from api.services.workflow.conditions_de_porte import T_SINON

        if not reglages_du_passage(noeud).le_code_lit_la_fiche:
            return None
        for arete in getattr(noeud, "out_edges", None) or ():
            lecture = lecture_de_la_porte(arete)
            if lecture is not None and lecture["type"] == T_SINON:
                return arete
        return None
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[passage] porte « sinon » illisible : {type(erreur).__name__}")
        return None


def condition_vraie(moteur: Any, noeud: Any, lecture: dict) -> bool:
    """La lecture d'une porte (``portes_a_condition``) est-elle vraie sur l'appel d'aujourd'hui ? ⛔ Ne lève jamais."""
    from api.services.workflow.conditions_de_porte import condition_vraie as vraie

    return vraie(moteur, noeud, lecture)


def porte_a_prendre_sur_la_fiche(moteur: Any, noeud: Any) -> tuple[Any, dict] | None:
    """La première porte, dans l'ordre de l'écran, dont la condition est vraie sur la fiche d'aujourd'hui, avec la
    condition lue ; ``None`` sinon. ⛔ Ne lève jamais."""
    try:
        for arete, lecture in portes_a_condition(noeud):
            if condition_vraie(moteur, noeud, lecture):
                return arete, lecture
        return None
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[passage] conditions illisibles : {type(erreur).__name__}")
        return None


def porte_fermee(moteur: Any, noeud: Any, arete: Any) -> dict | None:
    """La porte ``arete`` est-elle fermée par sa condition écrite (RA-B, audit 01 A2) ? Rend la lecture qui la ferme, sinon
    ``None``. Fermée : une condition écrite fausse ; une porte « sinon » quand une autre porte de l'étape passe. Jamais
    fermée : une porte sans condition écrite, « toujours », une étape ``agent``. Sans trace. ⛔ Ne lève jamais (dans le
    doute : ouverte)."""
    try:
        from api.services.workflow.conditions_de_porte import T_SINON

        if not reglages_du_passage(noeud).le_code_lit_la_fiche:
            return None
        lecture = lecture_de_la_porte(arete)
        if lecture is None:
            return None
        if lecture["type"] == T_SINON:
            return lecture if porte_a_prendre_sur_la_fiche(moteur, noeud) is not None else None
        return None if condition_vraie(moteur, noeud, lecture) else lecture
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[passage] porte fermée illisible, ouverte : {type(erreur).__name__}")
        return None


# ---------------------------------------------------------------------------------------------------------
# Ce que le code sait de l'appel
# ---------------------------------------------------------------------------------------------------------


def la_personne_parle(moteur: Any) -> bool:
    """Un tour de la personne est ouvert (même signe que le moniteur d'appel). ⛔ Ne lève jamais."""
    try:
        return bool(getattr(getattr(moteur, "call_monitor", None), "appelant_parle", False))
    except Exception:  # noqa: BLE001
        return False


def un_outil_ou_un_travail_est_en_cours(moteur: Any) -> bool:
    """Un appel d'outil du cerveau de conversation ou un travail de fond est en cours. ⛔ Ne lève jamais."""
    try:
        from api.services.workflow.sortie_d_impasse import _un_travail_est_en_cours

        llm = getattr(getattr(moteur, "active_agent", None), "llm", None)
        taches = getattr(llm, "_function_call_tasks", None)
        return bool(taches) or _un_travail_est_en_cours(moteur)
    except Exception:  # noqa: BLE001
        return False


def tracer(moteur: Any, **entree: Any) -> None:
    """Une ligne de plus dans ``passages_par_le_code``. ⛔ Ne lève jamais."""
    try:
        fiche = _fiche(moteur)
        fiche.setdefault(CLE_PASSAGES, []).append({"tour": fiche.get(CLE_TOUR), **entree})
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[passage] trace non écrite : {type(erreur).__name__}")


# ---------------------------------------------------------------------------------------------------------
# Passer
# ---------------------------------------------------------------------------------------------------------


def _cible_sans_relance(moteur: Any, agent: Any, arete: Any) -> bool:
    """Option 2 : la porte mène-t-elle vers une étape qui n'est ni une fin, ni un retour au principal, ni un transfert
    garanti ? Sinon l'option 1 joue."""
    from api.services.groupe.passations import est_une_etape_de_retour

    cible = agent.workflow.nodes[arete.target]
    if cible.is_end or est_une_etape_de_retour(cible) or getattr(cible, "retour_au_principal", False):
        return False
    return not moteur._transfert_garanti_s_applique(agent, arete.target)


async def passer(
    moteur: Any,
    arete: Any,
    *,
    raison: str,
    jeton: tuple,
    dit: str = "",
    lecture: dict | None = None,
    option: int = 1,
    detail: dict | None = None,
) -> bool:
    """Prend la porte ``arete`` par le code. Refuse (et le trace) si la visite d'étape n'est plus celle où la décision
    est née, ou si la personne parle. Option 1 : l'étape d'arrivée reparle (``relancer``), avec la notice d'un tour.
    Option 2 : avant la requête de l'agent, sans relance. Rend ``True`` si la porte est prise. ⛔ Ne lève jamais."""
    try:
        agent = moteur.active_agent
        noeud = agent.current_node
        base = {
            "etape": getattr(noeud, "name", None),
            "porte": arete.get_function_name(),
            "vers": getattr(agent.workflow.nodes.get(arete.target), "name", None),
            "raison": raison,
            "option": option,
            "condition": lecture,
            **(detail or {}),
        }
        if jeton != moteur.jeton_de_visite():
            tracer(moteur, **base, resultat="jetee_autre_visite")
            return False
        if la_personne_parle(moteur):
            tracer(moteur, **base, resultat="jetee_la_personne_parle")
            return False
        if not moteur.agent_can_act(agent) or moteur.transfer_coordinator.in_progress:
            tracer(moteur, **base, resultat="jetee_appel_occupe")
            return False
        relancer = option == 1

        async def prendre() -> bool:
            cible = agent.workflow.nodes.get(arete.target)
            arrivee = (agent.visit_id, getattr(cible, "id", arete.target))
            if relancer:
                poser_la_notice(moteur, agent, dit, arrivee, cible=cible)
            else:
                # Avant la requête : l'étape d'arrivée répond sans avoir lu le bloc des sorties de l'étape de départ ;
                # sa première réplique lui est donnée pour ce tour seulement (rien si elle n'en a pas).
                poser_la_premiere_replique(moteur, cible, arrivee)
            etat = await moteur.prendre_porte_ecrite(
                arete.get_function_name(), relancer=relancer, choisie_par_le_code=True
            )
            if etat != "prise":
                _vider_la_notice(moteur)
            elif not relancer:
                # Avant la requête : la réplique de l'étape d'arrivée ne prend pas une seconde porte sur cette parole.
                moteur._porte_prise_avant_la_requete = moteur.jeton_de_visite()
            tracer(moteur, **base, resultat="prise" if etat == "prise" else etat)
            return etat == "prise"

        # Le passage lui-même (changement d'étape, extraction) n'est jamais coupé par une interruption : il va
        # jusqu'au bout dans sa tâche (comme ``_porte_protegee``). Seule l'attente du greffier, avant, est interruptible.
        tache = asyncio.get_running_loop().create_task(prendre())
        taches = getattr(moteur, "notes_en_cours", None)
        if taches is not None:
            taches.add(tache)
            tache.add_done_callback(taches.discard)
        return await asyncio.shield(tache)
    except Exception as erreur:  # noqa: BLE001 -- l'agent garde la main
        logger.error(f"[passage] passage par le code en échec : {type(erreur).__name__}")
        _vider_la_notice(moteur)
        return False


# ---------------------------------------------------------------------------------------------------------
# Avant la requête du cerveau de conversation : notice d'un tour, option 2
#
# Ni crochet ni méthode d'une famille de fournisseurs : ces deux fonctions ne lisent que le contexte partagé de Pipecat
# (``LLMContext``). Elles sont appelées par le processeur de trames posé autour du cerveau
# (``pipecat/avant_la_requete.py``), au téléphone et au clavier, quel que soit le service (décision d'Evan, 29/10).
# ---------------------------------------------------------------------------------------------------------


def _vider_la_notice(moteur: Any) -> None:
    """Plus de notice en attente. ⛔ Ne lève jamais."""
    try:
        moteur._notice_de_passage = None
        moteur._notice_cle = None
    except Exception:  # noqa: BLE001
        pass


def _la_premiere_replique(moteur: Any, cible: Any) -> str | None:
    """La consigne d'un tour de la première réplique de l'étape d'arrivée (même forme que la porte parlée). ⛔ Ne lève jamais."""
    try:
        from api.services.workflow.porte_parlee import consigne_de_la_premiere_replique

        return consigne_de_la_premiere_replique(cible, moteur._format_prompt) if cible is not None else None
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[passage] première réplique non montrée : {type(erreur).__name__}")
        return None


def poser_la_premiere_replique(moteur: Any, cible: Any, arrivee: tuple | None = None) -> None:
    """Passage par le code AVANT la requête (arbitre, option 2) : la notice d'un tour ne porte que la première réplique de
    l'étape d'arrivée. Sans première réplique, rien n'est posé. ⛔ Ne lève jamais."""
    consigne = _la_premiere_replique(moteur, cible)
    if consigne:
        moteur._notice_de_passage = consigne
        moteur._notice_cle = arrivee


def poser_la_notice(moteur: Any, agent: Any, dit: str, arrivee: tuple | None = None, cible: Any = None) -> None:
    """La notice du tour d'arrivée : le compte rendu standard, montré sur la prochaine requête de conversation.
    ``arrivee`` = (visite de l'agent, étape d'arrivée) : à la consommation, une notice dont l'étape n'est plus celle
    où l'on est (retour au principal, autre passage) est jetée, jamais montrée plus tard."""
    from api.services.interventions_du_moteur import CLE_COMPTE_RENDU_DE_PHRASE, intervention_du_moteur
    from api.services.phrases.compte_rendu import compte_rendu

    notice = compte_rendu(
        FAIT_DU_PASSAGE,
        dit=(dit or "").strip() or None,
        crochets=True,
        actif=intervention_du_moteur(moteur, CLE_COMPTE_RENDU_DE_PHRASE),
    )
    # Option 1 (relance) : l'étape d'arrivée reparle ; sa première réplique est donnée avec le compte rendu.
    consigne = _la_premiere_replique(moteur, cible)
    moteur._notice_de_passage = "\n".join(p for p in (notice, consigne) if p)
    moteur._notice_cle = arrivee


def _inserer_avant_la_derniere_parole(messages: list, texte: str) -> list | None:
    """Une COPIE de ``messages`` avec ``texte`` juste avant la dernière parole de la personne (même place que l'état de
    la fiche, ``inserer_l_etat``) ; ``None`` sans parole de la personne. Les messages propres à un fournisseur (objets,
    non dictionnaires) sont laissés tels quels."""
    from api.services.groupe.passations import est_la_note_de_passation

    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        if isinstance(m, dict) and m.get("role") == "user" and not est_la_note_de_passation(m):
            return [*messages[:i], {"role": "user", "content": texte}, *messages[i:]]
    return None


def contexte_avec_la_notice(moteur: Any, context: Any) -> Any | None:
    """La notice d'un tour, consommée : une COPIE du contexte avec la notice, pour CETTE requête seulement ; le contexte
    partagé (l'historique) n'est pas touché. ``None`` sans notice en attente. ⛔ Ne lève jamais."""
    try:
        notice = getattr(moteur, "_notice_de_passage", None)
        if not notice:
            return None
        cle = getattr(moteur, "_notice_cle", None)
        _vider_la_notice(moteur)
        if cle is not None:
            courant = moteur.jeton_de_visite()
            if (courant[0], courant[1]) != tuple(cle):
                logger.info("[passage] notice jetée : l'étape d'arrivée n'est plus celle-ci")
                return None
        messages = _inserer_avant_la_derniere_parole(list(context.get_messages()), notice)
        if messages is None:
            return None
        from pipecat.processors.aggregators.llm_context import LLMContext

        return LLMContext(messages=messages, tools=context.tools, tool_choice=context.tool_choice)
    except Exception as erreur:  # noqa: BLE001
        logger.error(f"[passage] notice non montrée : {type(erreur).__name__}")
        return None


def agent_reclame_le_code(agent: Any) -> bool:
    """L'agent a au moins une étape qui réclame le code (conditions sur la fiche ou arbitre). Sinon rien n'est posé
    autour de son cerveau. ⛔ Ne lève jamais."""
    try:
        noeuds = getattr(getattr(agent, "workflow", None), "nodes", None) or {}
        return any(l_etape_reclame_le_code(n) for n in noeuds.values())
    except Exception:  # noqa: BLE001
        return False


def porte_prise_avant_la_requete(moteur: Any, jeton: tuple) -> bool:
    """Une porte a été prise par le code AVANT la requête de la réplique qui commence sous ``jeton`` (option 2, arbitre) :
    la fin de cette réplique, et celle de la relance qui suit un appel d'outil, ne prennent pas une seconde porte sur la
    même parole. Non consommée à la lecture : seule une NOUVELLE parole l'oublie (``oublier_la_porte_prise_avant``).
    ⛔ Ne lève jamais."""
    try:
        return getattr(moteur, "_porte_prise_avant_la_requete", None) == jeton
    except Exception:  # noqa: BLE001
        return False


def oublier_la_porte_prise_avant(moteur: Any) -> None:
    """Une nouvelle parole de la personne : le repère de la parole d'avant ne vaut plus. ⛔ Ne lève jamais."""
    try:
        moteur._porte_prise_avant_la_requete = None
    except Exception:  # noqa: BLE001
        pass


def derniere_parole_de_la_personne(context: Any) -> bool:
    """La requête répond à la personne (et non à un résultat d'outil ou à une relance) : son dernier message est le sien."""
    from api.services.groupe.passations import est_la_note_de_passation, est_un_resultat_de_travail

    messages = list(context.get_messages()) if hasattr(context, "get_messages") else []
    if not messages:
        return False
    dernier = messages[-1]
    return (
        isinstance(dernier, dict)
        and dernier.get("role") == "user"
        and not est_un_resultat_de_travail(dernier)
        and not est_la_note_de_passation(dernier)
    )


async def avant_la_requete(moteur: Any, llm: Any, context: Any, *, depart: float | None = None) -> bool:
    """L'option 2, juste avant la requête de l'agent. Étape réglée « attendre le dernier champ » : un seul champ manque ;
    la requête attend la passe du greffier sur la dernière parole (au plus le délai de l'étape) ; si une condition devient
    vraie, le passage a lieu avant que l'agent parle. Délai dépassé, vers une fin, un retour ou un transfert garanti,
    la personne qui parle : rien, l'option 1 jouera. ``depart`` : l'instant (``time.monotonic``) où la requête a commencé
    à être préparée ; l'attente ne dépasse jamais ce qui reste du délai de l'étape. Rend ``True`` si la porte a été
    prise. ⛔ Ne lève jamais."""
    try:
        agent = moteur.active_agent
        if getattr(agent, "llm", None) is not llm:
            return False
        noeud = agent.current_node
        r = reglages_du_passage(noeud)
        greffier = getattr(moteur, "greffier", None)
        if not r.attend_le_greffier or greffier is None or getattr(noeud, "is_end", False):
            return False
        if la_personne_parle(moteur) or not derniere_parole_de_la_personne(context):
            return False
        reglages = getattr(moteur, "_fiche", None)
        fiche = _fiche(moteur)
        if reglages is None:
            return False
        from api.services.fiche.traces import valeurs_des_traces
        from api.services.groupe.notes import champs_attendus
        from api.services.workflow.champs_conditionnels import champs_actifs

        manque = champs_attendus(
            reglages, fiche, champs_actifs(noeud, fiche), valeurs_des_traces(reglages, fiche)
        )
        # Option 2 : un seul champ manque. Chaque tour (D4) : à tout tour d'une étape de collecte, pour que la fiche montrée
        # à l'agent contienne ce que la personne vient de dire.
        if not r.attend_a_chaque_tour and len(manque) != 1:
            return False
        jeton = moteur.jeton_de_visite()
        reste = r.delai if depart is None else max(0.0, r.delai - (time.monotonic() - depart))
        if not await greffier.rattraper(reste):
            tracer(moteur, etape=getattr(noeud, "name", None), option=2, resultat="delai_option_1_jouera", raison=RAISON_FICHE)
            return False
        if jeton != moteur.jeton_de_visite() or la_personne_parle(moteur):
            return False
        trouvee = porte_a_prendre_sur_la_fiche(moteur, noeud)
        if trouvee is None:
            return False
        arete, lecture = trouvee
        if not _cible_sans_relance(moteur, agent, arete):
            return False
        return await passer(moteur, arete, raison=RAISON_FICHE, jeton=jeton, lecture=lecture, option=2)
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[passage] option 2 non jouée : {type(erreur).__name__}")
        return False


async def fiche_deja_vraie_avant_la_requete(moteur: Any, llm: Any, context: Any, *, depart: float | None = None) -> bool:
    """D7 (figeage-v12) : une condition de la fiche déjà vraie quand la requête part se prend AVANT la requête, sans relance
    (comme l'option 2), au lieu de « à la fin de la réplique » : l'agent répondait alors dans l'étape de départ, posait déjà
    la question de l'étape suivante, puis l'étape d'arrivée la posait encore (deux paroles dans un tour, le doublon entrait
    dans l'historique et se recopiait). Sans attente ajoutée quand rien n'est vrai : seule une porte déjà vraie sur la fiche
    d'aujourd'hui attend la passe du greffier sur la dernière parole (au plus le délai de l'étape), pour que la parole
    nouvelle (une correction) soit lue avant de passer ; la condition doit rester vraie. Délai dépassé, vers une fin, un
    retour au principal ou un transfert garanti : rien, l'option 1 jouera en fin de réplique, comme avant. Étape qui ne lit
    pas la fiche : rien. Rend ``True`` si la porte a été prise. ⛔ Ne lève jamais."""
    try:
        agent = moteur.active_agent
        if getattr(agent, "llm", None) is not llm:
            return False
        noeud = agent.current_node
        if noeud is None or getattr(noeud, "is_end", False) or moteur.is_call_disposed():
            return False
        if not reglages_du_passage(noeud).le_code_lit_la_fiche:
            return False
        if la_personne_parle(moteur) or not derniere_parole_de_la_personne(context):
            return False
        if porte_a_prendre_sur_la_fiche(moteur, noeud) is None:
            return False
        jeton = moteur.jeton_de_visite()
        r = reglages_du_passage(noeud)
        greffier = getattr(moteur, "greffier", None)
        if greffier is not None:
            reste = r.delai if depart is None else max(0.0, r.delai - (time.monotonic() - depart))
            if not await greffier.rattraper(reste):
                tracer(moteur, etape=getattr(noeud, "name", None), option=2, resultat="delai_option_1_jouera", raison=RAISON_FICHE)
                return False
        if jeton != moteur.jeton_de_visite() or la_personne_parle(moteur):
            return False
        trouvee = porte_a_prendre_sur_la_fiche(moteur, noeud)
        if trouvee is None:
            return False
        arete, lecture = trouvee
        if not _cible_sans_relance(moteur, agent, arete):
            return False
        return await passer(moteur, arete, raison=RAISON_FICHE, jeton=jeton, lecture=lecture, option=2)
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[passage] fiche déjà vraie non jouée avant la requête : {type(erreur).__name__}")
        return False


# ---------------------------------------------------------------------------------------------------------
# Sous-lot 21 : la porte « sinon »
#
# Ordre (étude 05 § 6, repris de Retell) : les portes à condition, dans l'ordre de l'écran ; sinon l'arbitre ; sinon la
# porte « sinon » ; sinon l'agent garde la main. « Sinon » ne se lit qu'APRÈS une parole de l'appelant (jamais à la fin de
# la réplique d'arrivée : l'étape aurait passé avant qu'on lui réponde). Vers une étape qui se prend sans relance, elle
# passe avant la requête (comme l'option 2) ; vers une fin, un retour au principal ou un transfert garanti, elle est
# marquée pour CETTE parole et se prend à la fin de la réplique (option 1).
# ---------------------------------------------------------------------------------------------------------

RAISON_SINON = "sinon"


def _oublier_le_sinon(moteur: Any) -> None:
    try:
        moteur._sinon_a_prendre = None
    except Exception:  # noqa: BLE001
        pass


def sinon_a_prendre_apres_la_reponse(moteur: Any, jeton: tuple) -> bool:
    """La porte « sinon » a été marquée avant la requête de cette parole (cible qui exige une relance). ⛔ Ne lève jamais."""
    try:
        return getattr(moteur, "_sinon_a_prendre", None) == jeton
    except Exception:  # noqa: BLE001
        return False


async def sinon_avant_la_requete(moteur: Any, llm: Any, context: Any, *, depart: float | None = None) -> bool:
    """Après l'option 2, la fiche déjà vraie et l'arbitre : aucune porte n'a été prise sur la parole de l'appelant. Si
    l'étape a une porte « sinon » et qu'aucune porte à condition n'est vraie (après la passe du greffier sur cette parole,
    dans ce qui reste du délai), la porte « sinon » passe. Rend ``True`` si elle est prise avant la requête. ⛔ Ne lève
    jamais."""
    try:
        _oublier_le_sinon(moteur)
        agent = moteur.active_agent
        if getattr(agent, "llm", None) is not llm:
            return False
        noeud = agent.current_node
        if noeud is None or getattr(noeud, "is_end", False) or moteur.is_call_disposed():
            return False
        arete = porte_sinon(noeud)
        if arete is None:
            return False
        if la_personne_parle(moteur) or not derniere_parole_de_la_personne(context):
            return False
        jeton = moteur.jeton_de_visite()
        if porte_prise_avant_la_requete(moteur, jeton):
            return False
        r = reglages_du_passage(noeud)
        greffier = getattr(moteur, "greffier", None)
        if greffier is not None and portes_a_condition(noeud):
            reste = r.delai if depart is None else max(0.0, r.delai - (time.monotonic() - depart))
            if not await greffier.rattraper(reste):
                # La fiche n'a pas lu cette parole : « sinon » ne passe pas à l'aveugle.
                tracer(moteur, etape=getattr(noeud, "name", None), raison=RAISON_SINON, resultat="greffier_sans_reponse")
                return False
        if jeton != moteur.jeton_de_visite() or la_personne_parle(moteur):
            return False
        if porte_a_prendre_sur_la_fiche(moteur, noeud) is not None:
            return False  # une porte à condition est vraie : elle se prend par son propre chemin
        lecture = {"type": "sinon"}
        if not _cible_sans_relance(moteur, agent, arete):
            moteur._sinon_a_prendre = jeton
            return False
        return await passer(moteur, arete, raison=RAISON_SINON, jeton=jeton, lecture=lecture, option=2)
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[passage] « sinon » non joué avant la requête : {type(erreur).__name__}")
        return False


async def sinon_a_la_fin_de_la_reponse(moteur: Any, texte: str, jeton: tuple) -> bool:
    """La porte « sinon » marquée pour cette parole (vers une fin, un retour, un transfert garanti) se prend à la fin de la
    réplique, avec relance (option 1). ⛔ Ne lève jamais."""
    try:
        if not sinon_a_prendre_apres_la_reponse(moteur, jeton):
            return False
        _oublier_le_sinon(moteur)
        noeud = moteur.active_agent.current_node
        arete = porte_sinon(noeud)
        if arete is None or porte_a_prendre_sur_la_fiche(moteur, noeud) is not None:
            return False
        return await passer(moteur, arete, raison=RAISON_SINON, jeton=jeton, dit=texte, lecture={"type": "sinon"})
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[passage] « sinon » non joué à la fin de la réplique : {type(erreur).__name__}")
        return False
