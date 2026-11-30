"""[.mark] Tranche 10B-d (X10) : la demande qu'un appel a laissée sans réponse, alertée à la fin de l'appel.

Un client veut changer ou annuler une commande déjà prête, ou qu'on ne retrouve pas, ou que la base n'a pas pu lire ; le code refuse (rien n'est changé en caisse) et la porte de la commande
note la demande dans la FICHE de l'appel (``contrat.CLE_DEMANDE_NON_REGLEE``, aucune trace en base). À la fin, si aucun transfert vers le restaurant n'a décroché, le restaurant la lit
(courriel et SMS, texte par raison de ``TEXTES_D_ALERTE`` : ce que le restaurant lit, jamais ce que le client entend). Une fin rejouée n'écrit pas deux fois (clé à usage unique).

Trou accepté (T-d2) : un serveur qui meurt avant la fin de l'appel perd la demande (la fiche vit en mémoire). Rien ici ne lève : la fin de l'appel ne casse jamais.

Ex. Client « Ajoutez un tiramisu à ma commande. » (L12 prête, le transfert n'a pas répondu) / à la fin : « Commande L12 prête : le client voulait la changer (+ 1 tiramisu), il n'a pas eu le restaurant. »
"""

from __future__ import annotations

from typing import Any

from loguru import logger
from redis.exceptions import RedisError

from api.db.bases_clients import connexion as base_client
from api.db.bases_clients.connexion import BaseClientIndisponible, NomDeBaseInvalide
from api.db.bases_clients import restauration_liaison as liaison_db
from api.db.bases_clients.restauration_commande import commande_complete
from api.db.bases_clients.restauration_reglage import reglages_du_module
from api.services.base_client import rattachement
from api.services.commande import contrat
from api.services.commande import panier as P
from api.services.commande.moteur.socle import allergie_de_la_commande
from api.services.equipe.transferts_humains import CLE as CLE_TRANSFERTS
from api.services.restauration.caisse.envoi_caisse import RAISONS_SANS_COMMANDE, alerter, alerter_sans_commande, sans_lever, secours_par_defaut
from api.services.restauration.caisse.prises.modification import difference_des_lignes
from api.services.restauration.envois_et_sms.une_fois import une_seule_fois

RAISONS_DE_LA_DEMANDE = ("prete_changement_demande", "prete_annulation_demandee", "introuvable", "panne_de_base")


def _un_transfert_a_decroche(fiche: dict) -> bool:
    """Un renvoi vers le restaurant a décroché : le restaurant a eu la demande en direct, aucune alerte."""
    return any(isinstance(e, dict) and e.get("issue") == "decroche" for e in fiche.get(CLE_TRANSFERTS) or [])


def _allergie_dite(fiche: dict) -> str:
    """L'allergie de la commande de cet appel, lue par le lecteur de la commande (jamais une lecture de plus de ce que le greffier a noté)."""
    return (allergie_de_la_commande(P.du_dossier(fiche)) or "") if isinstance(fiche.get(P.CLE), dict) else ""


def _lignes_apres_la_demande(avant: list[dict], demande: dict) -> list[dict]:
    """Les lignes de la commande telles que le client les voulait : les retraits et les quantités changées (par rang de ligne, à partir de 1), puis les articles ajoutés. Les articles
    ajoutés portent le nom que le modèle a dit (la commande prête n'est pas rechargée : aucun produit n'est relu à la carte)."""
    retirees = {str(n) for n in demande.get("retirer_article") or []}
    quantites = {str(c.get("ligne")): c.get("quantite") for c in demande.get("changer_quantite") or [] if isinstance(c, dict)}
    apres = []
    for rang, ligne in enumerate(avant, start=1):
        if str(rang) in retirees:
            continue
        apres.append({**ligne, "quantite": quantites.get(str(rang), ligne.get("quantite"))})
    for ajout in demande.get("ajouter") or []:
        if isinstance(ajout, dict) and ajout.get("article"):
            apres.append({"code_caisse": str(ajout["article"]), "nom": str(ajout["article"]), "quantite": ajout.get("quantite") or 1})
    return apres


