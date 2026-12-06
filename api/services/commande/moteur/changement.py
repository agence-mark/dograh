"""[.mark] Moteur de la commande : le changement ou l'annulation d'une commande déjà enregistrée.

Le moteur est découpé par sujet (``moteur/__init__.py`` garde tous les noms publics). Lot 8b-1b (§ 17 l.404) : le changement réécrit la ligne en base, l'annulation ne touche pas la caisse.
T38 : l'annulation d'une ligne de l'appel (``tenter_l_annulation``) et sa retente (``refaire_l_annulation``), partagées par le client qui annule et par le métier qui retire l'accord après le « oui ».
"""

from __future__ import annotations

import copy
from typing import Any

from loguru import logger

from api.db.bases_clients.restauration_commun import PANNES_DE_BASE
from api.services.actions_communes import conversation as CONV
from api.services.actions_communes import du as DU
from api.services.commande import contrat
from api.services.commande import etape as ETAPE
from api.services.commande.etape import CLE_ALLERGIE_DE_LA_REPRISE
from api.services.commande import panier as P
from api.services.commande.note import separer_l_allergie
from api.services.commande.moteur.articles import etat_apres_ajout, vider_commande
from api.services.commande.moteur.enregistrement import enregistrer, reecrire
from api.services.commande.moteur.mode_et_adresse import garder_le_mode_voulu, reprendre_le_mode_en_attente
from api.services.commande.moteur.prealables import chiffrer_le_panier
from api.services.commande.moteur.reglement import regler
from api.services.commande.moteur.socle import (
    Appelant,
    Reglages,
    _r,
    allergie_de_la_commande,
    avec_le_panier,
    commande_de_l_appel,
    remises_tombees,
)
from api.services.commande.resultat import Resultat
from api.services.commande.source import Source

CLE_ANNULATION_A_REFAIRE = "annulation_a_refaire"  # le numéro de la ligne dont la marque « accord retiré » ou l'annulation n'a pas abouti (une donnée, jamais un drapeau)
# Clôture lot 1 (R-B) : la cause de cette annulation (``client``, ``allergie``, ``changement_non_fait``), à côté du numéro : avant, la clé disait « le client a confirmé »
# même pour une allergie, et la fin d'appel annulait sans alerte. Absente (fiche d'avant) : ``client``.
CLE_CAUSE_DE_L_ANNULATION_A_REFAIRE = "cause_de_l_annulation_a_refaire"
# 10B-c (C3) : le numéro long de la commande d'un AUTRE appel dont l'annulation, demandée au « oui », n'a pas pu être marquée en base (une donnée, jamais un drapeau)
CLE_ANNULATION_DEMANDEE_A_REFAIRE = "annulation_demandee_a_refaire"


CLE_VERSION_D_AVANT_RESTE = "version_d_avant_reste"  # CMD-11 : le fait rendu au modèle quand le changement n'a pas abouti ou est refusé : la version accordée (en base) reste
CLE_ARTICLES_GARDES = "articles_gardes"  # F16 (Q-N6) : avec ``version_d_avant_reste``, les articles de la version accordée remise, ``[{nom, quantite, choix}]``, sans prix


def articles_gardes(p: dict[str, Any]) -> list[dict[str, Any]]:
    """F16 (Q-N6) : les articles du panier (la version accordée qui revient au « non »), tels que le modèle les dit : le nom, la quantité, les choix ; jamais un prix."""
    return [{"nom": l["nom"], "quantite": P.pieces(l), "choix": [c["nom"] for c in l.get("choix") or [] if c.get("nom")]} for l in p.get("lignes") or []]
CLE_NUMERO_REFUSE = "numero_du_changement_refuse"  # CMD-11 reprise 3 : au « non », le numéro court de la version refusée, quand celui qui revient est autre (gardé du modèle)
# F13 (Q-N6, appliquée en attendant Pierre ; RC3) : au « non », l'heure de la version qui revient, quand elle n'est pas celle de la version refusée ; le modèle la redit (« Je garde votre
# commande comme avant, pour vingt heures. »). Une heure qui ne change pas n'est pas redite
CLE_HEURE_REVENUE = "heure_revenue"


def retenir_la_version_d_avant(p: dict[str, Any], recue: Any, *, question_ouverte: bool) -> bool:
    """CMD-11 (décision du coordinateur, 03/12, applique CMD-11 et P8) : le changement de la commande enregistrée est écrit tout de suite ; la version de RÉFÉRENCE (la dernière que le
    client a accordée) est gardée au panier jusqu'à son « oui » à « c'est bon ? ». ``recue`` : ce que la base avait reçu juste avant cette écriture. Second audit (coordinateur 03/12
    13 h 12) : la référence ne bouge qu'à un « oui » (ou à la fin de l'appel) : tant que la question du changement est ouverte (``question_ouverte`` : aucun « oui » depuis), la référence
    gardée reste, un second changement ne la remplace pas ; question tombée (annulation, allergie, panier vidé), la garde d'avant ne vaut plus et ``recue`` la remplace.
    Rend ``False`` (rien gardé, aucune question) sans version de référence."""
    if question_ouverte and isinstance(p.get(contrat.CLE_VERSION_A_RELIRE), dict):
        return True
    if not isinstance(recue, dict):
        p.pop(contrat.CLE_VERSION_A_RELIRE, None)
        return False
    p[contrat.CLE_VERSION_A_RELIRE] = copy.deepcopy(recue)
    return True


# CMD-11 (second audit, P8) : les faits de la réécriture qui ne disent pas le « non » au client. Revenue à la commande d'un autre appel, ``changement_annule`` dirait la même chose
# autrement (un seul fait : ``version_d_avant_reste``) ; refusée, ``commande_d_avant_gardee`` parlerait de la version écrite comme de « la commande d'avant » (le contraire du refus).
_FAITS_DE_LA_REECRITURE = ("changement_annule", "commande_d_avant_gardee", CLE_VERSION_D_AVANT_RESTE)


