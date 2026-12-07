"""[.mark] Module Restauration, lot 10 : l'ENVOI d'une commande enregistrée vers la prise de son établissement, hors du tour de parole, avec le secours.

``envoyer_la_commande`` est le geste unique : la fin de l'appel le lance pour la commande accordée (``envoi_a_la_fin``, § 17), le rattrapage le reprend
(``rattrapage``). Il construit la prise de CET établissement (son accès, jamais celui d'un autre), envoie par ``envoyer_une_commande`` (qui cherche par NOTRE
numéro avant tout renvoi : jamais deux commandes), écrit ``ref_fournisseur`` et dit au flux ce qui a changé.

Ce que la caisse répond ne se dit jamais au client (E-36) : l'agent a déjà dit « c'est enregistré ». Quand l'envoi n'aboutit PAS, une personne doit le savoir :

- la caisse REFUSE la commande (restaurant fermé, prix différent…) : secours tout de suite ;
- la caisse ne répond pas : la reprise est espacée (``commandes_a_reprendre``) ; au ``TENTATIVES_MAX``-ième essai raté, la commande passe en ``echec`` (définitif) et le
  secours part. Le secours = un message aux adresses de notification de l'organisation et de .mark (``notifier``, qui ne lève jamais), avec la commande jointe
  (numéro court, mode, heure, lignes, total, téléphone). Le routage de l'appel vers un humain relève de la téléphonie : non fait ici.
"""

from __future__ import annotations

import asyncio
import hashlib
import uuid
from collections.abc import Awaitable, Callable
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, NamedTuple
from zoneinfo import ZoneInfo

from loguru import logger

from api.db.bases_clients import connexion as base_client
from api.db.bases_clients import restauration
from api.db.bases_clients import restauration_liaison as liaison_db
from api.db.bases_clients.restauration_commande import OU_EN_EST, commande_complete, remplacee_est_annulee
from api.db.bases_clients.restauration_commun import PANNES_DE_BASE, STATUTS_MORTS, Connexion, fuseau_de, maintenant
from api.services.actions_communes.euros import en_euros
from api.services.base_client.rattachement import organisations_rattachees
from api.services.apres_appel.reglages import lire_les_adresses_de_lorganisation
from api.services.commande.note import reunir_les_allergies, separer_l_allergie
from api.services.restauration.appel_et_memoire import flux
from api.services.restauration.caisse.heure_caisse import prevenir_l_appelant
from api.services.restauration.caisse.prises.envoi import EnvoiApplique, envoyer_une_commande
from api.services.restauration.caisse.prises.prise import (
    ContexteDePrise,
    Prise,
    prise_de_l_etablissement,
)
from api.services.restauration.caisse.prises.modification import difference_des_lignes
from api.services.restauration.caisse.qui_prevenir import le_restaurant_l_a_recue
from api.services.restauration.envois_et_sms.secours import LIGNE_REMPLACE, NUMERO_MASQUE, RAISON_ALLERGIE_NON_TRANSMISE, canaux_du_restaurant, secours_de_la_commande

TENTATIVES_MAX = 5
DELAI_DU_SECOURS = 10.0  # D1-18 : secondes laissées au courriel de secours ; coupé, il compte pour « rien parti » (la marque est défaite), il ne garde plus le verrou de la commande
RECHERCHES_EXPIREES_MAX = 3  # D1-21 : au-delà de TENTATIVES_MAX, autant de passages dont la recherche expire (les essais continuent de compter) et la commande est déclarée en échec : jamais « à vérifier » pour toujours
DELAI_DE_LA_RECHERCHE = 8.0  # D1-21 : secondes laissées à la recherche en caisse avant l'échec ; au-delà, la commande reste à vérifier (ni reçue ni échec)
# 10B-c : la raison de l'alerte quand l'ancienne version d'une commande remplacée ne peut pas être retirée par la caisse (elle ne sait pas annuler : l'imprimante)
RAISON_RETIRER_L_ANCIEN_TICKET = "retirer_l_ancien_ticket"
RAISON_ANNULEE_RETIRER_LE_TICKET = "annulee_retirer_le_ticket"  # D1-23 : une simple annulation sur une imprimante seule (rien ne remplace le ticket)
RAISON_NEUVE_NON_PRISE = "neuve_non_prise"  # décision du coordinateur du 04/12 : la neuve annulée ou refusée par la caisse à l'envoi, l'ancienne reste (03 § B)
RAISON_TICKET_NON_IMPRIME = "ticket_non_imprime"  # D1-23 : le ticket est posé et sortira ; ce n'est pas une commande à saisir

Secours = Callable[[int | None, str, str], Awaitable[Any]]


async def organisation_de_la_base(nom_base: str) -> int | None:
    for organisation, nom in await organisations_rattachees():
        if nom == nom_base:
            return organisation
    return None


def identite_de_la_commande(commande: dict) -> tuple[str, str]:
    """Le numéro court (ou les huit premiers signes du numéro) et le téléphone (``-`` sans) que tout message de secours cite : une seule écriture."""
    return commande.get("numero_court") or str(commande["numero"])[:8], (commande.get("client") or {}).get("telephone") or NUMERO_MASQUE


RAISON_ACCORD_RETIRE = "accord_retire"  # 10B-d : le client a retiré son accord (allergie ou annulation) après son oui ; le filet (``rattrapage``) la pose


@dataclass(frozen=True)
class TexteDAlerte:
    """Ce que le RESTAURANT lit pour une raison : le sujet, le corps en français puis en anglais, le SMS. Jamais dit au client (le modèle dit les mots). ``ticket`` : aucune raison
    de la table ne pose le ticket de la COMMANDE (il imprimerait une commande déjà en caisse, prête ou remise : deux préparations). ``ticket_d_alerte`` (A-2, 03 § A) : l'alerte
    grave sort son propre ticket en cuisine, court (l'allergie et la commande), dès qu'une imprimante est liée, une fois par alerte (``resto_ticket_alerte``, 071).
    Remplis par ``{court}``, ``{telephone}``, ``{detail}``."""

    sujet: str
    fr: str
    en: str
    sms: str
    ticket: bool = False
    ticket_d_alerte: bool = False