async def _detail_de_la_demande(c: Any, etablissement_id: int, commande: dict, demande: dict) -> str:
    """La différence que le client demandait, écrite comme celle d'une modification (``difference_des_lignes``) : « + 1 regina »."""
    if not any(demande.get(cle) for cle in ("ajouter", "retirer_article", "changer_quantite")):
        return ""
    reglages = await reglages_du_module(c, etablissement_id)
    avant = commande.get("lignes") or []
    return difference_des_lignes(avant, _lignes_apres_la_demande(avant, demande), reglages)


async def _premiere_fois(demande: dict, run_id: Any) -> bool:
    """Une fin rejouée n'alerte pas deux fois. La clé tombée (Redis) ne tait jamais une alerte : elle part, au pire deux fois (R1)."""
    try:
        return await une_seule_fois(f"alerte:{demande.get('etablissement_id')}:{run_id}:{demande['raison']}")
    except (RedisError, OSError, TimeoutError) as erreur:
        logger.error(f"[.mark] Call {run_id}: the once-only key is unavailable, the alert goes out anyway: {type(erreur).__name__}")
        return True


async def _se_connecter(organization_id: int, run_id: Any) -> Any:
    """La base de l'organisation de l'appel, ou ``None`` (aucune base rattachée, ou qui ne répond pas : le courriel part quand même, sans la commande ni le SMS)."""
    try:
        nom_base = await rattachement.nom_de_la_base(organization_id)
        return await base_client.connecter(nom_base) if nom_base else None
    except (BaseClientIndisponible, NomDeBaseInvalide):
        logger.exception(f"[.mark] Call {run_id}: no connection to alert its unsettled request")
        return None


async def _alerter_sur_la_base(c: Any, organization_id: int, run_id: Any, demande: dict, allergie: str) -> None:
    raison, etablissement_id = demande["raison"], demande.get("etablissement_id")
    if etablissement_id not in await liaison_db.ids_des_sites(c):  # cloisonnement : un établissement qui n'est pas un site de CETTE organisation n'est jamais lu
        logger.error(f"[.mark] Call {run_id}: its unsettled request names a place that is not one of its sites, not alerted")
        return
    if raison in RAISONS_SANS_COMMANDE:
        await alerter_sans_commande(c, organization_id, etablissement_id, raison, secours_par_defaut, telephone=str(demande.get("telephone") or ""),
                                    cle=f"alerte:{etablissement_id}:{run_id}:{raison}")
        return
    numero = str(demande.get("numero") or "")
    commande = await commande_complete(c, etablissement_id, numero) if numero else None
    if commande is None:
        logger.error(f"[.mark] Call {run_id}: the order of its unsettled request is not one of this place's, not alerted")
        return
    detail = await _detail_de_la_demande(c, etablissement_id, commande, demande.get("demande") or {})
    await alerter(c, organization_id, etablissement_id, numero, secours_par_defaut, raison, detail=detail, allergie=allergie, cle_d_appel=str(run_id))


async def _alerter(organization_id: int | None, run_id: Any, fiche: dict | None) -> None:
    demande = fiche.get(contrat.CLE_DEMANDE_NON_REGLEE) if isinstance(fiche, dict) else None
    if not isinstance(demande, dict) or demande.get("raison") not in RAISONS_DE_LA_DEMANDE or _un_transfert_a_decroche(fiche):
        return  # rien à dire (aucune base ouverte), ou le restaurant a décroché
    if not organization_id or not run_id:
        logger.error(f"[.mark] Call {run_id} ended without its organization or id: its unsettled request is not alerted")
        return
    if not await _premiere_fois(demande, run_id):
        return
    c = await _se_connecter(organization_id, run_id)
    if c is None:  # la base ne répond pas : le courriel part seul, sans la commande
        await alerter_sans_commande(None, organization_id, None, "panne_de_base", secours_par_defaut, telephone=str(demande.get("telephone") or ""), cle="")
        return
    try:
        await _alerter_sur_la_base(c, organization_id, run_id, demande, _allergie_dite(fiche))
    finally:
        await c.close()


async def alerter_la_demande_non_reglee(organization_id: int | None, run_id: Any, fiche: dict | None) -> None:
    """Voir le module. Ne lève jamais (R1) : la fin de l'appel continue."""
    await sans_lever(_alerter(organization_id, run_id, fiche), f"Call {run_id}: alerting its unsettled request")