async def revenir_a_la_version_d_avant(source: Source, p: dict[str, Any], regles: Reglages, appelant: Appelant) -> Resultat:
    """CMD-11 : « non » à « c'est bon ? » après un changement de la commande enregistrée : la version de référence (la dernière accordée) est REMISE en base (la ligne est réécrite à sa
    place, par la même voie que le changement : tout ou rien ; une commande d'un autre appel reprise : la neuve écrite pour rien est annulée et la commande d'origine redevient celle de
    l'appel) et dans le panier ; le modèle reçoit UN fait, ``version_d_avant_reste``, et demande ce que le client veut. La garde est rendue dans tous les cas (le « non » ne se rejoue pas).
    Quand la base refuse de remettre la version d'avant, rien n'est dit de remis : le seul fait ``version_d_avant_non_remise`` laisse la version écrite telle quelle."""
    garde = p.pop(contrat.CLE_VERSION_A_RELIRE, None)
    commande = commande_de_l_appel(p)
    if not isinstance(garde, dict) or commande is None:
        return _r("OK", {"rien_ajoute": True}, "")
    ecrite = copy.deepcopy(p)
    P.revenir_a_la_commande_enregistree(p, {**copy.deepcopy(p), "commande_enregistree": garde})
    r = await changer_commande_enregistree(source, p, regles, appelant, ecrite)
    faits = {k: v for k, v in (r.faits or {}).items() if k not in _FAITS_DE_LA_REECRITURE}
    remise = r.statut == "ENREGISTREE" or (r.statut == "OK" and bool((r.faits or {}).get("changement_annule")))  # revenue à la commande d'origine : la base est revenue aussi
    if not remise:
        return _r(r.statut, {**faits, "version_d_avant_non_remise": True, "numero_court": commande.get("numero_court")}, r.suggestion, r.manque)
    revenue = commande_de_l_appel(p) or {}
    revenu = revenue.get("numero_court")
    # F16 (Q-N6, Pierre 04/12 10 h 19 : filets oui, rails non) : aucune phrase du code ; le fait du « non » porte les articles gardés (la version accordée, remise au panier),
    # sans prix, et le modèle les dit avec ses mots (« D'accord, je garde votre margherita et votre coca. »)
    faits = {CLE_VERSION_D_AVANT_RESTE: True, CLE_ARTICLES_GARDES: articles_gardes(p), "numero_court": revenu}
    if revenue.get("quand_dit") and revenue.get("heure_annoncee") != commande.get("heure_annoncee"):
        faits[CLE_HEURE_REVENUE] = revenue["quand_dit"]  # F13 : l'heure change avec le « non » : elle est redite
    if revenu and commande.get("numero_court") and revenu != commande.get("numero_court"):
        # reprise 3 (coordinateur 03/12 15 h 08, moyen 2) : le « non » ramène un autre numéro (le mode d'avant, son préfixe) : le numéro refusé est gardé pour que le code dise la
        # phrase du numéro (``porte._phrase_du_numero_de_commande``) ; jamais montré au modèle
        faits[CLE_NUMERO_REFUSE] = commande.get("numero_court")
    return avec_le_panier(_r("OK", faits, ""), p)


async def tenter_la_demande_d_annulation(source: Source, p: dict[str, Any], numero: str, appel_id: str) -> bool | None:
    """10B-c (C3) : la marque « annulation demandée par cet appel » sur la commande ``numero`` d'un autre appel ; rien n'est dit à la caisse (la fin de l'appel ou le filet
    la règle). ``True`` : la marque de cet appel est posée, le numéro sort de ``CLE_ANNULATION_DEMANDEE_A_REFAIRE`` ; ``False`` : la base la refuse (commande déjà remise,
    annulée, ou demandée par un autre appel), la clé n'est pas touchée (une demande restée à poser reste lue par la fin de l'appel, qui alerte si la commande est remise).
    Une panne de base rend ``None`` et garde le numéro dans la clé : la retente de chaque tour la rejoue, sinon la fin de l'appel la pose d'après la fiche finale ;
    journalisée avec sa trace, jamais le numéro."""
    try:
        posee = await source.demander_l_annulation(numero, appel_id)
    except PANNES_DE_BASE as erreur:
        logger.error(f"[.mark] la base est en panne à la demande d'annulation d'une commande d'un autre appel : elle est retentée aux tours suivants, sinon à la fin de l'appel ({type(erreur).__name__})")
        p[CLE_ANNULATION_DEMANDEE_A_REFAIRE] = numero
        return None
    if posee:
        p.pop(CLE_ANNULATION_DEMANDEE_A_REFAIRE, None)
    return bool(posee)


async def _deja_demandee_ailleurs(source: Source, numero: str, appel_id: str) -> bool:
    """R3 : la marque d'un autre appel sur la commande refusée. Une panne de base rend ``False`` (le refus reste « impossible », jamais un fait inventé), journalisée."""
    try:
        return await source.annulation_demandee_par_un_autre_appel(numero, appel_id)
    except PANNES_DE_BASE as erreur:
        logger.error(f"[.mark] la base est en panne à la lecture de la marque d'annulation d'un autre appel : le refus reste dit tel quel ({type(erreur).__name__})")
        return False


