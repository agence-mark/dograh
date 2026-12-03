"""[.mark] Module Restauration, lot 19 bis (K5) : dire à la caisse qu'une commande est ANNULÉE, sans jamais la laisser vivante en cuisine.

Avant : l'annulation passait la commande à ``annulee`` chez nous puis prévenait la caisse ; un échec (réseau, 5xx, 429, commande « pas encore connue ») était avalé avec une ligne de
journal, rien ne la rejouait, et le restaurant préparait une commande que l'agent avait dite annulée. Maintenant l'annulation est GARDÉE « à dire » (``annulation_a_dire_le``) avant
d'être tentée, effacée quand la caisse l'a reçue, et le rattrapage (``rattrapage_des_envois``) la rejoue, espacée ; au ``TENTATIVES_MAX``-ième essai raté une alerte part, UNE fois.
Rejouer une annulation est sans risque (HubRise l'accepte depuis tout statut et deux fois de suite : 04a, 04b) ; une caisse qui ne connaît pas encore la commande (404, 04h, ou recherche
vide) n'a pas encore reçu l'envoi : on réessaie.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any

from api.db.bases_clients import restauration_liaison as liaison_db
from api.db.bases_clients.restauration_commande import commande_complete
from api.db.bases_clients.restauration_commun import Connexion
from api.services.restauration.caisse.envoi_caisse import (
    DELAI_DU_SECOURS,
    TENTATIVES_MAX,
    TEXTES_D_ALERTE,
    Secours,
    identite_de_la_commande,
    l_heure_promise_est_proche,
    marquer_puis_alerter,
    sans_lever,
    secours_par_defaut,
)
from api.services.restauration.caisse.prises.prise import GesteNonPermis, Prise
from api.services.restauration.envois_et_sms import envois
from api.services.restauration.envois_et_sms.secours import NUMERO_MASQUE, secours_de_la_commande
from loguru import logger


RAISON_ANNULATION_PERDUE = "annulation_perdue"  # sa clé dans ``TEXTES_D_ALERTE`` : le SMS ; le courriel est ``texte_de_l_annulation_perdue``


RAISON_ECHOUEE_TENUE_PAR_LA_CAISSE = "echouee_tenue_par_la_caisse"  # sa propre marque (CMD-9) ; le texte et le SMS sont ici, pas dans ``TEXTES_D_ALERTE``
SMS_ECHOUEE_TENUE_PAR_LA_CAISSE = "Client {{telephone}} : commande {{numero_court}} marquée échouée chez nous mais la caisse la tient, vérifiez qu'elle n'est pas saisie deux fois."


def texte_de_l_echouee_tenue_par_la_caisse(commande: dict) -> tuple[str, str]:
    """Le sujet et le texte : la commande est échouée (ou refusée) chez nous, la caisse la tient : la saisie à la main ferait deux commandes."""
    court, telephone = identite_de_la_commande(commande)
    corps = (
        f"La caisse tient la commande {court}, que nous avons marquée échouée : vérifiez qu'elle n'est pas saisie deux fois.\n"
        f"The till holds order {court}, which we marked as failed: check it is not entered twice.\n\n"
        f"Téléphone : {(commande.get('client') or {}).get('telephone') or NUMERO_MASQUE}\n"
    )
    return f"Commande {court} tenue par la caisse : à ne pas saisir deux fois / held by the till", corps


def texte_de_l_annulation_perdue(commande: dict, essais: int) -> tuple[str, str]:
    """Le sujet et le texte : la commande est annulée chez nous mais la caisse ne l'a pas su ; une personne doit l'annuler en caisse (ou vérifier qu'elle n'y est pas)."""
    court, telephone = identite_de_la_commande(commande)
    apres_fr, apres_en = (f" après {essais} essai{'s' if essais > 1 else ''}", f" after {essais} {'tries' if essais > 1 else 'try'}") if essais > 0 else ("", "")  # CMD-12 : la caisse dit elle-même qu'elle la tient
    corps = (
        f"La commande {court} a été annulée mais la caisse ne l'a pas su{apres_fr}. Annulez-la dans la caisse si elle y apparaît, sinon elle sera préparée.\n"
        f"Order {court} was cancelled but the till did not get the news{apres_en}. Cancel it in the till if it shows there, or it will be prepared.\n\n"
        f"Téléphone : {(commande.get('client') or {}).get('telephone') or NUMERO_MASQUE}\n"
    )
    return f"Commande {court} annulée mais pas en caisse / cancelled but still in the till", corps


async def dire_l_annulation(
    connexion: Connexion, organization_id: int | None, etablissement_id: int, prise: Prise | None, numero: str | uuid.UUID, *, secours: Secours | None = None
) -> bool:
    """Garde l'annulation « à dire » puis la dit à la caisse. ``True`` si la caisse l'a reçue. Ne lève jamais (R1 : une panne se voit au journal et le rattrapage rejoue)."""
    numero_s = str(numero)
    try:
        gardee = await liaison_db.garder_l_annulation_a_dire(connexion, etablissement_id, numero_s)  # fausse : jamais envoyée à la caisse, rien à rejouer (un essai est fait quand même)
        if prise is None or not prise.capacites.annulation:
            await liaison_db.annulation_dite_a_la_caisse(connexion, etablissement_id, numero_s)  # cette caisse ne sait pas annuler : rien à rejouer
            return False
        recue = False
        try:
            ref_de_la_caisse = await liaison_db.ref_de_la_commande_de_la_caisse(connexion, etablissement_id, numero_s)
            resultat = await prise.annuler_commande(numero_s, **({"ref_fournisseur": ref_de_la_caisse} if ref_de_la_caisse else {}))
            recue = resultat.statut == "ENVOYEE"  # « REFUSEE » : la caisse ne connaît pas (encore) la commande
        except GesteNonPermis:
            await liaison_db.annulation_dite_a_la_caisse(connexion, etablissement_id, numero_s)
            return False
        except Exception as erreur:  # noqa: BLE001 -- R1 : la caisse en panne ne défait pas l'annulation, le rattrapage la rejoue
            logger.error(f"[.mark] Order {numero_s}: telling the till about the cancellation failed: {type(erreur).__name__}")
        if recue:
            await liaison_db.annulation_dite_a_la_caisse(connexion, etablissement_id, numero_s)
            return True
        if not gardee:
            return False
        essais = await liaison_db.compter_un_essai_d_annulation(connexion, etablissement_id, numero_s)
        # D1-22 : l'heure promise approche (même marge que l'envoi) : le restaurant ne peut plus attendre le dernier essai
        if essais >= TENTATIVES_MAX or await l_heure_promise_est_proche(connexion, await commande_complete(connexion, etablissement_id, numero_s)):
            await marquer_puis_alerter(  # D1-18 : la marque se pose après le départ d'un canal
                connexion, lambda: liaison_db.marquer_l_alerte_d_annulation(connexion, etablissement_id, numero_s),
                lambda: _alerter(connexion, organization_id, etablissement_id, numero_s, essais, secours or secours_par_defaut), defaire=lambda: liaison_db.defaire_l_alerte_d_annulation(connexion, etablissement_id, numero_s), confirmer=lambda: liaison_db.confirmer_l_alerte_d_annulation(connexion, etablissement_id, numero_s), quoi=f"Order {numero_s}: its cancellation never reached the till")
        return False
    except Exception as erreur:  # noqa: BLE001
        logger.error(f"[.mark] Order {numero_s}: keeping the cancellation to tell the till failed: {type(erreur).__name__}")
        return False


async def _echelle(connexion: Connexion, organization_id: int | None, etablissement_id: int, commande: dict, raison: str, modele_sms: str, cle: str) -> dict[str, Any]:
    """L'échelle de secours d'une alerte au texte propre : SMS au gérant, jamais de ticket (il la ferait préparer)."""
    return await secours_de_la_commande(connexion, organization_id, etablissement_id, commande, raison, modele_sms=modele_sms, ticket=False, cle=cle)


async def _alerter(
    connexion: Connexion, organization_id: int | None, etablissement_id: int, numero: str, essais: int, secours: Secours, raison: str = RAISON_ANNULATION_PERDUE
) -> bool:
    """``False`` : aucun canal n'est parti (R2) ; ``True`` : au moins un, ou rien à dire (commande absente)."""
    commande = await commande_complete(connexion, etablissement_id, numero)
    if commande is None:
        return True
    echouee = raison == RAISON_ECHOUEE_TENUE_PAR_LA_CAISSE
    sujet, texte = texte_de_l_echouee_tenue_par_la_caisse(commande) if echouee else texte_de_l_annulation_perdue(commande, essais)
    # 10B-d : le SMS dit « annulez-la en caisse » (la commande, elle, EST en caisse), jamais « NON transmise » ; pas de ticket (il la ferait préparer)
    cle = f"alerte:{etablissement_id}:{numero}:{raison}"
    if echouee:  # sa raison n'est pas dans ``TEXTES_D_ALERTE`` (``envoi_caisse.py``, A-3 en pause) : son SMS est écrit ici
        bilan: Any = await _echelle(connexion, organization_id, etablissement_id, commande, raison, SMS_ECHOUEE_TENUE_PAR_LA_CAISSE, cle)
    else:
        bilan = await secours_de_la_commande(
            connexion, organization_id, etablissement_id, commande, RAISON_ANNULATION_PERDUE, modele_sms=TEXTES_D_ALERTE[RAISON_ANNULATION_PERDUE].sms, ticket=False, cle=cle)
    logger.info(f"[.mark] Order {numero}: cancellation rescue ladder {bilan}")
    courriel_parti = await sans_lever(asyncio.wait_for(secours(organization_id, sujet, texte), DELAI_DU_SECOURS), f"Order {numero}: the cancellation rescue message")
    return courriel_parti or bilan["sms"] > 0


