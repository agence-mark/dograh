"""[.mark] Lot 8b-1a (E3 ; décision d'Evan du 24/11, plan § 17) : la commande de l'appel part en caisse UNE fois, à la fin de l'appel.

Au « oui » de la relecture, l'agent a écrit la commande ``retenue`` (``enregistrer_commande``). Le crochet ``fin_de_l_appel`` de la restauration (voix : le ``finally`` ;
clavier : la fin de la partie ou le tour qui la finit) appelle ``envoyer_la_commande_de_l_appel`` :

- ce que l'appel a écrit se lit dans la base de SON organisation : les lignes ``retenue`` dont ``appel_id`` est cet appel ; aucune (un agent sans commande, une commande
  jamais accordée) : rien ne part. Jamais l'interrupteur du module (la fin est jouée pour tous les modules, audit 8a) ;
- la ligne dont le panier de la fiche finale est à l'étape « enregistrée » sous ce numéro est accordée : ``retenue → nouvelle``, puis ``commande.creee``, le SMS de
  confirmation et l'envoi (``envoyer_la_commande``, le geste unique) ; toute autre ligne ``retenue`` de l'appel : ``retenue → annulee`` (sans caisse) ;
- rejouée (deux fins, fiche ``None`` d'un montage tombé) : sans effet double, ``changer_statut`` ne laisse passer qu'un geste et une fiche illisible ne fait rien ;
- 10B-c : une neuve qui remplace une commande d'un autre appel ne part que si l'ancienne n'est ni prête ni finie (``_remplacement_permis``) ; les annulations que l'appel a
  demandées sont réglées par ``regler_les_annulations_demandees``, la même fonction que le filet du rattrapage.

Sa propre connexion : la mémoire de l'appel peut être fermée ou balayée. ⛔ Ne lève jamais (R1) : un échec est au journal, la ligne reste ``retenue``.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from api.db.bases_clients import connexion as base_client
from api.db.bases_clients import restauration
from api.db.bases_clients import restauration_liaison as liaison_db
from api.db.bases_clients.restauration_commande import accorder_la_retenue, commande_complete, remplacee_est_annulee
from api.db.bases_clients.restauration_commun import PANNES_DE_BASE, fuseau_de
from api.services.actions_communes.euros import en_euros
from api.services.base_client import rattachement
from api.services.commande import etape as ETAPE
from api.services.commande import panier as P
from api.services.commande.moteur.changement import CLE_ANNULATION_A_REFAIRE, CLE_ANNULATION_DEMANDEE_A_REFAIRE, CLE_CAUSE_DE_L_ANNULATION_A_REFAIRE
from api.services.commande.moteur.socle import CLE_NOTES_DU_GREFFIER, allergie_de_la_commande
from api.services.commande.note import deja_dit, elements_nouveaux, note_avec_l_allergie, reunir_les_allergies, separer_l_allergie
from api.services.restauration.appel_et_memoire import flux
from api.services.restauration.caisse.qui_prevenir import (
    ALERTER_PUIS_ANNULER, ANNULER_SANS_ALERTE, RAISON_HEURE_A_CONFIRMER, RetenueLue, Sort, heure_a_confirmer, la_retenue_part, le_restaurant_l_a_recue, ligne_de_l_alerte_unique,
    sort_d_une_retenue_qui_ne_part_pas,
)
from api.services.restauration.caisse.envoi_caisse import (
    DELAI_DU_SECOURS,
    LIGNE_DU_PORTAIL_EN_ECHEC,
    PARTI,
    PERDU,
    RAISON_ACCORD_RETIRE,
    Secours,
    alerter,
    alerter_l_allergie_non_transmise,
    allergie_de_l_alerte,
    annuler_en_caisse,
    au_portail,
    une_autre_version_tient,
    envoyer_la_commande,
    identite_de_la_commande,
    ligne_d_allergie,
    marquer_puis_alerter,
    ou_en_est_chez_la_caisse,
    portee_du_secours,
    sans_lever,
    secours_par_defaut,
)
from api.services.restauration.caisse.prises.prise import ContexteDePrise, Prise, prise_de_l_etablissement
from api.services.restauration.envois_et_sms import envois
from api.services.restauration.envois_et_sms.une_fois import oublier_une_fois, une_seule_fois

logger = logging.getLogger(__name__)  # le journal standard (repris par celui de l'application) : l'échec y est écrit avec sa pile
# 10B-c (X15) : les raisons d'alerte quand la caisse a déjà fini (ou presque) la commande qu'un appel change ou annule ; le texte par raison s'écrit en 10B-d
RAISON_PRETE_CHANGEE = "prete_changee"
RAISON_PRETE_ANNULEE = "prete_annulee"
# 10B-c (audit de Fable, m2) : un appel a dit « oui » à l'annulation d'une commande qu'un autre appel change avant : le changement part, l'annulation ne disparaît pas sans trace
RAISON_ANNULEE_ET_CHANGEE = "annulee_et_changee"
RAISON_CHANGEE_PAR_UN_AUTRE = "changee_par_un_autre_appel"  # reprise 5 (G2) ; le texte par raison s'écrit en 10B-d


def numero_accorde(fiche: dict | None) -> str | None:
    """Le numéro de la commande que l'appel finit accordée (étape « enregistrée ») ; ``None`` : rien d'accordé, ou pas de commande dans la fiche."""
    if not isinstance(fiche, dict) or not isinstance(fiche.get(P.CLE), dict):
        return None
    p = P.du_dossier(fiche)
    numero = (p.get("enregistree") or {}).get("numero")
    return str(numero) if numero and ETAPE.courante(p) == ETAPE.ENREGISTREE else None


def allergie_dite(fiche: dict | None) -> str:
    """10B-d (A1) : l'allergie dite dans cet appel, à la fin : la porte unique de l'alerte d'une commande prête. Celle que le lecteur de la commande rend (``allergie_de_la_commande`` :
    ce que le greffier a recopié dans le panier à un appel de la porte) ET celle qu'il a écrite depuis dans la fiche de l'appel (``fiche["allergie"]``), réunies : une allergie dite
    après le dernier appel de la porte n'est jamais perdue. Vide : aucune."""
    if not isinstance(fiche, dict):
        return ""
    du_panier = allergie_de_la_commande(P.du_dossier(fiche)) if isinstance(fiche.get(P.CLE), dict) else None
    de_la_fiche = fiche.get("allergie")
    return reunir_les_allergies(du_panier, de_la_fiche if isinstance(de_la_fiche, str) else None) or ""