async def tenter_l_annulation(source: Source, p: dict[str, Any], numero: str, **options: bool) -> Resultat | None:
    """La marque puis l'annulation de la ligne ``numero`` (``annuler_une_commande``, avec ses ``options``) : rend la réponse de la base (``OK``, ``DEJA_FAIT`` ou un refus) et retire
    ``CLE_ANNULATION_A_REFAIRE``. Une panne de base rend ``None`` : journalisée avec sa trace (jamais le numéro), le numéro est gardé dans la clé et la retente de chaque tour le rejoue."""
    try:
        r = await source.annuler_une_commande(numero, **options)
    except PANNES_DE_BASE as erreur:  # une panne ne garde jamais l'accord : il est retiré quand même (la fin de l'appel n'envoie rien), la trace est journalisée
        logger.error(f"[.mark] la base est en panne à l'annulation d'une ligne : l'accord est retiré quand même, l'annulation est retentée aux tours suivants ({type(erreur).__name__})")
        p[CLE_ANNULATION_A_REFAIRE] = numero
        p[CLE_CAUSE_DE_L_ANNULATION_A_REFAIRE] = options.get("cause", "client")
        return None
    p.pop(CLE_ANNULATION_A_REFAIRE, None)
    p.pop(CLE_CAUSE_DE_L_ANNULATION_A_REFAIRE, None)
    return r


async def tenter_de_retirer_l_accord(source: Source, p: dict[str, Any], numero: str) -> Resultat | None:
    """Clôture lot 3 (CMD-2, INV-4) : une allergie dite après le « oui » pose la marque d'accord retiré sur la ligne ``numero`` (``Source.retirer_l_accord``) ; la ligne reste ``retenue``, elle
    n'est PAS annulée. Rend la réponse de la base, ``None`` sur une panne (journalisée, le numéro est gardé avec la cause ``allergie`` : la retente de chaque tour repose la marque).
    DS-2 (INV-12 ; décision du coordinateur du 03/12 0 h 47) : l'allergie de la commande est écrite avec la ligne au retrait (``allergie``), pour que le filet sans fiche la relise."""
    try:
        r = await source.retirer_l_accord(numero, allergie=allergie_de_la_commande(p))
    except PANNES_DE_BASE as erreur:
        logger.error(f"[.mark] la base est en panne à la marque d'accord retiré : l'accord est retiré quand même, la marque est reposée aux tours suivants ({type(erreur).__name__})")
        p[CLE_ANNULATION_A_REFAIRE] = numero
        p[CLE_CAUSE_DE_L_ANNULATION_A_REFAIRE] = "allergie"
        return None
    p.pop(CLE_ANNULATION_A_REFAIRE, None)
    p.pop(CLE_CAUSE_DE_L_ANNULATION_A_REFAIRE, None)
    return r


async def noter_l_allergie_de_la_ligne_retiree(source: Source, p: dict[str, Any]) -> None:
    """DS-2 (INV-12), R-G tranchée par le coordinateur (bloc DS-2) : tant que la ligne de cet appel reste retirée (``CLE_DE_LA_LIGNE_ANNULEE``), chaque allergie nouvelle est écrite
    dans sa note (``Source.noter_l_allergie``, la même écriture que le retrait) : le filet sans fiche la relit. Une ligne qui n'est plus ``retenue`` n'est pas touchée. Une panne de
    base est journalisée (la fiche garde l'allergie pour la fin de l'appel) ; rien n'est dit au client."""
    numero, allergie = p.get(ETAPE.CLE_DE_LA_LIGNE_ANNULEE), allergie_de_la_commande(p)
    if not numero or not allergie:
        return
    try:
        await source.noter_l_allergie(str(numero), allergie)
    except PANNES_DE_BASE as erreur:
        logger.error(f"[.mark] la base est en panne à l'écriture d'une allergie nouvelle sur la ligne retirée : la fiche la garde pour la fin de l'appel ({type(erreur).__name__})")


async def refaire_l_annulation(source: Source, p: dict[str, Any], appel_id: str | None = None) -> None:
    """T38 : retente l'annulation d'une ligne que la panne a laissée ``retenue``, tant que l'accord reste retiré (la commande n'est pas de nouveau enregistrée). Elle ne vise qu'une
    ligne encore ``retenue`` (``seulement_si_retenue`` : jamais la caisse) ; réussie, refusée, ou l'accord redonné (la marque est effacée, il ne faut plus l'annuler), elle n'est
    plus retentée. Une annulation du panier (``porte.annuler``) ne touche pas la ligne en base : elle ne l'arrête pas. Rien n'est dit au client.
    10B-c (C3) : d'abord la demande d'annulation d'une commande d'un autre appel restée à marquer (``appel_id`` : l'appel qui l'a demandée), quelle que soit l'étape : le
    « oui » est dit, il vaut jusqu'à la fin de l'appel ; refusée (commande remise entre-temps), elle reste pour la fin de l'appel, qui alerte le restaurant."""
    demandee = p.get(CLE_ANNULATION_DEMANDEE_A_REFAIRE)
    if demandee and appel_id:
        await tenter_la_demande_d_annulation(source, p, str(demandee), appel_id)
    numero = p.get(CLE_ANNULATION_A_REFAIRE)
    if not numero:
        return
    if ETAPE.enregistree(p):
        p.pop(CLE_ANNULATION_A_REFAIRE, None)
        p.pop(CLE_CAUSE_DE_L_ANNULATION_A_REFAIRE, None)
        return
    cause = p.get(CLE_CAUSE_DE_L_ANNULATION_A_REFAIRE)
    if cause == "allergie":  # CMD-2 : l'allergie n'annule plus, elle repose la marque
        r = await tenter_de_retirer_l_accord(source, p, str(numero))
        if r is not None and r.statut != "OK":
            logger.warning(f"[.mark] la marque d'accord retiré n'est plus posable ({r.statut}) : elle n'est plus retentée")
        return
    r = await tenter_l_annulation(source, p, str(numero), seulement_si_retenue=True, **({"cause": cause} if cause else {}))
    if r is not None and r.statut not in ("OK", "DEJA_FAIT"):
        logger.warning(f"[.mark] la ligne à annuler n'est plus annulable ({r.statut}) : elle n'est plus retentée")