async def alerter_si_la_caisse_tient_une_annulee(
    connexion: Connexion, organization_id: int | None, etablissement_id: int, numero: str, secours: Secours | None = None
) -> str:
    """Clôture lot 3, CMD-12 (tables E15, § B) : la caisse dit « acceptée » (ou plus loin) d'une commande annulée chez nous : l'annulation est perdue, une personne doit l'annuler
    en caisse. Même alerte, même marque (une par commande, CMD-9) que celle du 5e essai raté : ``DEJA`` si elle est déjà partie. Ne lève jamais (R1 : le message de la caisse n'échoue pas)."""
    try:
        return await marquer_puis_alerter(
            connexion, lambda: liaison_db.marquer_l_alerte(connexion, etablissement_id, numero, RAISON_ANNULATION_PERDUE),
            lambda: _alerter(connexion, organization_id, etablissement_id, numero, 0, secours or secours_par_defaut),
            defaire=lambda: liaison_db.defaire_l_alerte(connexion, etablissement_id, numero, RAISON_ANNULATION_PERDUE),
            confirmer=lambda: liaison_db.confirmer_l_alerte(connexion, etablissement_id, numero, RAISON_ANNULATION_PERDUE),
            quoi=f"Order {numero}: the till still holds a cancelled order")
    except Exception as erreur:  # noqa: BLE001
        logger.error(f"[.mark] Order {numero}: alerting about the lost cancellation failed: {type(erreur).__name__}")
        return "perdu"


