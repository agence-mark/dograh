"""[.mark] La porte d'entrée de la réservation (chantier Partie 1, lot 7 ; E20, D18) : ce que le connecteur ``reservation`` exécute.

- ``lire`` : la lecture, qui n'écrit jamais rien (``services/reservation/lire.py``) ;
- ``fiche`` : la fiche à cases, exécutée case par case dans l'ordre du banc (``banc-b13/reservation_b13.py`` ``ReservationV6.fiche``), sur le MOTEUR de la
  réservation (``moteur.py`` : reserver, modifier, annuler, retrouver, avec leur relecture liée à l'empreinte) qui reste le moteur (D18).

Même forme que ``commande/porte.py`` : les barrières de la fiche entière (``actions_communes/barrieres.py``, aucune copie), l'idempotence, les valeurs
libres qu'elle n'a pas dites, puis les cases ; la porte traduit le retour du moteur en enveloppe (``actions_communes/enveloppe.py``) et numérote la
question (« Q-n ») que le modèle posera : ``recapitulatif``, ``recap_modif``, ``annulation``, ``choix``. C6 n° 8 et 9 (décision d'Evan 25/11 9 h 30) : les relectures
et les faits accomplis (réservée, changée, annulée) sont dits par le modèle d'après les faits, les personnes et l'heure exigées de sa phrase (P2) ; le code ne dit que la
question réglée du numéro après une relecture (``textes_du_code``). L'issue de l'appel est posée par l'opération qui la fait (C10).
"""

from __future__ import annotations

from api.services.actions_communes import conversation as CONV
import asyncio
import functools
import json
import time
import uuid
from types import SimpleNamespace
from typing import Any

from loguru import logger

from api.services.actions_communes import journal_du_dit as J
from api.db.bases_clients.horloge import horloge
from api.schemas.apres_appel import numero_e164
from api.services.actions_communes import issues as ISSUES
from api.services.apres_appel.rappels import CLE_RAPPEL, ORIGINE_RESERVATION
from api.services.equipe.transferts_humains import CLE as CLE_TRANSFERTS
from api.services.actions_communes import barrieres as B
from api.services.actions_communes import porte_commune as PC
from api.services.actions_communes.consignes import en_une_phrase
from api.schemas.workflow_configurations import DEFAULT_RESERVATION_BOUCLE_FOIS_AVANT_LA_SORTIE, DEFAULT_RESERVATION_FOIS_AVANT_LA_SORTIE
from api.services.actions_communes.seuil_de_sortie import CLE_RESERVATION, CLE_RESERVATION_BOUCLE, seuil_de_sortie
from api.services.actions_communes import registre_des_questions as RC
from api.services.actions_communes.arguments import en_json, lire_un_entier, lire_un_texte
from api.services.actions_communes.enveloppe import Enveloppe, Question
from api.services.actions_communes.idempotence import cle_d_idempotence, deja_executee, oublier_la_cle
from api.services.actions_communes import parole as PAROLE
from api.services.actions_communes.parole import CLE_TEXTES_DU_CODE
from api.services.actions_communes.repli import poser_le_fait_bloquant
from api.services.actions_communes.resultat import (
    CLE_NUMERO_AFFICHE, CLE_NUMERO_RETENU, Resultat, avec_le_fait_du_numero_affiche, phrase_du_code, phrase_du_numero_retenu, question_du_numero_affiche,
)
from api.services.phrases.catalogue import NUMERO_DICTE_RELU
from api.services.reservation import etat_pour_le_modele, moteur
from api.services.reservation.moteur import en_plus_sans_valeur, jour_de, seconde_reservation_refusee, vers_e164
from api.services.reservation import source as registre_des_sources
from api.services.actions_communes.transfert import etat_du_transfert
from api.services.actions_communes import consignes_du_metier as consignes
from api.services.reservation.lire import a_faire_du_refus, lire
from api.services.actions_communes import du as DU
from api.services.reservation.phrases_du_manque import valeur_du_manque
from api.services.restauration.mesures import mesures as mesures_du_module
from api.services.workflow.cases_selon_l_etat import CLE_DES_PAROLES, CLE_DIT_DANS_L_APPEL, CLE_DU_TOUR, cases_montrees

SOURCE_DE_L_OUTIL = "source"  # clé du réglage de l'outil qui nomme sa source ; vide : ``classeur``

# L'ordre d'exécution des cases (``ReservationV6.fiche``) : renoncer, retrouver, réponse, annuler une réservation enregistrée, puis les valeurs.
ORDRE_DES_CASES = ("annuler_la_reservation", "retrouver_une_reservation_enregistree", "reponse", "annuler_une_reservation_enregistree")
VALEURS = ("personnes", "jour", "heure", "nom", "telephone", "precision")
CASES_LIBRES = ("nom", "jour", "heure")  # les valeurs libres qu'elle doit avoir dites (D57) ; règle de valeur du banc (``valeurs_hors_paroles``)
CHOIX_NON_COMPRIS = "choix_non_compris"  # B6 : la clé du journal pour un choix de réservation non compris

TYPES_DE_QUESTION = {"reserver": "recapitulatif", "modifier": "recap_modif", "annuler": "annulation"}
# C6 n° 8 (décision d'Evan 25/11 9 h 30) : le modèle dit les relectures avec ses mots d'après les faits ; ces valeurs sont exigées de sa phrase (P2), sinon il est relancé une fois.
VALEURS_EXIGEES = ("personnes", "heure")
A_FAIRE_DE_LA_RELECTURE = "relis-lui la réservation avec tes mots d'après les faits du retour (le nombre de personnes, le jour et l'heure, le nom)"
SANS_QUESTION = "sans question : le code pose la question juste après ta phrase"
AVEC_QUESTION = "puis demande-lui si c'est bon, en une question"
A_FAIRE_DU_CHANGEMENT = "dis-lui avec tes mots ce qui change dans sa réservation d'après les faits du retour (ce_qui_change), puis demande-lui si c'est bon, en une question"
A_FAIRE_DU_FAIT_ACCOMPLI = {  # C6 n° 9 : le modèle dit le fait accompli d'après les faits du retour (le code n'en dit plus la phrase)
    "reserver": "dis-lui avec tes mots que sa réservation est enregistrée, avec le jour, l'heure et le nombre de personnes des faits",
    "modifier": "dis-lui avec tes mots que sa réservation est changée, avec le jour, l'heure et le nombre de personnes des faits",
    "annuler": "dis-lui avec tes mots que sa réservation est annulée",
}
A_FAIRE_DE_L_ANNULATION = ("demande-lui avec tes mots si elle veut vraiment annuler sa réservation, en disant le jour, l'heure et le nombre de personnes des faits, et propose-lui "
                           "de la déplacer plutôt, en une seule question, à la fin de ta phrase ; rien n'est annulé avant son « oui »")




def _objet_de_la_question(q: dict[str, Any], e: dict[str, Any], naitre: bool) -> str:
    """L'objet d'une question de réservation : un « laquelle ? » porte sur CES réservations-là (deux recherches, deux objets) ; les autres types n'ont qu'un objet."""
    if q.get("type") == "choix":
        return "choix:" + ",".join(str(c.get("numero")) for c in q.get("candidats") or [])
    return str(q.get("type"))


def _ferme(q: dict[str, Any], sens: str | None, r: Resultat, valeurs: list[str] | None) -> bool:
    """Lot 7a (n° 7) : seul un choix non compris laisse « laquelle ? » posée, sous le même numéro ; toute autre réponse ferme sa question."""
    return not (q.get("type") == "choix" and r.statut == "REFUSEE" and (r.faits or {}).get("detail") == "choix_non_compris")


TABLE = RC.Table(ordre=("choix", "recapitulatif", "recap_modif", "annulation"), condition=lambda e, q: True, objet_de_naissance=_objet_de_la_question,
                 ferme=_ferme)  # la réservation pose ce que son moteur rend


def _numerotee(q: dict[str, Any], e: dict[str, Any]) -> dict[str, Any]:
    """RC9 : la question naît (son objet est fixé) et prend le numéro attaché à son objet."""
    return {**q, "id": RC.numero(e, RC.nommer(TABLE, q, e)), "objet": q["objet"]}
CONSIGNE_UNE_QUESTION_POUR_LES_DEUX = "pose une seule question pour le jour à préciser et pour ce que dit a_demander_ensemble"
MANQUES_DU_MODELE = {"prenom": "nom", "reference": "nom_et_jour_de_la_reservation"}   # les mots du classeur sont traduits à la source
RAISONS_DE_REFUS = {"complet": "complet_a_cette_heure"}  # le reste : le détail du classeur, tel quel (rangé « métier »)
GESTES_DE_LA_SOURCE = {"reserver": "reserver", "modifier": "modifier_reservation", "annuler": "annuler_reservation"}
STATUTS_ENREGISTRES = ("ENREGISTREE",)

ISSUES_DE_LA_RESERVATION = ("reservation_enregistree", "reservation_modifiee", "reservation_annulee", "reservation_abandonnee")
REGLAGE_DES_ISSUES = ISSUES.REGLAGE_DES_ISSUES
CLE_ISSUES_REGLEES = "reservation_issues_reglees"  # les codes réglés sur l'outil, gardés dans la fiche pour la fin de l'appel
CLE_MESURES_DU_CODE = "mesures_du_code"


def _schema_de_la_fiche(ctx: Any) -> dict[str, Any]:
    from api.services.integrations.connectors.actions.reservation import RESERVATION
    from api.services.integrations.connectors.outil import propriete_json

    return {p.nom: propriete_json(p, getattr(ctx, "appel", None) or {}) for p in RESERVATION.action("fiche").parametres}


def _raison_du_refus(r: Resultat) -> str:
    detail = str((r.faits or {}).get("detail") or "")
    return RAISONS_DE_REFUS.get(detail, detail) or "rien_a_faire"


FAITS_GARDES_PAR_LA_RESERVATION = ("candidats", "reservations", "tables")  # E4 : le modèle ne voit jamais les tables


def _resultat_public(operation: str, r: Resultat) -> dict[str, Any]:
    return PC.resultat_public(operation, r, FAITS_GARDES_PAR_LA_RESERVATION, MANQUES_DU_MODELE)


