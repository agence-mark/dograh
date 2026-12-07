"""[.mark] Module Restauration, lot 9 : la RÉCEPTION des messages signés de HubRise, et leur traitement hors de la requête.

La route (``routes/restauration_caisse.py``) ne fait que : lire le corps brut, vérifier la signature ``X-HubRise-Hmac-SHA256`` (HMAC-SHA256 du corps brut avec
le secret de notre application, comparaison à TEMPS CONSTANT), mettre le message en file et répondre, bien avant les 20 secondes de HubRise. Le traitement est une
tâche de fond (``traiter_le_message``) :

- le point de vente retrouve son organisation et son établissement par le lien de la base de Dograh ; un point de vente INCONNU est journalisé et jamais traité ;
- un message déjà vu (même identifiant) est ignoré : rejoué, il n'a aucun effet double ; un traitement qui ÉCHOUE est oublié pour que la nouvelle tentative le
  traite (jamais un message perdu en silence) ;
- tout ce qui s'écrit passe par la base de l'établissement retrouvé : le message d'un établissement n'écrit jamais chez un autre.

Messages traités : ``order`` (statut de NOTRE commande par le chemin fermé ; l'heure changée par la caisse), ``catalog.update`` (carte relue), ``inventory.patch``
(ruptures relues), ``location.update`` (état du restaurant relu). La commande est RELUE chez la caisse par son identifiant : le message ne porte pas de
confiance, seulement un signal.
"""

from __future__ import annotations

import hashlib
import hmac
import json
from typing import Any

from loguru import logger

from api.db import db_client
from api.db.bases_clients import connexion as base_client
from api.db.bases_clients import restauration
from api.db.bases_clients import restauration_liaison as liaison_db
from api.db.bases_clients.restauration_commande import TRANSITIONS
from api.services.base_client import rattachement
from api.services.restauration.appel_et_memoire import flux
from api.services.restauration.caisse.annulation_caisse import (
    alerter_si_la_caisse_tient_une_annulee,
    alerter_si_la_caisse_tient_une_echouee,
)
from api.services.restauration.caisse.envoi_a_la_fin import dire_la_commande_annulee_par_la_caisse
from api.services.restauration.caisse.heure_caisse import appliquer_l_heure
from api.services.restauration.caisse.prises.envoi import STATUT_DE_L_ETAPE
from api.services.restauration.caisse.prises.prise import ContexteDePrise, prise_de_l_etablissement
from api.services.restauration.caisse.synchro_caisse import appliquer_l_etat, appliquer_les_ruptures, code_d_erreur, dire_la_liaison, importer_la_caisse

FOURNISSEUR = "hubrise"
NOM_TACHE = "traiter_message_hubrise"
TAILLE_MAX_OCTETS = 256 * 1024
TENTATIVES_MAX = 5
ATTENTE_ENTRE_TENTATIVES_S = 30
EN_CUISINE_OU_PLUS = frozenset({"acceptee", "en_preparation", "prete", "terminee"})  # la caisse a accepté : un refus devient annulation (CMD-13) ; dit d une annulée : annulation perdue (CMD-12)
TENUE_PAR_LA_CAISSE = EN_CUISINE_OU_PLUS | {"recue"}  # suite de CMD-12 (03/12, a) : « reçue » compte aussi : la caisse a la commande, qu'elle l'ait ou non acceptée


def signature_valide(corps: bytes, signature: str | None, secret: str) -> bool:
    """HMAC-SHA256 du corps BRUT (hexadécimal) comparé à temps constant. Une signature absente ou mal formée est fausse."""
    if not signature or not isinstance(signature, str):
        return False
    attendue = hmac.new(secret.encode("utf-8"), corps, hashlib.sha256).hexdigest()
    return hmac.compare_digest(attendue.encode("ascii"), signature.strip().lower().encode("utf-8", "replace"))


def lire_le_message(corps: bytes) -> dict[str, Any] | None:
    """Le message décodé, ou ``None`` s'il n'a ni identifiant, ni point de vente, ni type (rien à traiter)."""
    try:
        message = json.loads(corps)
    except ValueError:
        return None
    if not isinstance(message, dict) or not all(isinstance(message.get(c), str) and message[c] for c in ("id", "resource_type", "event_type")):
        return None
    if not isinstance(message.get("location_id"), str) or not message["location_id"]:
        return None
    return message


