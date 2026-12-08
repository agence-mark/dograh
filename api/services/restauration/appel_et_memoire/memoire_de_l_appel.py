"""[.mark] Chantier Partie 1, lot 5 (E23, D53, D58, S15) : la mémoire d'UN appel pour les outils de la commande et de la réservation.

- **Une connexion par appel** (D53, S15) : ouverte au premier geste, gardée jusqu'à la fin de l'appel (``fermer``), partagée par la commande et la
  réservation, un geste à la fois (``asyncio.Lock`` : une connexion ne sert qu'une opération ; Pipecat peut lancer deux outils ensemble). Coupée
  par la base entre deux gestes : rouverte à chaque coupure (A10), de même quand elle reste bloquée dans une transaction ; ``BaseClientIndisponible`` seulement si la réouverture échoue (l'outil le dit comme une panne).
- **Le chargement au décroché** (``lancer_le_chargement``) : sur sa propre connexion, courte, en tâche, sans retarder la phrase d'accueil, il remplit
  l'instantané de l'appel (``db/bases_clients/instantane.py``) par ``SourceClasseur.charger_pour_l_appel`` et range les listes fermées de la fiche
  dans le contexte de l'appel (ligne SA-1 du chantier).
- **Une fiche arrivée avant la fin du chargement** (D58) attend au plus ``attente_du_chargement_ms`` ; au-delà, ou si le chargement a échoué, elle
  lit la base directement (l'instantané se remplit alors à ses lectures), l'écart est journalisé ; jamais une fiche refusée faute de chargement.

Aucun état partagé entre deux appels ni entre deux processus : tout vit dans l'appel, le registre ``_APPELS`` est vidé à sa fin.
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from loguru import logger

from api.db.bases_clients.connexion import connecter
from api.db.bases_clients.instantane import Instantane
from api.services.commande import panier as P
from api.services.restauration.appel_et_memoire.appel import Lieu, base_et_cle_de_l_appel, identifiant_de_l_etablissement

ATTENTE_DU_CHARGEMENT_MS = 300  # D58 : valeur écrite au journal avant la mesure (section latence-lot-5), réglage du module
CLE_ATTENTE = "commande_attente_du_chargement_ms"


@dataclass
class AppelOuvert:
    nom_base: str
    lieu: Lieu | None = None
    connexion: Any = None
    instantane: Instantane | None = None
    verrou: asyncio.Lock = field(default_factory=asyncio.Lock)
    chargement: asyncio.Task | None = None
    chargement_ms: float | None = None
    reouvertures: int = 0
    ouvertures: int = 0
    dernier_geste: float = field(default_factory=time.perf_counter)  # clôture A5 ; durée monotone (``perf_counter``), jamais l'heure réelle : la source d'heure du module est ``horloge`` (D6) : la limite d'inactivité du clavier se lit ici
    # Lot 8a (157) : l'ouverture d'une connexion est un PARAMÈTRE de l'appel (un essai en pose une autre : compter les connexions, simuler une coupure) ; sa valeur par défaut est la vraie.
    connecter: Callable[[str], Awaitable[Any]] = connecter
    au_clavier: bool = False  # Pierre 12 : posé par la fin d'un tour au clavier ; seul un appel au clavier est balayé pour inactivité (un appel à la voix peut se taire plus de 60 s)
    # T38 : la retente de ce que l'appel a laissé à refaire (une tâche à la fois, arrêtée par ``fermer``) et le nombre de tentatives faites dans l'appel (plafond du module).
    retente: asyncio.Task | None = None
    retentes: int = 0


_APPELS: dict[str, AppelOuvert] = {}

def _cle(run_id: Any) -> str | None:
    return str(run_id) if run_id else None


def appel_ouvert(run_id: Any) -> AppelOuvert | None:
    cle = _cle(run_id)
    return _APPELS.get(cle) if cle else None


def attente_du_chargement_s(configurations: Any) -> float:
    """D58 : le court délai qu'une fiche attend la fin du chargement (réglage du module, défaut ``ATTENTE_DU_CHARGEMENT_MS``)."""
    valeur = (configurations or {}).get(CLE_ATTENTE, ATTENTE_DU_CHARGEMENT_MS) if isinstance(configurations, dict) else ATTENTE_DU_CHARGEMENT_MS
    if not isinstance(valeur, int) or isinstance(valeur, bool) or not 0 <= valeur <= 5000:
        valeur = ATTENTE_DU_CHARGEMENT_MS
    return valeur / 1000