def _question_de(operation: str, r: Resultat, e: dict[str, Any], tour: Any) -> dict[str, Any] | None:
    """La question que pose un retour du moteur, numérotée par le code (E5), son numéro attaché à son objet (RC9, registre commun) ; ``None`` quand le retour ne pose rien."""
    if operation == "retrouver" and r.statut == "AMBIGU" and isinstance((r.faits or {}).get("candidats"), list):
        # Lot 20 (n5) : la question vit dans l'état de l'appel, enregistré en JSON au clavier : l'heure des candidats y est écrite en ISO.
        candidats = en_json(r.faits["candidats"])
        # Lot 20 (n4) : la question porte les réservations (``candidats_dits``), jamais « Laquelle ? » seul ; C7 (B3) : sans texte, le modèle la dit avec ses mots
        return _numerotee({"type": "choix", "texte": "", "nee_au_tour": tour, "candidats": candidats, "candidats_dits": [c["dit"] for c in candidats]}, e)
    if operation in TYPES_DE_QUESTION and r.manque in ("relecture", "confirmation"):
        # C6 n° 8 : la relecture est dite par le modèle, sans texte ; son JETON (neuf à chaque relecture posée) est son identité et lie le « oui » à la relecture entendue
        return _numerotee({"type": TYPES_DE_QUESTION[operation], "texte": "", "nee_au_tour": tour, "jeton": uuid.uuid4().hex}, e)
    return None


async def _reserver(ctx: Any, confirmer: bool = False, **valeurs: Any) -> Resultat:
    return await moteur.reserver(ctx.source, ctx.etat, ctx.appelant, confirmer=confirmer, **valeurs)


async def repondre_a_la_question(ctx: Any, question: dict[str, Any], sens: str | None, valeurs: list[str] | None) -> tuple[str, Resultat]:
    """La réponse rangée par son identifiant (E5) et sa case fermée (E6), selon le type de la question : l'opération qui la suit et son résultat."""
    e, source, appelant = ctx.etat, ctx.source, ctx.appelant
    t = question["type"]
    if t in TYPES_DE_QUESTION.values() and sens == "accepte" and not PAROLE.total_dit(e, question.get("jeton")):
        return await _reposer_la_relecture(ctx, t)
    if t == "recapitulatif":
        if sens == "accepte":
            return "reserver", await _reserver(ctx, confirmer=True)
        e.pop("lecture", None)
        return "reponse", Resultat("OK", {"reponse": sens, "a_faire": "dis-lui ce qu'elle veut changer"})
    if t == "recap_modif":
        if sens == "accepte":
            return "modifier", await moteur.modifier(source, e, appelant, confirmer=True)
        e.pop("modification", None)
        e.pop("lecture_modification", None)
        return "reponse", Resultat("OK", {"reponse": sens, "rien_change": True})
    if t == "annulation":
        if sens == "accepte":
            return "annuler", await moteur.annuler(source, e, appelant, confirmer=True)
        e.pop("annulation", None)
        return "reponse", Resultat("OK", {"reponse": sens, "reservation_gardee": True})
    gagnants = moteur.choisir_le_candidat(question.get("candidats") or [], valeurs)  # t == "choix" : ses mots désignent l'une de ses réservations (R04)
    if len(gagnants) == 1:
        e["cible"] = gagnants[0]["numero"]
        e["recherche"] = False
        return "reponse", Resultat("OK", {"reservation_choisie": en_json({k: gagnants[0].get(k) for k in ("numero", "quand_dit", "personnes", "prenom")})})
    # B6 (rustine 38) : les choix non compris comptés au journal de ce qui est dit (avant : un compteur à part)
    if J.noter(e, CHOIX_NON_COMPRIS) >= seuil_de_sortie(ctx.configurations, CLE_RESERVATION, DEFAULT_RESERVATION_FOIS_AVANT_LA_SORTIE):  # E28 : la clarification est bornée à deux, sauf réglage de l'établissement (M6)
        return "reponse", Resultat("REFUSEE", {"detail": "choix_non_compris_deux_fois", "a_faire": "propose-lui de laisser un message à l'équipe"})
    return "reponse", Resultat("REFUSEE", {"detail": "choix_non_compris", "candidats_dits": question.get("candidats_dits") or []})


async def _reposer_la_relecture(ctx: Any, t: str) -> tuple[str, Resultat]:
    """C6 n° 8 : un « oui » à une relecture qui n'a pas été DITE (relance échouée, phrase réglée « pas compris », coupure) ne vaut pas accord : rien n'est enregistré, changé ni annulé ;
    la relecture est reposée (un autre jeton) et le modèle la redit."""
    e, source, appelant = ctx.etat, ctx.source, ctx.appelant
    if t == "recapitulatif":
        e.pop("lecture", None)
        return "reserver", await _reserver(ctx)
    if t == "recap_modif":
        e.pop("lecture_modification", None)
        return "modifier", await moteur.modifier(source, e, appelant)
    e.pop("annulation", None)
    return "annuler", await moteur.annuler(source, e, appelant)


def _statut(e: dict[str, Any], dernier: Resultat | None, operation: str | None, refus: list[dict]) -> str:
    if dernier is not None and dernier.statut in STATUTS_ENREGISTRES:
        return "ENREGISTREE"
    if dernier is not None and operation == "annuler" and dernier.statut in ("OK", "DEJA_FAIT") and not dernier.manque:
        return "ANNULEE"
    if refus:
        return "PARTIEL"
    if dernier is not None and dernier.statut == "INTROUVABLE":
        return "INTROUVABLE"
    if CONV.question_de(e) is not None or (dernier is not None and dernier.statut in ("INCOMPLETE", "AMBIGU", "ARGUMENT_INVALIDE", "RETENU")):
        return "A_PRECISER"
    return "FAIT"


def _textes_de_la_relecture(nee: dict[str, Any], dernier: Resultat, question_du_code: str | None) -> dict[str, Any]:
    """C6 n° 8 (décision d'Evan 25/11 9 h 30 ; P2 ; Q2 = A) : la relecture (réserver, changer, annuler) est dite par le MODÈLE ; sa phrase doit dire les personnes et l'heure des faits
    (``chiffres_exiges`` : pour un changement, celles qui changent). Le code ne dit après elle que la question réglée du numéro (``question_du_code``), seule question, à la fin ; sans
    elle, le modèle pose la question."""
    faits = dernier.faits or {}
    t = nee.get("type")
    source = (faits.get("ce_qui_change") or {}) if t == "recap_modif" else faits
    exiges = {k: str(source[k]) for k in VALEURS_EXIGEES if source.get(k) not in (None, "")}
    suffixe = (question_du_code or "").strip() if t == "recapitulatif" else ""
    if t == "recap_modif":
        a_faire = A_FAIRE_DU_CHANGEMENT
    elif t == "annulation":
        a_faire = A_FAIRE_DE_L_ANNULATION
    else:
        a_faire = f"{A_FAIRE_DE_LA_RELECTURE}, {SANS_QUESTION if suffixe else AVEC_QUESTION}"
    return {"chiffres_exiges": exiges, **({"suffixe": suffixe} if suffixe else {}), "a_faire": a_faire}


def question_du_code(ctx: Any, dernier: Resultat | None) -> str | None:
    """C6 n° 8 (Q2 = A) : la question réglée que le code dit après la relecture du modèle : celle du numéro qui s'affiche quand il est gardé (M98, ``numero_affiche_garde``), sinon celle
    du numéro dicté dans ce geste (DC10, ``numero_dicte_relu``, le numéro en lettres) ; ``None`` sans numéro à relire ou phrase éteinte (le modèle pose alors la question)."""
    faits = (dernier.faits or {}) if dernier is not None else {}
    if faits.get(CLE_NUMERO_AFFICHE):
        return question_du_numero_affiche(ctx)
    if faits.get(CLE_NUMERO_RETENU):
        return phrase_du_code(ctx, NUMERO_DICTE_RELU, numero=str(faits[CLE_NUMERO_RETENU]))
    return None


def numero_apres_le_fait_accompli(ctx: Any, dernier: Resultat | None) -> str | None:
    """Reprise R4 de C6 (§ 8 bis : le numéro reste au code ; aligné sur la commande du n° 10) : la phrase réglée du numéro dicté et retenu (motif ``numero_retenu``), dite après le fait
    accompli du modèle, quand la question réglée du numéro dicté (DC10) est éteinte ; allumée, elle l'a déjà relu à la relecture. ``None`` : rien à dire."""
    if dernier is None or dernier.statut not in STATUTS_ENREGISTRES or phrase_du_code(ctx, NUMERO_DICTE_RELU) is not None:
        return None
    return phrase_du_numero_retenu(ctx, dernier.faits)


def _textes_du_fait_accompli(dernier: Resultat, operation: str | None, phrase_du_numero: str | None = None) -> dict[str, Any]:
    """C6 n° 9 (décision d'Evan 25/11 9 h 30 ; P2) : la réservation enregistrée, changée ou annulée est dite par le MODÈLE ; sa phrase doit dire les personnes et l'heure (``chiffres_exiges`` ;
    rien pour une annulation). Le code ne dit après elle que la phrase réglée du numéro retenu (``phrase_du_numero``, reprise R4 : DC10 éteint). Le modèle lit le fait dans les faits du
    retour (personnes, quand, nom) ; aucun texte de secours, ni au journal du dit (reprise R5), ni à la voix, même relance ratée (reprise R1 de C6)."""
    faits = dernier.faits or {}
    geste = "reserver" if dernier.statut in STATUTS_ENREGISTRES else operation
    exiges = {} if geste == "annuler" else {k: str(v) for k, v in (("personnes", faits.get("personnes")), ("heure", faits.get("heure_dite"))) if v not in (None, "")}
    return {"chiffres_exiges": exiges, **({"suffixe": phrase_du_numero} if phrase_du_numero else {}),
            "a_faire": A_FAIRE_DU_FAIT_ACCOMPLI.get(geste or "", A_FAIRE_DU_FAIT_ACCOMPLI["reserver"])}


