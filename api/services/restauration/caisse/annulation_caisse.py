"""[.mark] Module Restauration, lot 19 bis (K5) : dire à la caisse qu'une commande est ANNULÉE, sans jamais la laisser vivante en cuisine.

Avant : l'annulation passait la commande à ``annulee`` chez nous puis prévenait la caisse ; un échec (réseau, 5xx, 429, commande « pas encore connue ») était avalé avec une ligne de
journal, rien ne la rejouait, et le restaurant préparait une commande que l'agent avait dite annulée. Maintenant l'annulation est GARDÉE « à dire » (``annulation_a_dire_le``) avant
d'être tentée, effacée quand la caisse l'a reçue, et le rattrapage (``rattrapage_des_envois``) la rejoue, espacée ; au ``TENTATIVES_MAX``-ième essai raté une alerte part, UNE fois.
Rejouer une annulation est sans risque (HubRise l'accepte depuis tout statut et deux fois de suite : 04a, 04b) ; une caisse qui ne connaît pas encore la commande (404, 04h, ou recherche
vide) n'a pas encore reçu l'envoi : on réessaie.
"""

from __future__ import annotations

import uuid
from typing import Any

from api.db.bases_clients import restauration_liaison as liaison_db
from api.db.bases_clients.restauration_commande import commande_complete
from api.db.bases_clients.restauration_commun import Connexion
from api.services.restauration.caisse.envoi_caisse import (
    TENTATIVES_MAX,
    TEXTES_D_ALERTE,
    Secours,
    allergie_de_l_alerte,
    au_portail,
    courriel_de_l_alerte,
    identite_de_la_commande,
    l_heure_promise_est_proche,
    ligne_d_allergie,
    marquer_puis_alerter,
    secours_par_defaut,
)
from api.services.restauration.caisse.prises.prise import GesteNonPermis, Prise, PrisePortail
from api.services.restauration.envois_et_sms.secours import NUMERO_MASQUE, secours_de_la_commande
from loguru import logger


RAISON_ANNULATION_PERDUE = "annulation_perdue"  # sa clé dans ``TEXTES_D_ALERTE`` : le SMS ; le courriel est ``texte_de_l_annulation_perdue``


# sa propre marque (CMD-9). F51 (faibles du lot 3, décision du 03/12 18 h 58 « à la fusion ») : son sujet, son texte et son SMS sont lus dans ``TEXTES_D_ALERTE``, une seule écriture
RAISON_ECHOUEE_TENUE_PAR_LA_CAISSE = "echouee_tenue_par_la_caisse"


def texte_de_l_echouee_tenue_par_la_caisse(commande: dict) -> tuple[str, str]:
    """Le sujet et le texte : la commande est échouée (ou refusée) chez nous, la caisse la tient : la saisie à la main ferait deux commandes. Lus dans ``TEXTES_D_ALERTE`` (F51)."""
    court, telephone = identite_de_la_commande(commande)
    entree = TEXTES_D_ALERTE[RAISON_ECHOUEE_TENUE_PAR_LA_CAISSE]
    valeurs = {"court": court, "telephone": telephone, "detail": ""}
    corps = f"{entree.fr.format(**valeurs)}\n{entree.en.format(**valeurs)}\n\nTéléphone : {(commande.get('client') or {}).get('telephone') or NUMERO_MASQUE}\n"
    return entree.sujet.format(**valeurs), corps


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
        if isinstance(prise, PrisePortail):  # R-EV3 (reco validée par Evan) : pas de caisse reliée, le classeur porte l'annulation : notée dite (ni essai ni alerte), mais la caisse n'est PAS informée
            await liaison_db.annulation_dite_a_la_caisse(connexion, etablissement_id, numero_s)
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


async def _echelle(connexion: Connexion, organization_id: int | None, etablissement_id: int, commande: dict, raison: str, modele_sms: str, cle: str, allergie: str = "", *,
                  portail_en_echec: bool = False) -> dict[str, Any]:
    """L'échelle de secours d'une alerte au texte propre : SMS au gérant, jamais de ticket (il la ferait préparer). Portail en échec : le SMS part comme avant P14 (04/12 08 h 49)."""
    return await secours_de_la_commande(connexion, organization_id, etablissement_id, commande, raison, modele_sms=modele_sms, ticket=False, cle=cle, allergie=allergie,
                                        portail_en_echec=portail_en_echec)


async def _alerter(
    connexion: Connexion, organization_id: int | None, etablissement_id: int, numero: str, essais: int, secours: Secours, raison: str = RAISON_ANNULATION_PERDUE
) -> bool:
    """``False`` : aucun canal n'est parti, pas même le portail (R2) ; ``True`` : au moins un (A-1 : écrite au portail = partie, décision du 03/12), ou rien à dire (commande absente)."""
    commande = await commande_complete(connexion, etablissement_id, numero)
    if commande is None:
        return True
    allergie = allergie_de_l_alerte(commande)  # DS-2 (INV-12, P6) : la commande à allergie, son alerte la porte (courriel, SMS, portail)
    alerte_id = await au_portail(connexion, etablissement_id, numero, raison, allergie=allergie or None)  # A-1 (068) : au portail d'abord ; la ligne est la marque de la porte, reprise telle quelle
    echouee = raison == RAISON_ECHOUEE_TENUE_PAR_LA_CAISSE
    sujet, texte = texte_de_l_echouee_tenue_par_la_caisse(commande) if echouee else texte_de_l_annulation_perdue(commande, essais)
    texte += ligne_d_allergie(allergie)
    # 10B-d : le SMS dit « annulez-la en caisse » (la commande, elle, EST en caisse), jamais « NON transmise » ; pas de ticket (il la ferait préparer)
    cle = f"alerte:{etablissement_id}:{numero}:{raison}"
    bilan: Any = await _echelle(connexion, organization_id, etablissement_id, commande, raison, TEXTES_D_ALERTE[raison].sms, cle, allergie,
                                 portail_en_echec=alerte_id is None)  # F51 : le SMS de la table
    # F48 : le journal dit de quelle alerte il s'agit (l'échouée tenue par la caisse n'est pas une annulation)
    logger.info(f"[.mark] Order {numero}: {'failed order held by the till' if echouee else 'cancellation'} rescue ladder {bilan}")
    courriel_parti = await courriel_de_l_alerte(connexion, etablissement_id, organization_id, secours, sujet, texte, alerte_id, panne=False,
                                                quoi=f"Order {numero}: the cancellation rescue message", raison=raison, commande=commande)  # P14 : au restaurant s'il a allumé le courriel
    return alerte_id is not None or courriel_parti or bilan["sms"] > 0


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
