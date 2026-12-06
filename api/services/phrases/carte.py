"""[.mark] Chantier fiabilite-orchestration, lot 4 ter (F16, F24) : la carte des phrases dites par le code.

La carte répond, pour un agent (et, vue depuis le principal, pour tout son groupe) : **quand** le code
parle de lui-même, **où**, avec **quel texte** en vigueur, **d'où** il vient (étape, agent, principal,
défaut), **quel délai**, **allumée ou non**, et **la dernière fois** qu'il l'a dite (lue dans la trace
``phrases_du_code`` des derniers appels). Les phrases écrites dans le graphe (accueil, phrases des
portes, fins figées) sont montrées **en lecture** : elles se règlent dans le graphe.

``INVENTAIRE_DU_CODE`` recense **chaque endroit** du code qui fait parler la voix sans le modèle ;
``test_carte_des_phrases.py`` le compare au code lui-même : une phrase ajoutée sans passer par la carte
fait échouer le test. ⛔ Ne lève jamais ; aucun mot de métier.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from loguru import logger

from api.services.phrases.catalogue import MOTIFS
from api.services.phrases.regles import regles_de, resoudre

NATURE_MOTIF = "motif"  # par le diseur : une règle du thème Phrases
NATURE_GRAPHE = "graphe"  # écrite dans le graphe (accueil, porte, fin figée, messagerie)
NATURE_ACTION = "action"  # écrite sur une action (outil, connecteur, équipe) : dite quand elle s'exécute
NATURE_SOCLE = "socle"  # la mécanique de la parole elle-même (aucun texte propre)
NATURE_HORS = "hors"  # voix temps réel : hors de ce mécanisme

# Chemin (sous ``api/services``) -> les endroits où la voix parle sans le modèle, dans l'ordre du fichier.
INVENTAIRE_DU_CODE: dict[str, list[tuple[str, str]]] = {
    "equipe/diriger.py": [(NATURE_ACTION, "Phrase d'une action d'équipe (diriger vers une personne)")],
    "integrations/connectors/champs_requis.py": [
        (NATURE_ACTION, "Phrase de patience d'un connecteur qui collecte ses champs")
    ],
    "integrations/connectors/outil.py": [
        (NATURE_ACTION, "Phrase rendue par une action interne (planificateur, vérification)"),
    ],
    # Lot 6 (partie 1) : le texte d'une action dit tel quel par le code (restitution « dit par le code »).
    "outils_mark/pour_la_voix.py": [(NATURE_ACTION, "Texte d'une action dit par le code, mis au contexte et au journal")],
    # Builder partie 2 (U3 sexies) : le comportement commun des outils qui appellent l'extérieur.
    "outils_mark/comportement.py": [
        (NATURE_ACTION, "Phrase avant un outil (son enregistré)"),
        (NATURE_ACTION, "Phrase avant un outil (texte)"),
        (NATURE_ACTION, "Phrase d'attente d'un outil qui tarde"),
        (NATURE_ACTION, "Son pendant un outil qui tarde"),
        (NATURE_ACTION, "Phrase de repli d'un outil en échec"),
    ],
    "pipecat/post_scriptum.py": [(NATURE_GRAPHE, "Phrase d'une porte, mode Post-scriptum")],
    # Lot 19 bis (P8) : les cases de la fiche illisibles (``arguments_illisibles``) : le code le dit, le modèle ne repasse pas (``avant_la_requete``).
    "pipecat/avant_la_requete.py": [(NATURE_ACTION, "Phrase dite par le code quand les cases de la fiche sont illisibles")],
    "pipecat/realtime/openai_live.py": [
        (NATURE_HORS, "Voix temps réel : accueil"),
        (NATURE_HORS, "Voix temps réel : message de fin"),
    ],
    # L3e : l'annonce « vous parlez à une IA » (motif verrouillé) et le garde-fou urgence : les phrases du code sont au catalogue.
    "securite/annonce_ia.py": [
        (NATURE_MOTIF, "Annonce « vous parlez à une IA » avant un accueil enregistré ou l'ouverture du modèle (motif annonce_ia, allumé par défaut, modifiable)")
    ],
    "site_mark/duree_max.py": [
        (NATURE_MOTIF, "Phrase de fin d'une conversation du widget à sa durée maximale (motif fin_duree_max)")
    ],
    "travail/outils.py": [(NATURE_SOCLE, "Cerveau de fond au clavier : rien n'est dit")],
    "workflow/agent_runtime.py": [
        (NATURE_SOCLE, "Parole d'un agent (``speak``)"),
        # b2c82d685 : jamais une ouverture muette, les cases de la fiche illisibles à l'ouverture : la phrase de repli est dite (une phrase réglée).
        (NATURE_ACTION, "Phrase de repli dite à l'ouverture, cases de la fiche illisibles"),
    ],
    # Lot 6 (partie 1) : la phrase de la fiche (a_dire) dite seule, y compris celle de la règle chiffrée qui bloque (``Retenue.a_dire``) ; déplacée de ``outil.py`` par 989ef3933.
    "workflow/parole_de_la_fiche.py": [(NATURE_ACTION, "Phrase de la fiche dite seule (règle chiffrée qui bloque comprise)")],
    "workflow/agent_transfer.py": [(NATURE_ACTION, "Annonce d'une passation, réglée sur l'outil")],
    "workflow/answer_handling.py": [
        (NATURE_GRAPHE, "Messagerie : message déposé"),
        (NATURE_GRAPHE, "Messagerie : message déposé (lecture)"),
        (NATURE_GRAPHE, "Messagerie : message configuré"),
    ],
    "workflow/pipecat_engine.py": [
        (NATURE_GRAPHE, "Phrase d'une porte (son enregistré)"),
        (NATURE_GRAPHE, "Phrase d'une porte (texte)"),
        (NATURE_GRAPHE, "Phrase d'une porte lue dans la réponse (son)"),
        (NATURE_GRAPHE, "Phrase d'une porte lue dans la réponse (texte)"),
        (NATURE_GRAPHE, "Fin figée"),
        (NATURE_GRAPHE, "Accueil (son enregistré)"),
        (NATURE_GRAPHE, "Accueil (voix temps réel)"),
        (NATURE_GRAPHE, "Accueil (texte)"),
        (NATURE_SOCLE, "File de parole (``queue_speech``)"),
        (NATURE_SOCLE, "Message sans attente (``queue_text_message``)"),
    ],
    "workflow/pipecat_engine_custom_tools.py": [
        (NATURE_ACTION, "Message d'un outil (son enregistré)"),
        (NATURE_ACTION, "Message d'un outil (texte)"),
        (NATURE_ACTION, "Message d'attente d'un transfert dynamique"),
        (NATURE_ACTION, "Message d'un transfert d'appel"),
        (NATURE_ACTION, "Message d'un transfert d'appel, au clavier"),
    ],
}
# Les endroits où le diseur des phrases du code parle (``services/phrases/``), un par motif.
INVENTAIRE_DU_DISEUR = tuple(MOTIFS)


@dataclass
class AgentDeLaCarte:
    id: int
    nom: str
    reglages: Mapping[str, Any] | None
    graphe: Mapping[str, Any] | None = None
    est_principal: bool = False
    etapes: list[str] = field(default_factory=list)


def _texte(libelle_fr: str, libelle_en: str) -> dict[str, str]:
    return {"fr": libelle_fr, "en": libelle_en}


def lecture_du_graphe(graphe: Mapping[str, Any] | None) -> list[dict[str, Any]]:
    """Les phrases écrites dans le graphe : accueil, phrases des portes, fins figées."""
    lignes: list[dict[str, Any]] = []
    try:
        noeuds = {n.get("id"): n for n in (graphe or {}).get("nodes") or [] if isinstance(n, dict)}
        for noeud in noeuds.values():
            data = noeud.get("data") or {}
            nom = data.get("name") or noeud.get("id")
            accueil = data.get("greeting")
            if isinstance(accueil, str) and accueil.strip():
                lignes.append({"nature": "accueil", "endroit": nom, "texte": accueil.strip()})
            for fin in data.get("fins") or []:
                phrase = (fin or {}).get("phrase") if isinstance(fin, dict) else None
                if isinstance(phrase, str) and phrase.strip():
                    lignes.append({"nature": "fin_figee", "endroit": nom, "texte": phrase.strip()})
        for arete in (graphe or {}).get("edges") or []:
            if not isinstance(arete, dict):
                continue
            data = arete.get("data") or {}
            phrase = data.get("transition_speech")
            if isinstance(phrase, str) and phrase.strip():
                source = (noeuds.get(arete.get("source")) or {}).get("data", {}).get("name")
                cible = (noeuds.get(arete.get("target")) or {}).get("data", {}).get("name")
                lignes.append(
                    {"nature": "porte", "endroit": f"{source} → {cible}", "texte": phrase.strip()}
                )
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[phrases] graphe illisible pour la carte : {type(erreur).__name__}")
    return lignes


def _noeuds_du_graphe(graphe: Mapping[str, Any] | None) -> dict[str, str] | None:
    """Les étapes du graphe : identifiant de nœud -> nom. ``None`` : graphe illisible ou vide (on ne
    déclare alors aucune étape supprimée)."""
    try:
        noeuds = {
            n.get("id"): (n.get("data") or {}).get("name")
            for n in (graphe or {}).get("nodes") or []
            if isinstance(n, dict) and n.get("id")
        }
        return noeuds or None
    except Exception:  # noqa: BLE001
        return None


def derniers_declenchements(traces: Iterable[tuple[Any, Any, list[dict]]]) -> dict[tuple, dict]:
    """``traces`` : (run, moment du run, entrées ``phrases_du_code``), du plus récent au plus ancien.
    Rend la dernière entrée par (motif, agent, étape) et par (motif, agent)."""
    derniers: dict[tuple, dict] = {}
    for run_id, moment, entrees in traces:
        for entree in reversed(entrees or []):
            if not isinstance(entree, dict):
                continue
            ligne = {
                "run": run_id,
                "moment": moment,
                "texte": entree.get("texte"),
                "etape": entree.get("etape"),
                "niveau": entree.get("niveau"),
            }
            for cle in (
                (entree.get("motif"), entree.get("agent"), entree.get("etape")),
                (entree.get("motif"), entree.get("agent")),
            ):
                derniers.setdefault(cle, ligne)
    return derniers


def construire_la_carte(
    agents: list[AgentDeLaCarte],
    reglages_principal: Mapping[str, Any] | None,
    derniers: dict[tuple, dict] | None = None,
) -> dict[str, Any]:
    """La carte de ``agents`` (le premier est celui de l'écran). ⛔ Ne lève jamais."""
    derniers = derniers or {}
    carte: dict[str, Any] = {"agents": [], "actions": []}
    for agent in agents:
        try:
            principal = reglages_principal if not agent.est_principal else agent.reglages
            motifs = []
            regles = regles_de(agent.reglages)
            for motif in MOTIFS.values():
                phrase = resoudre(
                    motif.id, reglages_agent=agent.reglages, reglages_principal=principal
                )
                etapes = [
                    {
                        "etape": r.etape,
                        "etape_id": r.etape_id,
                        "variantes": list(r.variantes),
                        "delai_s": r.delai_s if motif.a_un_delai else None,
                        "active": r.active,
                        "dernier": derniers.get((motif.id, agent.id, r.etape)),
                    }
                    for r in regles
                    if r.motif == motif.id and r.portee == "etape"
                ]
                motifs.append(
                    {
                        "motif": motif.id,
                        "famille": motif.famille,
                        "libelle": _texte(motif.libelle_fr, motif.libelle_en),
                        "quand": _texte(motif.quand_fr, motif.quand_en),
                        "eteinte": _texte(motif.eteinte_fr, motif.eteinte_en),
                        "a_un_delai": motif.a_un_delai,
                        "moment": motif.moment,
                        "variantes": list(phrase.variantes) if phrase else [],
                        "delai_s": phrase.delai_s if phrase else None,
                        "ordre": phrase.ordre if phrase else None,
                        "redite_s": phrase.redite_s if phrase else None,
                        "max_par_attente": phrase.max_par_attente if phrase else None,
                        "max_par_appel": phrase.max_par_appel if phrase else None,
                        "ensuite": phrase.ensuite.model_dump(mode="json") if phrase else None,
                        "active": bool(phrase and phrase.dite),
                        "niveau": phrase.niveau if phrase else None,
                        "etapes": etapes,
                        "dernier": derniers.get((motif.id, agent.id)),
                    }
                )
            # Chaque règle de l'agent, une carte à l'écran : l'endroit, l'outil visé, les cases réglées, la
            # dernière fois dite. Une règle d'étape dont l'étape n'existe plus dans le graphe est
            # signalée (« étape supprimée : règle sans effet »).
            noeuds = _noeuds_du_graphe(agent.graphe)
            lignes_de_regles = [
                {
                    **r.model_dump(mode="json"),
                    "dernier": derniers.get((r.motif, agent.id, r.etape))
                    if r.portee == "etape"
                    else derniers.get((r.motif, agent.id)),
                    "etape_supprimee": bool(
                        r.portee == "etape"
                        and noeuds is not None
                        and not (
                            (r.etape_id and r.etape_id in noeuds)
                            or (not r.etape_id and r.etape in noeuds.values())
                        )
                    ),
                }
                for r in regles
            ]
            # Un spécialisé hérite des règles « groupe » du principal : l'écran les montre en lecture
            # (« Remplacer dans cet agent », « Modifier sur le principal »).
            heritees = (
                []
                if agent.est_principal
                else [
                    {
                        **r.model_dump(mode="json"),
                        "dernier": derniers.get((r.motif, agent.id)),
                        "etape_supprimee": False,
                    }
                    for r in regles_de(principal)
                    if r.portee == "groupe"
                ]
            )
            carte["agents"].append(
                {
                    "id": agent.id,
                    "nom": agent.nom,
                    "est_principal": agent.est_principal,
                    "motifs": motifs,
                    "regles": lignes_de_regles,
                    "regles_du_groupe": heritees,
                    "lecture": lecture_du_graphe(agent.graphe),
                }
            )
        except Exception as erreur:  # noqa: BLE001
            logger.warning(f"[phrases] carte de l'agent {agent.id} illisible : {type(erreur).__name__}")
    carte["actions"] = [
        {"fichier": fichier, "description": description}
        for fichier, endroits in INVENTAIRE_DU_CODE.items()
        for nature, description in endroits
        if nature == NATURE_ACTION
    ]
    return carte


async def carte_de_l_agent(workflow_id: int, organization_id: int, *, runs: int = 20) -> dict | None:
    """La carte vue depuis ``workflow_id`` : lui seul, ou tout le groupe s'il en est le principal ;
    les derniers déclenchements lus dans ses ``runs`` derniers appels. ``None`` : agent introuvable
    dans l'organisation."""
    from api.db import db_client

    workflow = await db_client.get_workflow(workflow_id, organization_id=organization_id)
    if workflow is None:
        return None

    async def definition_de(w: Any) -> Any:
        """Comme l'éditeur : le brouillon s'il existe, sinon la définition en vigueur (constat du lot 5
        de correctifs-apres-banc-v4 : un brouillon jamais publié n'apparaissait pas sur la carte)."""
        try:
            brouillon = await db_client.get_draft_version(w.id)
        except Exception:  # noqa: BLE001 -- un brouillon illisible : la définition en vigueur
            brouillon = None
        return brouillon or getattr(w, "current_definition", None)

    async def agent_de(w: Any, *, est_principal: bool) -> AgentDeLaCarte:
        definition = await definition_de(w)
        return AgentDeLaCarte(
            id=w.id,
            nom=w.name,
            reglages=getattr(definition, "workflow_configurations", None) or {},
            graphe=getattr(definition, "workflow_json", None) or {},
            est_principal=est_principal,
        )

    premier = await agent_de(workflow, est_principal=False)
    reglages = premier.reglages or {}
    agents = [premier]
    principal = reglages
    # Les appels d'un groupe sont enregistrés sous le principal : c'est là que la trace se lit.
    runs_de = workflow_id
    membres = reglages.get("agents_specialises")
    if isinstance(membres, list):
        premier.est_principal = True
        for membre_id in membres:
            try:
                membre = await db_client.get_workflow(int(membre_id), organization_id=organization_id)
            except Exception:  # noqa: BLE001
                membre = None
            if membre is not None:
                agents.append(await agent_de(membre, est_principal=False))
    elif reglages.get("agent_principal_id"):
        try:
            chef = await db_client.get_workflow(
                int(reglages["agent_principal_id"]), organization_id=organization_id
            )
        except Exception:  # noqa: BLE001 -- un identifiant illisible : la carte de l'agent seul
            chef = None
        if chef is not None:
            principal = getattr(await definition_de(chef), "workflow_configurations", None) or {}
            runs_de = chef.id

    traces = []
    try:
        lus, _total = await db_client.get_workflow_runs_by_workflow_id(
            runs_de, organization_id=organization_id, limit=runs
        )
        for run in lus:
            contexte = getattr(run, "gathered_context", None) or {}
            traces.append(
                (
                    getattr(run, "id", None),
                    str(getattr(run, "created_at", "") or ""),
                    contexte.get("phrases_du_code") or [],
                )
            )
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[phrases] runs illisibles pour la carte : {type(erreur).__name__}")
    return construire_la_carte(agents, principal, derniers_declenchements(traces))