def textes_du_code(e: dict[str, Any], dernier: Resultat | None, operation: str | None, nee: dict[str, Any] | None, deja_enregistree: bool,
                   question_du_code: str | None = None, phrase_du_numero: str | None = None) -> dict[str, Any]:
    """Ce que le code dit lui-même au retour de cette fiche, et ce que le modèle doit dire (C6, décision d'Evan 25/11 9 h 30) : une relecture née dans ce tour (n° 8,
    ``_textes_de_la_relecture``, ``question_du_code`` la suit) ou le fait accompli (n° 9, ``_textes_du_fait_accompli`` : enregistrée, changée, annulée) sont dits par le modèle ;
    vide : rien."""
    if nee is not None and nee.get("type") in TYPES_DE_QUESTION.values() and dernier is not None:
        return _textes_de_la_relecture(nee, dernier, question_du_code)
    # C7 (B7) : le fait accompli se lit au statut (enregistrée, ou changée ou annulée sans manque), jamais au texte de la base, qui est vide
    if dernier is not None and (
            dernier.statut in STATUTS_ENREGISTRES or (operation in ("modifier", "annuler") and dernier.statut == "OK" and not dernier.manque)):
        return _textes_du_fait_accompli(dernier, operation, phrase_du_numero)
    return {}


def _refus_de_la_fiche(fiche: dict[str, Any], question_avant: dict | None, ctx: Any, montrees: Any) -> dict | None:
    """Le format, puis le sens de la réponse (remis en forme sur place), puis l'identifiant de la question. Sans question en attente, le format ne compte pas
    ``reponse`` : sa présence est refusée plus loin, case seule, comme à la commande."""
    vue = fiche if question_avant else {k: v for k, v in fiche.items() if k != "reponse"}
    return (B.format(vue, _schema_de_la_fiche(ctx.ctx), montrees) or B.sens_de_la_reponse(fiche)
            or (RC.question_inconnue(fiche, question_avant) if question_avant else None))


async def _repondre(ctx: Any, e: dict[str, Any], question_avant: dict[str, Any] | None, reponse: dict[str, Any]) -> tuple[str, Resultat]:
    """La réponse à la question posée ; le registre dit si elle la ferme (un choix non compris la laisse posée, sous le même numéro)."""
    CONV.poser_question(e, question_avant)  # une panne ou une coupure à l'enregistrement (Pierre A5) la laisse posée : un second « oui » aboutit
    op, r = await repondre_a_la_question(ctx, question_avant or {}, reponse.get("sens"), reponse.get("valeurs"))
    CONV.poser_question(e, None if RC.repondu(TABLE, e, question_avant, reponse.get("sens"), r, reponse.get("valeurs")) else question_avant)
    return op, r


def _refus_partiels(e: dict[str, Any], fiche: dict[str, Any], fiche_de_l_appel: dict[str, Any], question_avant: Any) -> tuple[list[dict], dict[str, Any]]:
    """Les refus d'une fiche lisible : les valeurs libres que la personne n'a pas dites, et la réponse à une question qui n'attend pas (son numéro n'est jamais redonné, Q1 b).
    Rend les refus et la fiche sans cette réponse ; les autres cases passent."""
    refus: list[dict] = []
    libres = B.valeur_pas_dans_ses_mots(fiche, list(fiche_de_l_appel.get(CLE_DES_PAROLES) or []), list(fiche_de_l_appel.get(CLE_DIT_DANS_L_APPEL) or []), cases=CASES_LIBRES)
    if libres is not None:
        refus.append(libres)
    if isinstance(fiche.get("reponse"), dict) and not question_avant:
        # Aucune question n'attend (le modèle a recopié un « manque » comme identifiant) : la réponse seule est refusée, les autres cases passent ;
        # rien ne se range à la devinette, mais l'heure ou le jour dits dans leur case ne sont jamais perdus ni redemandés.
        refus.append(B.refus("question_inconnue", ["reponse"], a_faire="aucune question n'attend : ne mets pas reponse, dis la valeur dans sa case"))
        RC.bruler_le_numero(e, fiche["reponse"].get("question_id"))
        fiche = {k: v for k, v in fiche.items() if k != "reponse"}
    return refus, fiche


CLE_EN_COURS = "cle_de_la_fiche_en_cours"  # D1-16 (G2) : la clé posée par la porte, lue par le décorateur qui la retire si la fiche lève


def _poser_la_cle_en_cours(e: dict[str, Any], tour: Any, fiche: dict[str, Any]) -> str:
    """D1-16 (G2) : la clé de la fiche réduite (après les cases écartées), gardée pour que le décorateur retire celle-là si la fiche lève."""
    cle = e[CLE_EN_COURS] = cle_d_idempotence(tour, "fiche", fiche)
    return cle


def _oublie_sa_cle_si_elle_leve(executer):
    """D1-16 : une fiche qui lève n'a rien fait, sa clé « déjà exécutée » est retirée (la même fiche rejouée dans le même tour s'exécute)."""
    @functools.wraps(executer)
    async def enveloppe(fiche_du_modele: dict[str, Any], contexte: Any) -> dict[str, Any]:
        try:
            retour = await executer(fiche_du_modele, contexte)
        except (Exception, asyncio.CancelledError):  # le délai de l'outil lève une annulation : même règle, relevée sans jamais être avalée
            cle = contexte.etat.pop(CLE_EN_COURS, None)  # la clé réellement posée (fiche APRÈS les cases écartées), jamais recalculée d'après la fiche brute
            if cle:
                oublier_la_cle(contexte.etat, cle)
            raise
        contexte.etat.pop(CLE_EN_COURS, None)
        return retour
    return enveloppe


def _lire_la_fiche(fiche: dict, fiche_de_l_appel: dict, question_avant: Any, ctx: Any) -> tuple[dict, Any, Any]:
    """La fiche entière : lisible, cases montrées dans ce tour (D52), bons types, réponse attendue, bonne question. Rend (fiche sans les cases écartées, case écartée, refus entier ou None)."""
    e = ctx.etat
    entier = B.fiche_illisible(fiche)
    case_ecartee = None
    if entier is None:
        fiche = {k: v for k, v in fiche.items() if v is not None}
        montrees = cases_montrees(fiche_de_l_appel)
        if montrees is None:
            entier = B.refus("cases_pas_ouvertes", ["*"], reste="les cases de ce tour ne sont pas connues")
        else:
            fiche, case_ecartee, entier = B.ecarter_les_cases_sans_objet(fiche, montrees)  # B4 (M9) : comme la commande
            # une fiche sans ``reponse`` quand une question attend vaut « autre » pour elle (comme la commande, RC15) : la question reste posée, rien n'est refusé
            entier = entier or _refus_de_la_fiche(fiche, question_avant, ctx, montrees)
            if entier is not None and entier.get("raison") == "question_inconnue":
                RC.bruler_le_numero(e, (fiche.get("reponse") or {}).get("question_id"))  # Q1 (b) : le numéro d'une réponse refusée n'est jamais redonné
    return fiche, case_ecartee, entier


async def _appliquer_la_reponse(ctx: Any, e: dict, question_avant: Any, reponse: dict, fiche: dict, ecartees: set, noter: Any, executees: list[str]) -> bool:
    """La réponse de la fiche à la question posée ; rend vrai si l'acceptation a été refusée (ses valeurs redites ne la redemandent pas)."""
    op, r = await _repondre(ctx, e, question_avant, reponse)
    noter("reponse", r, op)
    executees.append("reponse")
    if (question_avant or {}).get("type") == "annulation" and e.get("mise_de_cote"):
        # 03/12 02 h 36 (k) : la mise de côté reste gardée tant que la question d'annulation est posée (relecture non partie, panne de la source, réponse « autre ») ; elle n'est rendue
        # qu'à l'annulation FAITE, transmise qu'au « non » ; encore gardée à la fin de l'appel, elle est transmise à l'équipe (``transmettre_la_mise_de_cote_gardee``)
        if op == "annuler" and r.statut in ("OK", "DEJA_FAIT"):
            mise = e.pop("mise_de_cote")
            mise.pop(LIGNE_DE_RAPPEL, None)
            # (m) remplace (l) : « oui, mais plutôt à 21 h » : la mise de côté est rendue avec la nouvelle valeur par-dessus ; le « oui » annule, le modèle relit
            ctx.mise_de_cote_rendue = _la_mise_de_cote_avec_ce_que_le_oui_dit(mise, fiche, ecartees)
        elif reponse.get("sens") == "refuse":
            mise = e.pop("mise_de_cote")
            # 03/12 02 h 11 (i) : le « non » garde la première ; la seconde suit la règle de la seconde réservation : refusée en le disant, transmise à l'équipe avec ses détails
            noter("en_plus_de_la_premiere", seconde_reservation_refusee(
                moteur.reservation_de_l_appel(e) or e.get("cible"), jour=mise.get("jour"), heure=mise.get("heure"), personnes=lire_un_entier(mise.get("personnes")),
                prenom=mise.get("nom"), telephone=mise.get("telephone") or mise.get(LIGNE_DE_RAPPEL), precision=mise.get("precision")))
            executees.append("en_plus_de_la_premiere")
    return r.statut == "REFUSEE"   # P1 : l'acceptation d'un changement qui ne peut pas se faire dit sa raison ; ses valeurs redites ne le redemandent pas


async def _annuler_l_enregistree(ctx: Any, e: dict, noter: Any, executees: list[str]) -> None:
    """Elle veut annuler une réservation enregistrée : la retrouver si elle n'est pas encore visée, puis l'annuler."""
    if not (e.get("cible") or moteur.reservation_de_l_appel(e)):
        r = await moteur.retrouver_une_reservation(ctx.source, e, ctx.appelant)
        noter("annuler_une_reservation_enregistree", r, "retrouver")
    if e.get("cible"):
        noter("annuler_une_reservation_enregistree", await moteur.annuler(ctx.source, e, ctx.appelant), "annuler")
    executees.append("annuler_une_reservation_enregistree")


