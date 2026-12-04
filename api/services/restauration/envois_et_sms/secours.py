"""[.mark] Module Restauration, lot 10 : l'ÉCHELLE DE SECOURS quand l'envoi d'une commande à la caisse échoue pour de bon (note de Pierre du 11/11, § 10).

Dans l'ordre de l'échelle, chaque échelon indépendant des autres (l'échec de l'un n'arrête pas le suivant) ; le MAIL aux personnes d'Équipe (``envoi_caisse._alerter``) part en plus :

1. **ticket sur l'imprimante de l'établissement**, si elle est liée : un ticket est posé dans son journal (le numéro de la commande en est la clé : jamais deux tickets) ; elle le
   vient chercher à sa prochaine interrogation. Sans imprimante : rien, dit dans le bilan ;
2. **SMS au gérant** : les mobiles français des personnes de l'équipe marquées « destinataire par défaut » (``mark.personne``), par l'envoi de SMS EXISTANT du fork et le compte
   Twilio de « Téléphonie » de l'organisation (``sms_restauration``) ; une seule fois par commande et par numéro ;
3. **appel au restaurant** : NON FAIT. Un appel sortant du fork (``routes/telephony.initiate_call``, ``services/campaign``) lance l'exécution d'un agent (workflow) depuis une session
   de compte, vers un numéro : le fork n'a aucun agent qui dicte une commande, et chaque appel est une dépense. Il faut d'abord un agent « dictée de commande » (décision et dépense
   à Evan, ``A-VALIDER``). Le bilan le dit : ``appel: non_fait``.

P14 (clôture lot 3) : le SMS au gérant ne part que si le site l'a allumé (``sms_au_restaurant``, éteint par défaut) ; le ticket ne dépend d'aucun réglage.

``secours_de_la_commande`` ne lève jamais et rend le bilan (``ticket``, ``sms``, ``appel``) : ce qui a été fait, jamais un échec silencieux.
"""

from __future__ import annotations

from typing import Any

from loguru import logger

from api.db.bases_clients import restauration_liaison as liaison_db
from api.db.bases_clients.restauration_commun import Connexion
from api.db.bases_clients.restauration_reglage import canaux_d_alerte_du_site
from api.services.apres_appel.sms import vers_gsm7
from api.services.restauration.envois_et_sms import sms_restauration as sms_resto


def _resume(commande: dict[str, Any]) -> str:
    return ", ".join(f"{l['quantite']} {l['nom']}" for l in commande.get("lignes") or [])


# D1-24 : le client ouvre le texte (un SMS est coupé à 160 signes : le numéro en fin de texte se perdait sur une commande de quatre lignes)
MODELE_SMS_ENVOI_RATE = "Client {{telephone}} : commande {{numero_court}} NON transmise a la caisse ({{raison}}) : {{resume}}."
MODELE_SMS_RESTEE_NOUVELLE = "Client {{telephone}} : commande {{numero_court}} sans reponse de la caisse ({{raison}}) : {{resume}}."
RAISON_ALLERGIE_NON_TRANSMISE = "allergie_non_transmise"  # son texte porte déjà l'allergie : pas de ligne en plus
NUMERO_MASQUE = "numéro masqué"  # 10B-d (A3) : ce que le restaurant lit quand l'appel n'avait pas de numéro (jamais « Client - » ni un blanc)
LONGUEUR_ALLERGIE_DU_SMS = 40  # D1-24 : l'allergie dite est coupée dans la ligne du SMS (le ticket et le courriel la portent en entier) : le numéro du client reste dans les 160 premiers signes
RENVOI_AU_TICKET = ", voir ticket"  # audit final (F3) : la coupe finit par un renvoi en GSM-7 (« … » est hors GSM-7 : il ferait passer le SMS en UCS-2, 70 signes au lieu de 160)
LIGNE_ALLERGIE_DU_SMS = "ALLERGIE {{allergie_dite}}, prévenez la cuisine."  # 10B-d (A1) : en tête de tout SMS d'alerte d'une commande où une allergie a été dite
LIGNE_REMPLACE = "Modification de {court}, l'ancienne est encore en caisse : corrigez-la, ne la refaites pas."  # 10B-d : une commande neuve qui en remplace une déjà partie


def allergie_du_sms(allergie: str) -> str:
    """L'allergie telle qu'elle entre dans la ligne du SMS : entière si elle tient dans ``LONGUEUR_ALLERGIE_DU_SMS`` ; sinon coupée à la dernière virgule (à défaut au dernier espace)
    puis suivie de « , voir ticket » : le ticket et le courriel la portent en entier. Écrite en GSM-7 AVANT la coupe (R7 : « œufs » devient « oeufs »)."""
    allergie = vers_gsm7(allergie)
    if len(allergie) <= LONGUEUR_ALLERGIE_DU_SMS:
        return allergie
    place = LONGUEUR_ALLERGIE_DU_SMS - len(RENVOI_AU_TICKET)
    debut = allergie[:place + 1]
    coupe = next((i for i in (debut.rfind(","), debut.rfind(" ")) if i > 0), place)
    gardee = debut[:coupe].rstrip(" ,;") or debut[:place].strip(" ,;")  # un premier mot plus long que la place : coupé net, jamais une coupe vide qui perdrait toute l'allergie
    return gardee + RENVOI_AU_TICKET


