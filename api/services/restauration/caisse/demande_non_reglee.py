"""[.mark] Tranche 10B-d (X10) : la demande qu'un appel a laissée sans réponse, alertée à la fin de l'appel.

Un client veut changer ou annuler une commande déjà prête, ou qu'on ne retrouve pas, ou que la base n'a pas pu lire ; le code refuse (rien n'est changé en caisse) et la porte de la commande
note la demande dans la FICHE de l'appel (``contrat.CLE_DEMANDE_NON_REGLEE``, aucune trace en base). À la fin, si aucun transfert vers le restaurant n'a décroché, le restaurant la lit
(courriel et SMS, texte par raison de ``TEXTES_D_ALERTE`` : ce que le restaurant lit, jamais ce que le client entend). Une fin rejouée n'écrit pas deux fois (clé à usage unique).

Trou accepté (T-d2) : un serveur qui meurt avant la fin de l'appel perd la demande (la fiche vit en mémoire). Rien ici ne lève : la fin de l'appel ne casse jamais.

Ex. Client « Ajoutez un tiramisu à ma commande. » (L12 prête, le transfert n'a pas répondu) / à la fin : « Commande L12 prête : le client voulait la changer (+ 1 tiramisu), il n'a pas eu le restaurant. »
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import Any

from loguru import logger
from redis.exceptions import RedisError

from api.db.bases_clients import connexion as base_client
from api.db.bases_clients.connexion import BaseClientIndisponible, NomDeBaseInvalide
from api.db.bases_clients import restauration_liaison as liaison_db
from api.db.bases_clients.restauration_commande import commande_complete
from api.db.bases_clients.restauration_commun import PANNES_DE_BASE
from api.db.bases_clients.restauration_reglage import reglages_du_module
from api.services.base_client import rattachement
from api.services.commande import contrat
from api.services.commande import panier as P
from api.services.equipe.transferts_humains import CLE as CLE_TRANSFERTS
from api.services.restauration.caisse.envoi_a_la_fin import alerter_l_allergie_de_l_appel, allergie_dite
from api.services.restauration.caisse.envoi_caisse import (
    RAISONS_SANS_COMMANDE, alerter, alerter_l_allergie_sans_base, alerter_sans_commande, sans_lever, secours_par_defaut,
)
from api.services.restauration.caisse.prises.modification import difference_des_lignes
from api.services.restauration.envois_et_sms.une_fois import oublier_une_fois, une_seule_fois

RAISONS_DE_LA_DEMANDE = ("prete_changement_demande", "prete_annulation_demandee", "introuvable", "panne_de_base")


def _vers_le_restaurant(cible: Any) -> bool:
    """La cible d'un renvoi : le numéro de l'établissement (``numero:…``, et ``numero:***`` quand l'outil n'a rien dit, comme il le note par défaut), jamais une personne de l'équipe
    (``personne:…``) ni une autre cible : celle-là n'a pas dit la demande au restaurant."""
    return str(cible or "numero:***").startswith("numero:")


def _l_heure(valeur: Any) -> datetime | None:
    try:
        return datetime.fromisoformat(valeur) if isinstance(valeur, str) else None
    except ValueError:
        return None


def _un_transfert_a_decroche(fiche: dict, apres: Any = None) -> bool:
    """Un renvoi vers le RESTAURANT a décroché APRÈS la demande : le restaurant l'a eue en direct, aucune alerte. Décroché vers une autre cible : l'alerte part (audit, D5) ; décroché AVANT
    la demande : l'alerte part (DS-5, 20-decisions-sensibles H, INV-25, P7). Une heure absente ou illisible, d'un côté ou de l'autre : l'alerte part (rien ne prouve que le restaurant
    ait entendu la demande ; une alerte de trop vaut mieux qu'une demande perdue)."""
    depuis = _l_heure(apres)
    if depuis is None:
        return False
    for e in fiche.get(CLE_TRANSFERTS) or []:
        if not (isinstance(e, dict) and e.get("issue") == "decroche" and _vers_le_restaurant(e.get("cible"))):
            continue
        le = _l_heure(e.get("le"))
        try:
            if le is not None and le >= depuis:
                return True
        except TypeError:  # une heure avec fuseau contre une sans : illisible
            continue
    return False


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