def allergie_non_transmise(fiche: dict | None) -> tuple[str, str] | None:
    """Second audit de Pierre (point 2) : ``(le numéro de la commande d'un autre appel, l'allergie dite)`` quand l'appel finit sur une commande reprise (gardée telle quelle, ou dont une
    allergie a retiré l'accord) sans l'avoir réécrite ni annulée, avec une allergie nouvelle que la cuisine ne connaît pas. ``None`` sinon."""
    if not isinstance(fiche, dict) or not isinstance(fiche.get(P.CLE), dict):
        return None
    p = P.du_dossier(fiche)
    enregistree = p.get("enregistree") if ETAPE.enregistree(p) else None
    if ETAPE.ecrite_par_cet_appel(enregistree) or p.get("annulee") or p.get(ETAPE.CLE_ANNULATION_DEMANDEE):
        return None  # la commande de cet appel porte son allergie, ou l'annulation est réglée à part
    reprise = enregistree or p.get(ETAPE.CLE_DE_LA_REPRISE)
    dite = str((p.get(CLE_NOTES_DU_GREFFIER) or {}).get("allergie") or "").strip()
    if not reprise or not reprise.get("remplace") or not dite or reunir_les_allergies(dite, p.get(ETAPE.CLE_ALLERGIE_DE_LA_REPRISE)) == p.get(ETAPE.CLE_ALLERGIE_DE_LA_REPRISE):
        return None
    return str(reprise["remplace"]), dite


async def alerter_l_allergie_de_l_appel(c: Any, organization_id: int | None, appel_id: str, numero: str, allergie: str, secours: Secours = secours_par_defaut) -> None:
    """Second audit de Pierre (point 2) ; DS-3 (INV-11) : le restaurant est alerté UNE fois par appel, par commande et par allergie, que la fin de l'appel ou le filet la joue. Une allergie
    est nouvelle selon ``deja_dit`` (``elements_nouveaux``) face à ce que l'appel a déjà signalé ; l'alerte dit la nouvelle et rappelle les autres : « sésame (déjà signalé : noix) ».
    La même allergie rejouée n'alerte pas deux fois. R2 : si aucun canal n'est parti (la panne est avalée plus bas), la marque de CETTE allergie est défaite : la fin rejouée alerte."""
    for etablissement_id in await liaison_db.ids_des_sites(c):
        if await liaison_db.etat_de_la_commande(c, etablissement_id, numero) is not None:
            connues = await liaison_db.allergies_deja_alertees(c, etablissement_id, numero, appel_id) if appel_id else []
            if None in connues:
                return  # une marque d'avant la 067 : l'allergie qu'elle a dite n'est pas écrite ; l'appel est tenu pour alerté (jamais une alerte en double à la bascule)
            dites = [a for a in connues if a]
            nouvelle = elements_nouveaux(allergie, *dites)
            if not nouvelle:
                return
            detail = f"{nouvelle} (déjà signalé : {', '.join(dites)})" if dites else nouvelle
            parti = await marquer_puis_alerter(  # D1-18 : la porte unique ; rien de parti = la marque est défaite, la fin rejouée alerte
                c, lambda: liaison_db.marquer_l_allergie_alertee(c, etablissement_id, numero, appel_id, nouvelle),
                lambda: alerter_l_allergie_non_transmise(c, organization_id, etablissement_id, numero, secours, detail, appel_id=appel_id or None, allergie_de_la_marque=nouvelle), defaire=lambda: liaison_db.defaire_l_allergie_alertee(c, etablissement_id, numero, appel_id, nouvelle), confirmer=lambda: liaison_db.confirmer_l_allergie_alertee(c, etablissement_id, numero, appel_id, nouvelle), quoi=f"Call {appel_id}: the allergy alert of order {numero}")
            if parti == PARTI:
                await _confirmer_les_marques_dites(c, etablissement_id, numero, appel_id, nouvelle)
            return


async def _confirmer_les_marques_dites(c: Any, etablissement_id: int, numero: str, appel_id: str, dite: str) -> None:
    """F29 (faibles du lot 3, R2) : une marque d'allergie de cet appel jamais confirmée (le processus s'est arrêté entre la marque et l'envoi) dont l'allergie entière vient d'être dite
    par une alerte plus large (``deja_dit``) : elle est confirmée, son allergie est arrivée ; aucune autre ne la reprendra (``elements_nouveaux`` la tient pour dite)."""
    if not appel_id:
        return
    for en_attente in await liaison_db.allergies_en_attente(c, etablissement_id, numero, appel_id):
        if en_attente and en_attente != dite and deja_dit(en_attente, dite):
            await liaison_db.confirmer_l_allergie_alertee(c, etablissement_id, numero, appel_id, en_attente)


async def dire_ce_qui_n_est_pas_parti(c: Any, organization_id: int | None, etablissement_id: int, numero: str, fiche: dict | None) -> None:
    """C1-b (points 2, 4 et 14 de Pierre, piège 37) : LA porte « à la fin, ce qui a été dit au client et n'est pas parti » : la fin de l'appel et le filet la jouent avant d'envoyer une commande
    ``retenue``. L'allergie dite dans cet appel (``allergie_dite``, panier et fiche) que la note de la ligne n'a pas est AJOUTÉE à la note ; si la note ne peut être écrite (elle a bougé, la
    ligne est partie), le restaurant est alerté une fois (``alerter_l_allergie_de_l_appel``). Sans fiche (le filet qui n'a pas pu la lire) ou sans allergie dite : rien."""
    dite = allergie_dite(fiche)
    if not dite or (lue := await liaison_db.note_de_la_retenue(c, etablissement_id, numero)) is None:
        return
    note, appel_id = lue
    deja, _ = separer_l_allergie(note)
    if deja_dit(dite, deja):
        return
    if not await liaison_db.completer_la_note_de_la_retenue(c, etablissement_id, numero, note, note_avec_l_allergie(note, reunir_les_allergies(dite, deja) or dite)):
        await alerter_l_allergie_de_l_appel(c, organization_id, appel_id or "", numero, dite)


CAUSES_SANS_ALERTE = ("client", "remplacee", "changement_non_fait")  # P3 : une ligne annulée pour ces causes n'a jamais été reçue, personne n'est dérangé