async def mettre_en_file(message: dict[str, Any], enqueue=None) -> None:
    """Met le message en file (un seul travail par identifiant de message : HubRise qui le renvoie ne le double pas)."""
    if enqueue is None:
        from api.tasks.arq import enqueue_job

        enqueue = enqueue_job
    await enqueue(NOM_TACHE, message, _job_id=f"hubrise-{message['id']}"[:200])


async def _retrouver(message: dict[str, Any]):
    """``(organization_id, nom_base, etablissement_id)`` du point de vente du message, ou ``None`` (inconnu, journalisé)."""
    lie = await db_client.retrouver_le_point_de_vente(FOURNISSEUR, message["location_id"])
    if lie is None:
        logger.warning("[.mark] HubRise message for an unknown point of sale: ignored")
        return None
    nom_base = await rattachement.nom_de_la_base(lie["organization_id"])
    if not nom_base:
        logger.warning(f"[.mark] HubRise message: organization {lie['organization_id']} has no client database")
        return None
    return lie["organization_id"], nom_base, lie["etablissement_cle"]


async def _commande(connexion, organization_id: int, etablissement_id: int, prise, ref: str, secours=None) -> str:
    lue = await prise.relire_la_commande(ref)
    numero = lue.get("numero")
    actuelle = await liaison_db.etat_de_la_commande(connexion, etablissement_id, numero) if numero else None
    if actuelle is None:
        actuelle = await _par_ref(connexion, etablissement_id, ref)
    if actuelle is None:
        return await _commande_de_la_caisse(connexion, organization_id, etablissement_id, ref, lue)
    numero = actuelle["numero"]
    await liaison_db.poser_ref_fournisseur(connexion, etablissement_id, numero, ref)
    vers = STATUT_DE_L_ETAPE.get(lue["etape"])
    effet = "inchange"
    refus_dit = vers == "refusee"
    if refus_dit and actuelle["statut"] in EN_CUISINE_OU_PLUS:
        vers = "annulee"  # CMD-13 (E16) : un refus APRES l'acceptation est une annulation par la caisse (le graphe n'a que celle-là depuis ces statuts)
    if vers and vers != actuelle["statut"]:
        if vers in TRANSITIONS.get(actuelle["statut"], frozenset()):
            pas = await restauration.changer_statut(connexion, etablissement_id, numero, actuelle["statut"], vers, "caisse")
            if pas.statut == "OK":
                await flux.emettre(organization_id, etablissement_id, "commande.statut", {"numero": numero, "de": actuelle["statut"], "vers": vers, "source": "caisse"})
                effet = "statut"
                motif = lue.get("motif_de_la_caisse") if refus_dit else None
                if motif:
                    await liaison_db.garder_le_motif_du_refus(connexion, etablissement_id, numero, motif)  # lot 19 bis (N6) : le motif n'est plus perdu, refus ou annulation qui en vient (F2)
                if vers == "annulee":
                    await dire_la_commande_annulee_par_la_caisse(connexion, organization_id, etablissement_id, numero)  # aucun SMS si l'autre version tient (04/12 02 h 03)
                    await _dire_si_la_neuve_n_est_pas_prise(connexion, organization_id, etablissement_id, numero, secours)
                if vers == "refusee":
                    await _alerter_du_refus(connexion, organization_id, etablissement_id, numero, secours, motif)
        elif actuelle["statut"] == "annulee" and vers in TENUE_PAR_LA_CAISSE and await liaison_db.annulation_en_attente(connexion, etablissement_id, numero):
            # F47 (décision Q-N6 du 04/12, 99-a-valider.md) : notre annulation est encore dans son échelle de rattrapage (``annulation_a_dire_le``) : aucune alerte ; si l'échelle
            # échoue, ``dire_l_annulation`` dit « annulation perdue », une fois (même marque que ci-dessous)
            logger.info(f"[.mark] Order {numero}: the till still holds it, but our cancellation is on its way to the till: no alert yet")
            effet = "annulation_en_route"
        elif actuelle["statut"] == "annulee" and vers in TENUE_PAR_LA_CAISSE:
            # CMD-12 (E15) : la caisse tient une commande annulée chez nous : l'annulation est perdue, jamais ressuscitée, mais le restaurant le sait
            await alerter_si_la_caisse_tient_une_annulee(connexion, organization_id, etablissement_id, numero, secours)
            effet = "annulation_perdue"
        elif actuelle["statut"] in ("echec", "refusee") and vers in TENUE_PAR_LA_CAISSE:
            # suite de CMD-12 (décision du 03/12) : la caisse tient une commande que nous avons marquée échouée ou refusée : le statut reste, le restaurant est alerté (pas deux fois la même)
            await alerter_si_la_caisse_tient_une_echouee(connexion, organization_id, etablissement_id, numero, secours)
            effet = "echouee_tenue_par_la_caisse"
        elif actuelle["statut"] == "terminee" and vers in ("refusee", "annulee"):
            # suite de CMD-12 (03/12, b) : la commande est remise chez nous, la caisse dit refusée ou annulée : rien à défaire ni à alerter, une ligne au journal
            logger.info(f"[.mark] Order {numero}: the till says it is {vers} but it is already terminee here: ignored")
            effet = "ignoree_deja_terminee"
        # sinon : un message en retard (la commande est déjà plus loin) ou un pas interdit : jamais un retour en arrière
    if await appliquer_l_heure(connexion, organization_id, etablissement_id, numero, lue.get("heure_confirmee")):
        effet = "heure" if effet == "inchange" else f"{effet}+heure"
    return effet