class _CleDeFin:
    """La clé « une fin rejouée n'alerte pas deux fois » (``fin:…``, distincte de la clé des SMS). Elle n'est prise qu'au dernier moment, l'alerte composée et juste avant de partir
    (``prendre``) ; une panne avant elle ne consomme rien, une panne après la rend (``rendre``) : la fin rejouée alerte (audit, D5)."""

    def __init__(self, demande: dict, run_id: Any) -> None:
        self.cle, self.run_id, self.prise = f"fin:{demande.get('etablissement_id')}:{run_id}:{demande['raison']}", run_id, False

    async def prendre(self) -> bool:
        """``True`` la première fois. La clé tombée (Redis) ne tait jamais une alerte : elle part, au pire deux fois (R1)."""
        try:
            premiere = await une_seule_fois(self.cle)
        except (RedisError, OSError, TimeoutError) as erreur:
            logger.error(f"[.mark] Call {self.run_id}: the once-only key is unavailable, the alert goes out anyway: {type(erreur).__name__}")
            return True
        self.prise = premiere
        return premiere

    async def rendre(self) -> None:
        if not self.prise:
            return
        try:
            await oublier_une_fois(self.cle)
        except (RedisError, OSError, TimeoutError):
            logger.error(f"[.mark] Call {self.run_id}: the once-only key could not be given back")


async def _se_connecter(organization_id: int, run_id: Any) -> Any:
    """La base de l'organisation de l'appel, ou ``None`` (aucune base rattachée, ou qui ne répond pas : le courriel part quand même, sans la commande ni le SMS)."""
    try:
        nom_base = await rattachement.nom_de_la_base(organization_id)
        return await base_client.connecter(nom_base) if nom_base else None
    except (BaseClientIndisponible, NomDeBaseInvalide) as erreur:
        logger.error(f"[.mark] Call {run_id}: no connection to alert its unsettled request ({type(erreur).__name__})")
        return None


async def _alerter_sur_la_base(c: Any, organization_id: int, run_id: Any, demande: dict, allergie: str, avant_l_envoi: Callable[[], Awaitable[bool]]) -> bool:
    """``False`` : aucun canal n'est parti (R2), la clé de la fin doit être rendue pour que la fin rejouée alerte ; ``True`` : parti, ou rien à rejouer."""
    raison, etablissement_id = demande["raison"], demande.get("etablissement_id")
    if etablissement_id not in await liaison_db.ids_des_sites(c):  # cloisonnement : un établissement qui n'est pas un site de CETTE organisation n'est jamais lu
        logger.error(f"[.mark] Call {run_id}: its unsettled request names a place that is not one of its sites, not alerted")
        return True
    if raison in RAISONS_SANS_COMMANDE:
        return await alerter_sans_commande(c, organization_id, etablissement_id, raison, secours_par_defaut, telephone=str(demande.get("telephone") or ""),
                                    cle=f"alerte:{etablissement_id}:{run_id}:{raison}", avant_l_envoi=avant_l_envoi, appel_id=str(run_id))
    numero = str(demande.get("numero") or "")
    commande = await commande_complete(c, etablissement_id, numero) if numero else None
    if commande is None:
        logger.error(f"[.mark] Call {run_id}: the order of its unsettled request is not one of this place's, not alerted")
        return True
    detail = await _detail_de_la_demande(c, etablissement_id, commande, demande.get("demande") or {})
    return await alerter(c, organization_id, etablissement_id, numero, secours_par_defaut, raison, detail=detail, allergie=allergie, cle_d_appel=str(run_id),
                         avant_l_envoi=avant_l_envoi)


def la_demande_a_alerter(fiche: dict | None) -> dict | None:
    """La demande non réglée à alerter : notée dans la fiche, d'une raison connue, et qu'aucun transfert vers le restaurant n'a décrochée après elle. ``None`` sinon."""
    demande = fiche.get(contrat.CLE_DEMANDE_NON_REGLEE) if isinstance(fiche, dict) else None
    if not isinstance(demande, dict) or demande.get("raison") not in RAISONS_DE_LA_DEMANDE or _un_transfert_a_decroche(fiche, demande.get("le")):
        return None
    return demande