async def alerter_l_accord_retire(c: Any, organization_id: int | None, fiche: dict | None, secours: Secours = secours_par_defaut) -> None:
    """C1-b (point 14 de Pierre, piège 37) : la ligne que cet appel avait écrite au « oui » et qu'une allergie dite ensuite a retirée (``CLE_DE_LA_LIGNE_ANNULEE``) ; l'appel finit sans la
    rouvrir ni la réécrire, le client croit sa commande prise : le restaurant est alerté UNE fois (``RAISON_ACCORD_RETIRE``, marque et alerte dans UNE transaction, la fin de l'appel et le
    filet jouent la même règle). Le retrait reste : la ligne est déjà annulée. Une annulation demandée par le client, une commande accordée ou jamais écrite : rien."""
    if not isinstance(fiche, dict) or not isinstance(fiche.get(P.CLE), dict):
        return
    p = P.du_dossier(fiche)
    numero = p.get(ETAPE.CLE_DE_LA_LIGNE_ANNULEE)
    if not numero or p.get("annulee") or numero_accorde(fiche):
        return
    for etablissement_id in await liaison_db.ids_des_sites(c):
        etat = await liaison_db.etat_de_la_commande(c, etablissement_id, str(numero))
        if etat is None:
            continue
        # clôture lot 1 (CMD-1) : la clé de la fiche (``CLE_DE_LA_LIGNE_ANNULEE``) dit « allergie » ET « annulation par le client » ; la cause écrite en base les sépare :
        # le client qui a annulé (puis recommandé sans « oui ») ne déclenche jamais « accord retiré » (P3)
        if etat["statut"] == "annulee" and etat.get("cause_annulation") not in CAUSES_SANS_ALERTE:
            await marquer_puis_alerter(
                c, lambda: liaison_db.marquer_l_alerte_d_une_commande_partie(c, etablissement_id, str(numero), RAISON_ACCORD_RETIRE),
                lambda: alerter(c, organization_id, etablissement_id, str(numero), secours, RAISON_ACCORD_RETIRE, allergie=allergie_dite(fiche)),  # DS-2 (INV-12)
                defaire=lambda: liaison_db.defaire_l_alerte_de_la_commande(c, etablissement_id, str(numero), RAISON_ACCORD_RETIRE), confirmer=lambda: liaison_db.confirmer_l_alerte_de_la_commande(c, etablissement_id, str(numero), RAISON_ACCORD_RETIRE), quoi=f"Order {numero}: the withdrawn-agreement alert")
        return


async def envoyer_la_commande_de_l_appel(organization_id: int | None, run_id: Any, fiche: dict | None) -> None:
    """Voir le module. Une fiche sans commande (``None``, ou sans panier) : la base n'est pas ouverte."""
    if not isinstance(fiche, dict) or not isinstance(fiche.get(P.CLE), dict):
        return
    if not run_id or not organization_id:
        logger.error(f"[.mark] Call {run_id} ended without its organization or id: its retained order is not sent")
        await _prevenir_mark_d_une_commande_restee(run_id, fiche, "sans organisation" if not organization_id else "sans identifiant")
        return
    try:
        nom_base = await rattachement.nom_de_la_base(organization_id)
        if not nom_base:
            logger.error(f"[.mark] Call {run_id} ended: its organization has no attached database, its retained order is not sent")
            await _prevenir_mark_d_une_commande_restee(run_id, fiche, "sans base rattachée")
            return
        c = await base_client.connecter(nom_base)
    except Exception:  # R1 : la fin de l'appel ne casse jamais ; la ligne reste « retenue »
        logger.exception(f"[.mark] Call {run_id}: no connection to send its order")
        return
    try:
        await envoyer_les_commandes_retenues(c, organization_id, nom_base, str(run_id), fiche)
    except Exception:  # R1 : au journal, avec sa pile ; la ligne restée « retenue » est visible en base
        logger.exception(f"[.mark] Call {run_id}: sending its order at the end failed")
    finally:
        await c.close()


async def _prevenir_mark_d_une_commande_restee(run_id: Any, fiche: dict, pourquoi: str) -> None:
    """F38 (faibles du lot 3 ; décision du coordinateur du 03/12 13 h 07, A-3 suite) : une vraie fin d'appel sans organisation (ou sans identifiant, ou sans base rattachée) alors
    que l'appel a écrit une commande : elle ne part pas et le restaurant ne peut pas le savoir ; c'est une panne de notre code : .mark seul, UNE fois (clé ``fin:`` de l'appel, sinon
    du numéro écrit). Rien d'écrit dans l'appel : rien n'est perdu, personne n'est dérangé. Ne lève jamais (R1) ; rien de parti : la clé est rendue, la fin rejouée prévient."""
    from api.services.apres_appel import notification

    numero = str((P.du_dossier(fiche).get("enregistree") or {}).get("numero") or "")
    if not numero:
        return
    cle = f"fin:-:{run_id or 'sans-id:' + numero}:commande_restee"
    try:
        if not await une_seule_fois(cle):
            return
    except Exception as erreur:  # noqa: BLE001 -- la clé tombée ne tait jamais l'alerte : elle part, au pire deux fois (R1)
        logger.error(f"[.mark] Call {run_id}: the once-only key is unavailable, .mark is told anyway: {type(erreur).__name__}")
    sujet = f"Fin d'appel {pourquoi} : une commande n'est pas partie en caisse / call ended, an order was not sent"
    texte = (f"Un appel ({run_id or 'sans identifiant'}) a fini {pourquoi} : la commande qu'il a écrite (numéro {numero[:8]}) n'est pas partie en caisse. C'est une erreur de .mark.\n"
             f"A call ({run_id or 'no id'}) ended ({pourquoi}): the order it wrote (number {numero[:8]}) was not sent to the till. This is a .mark error.\n")
    if not await sans_lever(notification.notifier(None, sujet, texte, portee="mark"), f"Call {run_id}: telling .mark about an order left behind"):
        try:
            await oublier_une_fois(cle)
        except Exception:  # noqa: BLE001
            logger.error(f"[.mark] Call {run_id}: the once-only key could not be given back")