TEXTES_D_ALERTE: dict[str, TexteDAlerte] = {
    "prete_changement_demande": TexteDAlerte(
        "Commande {court} prête : changement demandé / ready: change asked",
        "La commande {court} est prête : le client voulait la changer ({detail}) et n'a pas eu le restaurant. Rien n'est changé en caisse.",
        "Order {court} is ready: the customer wanted to change it ({detail}) and did not reach the restaurant. Nothing is changed in the till.",
        "Client {{telephone}} : commande {{numero_court}} prête, le client voulait la changer, il n'a pas eu le restaurant : {{detail}}"),
    "prete_annulation_demandee": TexteDAlerte(
        "Commande {court} prête : annulation demandée / ready: cancellation asked",
        "La commande {court} est prête : le client voulait l'annuler et n'a pas eu le restaurant. Rien n'est changé en caisse.",
        "Order {court} is ready: the customer wanted to cancel it and did not reach the restaurant. Nothing is changed in the till.",
        "Client {{telephone}} : commande {{numero_court}} prête, le client voulait l'annuler, il n'a pas eu le restaurant."),
    "introuvable": TexteDAlerte(
        "Commande introuvable : le client n'a pas eu le restaurant / order not found",
        "Un client voulait changer ou annuler une commande introuvable, il n'a pas eu le restaurant. Client {telephone}",
        "A customer wanted to change or cancel an order that was not found, and did not reach the restaurant. Customer {telephone}",
        "Client {{telephone}} : voulait changer ou annuler une commande introuvable, il n'a pas eu le restaurant."),
    "panne_de_base": TexteDAlerte(
        "Commande illisible : le client n'a pas eu le restaurant / order unreadable",
        "Un client voulait changer ou annuler une commande, .mark n'a pas pu la lire, il n'a pas eu le restaurant. Client {telephone}",
        "A customer wanted to change or cancel an order, .mark could not read it, and the customer did not reach the restaurant. Customer {telephone}",
        "Client {{telephone}} : voulait changer ou annuler une commande, .mark n'a pas pu la lire, il n'a pas eu le restaurant."),
    "prete_changee": TexteDAlerte(
        "Commande {court} devenue prête : changement non passé / became ready: change not made",
        "La commande {court} est devenue prête avant l'envoi du changement : rien n'est changé en caisse, le changement n'est PAS passé. Le client l'attend, à faire à la main ou à lui dire : {detail}",
        "Order {court} became ready before the change was sent: nothing is changed in the till, the change was NOT made. The customer is waiting: do it by hand or tell them: {detail}",
        "Client {{telephone}} : commande {{numero_court}} devenue prête, changement NON passé : {{detail}}"),
    "prete_annulee": TexteDAlerte(
        "Commande {court} prête ou remise : annulation à vérifier / ready or handed over: check the cancellation",
        "La commande {court} est prête ou remise : l'annulation du client est partie ou n'a pas pu être posée, vérifiez en cuisine. Rien à ressaisir.",
        "Order {court} is ready or handed over: the customer's cancellation was sent or could not be placed, check in the kitchen. Nothing to enter again.",
        "Client {{telephone}} : commande {{numero_court}} prête ou remise, annulation du client à vérifier en cuisine. Rien à ressaisir."),
    "annulee_et_changee": TexteDAlerte(
        "Commande {court} annulée puis changée : à vérifier / cancelled then changed: check",
        "Commande {court} : le client a annulé l'ancienne version pendant qu'un autre appel la changeait. La nouvelle est partie en caisse : vérifiez avec le client. Rien à ressaisir.",
        "Order {court}: the customer cancelled the old version while another call changed it. The new one was sent to the till: check with the customer. Nothing to enter again.",
        "Client {{telephone}} : commande {{numero_court}} annulée et changée en même temps, la nouvelle est en caisse, vérifiez avec lui."),
    "changee_par_un_autre_appel": TexteDAlerte(
        "Commande {court} changée par un autre appel / changed by another call",
        "La commande {court} a été changée par un autre appel : la nouvelle version n'est pas partie, rien à ressaisir.",
        "Order {court} was changed by another call: the new version was not sent, nothing to enter again.",
        "Client {{telephone}} : commande {{numero_court}} changée par un autre appel, la nouvelle version n'est pas partie, rien à ressaisir."),
    RAISON_RETIRER_L_ANCIEN_TICKET: TexteDAlerte(
        "Commande {court} modifiée : retirez l'ancien ticket / changed: remove the old ticket",
        "La commande {court} est modifiée : retirez l'ancien ticket, le nouveau le remplace.",
        "Order {court} is changed: remove the old ticket, the new one replaces it.",
        "Client {{telephone}} : commande {{numero_court}} modifiée, retirez l'ancien ticket, le nouveau le remplace."),
    RAISON_ANNULEE_RETIRER_LE_TICKET: TexteDAlerte(
        "Commande {court} annulée : retirez son ticket / cancelled: remove its ticket",
        "La commande {court} est annulée par le client : retirez son ticket et ne la préparez pas. Client {telephone}",
        "Order {court} was cancelled by the customer: remove its ticket and do not prepare it. Customer {telephone}",
        "Client {{telephone}} : commande {{numero_court}} ANNULEE, retirez son ticket, ne la preparez pas."),
    RAISON_TICKET_NON_IMPRIME: TexteDAlerte(
        "Commande {court} : ticket pas encore sorti / ticket not printed yet",
        "Le ticket de la commande {court} n'est pas encore sorti de l'imprimante : il sortira dès qu'elle répond. Vérifiez le papier, le capot, le courant et le réseau. Ne la ressaisissez pas avant d'avoir regardé. Client {telephone}",
        "The ticket of order {court} has not come out of the printer yet: it will print as soon as it answers. Check the paper, the cover, the power and the network. Do not key it in again before looking. Customer {telephone}",
        "Client {{telephone}} : commande {{numero_court}}, ticket pas encore sorti, il sortira des que l'imprimante repond (papier, capot, courant, reseau)."),
    RAISON_ACCORD_RETIRE: TexteDAlerte(
        "Commande {court} : accord retiré, ne pas saisir / agreement withdrawn, do not enter",
        "Commande {court} : le client a retiré son accord (allergie ou annulation) après son oui. Ne la saisissez pas, vérifiez avec le client. Client {telephone}",
        "Order {court}: the customer withdrew their agreement (allergy or cancellation) after saying yes. Do not enter it, check with the customer. Customer {telephone}",
        "Client {{telephone}} : commande {{numero_court}}, accord retiré après son oui. Ne la saisissez pas, vérifiez avec lui."),
    RAISON_ALLERGIE_NON_TRANSMISE: TexteDAlerte(
        "Allergie dite au rappel, commande {court} / allergy said on the call back",
        "Commande {court} : allergie dite au rappel, {detail}. La commande est déjà en caisse sans elle : prévenez la cuisine. Rien à ressaisir.",
        "Order {court}: allergy said on the call back, {detail}. The order is already in the till without it: tell the kitchen. Nothing to enter again.",
        "Client {{telephone}} : ALLERGIE {{detail}}, prévenez la cuisine. Commande {{numero_court}} déjà en caisse sans elle.", ticket_d_alerte=True),  # A-2 : grave
    RAISON_NEUVE_NON_PRISE: TexteDAlerte(
        "Commande {court} : la nouvelle version n'est pas prise, l'ancienne reste / new version not taken, the old one stays",
        "La nouvelle version de la commande {court} n'a pas été prise par la caisse ({detail}) : l'ancienne reste en caisse, rien n'est changé. Vérifiez avec le client. Client {telephone}",
        "The new version of order {court} was not taken by the till ({detail}): the old one stays in the till, nothing is changed. Check with the customer. Customer {telephone}",
        "Client {{telephone}} : commande {{numero_court}}, la nouvelle version n'a pas été prise par la caisse, l'ancienne reste. Vérifiez avec lui."),
    "echouee_tenue_par_la_caisse": TexteDAlerte(  # CMD-12 (décision « suite CMD-12 rendue », 03/12) : la caisse tient une commande que nous avons marquée échouée
        "Commande {court} tenue par la caisse : à ne pas saisir deux fois / held by the till",
        "La caisse tient la commande {court}, que nous avons marquée échouée : vérifiez qu'elle n'est pas saisie deux fois.",
        "The till holds order {court}, which we marked as failed: check it is not entered twice.",
        "Client {{telephone}} : commande {{numero_court}} marquée échouée chez nous mais la caisse la tient, vérifiez qu'elle n'est pas saisie deux fois."),
    "annulation_perdue": TexteDAlerte(  # le courriel garde son texte (``texte_de_l_annulation_perdue``) ; le SMS dit l'essentiel
        "", "", "",
        "Client {{telephone}} : commande {{numero_court}} annulée chez nous, la caisse ne l'a pas reçue, annulez-la en caisse."),
}
RAISONS_SANS_COMMANDE = frozenset({"introuvable", "panne_de_base"})  # le client n'a pas retrouvé sa commande : seul son téléphone est connu
RAISONS_AU_COURRIEL_PROPRE = frozenset({"annulation_perdue"})
# Un envoi raté : la commande n'est PAS en caisse, « saisir à la main » est vrai ; texte, SMS, ticket et clé inchangés (liste fermée, par le début de la raison)
RAISONS_A_SAISIR = (
    "refus de la caisse :", "erreur de .mark, pas de la caisse", "la caisse refuse notre accès", "la caisse ne répond pas", "commande retenue d'un appel qui n'a jamais fini",
)
RAISONS_AU_TEXTE_PROPRE = ("restée nouvelle depuis ",)  # la commande est arrivée en caisse : texte et SMS d'avant, sans ticket


def _fiche_de_la_commande(commande: dict) -> str:
    """Le bloc que tout courriel de secours joint : mode, heure, téléphone, total, lignes, note."""
    lignes = "\n".join(f"  {l['quantite']} x {l['nom']}" + (f" ({l['note']})" if l.get("note") else "") for l in commande.get("lignes") or [])
    heure = commande.get("heure_annoncee")  # V-6, Q4-3 : sans heure, « à confirmer » (le client attend l'appel du restaurant), jamais « dès que possible »
    corps = (
        f"Mode : {commande['mode']}\nHeure annoncée : {heure.strftime('%d/%m %H:%M') if heure else 'à confirmer'}\n"
        f"Téléphone : {(commande.get('client') or {}).get('telephone') or NUMERO_MASQUE}\nTotal : {en_euros(commande['total'])}\n\n{lignes}\n"
    )
    if commande.get("note"):
        corps += f"\nNote : {commande['note']}\n"
    return corps


def detail_du_changement_perdu(commande: dict) -> str:
    """La différence que le client voulait, comme la tête de la modification l'écrit (``difference_des_lignes``) : pour ``prete_changee``."""
    modification = commande.get("modification") or {}
    return difference_des_lignes(modification.get("lignes_avant") or [], commande.get("lignes") or [], modification) if modification else ""


def allergie_de_l_alerte(commande: dict | None, dite: str = "") -> str:
    """DS-2 (INV-12, P6) : l'allergie que toute alerte de cette commande porte : celle que l'appelant donne (dite dans l'appel) réunie à celle écrite en tête de la note de la
    commande (``separer_l_allergie``, la note relue en base : le filet sans fiche la lit là ; le retrait l'y écrit). Vide : aucune."""
    de_la_note = separer_l_allergie((commande or {}).get("note"))[0]
    return reunir_les_allergies(str(dite or "").strip() or None, de_la_note) or ""


def ligne_d_allergie(allergie: str) -> str:
    """La ligne du courriel qui dit l'allergie (DS-2 : toute alerte d'une commande à allergie la porte) ; vide sans allergie."""
    return f"Allergie dite : {allergie} / Allergy said: {allergie}\n" if allergie else ""


def texte_du_secours(commande: dict | None, raison: str, detail: str = "", telephone: str = "", allergie: str = "", court: str = "") -> tuple[str, str]:
    """Le sujet et le texte du secours. Une raison de ``TEXTES_D_ALERTE`` a son texte (la commande n'est pas à saisir) ; toute autre est un envoi raté : la commande est jointe pour
    qu'une personne la saisisse à la main (texte d'avant, à l'octet). ``commande`` est ``None`` pour une raison sans commande (``RAISONS_SANS_COMMANDE``)."""
    entree = TEXTES_D_ALERTE.get(raison)
    if entree is None:
        assert commande is not None, raison
        court, _ = identite_de_la_commande(commande)
        corps = (
            f"La commande {court} n'a pas pu être transmise à la caisse ({raison}). Elle est enregistrée ; il faut la saisir à la main.\n"
            f"Order {court} could not be sent to the till ({raison}). It is saved; please enter it by hand.\n"
            f"{ligne_d_allergie(allergie)}\n{_fiche_de_la_commande(commande)}"  # DS-2 (décision du 06/12, sécurité d'abord) : l'allergie donnée est dite même si la note ne l'écrit pas ; sans allergie, texte d'avant, à l'octet
        )
        if commande.get("modification"):  # 10B-c : une neuve qui en remplace une déjà partie ; le restaurant corrige l'ancienne
            corps = f"{LIGNE_REMPLACE.format(court=commande['modification']['remplace'])}\n{corps}"
        return f"Commande {court} non transmise à la caisse / not sent to the till", corps
    court, tel = identite_de_la_commande(commande) if commande else (court, telephone or NUMERO_MASQUE)
    if raison == "prete_changee" and commande and commande.get("modification"):
        court = commande["modification"]["remplace"]  # l'ANCIENNE : c'est elle que le restaurant connaît
        detail = detail or detail_du_changement_perdu(commande)
    valeurs = {"court": court, "telephone": tel, "detail": detail}
    corps = f"{entree.fr.format(**valeurs)}\n{entree.en.format(**valeurs)}\n"
    corps += ligne_d_allergie(allergie)  # l'allergie dite dans l'appel (``allergie_de_la_commande``) part avec l'alerte : la cuisine doit la savoir
    if commande:
        corps += f"\n{_fiche_de_la_commande(commande)}"
    return entree.sujet.format(**valeurs), corps