def _la_prete_dont_l_allergie_reste_a_dire(fiche: dict | None, demande: dict | None, allergie: str) -> dict | None:
    """A1 : la commande prête retrouvée dont l'allergie dite doit arriver à la cuisine EN PLUS : une allergie dite, une prête retrouvée dans l'appel (que la demande soit restée, retirée
    par « laissez », ou jamais faite), et pas déjà portée par l'alerte de la demande d'une prête (le courriel et le SMS de la demande la disent), et que l'appel n'ait pas sa propre commande (l'allergie part avec elle). ``None`` sinon."""
    prete = fiche.get(contrat.CLE_PRETE_RETROUVEE) if isinstance(fiche, dict) else None
    panier = P.du_dossier(fiche) if isinstance(fiche, dict) and isinstance(fiche.get(P.CLE), dict) else {}
    if panier.get("lignes") or panier.get("enregistree"):
        return None  # « une commande à part » : l'allergie part avec la commande neuve (sa note), pas sur la prête qu'elle n'a pas touchée
    if not allergie or not isinstance(prete, dict) or not prete.get("numero") or (demande is not None and demande["raison"] not in RAISONS_SANS_COMMANDE):
        return None
    return prete


async def _l_allergie_sans_base(organization_id: int, prete: dict, allergie: str, telephone: str, cle: _CleDeFin) -> None:
    """La panne « base illisible » de l'allergie (03 § A et B) : le courriel part au restaurant ET à .mark, une fois (la clé de la fin), jamais perdu."""
    if await cle.prendre() and not await alerter_l_allergie_sans_base(organization_id, secours_par_defaut, court=str(prete.get("numero_court") or ""), allergie=allergie, telephone=telephone):
        await cle.rendre()  # R2 : le courriel est tombé : la fin rejouée alerte


async def _alerter_l_allergie_de_la_prete(c: Any, organization_id: int, run_id: Any, prete: dict, allergie: str, telephone: str, cle: _CleDeFin) -> None:
    """L'allergie dite sur une commande prête : alerte ``allergie_non_transmise`` (courriel ET SMS), une fois par appel, par commande et par allergie (DS-3 : la marque ``resto_alerte``, 067 : la fin rejouée
    n'alerte pas deux fois). Base qui ne répond pas, OU qui répond puis lève (lecture des sites, pose de la marque : A-3 suite 2) : la même panne, le courriel part seul, sans la commande jointe, sous la clé de la fin. Une erreur de notre code (pas la base) : la même alerte (rien de perdu), journal « code error » à part (F37).
    Une marque posée puis défaite par la porte laisse la fin rejouée alerter ; la marque DS-3 d'une alerte partie ne lève jamais (sa confirmation est avalée plus bas) : pas de doublon."""
    if c is not None:
        try:
            await alerter_l_allergie_de_l_appel(c, organization_id, str(run_id), str(prete["numero"]), allergie)
            return
        except (BaseClientIndisponible, *PANNES_DE_BASE) as erreur:  # une panne de base sur le chemin de l'allergie n'est jamais tue : c'est la panne « base illisible »
            logger.error(f"[.mark] Call {run_id}: the database failed on its allergy alert, alerted as unreadable ({type(erreur).__name__})")
        except Exception as erreur:  # noqa: BLE001 -- F37 (faibles du lot 3) : une erreur de NOTRE code, pas la base : la même alerte part (rien de perdu), le journal la dit à part
            logger.error(f"[.mark] Call {run_id}: a code error (not the database) on its allergy alert, alerted as unreadable all the same ({type(erreur).__name__})")
    await _l_allergie_sans_base(organization_id, prete, allergie, telephone, cle)


def _cle_sans_organisation(run_id: Any, demande: dict | None, prete: dict | None) -> _CleDeFin | None:
    """La clé « .mark prévenu une fois » d'une fin sans organisation : celle de l'appel ; sans identifiant d'appel (F35, faibles du lot 3), celle tirée de la fiche : le site, la raison
    et l'heure de la demande (``le``), ou, pour l'allergie d'une prête sans demande, le numéro de la prête. Rien de tout cela : aucune clé (prévenu à chaque fin, jamais tu)."""
    if run_id:
        return _CleDeFin({"raison": "sans_organisation", "etablissement_id": "-"}, run_id)
    if demande is not None and demande.get("le"):
        return _CleDeFin({"raison": f"sans_organisation:{demande['raison']}", "etablissement_id": demande.get("etablissement_id")}, f"sans-id:{demande['le']}")
    if prete is not None and prete.get("numero"):
        return _CleDeFin({"raison": "sans_organisation:allergie_non_transmise", "etablissement_id": prete.get("etablissement_id")}, f"sans-id:{prete['numero']}")
    return None