async def _dire_si_la_neuve_n_est_pas_prise(connexion, organization_id: int, etablissement_id: int, numero: str, secours) -> None:
    """Décision du coordinateur du 04/12 02 h 03 : la caisse annule par message une neuve dont l'ancienne tient encore : le restaurant reçoit l'alerte ``neuve_non_prise``, une fois."""
    from api.services.restauration.caisse.envoi_caisse import dire_la_neuve_non_prise, remplace_une_version_vivante, secours_par_defaut

    if await remplace_une_version_vivante(connexion, etablissement_id, numero):
        await dire_la_neuve_non_prise(connexion, organization_id, etablissement_id, numero, secours or secours_par_defaut, "annulée par la caisse")


async def _alerter_du_refus(connexion, organization_id: int, etablissement_id: int, numero: str, secours, motif: str | None = None) -> None:
    """SA-20 (essai réel, commande 5) : HubRise répond ``new`` à l'envoi, le refus de la caisse arrive PLUS TARD, par un message. Sans alerte, la commande
    serait refusée en silence alors que le client la croit prise : même secours que le refus reçu à l'envoi. Une seule fois : le message rejoué est ``deja_vu``
    et le statut ne change qu'une fois."""
    from api.services.restauration.caisse.envoi_caisse import alerter, secours_par_defaut

    try:
        raison = "refus de la caisse : après réception" + (f" ({motif[:120]})" if motif else "")  # le motif écrit par la caisse, joint à l'alerte (lot 19 bis, N6)
        await alerter(connexion, organization_id, etablissement_id, numero, secours or secours_par_defaut, raison)
    except Exception as erreur:  # noqa: BLE001 -- R1 : le statut est déjà posé ; une alerte qui échoue se voit au journal et ne rend pas le message « échoué » (il serait repris sans alerte)
        logger.error(f"[.mark] Order {numero}: the rescue after a till refusal failed: {type(erreur).__name__}")


async def _commande_de_la_caisse(connexion, organization_id: int, etablissement_id: int, ref: str, lue: dict) -> str:
    """Lot 26, M10 : une commande CRÉÉE DANS LA CAISSE (sans notre ``private_ref``) entre au classeur comme commande de la caisse (source ``caisse``, sans appel) : le Rush
    et Commandes la montrent ; jamais renvoyée à la caisse. Une commande qui porte un numéro que ce classeur ne connaît pas n'est pas à nous : ignorée, jamais écrite
    (un message d'un point de vente ne crée rien sous le numéro d'un autre). Un mode de service inconnu : ignorée aussi, plutôt qu'un mode inventé."""
    if lue.get("cree_par") != "caisse":
        return "commande_inconnue"
    if lue.get("mode") is None:
        return "commande_de_la_caisse_sans_mode"
    statut = STATUT_DE_L_ETAPE.get(lue["etape"], "recue")
    faite = await liaison_db.enregistrer_commande_de_la_caisse(connexion, etablissement_id, ref, lue, statut)
    if faite is None:
        return "commande_de_la_caisse_deja_la"
    await flux.emettre(
        organization_id, etablissement_id, "commande.creee",
        {"numero": faite["numero"], "numero_court": faite["numero_court"], "mode": faite["mode"], "heure_annoncee": faite["heure_annoncee"], "total": faite["total"]},
    )
    return "commande_de_la_caisse"