def commande_visee_par_l_annulation(p: dict[str, Any]) -> dict[str, Any] | None:
    """La commande que « annulez-la » vise : celle de l'appel (``commande_de_l_appel``), ou celle qu'une allergie a gardée (``ETAPE.reprise_gardee``, audit de Pierre,
    R1). ``None`` sinon."""
    commande = commande_de_l_appel(p)
    return commande if commande is not None else ETAPE.reprise_gardee(p)


async def annuler_commande_enregistree(source: Source, p: dict[str, Any], regles: Reglages, appel_id: str | None = None) -> Resultat:
    """Elle annule la commande de CET appel, déjà enregistrée (lot 8b-1b, E6 ; § 17 l.404) : sa ligne ``retenue`` passe à « annulée » en base au tour même (le filet
    du rattrapage ne peut jamais l'envoyer) ; la caisse n'en a jamais rien reçu, elle n'est ni lue ni informée (A8 tombe : plus de statut de caisse pendant l'appel). Refusée
    avec la raison quand la commande est introuvable ou que la base refuse (la ligne n'est plus ``retenue``). T37 : une base en panne au « oui » ne change rien pour le client ni
    pour le modèle : l'annulation vaut dans le panier (le fait est ``commande_annulee``) ; la retente de chaque tour (T38), sinon la fin de l'appel ou le filet qui relit la fiche
    finale, annule la ligne : elle ne part jamais en caisse (T35)."""
    commande = commande_visee_par_l_annulation(p)
    if commande is None:
        return avec_le_panier(_r("INTROUVABLE", {"raison": "commande_introuvable"}, ""), p)
    if commande.get("remplace"):
        return await _annuler_la_commande_visee(source, p, regles, commande, appel_id)
    # T37 : seul le panier compte pendant l'appel ; une panne garde le numéro à refaire (T38) et l'annulation vaut comme réussie
    r = await tenter_l_annulation(source, p, str(commande["numero"]))
    if r is None:
        r = Resultat("OK", {})
    if r.statut not in ("OK", "DEJA_FAIT"):
        logger.error(f"[.mark] commande {commande.get('numero_court')} : l'annulation est refusée par la base ({r.statut})")
        return avec_le_panier(_r("INTERDIT", {"raison": "annulation_impossible", "numero_court": commande.get("numero_court")}, ""), p)
    await vider_commande(source, p, regles)  # § 17 l.407 : annuler = vider le panier ; ce qui se dit ensuite est une commande à prendre
    ETAPE.transition(p, ETAPE.ANNULEE_APRES_ENREGISTREMENT, numero_court=commande.get("numero_court"), numero=str(commande["numero"]))
    CONV.poser_question(p, None)
    return avec_le_panier(_r("OK", {"commande_annulee": commande.get("numero_court")}, ""), p)


async def garder_la_commande(source: Source, p: dict[str, Any], appel_id: str | None) -> Resultat:
    """10B-c (audit de Pierre, point 12) : « finalement, gardez-la » après le « oui » d'une annulation d'une commande d'un autre appel : la marque de cet appel est retirée en
    base (la fin de l'appel et le filet n'ont plus rien à régler), la demande restée à poser après une panne n'est plus retentée. Le fait rendu est ``annulation_retiree``.
    Sans demande dans cet appel : ``case_sans_objet``. Une panne de base lève (la porte dit l'indisponibilité, jamais « retirée ») ; rien n'est retiré du panier avant.
    Audit de Pierre (R2) : gardée, elle redevient la commande de CET appel (``reprendre_la_commande_visee``) : un ajout dit ensuite la change (une seule commande en
    caisse, jamais une neuve à côté d'elle). Audit de Fable (D3) : ce que cet appel avait déjà changé (la neuve, gardée ``retenue`` au « oui ») est ce qui est rechargé, jamais
    la commande d'avant : « ajoutez une regina », « annulez tout », « oui », « non, gardez-la » garde la regina. Audit de Fable (m3) : une commande qui ne se recharge plus est
    un fait (``commande_rechargee`` faux), le modèle ne dit pas qu'elle peut encore changer."""
    demandee = p.get(ETAPE.CLE_ANNULATION_DEMANDEE)
    if not demandee:
        return avec_le_panier(_r("INTERDIT", {"raison": "case_sans_objet"}, ""), p)
    numero = str(demandee["numero"])
    if p.get(CLE_ANNULATION_DEMANDEE_A_REFAIRE) == numero:
        p.pop(CLE_ANNULATION_DEMANDEE_A_REFAIRE)  # jamais posée (panne au « oui ») : elle n'est plus retentée
    elif not await source.retirer_la_demande_d_annulation(numero, str(appel_id or "")):
        logger.warning("[.mark] « gardez-la » : la marque d'annulation de cet appel n'est plus sur la commande (déjà retirée ou réglée) : rien de plus à retirer")
    p.pop(ETAPE.CLE_ANNULATION_DEMANDEE)
    neuve = demandee.get("neuve")
    par, ou_en_est = demandee.get("trouvee_par"), str(demandee.get("ou_en_est"))  # l'origine de la reprise survit à l'annulation : « gardez-la » recharge comme la recherche
    rechargee = bool(neuve) and await reprendre_la_commande_visee(source, p, str(neuve), ou_en_est, trouvee_par=par, remplace=numero)
    rechargee = rechargee or await reprendre_la_commande_visee(source, p, numero, ou_en_est, trouvee_par=par)
    return avec_le_panier(_r("OK", {"annulation_retiree": True, **({} if rechargee else {"commande_rechargee": False})}, ""), p)


OU_EN_EST_A_REPRENDRE = ("pas_encore_partie", "en_caisse")  # 10B-c (E3) : une commande retrouvée qui se change ou s'annule encore (prête : 10B-d ; finie : jamais)
_REPRISES_DE_LA_COMMANDE = ("mode", "zone", "adresse", "heure_voulue", "client", "paiement", "note", "consigne_livreur", "codes_dits", "remises_du_code")