# A-3 (03-envoi-et-alertes § A et B, INV-24) : .mark ne reçoit que SES pannes (caisse muette, accès refusé, erreur de notre code, total non relu, base illisible) ; toute autre raison
# est une affaire du restaurant seul. Le secours garde sa forme (organisation, sujet, texte) : la porte (``portee_du_secours``) pose sa portée pour le secours par défaut, qui l'envoie à ``notifier``.
# P3 ter (audit P3 du 06/12) : deux portées seulement, « organisation » et « mark », écrites en clair ; jamais « tous » (le texte du restaurant n'est jamais envoyé aussi à .mark).
RAISONS_DE_PANNE_DE_MARK = frozenset({"erreur de .mark, pas de la caisse", "la caisse refuse notre accès", "la caisse ne répond pas", "panne_de_base"})
_PORTEE_DU_SECOURS: ContextVar[str] = ContextVar("portee_du_secours", default="organisation")


@contextmanager
def portee_du_secours(portee: str):
    """Le secours lancé dans ce bloc part à la portée dite en clair : ``"organisation"`` (le restaurant, son texte complet) ou ``"mark"`` (.mark, son texte court : ``envoyer_a_mark``). À poser AVANT
    de créer la tâche (``wait_for``). Toute autre valeur, « tous » compris, lève : le test d'inventaire (``test_proprete_p3bis_inventaire_des_portees``) lit la structure du code."""
    if portee not in ("organisation", "mark"):
        raise ValueError(f"portée du secours : « organisation » ou « mark », pas {portee!r}")
    jeton = _PORTEE_DU_SECOURS.set(portee)
    try:
        yield
    finally:
        _PORTEE_DU_SECOURS.reset(jeton)


async def secours_par_defaut(organization_id: int | None, sujet: str, texte: str) -> Any:
    """Le courriel : au restaurant seul (A-3), ou à .mark seul quand la porte (``portee_du_secours``) le dit (``envoyer_a_mark``). Sans organisation (un essai), une alerte du restaurant seul n'a
    aucun destinataire : elle reste au journal, compte comme dite (la marque n'est PAS défaite : aucun rejeu sans fin ; A-3 suite, décision du 03/12)."""
    from api.services.apres_appel import notification

    portee = _PORTEE_DU_SECOURS.get()
    if organization_id is None and portee == "organisation":
        logger.error(f"[.mark] Alert without an organization, kept in the log only: {sujet}")
        return ["journal"]
    if portee == "mark":
        return await notification.notifier(organization_id, sujet, texte, portee="mark")
    return await notification.notifier(organization_id, sujet, texte, portee="organisation")


# P3 (lot propreté, note du 04/12 § 2a, Q-N1) : .mark ne reçoit jamais le texte du restaurant. Le restaurant garde le courriel complet (il rappelle son client) ; .mark reçoit le type
# de panne, le restaurant, le numéro de commande et « Détail au portail » : aucun téléphone, allergie, nom, adresse ni montant du client.
TYPES_DE_PANNE = {
    "erreur de .mark, pas de la caisse": "erreur de .mark, commande non transmise",
    "la caisse refuse notre accès": "accès refusé par la caisse",
    "la caisse ne répond pas": "caisse muette",
    "panne_de_base": "commande illisible en base",
    "total_non_relu": "total non relu en caisse",
    "allergie_non_transmise": "allergie non transmise, base illisible",
    "heure_a_confirmer": "heure à confirmer, écriture au portail impossible",
}
PANNE_GENERIQUE = "panne de .mark"


def texte_pour_mark(raison: str, restaurant: str, numero: str | None = None, *, portail_en_echec: bool = False) -> tuple[str, str]:
    """Le sujet et le texte qui partent à .mark pour une panne ``raison`` : jamais une donnée du client (le type vient d'une liste fermée, jamais de la raison libre : un refus de caisse
    peut citer le client). ``numero`` : le numéro court de la commande, absent pour une alerte sans commande."""
    type_de_panne = TYPES_DE_PANNE.get(raison, PANNE_GENERIQUE)
    if portail_en_echec:
        type_de_panne += " (écriture au portail impossible)"
    commande = f" Commande {numero}." if numero else ""
    fin = "L'alerte n'a pas pu être écrite au portail : voir le courriel du restaurant." if portail_en_echec else "Détail au portail."  # portail en échec : il n'y a rien à lire au portail
    return f"Panne : {type_de_panne} ({restaurant})", f"Panne : {type_de_panne}. Restaurant : {restaurant}.{commande} {fin}\n"


async def nom_du_restaurant(connexion, etablissement_id: int | None, organization_id: int | None = None) -> str:
    """Le nom du site (``mark.site.nom``), pour dire à .mark de quel restaurant il s'agit. Ne lève jamais ; illisible : l'organisation, ou « inconnu »."""
    if connexion is not None and etablissement_id is not None:
        try:
            nom = await connexion.fetchval("SELECT nom FROM mark.site WHERE id = $1", etablissement_id)
            if nom:
                return str(nom)
        except Exception as erreur:  # noqa: BLE001 -- dire une panne ne doit pas en faire une seconde
            logger.error(f"[.mark] Name of site {etablissement_id} unreadable: {type(erreur).__name__}")
    return f"organisation {organization_id}" if organization_id is not None else "inconnu"


class PanneAMark(NamedTuple):
    """Ce que .mark apprend d'une panne : des identifiants et un type, jamais un texte. ``raison`` : une clé de ``TYPES_DE_PANNE`` (liste fermée) ; ``etablissement_id`` : le site, dont ``envoyer_a_mark``
    lit le nom ; ``commande`` : la commande, dont ``envoyer_a_mark`` tire le numéro court (``identite_de_la_commande``). Aucun champ de texte libre (réaudit P3 du 06/12, décision n° 1)."""

    raison: str
    etablissement_id: int | None = None
    commande: dict | None = None
    portail_en_echec: bool = False


async def envoyer_a_mark(secours: Secours, connexion, organization_id: int | None, etablissement_id: int | None, raison: str, commande: dict | None, quoi: str, *, portail_en_echec: bool = False) -> bool:
    """LA porte des envois à .mark seul (portée ``mark``), la seule fonction qui la pose (``test_proprete_p3quinquies_verrou_des_chemins_vers_mark``). Aucun texte libre en paramètre : l'appelant ne
    passe que des identifiants (le site, la commande) et le type de panne (``raison``, liste fermée). Le nom du restaurant est lu ICI d'après le site (ou l'organisation), le numéro court est tiré ICI
    de la commande (``identite_de_la_commande``) : .mark ne peut recevoir aucune donnée du client. ``quoi`` ne sert qu'au journal. Ne lève jamais ; ``False`` : rien n'est parti."""
    restaurant = await nom_du_restaurant(connexion, etablissement_id, organization_id)
    numero = identite_de_la_commande(commande)[0] if commande else None
    sujet, texte = texte_pour_mark(raison, restaurant, numero, portail_en_echec=portail_en_echec)
    with portee_du_secours("mark"):
        return await sans_lever(asyncio.wait_for(secours(organization_id, sujet, texte), DELAI_DU_SECOURS), quoi)


async def envoyer_au_restaurant_et_a_mark(secours: Secours, connexion, organization_id: int | None, sujet: str, texte: str, quoi: str, *, restaurant: bool, mark: PanneAMark | None) -> tuple[bool, bool]:
    """Deux envois distincts : au restaurant (son texte complet, portée ``organisation``) si ``restaurant``, à .mark (son texte court, composé par ``envoyer_a_mark``) si ``mark`` est donné. Rend ``(dit, parti_restaurant)`` : ``dit`` est faux si le restaurant devait être prévenu et ne l'a pas été (le courriel court à .mark ne le prévient pas : la marque se défait, le
    rejeu alerte), sauf s'il n'a aucune adresse et que .mark a reçu le sien ; sinon ce que .mark a reçu."""
    parti_restaurant = False
    if restaurant:
        with portee_du_secours("organisation"):
            parti_restaurant = await sans_lever(asyncio.wait_for(secours(organization_id, sujet, texte), DELAI_DU_SECOURS), quoi)
    parti_mark = await envoyer_a_mark(secours, connexion, organization_id, mark.etablissement_id, mark.raison, mark.commande, quoi, portail_en_echec=mark.portail_en_echec) if mark is not None else False
    if restaurant and not parti_restaurant and parti_mark and await _restaurant_sans_adresse(organization_id):
        return True, parti_restaurant  # revue « alertes caisse », point 1 : .mark l'a reçue et le restaurant n'a personne à qui l'envoyer : dite (sinon la marque se défait et .mark reçoit un courriel par rejeu)
    return (parti_restaurant if restaurant else parti_mark), parti_restaurant