async def _par_ref(connexion, etablissement_id: int, ref: str) -> dict | None:
    numero = await liaison_db.commande_par_ref_fournisseur(connexion, etablissement_id, ref)
    return await liaison_db.etat_de_la_commande(connexion, etablissement_id, numero) if numero else None


async def _traiter(message: dict[str, Any], connexion, organization_id: int, etablissement_id: int, nom_base: str, transport, secours=None) -> str:
    contexte = ContexteDePrise(connexion, organization_id, etablissement_id, nom_base, transport)
    prise = await prise_de_l_etablissement(contexte)
    type_ = f"{message['resource_type']}.{message['event_type']}"
    if message["resource_type"] == "order" and message["event_type"] in ("create", "update"):
        ref = message.get("order_id")
        return await _commande(connexion, organization_id, etablissement_id, prise, ref, secours) if isinstance(ref, str) and ref else "sans_commande"
    if type_ == "catalog.update":
        bilan = await importer_la_caisse(prise, connexion, organization_id, etablissement_id)
        return "erreur" if bilan["erreur"] else "carte"
    if type_ == "inventory.patch":
        return f"ruptures:{await appliquer_les_ruptures(connexion, organization_id, etablissement_id, await prise.lire_ruptures(), complet=True)}"
    if type_ == "location.update":
        etat = await prise.lire_etat()
        return "etat" if etat is not None and await appliquer_l_etat(connexion, organization_id, etablissement_id, etat) else "etat_inchange"
    return "ignore"  # un type auquel nous ne sommes pas abonnés : jamais une erreur


async def traiter_le_message(ctx: dict | None, message: dict[str, Any], *, transport=None, secours=None) -> dict[str, str]:
    """La tâche de fond (arq). Rejouable sans effet double ; un échec est oublié puis REPRIS (``Retry``), jamais perdu."""
    retrouve = await _retrouver(message)
    if retrouve is None:
        return {"statut": "point_de_vente_inconnu"}
    organization_id, nom_base, cle = retrouve
    connexion = await base_client.connecter(nom_base)
    try:
        etablissement_id = await liaison_db.site_par_cle(connexion, cle)
        if etablissement_id is None:
            logger.warning(f"[.mark] HubRise message: establishment key unknown in the database of organization {organization_id}")
            return {"statut": "etablissement_inconnu"}
        type_ = f"{message['resource_type']}.{message['event_type']}"
        if not await liaison_db.noter_le_message(connexion, FOURNISSEUR, message["id"], etablissement_id, type_):
            return {"statut": "deja_vu"}
        try:
            resultat = await _traiter(message, connexion, organization_id, etablissement_id, nom_base, transport, secours)
        except Exception as erreur:  # noqa: BLE001 -- R1 : ce n'est pas perdu : oublié pour la reprise, la liaison le dit
            await liaison_db.oublier_le_message(connexion, FOURNISSEUR, message["id"])
            code = code_d_erreur(erreur)
            logger.warning(f"[.mark] HubRise message {type_} failed for establishment {etablissement_id}: {type(erreur).__name__} ({type(code).__name__})")
            if code != "jeton_refuse":
                await dire_la_liaison(connexion, organization_id, etablissement_id, "erreur", code)
            _reprendre(ctx, erreur)
            return {"statut": "echec", "code": code}
        await liaison_db.marquer_le_message_traite(connexion, FOURNISSEUR, message["id"])
        return {"statut": "traite", "effet": resultat}
    finally:
        await connexion.close()