async def _ouvrir(appel: AppelOuvert) -> Any:
    connexion = await appel.connecter(appel.nom_base)
    connexion.instantane = appel.instantane
    appel.ouvertures += 1
    return connexion


async def _connexion_prete(appel: AppelOuvert) -> Any:
    """La connexion de l'appel, ouverte au premier geste ; rouverte à CHAQUE coupure de la base, sans limite (A10) : la panne n'est que celle de la réouverture elle-même. Une connexion restée
    dans une transaction (un geste interrompu) est abandonnée et rouverte : le geste suivant ne continue jamais dans la transaction d'un autre."""
    if appel.connexion is None:
        appel.connexion = await _ouvrir(appel)
    elif appel.connexion.is_closed() or appel.connexion.is_in_transaction():
        appel.reouvertures += 1
        logger.warning(f"[.mark] Call connection cut or stuck in a transaction, opened again ({appel.nom_base}, reopening {appel.reouvertures})")
        if not appel.connexion.is_closed():
            appel.connexion.terminate()  # le serveur défait la transaction orpheline ; ``close`` attendrait une base qui ne répond peut-être plus
        appel.connexion = await _ouvrir(appel)
    return appel.connexion


async def _attendre_le_chargement(appel: AppelOuvert, delai_s: float) -> None:
    tache = appel.chargement
    if tache is None or tache.done():
        if tache is not None and tache.done() and not tache.cancelled() and tache.exception() is not None:
            logger.warning("[.mark] Call loading failed: the tool reads the database directly")
        return
    debut = time.perf_counter()
    fini, _ = await asyncio.wait({tache}, timeout=delai_s)
    if not fini:
        logger.warning(f"[.mark] Call loading not ready after {delai_s * 1000:.0f} ms: the tool reads the database directly")
    elif tache.exception() is not None:
        logger.warning("[.mark] Call loading failed: the tool reads the database directly")
    else:
        logger.debug(f"[.mark] Tool waited {(time.perf_counter() - debut) * 1000:.0f} ms for the call loading")


async def _poser_le_lieu_et_l_instantane(appel: AppelOuvert, connexion: Any, ctx: Any) -> None:
    """La seule écriture du lieu et de l'instantané d'un appel : posés une fois, puis donnés à la connexion qui sert (celle du geste, celle du chargement) et à celle de l'appel."""
    if appel.lieu is None:
        _, cle_lieu = await base_et_cle_de_l_appel(ctx)
        appel.lieu = Lieu(appel.nom_base, await identifiant_de_l_etablissement(connexion, cle_lieu), ctx.organization_id)
    if appel.instantane is None:
        appel.instantane = Instantane(appel.lieu.etablissement_id)
    connexion.instantane = appel.instantane
    if appel.connexion is not None:
        appel.connexion.instantane = appel.instantane


@asynccontextmanager
async def geste(ctx: Any) -> AsyncIterator[tuple[Any, Lieu]]:
    """La connexion et le lieu de l'appel pour UN geste d'outil (D53). Sans appel suivi (``run_id`` absent : un essai, une route) : une connexion
    pour ce geste seulement, comme avant."""
    cle = _cle(getattr(ctx, "run_id", None))
    if cle is None:
        nom_base, cle_lieu = await base_et_cle_de_l_appel(ctx)
        connexion = await connecter(nom_base)
        try:
            yield connexion, Lieu(nom_base, await identifiant_de_l_etablissement(connexion, cle_lieu), ctx.organization_id)
        finally:
            await connexion.close()
        return
    appel = _APPELS.get(cle)
    if appel is None:
        nom_base, _ = await base_et_cle_de_l_appel(ctx)
        appel = _APPELS[cle] = AppelOuvert(nom_base)
    await _attendre_le_chargement(appel, attente_du_chargement_s(getattr(ctx, "configurations", None)))
    async with appel.verrou:
        connexion = await _connexion_prete(appel)
        await _poser_le_lieu_et_l_instantane(appel, connexion, ctx)
        appel.instantane.nouveau_geste()
        appel.dernier_geste = time.perf_counter()
        try:
            yield connexion, appel.lieu
        except asyncio.CancelledError:
            # Une seule voix (1b.5) : le souffle coupé par sa garde de 50 ms en pleine lecture laisse la connexion dans un état inconnu : elle est abandonnée
            # (le geste suivant en rouvre une, ``_connexion_prete``), un outil n'hérite jamais d'une connexion abîmée. Même règle que ``geste_sans_attendre``.
            if not connexion.is_closed():
                connexion.terminate()
            raise