async def _restaurant_sans_adresse(organization_id: int | None) -> bool:
    """Vrai quand le restaurant n'a aucune adresse de notification (ou aucune organisation) : son courriel n'a aucun destinataire, ce n'est pas un envoi raté. Ne lève jamais : une lecture qui échoue veut dire « on ne sait pas » (``False``, l'alerte reste non dite, le rejeu repart)."""
    if organization_id is None:
        return True
    try:
        return not await lire_les_adresses_de_lorganisation(organization_id)
    except Exception as erreur:  # noqa: BLE001
        logger.error(f"[.mark] Notification addresses of organization {organization_id} unreadable: {type(erreur).__name__}")
        return False


async def _dire(connexion, organization_id: int | None, etablissement_id: int, numero: str, avant: str | None, apres: str | None) -> None:
    if organization_id is not None and avant and apres and avant != apres:
        await flux.emettre(organization_id, etablissement_id, "commande.statut", {"numero": numero, "de": avant, "vers": apres, "source": "agent"})


async def l_heure_promise_est_proche(connexion, commande: dict | None) -> bool:
    """A3 : vrai quand la commande a une heure promise à la personne et qu'elle tombe dans la marge (ou est passée) : la reprise espacée ne peut plus attendre, le restaurant doit la saisir à la main."""
    promise = (commande or {}).get("heure_annoncee")
    return promise is not None and promise - await maintenant(connexion) <= liaison_db.MARGE_AVANT_L_HEURE


RECUE, ABSENTE, A_VERIFIER = "recue", "absente", "a_verifier"  # ce que rend ``_la_caisse_l_a_deja`` : trouvée, pas là, ou la recherche a expiré (on ne sait pas)


async def _la_caisse_l_a_deja(connexion, etablissement_id: int, prise: Prise, numero: str) -> str:
    """D1-21 : avant de dire « à saisir à la main », une recherche en caisse par NOTRE numéro : trouvée = reçue (un POST expiré peut avoir abouti ; la ressaisir fait deux préparations). Son identifiant
    est gardé ; la veille « restée nouvelle » reprend. Une recherche qui lève, ou une caisse qui ne sait pas chercher : ``ABSENTE`` (la commande reste à saisir à la main, comme avant). Une recherche
    qui EXPIRE (``DELAI_DE_LA_RECHERCHE``) : ``A_VERIFIER`` : ni reçue ni échec, le filet repasse."""
    trouvees: list[Any] = []

    async def chercher() -> None:
        recherche = asyncio.ensure_future(prise.chercher_commande(numero))
        fini, _ = await asyncio.wait({recherche}, timeout=DELAI_DE_LA_RECHERCHE)  # seul NOTRE délai fait « à vérifier » : un délai du réseau lui-même lève et reste un échec de recherche
        if not fini:
            recherche.cancel()
            trouvees.append(A_VERIFIER)
            return
        trouvees.append(recherche.result())

    if not await sans_lever(chercher(), f"Order {numero}: the last look-up before declaring the failure"):
        return ABSENTE
    connue = trouvees[0]
    if connue is A_VERIFIER:
        logger.warning(f"[.mark] Order {numero}: the look-up in the {prise.nom} socket timed out, the order stays to be checked")
        return A_VERIFIER
    if connue is None:
        return ABSENTE
    await liaison_db.poser_ref_fournisseur(connexion, etablissement_id, numero, connue.get("ref_fournisseur"))
    logger.info(f"[.mark] Order {numero}: found in the {prise.nom} socket before the failure was declared, it is received")
    return RECUE


async def envoyer_la_commande(
    organization_id: int | None, nom_base: str, etablissement_id: int, numero: str | uuid.UUID, *, transport: Any = None, secours: Secours | None = None,
    connexion: Connexion | None = None,
) -> EnvoiApplique | None:
    """Envoie (ou reprend l'envoi de) UNE commande de CET établissement. Ne lève jamais (R1 : l'échec se voit au journal, au flux et par le secours)."""
    secours = secours or secours_par_defaut
    propre = connexion is None
    try:
        c = connexion or await base_client.connecter(nom_base)
    except Exception as erreur:  # noqa: BLE001
        logger.error(f"[.mark] Order {numero}: no connection to send it: {type(erreur).__name__}")
        return None
    try:
        numero_s = str(numero)
        avant = await liaison_db.etat_de_la_commande(c, etablissement_id, numero_s)
        if avant is None:
            return None  # pas une commande de cet établissement
        if avant["annulation_demandee_par"]:
            # 10B-c (C3) : un appel a demandé son annulation ; sa fin (ou le filet) la règle : elle ne part plus
            logger.info(f"[.mark] Order {numero_s}: its cancellation was asked during a call, it is not sent")
            return None
        if avant["remplacee"]:
            # 10B-c (audit) : une neuve qui tient la remplace ; c'est la neuve qui part (puis annule celle-ci), jamais l'ancien ticket avant le nouveau
            logger.info(f"[.mark] Order {numero_s}: a newer version replaces it, it is not sent")
            return None
        prise = await prise_de_l_etablissement(ContexteDePrise(c, organization_id, etablissement_id, nom_base, transport))
        issue = await envoyer_une_commande(c, etablissement_id, prise, numero_s)
        apres = await liaison_db.etat_de_la_commande(c, etablissement_id, numero_s)
        await _dire(c, organization_id, etablissement_id, numero_s, avant["statut"], apres["statut"] if apres else None)
        if apres and apres["heure_annoncee"] is not None and apres["heure_annoncee"] != avant["heure_annoncee"]:
            # La caisse a répondu avec SON heure (temps de préparation allongé) : le classeur l'a reprise (``envoi``), le flux et l'appelant le savent.
            if organization_id is not None:
                await flux.emettre(organization_id, etablissement_id, "commande.heure", {"numero": numero_s, "heure_annoncee": apres["heure_annoncee"]})
            await prevenir_l_appelant(c, organization_id, etablissement_id, numero_s, apres["heure_annoncee"])
        # décision du coordinateur du 04/12 02 h 23 : « l'ancienne reste » seulement si elle VIT (même règle que ``hubrise_reception``) ; morte, la neuve est une commande seule
        ancienne_vivante = bool(avant["remplace"]) and await remplace_une_version_vivante(c, etablissement_id, numero_s)
        await _suites_de_l_envoi(c, organization_id, etablissement_id, prise, numero_s, avant, issue, secours, ancienne_vivante=ancienne_vivante)
        if issue.issue == "refusee" and ancienne_vivante:
            pass  # décision du 04/12 : une neuve refusée laisse l'ancienne ; sa seule alerte (« neuve_non_prise ») est dite par ``_suites_de_l_envoi``
        elif issue.issue == "refusee":
            await alerter(c, organization_id, etablissement_id, numero_s, secours, f"refus de la caisse : {issue.resultat.raison if issue.resultat else 'autre'}")
        elif issue.issue == "echec_code":
            # Lot 16 : une erreur de NOTRE code : alerte tout de suite au restaurant et à .mark, sans les cinq essais d'une panne de caisse
            if organization_id is not None:
                await flux.emettre(organization_id, etablissement_id, "commande.statut", {"numero": numero_s, "de": "envoyee", "vers": "echec", "source": "agent"})
            await alerter(c, organization_id, etablissement_id, numero_s, secours, "erreur de .mark, pas de la caisse")
        elif issue.issue == "echec_acces":
            # A4 : un refus définitif de la caisse (accès retiré, droits, adresse) : rien à rejouer, le restaurant est prévenu tout de suite
            if organization_id is not None:
                await flux.emettre(organization_id, etablissement_id, "commande.statut", {"numero": numero_s, "de": "envoyee", "vers": "echec", "source": "agent"})
            await alerter(c, organization_id, etablissement_id, numero_s, secours, "la caisse refuse notre accès")
        elif issue.issue == "a_reprendre":
            await _a_reprendre(c, organization_id, etablissement_id, prise, numero_s, avant, apres, secours)
        return issue
    except Exception as erreur:  # noqa: BLE001 -- R1 : une commande jamais perdue : elle reste à reprendre, l'échec est au journal
        logger.error(f"[.mark] Order {numero}: the send failed: {type(erreur).__name__}")
        return None
    finally:
        if propre:
            await c.close()


async def _a_reprendre(c, organization_id: int | None, etablissement_id: int, prise: Prise, numero_s: str, avant: dict, apres: dict | None, secours: Secours) -> None:
    """L'envoi a raté sans être refusé : un essai de plus ; la commande passe en échec (et le restaurant doit la saisir) seulement quand la caisse n'a rien reçu."""
    essais = await liaison_db.compter_un_essai_rate(c, etablissement_id, numero_s, ajouter=avant["statut"] == "envoyee")
    # Une commande qui a déjà sa référence chez la caisse y EST : jamais « echec » ni « saisissez-la » (deux préparations) ; l'alerte « restée nouvelle » veille sur elle.
    deja_en_caisse = bool(apres and apres["ref_fournisseur"])
    proche = await l_heure_promise_est_proche(c, apres)
    ou_en_est = await _la_caisse_l_a_deja(c, etablissement_id, prise, numero_s) if not deja_en_caisse and (essais >= TENTATIVES_MAX or proche) else RECUE
    # une recherche expirée loin de l'heure promise : ni reçue ni échec, le filet repasse ; près de l'heure, le restaurant doit la saisir à la main
    sans_heure_ou_trop_souvent = apres is None or apres["heure_annoncee"] is None or essais >= TENTATIVES_MAX + RECHERCHES_EXPIREES_MAX
    if ou_en_est == ABSENTE or (ou_en_est == A_VERIFIER and (proche or sans_heure_ou_trop_souvent)):
        pas = await restauration.changer_statut(c, etablissement_id, numero_s, "envoyee", "echec", "mark")
        if pas.statut == "OK":  # reprise 5 : annonce et alerte seulement si le statut est VRAIMENT passé à « echec »
            await liaison_db.marquer_la_cause_de_l_echec(c, etablissement_id, numero_s, "caisse")
            if organization_id is not None:
                await flux.emettre(organization_id, etablissement_id, "commande.statut", {"numero": numero_s, "de": "envoyee", "vers": "echec", "source": "agent"})
            await alerter(c, organization_id, etablissement_id, numero_s, secours, "la caisse ne répond pas")