async def envoyer_les_commandes_retenues(c: Any, organization_id: int | None, nom_base: str, appel_id: str, fiche: dict) -> None:
    """Sur la connexion donnée : chaque ligne ``retenue`` de l'appel ``appel_id`` part (celle que la fiche finit accordée) ou est annulée ; puis les annulations que
    l'appel a demandées sur des commandes d'autres appels sont réglées (10B-c, C3), la marque restée à poser dans la fiche finale (panne au « oui ») d'abord. Sans
    organisation (un essai) : ni portail ni SMS, comme pendant l'appel."""
    lignes = await c.fetch("SELECT numero::text AS numero, site_id FROM mark.resto_commande WHERE appel_id = $1 AND statut = 'retenue'", appel_id)
    accorde = numero_accorde(fiche)
    lignes = sorted(lignes, key=lambda ligne: ligne["numero"] != accorde)  # F1 : l'accordée part d'abord ; les versions d'avant restées « retenues » se lisent après
    for ligne in lignes:  # clôture lot 1 (R-E) : la règle du tri est ``qui_prevenir``, la même que le filet
        if la_retenue_part(RetenueLue(ligne["numero"]), accorde, fiche_lue=True):
            await envoyer_la_commande_retenue(c, organization_id, nom_base, ligne["site_id"], ligne["numero"], fiche=fiche)
        else:
            await ne_pas_envoyer_une_retenue_sans_accord(c, organization_id, ligne["site_id"], ligne["numero"], secours_par_defaut, annulation_confirmee=annulation_confirmee(fiche, ligne["numero"]), fiche=fiche, confirmations_dans_la_fiche=True)  # CMD-5 : une seule alerte par appel ; C1-b (point 14) : le client croit sa commande prise, le restaurant est alerté une fois
    await alerter_l_accord_retire(c, organization_id, fiche)
    if (dite := allergie_non_transmise(fiche)) is not None:
        await alerter_l_allergie_de_l_appel(c, organization_id, appel_id, dite[0], dite[1])
    if a_poser := P.du_dossier(fiche).get(CLE_ANNULATION_DEMANDEE_A_REFAIRE):
        await poser_l_annulation_restee(c, organization_id, appel_id, str(a_poser), secours_par_defaut)
    for etablissement_id in await liaison_db.ids_des_sites(c):
        await regler_les_annulations_demandees(c, organization_id, nom_base, etablissement_id, [appel_id])


async def poser_l_annulation_restee(c: Any, organization_id: int | None, appel_id: str, numero: str, secours: Secours) -> int | None:
    """10B-c (audit de Pierre, point 5) : la marque d'une annulation que l'appel a demandée et qu'une panne de base a empêché de poser (``CLE_ANNULATION_DEMANDEE_A_REFAIRE`` de
    la fiche finale), posée par la fin de l'appel ou par le filet (une seule règle). Rend l'établissement où la marque de cet appel est posée (ici ou déjà), ``None`` sinon.
    Refusée parce que la commande est déjà remise (``terminee``) : le client a entendu que c'était noté, le restaurant est alerté UNE fois (``RAISON_PRETE_ANNULEE`` ; la
    marque et l'alerte dans UNE transaction) ; déjà annulée, refusée, en échec, ou demandée par un autre appel (qui la règle) : rien."""
    for etablissement_id in await liaison_db.ids_des_sites(c):
        etat = await liaison_db.etat_de_la_commande(c, etablissement_id, numero)
        if etat is None:
            continue  # pas une commande de cet établissement
        if etat["annulation_demandee_par"] == appel_id or await liaison_db.demander_l_annulation(c, etablissement_id, numero, appel_id):
            return etablissement_id
        if etat["statut"] == "terminee":
            # décision du 03/12 21 h 11 : l'alerte est sur l'appel qui a demandé l'annulation (la marque ne s'est pas posée : cet appel, sauf demande d'un autre appel d'abord)
            demandeur = etat["annulation_demandee_par"] or appel_id
            await marquer_puis_alerter(
                c, lambda: liaison_db.marquer_l_alerte_d_une_commande_partie(c, etablissement_id, numero, RAISON_PRETE_ANNULEE, demandeur),
                lambda: alerter(c, organization_id, etablissement_id, numero, secours, RAISON_PRETE_ANNULEE, appel_id=demandeur),
                defaire=lambda: liaison_db.defaire_l_alerte_de_la_commande(c, etablissement_id, numero, RAISON_PRETE_ANNULEE, demandeur), confirmer=lambda: liaison_db.confirmer_l_alerte_de_la_commande(c, etablissement_id, numero, RAISON_PRETE_ANNULEE, demandeur), quoi=f"Order {numero}: its cancellation, marked too late")
        return None
    return None


def annulation_confirmee(fiche: dict | None, numero: str) -> bool:
    """F-a : le client a annulé cette ligne en confirmant (« Oui ») et la base n'a pas pu le poser : le numéro est gardé dans la fiche (``CLE_ANNULATION_A_REFAIRE``, écrit par
    ``tenter_l_annulation``). Ce n'est pas la marque « accord retiré » (``accord_retire_le``), qui dit seulement que l'accord est retiré."""
    if not (isinstance(fiche, dict) and isinstance(fiche.get(P.CLE), dict)):
        return False
    p = P.du_dossier(fiche)
    # Clôture lot 1 (R-B) : la clé dit aussi la cause ; une annulation pour allergie restée à refaire n'est pas une annulation du client (l'alerte « accord retiré » reste due)
    return str(p.get(CLE_ANNULATION_A_REFAIRE) or "") == str(numero) and p.get(CLE_CAUSE_DE_L_ANNULATION_A_REFAIRE, "client") != "allergie"