async def reprendre_la_commande_visee(
    source: Source, p: dict[str, Any], numero: str, ou_en_est: str, *, trouvee_par: str | None = None, remplace: str | None = None,
) -> bool:
    """Tranche 10B-c (E3, C1) : la commande retrouvée d'un autre appel devient la commande de CET appel, dans le panier : ses lignes (numérotées à la suite), son mode, sa zone,
    son adresse, son heure, son client, son règlement, sa note ; l'étape devient « enregistrée » avec ``remplace`` = son numéro. Une donnée, aucun drapeau : tant que
    ``enregistree.numero == enregistree.remplace``, rien n'est changé (aucune neuve écrite). Rien n'est repris quand la commande n'est plus modifiable, ou quand cet appel a
    déjà sa commande (des lignes, une commande enregistrée) : jamais deux commandes mêlées. ``True`` : reprise.
    Audit de Pierre (point 13) : retrouvée par deux données (``trouvee_par``, un autre téléphone), ses données personnelles rechargées sont notées
    (``ETAPE.CLE_DONNEES_GARDEES_AU_CODE``) : elles restent au code, l'état donné au modèle ne les écrit pas. Point 6 : ses codes dits et ses remises (``remises`` de
    l'étape, ``{ref, nom}``) sont repris : la neuve garde la remise du code, et une remise qui tombe au changement est un fait.
    Audit de Fable (D3) : ``remplace`` (le numéro d'une commande d'un autre appel) : ``numero`` est la neuve de cet appel qui la remplace, gardée au « oui » d'une annulation
    et rechargée par « gardez-la » ; elle reste la commande de cet appel, sous son numéro."""
    if ou_en_est not in OU_EN_EST_A_REPRENDRE or p.get("lignes") or p.get("dits_en_attente") or p.get("enregistree"):
        return False
    lue = await source.commande_pour_le_panier(numero)
    if lue is None or not lue["lignes"]:  # introuvable, ou plus aucune ligne à recharger : rien n'est repris (m3 : « gardez-la » le dit)
        return False
    if ETAPE.courante(p) == ETAPE.A_CLORE:
        # R-G F1 tranchée (coordinateur 04/12 02 h 00), famille : « à clore » sur un panier vide (« c'est tout » dit sans article) repart « en cours » avant la reprise (CMD-7)
        ETAPE.transition(p, ETAPE.PANIER_TOUCHE)
    for cle in _REPRISES_DE_LA_COMMANDE:
        p[cle] = copy.deepcopy(lue[cle])
    p["lignes"] = [{**copy.deepcopy(l), "n": 0, "attente": None} for l in lue["lignes"]]
    allergie_reprise, note_reprise = separer_l_allergie(lue["note"])  # la note du panier est le reste : c'est la MÊME valeur qui est gardée au code (point 6 de Pierre : masquer par l'origine, jamais par un texte recalculé)
    if trouvee_par == "deux_donnees":
        p[ETAPE.CLE_DONNEES_GARDEES_AU_CODE] = {"telephone": (lue["client"] or {}).get("telephone"), "voie": P.voie_de_l_adresse(lue["adresse"]),
                                                "consigne_livreur": lue["consigne_livreur"], "note": note_reprise,
                                                "prenom": (lue["client"] or {}).get("prenom"), "moyen": P.moyen_du_paiement({"paiement": lue["paiement"]}),
                                                "commune": (lue["adresse"] or {}).get("commune") if isinstance(lue["adresse"], dict) else None}
    _noter_les_numeros_recharges_comme_dits(p)
    p[CLE_ALLERGIE_DE_LA_REPRISE], p["note"] = allergie_reprise, note_reprise  # points 3 et 8 : l'allergie est une donnée du code, toujours remise en tête ; la note libre est le reste
    P.toucher(p)  # les lignes reçoivent leur numéro à la suite (``prochaine_ligne``), la version avance
    enregistree = {"numero": lue["numero"], "numero_court": lue["numero_court"], "heure_annoncee": lue["heure_annoncee"], "total": lue["total"],
                   "remplace": remplace or lue["numero"], "ou_en_est": ou_en_est, "remises": lue["remises"]}
    ETAPE.transition(p, ETAPE.ENREGISTREE_EN_BASE, faits=enregistree, empreinte=P.empreinte(p), commande=P.commande_recue(p))
    p[ETAPE.CLE_ORIGINE_DE_LA_REPRISE] = {"numero": lue["numero"], "enregistree": copy.deepcopy(enregistree), "empreinte": P.empreinte(p), "commande": P.commande_recue(p)}
    return True


def _noter_les_numeros_recharges_comme_dits(p: dict[str, Any]) -> None:
    """10B-c (second audit de Pierre, point 1) : les numéros rechargés avec la commande n'ont pas été dictés dans cet appel : ils sont notés déjà dits et acceptés (``numero_dit``,
    ``second_numero_dit``, ``numero_dicte_accepte``), jamais relus à une personne qui n'est peut-être pas leur titulaire (ni en question, ni en fait)."""
    client = p.get("client") or {}
    if client.get("telephone"):
        client["numero_dit"] = client["telephone"]
        p["numero_dicte_accepte"] = client["telephone"]
    if (client.get("second_numero") or {}).get("numero"):
        client["second_numero_dit"] = client["second_numero"]["numero"]