async def _suites_de_l_envoi(connexion, organization_id: int | None, etablissement_id: int, prise: Prise, numero: str, avant: dict, issue: EnvoiApplique,
                             secours: Secours, *, ancienne_vivante: bool = False) -> None:
    """Ce qui suit l'envoi, quelle qu'en soit l'issue : 10B-c (X8) la neuve est en caisse, ALORS l'ancienne qu'elle remplace est retirée (créer puis annuler ; un envoi raté
    la laisse intacte ; une coupure entre les deux : le filet la retire, ``retirer_l_ancienne``) ; puis le restaurant est prévenu d'un écart de total ou d'un total que
    la caisse n'a pas relu."""
    if ancienne_vivante and (issue.issue == "refusee" or issue.annulee_par_la_caisse or await _annulee_par_la_caisse_en_course(connexion, etablissement_id, numero, issue)):
        # décision du coordinateur du 04/12 : la neuve n'a pas été prise par la caisse (refusée, ou rendue annulée) : l'ancienne reste, le restaurant le sait UNE fois ; le client,
        # dont la commande (l'ancienne) tient, n'apprend aucune « annulation »
        detail = "annulée par la caisse" if issue.issue != "refusee" else f"refusée : {issue.resultat.raison if issue.resultat and issue.resultat.raison else 'autre'}"
        await dire_la_neuve_non_prise(connexion, organization_id, etablissement_id, numero, secours, detail)
    elif issue.issue == "envoyee" and ancienne_vivante and issue.statut not in STATUTS_MORTS:  # décision du 04/12 : l'ancienne n'est retirée que si la neuve est reçue
        await retirer_l_ancienne(connexion, organization_id, etablissement_id, prise, str(avant["remplace"]), secours)
    elif issue.annulee_par_la_caisse:
        # décision du 04/12 01 h 27 (famille de CMD-13) : le client l'apprend par le geste public de l'annulation par la caisse (SMS si la confirmation est allumée, clé
        # ``{numero}:annulee`` : jamais deux SMS, même si la caisse le redit ensuite par un message)
        from api.services.restauration.caisse.envoi_a_la_fin import dire_la_commande_annulee_par_la_caisse

        await dire_la_commande_annulee_par_la_caisse(connexion, organization_id, etablissement_id, numero)
    if issue.ecart_de_total is not None:
        await _prevenir_d_un_ecart_de_total(connexion, organization_id, etablissement_id, numero, secours, *issue.ecart_de_total)
    if issue.total_non_relu:
        await _prevenir_d_un_total_non_relu(connexion, organization_id, etablissement_id, numero, secours)


async def _annulee_par_la_caisse_en_course(connexion, etablissement_id: int, numero: str, issue: EnvoiApplique) -> bool:
    """Faible de l'audit CMD-14 (04/12 02 h 03) : la caisse dit la neuve annulée, mais un autre geste (son message) l'a passée « annulée » juste avant ce pas (``DEJA_FAIT`` :
    ``annulee_par_la_caisse`` est faux) : c'est la même neuve non prise, l'ancienne reste ; l'alerte ``neuve_non_prise`` est dite ici aussi (sa marque : une fois)."""
    if issue.issue != "envoyee" or issue.statut != "annulee" or issue.annulee_par_la_caisse:
        return False
    etat = await liaison_db.etat_de_la_commande(connexion, etablissement_id, numero)
    return etat is not None and etat["statut"] == "annulee" and etat.get("cause_annulation") == "caisse"


async def ou_en_est_chez_la_caisse(prise: Prise | None, etat: dict) -> str:
    """10B-c (E6) : où en est la commande, relue chez la caisse quand sa fiche le permet (10B-a), sinon d'après son statut en base ; une lecture impossible vaut le statut
    en base (jamais un mot deviné)."""
    if prise is not None and prise.capacites.relit_une_commande:
        relue = await prise.relire_commande(etat["numero"], etat["ref_fournisseur"])
        if not relue.lecture_impossible and relue.ou_en_est:
            return relue.ou_en_est
    return OU_EN_EST[etat["statut"]]


async def annuler_en_caisse(connexion, organization_id: int | None, etablissement_id: int, prise: Prise | None, numero: str, secours: Secours, *, remplacee: bool = False) -> bool:
    """10B-c : le geste unique qui annule une commande déjà partie (la version remplacée, ou une annulation demandée par un autre appel) : ``annulee`` en base par le
    chemin fermé (un seul geste passe, rejoué : rien), le flux le sait, puis la caisse par ``dire_l_annulation`` (gardée « à dire », 5 essais, alerte) ; une caisse qui ne
    sait pas annuler (l'imprimante) : le restaurant est alerté de retirer l'ancien ticket. ``True`` si ce geste l'a annulée."""
    from api.services.restauration.caisse.annulation_caisse import dire_l_annulation

    etat = await liaison_db.etat_de_la_commande(connexion, etablissement_id, numero)
    if etat is None:
        return False
    async with connexion.transaction():  # second audit de Pierre (point 13) : « annulée chez nous » et « à dire à la caisse » tiennent ou tombent ensemble (jamais annulée sans être à dire)
        if (await restauration.changer_statut(connexion, etablissement_id, numero, etat["statut"], "annulee", "agent", cause="remplacee" if remplacee else "client")).statut != "OK":
            return False
        await liaison_db.garder_l_annulation_a_dire(connexion, etablissement_id, numero)  # rejouable : ``dire_l_annulation`` la reprend telle qu'elle est
    if etat["statut"] != "retenue":  # audit de Pierre (point 4) : une retenue n'a jamais été dite au portail (``commande.creee`` part avec l'envoi) : aucun événement
        await _dire(connexion, organization_id, etablissement_id, numero, etat["statut"], "annulee")
    if not le_restaurant_l_a_recue(etat):  # clôture lot 1 : la règle P3 est ``qui_prevenir``
        return True
    if prise is not None and prise.capacites.annulation:
        await dire_l_annulation(connexion, organization_id, etablissement_id, prise, numero, secours=secours)
    else:
        # D1-23 : sur une imprimante seule, une version remplacée se retire (« le nouveau la remplace »), une simple annulation se retire sans nouveau ticket
        await alerter(connexion, organization_id, etablissement_id, numero, secours, RAISON_RETIRER_L_ANCIEN_TICKET if remplacee else RAISON_ANNULEE_RETIRER_LE_TICKET)
    return True


async def remplace_une_version_vivante(connexion, etablissement_id: int, numero: str) -> bool:
    """Décision du coordinateur du 04/12 02 h 03 : la commande ``numero`` remplace-t-elle une version encore vivante (ni annulée, ni refusée, ni en échec) ?"""
    etat = await liaison_db.etat_de_la_commande(connexion, etablissement_id, numero)
    if etat is None or not etat["remplace"]:
        return False
    ancienne = await liaison_db.etat_de_la_commande(connexion, etablissement_id, str(etat["remplace"]))
    # Laissé (faible noté à l'audit 3 de CMD-14, 04/12 02 h 53) : une ancienne en ``echec`` que le restaurant a saisie à la main compte « morte » ici ; cas rare (la saisie à la
    # main d'une ancienne échouée, puis une neuve refusée ou annulée par la caisse), à revoir si un essai le montre
    return ancienne is not None and ancienne["statut"] not in STATUTS_MORTS


async def une_autre_version_tient(connexion, etablissement_id: int, numero: str) -> bool:
    """Décision du coordinateur du 04/12 02 h 03 : une AUTRE version du remplacement tient (une neuve vivante remplace ``numero``, ``REMPLACEE_PAR_UNE_NEUVE`` ; ou ``numero`` remplace
    une version vivante) : la commande du client existe encore, jamais un SMS « annulée »."""
    etat = await liaison_db.etat_de_la_commande(connexion, etablissement_id, numero)
    return etat is not None and (bool(etat["remplacee"]) or await remplace_une_version_vivante(connexion, etablissement_id, numero))


async def dire_la_neuve_non_prise(connexion, organization_id: int | None, etablissement_id: int, numero: str, secours: Secours, detail: str) -> None:
    """Décision du coordinateur du 04/12 : la neuve ``numero`` n'a pas été prise par la caisse (à l'envoi, ou annulée ensuite par un message de la caisse alors que l'ancienne tient) ;
    une alerte par ``marquer_puis_alerter`` (au portail d'abord, A-1 ; avec l'allergie de la commande, DS-2, lue par ``alerter``), une fois par commande."""
    await marquer_puis_alerter(
        connexion, lambda: liaison_db.marquer_l_alerte_d_une_commande_partie(connexion, etablissement_id, numero, RAISON_NEUVE_NON_PRISE),
        lambda: alerter(connexion, organization_id, etablissement_id, numero, secours, RAISON_NEUVE_NON_PRISE, detail=detail),
        defaire=lambda: liaison_db.defaire_l_alerte_de_la_commande(connexion, etablissement_id, numero, RAISON_NEUVE_NON_PRISE), confirmer=lambda: liaison_db.confirmer_l_alerte_de_la_commande(connexion, etablissement_id, numero, RAISON_NEUVE_NON_PRISE), quoi=f"Order {numero}: its new version was not taken by the till, the old one stays")