async def ne_pas_envoyer_une_retenue_sans_accord(
    connexion, organization_id: int, etablissement_id: int, numero: str, secours: Secours, *, annulation_confirmee: bool = False, fiche: dict | None = None,
    confirmations_dans_la_fiche: bool = False
) -> int:
    """Lot 8b-3 (T35) : l'accord de cette ligne a été retiré (allergie ou annulation dite après le « oui », lue dans la fiche finale ou dans la marque) et son annulation n'a pas abouti : le filet ne l'envoie jamais sans nouveau « oui ». Il
    alerte le restaurant UNE fois (la marque et l'alerte vont dans UNE transaction, comme la limite du filet), puis passe la ligne à « annulée » ; une annulation qui échoue encore
    est journalisée ; la ligne reste ``retenue`` et marquée, alertée, hors de la lecture du filet : elle ne part jamais, le restaurant la voit. Le client n'entend rien de
    neuf. Rend 0 : rien ne part.
    Audit final (F-a) : une ligne dont le client a CONFIRMÉ l'annulation (``annulation_confirmee``, lue dans la fiche) est annulée SANS alerte : le restaurant ne l'a jamais reçue.
    Audit final (F1) : une VERSION D'AVANT (autre ligne du même appel déjà partie, aucune marque « accord retiré ») est annulée SANS alerte : le client a été servi, rien n'est retiré."""
    lue = await _retenue_lue(connexion, etablissement_id, numero, annulation_confirmee)  # clôture lot 1 (R-E, CMD-3, CMD-4) : la règle est ``qui_prevenir`` ; marques lues APRÈS l'envoi de l'accordée (F1)
    sort = sort_d_une_retenue_qui_ne_part_pas(lue)
    if sort.geste == ALERTER_PUIS_ANNULER and await la_ligne_de_l_alerte_accord_retire(connexion, etablissement_id, numero, fiche, confirmations_dans_la_fiche) != numero:
        # lot 3, CMD-5 (R3/R4 du 02/12 14 h 27) : une alerte par appel au plus ; celle-ci n'est pas la ligne choisie, elle est annulée sans alerte
        sort = Sort(numero, ANNULER_SANS_ALERTE, "allergie" if lue.accord_retire else "remplacee")
    if sort.geste == ANNULER_SANS_ALERTE:
        try:
            await _annuler(connexion, etablissement_id, numero, sort.cause)
        except PANNES_DE_BASE:  # R1 : jamais envoyée ; rejouée à la fin suivante ou par le filet
            logger.exception(f"[.mark] Order {numero}: the previous version could not be cancelled")
        return 0
    parti = await marquer_puis_alerter(
        connexion, lambda: liaison_db.marquer_l_alerte_du_filet(connexion, etablissement_id, numero, liaison_db.ALERTE_ACCORD_RETIRE),
        lambda: alerter(connexion, organization_id, etablissement_id, numero, secours, RAISON_ACCORD_RETIRE, allergie=allergie_dite(fiche)),  # DS-2 (INV-12) : sans fiche, la note
        defaire=lambda: liaison_db.defaire_l_alerte_de_la_commande(connexion, etablissement_id, numero, liaison_db.ALERTE_ACCORD_RETIRE), confirmer=lambda: liaison_db.confirmer_l_alerte_de_la_commande(connexion, etablissement_id, numero, liaison_db.ALERTE_ACCORD_RETIRE), quoi=f"Order {numero}: its agreement was withdrawn, the catch-up does not send it")
    if parti == PERDU:
        return 0  # D1-18 : personne n'est prévenu, la marque est défaite : la ligne reste ``retenue`` (jamais envoyée) et le passage suivant alerte AVANT de l'annuler
    try:
        await _annuler(connexion, etablissement_id, numero, sort.cause)
    except PANNES_DE_BASE:  # R1 : jamais envoyée ; la marque et l'alerte la gardent hors d'envoi
        logger.exception(f"[.mark] Order {numero}: the catch-up could not cancel a line whose agreement was withdrawn")
    return 0


async def _retenue_lue(c: Any, etablissement_id: int, numero: str, annulation_confirmee: bool) -> RetenueLue:
    """Une ligne ``retenue`` telle que la base la dit (les marques de la ligne, et si une autre ligne de l'appel est partie)."""
    return RetenueLue(
        numero, annulee_par_le_client=annulation_confirmee or await liaison_db.annulee_par_le_client(c, etablissement_id, numero),
        accord_retire=await _accord_retire_par_une_allergie(c, etablissement_id, numero),
        remplacee=await liaison_db.remplacee_par_une_ligne_partie_de_l_appel(c, etablissement_id, numero))


async def la_ligne_de_l_alerte_accord_retire(c: Any, etablissement_id: int, numero: str, fiche: dict | None, confirmations_dans_la_fiche: bool = False) -> str | None:
    """Lot 3, CMD-5 (R3/R4 du 02/12 14 h 27 ; 03/12 0 h 47) : la ligne de l'appel de ``numero`` qui porte l'UNIQUE alerte « accord retiré » : la ligne de la fiche (celle qu'une
    allergie a retirée, déjà annulée et alertable, ou encore ``retenue`` et sans accord), sinon la plus récente des lignes ``retenue`` de l'appel qui ne partent pas et seraient alertées.
    La fin de l'appel et le filet la lisent de la même façon (``confirmations_dans_la_fiche`` : l'appelant lit les annulations confirmées de la fiche, comme la fin de l'appel ; le filet, non) ; ``None`` : aucune. Rien n'est écrit."""
    appel_id = await c.fetchval("SELECT appel_id FROM mark.resto_commande WHERE site_id = $1 AND numero = $2::uuid", etablissement_id, numero)
    if not appel_id:
        return numero
    fiche_lue = isinstance(fiche, dict) and isinstance(fiche.get(P.CLE), dict)
    p = P.du_dossier(fiche) if fiche_lue else {}
    accordee = numero_accorde(fiche) if fiche_lue else None
    de_la_fiche = str(p.get(ETAPE.CLE_DE_LA_LIGNE_ANNULEE) or "") or None
    de_la_fiche_alertable = None
    if de_la_fiche and not p.get("annulee") and not accordee:
        etat = await liaison_db.etat_de_la_commande(c, etablissement_id, de_la_fiche)
        if etat is not None and etat["statut"] == "annulee" and etat.get("cause_annulation") not in CAUSES_SANS_ALERTE:
            de_la_fiche_alertable = de_la_fiche
    # R2 (03/12) : le choix est STABLE : une ligne de l'appel qui porte déjà une marque « accord retiré » jamais confirmée (panne entre la marque et l'envoi) est reprise en priorité
    marquees = [r["numero"] for r in await c.fetch(
        "SELECT a.numero::text AS numero FROM mark.resto_alerte a JOIN mark.resto_commande k ON k.numero = a.numero WHERE k.site_id = $1 AND k.appel_id = $2 AND a.raison = $3 "
        "AND a.reprendre_le IS NOT NULL AND a.accord = coalesce(k.derniere_alerte_avant_le_oui, 0) ORDER BY a.le, a.numero",  # 03/12 23 h 05 : l'accord en cours seul
        etablissement_id, appel_id, liaison_db.ALERTE_ACCORD_RETIRE)]
    if de_la_fiche_alertable and de_la_fiche_alertable in marquees:
        return de_la_fiche_alertable
    candidates = []
    for ligne in await c.fetch("SELECT numero::text AS numero, accord_donne_le FROM mark.resto_commande WHERE site_id = $1 AND appel_id = $2 AND statut = 'retenue'", etablissement_id, appel_id):
        lue = await _retenue_lue(c, etablissement_id, ligne["numero"], confirmations_dans_la_fiche and annulation_confirmee(fiche, ligne["numero"]))
        if not la_retenue_part(lue, accordee, fiche_lue=fiche_lue) and sort_d_une_retenue_qui_ne_part_pas(lue).geste == ALERTER_PUIS_ANNULER:
            candidates.append((ligne["numero"], ligne["accord_donne_le"]))
    if (reprise := next((n for n in marquees if n in [numero_ for numero_, _ in candidates]), None)) is not None:
        return reprise
    if de_la_fiche_alertable:
        return de_la_fiche_alertable
    return ligne_de_l_alerte_unique(candidates, de_la_fiche)


async def _accord_retire_par_une_allergie(c: Any, etablissement_id: int, numero: str) -> bool:
    """La ligne ``retenue`` porte la marque d'une allergie (``accord_retire_le``, et pas seulement celle d'une annulation par le client)."""
    return await liaison_db.accord_retire(c, etablissement_id, numero) and not await liaison_db.annulee_par_le_client(c, etablissement_id, numero)


