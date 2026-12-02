"""[.mark] Module Restauration, lot 7 (E-18, T-20) : les ENVOIS après une action (SMS), par le mécanisme d'envoi existant du fork.

Une commande enregistrée, une réservation faite, changée ou annulée, la carte ou le lien d'avis demandés par l'appelant : si l'établissement a ALLUMÉ
l'envoi correspondant, un SMS part. **Éteints par défaut** (E-18) : une ligne de la table des envois n'existe pas, ou existe avec ``actif`` faux, et rien ne part.
Configuration à UN SEUL endroit : la table des envois (portail, Réglages › Envois : le type, le déclencheur, le texte à trous) ; le fournisseur reste
celui de « Téléphonie » (``sms_restauration``), qui ne reprend jamais les textes.

Le texte n'est jamais celui du modèle : ses trous (``{{prenom}}``, ``{{numero_court}}``, ``{{quand}}``) sont remplis par le code. Le même SMS pour la même
action n'est jamais envoyé deux fois (clé à usage unique). Un envoi qui ne part pas rend ``False`` et se dit au journal : il ne lève jamais, il ne défait
jamais l'action déjà faite.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import asyncpg
from loguru import logger

from api.db.bases_clients import restauration_liaison as liaison_db
from api.db.bases_clients.restauration_commun import Connexion
from api.db.bases_clients.restauration_remise_ecran import texte_de_l_envoi
from api.services.restauration.envois_et_sms import sms_restauration as sms_resto
from api.services.restauration.envois_et_sms.sms_restauration import Envoi

COMMANDE_ENREGISTREE = "commande_enregistree"
RESERVATION_ENREGISTREE = "reservation_enregistree"
RESERVATION_MODIFIEE = "reservation_modifiee"
RESERVATION_ANNULEE = "reservation_annulee"
CARTE = "carte"
AVIS = "avis"
# Tranche 10B-e : les SMS d'une commande changée (la neuve qui en remplace une) ou annulée par un autre appel. Aucun bouton de plus (D) : ils suivent l'interrupteur de la confirmation.
COMMANDE_MODIFIEE = "commande_modifiee"
COMMANDE_ANNULEE = "commande_annulee"
# La liste fermée des déclencheurs de ce module (le portail n'en propose pas d'autres) ; ``heure_changee`` est celui du lot 10 (``heure_caisse.py``).
DECLENCHEURS = (
    COMMANDE_ENREGISTREE, RESERVATION_ENREGISTREE, RESERVATION_MODIFIEE, RESERVATION_ANNULEE, CARTE, AVIS, "heure_changee", COMMANDE_MODIFIEE, COMMANDE_ANNULEE,
)
# Ceux qui n'ont pas d'interrupteur à eux : ils suivent celui d'un autre (leur texte est lu à part, ``texte_de_l_envoi`` : celui du restaurant, sinon celui du catalogue).
SUIT = {COMMANDE_MODIFIEE: COMMANDE_ENREGISTREE, COMMANDE_ANNULEE: COMMANDE_ENREGISTREE}
# Ceux que l'appelant peut demander lui-même par l'outil ``envoyer_un_message``.
A_LA_DEMANDE = (CARTE, AVIS)


DELAI_D_ENVOI_S = 20.0  # D2-37 : le délai propre d'un envoi parti en tâche (hors du délai de 5 s de l'outil) ; passé, il est coupé, sa clé rendue, dit au journal, jamais relancé
_EN_COURS: set[asyncio.Task] = set()


async def attendre_les_envois() -> None:
    """Les envois partis en tâche à part sont finis (la fin d'un test, l'arrêt propre)."""
    if _EN_COURS:
        await asyncio.gather(*list(_EN_COURS), return_exceptions=True)


async def attendre_les_envois_a_l_arret() -> None:
    """L'arrêt propre du serveur (``app.lifespan``) : les envois en cours finissent, ou sont coupés à leur délai (clé rendue). ⛔ Ne lève jamais."""
    try:
        await asyncio.wait_for(attendre_les_envois(), DELAI_D_ENVOI_S + 2)
    except (asyncio.TimeoutError, OSError, RuntimeError) as erreur:
        logger.warning(f"[.mark] Pending messages not awaited at shutdown ({type(erreur).__name__}).")


async def _noter_l_echec(nom_base: str | None, etablissement_id: int, declencheur: str, cause: str, cle: str) -> None:
    """D2-I5 : la ligne du journal que le portail lit, sur une connexion à part (celle de l'appel n'est plus à nous). ⛔ Ne lève jamais."""
    if not nom_base:
        return
    from api.db.bases_clients import connexion as schema
    from api.db.bases_clients.restauration_ecran import noter_un_envoi_en_echec

    try:
        c = await schema.connecter(nom_base)
        try:
            await noter_un_envoi_en_echec(c, etablissement_id, declencheur, cause, cle)
        finally:
            await c.close()
    except (OSError, asyncpg.PostgresError, ValueError) as erreur:
        logger.error(f"[.mark] Message '{declencheur}' failure not written to the journal ({type(erreur).__name__}).")