def _reprendre(ctx: dict | None, erreur: BaseException) -> None:
    """Dans arq, une nouvelle tentative espacée ; hors arq (tests), rien."""
    if not ctx or code_d_erreur(erreur) == "jeton_refuse":
        return
    essai = int(ctx.get("job_try", 1))
    if essai < TENTATIVES_MAX:
        from arq import Retry

        raise Retry(defer=ATTENTE_ENTRE_TENTATIVES_S * essai)


# --------------------------------------------------------------------------- mode passif et relecture des messages gardés par la caisse


async def relever_les_messages(connexion, organization_id: int, nom_base: str, etablissement_id: int, point_de_vente: str, *, transport=None, secours=None) -> dict[str, int]:
    """Relit les messages que la caisse a gardés (``GET /callback/events``) : le mode passif (notre adresse de réception ne reçoit rien) et le filet des messages
    manqués. Chaque message passe par le MÊME traitement que celui reçu (anti-doublon compris) ; il n'est acquitté qu'une fois traité (``deja_vu`` aussi : la caisse
    le rend sinon à chaque relève). Un message qui échoue reste à la caisse pour la relève suivante."""
    prise = await prise_de_l_etablissement(ContexteDePrise(connexion, organization_id, etablissement_id, nom_base, transport))
    bilan = {"lus": 0, "traites": 0, "restent": 0}
    for evenement in await prise.lire_les_messages_en_attente():
        message = {**evenement, "location_id": point_de_vente}
        if lire_le_message(json.dumps(message).encode()) is None:
            continue
        bilan["lus"] += 1
        resultat = await traiter_le_message(None, message, transport=transport, secours=secours)
        if resultat["statut"] in ("traite", "deja_vu", "point_de_vente_inconnu", "etablissement_inconnu"):
            await prise.acquitter_un_message(message["id"])
            bilan["traites"] += 1
        else:
            bilan["restent"] += 1
    return bilan


async def releve_des_messages_hubrise(_ctx=None, bases: list[tuple[int, str]] | None = None, *, transport=None) -> dict[str, Any]:
    """La tâche planifiée (toutes les 30 s). Mode passif : à chaque passage. Messages signés reçus normalement : seulement toutes les ``releve_messages_min`` minutes
    (réglable, 5 par défaut : le filet des messages manqués). Une liaison rompue n'est pas relevée (le jeton est refusé : on ne harcèle pas la caisse)."""
    from api.db.bases_clients.horloge import horloge
    from api.services.base_client.rattachement import organisations_rattachees as rattachees

    sortie: dict[str, Any] = {}
    for organization_id, nom_base in bases if bases is not None else await rattachees():
        try:
            connexion = await base_client.connecter(nom_base)
        except Exception as erreur:  # noqa: BLE001
            logger.error(f"[.mark] Message pickup: no connection for organization {organization_id}: {type(erreur).__name__}")
            continue
        try:
            maintenant = horloge(nom_base).maintenant()
            for liaison in await liaison_db.liaisons_de(connexion, FOURNISSEUR):
                if liaison["etat"] == "rompue" or not liaison["point_de_vente"]:
                    continue
                derniere = liaison["derniere_releve"]
                du = liaison["mode_passif"] or derniere is None or (maintenant - derniere).total_seconds() >= liaison["releve_messages_min"] * 60 - 5
                if not du:
                    continue
                etab = liaison["etablissement_id"]
                try:
                    sortie[f"{organization_id}:{etab}"] = await relever_les_messages(connexion, organization_id, nom_base, etab, liaison["point_de_vente"], transport=transport)
                    await liaison_db.poser_la_veille(connexion, etab, releve=True)
                    if liaison["etat"] == "erreur" and liaison["derniere_erreur"] == "caisse_injoignable":
                        await dire_la_liaison(connexion, organization_id, etab, "ok", synchro=True)  # la caisse répond de nouveau
                except Exception as erreur:  # noqa: BLE001 -- R1 : se voit sur la liaison, les autres établissements continuent
                    code = code_d_erreur(erreur)
                    logger.warning(f"[.mark] Message pickup failed for establishment {etab}: {type(erreur).__name__} ({type(code).__name__})")
                    if code != "jeton_refuse":
                        await dire_la_liaison(connexion, organization_id, etab, "erreur", code)
                    sortie[f"{organization_id}:{etab}"] = {"erreur": code}
        finally:
            await connexion.close()
    return sortie