@asynccontextmanager
async def geste_sans_attendre(appel: AppelOuvert) -> AsyncIterator[tuple[Any, Lieu] | None]:
    """T38 : la connexion et le lieu de l'appel pour un geste qui ne doit jamais attendre (la retente de chaque tour) ; ``None`` quand un geste tient déjà le verrou (une action
    en cours : le geste saute son tour) ou que le lieu n'est pas encore connu. Comme ``geste``, la connexion est rouverte si la base l'a coupée ou laissée dans une transaction.
    Un geste coupé en vol (son délai) laisse la connexion dans un état inconnu : elle est abandonnée (``terminate``), le geste suivant en rouvre une."""
    if appel.lieu is None or appel.verrou.locked():
        yield None
        return
    async with appel.verrou:
        connexion = await _connexion_prete(appel)
        try:
            yield connexion, appel.lieu
        except asyncio.CancelledError:
            if not connexion.is_closed():
                connexion.terminate()
            raise


ARRET_DE_LA_RETENTE_S = 1.0  # T38 : le plus long que la fin de l'appel attend une retente qu'elle a coupée


async def arreter_la_retente(run_id: Any) -> None:
    """T38 : la retente de l'appel coupée et attendue (au plus ``ARRET_DE_LA_RETENTE_S``), avant que la fin de l'appel envoie en caisse ou ferme la connexion. ⛔ Ne lève jamais."""
    appel = appel_ouvert(run_id)
    tache = appel.retente if appel is not None else None
    if tache is None or tache.done():
        return
    tache.cancel()
    _, en_cours = await asyncio.wait({tache}, timeout=ARRET_DE_LA_RETENTE_S)
    if en_cours:
        logger.warning("[.mark] Call retry not stopped in time: the call closes anyway")


async def _charger(appel: AppelOuvert, ctx: Any, contexte: dict | None, fiche_de_l_appel: dict | None) -> None:
    from api.services.restauration.source_commande import SourceClasseur

    debut = time.perf_counter()
    connexion = await appel.connecter(appel.nom_base)
    gardee = False
    try:
        await _poser_le_lieu_et_l_instantane(appel, connexion, ctx)
        source = SourceClasseur(connexion, appel.lieu)
        listes, objets = await source.charger_pour_l_appel()
        if isinstance(contexte, dict):
            for nom, valeurs in listes.items():
                contexte.setdefault(nom, valeurs)
        if isinstance(fiche_de_l_appel, dict):
            from api.services.commande.contrat import CLE_DES_OBJETS

            fiche_de_l_appel.setdefault(CLE_DES_OBJETS, objets)
        # Clôture A5 (IC1) : la connexion du chargement devient celle de l'appel quand il n'en a pas encore ; le premier geste ne rouvre rien
        # (56 à 66 ms en local pour la première fiche, au-dessus du seuil de 50 ms, contre 5 à 15 pour les suivantes).
        async with appel.verrou:
            if appel.connexion is None:
                appel.connexion, gardee = connexion, True
                appel.ouvertures += 1
    finally:
        if not gardee:
            await connexion.close()
        appel.chargement_ms = (time.perf_counter() - debut) * 1000
        logger.info(f"[.mark] Call loaded in {appel.chargement_ms:.0f} ms")