async def alerter_si_la_caisse_tient_une_echouee(
    connexion: Connexion, organization_id: int | None, etablissement_id: int, numero: str, secours: Secours | None = None
) -> str:
    """Suite de CMD-12 (décision du coordinateur, 03/12) : la caisse dit « acceptée » (ou plus loin) d'une commande que nous avons marquée ``echec`` ou ``refusee`` : le restaurant l'a
    peut-être saisie à la main, il ne doit pas la saisir deux fois. UNE alerte, sa propre marque (CMD-9) ; la commande garde son statut. Ne lève jamais (R1)."""
    raison = RAISON_ECHOUEE_TENUE_PAR_LA_CAISSE
    try:
        return await marquer_puis_alerter(
            connexion, lambda: liaison_db.marquer_l_alerte(connexion, etablissement_id, numero, raison),
            lambda: _alerter(connexion, organization_id, etablissement_id, numero, 0, secours or secours_par_defaut, raison),
            defaire=lambda: liaison_db.defaire_l_alerte(connexion, etablissement_id, numero, raison),
            confirmer=lambda: liaison_db.confirmer_l_alerte(connexion, etablissement_id, numero, raison),
            quoi=f"Order {numero}: the till holds an order we marked as failed")
    except Exception as erreur:  # noqa: BLE001
        logger.error(f"[.mark] Order {numero}: alerting about the failed order held by the till failed: {type(erreur).__name__}")
        return "perdu"


async def dire_au_client_l_annulation_de_la_caisse(connexion: Connexion, organization_id: int | None, etablissement_id: int, numero: str) -> None:
    """CMD-13 (tables § E) : le client apprend que sa commande est annulée PAR LA CAISSE, si le SMS de confirmation est allumé (P14, éteint par défaut) ; une fois par commande
    (la clé de ``envoi_a_la_fin``). La porte (``envois``) lit l'interrupteur d'abord et ne lève jamais."""

    async def composer():
        commande = await commande_complete(connexion, etablissement_id, numero)
        if commande is None:
            return None
        client = commande.get("client") or {}
        return client.get("telephone"), {"prenom": client.get("prenom") or "", "numero_court": commande["numero_court"]}

    await envois.envoyer_apres(connexion, organization_id, etablissement_id, envois.COMMANDE_ANNULEE, None, {}, f"{numero}:annulee", composer=composer)