async def _annuler_la_commande_visee(source: Source, p: dict[str, Any], regles: Reglages, commande: dict[str, Any], appel_id: str | None) -> Resultat:
    """10B-c (E5, C3) : au « oui », la commande d'un autre appel reprise dans celui-ci est marquée « annulation demandée par cet appel » (jamais dite à la caisse pendant
    l'appel) ; la nouvelle version que cet appel a pu écrire (``numero`` différent de ``remplace``) est annulée comme une ligne de l'appel (T38). Le fait rendu est
    ``annulation_notee`` : une panne ne change rien pour le modèle (T37), la demande est retentée en silence. Le panier est vidé ; aucune ligne de la base n'est gardée
    pour être rouverte (une commande dite ensuite est une commande neuve, jamais celle de l'autre appel) ; le numéro demandé est gardé (``ETAPE.CLE_ANNULATION_DEMANDEE``)
    pour « finalement, gardez-la ».
    Audit de Pierre (point 12) : la base REFUSE la marque (commande remise entre la recherche et le « oui ») : jamais « annulation notée » ; le refus
    ``annulation_impossible`` est rendu, le panier et la nouvelle version restent tels quels ; refusée parce qu'un autre appel l'a déjà demandée (R3) : ``DEJA_FAIT`` et
    le fait ``annulation_deja_demandee``."""
    remplace = str(commande["remplace"])
    if await tenter_la_demande_d_annulation(source, p, remplace, str(appel_id or "")) is False:
        if p.get(CLE_ANNULATION_DEMANDEE_A_REFAIRE) == remplace:
            p.pop(CLE_ANNULATION_DEMANDEE_A_REFAIRE)  # le client entend le refus : rien ne reste à poser ni à alerter
        if await _deja_demandee_ailleurs(source, remplace, str(appel_id or "")):
            # R3 : un autre appel a déjà dit « oui » à l'annulation de cette commande : un fait, jamais « impossible » ; le panier reste tel quel
            return avec_le_panier(_r("DEJA_FAIT", {"annulation_deja_demandee": True, "numero_court": commande.get("numero_court")}, ""), p)
        logger.warning(f"[.mark] commande {commande.get('numero_court')} : la demande d'annulation est refusée par la base (déjà remise, annulée ou demandée par un autre appel)")
        return avec_le_panier(_r("INTERDIT", {"raison": "annulation_impossible", "numero_court": commande.get("numero_court")}, ""), p)
    neuve = str(commande["numero"]) if str(commande["numero"]) != remplace else None
    par = "deux_donnees" if p.get(ETAPE.CLE_DONNEES_GARDEES_AU_CODE) else None  # lu AVANT l'oubli de la personne : « gardez-la » le rejoue
    allergie_du_titulaire = None if par else p.get(CLE_ALLERGIE_DE_LA_REPRISE)  # C1-a (point 3 de Pierre) : retrouvée par SON numéro, c'est la même personne
    await vider_commande(source, p, regles)
    _oublier_la_personne_retrouvee(p)
    ETAPE.transition(p, ETAPE.ANNULEE_APRES_ENREGISTREMENT, numero_court=commande.get("numero_court"), numero=None,
                     demandee={"numero": remplace, "ou_en_est": commande.get("ou_en_est"), **({"neuve": neuve} if neuve else {}), **({"trouvee_par": par} if par else {})})
    if allergie_du_titulaire:
        p[CLE_ALLERGIE_DE_LA_REPRISE] = allergie_du_titulaire  # son allergie suit la neuve sans être redemandée ; retrouvée par deux données (un autre numéro), tout est oublié
    CONV.poser_question(p, None)
    return avec_le_panier(_r("OK", {"annulation_notee": True, "commande_annulee": commande.get("numero_court")}, ""), p)


def _oublier_la_personne_retrouvee(p: dict[str, Any]) -> None:
    """Second audit de Pierre (point 10) : une commande retrouvée par deux données (un autre téléphone) puis annulée : la personne qui parle n'est pas son client ; la commande
    dite ensuite est une commande neuve, sans son téléphone, son adresse, sa note ni son règlement (le numéro est redemandé). « Gardez-la » les recharge avec la commande."""
    if not p.pop(ETAPE.CLE_DONNEES_GARDEES_AU_CODE, None):
        return
    for cle in ("adresse", "zone", "commune_hors_zone", "note", "consigne_livreur", "paiement"):
        p[cle] = None
    p["client"], p["reglement_voulu"] = {}, {}
    p.pop("numero_dicte_accepte", None)


def _manque_pour_remplacer(source: Source, p: dict[str, Any]) -> str | None:
    """Ce qui manque au panier changé pour être enregistré à la place de l'autre (les manques que ``enregistrer_commande`` refuserait) : ``articles`` ou ``adresse``, ou ``None``."""
    if not P.lignes_pretes(p) and not P.a_completer(p):
        return "articles"
    if p.get("mode") in ("livraison",) and (not p.get("adresse") or not p.get("zone")):
        return "adresse"
    return None


def manque_pour_remplacer(source: Source, p: dict[str, Any]) -> str | None:
    """7c : le même constat, lu par la porte avant d'attendre la taille d'une ligne (Pierre A2 : tout ou rien, le manque d'abord)."""
    return _manque_pour_remplacer(source, p)