async def _appliquer_les_valeurs(ctx: Any, e: dict, valeurs: dict, et_aussi: bool, vivante: Any, noter: Any) -> None:
    """Ce que la personne a dit (jour, heure, personnes, nom, précision) : une réservation de plus refusée, le changement de celle qui existe, ou la nouvelle réservation."""
    personnes = lire_un_entier(valeurs.get("personnes")) if "personnes" in valeurs else None
    # 03/12 01 h 50 (c) : la case « en plus » n'agit que si la demande dit un jour ou une heure (une réservation de plus en a un) ; sinon (« on sera cinq ») c'est un changement de la première
    if et_aussi and vivante and (valeurs.get("jour") or valeurs.get("heure")) and not moteur.annulee_dans_l_appel(e):
        # Pierre 02/12 21 h 45 : « et aussi dimanche… » est une réservation DE PLUS, jamais un changement de la première : refus rendu au modèle, première intacte, demande écrite pour l'équipe
        noter("en_plus_de_la_premiere", seconde_reservation_refusee(
            vivante, jour=valeurs.get("jour"), heure=valeurs.get("heure"), personnes=personnes, prenom=valeurs.get("nom"), telephone=valeurs.get("telephone"), precision=valeurs.get("precision")))
    elif e.get("cible") and not moteur.annulee_dans_l_appel(e):  # R01 : après l'enregistrement (ou une réservation retrouvée), ce qu'elle dit change CETTE réservation ; R-2 : annulée dans l'appel, c'est une nouvelle demande
        noter("modifier", await moteur.modifier(
            ctx.source, e, ctx.appelant, jour=valeurs.get("jour"), heure=valeurs.get("heure"), personnes=personnes, prenom=valeurs.get("nom"),
            note=valeurs.get("precision")))
    else:
        noter("reserver", await _reserver(
            ctx, jour=valeurs.get("jour"), heure=valeurs.get("heure"), personnes=personnes, prenom=valeurs.get("nom"), telephone=valeurs.get("telephone"),
            note=valeurs.get("precision")))


@_oublie_sa_cle_si_elle_leve
async def executer_la_fiche_de_reservation(fiche_du_modele: dict[str, Any], contexte: Any) -> dict[str, Any]:
    """La fiche du modèle exécutée par le code, dans son ordre ; rend l'enveloppe (statut, résultats, question numérotée, refus et ``a_faire``)."""
    ctx = contexte
    e, fiche = ctx.etat, fiche_du_modele
    fiche_de_l_appel = ctx.fiche if isinstance(ctx.fiche, dict) else {}
    # 1. La fiche entière : lisible, cases montrées dans ce tour (D52), bons types, réponse attendue, bonne question.
    question_avant = CONV.question_de(e)
    tour = fiche_de_l_appel.get(CLE_DU_TOUR, 0)
    fiche, case_ecartee, entier = _lire_la_fiche(fiche, fiche_de_l_appel, question_avant, ctx)
    if entier is not None:
        return Enveloppe("REJETEE", raison=entier["raison"], a_faire=entier["a_faire"], plus={"refus": [entier], "cases_refusees": entier["cases"],
                                                                                              "fiche_appliquee": False}).vers_json()
    # 2. Rejouée à l'identique dans ce tour : rien ne change (E11).
    if deja_executee(e, _poser_la_cle_en_cours(e, tour, fiche)):
        return Enveloppe("FAIT", faits={"deja_fait": True}, plus={"fiche_appliquee": False, "rien_ajoute": True}).vers_json()
    # 3. Les valeurs libres qu'elle n'a pas dites : refusées, les autres cases passent (une case refusée n'écarte qu'elle-même).
    refus: list[dict] = [case_ecartee] if case_ecartee is not None else []
    autres, fiche = _refus_partiels(e, fiche, fiche_de_l_appel, question_avant)
    refus.extend(autres)
    ecartees = {c for r in refus for c in r["cases"]}
    # 4. Les cases dans l'ordre du code, chacune par son opération nommée.
    resultats: list[dict] = []
    executees: list[str] = []
    dernier: Resultat | None = None
    operation: str | None = None
    reponse = RC.reponse_donnee(fiche, question_avant, bool(question_avant))  # RC15 : sans ``reponse``, la fiche vaut « autre » pour la question posée (mécanisme commun) : elle reste posée
    reponse_refusee = False
    ctx.operations = []
    ctx.mise_de_cote_rendue = None
    deja_enregistree = bool(moteur.reservation_de_l_appel(e))

    def noter(nom: str, r: Resultat, op: str | None = None) -> None:
        nonlocal dernier, operation
        resultats.append(_resultat_public(nom, r))
        ctx.operations.append((op or nom, r))
        if dernier is not None and dernier.statut in STATUTS_ENREGISTRES and r.statut == "DEJA_FAIT" and (r.faits or {}).get("inchangee"):
            # Clôture, lot B4 (M2, C12, DF12) : « oui c'est bon, à vingt heures » : l'accord enregistre, la valeur redite ne change rien ; le fait
            # accompli de la fiche n'est jamais effacé par une opération qui n'a rien fait (avant : « rien ne change » cachait « enregistrée »)
            return
        dernier, operation = r, op or nom

    if fiche.get("annuler_la_reservation") is True:  # elle ne veut plus de la réservation commencée : rien d'autre n'est fait
        noter("annuler_la_reservation", moteur.renoncer(e), "renoncer")
        executees.append("annuler_la_reservation")
        return _enveloppe(ctx, resultats, executees, refus, ecartees, dernier, operation, question_avant, tour, deja_enregistree)
    CONV.poser_question(e, None if reponse else question_avant)
    retrouver = fiche.get("retrouver_une_reservation_enregistree")
    if isinstance(retrouver, dict) and not (e.get("cible") or moteur.reservation_commencee(e) or (question_avant or {}).get("type") == "choix"):
        noter("retrouver_une_reservation_enregistree",
              await moteur.retrouver_une_reservation(ctx.source, e, ctx.appelant, nom=lire_un_texte(retrouver, "nom"), jour=lire_un_texte(retrouver, "jour")), "retrouver")
        executees.append("retrouver_une_reservation_enregistree")
    if e.get("mise_de_cote") and question_avant is not None and question_avant.get("type") != "annulation":
        # 03/12 02 h 48 (1) : une AUTRE question a pris la place (le client est passé à autre chose) : ce qui était mis de côté ne revient pas plus tard, mais n'est pas perdu : il est transmis
        # à l'équipe, par la même écriture que le « non » (une seule entrée par appel ; la mise de côté est retirée par ce geste)
        transmettre_la_mise_de_cote_gardee(ctx.fiche, a_la_fin=False)
        e.pop("mise_de_cote", None)
    # 03/12 02 h 36 (k) : sans aucune question posée (la panne ou la réponse « autre » ont fermé celle de l'annulation), elle reste gardée : rendue à l'annulation faite, transmise à la fin
    if reponse and _accord_avec_une_valeur_nouvelle(e, question_avant, reponse, fiche, ecartees, ctx.appelant.telephone_affiche):
        # Pierre 14 : « oui, mais prenez plutôt le 06… » : un accord qui porte une valeur NOUVELLE n'enregistre pas l'ancienne relecture (la réservation partait avec le numéro affiché,
        # le SMS vers lui, puis le changement ne disait rien) : la valeur s'applique d'abord, la relecture est refaite et le « oui » viendra après
        reponse = None
    if reponse:
        reponse_refusee = await _appliquer_la_reponse(ctx, e, question_avant, reponse, fiche, ecartees, noter, executees)
    if fiche.get("annuler_une_reservation_enregistree") is True:
        await _annuler_l_enregistree(ctx, e, noter, executees)
    valeurs = {k: fiche[k] for k in VALEURS if fiche.get(k) not in (None, "", []) and k not in ecartees and not reponse_refusee}
    if "retrouver_une_reservation_enregistree" in executees and not e.get("cible") and (valeurs.get("nom") or valeurs.get("jour")):
        # R-c : le nom et le jour dits AVEC la recherche servent à la chercher (déjà fait), jamais à ouvrir une réservation
        valeurs.pop("nom", None)
        valeurs.pop("jour", None)
    if e.get("recherche") and not e.get("cible") and (valeurs.get("nom") or valeurs.get("jour")) and not isinstance(retrouver, dict):
        # R05 : le nom et le jour dits pour retrouver servent à retrouver, jamais à changer le nom ni le jour d'une réservation
        noter("retrouver_une_reservation_enregistree",
              await moteur.retrouver_une_reservation(ctx.source, e, ctx.appelant, nom=valeurs.pop("nom", None), jour=valeurs.pop("jour", None)), "retrouver")
    if valeurs and set(valeurs) == {"precision"} and not (e.get("cible") or moteur.reservation_commencee(e)):
        # B8 point 4 : une précision seule n'ouvre pas une création ; elle est gardée pour la réservation qui viendra
        e.setdefault("brouillon", {})["note"] = str(valeurs["precision"]).strip()[: moteur.NOTE_MAX]
        noter("precision", Resultat("OK", {"precision_gardee": True}), "precision")
        valeurs = {}
    if fiche.get("annuler_une_reservation_enregistree") is True and fiche.get("en_plus_de_la_premiere") is True and e.get("annulation") and valeurs:
        # 03/12 01 h 50 (b), R-2 : « annulez samedi et réservez aussi dimanche » : la question d'annulation d'abord, la case « en plus » ne joue pas ; la nouvelle se prend après le « oui ».
        # 03/12 02 h 11 (f) : seulement si la case « en plus » est remplie ; sans elle c'est un déplacement, relu avec « oui » (02 h 03). (h) (i) : les valeurs sont mises de côté, rendues au « oui », transmises au « non »
        e["mise_de_cote"] = dict(valeurs)
        if (ligne := _numero_de_rappel(ctx)):
            e["mise_de_cote"][LIGNE_DE_RAPPEL] = ligne  # la fin de l'appel n'a plus l'appel : le numéro où rappeler est gardé avec elle (jamais rendu au modèle)
        valeurs = {}
    et_aussi = fiche.get("en_plus_de_la_premiere") is True and not (fiche.get("annuler_une_reservation_enregistree") is True and e.get("annulation"))  # 02 h 11 (f) : seul le couple annulation + « en plus » est écarté ici
    vivante = moteur.reservation_de_l_appel(e) or e.get("cible")  # celle de cet appel, ou une retrouvée (prise dans un autre appel) : « et aussi » ne déplace ni l'une ni l'autre
    if et_aussi and vivante and not valeurs and not moteur.annulee_dans_l_appel(e):
        # « et aussi une autre table » sans rien de plus : la première est gardée, le modèle reçoit ce qui manque pour la demande de plus (jamais le silence)
        noter("en_plus_de_la_premiere", en_plus_sans_valeur())
        executees.append("en_plus_de_la_premiere")
    if valeurs:
        await _appliquer_les_valeurs(ctx, e, valeurs, et_aussi, vivante, noter)
        executees.append("valeurs")
    return _enveloppe(ctx, resultats, executees, refus, ecartees, dernier, operation, question_avant, tour, deja_enregistree)