async def _annuler(c: Any, etablissement_id: int, numero: str, cause: str | None = None) -> None:
    """Jamais réaccordée : annulée sans caisse. Le portail n'en a jamais rien su (``commande.creee`` part avec l'envoi) : aucun événement."""
    await restauration.changer_statut(c, etablissement_id, numero, "retenue", "annulee", "agent", cause=cause)


async def envoyer_la_commande_retenue(
    c: Any, organization_id: int | None, nom_base: str, etablissement_id: int, numero: str, *, secours: Secours | None = None, fiche: dict | None = None
) -> None:
    """Accordée : ``retenue → nouvelle``, puis ``commande.creee``, le SMS et l'envoi. Le geste de la fin de l'appel, et du filet du rattrapage (E11). 10B-c (C1) : une
    neuve qui ``remplace`` une commande d'un autre appel passe d'abord par ``_remplacement_permis``."""
    etat = await liaison_db.etat_de_la_commande(c, etablissement_id, numero)
    if etat is None or etat["statut"] != "retenue":
        return  # une autre fin l'a déjà fait passer : un seul geste
    ancienne = None
    remplace_une_annulee = bool(etat["remplace"]) and remplacee_est_annulee(await liaison_db.etat_de_la_commande(c, etablissement_id, etat["remplace"]))
    if etat["remplace"] and not remplace_une_annulee:  # INV-4 : une annulée n'est jamais partie : rien à relire en caisse, rien à retirer, aucune souplesse de changement
        permis, ancienne = await _remplacement_permis(c, organization_id, nom_base, etablissement_id, numero, etat["remplace"], secours or secours_par_defaut)
        if not permis:
            return
    await dire_ce_qui_n_est_pas_parti(c, organization_id, etablissement_id, numero, fiche)  # C1-b : l'allergie dite après le « oui » entre dans la note avant que la ligne parte
    accord = await accorder_la_retenue(c, etablissement_id, numero, "agent", ancienne=ancienne)
    if accord.faits.get("raison") == "deja_remplacee":
        # G2 : un autre appel a déjà remplacé cette commande : cette neuve n'est ni envoyée ni gardée, le restaurant est alerté
        if (await restauration.changer_statut(c, etablissement_id, numero, "retenue", "annulee", "agent", cause="changement_non_fait")).statut == "OK":
            await alerter(c, organization_id, etablissement_id, numero, secours or secours_par_defaut, RAISON_CHANGEE_PAR_UN_AUTRE, allergie=await _allergie_de_la_note(c, etablissement_id, numero))
        return
    if accord.statut != "OK":
        return  # une autre fin l'a déjà fait passer : un seul geste (l'ancienne n'est pas touchée)
    commande = await commande_complete(c, etablissement_id, numero)
    if commande is not None and organization_id is not None and not etat["annulation_demandee_par"]:
        # m1 : une commande dont l'annulation est demandée par un autre appel n'est ni « créée » au portail ni confirmée par SMS
        await _dire_au_portail_la_commande_creee(organization_id, etablissement_id, commande)
        if heure_a_confirmer(commande):
            await _alerter_l_heure_a_confirmer(c, organization_id, etablissement_id, numero, commande, secours or secours_par_defaut)
        await _dire_la_commande_creee(c, organization_id, etablissement_id, commande, remplace_une_annulee=remplace_une_annulee)
    await envoyer_la_commande(organization_id, nom_base, etablissement_id, numero, secours=secours, connexion=c)


async def _alerter_l_heure_a_confirmer(c: Any, organization_id: int, etablissement_id: int, numero: str, commande: dict, secours: Secours) -> None:
    """Q4-1 (V-6) : la commande prise sans heure : une alerte au portail seul, une par commande (``resto_alerte_une_par_cause``), avec l'allergie (DS-2, INV-12) ; ``au_portail``
    ne lève jamais. Faible Q4-1 du lot 4 (décision du coordinateur du 04/12 08 h 49, A-3 ; R-G du 08 h 53 : « comme avant P14 » canal par canal) : l'écriture au portail
    en échec est une panne de notre code : un courriel à .mark SEUL (cette alerte n'a ni SMS ni courriel au restaurant), une fois (ce geste ne passe qu'une fois par commande :
    ``retenue → nouvelle``). Ne lève jamais."""
    allergie = allergie_de_l_alerte(commande)
    if await au_portail(c, etablissement_id, numero, RAISON_HEURE_A_CONFIRMER, allergie=allergie or None) is not None:
        return
    court, _ = identite_de_la_commande(commande)
    sujet = f"Commande {court} : heure à confirmer, portail en échec / time to confirm, portal failed"
    texte = (
        f"La commande {court} est partie sans heure : l'heure est à confirmer au client.\n"
        f"Order {court} was sent without a time: the time must be confirmed to the customer.\n" + ligne_d_allergie(allergie) + LIGNE_DU_PORTAIL_EN_ECHEC
    )
    with portee_du_secours(True, au_restaurant=False):
        await sans_lever(asyncio.wait_for(secours(organization_id, sujet, texte), DELAI_DU_SECOURS), f"Order {numero}: the portal failure email ({RAISON_HEURE_A_CONFIRMER})")


async def _allergie_de_la_note(c: Any, etablissement_id: int, numero: str) -> str:
    """D1-20 : l'allergie écrite en tête de la note de la commande qui n'est pas partie (« devenue prête », « changée par un autre appel ») : l'alerte la dit, la cuisine doit la savoir."""
    commande = await commande_complete(c, etablissement_id, numero)
    return (separer_l_allergie(commande.get("note"))[0] or "") if commande else ""


async def _prise(c: Any, organization_id: int | None, nom_base: str, etablissement_id: int) -> Prise:
    return await prise_de_l_etablissement(ContexteDePrise(c, organization_id, etablissement_id, nom_base, None))