async def changer_commande_enregistree(source: Source, p: dict[str, Any], regles: Reglages, appelant: Appelant, avant: dict[str, Any]) -> Resultat:
    """La commande de CET appel, déjà enregistrée, vient d'être changée dans le panier (« finalement deux tiramisus », « mettez-la en mega ») : lot 8b-1b (E4 ; § 17 l.404),
    sa ligne ``retenue`` est RÉÉCRITE en base, à sa place (même numéro) ; rien ne part ni ne s'annule en caisse pendant l'appel, la fin de l'appel enverra la dernière version.
    ``avant`` : le panier d'avant la fiche. Quand il manque quelque chose, que le nouveau panier ne se chiffre pas, que le règlement ne tient plus ou que la base refuse la
    nouvelle version (tout ou rien, Pierre A2), rien n'est changé et la raison est rendue : le panier redevient celui d'avant, ou la commande enregistrée quand la fiche
    refusée complétait une ligne en attente (T16, option C ; ``lignes_en_attente_retirees``)."""
    commande = commande_de_l_appel(avant) or {}
    reprendre_le_mode_en_attente(p, mode_d_avant=avant.get("mode"), adresse_d_avant=avant.get("adresse"), numero=commande.get("numero"))
    if _revenu_a_l_origine(p, commande):
        return await _revenir_a_la_commande_d_origine(source, p, commande)

    def remettre(r: Resultat, version_d_avant_dite: bool = True) -> Resultat:
        retirees = P.revenir_apres_un_refus(p, avant)  # T16, option C
        if retirees:
            r = Resultat(r.statut, {**(r.faits or {}), "lignes_en_attente_retirees": retirees}, r.suggestion, r.manque)
        # CMD-11 : la version accordée reste, le modèle le sait. Reprise 3 (faible du troisième audit) : une question « c'est bon ? » attend (``CLE_VERSION_A_RELIRE``) : ce qui
        # reste en base est la version à confirmer, pas la version accordée : le fait serait faux, il n'est pas dit (la question attend toujours)
        if version_d_avant_dite and not isinstance(p.get(contrat.CLE_VERSION_A_RELIRE), dict):
            r = Resultat(r.statut, {**(r.faits or {}), CLE_VERSION_D_AVANT_RESTE: True}, r.suggestion, r.manque)
        return avec_le_panier(r, p)

    manque = _manque_pour_remplacer(source, p)
    if manque is not None:
        # Clôture, lot B4 (M2) : ce qui manque à la nouvelle version (passer en livraison sans adresse, retirer la seule ligne) se constate avant toute écriture
        faits = {"raison": "changement_incomplet", "manque": manque, "numero_court": commande.get("numero_court")}
        voulu = p.get("mode")
        # CMD-11 (second audit, P8, une seule consigne) : tout retirer, c'est l'annuler (DC4) : la question de l'annulation, avec son montant, est le seul fait dit ; « la version
        # d'avant reste, sans prix » la contredirait
        r = remettre(_r("INCOMPLETE", faits, "", manque), version_d_avant_dite=manque != "articles")
        if manque == "adresse":
            garder_le_mode_voulu(p, voulu=voulu, mode_d_avant=avant.get("mode"), numero=commande.get("numero"))  # la fiche suivante qui donne l'adresse sans redire le mode le reprend
        return r  # C7 B5 : le modèle dit ce qui manque (les articles : c'est une annulation ; l'adresse) d'après le manque
    if P.a_completer(p):
        return avec_le_panier(await etat_apres_ajout(source, p, regles, {}), p)  # la ligne changée attend encore sa réponse : rien n'est réécrit
    chiffre = await chiffrer_le_panier(source, p, regles)
    if chiffre.statut != "OK":
        return remettre(chiffre)
    voulu = p.get("reglement_voulu") or {}  # D1-12 : le moyen ou le billet redit après le « oui » entre dans le règlement de la nouvelle version
    paiement, refus = await regler(source, p, chiffre.faits["total"], moyen=voulu.get("moyen_de_paiement"), rendu_sur=voulu.get("rendu_sur"),
                                   part=voulu.get("part"), moyen_reste=voulu.get("moyen_reste"))
    if refus is not None:
        return remettre(refus)
    visee = {k: commande[k] for k in ("remplace", "ou_en_est") if commande.get(k)}  # 10B-c : la commande d'un autre appel que celle-ci remplace
    r = await _ecrire_la_nouvelle_version(source, p, regles, appelant, chiffre, paiement, commande, visee)
    if r.statut != "ENREGISTREE":
        logger.error(f"[.mark] commande {commande.get('numero_court')} : la nouvelle version n'est pas écrite ({r.statut}), la commande d'avant est gardée")
        # la commande d'avant reste celle de l'appel, telle quelle (étape, empreinte et accord d'avant, sans nouvelle relecture) ; le modèle reçoit le fait et le dit
        return remettre(Resultat(r.statut, {**(r.faits or {}), "raison": "changement_refuse", "commande_d_avant_gardee": True, "numero_court": commande.get("numero_court")},
                                 r.suggestion, r.manque))
    return Resultat(r.statut, _faits_de_la_nouvelle_version(p, avant, r, chiffre, commande, visee), r.suggestion, r.manque)


def _revenu_a_l_origine(p: dict[str, Any], commande: dict[str, Any]) -> bool:
    """10B-c (second audit de Pierre, point 12 ; contrat, cas 9) : cet appel a écrit une neuve qui remplace la commande d'un autre appel, et le panier est redevenu en tout
    point celui de cette commande (« rajoutez une regina… non, finalement pas de regina »)."""
    origine = p.get(ETAPE.CLE_ORIGINE_DE_LA_REPRISE)
    return bool(origine) and ETAPE.ecrite_par_cet_appel(commande) and origine["numero"] == commande.get("remplace") and P.revenu_a_l_origine(p, origine)


async def _revenir_a_la_commande_d_origine(source: Source, p: dict[str, Any], commande: dict[str, Any]) -> Resultat:
    """La neuve écrite pour rien est annulée comme une ligne de l'appel (T38 : une panne est retentée) ; la commande de l'autre appel redevient la commande de cet appel, telle
    qu'elle a été reprise (son total, son heure, ses remises : rien n'est rechiffré), et rien ne part ni ne s'annule en caisse. Le fait rendu est ``changement_annule``."""
    origine = p[ETAPE.CLE_ORIGINE_DE_LA_REPRISE]
    await tenter_l_annulation(source, p, str(commande["numero"]), cause="changement_non_fait")  # CMD-16
    ETAPE.transition(p, ETAPE.ENREGISTREE_EN_BASE, faits=copy.deepcopy(origine["enregistree"]), empreinte=origine["empreinte"], commande=copy.deepcopy(origine["commande"]))
    # CMD-11 reprise 3 (famille du moyen 2) : le numéro est celui de la commande d'origine, qui revient ; autre que celui de la neuve (le mode d'avant, son préfixe), le code le dit
    revenu = (commande_de_l_appel(p) or {}).get("numero_court") or commande.get("numero_court")
    faits = {"changement_annule": True, "numero_court": revenu}
    if revenu and commande.get("numero_court") and revenu != commande.get("numero_court"):
        faits[CLE_NUMERO_REFUSE] = commande.get("numero_court")
    return avec_le_panier(_r("OK", faits, ""), p)