def lancer_le_chargement(ctx: Any, nom_base: str, *, contexte: dict | None = None, fiche_de_l_appel: dict | None = None) -> asyncio.Task | None:
    """Le chargement de l'appel en tâche (jamais attendu ici : la phrase d'accueil ne l'attend pas). ``ctx`` : l'organisation, le contexte d'appel
    et le run, comme pour un outil. ⛔ Ne lève jamais."""
    cle = _cle(getattr(ctx, "run_id", None))
    if cle is None:
        return None
    try:
        appel = _APPELS.setdefault(cle, AppelOuvert(nom_base))
        appel.chargement = asyncio.get_running_loop().create_task(_charger(appel, ctx, contexte, fiche_de_l_appel))
        appel.chargement.add_done_callback(_journaliser_l_echec)
        return appel.chargement
    except Exception as erreur:  # noqa: BLE001 -- le décroché ne dépend jamais du chargement
        logger.warning(f"[.mark] Call loading not started ({type(erreur).__name__})")
        return None


def charger_au_decroche(
    organization_id: int | None, workflow_run_id: Any, run_configs: Any, contexte: dict, fiche_de_l_appel: dict | None
) -> asyncio.Task | None:
    """Au décroché (``run_pipeline``) : lance le chargement si le module de commande est allumé pour cet agent et que l'organisation a une base
    de client. Rend la tâche, jamais attendue par l'appelant. ⛔ Ne lève jamais : l'appel continue, les outils liront la base."""
    from types import SimpleNamespace

    if not organization_id or not workflow_run_id:
        return None

    async def preparer() -> None:
        from api.services.base_client.rattachement import nom_de_la_base
        from api.services.modules.etat import interrupteur_allume
        from api.services.modules.registre import PAR_CODE

        module = PAR_CODE.get("commande")
        if module is None or not interrupteur_allume(module, run_configs):
            return
        nom_base = await nom_de_la_base(organization_id)
        if not nom_base:
            return
        ctx = SimpleNamespace(organization_id=organization_id, run_id=workflow_run_id, appel=contexte, configurations=run_configs)
        tache = lancer_le_chargement(ctx, nom_base, contexte=contexte, fiche_de_l_appel=fiche_de_l_appel)
        if tache is not None:
            await asyncio.shield(tache)

    try:
        tache = asyncio.get_running_loop().create_task(preparer())
        tache.add_done_callback(_journaliser_l_echec)
        return tache
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[.mark] Call loading not started ({type(erreur).__name__})")
        return None


ATTENTE_AU_CLAVIER_S = 10.0  # le clavier n'a pas de phrase d'accueil qui couvre le chargement : le premier tour l'attend, borné


async def charger_au_clavier(
    organization_id: int | None, workflow_run_id: Any, run_configs: Any, contexte: dict, fiche_de_l_appel: dict | None
) -> None:
    """Chantier Partie 1, lot 6 : le même chargement qu'au décroché, sur le chemin du CLAVIER (``text_chat_runner``), qui ne passe pas par
    ``run_pipeline``. Sans lui, un essai au clavier n'avait ni les listes fermées de la fiche ni les objets de la carte (vu sur le chantier,
    appel 4). Le premier tour l'attend (``ATTENTE_AU_CLAVIER_S`` au plus) ; les listes vont dans le contexte du run, que le clavier enregistre,
    les objets dans la fiche de l'appel, que le point de reprise garde : les tours suivants ne rechargent rien. ⛔ Ne lève jamais."""
    try:
        from api.services.commande.contrat import CLE_DES_OBJETS

        if isinstance(fiche_de_l_appel, dict) and CLE_DES_OBJETS in fiche_de_l_appel:
            return
        tache = charger_au_decroche(organization_id, workflow_run_id, run_configs, contexte, fiche_de_l_appel)
        if tache is not None:
            await asyncio.wait_for(asyncio.shield(tache), ATTENTE_AU_CLAVIER_S)
    except Exception as erreur:  # noqa: BLE001 -- le tour continue, les outils liront la base
        logger.warning(f"[.mark] Keyboard call loading failed ({type(erreur).__name__}): the tools read the database directly")