async def _remplacement_permis(
    c: Any, organization_id: int | None, nom_base: str, etablissement_id: int, numero: str, remplace: str, secours: Secours
) -> tuple[bool, tuple[str, str] | None]:
    """10B-c (E6, X6, X15) : l'ancienne est relue chez la caisse (sinon d'après la base). Annulation demandée par un autre appel : le restaurant est alerté (``RAISON_ANNULEE_ET_CHANGEE``), une fois (la neuve ne repasse pas ici). Prête ou finie : la neuve ne part pas (``retenue → annulee``) et le restaurant
    est alerté (``RAISON_PRETE_CHANGEE``). Jamais envoyée : elle est annulée en base seule et la neuve part sans marque ; un refus (l'envoi vient de la prendre) mène au cas
    suivant. Sinon la neuve part marquée et l'ancienne est retirée après son envoi réussi (``envoi_caisse.envoyer_la_commande``). Rend ``(la neuve part, l'ancienne à annuler
    avec son accord)`` : audit de Pierre (point 3), l'annulation d'une ancienne jamais envoyée et l'accord de la neuve vont dans UNE transaction (``accorder_la_retenue``)."""
    ancienne = await liaison_db.etat_de_la_commande(c, etablissement_id, remplace)
    if ancienne is None or remplacee_est_annulee(ancienne):  # INV-4 : une annulée n'est jamais relue en caisse (la règle de l'appelant, redite ici pour qui l'appelle seule)
        return True, None
    if ancienne["annulation_demandee_par"]:
        await alerter(c, organization_id, etablissement_id, numero, secours, RAISON_ANNULEE_ET_CHANGEE)  # m2 : la neuve part, la demande d'annulation ne disparaît pas sans trace
    if await ou_en_est_chez_la_caisse(await _prise(c, organization_id, nom_base, etablissement_id), ancienne) in ("prete", "finie"):
        if (await restauration.changer_statut(c, etablissement_id, numero, "retenue", "annulee", "agent", cause="changement_non_fait")).statut == "OK":
            await alerter(c, organization_id, etablissement_id, numero, secours, RAISON_PRETE_CHANGEE, allergie=await _allergie_de_la_note(c, etablissement_id, numero))
        return False, None
    return True, ((str(remplace), ancienne["statut"]) if not le_restaurant_l_a_recue(ancienne) else None)


async def regler_les_annulations_demandees(
    c: Any, organization_id: int | None, nom_base: str, etablissement_id: int, appels: list[str], *, secours: Secours | None = None
) -> None:
    """10B-c (E6, C3) : LA fonction qui règle les annulations demandées par ces appels (finis) sur des commandes de CET établissement, à la fin de l'appel et au filet.
    Chacune passe par ``annuler_en_caisse`` (un seul geste, la caisse informée avec ses essais) ; relue prête ou finie chez la caisse, l'annulation part quand même
    (contrat § 3) et le restaurant est alerté (``RAISON_PRETE_ANNULEE``). Rejouée : rien de double."""
    for numero in await liaison_db.annulations_demandees_sur_une_commande_remise(c, etablissement_id, appels):
        # remise avant la fin de l'appel : rien à retirer, mais le restaurant est prévenu UNE fois que le client l'a annulée (la marque ``prete_annulee`` de ``resto_alerte``)
        await marquer_puis_alerter(
            c, lambda: liaison_db.marquer_l_alerte_d_une_commande_partie(c, etablissement_id, numero, RAISON_PRETE_ANNULEE),
            lambda: alerter(c, organization_id, etablissement_id, numero, secours or secours_par_defaut, RAISON_PRETE_ANNULEE),
            defaire=lambda: liaison_db.defaire_l_alerte_de_la_commande(c, etablissement_id, numero, RAISON_PRETE_ANNULEE), confirmer=lambda: liaison_db.confirmer_l_alerte_de_la_commande(c, etablissement_id, numero, RAISON_PRETE_ANNULEE), quoi=f"Order {numero}: its cancellation, handed over before the end of the call")
    numeros = await liaison_db.annulations_demandees(c, etablissement_id, appels)
    if not numeros:
        return
    prise = await _prise(c, organization_id, nom_base, etablissement_id)
    for numero in numeros:
        etat = await liaison_db.etat_de_la_commande(c, etablissement_id, numero)
        if etat is None:
            continue
        ou_en_est = await ou_en_est_chez_la_caisse(prise, etat)
        if not await annuler_en_caisse(c, organization_id, etablissement_id, prise, numero, secours or secours_par_defaut):
            continue
        if ou_en_est in ("prete", "finie"):
            await alerter(c, organization_id, etablissement_id, numero, secours or secours_par_defaut, RAISON_PRETE_ANNULEE)
        else:
            await _dire_la_commande_annulee(c, organization_id, etablissement_id, numero, appels, set(numeros))  # 10B-e (C3, C4) : jamais « annulée » sur une prête ni quand la caisse n'a pas reçu (lu dans la porte)


async def _dire_la_commande_annulee(
    c: Any, organization_id: int | None, etablissement_id: int, numero: str, appels: list[str], a_regler: set[str]
) -> None:
    """10B-e (C3, C4) : le client apprend que SA commande, annulée par un autre appel, l'est (SMS ``commande_annulee``, au téléphone de la commande annulée), si la confirmation est
    allumée. Une fois (clé ``{numero}:annulee``). La seule porte de ce SMS : la boucle de ``regler_les_annulations_demandees``, jamais ``annuler_en_caisse`` (trois appelants).
    Audit : AU PLUS UN SMS par geste du client. La marque d'annulation est posée aussi sur la racine d'une neuve ; le SMS part pour la commande déjà enregistrée que le client a visée,
    jamais pour une neuve écrite par ces appels (son téléphone peut être un numéro redit) ni pour une commande dont la racine est réglée dans la même boucle (c'est elle qui parle).
    Aucun ``try`` ici : la lecture et l'envoi sont la composition donnée à la porte (``envois``), qui ne lève jamais."""

    async def composer() -> tuple[str | None, dict[str, Any]] | None:
        if await liaison_db.annulation_en_attente(c, etablissement_id, numero):
            return None  # la caisse n'a pas reçu l'annulation : le client n'est pas prévenu (cette lecture ne sert qu'au SMS : en panne, elle ne coupe pas la boucle)
        commande = await commande_complete(c, etablissement_id, numero)
        if commande is None:
            return None
        if commande.get("appel_id") in appels or (commande.get("remplace") and str(commande["remplace"]) in a_regler):
            logger.info(f"[.mark] Order {numero}: cancelled with another order of the same request, no 'cancelled' SMS for it")
            return None
        client = commande.get("client") or {}
        return client.get("telephone"), {"prenom": client.get("prenom") or "", "numero_court": commande["numero_court"]}

    await envois.envoyer_apres(c, organization_id, etablissement_id, envois.COMMANDE_ANNULEE, None, {}, f"{numero}:annulee", composer=composer)