def _a_faire_des_refus(refus: list[dict], executees: list[str]) -> str | None:
    """La consigne des refus. Un refus du MÉTIER (aucune case nommée : la place prise, l'heure passée…) garde sa consigne : « le reste de la fiche est déjà fait » serait faux
    (la réponse au « oui » n'a pas abouti) et ``a_faire_du_refus_partiel`` ne parle que d'un refus de CASES (Pierre 14)."""
    if refus and not refus[0].get("cases"):
        return en_une_phrase(str(r["a_faire"]) for r in refus if r.get("a_faire"))
    return B.a_faire_des_refus(refus, executees)


def _accord_avec_une_valeur_nouvelle(e: dict[str, Any], question: dict | None, reponse: dict, fiche: dict[str, Any], ecartees: set[str], telephone_affiche: str | None) -> bool:
    """Un « oui » à la relecture d'une réservation PAS ENCORE enregistrée, dans la même fiche qu'une valeur différente de celles du brouillon ; une valeur redite à l'identique n'en est pas une."""
    if (question or {}).get("type") != "recapitulatif" or reponse.get("sens") != "accepte" or e.get("cible"):
        return False
    b = e.get("brouillon") or {}
    dites = {k: fiche[k] for k in VALEURS if fiche.get(k) not in (None, "", []) and k not in ecartees}
    gardees = {"personnes": b.get("personnes"), "jour": b.get("jour"), "heure": b.get("heure"), "nom": b.get("prenom"), "telephone": b.get("telephone_dit"), "precision": b.get("note")}

    def propre(v: Any) -> str:
        return " ".join(str(v).split()).casefold()

    for k, v in dites.items():
        if k == "telephone":
            if vers_e164(v) != vers_e164(gardees["telephone"] or telephone_affiche or ""):
                return True
        elif propre(v) != propre(gardees.get(k)):
            return True
    return False


def _numero_de_rappel(ctx: Any) -> str | None:
    """D2-36 (I1) : le numéro où l'équipe peut rappeler : la ligne d'où elle appelle, sinon le numéro DICTÉ et validé de la réservation en cours (même normalisation que le brouillon)."""
    ligne = numero_e164((ctx.appel or {}).get("caller_number"))
    if ligne:
        return ligne
    etat = getattr(ctx, "etat", None) or {}
    dit = (etat.get("brouillon") or {}).get("telephone_dit") or etat.get("numero_de_rappel")  # R8 : le numéro dicté pour CETTE réservation d'abord
    return vers_e164(dit) if dit else None


LIGNE_DE_RAPPEL = "numero_de_rappel_de_la_ligne"  # clé de la mise de côté : le numéro de la ligne d'où le client appelle (jamais dit au modèle)


def _la_mise_de_cote_avec_ce_que_le_oui_dit(mise: dict[str, Any], fiche: dict[str, Any], ecartees: set[str]) -> dict[str, Any]:
    """03/12 03 h 06 (m), qui remplace (l) : la parole du « oui » porte un autre jour ou une autre heure que ceux mis de côté (« Oui, mais plutôt à 21 h. ») : la mise de côté est rendue AVEC la
    nouvelle valeur par-dessus ; le reste dit (nombre, nom, numéro, précision) n'est pas perdu. Le même jour et la même heure redits ne changent rien.
    F26 (03/12 03 h 37 (m)) : le nombre et le nom dits dans le « oui » (« Oui, mais on sera trois ») sont portés de même ; famille : le numéro et la précision aussi (rien de ce qui est dit n'est
    perdu, P8). Une valeur redite à l'identique (le numéro sous une autre forme compris) ne change rien."""
    def propre(k: str, v: Any) -> str:
        if k == "telephone":
            return numero_e164(str(v)) or " ".join(str(v).split()) if v not in (None, "") else ""
        return " ".join(str(v).split()).casefold() if v is not None else ""

    rendue = dict(mise)
    for k in VALEURS:
        if fiche.get(k) not in (None, "", []) and k not in ecartees and propre(k, fiche[k]) != propre(k, mise.get(k)):
            rendue[k] = fiche[k]
    return rendue


def transmettre_la_mise_de_cote_gardee(fiche_de_l_appel: Any, *, a_la_fin: bool = True) -> bool:
    """03/12 02 h 36 (k), à la fin de l'appel : la réservation mise de côté encore gardée (la question d'annulation n'a jamais reçu sa réponse) est transmise à l'équipe avec ses détails, par la même
    écriture que la seconde réservation refusée (``_transmettre_la_demande_a_l_equipe``) ; une seule fois (la mise de côté est retirée après). ⛔ Ne lève jamais. ``True`` si elle a été écrite.
    ``a_la_fin`` faux : jouée pendant l'appel (une autre question a pris la place, 03/12 02 h 48 (1))."""
    try:
        e = fiche_de_l_appel.get(moteur.CLE) if isinstance(fiche_de_l_appel, dict) else None
        mise = e.get("mise_de_cote") if isinstance(e, dict) else None
        if not isinstance(mise, dict):
            return False
        e.pop("mise_de_cote", None)
        ctx = SimpleNamespace(fiche=fiche_de_l_appel, appel={}, etat=e, organization_id=None)
        return _transmettre_la_demande_a_l_equipe(ctx, {
            "jour": mise.get("jour"), "heure": mise.get("heure"), "personnes": lire_un_entier(mise.get("personnes")), "prenom": mise.get("nom"),
            "telephone": mise.get("telephone") or mise.get(LIGNE_DE_RAPPEL), "precision": mise.get("precision")}, a_la_fin=a_la_fin)
    except Exception as erreur:  # noqa: BLE001 -- la fin de l'appel ne casse jamais
        logger.error(f"[.mark] Reservation: reserved request kept aside not passed to the team: {type(erreur).__name__}")
        return False


def _transmettre_la_demande_a_l_equipe(ctx: Any, demande: Any, *, a_la_fin: bool = False, apres_un_transfert_rate: bool = False) -> bool:
    """Décision de Pierre 02/12 21 h 45 (reprise de la transmission retirée par dab95965e, adaptée) : la seconde réservation demandée sans annulation est écrite pour l'équipe dans la liste des
    rappels de l'appel (la même que la commande en panne) avec TOUS les détails dits (jour, heure, personnes, nom, précision, numéro) ; une entrée par demande distincte (03/12 03 h 06 (n)), la même
    demande redite ne la double pas. ``True`` si elle est écrite ET qu'un numéro l'accompagne (D2-36, RI7 / INV-41 : sans numéro, la demande reste écrite mais « l'équipe
    rappelle » n'est pas un fait : le code ne le rend pas, le modèle ne le promet pas)."""
    if not isinstance(ctx.fiche, dict):
        return False
    d = demande if isinstance(demande, dict) else {}
    objet = ", ".join(str(x) for x in (f"{d['personnes']} personnes" if d.get("personnes") else None, d.get("jour"), d.get("heure"), d.get("prenom"), d.get("precision")) if x) or None
    numero = (vers_e164(d["telephone"]) if d.get("telephone") else None) or _numero_de_rappel(ctx)  # le numéro dicté avec cette demande d'abord
    maintenant = horloge(getattr(ctx, "organization_id", None)).maintenant()
    entree = {"origine": ORIGINE_RESERVATION, "mode": "rappel", "numero": numero, "objet": objet, "souhait": None, "le": maintenant.isoformat(),
              CLE_DE_LA_DEMANDE: _cle_de_la_demande(d, numero, maintenant), JOUR_DE_LA_DEMANDE: d.get("jour") or None}
    if apres_un_transfert_rate:
        entree[APRES_UN_TRANSFERT_RATE] = True
        if d.get("reservation"):
            entree[RESERVATION_DE_LA_DEMANDE] = str(d["reservation"])   # F19 resserré : la réservation dont le changement a été demandé (aucune : une réservation à prendre)
    liste = ctx.fiche.get(CLE_RAPPEL)
    if not isinstance(liste, list):
        liste = ctx.fiche[CLE_RAPPEL] = []
    for i, ancienne in enumerate(liste):
        # 03/12 03 h 06 (n) : une entrée par demande DISTINCTE (jamais une qui en efface une autre) ; F25 (03/12 03 h 37 (n)) : la même demande se reconnaît au jour, à l'heure, au nombre et au
        # numéro LUS (« lundi à vingt heures » = « lundi à 20 h » ; « pour mon frère, au 07… » est une autre), jamais au texte ; une entrée d'avant sans clé se compare par son objet
        if not (isinstance(ancienne, dict) and ancienne.get("origine") == ORIGINE_RESERVATION):
            continue
        if (ancienne.get(CLE_DE_LA_DEMANDE) == entree[CLE_DE_LA_DEMANDE]) if ancienne.get(CLE_DE_LA_DEMANDE) else (ancienne.get("objet") == entree["objet"]):
            if not a_la_fin:
                # P8 : redite pendant l'appel, elle reste une seule et garde ce qui est dit de neuf (le nom, la précision). F27 : à la fin, l'entrée déjà écrite n'est pas touchée (au clavier,
                # la fiche du dernier tour et celle de la fin sont fusionnées entrée par entrée : une entrée remise à jour à la fin s'y doublerait)
                liste[i] = {**ancienne, "objet": _objet_complete(ancienne.get("objet"), (d.get("prenom"), d.get("precision")))}
            return bool(ancienne.get("numero"))
    liste.append(entree)
    return bool(entree["numero"])