def _journaliser_l_echec(tache: asyncio.Task) -> None:
    if not tache.cancelled() and tache.exception() is not None:
        logger.warning(f"[.mark] Call loading failed ({type(tache.exception()).__name__}): the tools read the database directly")


INACTIVITE_AU_CLAVIER_S = 60.0  # clôture A5 : un appel au clavier sans geste depuis ce délai est fermé (sa connexion n'attend pas un tour qui ne viendra plus)


async def fin_du_tour_au_clavier(run_id: Any, *, termine: bool) -> None:
    """Clôture A5 (IC1, audit de la latence § 4, point 1 a) : à la fin d'un tour au clavier, l'appel est GARDÉ (connexion, instantané, lieu) pour
    le tour suivant, comme à la voix ; il est fermé quand la partie est finie (``termine`` : l'appel est terminé, ou le tour a levé). Les appels
    sans geste depuis ``INACTIVITE_AU_CLAVIER_S`` sont fermés au passage : la fuite corrigée par ``8fd23a6d`` (97 connexions pour 100 parties)
    ne revient pas, et un tour ne relit plus toute la carte (40 ms par fiche au jeu 3 contre 5). ⛔ Ne lève jamais."""
    try:
        if termine:
            await fermer(run_id)
        if (courant := _APPELS.get(_cle(run_id) or "")) is not None:
            courant.au_clavier = True
        await fermer_les_appels_inactifs(sauf=_cle(run_id))
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[.mark] Keyboard call not closed cleanly ({type(erreur).__name__})")


INACTIVITE_A_LA_VOIX_S = 600.0  # un appel à la voix peut se taire (ou parler sans outil) longtemps : seul un appel TERMINÉ en base, resté ouvert depuis ce délai, est fermé
INTERVALLE_DU_BALAYAGE_S = 30.0


async def appel_termine_en_base(cle: str) -> bool:
    """La partie est-elle finie ? Lu sur l'appel enregistré (``is_completed``) : un appel vivant, même muet pour les outils, n'est jamais fermé. Illisible : non (il reste ouvert)."""
    from api.db import db_client

    try:
        run = await db_client.get_workflow_run_by_id(int(cle))
        return bool(run is not None and run.is_completed)
    except Exception:
        logger.exception(f"[.mark] Call {cle} left open: its state could not be read")  # la pile sort, jamais le message (R-EV6)
        return False


CLE_ALLERGIE_DE_LA_FICHE = "allergie"  # le champ du greffier, écrit en haut de la fiche de l'appel


@dataclass(frozen=True)
class EtatDeLAppel:
    """Ce que la base principale dit d'un appel au filet du rattrapage (lot 8b-1b) : noté terminé, à la voix ou au clavier, et le panier de sa fiche finale (T37 : la fiche est écrite
    avec « terminé », dans une base qui n'est pas celle du client). ``commande`` vaut ``None`` quand la fiche est absente, illisible ou d'une autre organisation."""

    termine: bool
    au_clavier: bool
    commande: dict | None = None
    allergie: str | None = None  # C1 (B1) : ce que le greffier a noté dans la fiche de l'appel (``fiche["allergie"]``), que le panier ne porte pas toujours


async def etats_des_appels_en_base(cles: list[str], organization_id: int) -> dict[str, EtatDeLAppel] | None:
    """L'état de plusieurs appels en UNE lecture de la base principale (audit 8b-1a : jamais une question par ligne et par minute), fiche finale comprise, filtrée par
    ``organization_id`` dans la requête. Un appel inconnu est absent ; une clé qui n'est pas un numéro d'appel aussi. Illisible : ``None`` (au journal ; le filet ne décide rien
    sur une lecture ratée)."""
    from api.db import db_client
    from api.enums import WorkflowRunMode

    ids = sorted({int(c) for c in cles if str(c).isdigit()})
    if not ids:
        return {}
    try:
        lignes = await db_client.get_workflow_runs_completion(ids, organization_id=organization_id, cle_de_la_fiche=P.CLE)
    except Exception:
        logger.exception("[.mark] Catch-up net: the calls' state could not be read")  # la pile sort, jamais le message (R-EV6)
        return None
    try:
        allergies = dict(await db_client.get_workflow_runs_valeurs_de_la_fiche(ids, organization_id=organization_id, cle=CLE_ALLERGIE_DE_LA_FICHE))
    except Exception:
        logger.exception("[.mark] Catch-up net: the calls' notes could not be read")  # une allergie qu'on n'a pas pu lire : le filet ne décide rien (rejoué au passage suivant)
        return None
    return {
        str(i): EtatDeLAppel(termine=fini, au_clavier=mode == WorkflowRunMode.TEXTCHAT.value, commande=commande if isinstance(commande, dict) else None, allergie=allergies.get(int(i)))
        for i, fini, mode, commande in lignes
    }