async def dire_la_commande_annulee_par_la_caisse(c: Any, organization_id: int | None, etablissement_id: int, numero: str) -> None:
    """CMD-13 (tables § E), décision du coordinateur du 03/12 (« suite CMD-12 rendue, trois points tranchés ») : le client apprend que sa commande est annulée PAR LA CAISSE. Même clé
    (``{numero}:annulee``, une fois par commande), même interrupteur (la confirmation SMS, éteinte par défaut) et même texte réglable que l'annulation du client : la porte (``envois``)
    lit l'interrupteur d'abord et ne lève jamais. Remplace ``dire_au_client_l_annulation_de_la_caisse`` (ex ``annulation_caisse.py``) : ce fichier ne porte plus aucun envoi.
    CMD-14 (tables E17, § E) : le même geste dit au client l'annulation faite PAR LE PORTAIL (``statut.changer_le_statut``) : un seul geste qui envoie, même clé, jamais deux SMS
    quand la caisse redit ensuite « annulée ». Sans téléphone du client : rien ne part, une ligne au journal (sans donnée personnelle)."""

    async def composer() -> tuple[str | None, dict[str, Any]] | None:
        commande = await commande_complete(c, etablissement_id, numero)
        if commande is None:
            return None
        if await une_autre_version_tient(c, etablissement_id, numero):
            # décision du coordinateur du 04/12 02 h 03 : l'autre version du remplacement tient, la commande du client existe encore : aucun SMS « annulée »
            logger.info(f"[.mark] Order {numero}: cancelled, but another version of it still holds, no 'cancelled' SMS")
            return None
        client = commande.get("client") or {}
        if not client.get("telephone"):
            logger.info(f"[.mark] Order {numero}: cancelled, no client phone number, no 'cancelled' SMS")
            return None
        return client.get("telephone"), {"prenom": client.get("prenom") or "", "numero_court": commande["numero_court"]}

    await envois.envoyer_apres(c, organization_id, etablissement_id, envois.COMMANDE_ANNULEE, None, {}, f"{numero}:annulee", composer=composer)


# Q4-3 (Pierre, 03/12 15 h 05) : une commande sans heure (V-6 d'Evan, chiffre vide) garde la phrase réglée du restaurant ; son trou de l'heure dit « à confirmer », jamais une
# heure inventée ni « prête à . ». Ex. « Bonjour Léa, votre commande L12 est prête à une heure à confirmer par le restaurant. »
HEURE_A_CONFIRMER = "une heure à confirmer par le restaurant"


async def _heure_du_client(c: Any, etablissement_id: int, heure_annoncee: datetime | None) -> str:
    """L'heure annoncée, à l'heure de l'établissement (« HH:MM ») ; sans heure : ``HEURE_A_CONFIRMER`` (Q4-3). Lecture du fuseau : à n'appeler que DANS le composeur d'un SMS
    (la porte ne lève jamais)."""
    if not isinstance(heure_annoncee, datetime):
        return HEURE_A_CONFIRMER
    return heure_annoncee.astimezone(ZoneInfo(await fuseau_de(c, etablissement_id))).strftime("%H:%M")


async def _dire_la_commande_modifiee(c: Any, organization_id: int, etablissement_id: int, commande: dict) -> None:
    """10B-e (C5, C8) : la neuve qui remplace une commande. Le SMS part au téléphone de la commande REMPLACÉE (le propriétaire), jamais à celui de la neuve (un numéro redit pendant
    l'appel ne reçoit rien), seulement si la confirmation est allumée ; sans heure, « à confirmer » (Q4-3, remplace C8 : « prête à . » n'est jamais dit). Audit : l'ancienne introuvable, aucun SMS (jamais
    un repli vers le téléphone de la neuve). Aucun ``try`` ni ``await`` ici hors de la porte : la lecture de l'ancienne, celle du fuseau et la composition sont données à la porte
    (``envois``), qui ne lève jamais : aucune erreur d'un SMS ne coupe l'envoi de la neuve en caisse."""
    heure_annoncee = commande.get("heure_annoncee")

    async def composer() -> tuple[str | None, dict[str, Any]] | None:
        ancienne = await commande_complete(c, etablissement_id, str(commande["remplace"]))
        if ancienne is None:
            logger.warning(f"[.mark] Order {commande['numero']}: the order it replaces is not found, no 'modified' SMS")
            return None
        client = ancienne.get("client") or {}
        return client.get("telephone"), {
            "prenom": client.get("prenom") or "", "numero_court": commande["numero_court"], "total": en_euros(commande["total"]),
            "heure": await _heure_du_client(c, etablissement_id, heure_annoncee),
        }

    await envois.envoyer_apres(c, organization_id, etablissement_id, envois.COMMANDE_MODIFIEE, None, {}, str(commande["numero"]), composer=composer)


async def _dire_au_portail_la_commande_creee(organization_id: int, etablissement_id: int, commande: dict) -> None:
    """Le portail l'apprend (``commande.creee``). Le flux ne lève jamais (R1) ; ce n'est pas un SMS."""
    await flux.emettre(
        organization_id, etablissement_id, "commande.creee",
        {"numero": str(commande["numero"]), "numero_court": commande["numero_court"], "mode": commande["mode"], "heure_annoncee": commande.get("heure_annoncee"), "total": commande["total"],
         # V-6 (geste 7 bis) : une commande sans heure est marquée pour la ligne de l'appel (P13) ; avec une heure, le champ facultatif est absent (contrat d'avant)
         **({"heure_a_confirmer": True} if heure_a_confirmer(commande) else {})},
    )


async def _dire_la_commande_creee(c: Any, organization_id: int, etablissement_id: int, commande: dict, *, remplace_une_annulee: bool = False) -> None:
    """Le client reçoit son SMS de confirmation, seulement si l'établissement l'a allumé (éteint par défaut, lot 7, E-18) ; une neuve qui remplace une commande acceptée dit « modifiée » ; celle qui remplace une ANNULÉE (jamais reçue par le restaurant, INV-4) dit « enregistrée ». Aucun ``await`` ici
    hors de la porte : le fuseau se lit dans son composeur (une panne ne coupe jamais l'envoi en caisse)."""
    if commande.get("remplace") and not remplace_une_annulee:
        await _dire_la_commande_modifiee(c, organization_id, etablissement_id, commande)  # 10B-e : une neuve qui remplace dit « modifiée », jamais « enregistrée »
        return
    heure_annoncee = commande.get("heure_annoncee")

    async def composer() -> tuple[str | None, dict[str, Any]] | None:
        client = commande.get("client") or {}
        heure = await _heure_du_client(c, etablissement_id, heure_annoncee)  # Q4-3 : sans heure, « à confirmer », jamais un trou vide
        return client.get("telephone"), {"prenom": client.get("prenom") or "", "numero_court": commande["numero_court"], "heure": heure, "quand": heure}

    await envois.envoyer_apres(c, organization_id, etablissement_id, envois.COMMANDE_ENREGISTREE, None, {}, str(commande["numero"]), composer=composer)