def _faits_de_la_nouvelle_version(
    p: dict[str, Any], avant: dict[str, Any], r: Resultat, chiffre: Resultat, commande: dict[str, Any], visee: dict[str, Any],
) -> dict[str, Any]:
    """Les faits de la nouvelle version écrite : ceux de l'écriture, le numéro court remplacé, la remise qui tombe (point 6), ce qui est noté de la commande d'un autre appel,
    la nouvelle adresse."""
    faits = {**r.faits, "remplace": commande.get("numero_court")}
    faits.pop("ou_en_est", None)
    tombees = remises_tombees(commande.get("remises"), chiffre)
    if tombees:
        faits["remise_ne_s_applique_plus"] = tombees  # audit de Pierre (point 6) : le modèle sait qu'elle tombe et le dit avec ses mots
    if visee:
        faits.update(_ce_qui_est_note(avant, p, visee["ou_en_est"]))
    if p.get("adresse") and p.get("adresse") != avant.get("adresse"):
        faits["adresse"] = P.voie_de_l_adresse(p["adresse"])  # E-2 : le modèle dit la nouvelle adresse (exigée de sa phrase)
    if commande.get("quand_dit") and faits.get("quand_dit") != commande["quand_dit"]:
        # Q-N13 (coordinateur 05/12 07 h 20) : l'heure que le changement remplace est un fait : « de dix-neuf heures à dix-neuf heures trente » ne contredit pas l'heure exigée
        faits[DU.CLE_AVANT_LE_CHANGEMENT] = {"quand_dit": commande["quand_dit"]}
    return faits


async def _ecrire_la_nouvelle_version(source: Source, p: dict[str, Any], regles: Reglages, appelant: Appelant, chiffre: Resultat, paiement: dict[str, Any],
                                      commande: dict[str, Any], visee: dict[str, Any]) -> Resultat:
    """La nouvelle version de la commande de cet appel, écrite en base. 10B-c (E4, C1) : le premier changement de la commande retrouvée (``numero == remplace``) écrit une
    NOUVELLE commande de cet appel, qui la remplace ; l'ancienne n'est touchée qu'à l'envoi. Sinon la ligne de cet appel est réécrite à sa place."""
    if visee.get("remplace") and commande.get("numero") == visee["remplace"]:
        return await enregistrer(source, p, regles, appelant, chiffre, paiement, remplace=str(visee["remplace"]), garder=visee)
    return await reecrire(source, p, regles, appelant, chiffre, paiement, str(commande.get("numero")), garder=visee or None)


def _noms_des_choix(choix: list[dict[str, Any]] | None) -> list[str]:
    return [n for c in choix or [] for n in (str(c.get("nom") or c.get("option_code")), *_noms_des_choix(c.get("choix")))]


def _version_de_la_ligne(l: dict[str, Any]) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
    """Une ligne comparée à une autre : son code, ses choix (par leur nom, sous-choix compris) et ses retraits."""
    return l["code"], tuple(_noms_des_choix(l.get("choix"))), tuple(sorted(l.get("retires") or []))


def _faits_de_la_version(version: tuple[str, tuple[str, ...], tuple[str, ...]]) -> dict[str, list[str]]:
    return {"choix": list(version[1]), "retires": list(version[2])}


def _changements_des_lignes(avant: dict[str, Any], apres: dict[str, Any]) -> list[dict[str, Any]]:
    """10B-c (E4 ; audit B3) : ce qui change, en pièces, par code, choix et retraits : ``{nom, quantite}`` (négative : un retrait ; ``choix`` et ``retires`` quand la
    ligne en porte), ou ``{nom, pieces, avant, apres}`` quand seuls les choix ou les retraits d'une ligne changent (un ingrédient retiré)."""
    comptes: dict[tuple[str, tuple[str, ...], tuple[str, ...]], int] = {}
    noms: dict[str, str] = {}
    for signe, panier in ((-1, avant), (1, apres)):
        for l in P.lignes_pretes(panier):
            version = _version_de_la_ligne(l)
            comptes[version] = comptes.get(version, 0) + signe * P.pieces(l)
            noms.setdefault(l["code"], l["nom"])
    changees = {version: n for version, n in comptes.items() if n}
    sortie: list[dict[str, Any]] = []
    for code in dict.fromkeys(v[0] for v in changees):
        moins = [(v, n) for v, n in changees.items() if v[0] == code and n < 0]
        plus = [(v, n) for v, n in changees.items() if v[0] == code and n > 0]
        if len(moins) == len(plus) == 1 and moins[0][1] == -plus[0][1]:
            sortie.append({"nom": noms[code], "pieces": plus[0][1], "avant": _faits_de_la_version(moins[0][0]), "apres": _faits_de_la_version(plus[0][0])})
        else:
            sortie += [{"nom": noms[code], "quantite": n, **{k: v for k, v in _faits_de_la_version(version).items() if v}} for version, n in [*moins, *plus]]
    return sortie


def _ce_qui_est_note(avant: dict[str, Any], p: dict[str, Any], ou_en_est: str) -> dict[str, Any]:
    """10B-c (E4) : les faits d'un changement d'une commande d'un autre appel : il est noté (``changement_note``), ce qui change, calculé par le code
    (``_changements_des_lignes`` : quantités, choix et retraits), et si la cuisine peut encore le prendre sans risque (``garantie`` : ``oui`` tant que la commande n'est
    pas partie, sinon ``non``). Aucune relecture complète (T36)."""
    return {"changement_note": True, "ce_qui_change": _changements_des_lignes(avant, p), "garantie": "oui" if ou_en_est == "pas_encore_partie" else "non"}