async def _envoyer_en_tache(organisation_id: int, telephone: str, texte: str, fiche: dict[str, Any], cle: str, declencheur: str, nom_base: str | None, etablissement_id: int) -> None:
    """⛔ Ne lève jamais : un SMS de courtoisie ne défait ni ne retient rien."""
    try:
        envoi = await asyncio.wait_for(sms_resto.envoyer_un_sms(organisation_id, telephone, texte, fiche, cle), DELAI_D_ENVOI_S)
        if envoi is Envoi.PANNE:
            await _noter_l_echec(nom_base, etablissement_id, declencheur, "fournisseur", cle)
    except asyncio.TimeoutError:
        logger.warning(f"[.mark] Message '{declencheur}' not sent: timeout after {DELAI_D_ENVOI_S:g}s (key released, no retry)")
        await _noter_l_echec(nom_base, etablissement_id, declencheur, "delai", cle)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, asyncpg.PostgresError) as erreur:
        logger.error(f"[.mark] Message '{declencheur}' not sent: {type(erreur).__name__}")
        await _noter_l_echec(nom_base, etablissement_id, declencheur, "erreur", cle)


Composeur = Callable[[], Awaitable[tuple[str | None, dict[str, Any]] | None]]


async def envoyer_et_dire_pourquoi(
    connexion: Connexion, organisation_id: int | None, etablissement_id: int, declencheur: str, telephone: str | None, fiche: dict[str, Any], cle_unique: str,
    *, composer: Composeur | None = None, en_tache: bool = False, nom_base: str | None = None,
) -> Envoi:
    """Un SMS si l'envoi de CET établissement pour ``declencheur`` est allumé : ``PARTI``, ``DEJA_FAIT`` (déjà envoyé avec cette clé) ou ``ETEINT`` (le défaut : rien n'est lu de plus), ``REFUSEE`` (pas d'organisation ; pas de mobile français ; pas de compte) ou ``PANNE`` (le fournisseur ou une erreur : on pourra réessayer). ⛔ Ne lève jamais, COMPOSITION COMPRISE.
    ``composer`` (audit de 10B-e) : ce qu'il faut lire pour écrire le SMS (``(telephone, fiche)``, ou ``None`` : rien à dire) se lit ICI, après l'interrupteur (éteint : rien
    n'est lu), dans le même ``try`` que l'envoi : l'appelant n'a ni ``try`` ni lecture à lui, aucune erreur d'un SMS ne coupe une commande."""
    if declencheur not in DECLENCHEURS or organisation_id is None or (not telephone and composer is None):
        return Envoi.REFUSEE
    try:
        envoi = await liaison_db.envoi_actif(connexion, etablissement_id, "sms", SUIT.get(declencheur, declencheur))
        if envoi is None:
            return Envoi.ETEINT
        if composer is not None:
            composition = await composer()
            if composition is None or not composition[0]:
                return Envoi.REFUSEE
            telephone, fiche = composition
        texte = await texte_de_l_envoi(connexion, etablissement_id, declencheur) if declencheur in SUIT else envoi["texte"]
        cle = f"{declencheur}:{etablissement_id}:{cle_unique}"
        if en_tache:  # D2-37 : la réservation ne retient pas son tour sur le fournisseur
            tache = asyncio.ensure_future(_envoyer_en_tache(organisation_id, telephone, texte, fiche, cle, declencheur, nom_base, etablissement_id))
            _EN_COURS.add(tache)
            tache.add_done_callback(_EN_COURS.discard)
            return Envoi.LANCE
        return await sms_resto.envoyer_un_sms(organisation_id, telephone, texte, fiche, cle)
    except Exception as erreur:  # noqa: BLE001 -- ne défait jamais l'action : dit au journal
        logger.error(f"[.mark] Message '{declencheur}' not sent: {type(erreur).__name__}")
        return Envoi.PANNE


async def envoyer_apres(
    connexion: Connexion, organisation_id: int | None, etablissement_id: int, declencheur: str, telephone: str | None, fiche: dict[str, Any], cle_unique: str,
    *, composer: Composeur | None = None, en_tache: bool = False, nom_base: str | None = None,
) -> bool:
    """Comme ``envoyer_et_dire_pourquoi``, pour qui ne veut que savoir si le SMS est parti (la commande enregistrée, la réservation) : ``True`` si parti."""
    return bool(await envoyer_et_dire_pourquoi(connexion, organisation_id, etablissement_id, declencheur, telephone, fiche, cle_unique, composer=composer, en_tache=en_tache, nom_base=nom_base))