CLE_DE_LA_DEMANDE = "demande_lue"   # F25 : ce qui distingue deux demandes (jour, heure, nombre, numéro, lus) ; aucune donnée de plus que l'objet et le numéro
JOUR_DE_LA_DEMANDE = "jour_demande"   # F19 : le jour tel que dit, relu par la source quand une réservation est prise
APRES_UN_TRANSFERT_RATE = "apres_un_transfert_rate"   # F19 : la demande écrite après le transfert raté d'un grand groupe, retirée quand la réservation de ce jour est prise
RESERVATION_DE_LA_DEMANDE = "reservation_visee"   # F19 resserré (04/12 02 h 44) : le numéro de la réservation dont la demande est un changement ; seul son changement la retire


def _cle_de_la_demande(d: dict[str, Any], numero: str | None, maintenant: Any) -> str:
    """F25 : le jour et l'heure LUS (``dates_futures``, pur ; l'heure complétée par le moment dit avec le jour, « samedi soir » + « huit heures »), le nombre et le numéro. Ce qui ne se lit pas
    reste son texte normalisé (jamais deviné). Deux textes qui disent la même chose donnent la même clé."""
    from api.db.bases_clients.dates_futures import (
        AMBIGU, CLE_DU_MOMENT, INTROUVABLE, RETENU, heure_avec_le_moment, moment_du_jour, normaliser, resoudre_l_heure, resoudre_une_date,
    )

    jour, heure = str(d.get("jour") or ""), str(d.get("heure") or "")
    lu_jour = resoudre_une_date(jour, maintenant) if jour.strip() else None
    if lu_jour is not None and lu_jour.statut == RETENU:
        cle_jour = lu_jour.jour.isoformat()
    elif lu_jour is not None and lu_jour.statut == AMBIGU and lu_jour.candidats:
        cle_jour = "|".join(j.isoformat() for j in lu_jour.candidats)
    else:
        cle_jour = normaliser(jour)
    moment = moment_du_jour(jour)
    avec_moment = heure_avec_le_moment({CLE_DU_MOMENT: {"moment": moment}} if moment else {}, heure) if heure.strip() else ""
    lue = resoudre_l_heure(avec_moment) if avec_moment else None
    cle_heure = "|".join(h.isoformat() for h in lue.candidats) if lue is not None and lue.statut != INTROUVABLE and lue.candidats else normaliser(heure)
    return json.dumps([cle_jour, cle_heure, lire_un_entier(d.get("personnes")), numero or ""], ensure_ascii=False)


def _objet_complete(objet: Any, nouveaux: tuple[Any, ...]) -> str | None:
    """P8 : l'objet d'une demande redite garde ce qui est dit de neuf (un nom, une précision absents de l'objet), jamais rien d'effacé."""
    texte = str(objet or "")
    for x in nouveaux:
        if x and str(x).strip() and str(x).strip().casefold() not in texte.casefold():
            texte = f"{texte}, {str(x).strip()}" if texte else str(x).strip()
    return texte or None


METIER_DU_FAIT_BLOQUANT = "reservation"  # la case du fait bloquant de la fiche est partagée avec la commande : chaque porte n'écrit et ne retire que la sienne
OPERATIONS_QUI_ECRIVENT = ("reserver", "modifier", "annuler")  # les gestes de la fiche qui créent, changent ou annulent une réservation (``noter``, ``executer_la_fiche_de_reservation``)


def _refus_du_metier(ctx: Any, dernier: Resultat | None) -> tuple[list[dict], bool]:
    """Les refus du métier que le modèle dit (une réservation vivante par appel, la capacité non réglée, un refus du module). R-2 (02/12) : après une annulation dans l'appel, une nouvelle
    réservation se prend ; plus rien n'est « transmis à l'équipe » pour cela."""
    metier: list[dict] = []
    transmise = False
    if dernier is not None and dernier.statut == "DEJA_FAIT" and (dernier.faits or {}).get("raison") == "deja_une_reservation_dans_cet_appel":
        if (dernier.faits or {}).get("en_plus_de_la_premiere"):  # Pierre 02/12 21 h 45 : une réservation de plus ne se prend pas ici, l'équipe la prend
            transmise = _transmettre_la_demande_a_l_equipe(ctx, dernier.faits.get("demande"))
            une_par_appel = "dis-lui que tu ne prends qu'une réservation par appel et que la première est gardée"
            metier.append({"raison": "deja_une_reservation_dans_cet_appel", "cases": [],
                           "a_faire": f"{une_par_appel}, que sa demande est transmise et que l'équipe le rappelle" if transmise else une_par_appel})  # la transmission n'est dite que si elle est faite
        else:
            metier.append({"raison": "deja_une_reservation_dans_cet_appel", "cases": [], "a_faire": "un changement passe par les cases personnes, jour, heure"})
    if dernier is not None and dernier.statut == "INCOMPLETE" and dernier.manque == "capacite":
        # Lot 7 (E2) : ni table ni capacité dite au formulaire : ce n'est pas « complet » et le modèle n'a aucune case pour y répondre.
        metier.append({"raison": "capacite_non_reglee", "cases": [], "a_faire": "dis-lui que tu ne peux pas confirmer une place pour l'instant et propose de laisser un message à l'équipe"})
    if dernier is not None and dernier.statut == "REFUSEE":
        raison = _raison_du_refus(dernier)
        # B4 (M9) : « propose les horaires libres » seulement quand il y en a (avant : la consigne de tout refus, même d'un choix non compris)
        defaut = "dis-lui la raison et propose les horaires libres" if (dernier.faits or {}).get("propositions") else "dis-lui la raison"
        a_faire = str((dernier.faits or {}).get("a_faire") or a_faire_du_refus(dernier.faits) or defaut)
        if raison == "grand_groupe_sans_place" and _rappel_apres_le_transfert_rate(ctx, ctx.etat):
            # Troisième audit des suites V-7 (03/12 14 h 37) : la demande à rappeler est écrite ici, AVANT l'enveloppe : le refus visible et le haut disent la même consigne (une seule par retour)
            a_faire, transmise = consignes.consigne(consignes.A_FAIRE_DE_LA_DEMANDE_A_RAPPELER), True
        metier.append({"raison": raison, "cases": [], "a_faire": a_faire})
    return metier, transmise


def _enveloppe(ctx: Any, resultats: list[dict], executees: list[str], refus: list[dict], ecartees: set[str], dernier: Resultat | None, operation: str | None,
               question_avant: dict | None, tour: Any, deja_enregistree: bool) -> dict[str, Any]:
    e = ctx.etat
    # La prochaine question, numérotée (E5) ; une question née dans ce tour cache sa case (B8 point 1).
    q = _question_de(operation or "", dernier, e, tour) if dernier is not None else None
    if q is not None:
        CONV.poser_question(e, q)
        if q["type"] == "choix":
            J.oublier(e, CHOIX_NON_COMPRIS)  # un nouveau choix : ses essais repartent
    nee = q
    for op, r in ctx.operations:  # ce que les gestes ont dit de la réservation visée, pour l'état (aucune requête de plus)
        faits = r.faits or {}
        if (op in ("modifier", "reserver") and r.statut in ("ENREGISTREE", "OK")) or (op == "retrouver" and r.statut == "OK" and "reservation" in faits):
            etat_pour_le_modele.retenir_la_reservation_visee(e, faits.get("reservation") if isinstance(faits.get("reservation"), dict) else faits)
        elif op == "reponse" and "reservation_choisie" in faits:
            etat_pour_le_modele.retenir_la_reservation_visee(e, faits["reservation_choisie"])
    metier, transmise = _refus_du_metier(ctx, dernier)
    statut = _statut(e, dernier, operation, [*refus, *metier])
    faits: dict[str, Any] = {}
    if dernier is not None:
        faits = en_json({k: v for k, v in (dernier.faits or {}).items() if k not in ("candidats", "reservations", "tables", "debut", "fin", "numero", "a_faire", "detail")})
        if transmise:
            faits["transmise_a_l_equipe"] = True  # la promesse est tenue : le modèle peut dire que la demande est transmise
        faits = {k: v for k, v in faits.items() if k != "raison"}
        if dernier.statut == "AMBIGU" and isinstance(posee_choix := CONV.question_de(e), dict) and posee_choix.get("type") == "choix":
            faits["candidats_dits"] = list(posee_choix.get("candidats_dits") or [])  # 7b-C4 : les réservations de la personne, que le modèle dit avec ses mots
        if isinstance((dernier.faits or {}).get("propositions"), list):
            faits["horaires_libres"] = [p.get("heure_dite") or p.get("quand_dit") for p in dernier.faits["propositions"]]  # B4 (M9), Pierre 14 : la base rend ``quand_dit``, le moteur ``heure_dite`` (avant : null)
    plus: dict[str, Any] = {"fiche_appliquee": bool(executees), "cases_executees": executees}
    toutes_les_refus = [*refus, *metier]
    if toutes_les_refus:
        plus["refus"] = toutes_les_refus
        plus["cases_refusees"] = sorted({c for r in toutes_les_refus for c in r["cases"]})
        plus["cases_non_executees_car_liees"] = sorted(ecartees - set(plus["cases_refusees"]) - {"*"})
    premier = toutes_les_refus[0] if toutes_les_refus else None
    posee = CONV.question_de(e)
    question = Question(posee["id"], posee["type"], posee.get("texte") or "") if posee is not None else None
    jour_a_demander = None
    if question is None and not toutes_les_refus and dernier is not None and (dernier.faits or {}).get("precision_gardee") is None:
        manque = MANQUES_DU_MODELE.get(dernier.manque, dernier.manque) if dernier.manque not in (None, "relecture", "confirmation") else None
        jour_a_demander = etat_pour_le_modele.LE_JOUR if dernier.statut == "INCOMPLETE" and dernier.manque == "jour" else None  # C5 : la valeur fermée de ce qui manque (jamais la phrase de ``suggestion``)
        if manque:
            plus["manque"] = manque
        ensemble = etat_pour_le_modele.a_demander_avec_le_jour(e) if dernier.manque == "jour" and dernier.statut in ("AMBIGU", "INCOMPLETE") else []  # Q10 : le nom, quand il est le manque suivant le jour ; jamais sur un INTROUVABLE (date illisible ou passée), qui garde son bloc
        if ensemble:
            faits["a_demander_ensemble"] = ensemble
    textes = textes_du_code(e, dernier, operation, nee, deja_enregistree, question_du_code(ctx.ctx, dernier) if nee is not None else None,
                            numero_apres_le_fait_accompli(ctx.ctx, dernier))
    a_faire = _a_faire_des_refus(toutes_les_refus, executees) if premier else (str(dernier.faits.get("a_faire")) if dernier is not None and (dernier.faits or {}).get("a_faire") else None)
    if not a_faire and faits.get("a_demander_ensemble"):
        a_faire = CONSIGNE_UNE_QUESTION_POUR_LES_DEUX
    if not a_faire and textes.get("a_faire"):
        a_faire = str(textes["a_faire"])  # C6 n° 8 : la relecture, dite par le modèle
    mise_de_cote = getattr(ctx, "mise_de_cote_rendue", None)
    if mise_de_cote and dernier is not None:
        faits["reservation_mise_de_cote"] = en_json(mise_de_cote)
        a_faire = (f"{a_faire}. " if a_faire else "") + ("elle avait demandé aussi la réservation mise de côté des faits : relis-la-lui (jour, heure, nombre de personnes, nom) et demande-lui "
                                                         "si tu la prends, en une seule question ; puis mets ses valeurs dans les cases")
    if dernier is not None and dernier.statut == "INTROUVABLE" and not a_faire:
        # P2 : le code dit qu'il n'y a pas de réservation à ce nom et ce jour, puis la suite : une autre recherche une fois, ensuite l'équipe
        if J.fois(e, moteur.RECHERCHE_SANS_RESULTAT) >= seuil_de_sortie(ctx.configurations, CLE_RESERVATION, DEFAULT_RESERVATION_FOIS_AVANT_LA_SORTIE):
            a_faire = "dis-lui que tu ne trouves pas de réservation et propose de laisser un message à l'équipe ; ne cherche plus"
        else:
            a_faire = "dis-lui qu'il n'y a pas de réservation à ce nom et ce jour ; propose une autre recherche (un autre nom ou un autre jour) ou l'équipe"
    if isinstance(ctx.fiche, dict):
        ctx.fiche[CLE_TEXTES_DU_CODE] = textes
        if "chiffres_exiges" in textes and nee is not None:
            # C6 n° 8 : ce qui prouve que la relecture est entendue (les valeurs exigées, la question du code) ; un « oui » ne vaut accord que pour elle
            etat = PAROLE.etat_du_tour(ctx.fiche)
            etat.total_a_dire = {"jeton": nee.get("jeton"), "texte": textes.get("suffixe"), "exiges": textes["chiffres_exiges"]}
            PAROLE.garder(ctx.fiche, etat)
        if refuse_a_dire(dernier):  # C5 : le modèle se tait, le code le relance avec le refus (jamais une phrase de secours)
            poser_le_fait_bloquant(ctx.fiche, tour, METIER_DU_FAIT_BLOQUANT, [{"statut_du_module": dernier.statut, "raison": metier[0]["raison"] if metier else None, "manque": dernier.manque, "faits": faits}])  # la raison : le statut est générique (REFUSEE, DEJA_FAIT), elle dit de quoi il s'agit
        elif operation in OPERATIONS_QUI_ECRIVENT:  # une écriture sans refus remplace le refus posé plus tôt dans ce tour ; une lecture ou une question ne touche à rien (même fiche, même clé que la commande)
            poser_le_fait_bloquant(ctx.fiche, tour, METIER_DU_FAIT_BLOQUANT)
    retour = Enveloppe(statut, resultats=resultats, faits=faits, question=question, raison=premier["raison"] if premier else None, a_faire=a_faire, plus=plus).vers_json()
    if jour_a_demander:
        retour[DU.CLE_DU] = {"manque": jour_a_demander}  # le jour à demander, rangé dans le constat caché, jamais dans le retour du modèle
    return retour