@dataclass(frozen=True)
class AnnulationAPoser:
    """10B-c (audit de Pierre, point 5) : une annulation que l'appel ``appel_id`` a demandée et dont la marque n'a pas pu être posée (panne de base au « oui » et à la fin) :
    le numéro long gardé dans sa fiche finale, l'état de l'appel et l'heure de son début (``cree_le`` ; ``None`` : seul « terminé » le dit fini)."""

    appel_id: str
    numero: str
    etat: EtatDeLAppel
    cree_le: datetime | None = None


@dataclass(frozen=True)
class FicheFinie:
    """Reprise 5 (second audit de Pierre, point 2) : la fiche finale d'un appel qui a noté quelque chose pour la commande (``notes_du_greffier``) : l'appel, son état avec
    la fiche de la commande (``etat.commande``) et l'heure de son début (``cree_le`` ; ``None`` : seul « terminé » le dit fini)."""

    appel_id: str
    etat: EtatDeLAppel
    cree_le: datetime | None = None


async def fiches_aux_notes_en_base(organization_id: int, depuis: datetime) -> list[FicheFinie] | None:
    """Voir ``FicheFinie`` : les appels de l'organisation commencés depuis ``depuis`` dont la fiche porte des notes du greffier, en deux lectures de la base principale (filtrées par
    ``organization_id`` dans la requête). Illisible : ``None`` (au journal ; le filet ne décide rien sur une lecture ratée)."""
    from sqlalchemy.exc import SQLAlchemyError

    from api.db import db_client
    from api.services.commande.moteur import CLE_NOTES_DU_GREFFIER

    try:
        candidats = await db_client.get_workflow_runs_with_context_value(
            organization_id=organization_id, depuis=depuis, cle_de_la_fiche=P.CLE, cle_de_la_valeur=CLE_NOTES_DU_GREFFIER)
        # Une seule voix (1t.3) : sur le gabarit sans greffier l'allergie est la case ``allergie`` du dossier, pas une note du greffier : le filet voit les deux
        deja = {int(c[0]) for c in candidats}
        candidats = sorted(
            [*candidats, *(c for c in await db_client.get_workflow_runs_with_context_value(
                organization_id=organization_id, depuis=depuis, cle_de_la_fiche=P.CLE, cle_de_la_valeur="allergie") if int(c[0]) not in deja)],
            key=lambda c: (c[3], int(c[0])))
        etats = await etats_des_appels_en_base([str(i) for i, *_ in candidats], organization_id)
    except (SQLAlchemyError, OSError):
        logger.exception("[.mark] Catch-up net: the calls' sheets with notes could not be read")  # la pile sort, jamais le message (R-EV6)
        return None
    if etats is None:
        return None
    return [FicheFinie(appel_id=str(i), etat=etats[str(i)], cree_le=cree_le) for i, _fini, _mode, cree_le, _notes in candidats if str(i) in etats]