async def _prevenir_mark_d_une_fin_sans_organisation(organization_id: Any, run_id: Any, demande: dict | None, prete: dict | None) -> None:
    """A-3 suite (03-envoi-et-alertes § A et B, décision du 03/12) : l'appel a fini sans organisation (ou sans identifiant) alors qu'il laissait une demande ou une allergie à dire : le
    restaurant ne peut pas être prévenu, c'est une panne de notre code : .mark seul, UNE fois (``_cle_sans_organisation``). Ne lève jamais."""
    from api.services.apres_appel import notification

    cle = _cle_sans_organisation(run_id, demande, prete)
    if cle is not None and not await cle.prendre():
        return
    quoi = (demande or {}).get("raison") or "allergie_non_transmise"
    sans, without = ("sans organisation", "without its organization") if not organization_id else ("sans identifiant", "without an id")
    sujet = f"Fin d'appel {sans} : une demande n'a pas pu être dite au restaurant / call ended {without}"  # F36 : le sujet dit la même chose que le texte
    texte = (f"Un appel ({run_id or 'sans identifiant'}) a fini {sans} : sa demande non réglée ({quoi}) n'a pas pu être dite au restaurant. C'est une erreur de .mark.\n"
             f"A call ({run_id or 'no id'}) ended {without}: its unsettled request ({quoi}) could not be told to the restaurant. This is a .mark error.\n")
    if not await sans_lever(notification.notifier(None, sujet, texte, portee="mark"), f"Call {run_id}: telling .mark about a call without organization") and cle is not None:
        await cle.rendre()  # R2 : rien n'est parti : la fin rejouée prévient


async def _alerter(organization_id: int | None, run_id: Any, fiche: dict | None) -> None:
    demande = la_demande_a_alerter(fiche)
    allergie = allergie_dite(fiche)
    prete = _la_prete_dont_l_allergie_reste_a_dire(fiche, demande, allergie)
    if demande is None and prete is None:
        return  # rien à dire (aucune base ouverte), ou le restaurant a décroché
    if not organization_id or not run_id:
        logger.error(f"[.mark] Call {run_id} ended without its organization or id: its unsettled request is not alerted to the restaurant")
        await _prevenir_mark_d_une_fin_sans_organisation(organization_id, run_id, demande, prete)  # A-3 suite : une vraie fin d'appel sans organisation est une panne de notre code : .mark, une fois
        return
    c = await _se_connecter(organization_id, run_id)
    try:
        if prete is not None:
            cle_allergie = _CleDeFin({"raison": "allergie_non_transmise", "etablissement_id": prete.get("etablissement_id")}, run_id)
            # l'alerte de la demande part quand même si celle de l'allergie lève (au journal)
            await sans_lever(_alerter_l_allergie_de_la_prete(c, organization_id, run_id, prete, allergie, str(prete.get("telephone") or ""), cle_allergie), f"Call {run_id}: alerting its allergy")
        if demande is not None:
            await _alerter_la_demande(c, organization_id, run_id, demande, allergie)
    finally:
        if c is not None:
            await c.close()


async def _alerter_la_demande(c: Any, organization_id: int, run_id: Any, demande: dict, allergie: str) -> None:
    cle = _CleDeFin(demande, run_id)
    if c is None:  # la base ne répond pas : le courriel part seul, sans la commande
        if not await alerter_sans_commande(None, organization_id, None, "panne_de_base", secours_par_defaut, telephone=str(demande.get("telephone") or ""), cle="", avant_l_envoi=cle.prendre):
            await cle.rendre()  # R2 : le courriel est tombé : la fin rejouée alerte
        return
    try:
        if not await _alerter_sur_la_base(c, organization_id, run_id, demande, allergie, cle.prendre):
            await cle.rendre()  # R2 : ni le SMS ni le courriel ne sont partis (sans lever) : la clé est rendue, la fin rejouée par le filet alerte
    except BaseException:
        await cle.rendre()  # une panne après la clé : la fin rejouée alerte
        raise


async def alerter_la_demande_non_reglee(organization_id: int | None, run_id: Any, fiche: dict | None) -> None:
    """Voir le module. Ne lève jamais (R1) : la fin de l'appel continue."""
    await sans_lever(_alerter(organization_id, run_id, fiche), f"Call {run_id}: alerting its unsettled request")