async def canaux_du_restaurant(connexion: Connexion | None, etablissement_id: int | None) -> dict[str, bool]:
    """P14 (03 § A, INV-23) : ``{"sms": …, "courriel": …}``, les deux canaux d'alerte EN PLUS du portail que le site a allumés (``resto_reglage.sms_au_restaurant``,
    ``courriel_au_restaurant`` ; éteints par défaut, migration 072). Ne lève jamais. Réglage illisible (pas de base, base en panne) : on ne peut pas savoir, l'envoi d'avant
    est gardé (les deux allumés) et dit au journal : le portail n'a sans doute pas pu être écrit non plus, l'alerte ne doit pas se perdre (question rendue au coordinateur)."""
    if connexion is None or etablissement_id is None:
        return {"sms": True, "courriel": True}
    try:
        return await canaux_d_alerte_du_site(connexion, etablissement_id)
    except Exception as erreur:  # noqa: BLE001 -- dire une alerte ne doit pas en faire une panne
        logger.error(f"[.mark] Alert channels of site {etablissement_id} unreadable, the alert keeps SMS and email: {type(erreur).__name__}")
        return {"sms": True, "courriel": True}


async def _poser_le_ticket_d_alerte(connexion: Connexion, etablissement_id: int, alerte_id: int) -> str:
    """A-2 : le ticket en cuisine de l'alerte grave ``alerte_id`` : ``pose``, ``deja_la`` (l'alerte redite), ``aucune_imprimante`` ou ``echec`` (au journal). Ne lève jamais ;
    dans son point de reprise (une erreur SQL ne défait pas la transaction de l'appelant)."""
    try:
        if await liaison_db.imprimante(connexion, etablissement_id) is None:
            return "aucune_imprimante"
        async with connexion.transaction():
            cree = await liaison_db.creer_le_ticket_d_alerte(connexion, etablissement_id, alerte_id)
        return "pose" if cree else "deja_la"
    except Exception as erreur:  # noqa: BLE001
        logger.error(f"[.mark] Kitchen ticket of alert {alerte_id} failed: {type(erreur).__name__}")
        return "echec"


async def secours_de_la_commande(
    connexion: Connexion, organization_id: int | None, etablissement_id: int, commande: dict[str, Any], raison: str, *, nouvelle: bool = False,
    modele_sms: str | None = None, ticket: bool = True, cle: str | None = None, detail: str = "", allergie: str = "", ticket_d_alerte: int | None = None,
    portail_en_echec: bool = False,
) -> dict[str, Any]:
    """L'échelle de secours. ``modele_sms`` et ``ticket`` viennent de la table des textes d'alerte (10B-d) ; les défauts sont ceux d'un envoi raté (``ticket=True`` : la commande
    s'imprime pour être saisie). Une commande sans numéro (un client qui n'a pas retrouvé la sienne) n'a ni ticket ni clé propre : ``cle`` est alors exigée.
    ``ticket_d_alerte`` (A-2, 03 § A) : l'identifiant de l'alerte grave au portail ; son ticket en cuisine est posé si une imprimante est liée, une fois par alerte.
    ``portail_en_echec`` (décision du coordinateur du 04/12 08 h 49) : l'alerte n'a pas pu être écrite au portail : comme une base illisible, le SMS part comme avant P14."""
    bilan: dict[str, Any] = {"ticket": "aucune_imprimante", "sms": 0, "appel": "non_fait"}
    numero = str(commande.get("numero") or "")
    try:
        if ticket and numero and await liaison_db.imprimante(connexion, etablissement_id) is not None:
            async with connexion.transaction():  # son point de reprise : une erreur SQL du ticket ne défait pas la transaction de l'appelant (la marque du filet)
                cree = await liaison_db.creer_le_ticket(connexion, etablissement_id, numero)
            bilan["ticket"] = "pose" if cree else "deja_la"
    except Exception as erreur:  # noqa: BLE001
        bilan["ticket"] = "echec"
        logger.error(f"[.mark] Rescue ticket for order {numero} failed: {type(erreur).__name__}")
    if ticket_d_alerte is not None:
        bilan["ticket_d_alerte"] = await _poser_le_ticket_d_alerte(connexion, etablissement_id, ticket_d_alerte)
    # P14 : le SMS au restaurant seulement si le site l'a allumé (éteint par défaut) ; le ticket ci-dessus n'en dépend pas. Portail en échec : l'envoi d'avant (04/12 08 h 49)
    if organization_id is not None and (portail_en_echec or (await canaux_du_restaurant(connexion, etablissement_id))["sms"]):
        try:
            fiche = {"numero_court": commande.get("numero_court") or numero[:8], "resume": _resume(commande), "telephone": (commande.get("client") or {}).get("telephone") or NUMERO_MASQUE,
                     "raison": raison, **({"detail": detail} if detail else {})}
            modele = modele_sms or (MODELE_SMS_RESTEE_NOUVELLE if nouvelle else MODELE_SMS_ENVOI_RATE)
            if commande.get("modification") and modele_sms is None:
                modele = f"{LIGNE_REMPLACE.format(court=commande['modification']['remplace'])} {modele}"
            # 10B-d (A1) : l'allergie dite, EN TÊTE : le SMS coupé à 160 ne la perd jamais. DS-2 (INV-12, P6) : toute alerte d'une commande à allergie, envoi raté et
            # commande restée nouvelle compris (avant : les seules raisons de la table)
            if allergie and raison != RAISON_ALLERGIE_NON_TRANSMISE:
                modele = f"{LIGNE_ALLERGIE_DU_SMS} {modele}"
                fiche["allergie_dite"] = allergie_du_sms(allergie)
            for destinataire in await sms_resto.numeros_du_gerant(connexion, etablissement_id):
                if await sms_resto.envoyer_un_sms(organization_id, destinataire, modele, fiche, cle or f"secours:{etablissement_id}:{numero}"):
                    bilan["sms"] += 1
        except Exception as erreur:  # noqa: BLE001
            logger.error(f"[.mark] Rescue SMS for order {numero} failed: {type(erreur).__name__}")
    return bilan
