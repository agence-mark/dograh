"""[.mark] agent-facon-tala, lot 7 (F3) : une issue de transfert ne sort que d'un VRAI résultat de l'outil de transfert.

Constat du banc 1 (run 210, 211) : un appel qui n'a jamais lancé de transfert (la personne a demandé quelqu'un, l'agent a
annoncé une mise en relation puis fini l'appel) s'est terminé avec l'issue « une personne du magasin a pris la main ».
Cause : ``DispositionExtractionService.extract`` (``disposition_extraction.py``, ``_build_user_prompt``) offrait au
classement final TOUTES les issues de la liste de l'agent, y compris celle qu'un outil de transfert pose lui-même à sa
réussite (``call_disposition`` de l'outil, ``pipecat_engine_custom_tools._handle_transfer_result``) ; le classement,
qui lit seulement la conversation, la choisissait sur une phrase d'annonce. Le lot 4 (C4) fait tourner ce classement à
toute fin d'appel, ce qui a rendu le défaut visible à chaque fin sans issue posée.

Règle : une issue réglée comme issue de réussite d'un outil de transfert est **réservée** à cet outil. Elle est posée
quand l'outil rend sa réussite ; le classement final ne la voit pas, ne peut pas la rendre, et ne la recopie jamais
depuis la conversation. Générique : aucun mot de métier, le code vient de la configuration de l'outil.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable
from typing import Any

from loguru import logger

CATEGORIE_TRANSFERT_D_APPEL = "transfer_call"


def codes_reserves(outils: Iterable[Any]) -> set[str]:
    """Les issues de réussite réglées sur les outils de transfert d'appel de ``outils``, sur l'outil « demander un
    rappel » (lot B1 : même règle, l'issue ne sort que de son résultat réel) et sur une action de connecteur qui la pose
    (``reglages.call_disposition``, M102). ⛔ Ne lève jamais."""
    from api.services.apres_appel.demande_de_rappel import est_un_outil_de_rappel

    codes: set[str] = set()
    try:
        for outil in outils or []:
            config = ((getattr(outil, "definition", None) or {}).get("config")) or {}
            # M102 : une action de connecteur qui pose l'issue réglée sur l'outil (``reglages.call_disposition``, le message laissé) :
            # même règle, l'issue ne sort que de son résultat réel.
            reglee = (config.get("reglages") or {}).get("call_disposition") if isinstance(config.get("reglages"), dict) else None
            if isinstance(reglee, str) and reglee.strip():
                codes.add(reglee.strip().casefold())
            # Chantier Partie 1, lot 6 (C10) : la fiche d'un connecteur pose ses issues elle-même (commande : enregistrée, annulée, message, abandonnée). Lot 8c-2 (112) :
            # c'est le connecteur qui les déclare (``Connecteur.issues_reservees``), plus une liste de noms écrite ici.
            from api.services.integrations.connectors.catalogue import connecteur

            declare = connecteur(config.get("connecteur")) if isinstance(config.get("connecteur"), str) else None
            if declare is not None and declare.issues_reservees is not None and config.get("action") == declare.porte_la_fiche:
                codes |= {c.casefold() for c in declare.issues_reservees(config.get("reglages"))}
            if getattr(outil, "category", None) != CATEGORIE_TRANSFERT_D_APPEL and not est_un_outil_de_rappel(outil):
                continue
            code = config.get("call_disposition")
            if isinstance(code, str) and code.strip():
                codes.add(code.strip().casefold())
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[issue] issues réservées illisibles : {type(erreur).__name__}")
    return codes


def sans_les_reservees(options: Iterable[Any], reservees: Iterable[str]) -> list[Any]:
    """Les options du classement, moins les issues réservées à un outil de transfert."""
    interdites = {str(c).casefold() for c in reservees or []}
    if not interdites:
        return list(options)
    return [o for o in options if str(getattr(o, "code", "")).casefold() not in interdites]


async def issues_reservees(
    uuids: Iterable[str],
    organization_id: int | None,
    lire: Callable[[list[str], int], Awaitable[Iterable[Any]]],
) -> set[str]:
    """Les issues réservées par les outils ``uuids`` (lus par ``lire``). Vide sur la moindre difficulté : le
    classement garde alors l'état d'avant. ⛔ Ne lève jamais."""
    try:
        liste = sorted({u for u in uuids or [] if isinstance(u, str)})
        if not liste or not organization_id:
            return set()
        return codes_reserves(await lire(liste, organization_id))
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[issue] outils de transfert non lus : {type(erreur).__name__}")
        return set()


def _uuids_d_un_graphe(noeuds: Any) -> list[str]:
    return [
        u
        for n in noeuds or []
        if isinstance(n, dict)
        for u in ((n.get("data") or {}).get("tool_uuids") or [])
        if isinstance(u, str)
    ]


def _uuids_d_une_definition(definition: Any) -> list[str]:
    return _uuids_d_un_graphe((getattr(definition, "workflow_json", None) or {}).get("nodes"))


async def _definition_publiee(workflow: Any) -> Any:
    """La version publiée d'un agent (à défaut la courante) : la lecture d'avant R-12, gardée par défaut."""
    return getattr(workflow, "released_definition", None) or getattr(workflow, "current_definition", None)


async def uuids_des_outils_du_groupe(
    depart_id: int | None,
    organization_id: int | None,
    lire_workflow: Callable[[int, int], Awaitable[Any]],
    lire_definition: Callable[[Any], Awaitable[Any]] | None = None,
    uuids_de_depart: Iterable[str] | None = None,
) -> list[str]:
    """Les outils posés sur les étapes de TOUS les agents du groupe de ``depart_id`` : le principal et ses
    spécialisés, quel que soit l'agent sur lequel l'appel finit. Même lecture au téléphone et au clavier.
    Un agent seul : ses propres outils. ⛔ Ne lève jamais.

    R-12 (revue 2) : les outils réservés se lisent dans ce que le run EXÉCUTE, pas toujours dans la version publiée.
    ``uuids_de_depart`` : les outils du graphe que le run exécute pour l'agent de départ (sa version épinglée) ;
    ``lire_definition`` : la version d'un autre agent du groupe que ce run utilise (le brouillon d'un test, la publiée
    d'un appel), la même règle que la passation (``definition_to_run``). Sans eux : la version publiée, comme avant."""
    try:
        if not depart_id or not organization_id:
            return []
        from api.services.groupe.groupe import specialises_de
        from api.services.groupe.passations import agent_principal_de

        lire = lire_definition or _definition_publiee
        depart = await lire_workflow(depart_id, organization_id)
        if depart is None:
            return []
        principal_id = agent_principal_de(getattr(depart, "workflow_configurations", None)) or depart_id
        principal = depart if principal_id == depart_id else await lire_workflow(principal_id, organization_id)
        ids = [principal_id, *specialises_de(getattr(principal, "workflow_configurations", None))]
        if depart_id not in ids:
            ids.append(depart_id)
        uuids: list[str] = []
        for i in dict.fromkeys(ids):
            if i == depart_id and uuids_de_depart is not None:
                uuids += [u for u in uuids_de_depart if isinstance(u, str)]
                continue
            if i == depart_id:
                workflow = depart
            elif i == principal_id:
                workflow = principal
            else:
                workflow = await lire_workflow(i, organization_id)
            if workflow is not None:
                uuids += _uuids_d_une_definition(await lire(workflow))
        return list(dict.fromkeys(uuids))
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[issue] outils du groupe non lus : {type(erreur).__name__}")
        return []


async def issues_reservees_du_groupe(
    depart_id: int | None,
    organization_id: int | None,
    lire_workflow: Callable[[int, int], Awaitable[Any]],
    lire_outils: Callable[[list[str], int], Awaitable[Iterable[Any]]],
    lire_definition: Callable[[Any], Awaitable[Any]] | None = None,
    uuids_de_depart: Iterable[str] | None = None,
) -> set[str]:
    """Les issues réservées par tout outil de transfert d'appel ou de demande de rappel du groupe, lues dans les
    versions que le run utilise (téléphone et clavier : ce seul chemin)."""
    uuids = await uuids_des_outils_du_groupe(
        depart_id, organization_id, lire_workflow, lire_definition, uuids_de_depart
    )
    return await issues_reservees(uuids, organization_id, lire_outils)