async def retirer_l_ancienne(connexion, organization_id: int | None, etablissement_id: int, prise: Prise | None, numero: str, secours: Secours) -> None:
    """10B-c (audit de Pierre, point 2) : retire l'ancienne version d'une commande dont la neuve est partie, à la fin de l'appel comme au filet (une seule règle). Le retour
    d'``annuler_en_caisse`` est lu : refusée parce qu'un autre geste l'a déjà retirée (annulée, refusée, en échec), rien ; refusée parce qu'elle n'est plus annulable
    (déjà remise), la cuisine a deux versions : le restaurant est alerté UNE fois (la marque et l'alerte dans UNE transaction ; une alerte qui lève défait la marque)."""
    if remplacee_est_annulee(await liaison_db.etat_de_la_commande(connexion, etablissement_id, numero)):
        return  # INV-4 : une annulée ne se retire pas une seconde fois (jamais annulee → annulee)
    if await annuler_en_caisse(connexion, organization_id, etablissement_id, prise, numero, secours, remplacee=True):
        return
    etat = await liaison_db.etat_de_la_commande(connexion, etablissement_id, numero)
    if etat is None or etat["statut"] in ("annulee", "refusee", "echec"):
        return
    await marquer_puis_alerter(
        connexion, lambda: liaison_db.marquer_l_alerte_d_une_commande_partie(connexion, etablissement_id, numero, RAISON_RETIRER_L_ANCIEN_TICKET),
        lambda: alerter(connexion, organization_id, etablissement_id, numero, secours, RAISON_RETIRER_L_ANCIEN_TICKET),
        defaire=lambda: liaison_db.defaire_l_alerte_de_la_commande(connexion, etablissement_id, numero, RAISON_RETIRER_L_ANCIEN_TICKET), confirmer=lambda: liaison_db.confirmer_l_alerte_de_la_commande(connexion, etablissement_id, numero, RAISON_RETIRER_L_ANCIEN_TICKET), quoi=f"Order {numero}: replaced by a sent order, the till cannot withdraw it any more")


def texte_de_la_commande_restee_nouvelle(commande: dict, minutes: int, delai_min: int | None = None) -> tuple[str, str]:
    """Lot 16 : le sujet et le texte quand la commande est ARRIVÉE à la caisse mais que personne ne l'a prise en charge (la commande est enregistrée). Le texte dit POURQUOI
    l'alerte part : l'attente de ``minutes`` minutes, ou l'heure promise à la personne qui approche (alerte partie avant la fin du délai réglé, ``delai_min``)."""
    court, telephone = identite_de_la_commande(commande)
    promise = commande.get("heure_annoncee")
    if promise is not None and delai_min is not None and minutes < delai_min:
        heure = promise.strftime("%H:%M")
        corps = (
            f"La commande {court} est arrivée à la caisse, personne ne l'a prise en charge et l'heure promise au client approche ({heure}). Vérifiez la caisse.\n"
            f"Order {court} reached the till, nobody has accepted it and the time promised to the customer is near ({heure}). Please check the till.\n\n"
        )
    else:
        corps = (
            f"La commande {court} est arrivée à la caisse mais personne ne l'a prise en charge depuis {minutes} minutes. Vérifiez la caisse.\n"
            f"Order {court} reached the till but nobody has accepted it for {minutes} minutes. Please check the till.\n\n"
        )
    corps += f"Téléphone : {telephone}\nTotal : {en_euros(commande['total'])}\n"
    return f"Commande {court} sans réponse de la caisse / no answer from the till", corps


def texte_de_l_ecart_de_total(commande: dict, notre_total: int, total_caisse: int) -> tuple[str, str]:
    """Lot 19 bis (K4) : la commande EST en caisse, mais la caisse a compté un autre total que celui annoncé au client ; une personne doit vérifier avant la préparation."""
    court, telephone = identite_de_la_commande(commande)
    corps = (
        f"La commande {court} est bien arrivée à la caisse, mais la caisse a compté {en_euros(total_caisse)} au lieu des {en_euros(notre_total)} annoncés au client. Vérifiez le montant.\n"
        f"Order {court} reached the till, but the till counted {en_euros(total_caisse)} instead of the {en_euros(notre_total)} told to the customer. Please check the amount.\n\n"
        f"Téléphone : {(commande.get('client') or {}).get('telephone') or NUMERO_MASQUE}\n"
    )
    return f"Commande {court} : total différent en caisse / till total differs", corps


def texte_du_total_non_relu(commande: dict) -> tuple[str, str]:
    """La commande EST en caisse, mais notre lecture de la réponse de la caisse a échoué : son total n'a pas été comparé au nôtre, une personne le vérifie."""
    court, telephone = identite_de_la_commande(commande)
    total = en_euros(commande['total'])
    corps = (
        f"La commande {court} est bien arrivée à la caisse, mais .mark n'a pas pu relire sa réponse : le total n'a pas été comparé. Vérifiez le montant ({total} annoncés au client).\n"
        f"Order {court} reached the till, but .mark could not read its answer: the total was not checked. Please check the amount ({total} told to the customer).\n\n"
        f"Téléphone : {telephone}\n"
    )
    return f"Commande {court} : total non relu en caisse / till total not checked", corps


async def _prevenir_d_un_total_non_relu(connexion, organization_id: int | None, etablissement_id: int, numero: str, secours: Secours) -> None:
    """Un message au restaurant (un seul), sans l'échelle de secours : la commande n'est pas perdue, son total n'a pas été relu. Le message ne lève jamais (``notifier``)."""
    commande = await commande_complete(connexion, etablissement_id, numero)
    if commande is not None:
        allergie = allergie_de_l_alerte(commande)  # DS-2 (INV-12) : la commande à allergie, son alerte la porte
        alerte_id = await au_portail(connexion, etablissement_id, numero, RAISON_TOTAL_NON_RELU, allergie=allergie or None)  # A-1 : au portail d'abord (03 § B, P16)
        sujet, texte = texte_du_total_non_relu(commande)
        texte += ligne_d_allergie(allergie)
        # table 03 § B : « total non relu » est une panne de .mark ; P14 : au restaurant s'il a allumé le courriel
        await courriel_de_l_alerte(connexion, etablissement_id, organization_id, secours, sujet, texte, alerte_id, panne=True, quoi=f"Order {numero}: the unchecked total message",
                                    raison=RAISON_TOTAL_NON_RELU, commande=commande)


async def _prevenir_d_un_ecart_de_total(connexion, organization_id: int | None, etablissement_id: int, numero: str, secours: Secours, notre_total: int, total_caisse: int) -> None:
    """Un message au restaurant (un seul), sans l'échelle de secours : la commande n'est pas perdue, c'est son montant qu'il faut vérifier. Ne lève jamais."""
    try:
        commande = await commande_complete(connexion, etablissement_id, numero)
        if commande is None:
            return
        allergie = allergie_de_l_alerte(commande)  # DS-2 (INV-12)
        alerte_id = await au_portail(connexion, etablissement_id, numero, RAISON_ECART_DE_TOTAL, detail=f"{en_euros(notre_total)} / {en_euros(total_caisse)}",
                                     allergie=allergie or None)  # A-1, P16
        sujet, texte = texte_de_l_ecart_de_total(commande, notre_total, total_caisse)
        texte += ligne_d_allergie(allergie)
        await courriel_de_l_alerte(connexion, etablissement_id, organization_id, secours, sujet, texte, alerte_id, panne=False,
                                   quoi=f"Order {numero}: the total difference message", raison=RAISON_ECART_DE_TOTAL, commande=commande)  # P14
    except Exception as erreur:  # noqa: BLE001 -- dire un écart ne doit pas en faire une panne
        logger.error(f"[.mark] Order {numero}: the total difference message failed: {type(erreur).__name__}")


async def alerter_l_allergie_non_transmise(connexion, organization_id: int | None, etablissement_id: int, numero: str, secours: Secours, allergie: str, *,
                                           appel_id: str | None = None, allergie_de_la_marque: str | None = None) -> bool:
    """Second audit de Pierre (point 2) : une allergie dite au rappel, sur une commande déjà chez la caisse, que l'appel a quittée sans nouvel accord : la commande n'a pas changé, la
    cuisine ne sait pas l'allergie. Le portail, le ticket d'alerte en cuisine (A-2, imprimante liée), le courriel et le SMS la disent (texte de la table) ; jamais la commande
    réimprimée ni renvoyée. Rien de levé. ``False`` : aucun canal n'est parti (R2)."""
    return await alerter(connexion, organization_id, etablissement_id, numero, secours, RAISON_ALLERGIE_NON_TRANSMISE, detail=allergie, appel_id=appel_id,
                         allergie_de_la_marque=allergie_de_la_marque)


async def alerter_l_allergie_sans_base(organization_id: int | None, secours: Secours, *, court: str, allergie: str, telephone: str) -> bool:
    """10B-d (A1) : l'allergie dite sur une commande prête quand la base ne répond pas : le courriel part seul (sans SMS ni commande jointe), jamais perdu. Ne lève jamais."""
    sujet, texte = texte_du_secours(None, RAISON_ALLERGIE_NON_TRANSMISE, detail=allergie, telephone=telephone, court=court)
    # A-3 suite : une allergie que la base illisible a empêché de lire ou d'écrire est une panne de .mark : le restaurant (texte complet) ET .mark (P3 : texte court, sans l'allergie)
    pour_mark = PanneAMark(RAISON_ALLERGIE_NON_TRANSMISE, commande={"numero": court, "numero_court": court})  # le seul numéro court : ni le téléphone ni le nom (``identite_de_la_commande`` le lit)
    dit, parti_restaurant = await envoyer_au_restaurant_et_a_mark(secours, None, organization_id, sujet, texte, f"The allergy message of order {court}", restaurant=True, mark=pour_mark)
    return dit