async def annulations_a_poser_en_base(organization_id: int, depuis: datetime) -> list[AnnulationAPoser] | None:
    """Les annulations restées à poser dans les fiches finales des appels de l'organisation commencés depuis ``depuis``, en UNE lecture de la base principale (filtrée par
    ``organization_id`` dans la requête). Illisible : ``None`` (au journal ; le filet ne décide rien sur une lecture ratée)."""
    from sqlalchemy.exc import SQLAlchemyError

    from api.db import db_client
    from api.enums import WorkflowRunMode
    from api.services.commande.moteur.changement import CLE_ANNULATION_DEMANDEE_A_REFAIRE

    try:
        lignes = await db_client.get_workflow_runs_with_context_value(
            organization_id=organization_id, depuis=depuis, cle_de_la_fiche=P.CLE, cle_de_la_valeur=CLE_ANNULATION_DEMANDEE_A_REFAIRE)
    except (SQLAlchemyError, OSError):
        logger.exception("[.mark] Catch-up net: the cancellations left to mark could not be read")  # la pile sort, jamais le message (R-EV6)
        return None
    return [
        AnnulationAPoser(appel_id=str(i), numero=numero, etat=EtatDeLAppel(termine=fini, au_clavier=mode == WorkflowRunMode.TEXTCHAT.value), cree_le=cree_le)
        for i, fini, mode, cree_le, numero in lignes
    ]


async def fermer_les_appels_inactifs(sauf: str | None = None, *, appel_termine: Callable[[str], Awaitable[bool]] = appel_termine_en_base) -> int:
    """Ferme les appels ouverts de CE processus : au clavier ceux restés sans geste depuis ``INACTIVITE_AU_CLAVIER_S`` ; à la voix ceux restés sans geste depuis
    ``INACTIVITE_A_LA_VOIX_S`` ET déjà terminés en base (un appel qui parle sans outil n'a pas de geste, il n'est pas inactif). Jamais celui qu'on nomme ni ceux dont
    un geste tient le verrou. Rend le nombre fermé. La liste ``_APPELS`` est propre au processus : ce balayage l'est aussi."""
    maintenant = time.perf_counter()
    inactifs = []
    for cle, a in list(_APPELS.items()):
        if cle == sauf or a.verrou.locked() or maintenant - a.dernier_geste <= (INACTIVITE_AU_CLAVIER_S if a.au_clavier else INACTIVITE_A_LA_VOIX_S):
            continue
        if a.au_clavier or await appel_termine(cle):
            inactifs.append(cle)
    for cle in inactifs:
        await fermer(cle)
    return len(inactifs)


async def _balayer_sans_fin(intervalle_s: float, appel_termine: Callable[[str], Awaitable[bool]]) -> None:
    while True:
        await asyncio.sleep(intervalle_s)
        if fermes := await fermer_les_appels_inactifs(appel_termine=appel_termine):  # ne lève jamais : ``fermer`` journalise ce qui échoue
            logger.info(f"[.mark] Call memory: {fermes} idle call(s) closed")


def _journaliser_la_fin_du_balayage(tache: asyncio.Task) -> None:
    if not tache.cancelled() and tache.exception() is not None:
        logger.error(f"[.mark] Call memory: the idle sweep stopped ({type(tache.exception()).__name__}): idle calls are no longer closed by this process")


def demarrer_le_balayage(intervalle_s: float = INTERVALLE_DU_BALAYAGE_S, *, appel_termine: Callable[[str], Awaitable[bool]] = appel_termine_en_base) -> asyncio.Task:
    """Lancé au démarrage de chaque processus de l'API (cycle de vie de ``app.py``) : ferme périodiquement les appels inactifs de ce processus. À arrêter avec ``cancel()``."""
    tache = asyncio.create_task(_balayer_sans_fin(intervalle_s, appel_termine), name="balayage-des-appels-inactifs")
    tache.add_done_callback(_journaliser_la_fin_du_balayage)
    return tache


async def fermer(run_id: Any) -> None:
    """À la fin de l'appel : la retente coupée et attendue (T38), le chargement arrêté s'il tourne encore, la connexion fermée, l'appel oublié (plus rien ne démarre ensuite).
    ⛔ Ne lève jamais."""
    await arreter_la_retente(run_id)
    appel = _APPELS.pop(_cle(run_id) or "", None)
    if appel is None:
        return
    try:
        if appel.chargement is not None and not appel.chargement.done():
            appel.chargement.cancel()
        if appel.connexion is not None and not appel.connexion.is_closed():
            await appel.connexion.close()
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[.mark] Call connection not closed cleanly ({type(erreur).__name__})")