def _lecture_apres_le_transfert_rate(retour: dict[str, Any], e: dict[str, Any], ctx: Any) -> dict[str, Any]:
    """Une lecture des places, pas de place pour le grand groupe dont le transfert d'abord a raté : la même demande à rappeler que la fiche (``_refus_du_metier``), et sa consigne seule. Tout autre
    retour de lecture passe tel quel (troisième audit des suites V-7, 03/12 14 h 37 : aucune reprise annoncée)."""
    if retour.get("raison") == "grand_groupe_sans_place" and _rappel_apres_le_transfert_rate(ctx, e):
        return {**retour, "a_faire": consignes.consigne(consignes.A_FAIRE_DE_LA_DEMANDE_A_RAPPELER)}
    return retour


def _rappel_apres_le_transfert_rate(ctx: Any, e: dict[str, Any]) -> bool:
    """Après un transfert d'abord raté (``grand_groupe_sans_reponse``), sans place : la demande à rappeler est écrite (la même écriture que la fin d'appel, une entrée par demande distincte). ``True``
    si elle est écrite AVEC un numéro : le modèle dit qu'elle est notée et que l'établissement rappelle ; sinon la consigne du refus reste (un message à l'équipe), « l'établissement rappelle » n'étant pas
    un fait (D2-36). ⛔ Ne lève jamais."""
    if not e.get(moteur.GRAND_GROUPE_SANS_REPONSE):
        return False
    try:
        demande = SimpleNamespace(fiche=getattr(ctx, "fiche", None), appel=getattr(ctx, "appel", None) or {}, etat=e, organization_id=getattr(ctx, "organization_id", None))
        return _transmettre_la_demande_a_l_equipe(demande, {**_la_demande_en_cours(e), "precision": "personne n'a décroché au transfert"}, apres_un_transfert_rate=True)
    except Exception as erreur:  # noqa: BLE001 -- une trace n'est jamais une raison de couper l'appel
        logger.error(f"[.mark] Reservation: callback request after the failed transfer not written: {type(erreur).__name__}")
        return False


def _la_demande_en_cours(e: dict[str, Any]) -> dict[str, Any]:
    """Ce qui a été dit de la demande du grand groupe : le brouillon d'une réservation à créer ; famille de F18, le changement d'une réservation qui existe (sa ``modification``, sur ce que les
    gestes ont retenu de la réservation visée : le jour et le nom gardés), pour qu'une demande à rappeler née d'un changement ne soit jamais écrite vide (P8)."""
    b = e.get("brouillon") or {}
    if any(b.get(k) for k in ("personnes", "jour", "heure", "prenom")):
        return {"jour": b.get("jour"), "heure": b.get("heure"), "personnes": lire_un_entier(b.get("personnes")), "prenom": b.get("prenom"), "telephone": b.get("telephone_dit")}
    m, visee = e.get("modification") or {}, e.get(etat_pour_le_modele.CLE_VISEE) or {}
    return {"jour": m.get("jour") or visee.get("quand_dit"), "heure": m.get("heure"), "personnes": lire_un_entier(m.get("personnes", visee.get("personnes"))),
            "prenom": m.get("prenom") or visee.get("prenom"), "telephone": None, "reservation": e.get("cible")}


def refuse_a_dire(dernier: Any) -> bool:
    """Le dernier retour du module est un refus que le modèle doit dire : un refus ou un introuvable, la capacité non réglée. Rien pour le reste."""
    if dernier is None:
        return False
    return (dernier.statut in ("REFUSEE", "INTROUVABLE")
            or (dernier.statut == "DEJA_FAIT" and (dernier.faits or {}).get("raison") == "deja_une_reservation_dans_cet_appel" and bool((dernier.faits or {}).get("en_plus_de_la_premiere")))
            or (dernier.statut == "INCOMPLETE" and dernier.manque == "capacite"))


# --------------------------------------------------------------------------- l'issue de l'appel (C10), posée par l'opération qui la fait


code_de_l_issue = ISSUES.code_de_l_issue  # le mécanisme est commun aux métiers (G2)
poser_l_issue = ISSUES.poser_l_issue


def issue_de_fin_d_appel(fiche_de_l_appel: Any) -> str | None:
    """L'appel finit avec une réservation commencée, ni enregistrée ni retrouvée, et aucune issue posée : ``reservation_abandonnee`` (son code réglé)."""
    transmettre_la_mise_de_cote_gardee(fiche_de_l_appel)  # 03/12 02 h 36 (k) : le geste de fin d'appel de la réservation, joué par le même crochet que l'issue (jamais l'issue elle-même)
    transmettre_le_transfert_d_abord_sans_suite(fiche_de_l_appel)  # second audit V-7 (2) : le client a raccroché pendant l'attente du transfert
    # second audit V-7 (2) : un transfert qui a abouti (une personne a décroché) n'est jamais un abandon : l'appel finit « transféré » (la raison de fin du moteur), aucune issue d'abandon
    return ISSUES.issue_de_fin_d_appel(fiche_de_l_appel, CLE_ISSUES_REGLEES, "reservation_abandonnee",
                                       lambda f: moteur.reservation_commencee(f.get(moteur.CLE) or {}) and not _un_transfert_a_decroche(f))


def _un_transfert_a_decroche(fiche_de_l_appel: Any) -> bool:
    """Une personne a décroché à un transfert de cet appel (``transferts_humains``, issue ``decroche``)."""
    entrees = fiche_de_l_appel.get(CLE_TRANSFERTS) if isinstance(fiche_de_l_appel, dict) else None
    return isinstance(entrees, list) and any(isinstance(e, dict) and e.get("issue") == "decroche" for e in entrees)