async def alerter_sans_commande(
    connexion, organization_id: int | None, etablissement_id: int | None, raison: str, secours: Secours, *, telephone: str, cle: str,
    avant_l_envoi: Callable[[], Awaitable[bool]] | None = None, appel_id: str | None = None,
) -> bool:
    """Une raison sans commande (``RAISONS_SANS_COMMANDE`` : un client qui n'a pas retrouvé la sienne, ou que la base n'a pas pu lire) : le courriel dit le téléphone du client, le SMS
    aussi. Sans connexion (la base ne répond pas) ou sans établissement : le courriel part seul. Rien de levé. ``False`` : aucun canal n'est parti (R2) ; ``True`` aussi quand la clé
    « une seule fois » est déjà prise (l'alerte est déjà partie ou en train de partir).
    A-1 (068) : sur la base, l'alerte est écrite au portail d'abord, sans commande, avec le téléphone du client et l'appel ``appel_id`` ; écrite = partie (décision du 03/12)."""
    sujet, texte = texte_du_secours(None, raison, telephone=telephone)
    alerte_id = None
    if connexion is not None and etablissement_id is not None:
        alerte_id = await au_portail(connexion, etablissement_id, None, raison, appel_id=appel_id or None, telephone=telephone.strip() or None)
    if avant_l_envoi is not None and not await avant_l_envoi():  # l'alerte est composée : la clé « une seule fois » se prend ici, jamais avant
        return True
    sms_parti = False
    if connexion is not None and etablissement_id is not None:
        bilan = await secours_de_la_commande(
            connexion, organization_id, etablissement_id, {"numero": None, "numero_court": "", "lignes": [], "client": {"telephone": telephone}}, raison,
            modele_sms=TEXTES_D_ALERTE[raison].sms, ticket=False, cle=cle, portail_en_echec=alerte_id is None,
        )
        logger.info(f"[.mark] Rescue ladder without an order ({raison}): {bilan}")
        sms_parti = bilan["sms"] > 0
    if connexion is not None and etablissement_id is not None:  # P14 : au restaurant s'il a allumé le courriel ; ses pannes à .mark toujours
        courriel_parti = await courriel_de_l_alerte(connexion, etablissement_id, organization_id, secours, sujet, texte, alerte_id, panne=raison in RAISONS_DE_PANNE_DE_MARK,
                                                    quoi=f"The rescue message ({raison})", raison=raison)
    else:  # sans base ni site, le réglage est illisible : l'envoi d'avant est gardé (``canaux_du_restaurant``, question rendue au coordinateur)
        pour_mark = PanneAMark(raison) if raison in RAISONS_DE_PANNE_DE_MARK else None
        dit, parti_restaurant = await envoyer_au_restaurant_et_a_mark(secours, None, organization_id, sujet, texte, f"The rescue message ({raison})", restaurant=True, mark=pour_mark)
        courriel_parti = dit
        if connexion is not None:
            await noter_le_courriel(connexion, etablissement_id, alerte_id, courriel_parti)
    return alerte_id is not None or sms_parti or courriel_parti


# A-1 (068) : le code de chaque raison au portail (``resto_alerte.raison``, 100 signes au plus) : les raisons de la table qui sont des phrases (envoi en caisse, filet, restée
# nouvelle) ont un code court ; leur reste (le motif d'un refus) va dans ``detail``. Les autres raisons sont déjà des codes.
RAISON_ECART_DE_TOTAL = "ecart_de_total"
RAISON_TOTAL_NON_RELU = "total_non_relu"
CODES_AU_PORTAIL: tuple[tuple[str, str], ...] = (
    ("refus de la caisse", "refus_de_la_caisse"),
    ("erreur de .mark, pas de la caisse", "erreur_de_mark"),
    ("la caisse refuse notre accès", "acces_refuse"),
    ("la caisse ne répond pas", "caisse_muette"),
    ("commande retenue d'un appel qui n'a jamais fini", liaison_db.ALERTE_DU_FILET),
    ("restée nouvelle depuis ", liaison_db.ALERTE_RESTEE_NOUVELLE),
)


def code_au_portail(raison: str) -> tuple[str, str | None]:
    """``(code, détail)`` d'une raison d'alerte au portail. Le filet et « restée nouvelle » prennent le code de leur marque : la ligne écrite est la marque elle-même."""
    for debut, code in CODES_AU_PORTAIL:
        if raison.startswith(debut):
            reste = raison[len(debut):].strip(" :")
            return code, (reste[:500] or None) if code == "refus_de_la_caisse" else None
    return raison[:100], None


LIGNE_DU_PORTAIL_EN_ECHEC = (
    "\nÉcriture au portail impossible : cette alerte n'est pas au portail, .mark est prévenu.\n"
    "Writing to the portal failed: this alert is not on the portal, .mark is told.\n"
)  # décision du coordinateur du 04/12 08 h 49 : le courriel d'une alerte que le portail n'a pas pu écrire


async def au_portail(connexion, etablissement_id: int, numero: str | None, raison: str, *, appel_id: str | None = None, allergie: str | None = None,
                     telephone: str | None = None, detail: str | None = None) -> int | None:
    """A-1 (INV-23, 03 § A et § B) : écrit l'alerte au portail AVANT tout autre canal, rattachée à l'appel (``liaison_db.ecrire_l_alerte_au_portail``). Ne lève jamais (dans sa
    propre sous-transaction : une transaction de l'appelant n'est jamais rompue) ; ``None`` : rien d'écrit (la base a levé, au journal ; ou commande absente). Un ``None`` est
    un portail en échec : SMS et courriel partent comme avant P14, et .mark est prévenu (``courriel_de_l_alerte``, ``portail_en_echec`` ; décision du 04/12 08 h 49)."""
    code, reste = code_au_portail(raison)
    try:
        async with connexion.transaction():
            alerte_id = await liaison_db.ecrire_l_alerte_au_portail(connexion, etablissement_id, numero, code, appel_id=appel_id, allergie=allergie, telephone=telephone,
                                                                   detail=detail or reste)
            if alerte_id is not None and allergie and code != RAISON_ALLERGIE_NON_TRANSMISE:
                await _reunir_l_allergie_au_portail(connexion, etablissement_id, alerte_id, allergie)
            return alerte_id
    except PANNES_DE_BASE as erreur:  # dire une alerte ne doit pas en faire une panne ; les autres canaux partent, allumés ou non (décision du 04/12 08 h 49)
        logger.error(f"[.mark] Order {numero}: writing the alert ({code}) to the portal failed, the database failed: {type(erreur).__name__}")
        return None
    except Exception:  # noqa: BLE001 -- F52 (faibles du lot 3, même famille que F37) : une erreur de NOTRE code n'est pas une panne de base ; les autres canaux partent, allumés ou non
        logger.exception(f"[.mark] Order {numero}: writing the alert ({code}) to the portal failed, a code error of .mark")
        return None


async def _reunir_l_allergie_au_portail(connexion, etablissement_id: int, alerte_id: int, allergie: str) -> None:
    """F41 (faibles du lot 3 ; DS-2, INV-12) : la ligne déjà écrite (même cause) garde son allergie ET reçoit la nouvelle (``reunir_les_allergies`` : jamais l'une à la place de l'autre,
    jamais un élément redit). ``allergie_non_transmise`` n'y passe jamais : son allergie est celle de sa marque (DS-3, dans sa clé)."""
    deja = await liaison_db.allergie_de_l_alerte_au_portail(connexion, etablissement_id, alerte_id)
    reunie = reunir_les_allergies(allergie, deja)
    if reunie and reunie != deja:
        await liaison_db.poser_l_allergie_de_l_alerte_au_portail(connexion, etablissement_id, alerte_id, reunie)


async def noter_le_courriel(connexion, etablissement_id: int, alerte_id: int | None, parti: bool) -> None:
    """A-1 (décision du 03/12) : l'état du courriel de l'alerte, lisible au portail. Ne lève jamais."""
    if alerte_id is None:
        return
    try:
        await liaison_db.noter_le_courriel_de_l_alerte(connexion, etablissement_id, alerte_id, parti)
    except Exception as erreur:  # noqa: BLE001
        logger.error(f"[.mark] Alert {alerte_id}: noting its email failed: {type(erreur).__name__}")


async def courriel_de_l_alerte(connexion, etablissement_id: int, organization_id: int | None, secours: Secours, sujet: str, texte: str, alerte_id: int | None, *,
                               panne: bool, quoi: str, raison: str = "", commande: dict | None = None) -> bool:
    """P14 (03 § A, INV-23 ; A-3) : le courriel d'une alerte. Au restaurant seulement si le site l'a allumé (``courriel_au_restaurant``, éteint par défaut) ; une panne de .mark
    part toujours à .mark. Rien à envoyer : ``False`` sans appeler le secours. L'état du courriel au portail ne dit que celui du restaurant. Ne lève jamais.
    Décision du coordinateur du 04/12 08 h 49 (P6, A-3, R-G 1 du 04/12 05 h 22) : ``alerte_id`` vide, l'alerte n'a pas pu être écrite au portail (tout appelant l'écrit juste
    avant, commande présente) : comme une base illisible, le courriel part au restaurant (l'envoi d'avant P14), et à .mark (une panne de notre code).
    P3 (lot propreté, Q-N1) : .mark ne reçoit jamais le texte du restaurant : un envoi à part, ``envoyer_a_mark`` (``raison`` : le type de panne, ``commande`` : d'où il tire le numéro court)."""
    if alerte_id is None:
        pour_mark = PanneAMark(raison, etablissement_id, commande, portail_en_echec=True)
        dit, parti_restaurant = await envoyer_au_restaurant_et_a_mark(secours, connexion, organization_id, sujet, texte + LIGNE_DU_PORTAIL_EN_ECHEC, quoi, restaurant=True, mark=pour_mark)
        return dit
    au_restaurant = (await canaux_du_restaurant(connexion, etablissement_id))["courriel"]
    if not au_restaurant and not panne:
        return False
    pour_mark = PanneAMark(raison, etablissement_id, commande) if panne else None
    dit, parti_restaurant = await envoyer_au_restaurant_et_a_mark(secours, connexion, organization_id, sujet, texte, quoi, restaurant=au_restaurant, mark=pour_mark)
    if au_restaurant:
        await noter_le_courriel(connexion, etablissement_id, alerte_id, parti_restaurant)
    return dit


async def sans_lever(appel: Awaitable[Any], quoi: str) -> bool:
    """Attend ``appel`` sans jamais lever : dire une panne ne doit pas en faire une seconde ; l'échec est au journal. R2 : ``False`` quand rien n'est parti (levé, ou une liste de
    destinataires vide : le ``notifier`` réel avale sa panne et rend ``[]``) ; un envoi qui ne rend rien est réputé parti."""
    try:
        rendu = await appel
    except Exception as erreur:  # noqa: BLE001 -- dire une panne ne doit pas en faire une seconde
        logger.error(f"[.mark] {quoi} failed: {type(erreur).__name__}")
        return False
    return rendu is None or bool(rendu)


PARTI, DEJA, PERDU = "parti", "deja", "perdu"  # ce que rend ``marquer_puis_alerter`` : l'alerte est partie par ce passage, elle l'était déjà, ou rien n'est parti


async def marquer_puis_alerter(
    connexion: Any, marque: Callable[[], Awaitable[bool]], alerte: Callable[[], Awaitable[bool]], *, quoi: str, defaire: Callable[[], Awaitable[Any]],
    confirmer: Callable[[], Awaitable[Any]],
) -> str:
    """D1-18 (point 18 de Pierre, piège 36) : LA porte de toute marque « alerté ». ``marque`` pose la marque (``True`` pour la seule requête qui la pose) et ``alerte`` dit si au moins un
    canal est parti (``alerter`` : ``False`` = rien n'est parti). Audit final (F4) : la marque est posée et VALIDÉE d'abord (sa transaction est courte), puis l'alerte part HORS transaction
    (jusqu'à 10 s de réseau : elle ne tient plus le verrou de la commande) ; rien de parti, ou une alerte qui lève, ``defaire`` retire la marque et le passage suivant alerte.
    R2 (clôture lot 3) : l'alerte partie, ``confirmer`` vide l'heure de reprise de la marque ; un processus arrêté entre la marque et l'envoi laisse une marque que le passage
    suivant reprend après le délai réglé (``reprise_de_l_alerte_min``).
    Rend ``PARTI``, ``DEJA`` (marque déjà posée et confirmée : rien à dire) ou ``PERDU`` (rien n'est parti, ou une alerte en cours ailleurs pas encore confirmée : ``marque`` rend
    ``None`` ; l'appelant ne défait pas ce qui dépend de l'alerte, ex. ``retenue`` → ``annulee``).
    A-1 (068, décision du 03/12) : « parti » veut dire au moins écrite au portail (03 § B) ; la marque EST la ligne du portail, ``alerter`` la reprend : une marque n'est plus
    défaite que si l'écriture au portail elle-même a échoué et qu'aucun autre canal n'est parti.
    Un test d'inventaire échoue si une marque d'alerte est posée hors d'ici."""
    async with connexion.transaction():
        pose = await marque()
    if pose is None:  # R2 (clôture lot 3) : une marque jamais confirmée, pas encore à reprendre : rien de ce qui dépend de l'alerte ne se fait, le passage suivant reprend
        logger.warning(f"[.mark] {quoi}: an alert for it is in progress elsewhere, not yet confirmed; it is resumed after the delay if it never left")
        return PERDU
    if not pose:
        return DEJA
    logger.error(f"[.mark] {quoi}: the restaurant is alerted")
    parti = False
    try:
        parti = bool(await alerte())
    finally:
        if not parti:
            await defaire()  # rien de parti, ou l'alerte a levé : la marque est défaite, la fin rejouée alerte
    if not parti:
        logger.error(f"[.mark] {quoi}: the alert reached no one, its mark is undone for the next replay")
        return PERDU
    try:  # R2 (clôture lot 3) : l'alerte est partie, sa marque n'est plus reprise ; une confirmation qui échoue laisse la marque à reprendre (au pire, une alerte de plus)
        await confirmer()
    except Exception:  # noqa: BLE001
        logger.exception(f"[.mark] {quoi}: the alert left but its mark could not be confirmed; it may be said again after the resume delay")
    return PARTI


def cle_de_l_alerte(etablissement_id: int, numero: str, raison: str, *, cle_d_appel: str = "", allergie: str = "") -> str:
    """La clé « une seule fois » du SMS d'une raison de la table. Par commande et par raison ; 10B-d (audit, D4) : la fin d'un appel y joint l'appel (un second appel sur la même commande,
    dans les 24 h, est un SMS de plus) et l'allergie dite (une seconde allergie n'est jamais tue par la première)."""
    cle = f"alerte:{etablissement_id}:{numero}:{raison}"
    if cle_d_appel:
        cle += f":{cle_d_appel}"
    if allergie.strip():
        cle += ":" + hashlib.sha256(allergie.strip().lower().encode("utf-8")).hexdigest()[:8]
    return cle


async def alerter(
    connexion, organization_id: int | None, etablissement_id: int, numero: str, secours: Secours, raison: str, *, nouvelle_depuis_min: int | None = None,
    delai_min: int | None = None, detail: str = "", allergie: str = "", cle_d_appel: str = "",
    avant_l_envoi: Callable[[], Awaitable[bool]] | None = None, appel_id: str | None = None, allergie_de_la_marque: str | None = None,
) -> bool:
    """L'alerte au restaurant : portail d'abord (A-1, 068), puis ticket, SMS, courriel. ``False`` : aucun canal n'est parti, pas même le portail (R2) ; ``True`` : au moins un
    (écrite au portail = partie, décision du 03/12), ou rien à dire (commande absente, clé déjà prise).
    La ligne du portail est rattachée à ``appel_id`` (sinon l'appel de la fin, ``cle_d_appel`` ; sinon celui de la commande) ; pour ``allergie_non_transmise`` elle porte l'allergie
    de la marque (``allergie_de_la_marque``, sinon ``detail``).
    DS-2 (INV-12, P6) : toute autre raison porte l'allergie de la commande (``allergie_de_l_alerte`` : ``allergie`` donnée, réunie à celle de sa note), au courriel, en tête du
    SMS et au portail. La clé « une seule fois » du SMS ne compte que l'``allergie`` donnée (inchangée)."""
    commande = await commande_complete(connexion, etablissement_id, numero)
    if commande is None:
        return True
    non_transmise = raison == RAISON_ALLERGIE_NON_TRANSMISE
    allergie_dite = allergie
    allergie = "" if non_transmise else allergie_de_l_alerte(commande, allergie)  # son texte dit déjà l'allergie de sa marque (DS-3)
    alerte_id = await au_portail(connexion, etablissement_id, numero, raison, appel_id=appel_id or cle_d_appel or None,
                                 allergie=(allergie_de_la_marque or detail or None) if non_transmise else (allergie or None))
    if nouvelle_depuis_min is None:
        sujet, texte = texte_du_secours(commande, raison, detail, allergie=allergie)
    else:
        if commande.get("heure_annoncee") is not None:  # le restaurant lit l'heure promise à SON heure, pas celle de la base
            commande = {**commande, "heure_annoncee": commande["heure_annoncee"].astimezone(ZoneInfo(await fuseau_de(connexion, etablissement_id)))}
        sujet, texte = texte_de_la_commande_restee_nouvelle(commande, nouvelle_depuis_min, delai_min)
        texte += ligne_d_allergie(allergie)
    if avant_l_envoi is not None and not await avant_l_envoi():  # composée : la clé « une seule fois » de la fin d'un appel se prend ici, juste avant l'envoi
        return True
    # L'échelle de Pierre (note HubRise § 10) : ticket sur l'imprimante liée, SMS au gérant, (appel : non fait) ; le mail ci-dessous part en plus.
    # Une raison de la table dit son SMS et ne pose pas de ticket, sous sa clé (jamais ``secours:`` : un secours d'envoi de la même commande la prendrait) ; une commande restée
    # nouvelle est déjà en caisse : pas de ticket non plus ; l'envoi raté garde l'échelle d'avant.
    entree = TEXTES_D_ALERTE.get(raison)
    bilan = await secours_de_la_commande(
        connexion, organization_id, etablissement_id, commande, raison, nouvelle=nouvelle_depuis_min is not None, modele_sms=entree.sms if entree else None,
        ticket=entree.ticket if entree else nouvelle_depuis_min is None, cle=cle_de_l_alerte(etablissement_id, numero, raison, cle_d_appel=cle_d_appel, allergie=allergie_dite or (detail if non_transmise else "")) if entree else None,
        detail=(detail_du_changement_perdu(commande) if raison == "prete_changee" and not detail else detail),
        allergie=allergie, ticket_d_alerte=alerte_id if entree is not None and entree.ticket_d_alerte else None, portail_en_echec=alerte_id is None,
    )
    logger.info(f"[.mark] Order {numero}: rescue ladder {bilan}")
    courriel_parti = await courriel_de_l_alerte(connexion, etablissement_id, organization_id, secours, sujet, texte, alerte_id, panne=raison in RAISONS_DE_PANNE_DE_MARK,
                                                quoi=f"Order {numero}: the rescue message", raison=raison,
                                                commande=commande)  # P14 : au restaurant s'il l'a allumé ; ses pannes à .mark toujours
    return alerte_id is not None or courriel_parti or bilan["sms"] > 0 or bilan["ticket"] == "pose" or bilan.get("ticket_d_alerte") == "pose"