def transmettre_le_transfert_d_abord_sans_suite(fiche_de_l_appel: Any) -> bool:
    """Second audit V-7 (2), à la fin de l'appel : le transfert d'un grand groupe a été demandé (``transfert_d_abord_demande``) et ne s'est ni terminé en échec (la marque est alors consommée, la
    reprise a pris la suite) ni abouti : le client a raccroché pendant l'attente. Rien n'est réservé : la demande est écrite pour l'équipe (la liste des rappels, avec ce qui a été dit), une seule
    fois (la marque est retirée). ⛔ Ne lève jamais. ``True`` si elle a été écrite."""
    try:
        e = fiche_de_l_appel.get(moteur.CLE) if isinstance(fiche_de_l_appel, dict) else None
        marque = e.pop(moteur.TRANSFERT_D_ABORD_DEMANDE, None) if isinstance(e, dict) else None
        if not marque or _un_transfert_a_decroche(fiche_de_l_appel):
            return False
        ctx = SimpleNamespace(fiche=fiche_de_l_appel, appel={"caller_number": marque} if isinstance(marque, str) else {}, etat=e, organization_id=None)   # la marque garde le numéro de la ligne (suites V-7, point 1)
        return _transmettre_la_demande_a_l_equipe(ctx, {**_la_demande_en_cours(e), "precision": "a raccroché pendant l'attente du transfert"}, a_la_fin=True)
    except Exception as erreur:  # noqa: BLE001 -- la fin de l'appel ne casse jamais
        logger.error(f"[.mark] Reservation: waiting-for-transfer request not passed to the team: {type(erreur).__name__}")
        return False


def _poser_l_issue_de_la_fiche(ctx: Any, operations: list[tuple[str, Resultat]]) -> None:
    for op, r in operations:
        if op == "reserver" and r.statut == "ENREGISTREE":
            poser_l_issue(ctx, "reservation_enregistree")
        elif op == "modifier" and r.statut == "OK" and not r.manque:
            poser_l_issue(ctx, "reservation_modifiee")
        elif op == "annuler" and r.statut == "OK" and not r.manque:
            poser_l_issue(ctx, "reservation_annulee")


async def _retirer_le_rappel_du_jour(ctx: Any, source: Any, operations: list[tuple[str, Resultat]]) -> None:
    """F19 (Q-N6, en attendant Pierre ; resserré le 04/12 02 h 44) : la demande à rappeler de CE jour laissée par le transfert raté d'un grand groupe (``APRES_UN_TRANSFERT_RATE``) est retirée par
    une réservation PRISE dans cet appel, ou par le changement de LA réservation que la demande visait (``RESERVATION_DE_LA_DEMANDE``) ; le changement d'une AUTRE réservation du même jour ne la
    retire pas. Une seule trace pour l'équipe. Les jours sont relus par la source (au fuseau du lieu) ; un jour qui ne se lit pas d'une seule façon garde son rappel (zéro faux sûr). Les autres
    demandes (une réservation de plus, une mise de côté) ne sont jamais retirées. ⛔ Ne lève jamais."""
    try:
        liste = ctx.fiche.get(CLE_RAPPEL) if isinstance(ctx.fiche, dict) else None
        prises = [(None, r) for op, r in operations if op == "reserver" and r.statut == "ENREGISTREE"]
        prises += [(str((r.faits or {}).get("numero")), r) for op, r in operations if op == "modifier" and r.statut == "OK" and not r.manque]
        if not isinstance(liste, list) or not prises or not any(isinstance(x, dict) and x.get(APRES_UN_TRANSFERT_RATE) for x in liste):
            return

        async def jour_lu(texte: Any) -> Any:
            if not texte:
                return None
            lu = await source.resoudre_une_date(str(texte), None)
            return jour_de(lu) if lu.statut in ("RETENU", "INCOMPLETE") else None

        jours = [(numero, j) for numero, r in prises if (j := await jour_lu((r.faits or {}).get("jour_dit")))]

        async def retiree(x: Any) -> bool:
            if not (isinstance(x, dict) and x.get(APRES_UN_TRANSFERT_RATE) and x.get("origine") == ORIGINE_RESERVATION):
                return False
            jour = await jour_lu(x.get(JOUR_DE_LA_DEMANDE))
            return any(j == jour and (numero is None or numero == x.get(RESERVATION_DE_LA_DEMANDE)) for numero, j in jours)

        liste[:] = [x for x in liste if not await retiree(x)]
    except Exception as erreur:  # noqa: BLE001 -- une trace n'est jamais une raison de couper l'appel
        logger.error(f"[.mark] Reservation: callback request of the booked day not removed: {type(erreur).__name__}")


async def _dire_au_flux(ctx: Any, source: Any, operations: list[tuple[str, Resultat]]) -> None:
    """Ce que le portail apprend en direct, et le SMS : ``source.apres_le_geste`` (inchangé, D18). Une panne ne casse jamais l'appel (R1)."""
    for op, r in operations:
        geste = GESTES_DE_LA_SOURCE.get(op)
        if geste is not None and r.statut in ("ENREGISTREE", "OK") and not r.manque:
            try:
                await source.apres_le_geste(geste, r, ctx)
            except Exception as erreur:  # noqa: BLE001
                logger.error(f"[.mark] Reservation {geste}: live feed not written: {type(erreur).__name__}")


def _mesurer(fiche_de_l_appel: Any, operations: list[tuple[str, Resultat]]) -> None:
    for op, r in operations:
        mesures_du_module.de_la_reservation(fiche_de_l_appel, op, {"statut": r.statut, "faits": r.faits})


def _noter_le_temps_du_code(ctx: Any, outil: str, debut: float) -> None:
    """Lot 5 (L05-12) : le temps de l'exécution de la fiche, base comprise, rangé dans la fiche de l'appel avec son tour. ⛔ Ne lève jamais."""
    try:
        if isinstance(ctx.fiche, dict):
            from api.services.workflow.fiche_au_fil_de_leau import CLE_TOUR

            ctx.fiche.setdefault(CLE_MESURES_DU_CODE, []).append({"tour": ctx.fiche.get(CLE_TOUR), "outil": outil, "ms": round((time.perf_counter() - debut) * 1000, 1)})
    except Exception as erreur:  # noqa: BLE001
        logger.debug(f"[.mark] réservation : temps du code non noté : {type(erreur).__name__}")


async def executer(action: Any, arguments: dict[str, Any], ctx: Any, delai_s: float) -> dict[str, Any]:
    debut = time.perf_counter()
    try:
        return await _executer(action, arguments, ctx)
    finally:
        _ranger_ce_que_le_tour_a_pose(ctx)
        _noter_le_temps_du_code(ctx, getattr(action, "nom", "?"), debut)


def _ranger_ce_que_le_tour_a_pose(ctx: Any) -> None:
    """Suites V-7 (audit 03/12, points 1 et 2) : à la fin du tour, ``transfert`` (lu par le seul moteur pendant le tour) ne reste pas dans l'état gardé de la réservation ; et la marque « transfert d'abord »
    garde le numéro de la ligne d'où le client appelle (la fin de l'appel n'a plus l'appel : la demande à rappeler le reprend), comme la mise de côté (``LIGNE_DE_RAPPEL``). ⛔ Ne lève jamais."""
    try:
        e = moteur.etat_du_dossier(ctx.fiche)
        e.pop("transfert", None)
        if e.get(moteur.TRANSFERT_D_ABORD_DEMANDE) is True and (ligne := numero_e164((ctx.appel or {}).get("caller_number"))):
            e[moteur.TRANSFERT_D_ABORD_DEMANDE] = ligne
    except Exception as erreur:  # noqa: BLE001 -- une trace n'est jamais une raison de couper l'appel
        logger.warning(f"[.mark] Reservation: end-of-turn state not tidied: {type(erreur).__name__}")


async def _executer(action: Any, arguments: dict[str, Any], ctx: Any) -> dict[str, Any]:
    e = moteur.etat_du_dossier(ctx.fiche)
    appelant = moteur.Appelant(numero_e164((ctx.appel or {}).get("caller_number")), str(ctx.run_id) if getattr(ctx, "run_id", None) else None)
    e["numero_affiche"] = bool(appelant.telephone_affiche)
    e["transfert"] = etat_du_transfert(ctx)   # V-7 : ``possible``, ``echoue`` (personne n'a décroché) ou ``impossible`` : ce que le moteur sait du transfert pour un grand groupe
    try:
        async with registre_des_sources.ouvrir((ctx.reglages or {}).get(SOURCE_DE_L_OUTIL), ctx) as source:
            if action.nom == "lire":
                return _lecture_apres_le_transfert_rate(await lire(source, e, dict(arguments or {})), e, ctx)
            if action.nom == "fiche":
                if isinstance(ctx.fiche, dict) and isinstance((ctx.reglages or {}).get(REGLAGE_DES_ISSUES), dict):
                    ctx.fiche[CLE_ISSUES_REGLEES] = dict(ctx.reglages[REGLAGE_DES_ISSUES])
                contexte = SimpleNamespace(source=source, etat=e, appelant=appelant, fiche=ctx.fiche, appel=ctx.appel, ctx=ctx, operations=[],
                                           run_id=getattr(ctx, "run_id", None), organization_id=getattr(ctx, "organization_id", None),
                                           reglages=getattr(ctx, "reglages", None), configurations=getattr(ctx, "configurations", None),
                                           phrase_du_code=getattr(ctx, "phrase_du_code", None))
                vu_avant = DU.ce_qui_se_voit(e)
                retour = await executer_la_fiche_de_reservation(dict(arguments or {}), contexte)
                retour = DU.constater(retour, vu_avant, e, valeur_du_manque, seuil_de_sortie(contexte.configurations, CLE_RESERVATION_BOUCLE, DEFAULT_RESERVATION_BOUCLE_FOIS_AVANT_LA_SORTIE))  # B2 : ce qui est dû, comme la commande (même faute, même traitement)
                _poser_l_issue_de_la_fiche(ctx, contexte.operations)
                await _retirer_le_rappel_du_jour(ctx, source, contexte.operations)
                await _dire_au_flux(ctx, source, contexte.operations)
                _mesurer(ctx.fiche, contexte.operations)
                return avec_le_fait_du_numero_affiche(retour, appelant.telephone_affiche)
    except Exception as erreur:  # noqa: BLE001 -- R1 : au journal, l'outil dit « indisponible », l'appel continue
        logger.error(f"[.mark] Reservation tool {action.nom} failed: {type(erreur).__name__}")
        mesures_du_module.de_la_reservation(ctx.fiche, action.nom, {"statut": "INDISPONIBLE", "faits": {}})
        return Enveloppe("REJETEE", raison="rien_a_faire", faits={"indisponible": True}).vers_json()
    return Enveloppe("REJETEE", raison="operation_inconnue").vers_json()
