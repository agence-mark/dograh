"""[.mark] Mécanisme commun : les gestes de la réservation par capacité (lot 8, E-48).

Chaque geste prend la SOURCE (la capacité vraie), l'état de la réservation en cours (dans la fiche de l'appel) et rend un ``Resultat`` fermé
(statut, faits, manque ; jamais de texte : lot 7b-C7). Le modèle choisit comment le dire ; le code tient les faits :

- un manque à la fois (personnes, jour, heure, nom, numéro) ; rien de ce qui a été dit n'est perdu ;
- les jours et heures sont calculés par le code, jamais par le modèle (``resoudre_une_date``) ;
- le créneau demandé est vérifié contre les disponibilités ; sinon les plus proches sont proposées, jamais inventées ;
- on ne réserve, ne change et n'annule qu'après une RELECTURE que l'appelant a confirmée (le jeton lie la confirmation à ce qui a été relu :
  un changement depuis la relecture invalide la confirmation) ; l'annulation se fait en deux temps ;
- la place est revérifiée par la source à l'enregistrement : elle peut refuser alors même que la relecture était bonne.
"""

from __future__ import annotations

from api.services.actions_communes import conversation as CONV
from api.services.actions_communes import du as DU
import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from api.services.actions_communes import journal_du_dit as J
from api.db.bases_clients import dates_futures
from api.services.actions_communes.resultat import Resultat, avec_numero_affiche, avec_numeros_retenus
from api.services.mots_dits import heure_en_lettres, nombre_en_lettres
from api.services.reservation.source import Source

CLE = "reservation_etat"
NOTE_MAX = 200
# V-7 (audit, 03/12) : les deux marques du transfert d'un grand groupe dans l'état de la réservation. La première est posée quand le transfert d'abord est demandé ; le gestionnaire de transfert la
# lit à l'échec, ne pose ni rappel ni consigne de rappel, et pose la seconde (« personne n'a décroché à ce transfert »), que la reprise lit.
TRANSFERT_D_ABORD_DEMANDE = "transfert_d_abord_demande"
GRAND_GROUPE_SANS_REPONSE = "grand_groupe_sans_reponse"


@dataclass(frozen=True)
class Appelant:
    """Ce que le code sait de l'appelant : le numéro qui s'affiche (E.164, ``None`` s'il est masqué) et l'identifiant de l'appel."""

    telephone_affiche: str | None = None
    appel_id: str | None = None


def etat_du_dossier(fiche: dict | None) -> dict[str, Any]:
    """L'état de la réservation en cours, dans la fiche de l'appel (créé au premier besoin). Sans fiche : un état jetable."""
    if not isinstance(fiche, dict):
        return {}
    existant = fiche.get(CLE)
    if not isinstance(existant, dict):
        existant = fiche[CLE] = {}
    return existant


def reservation_commencee(etat: dict[str, Any]) -> bool:
    """Un morceau de la réservation est dit (personnes, jour, heure, nom) et rien n'est enregistré ni retrouvé : une réservation commencée."""
    b = etat.get("brouillon") or {}
    return bool(any(b.get(k) for k in ("personnes", "jour", "heure", "prenom")) and not etat.get("derniere") and not etat.get("cible"))


def reservation_existante(etat: dict[str, Any]) -> bool:
    """Une réservation enregistrée dans l'appel ou retrouvée, pas annulée."""
    cible = etat.get("cible")
    return bool(cible and cible not in (etat.get("annulees") or []))


def reservation_de_l_appel(etat: dict[str, Any]) -> str | None:
    """R01 : le numéro de la réservation enregistrée dans CET appel (une seule par appel, E30), annulée ou non ; ``None`` sinon."""
    return etat.get("derniere") or None


def seconde_reservation_refusee(numero: str, **demande: Any) -> Resultat:
    """Décision de Pierre 02/12 21 h 45 (02-reservation, seconde réservation sans annulation) : « et aussi dimanche » (case ``en_plus_de_la_premiere``) est une réservation DE PLUS ; une seule
    vivante par appel (RI2), la première reste intacte. ``demande`` : ce que la personne demande en plus (jour, heure, personnes, prénom, précision), donné au modèle et écrit pour l'équipe par la porte."""
    faits: dict[str, Any] = {"reservation": numero, "raison": "deja_une_reservation_dans_cet_appel", "en_plus_de_la_premiere": True}
    if any(v not in (None, "") for v in demande.values()):
        faits["demande"] = {k: v for k, v in demande.items() if v not in (None, "")}
    return _r("DEJA_FAIT", faits)  # la porte range le refus en fait (``transmise_a_l_equipe``) ; le modèle le dit


def en_plus_sans_valeur() -> Resultat:
    """« Et aussi une autre table » (case ``en_plus_de_la_premiere``) sans jour, heure ni personnes : la première est gardée, il manque de quoi demander la réservation de plus ; un fait, jamais le silence."""
    return _r("INCOMPLETE", {"en_plus_de_la_premiere": True}, "jour_heure_personnes")


def annulee_dans_l_appel(etat: dict[str, Any]) -> bool:
    """R-2 (02/12, case 17, étendu le 02/12 21 h 15) : plus aucune réservation VIVANTE dans cet appel et celle qu'il visait (la sienne, ou une d'un autre appel retrouvée) a été annulée ici :
    une nouvelle se prend (RI2 : une seule VIVANTE par appel)."""
    annulees = etat.get("annulees") or []
    derniere = reservation_de_l_appel(etat)
    if derniere and derniere not in annulees:
        return False
    return bool((derniere and derniere in annulees) or (etat.get("cible") and etat["cible"] in annulees))


def _repartir_apres_l_annulation(etat: dict[str, Any]) -> None:
    """R-2 : la nouvelle réservation repart d'une page propre ; ``annulees`` garde l'ancienne morte pour toujours (une annulée ne revit jamais, RI5)."""
    for cle in ("derniere", "cible", "modification", "lecture_modification", "annulation", "recherche"):
        etat.pop(cle, None)


def _r(statut: str, faits: dict | None = None, manque: str | None = None) -> Resultat:
    """Le retour d'un geste : un statut, des faits, ce qui manque ; jamais de texte (lot 7b-C7, B7 : le modèle formule)."""
    return Resultat(statut, faits or {}, "", manque)


def _empreinte(*morceaux: Any) -> str:
    return hashlib.sha256(json.dumps(morceaux, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def personnes_dites(n: int) -> str:
    return f"{nombre_en_lettres(n)} personne" + ("s" if n > 1 else "")


def _heure_dite(debut: datetime) -> str:
    return heure_en_lettres(debut.hour, debut.minute)


def _creneaux_choisis(creneaux: list[dict], souhaite: datetime | None, n: int = 5) -> list[dict]:
    """Au plus ``n`` créneaux à proposer : les plus proches de l'heure souhaitée, sinon le premier de chaque heure."""
    if souhaite is not None:
        proches = sorted(creneaux, key=lambda c: (abs((c["debut"] - souhaite).total_seconds()), c["debut"]))[:3]
        choisis = sorted(proches, key=lambda c: c["debut"])
    else:
        vus: set[tuple[int, int]] = set()
        choisis = []
        for c in creneaux:
            cle = (c["debut"].day, c["debut"].hour)
            if cle not in vus:
                vus.add(cle)
                choisis.append(c)
        choisis = choisis[:n]
    return choisis


# SA-18 (C14) : une partie de la journée dite sans heure (« samedi soir ») : les heures de début qu'elle couvre. Ce sont des mots de la langue.
_PARTIES_DU_JOUR = (
    ("après-midi", (13, 19)), ("apres-midi", (13, 19)), ("midi", (11, 15)), ("matin", (0, 12)), ("soir", (17, 24)),
)


def _partie_du_jour(*textes: str | None) -> tuple[str, tuple[int, int]] | None:
    """La partie de la journée nommée dans ces textes (« soir », « midi »…), avec ses heures, ou ``None``. Une heure précise l'emporte : sans effet."""
    dit = " ".join(t for t in textes if t).casefold()
    return next(((mot, heures) for mot, heures in _PARTIES_DU_JOUR if mot in dit), None)


async def _grand_groupe(source: Source, personnes: int) -> dict[str, Any] | None:
    """V-7 (remplace RE-5) : ``{seuil, passer_d_abord}`` quand ``personnes`` dépasse le seuil réglé du grand groupe, dit dès que le nombre est dit (avant le jour et l'heure) ; ``None`` : un
    groupe comme les autres. Une source qui ne le sait pas n'a pas de grand groupe. Jamais un refus : ce que le grand groupe change est dit plus bas."""
    savoir = getattr(source, "grand_groupe", None)
    return await savoir(personnes) if savoir is not None else None


def _refus_du_grand_groupe(detail: str, etat: dict[str, Any]) -> Resultat:
    """Le grand groupe n'est pas pris par l'agent seul : ``transfert_d_abord`` (réglage « passer d'abord par une personne » allumé) ou ``grand_groupe_sans_place`` (pas de place). Le fait ``transfert``
    (``possible`` ou non) dit si l'établissement peut lui être passé (``actions_communes/transfert.py``, posé par la porte) ; la porte en tire la consigne (``lire.a_faire_du_refus``)."""
    transfert = "possible" if etat.get("transfert") == "possible" else "impossible"
    return _r("REFUSEE", {"raison": "autre", "detail": detail, "transfert": transfert})


def _a_passer_d_abord(etat: dict[str, Any], grand: dict[str, Any] | None) -> Resultat | None:
    """V-7 : un grand groupe, réglage « passer d'abord par une personne » allumé : le transfert d'abord, rien n'est réservé (``transfert_d_abord_demande`` : le transfert qui suit est celui de CE
    grand groupe, lu par le gestionnaire de transfert). Personne n'a décroché à CE transfert (``grand_groupe_sans_reponse``, posé par le gestionnaire) ou rien à transférer (``impossible`` : ni numéro
    réglé, ni ouverture) : l'agent REPREND l'appel comme pour toute demande. Troisième audit des suites V-7, on simplifie (coordinateur 03/12 14 h 37) : aucune consigne de reprise annoncée à
    l'avance ; c'est le retour du geste qui dit la suite (relecture, heure libre, précision à demander, rappel)."""
    if grand is None or not grand["passer_d_abord"]:
        etat.pop(TRANSFERT_D_ABORD_DEMANDE, None)   # plus un grand groupe à passer : le prochain renvoi raté n'est pas le sien
        return None
    if etat.get("transfert") == "possible":
        etat[TRANSFERT_D_ABORD_DEMANDE] = True
        return _refus_du_grand_groupe("transfert_d_abord", etat)
    return None


def _sans_place(etat: dict[str, Any], grand: dict[str, Any] | None) -> Resultat | None:
    """V-7 : pas de place pour un grand groupe : l'établissement décide (transfert, sinon un message à l'équipe), jamais des horaires proposés ; ``None`` pour un groupe ordinaire."""
    return _refus_du_grand_groupe("grand_groupe_sans_place", etat) if grand is not None else None


def _transfert_a_proposer(etat: dict[str, Any], grand: dict[str, Any] | None) -> bool:
    """Second audit V-7 (1) : le « transfert d'abord » est à proposer (grand groupe, réglage allumé, transfert possible) ; il ne se dit qu'APRÈS les places (``_transfert_apres_les_places``)."""
    return grand is not None and bool(grand["passer_d_abord"]) and etat.get("transfert") == "possible"


async def _aucune_place_du_jour(source: Source, resolu: Resultat, personnes: int, *textes: str | None) -> bool:
    """Second audit V-7 (1) : la journée visée n'a AUCUN créneau pour ``personnes`` (ou aucun dans la partie du jour dite, « samedi soir »). Faux quand le jour n'est pas lu ou que la base ne répond pas
    « OK » (durée non réglée : on ne sait pas, le transfert d'abord reste)."""
    if resolu.statut not in ("RETENU", "INCOMPLETE") or (resolu.statut == "INCOMPLETE" and resolu.manque != "heure"):
        return False
    le_jour = jour_de(resolu)
    if le_jour is None:
        return False
    libres = await source.disponibilites(le_jour, personnes)
    if libres.statut != "OK":
        return False
    creneaux = libres.faits.get("creneaux") or []
    partie = _partie_du_jour(*textes) if "heure_voulue" not in resolu.faits else None
    if partie is not None:
        de, a = partie[1]
        creneaux = [c for c in creneaux if de <= c["debut"].hour < a]
    return not creneaux


async def _transfert_apres_les_places(source: Source, etat: dict[str, Any], grand: dict[str, Any] | None, resolu: Resultat | None, personnes: int, *textes: str | None) -> Resultat:
    """Second audit V-7 (1) : le transfert d'abord, SAUF s'il n'y a aucune place dans la journée : le chemin « pas de place » (le transfert qui suit est alors un transfert ordinaire : raté, il laisse
    sa demande à rappeler, jamais « je prends votre réservation » ensuite). Jour pas encore lu : le transfert d'abord, comme avant."""
    if resolu is not None and await _aucune_place_du_jour(source, resolu, personnes, *textes):
        etat.pop(TRANSFERT_D_ABORD_DEMANDE, None)
        return _refus_du_grand_groupe("grand_groupe_sans_place", etat)
    if resolu is not None and (autres := await _autres_horaires_si_l_heure_est_prise(source, resolu, personnes)) is not None:
        etat.pop(TRANSFERT_D_ABORD_DEMANDE, None)   # Pierre 03/12 : l'heure libre la plus proche d'abord ; le transfert qui suit (client qui refuse) est un transfert ordinaire
        return _complet(autres[1], autres[0], etat, grand)
    return _a_passer_d_abord(etat, grand) or _r("INCOMPLETE", manque="jour")


async def _places_du_changement(source: Source, etat: dict[str, Any], grand: dict[str, Any] | None, r: dict[str, Any], changements: dict[str, Any]) -> Resultat | None:
    """F18 (Q-N6, en attendant Pierre ; famille : réglage éteint, allumé, après un transfert raté) : un changement vers un grand groupe lit ses places AVANT la relecture, ses propres tables
    comptées libres (``disponibilites_pour_un_changement``), comme créer (second audit V-7 (1)) : aucune place du jour, le chemin « pas de place » ; l'heure prise, l'horaire libre le plus proche
    (Pierre 03/12) ; la place inconnue (durée non réglée) : le transfert d'abord reste s'il est à proposer (13 h 02). Jamais « Je prends : quatorze, c'est bon ? » puis « pas de place ».
    ``None`` : la relecture suit. Un groupe ordinaire (Q-N6, Pierre 04/12 10 h 19) : la même lecture avant la relecture ; l'heure prise, les horaires libres les plus proches
    (« Cinq à vingt heures, c'est complet, j'ai vingt heures trente, ça vous va ? »), aucun libre du jour, « complet » sans horaire ; une base qui ne répond pas « OK » : la relecture suit,
    la place revérifiée à l'écriture (règle d'avant). Une source qui ne sait pas compter ses tables libres : la règle d'avant."""
    lire = getattr(source, "disponibilites_pour_un_changement", None)
    debut, personnes = changements.get("debut") or r.get("debut"), changements.get("personnes", r.get("personnes"))
    if lire is None or not r.get("numero") or not isinstance(debut, datetime):
        return _a_passer_d_abord(etat, grand)
    # le jour au fuseau du lieu : celui de l'heure dite (résolue à l'heure du lieu), sinon celui de la réservation, relu par la source
    jour = changements["debut"].date() if changements.get("debut") else jour_de(await source.resoudre_une_date(str(r.get("jour_dit") or ""), None))
    if jour is None:
        return _a_passer_d_abord(etat, grand)
    # reprise du 04/12 02 h 44 (moyen 1) : le nombre ne change pas, la durée est celle de la réservation (même capacité que l'écriture, ``modifier_reservation``) ; sinon la règle par taille
    duree = None if "personnes" in changements else r.get("duree_minutes")
    libres = await lire(r["numero"], jour, personnes, duree)
    if libres.statut != "OK":
        if grand is None:
            return None   # groupe ordinaire : la relecture suit, l'écriture revérifie la place (règle d'avant)
        return _a_passer_d_abord(etat, grand) if _transfert_a_proposer(etat, grand) else _suite_du_grand_groupe(etat, grand, libres)
    creneaux = libres.faits.get("creneaux") or []
    if not any(c["debut"] == debut for c in creneaux):
        etat.pop(TRANSFERT_D_ABORD_DEMANDE, None)   # le transfert qui suit (client qui refuse l'horaire, ou pas de place) est un transfert ordinaire
        return (_sans_place(etat, grand) if not creneaux else None) or _complet(creneaux, debut, etat, grand)
    return _a_passer_d_abord(etat, grand)


async def _autres_horaires_si_l_heure_est_prise(source: Source, resolu: Resultat, personnes: int) -> tuple[datetime, list[dict]] | None:
    """Suites V-7 (Pierre 03/12 : « sans place, proposer d'abord l'heure libre la plus proche, puis transférer si le client refuse ») : l'heure dite n'a plus de place mais la journée en a d'autres :
    ``(heure dite, créneaux libres)``. ``None`` : pas d'heure précise dite, l'heure a de la place, la journée n'en a aucune (traité avant) ou la base ne répond pas « OK » : le transfert d'abord reste."""
    if resolu.statut != "RETENU" or not resolu.faits.get("heure_voulue"):
        return None
    le_jour = jour_de(resolu)
    if le_jour is None:
        return None
    libres = await source.disponibilites(le_jour, personnes)
    creneaux = libres.faits.get("creneaux") or [] if libres.statut == "OK" else []
    debut = datetime.fromisoformat(resolu.faits["heure_voulue"])
    return None if not creneaux or any(c["debut"] == debut for c in creneaux) else (debut, creneaux)


def _complet(creneaux: list[dict], debut: datetime, etat: dict[str, Any] | None = None, grand: dict[str, Any] | None = None) -> Resultat:
    """Le créneau demandé n'est pas libre : les plus proches, jamais un créneau inventé ; aucun libre ce jour-là : ``propositions`` vide. Un grand groupe (V-7 (2), Pierre 03/12) : l'horaire libre le plus
    proche est proposé d'abord, comme à tout groupe ; ``grand_groupe`` et ``transfert`` disent à la porte la suite si le client refuse (le transfert, sinon un message à l'équipe)."""
    choisis = _creneaux_choisis(creneaux, debut) if creneaux else []
    faits = {"raison": "autre", "detail": "complet", "propositions": [{"debut": c["debut"], "heure_dite": _heure_dite(c["debut"])} for c in choisis]}
    if grand is not None and choisis:
        faits.update(grand_groupe=True, transfert="possible" if (etat or {}).get("transfert") == "possible" else "impossible")
    return _r("REFUSEE", faits)


def _suite_du_grand_groupe(etat: dict[str, Any], grand: dict[str, Any] | None, r: Resultat) -> Resultat:
    """V-7 : ce que la base rend pour un grand groupe quand la place manque ou que sa durée n'est pas réglée (vingt-cinq : au-delà des durées, jamais « durée manquante »). Des horaires libres :
    ils sont proposés d'abord (``_complet``) ; aucun : l'établissement décide tout de suite (``_sans_place``). Un groupe ordinaire, ou tout autre retour : inchangé."""
    if grand is None:
        return r
    if r.statut == "INCOMPLETE" and r.manque == "duree":
        return _sans_place(etat, grand) or r
    if r.statut == "REFUSEE" and (r.faits or {}).get("detail") in ("complet", "hors_service"):
        if not (r.faits or {}).get("propositions"):
            return _sans_place(etat, grand) or r
        return _r("REFUSEE", {**r.faits, "grand_groupe": True, "transfert": "possible" if etat.get("transfert") == "possible" else "impossible"})
    return r


def doute_leve_sur(brouillon: dict[str, Any], resolu: Resultat) -> None:
    """R02 : un doute sur le jour ou l'heure ne retire que la valeur visée (``resolu.manque``), jamais l'autre : « samedi » reste quand « sept heures »
    est ambigu. Une heure passée ne retire que l'heure."""
    champ = resolu.manque if resolu.manque in ("jour", "heure") else ("heure" if resolu.statut == "ARGUMENT_INVALIDE" else None)
    if champ is not None and resolu.statut in ("AMBIGU", "INTROUVABLE", "ARGUMENT_INVALIDE"):
        brouillon.pop(champ, None)


def jours_possibles(resolu: Resultat) -> list[str]:
    """F5 (lot 7b-C7) : les jours qu'un jour ambigu (« jeudi ») peut vouloir dire, dits (``jour_dit`` des candidats de la source) ; vide sans doute sur le jour."""
    candidats = resolu.faits.get("candidats") if resolu.statut == "AMBIGU" and resolu.manque == "jour" else None
    return [str(c["jour_dit"]) for c in candidats or [] if isinstance(c, dict) and c.get("jour_dit")]


def _le_doute(resolu: Resultat) -> Resultat:
    """Le doute de la source rendu par un geste : ses faits, plus les jours possibles dits (F5 : le modèle les dit, « ce jeudi ou le suivant ? ») ; ``candidats``, avec leurs
    dates, reste caché par la porte (``FAITS_GARDES_PAR_LA_RESERVATION``). Jamais le texte de la source."""
    dits = jours_possibles(resolu)
    return _r(resolu.statut, {**resolu.faits, "jours_possibles": dits} if dits else resolu.faits, resolu.manque)


def jour_de(resolu: Resultat) -> date | None:
    jour = resolu.faits.get("jour") or (resolu.faits.get("heure_voulue") or "")[:10]
    try:
        return date.fromisoformat(jour)
    except ValueError:
        return None


# --------------------------------------------------------------------------- #
# disponibilites
# --------------------------------------------------------------------------- #


async def disponibilites(source: Source, etat: dict[str, Any], jour: str | None, personnes: int | None, heure: str | None = None) -> Resultat:
    """Les créneaux libres d'un jour pour un nombre de personnes. Avec ``heure``, les trois plus proches de cette heure ; sans, le premier de chaque heure.
    Rien n'est réservé. Complet : ``faits.complet`` vrai, aucun créneau inventé."""
    if not isinstance(personnes, int) or isinstance(personnes, bool) or personnes < 1:
        return _r("INCOMPLETE", manque="personnes")
    grand = await _grand_groupe(source, personnes)
    differe = _transfert_a_proposer(etat, grand)   # second audit V-7 (1) : le transfert d'abord se dit après les places
    if not differe and (refus := _a_passer_d_abord(etat, grand)) is not None:
        return refus
    if not jour:
        return await _transfert_apres_les_places(source, etat, grand, None, personnes) if differe else _r("INCOMPLETE", manque="jour")
    dates_futures.retenir_le_moment(etat, jour)
    resolu = await source.resoudre_une_date(jour, dates_futures.heure_avec_le_moment(etat, heure))
    if differe:
        return await _transfert_apres_les_places(source, etat, grand, resolu, personnes, jour, heure)
    if resolu.statut not in ("RETENU", "INCOMPLETE") or (resolu.statut == "INCOMPLETE" and resolu.manque != "heure"):
        return _le_doute(resolu)
    le_jour = jour_de(resolu)
    if le_jour is None:
        return _r("INTROUVABLE", manque="jour")
    libres = await source.disponibilites(le_jour, personnes)
    if libres.statut != "OK":
        return _suite_du_grand_groupe(etat, grand, libres)
    creneaux = libres.faits.get("creneaux") or []
    if not creneaux:
        return _sans_place(etat, grand) or _r("OK", {"jour": le_jour.isoformat(), "creneaux": [], "complet": True})
    partie = _partie_du_jour(jour, heure) if "heure_voulue" not in resolu.faits else None
    if partie is not None:
        # « samedi soir » : seuls les créneaux de ce moment-là sont proposés, jamais ceux du midi.
        mot, (de, a) = partie
        dans_la_partie = [c for c in creneaux if de <= c["debut"].hour < a]
        if not dans_la_partie:
            faits = {"jour": le_jour.isoformat(), "creneaux": [], "complet": True, "partie": mot}
            return _sans_place(etat, grand) or _r("OK", faits)
        creneaux = dans_la_partie
    souhaite = datetime.fromisoformat(resolu.faits["heure_voulue"]) if resolu.faits.get("heure_voulue") else None
    choisis = _creneaux_choisis(creneaux, souhaite)
    faits = {"jour": le_jour.isoformat(), "creneaux": [{"debut": c["debut"], "heure_dite": _heure_dite(c["debut"])} for c in choisis], "complet": False}
    return _r("OK", faits)


# --------------------------------------------------------------------------- #
# reserver
# --------------------------------------------------------------------------- #


async def reserver(source: Source, etat: dict[str, Any], appelant: Appelant, **gestes: Any) -> Resultat:
    """Le geste, puis le numéro dicté et RETENU dans cet appel (même mécanisme que la commande : ``avec_numeros_retenus``, ``numero_retenu_dit``). Le numéro
    qui s'affiche n'est jamais relu ; un numéro déjà dit n'est pas redit tant qu'il ne change pas.

    M98 : quand le numéro gardé est celui qui s'affiche, il est porté dans les faits (``numero_affiche_dit``). C6 n° 8 (Q2 = A) : la porte dit alors, après la relecture
    du modèle, la question réglée du numéro gardé, seule question, à la fin ; un numéro dicté est relu par la question réglée du numéro dicté (DC10). Reprise R4 de C6 (comme la
    commande, n° 10) : le numéro dicté est aussi porté jusqu'à l'enregistrement ; DC10 éteint, la porte dit le motif ``numero_retenu`` après le fait accompli du modèle."""
    deja = reservation_de_l_appel(etat)
    if annulee_dans_l_appel(etat):
        _repartir_apres_l_annulation(etat)  # R-2 (case 17) : annulée dans l'appel, la nouvelle se prend, relecture et « oui » comme toute réservation
    elif deja:
        # R01 : « on sera cinq » après l'enregistrement ne crée jamais une seconde table : un changement passe par modifier
        return _r("DEJA_FAIT", {"reservation": deja, "raison": "deja_une_reservation_dans_cet_appel"}, manque="modification")
    # le même brouillon que celui de ``_reserver``, gardé ici : l'enregistrement le retire de l'état, ce dernier ne dit donc plus quel numéro a été dicté ; seul celui-ci le dit
    brouillon = etat.setdefault("brouillon", {})
    r = await _reserver(source, etat, appelant, **gestes)
    if appelant.telephone_affiche and vers_e164(brouillon.get("telephone_dit") or appelant.telephone_affiche) == appelant.telephone_affiche:
        r = avec_numero_affiche(r, appelant.telephone_affiche)
    if r.statut == "ENREGISTREE":
        dicte = vers_e164(brouillon["telephone_dit"]) if brouillon.get("telephone_dit") else None
        return avec_numeros_retenus(r, dicte) if dicte and dicte != appelant.telephone_affiche else r
    numero = vers_e164(gestes["telephone"]) if gestes.get("telephone") else None
    if r.statut == "DEJA_FAIT" or not numero or brouillon.get("telephone_dit") != gestes.get("telephone"):
        return r
    if numero == appelant.telephone_affiche or brouillon.get("numero_dit") == numero:
        return r
    brouillon["numero_dit"] = numero
    return avec_numeros_retenus(r, numero)


async def _reserver(
    source: Source, etat: dict[str, Any], appelant: Appelant, *, jour: str | None = None, heure: str | None = None, personnes: int | None = None,
    prenom: str | None = None, telephone: str | None = None, note: str | None = None, confirmer: bool = False,
) -> Resultat:
    """Conduit une réservation jusqu'à son enregistrement, UN manque à la fois : personnes, jour, heure, nom, numéro (jamais redemandé quand il
    s'affiche), puis la RELECTURE. L'enregistrement n'a lieu que sur ``confirmer`` après une relecture valide ; la place est revérifiée par la
    source. Tout ce qui a été dit est gardé d'un appel du geste au suivant. C6 n° 8 (décision d'Evan 25/11 9 h 30) : la relecture rend des FAITS (personnes, quand, heure,
    prénom) ; le modèle la dit avec ses mots, le code n'en compose aucune phrase."""
    b = etat.setdefault("brouillon", {})
    if isinstance(personnes, int) and not isinstance(personnes, bool):
        b["personnes"] = personnes
    if prenom and prenom.strip():
        b["prenom"] = " ".join(prenom.split())[:60]
    if note and note.strip():
        b["note"] = note.strip()[:NOTE_MAX]
    if jour:
        b["jour"] = jour
        b.pop("jour_dit", None)
    if heure:
        b["heure"] = heure
    if jour:
        dates_futures.retenir_le_moment(etat, jour)  # M85 : « vendredi soir » garde le soir pour « huit heures et demie »
    if telephone:
        b["telephone_dit"] = telephone
    if not isinstance(b.get("personnes"), int) or b["personnes"] < 1:
        return _r("INCOMPLETE", manque="personnes")
    grand = await _grand_groupe(source, b["personnes"])
    differe = _transfert_a_proposer(etat, grand)   # second audit V-7 (1) : le transfert d'abord se dit après les places
    if not differe and (refus := _a_passer_d_abord(etat, grand)) is not None:
        return refus
    if not b.get("jour"):
        return await _transfert_apres_les_places(source, etat, grand, None, b["personnes"]) if differe else _r("INCOMPLETE", manque="jour")
    resolu = await source.resoudre_une_date(b["jour"], dates_futures.heure_avec_le_moment(etat, b.get("heure")))
    if resolu.faits.get("jour_dit"):
        b["jour_dit"] = resolu.faits["jour_dit"]  # l'état le montre sans requête (``etat_pour_le_modele``)
    else:
        b.pop("jour_dit", None)
    if differe:
        return await _transfert_apres_les_places(source, etat, grand, resolu, b["personnes"], b["jour"], b.get("heure"))
    if resolu.statut != "RETENU":
        doute_leve_sur(b, resolu)
        return _le_doute(resolu)
    debut = datetime.fromisoformat(resolu.faits["heure_voulue"])
    quand_dit = f"{resolu.faits['jour_dit']} à {resolu.faits['heure_dite']}"
    if not b.get("prenom"):
        return _r("INCOMPLETE", manque="prenom")
    numero = b.get("telephone_dit") or appelant.telephone_affiche
    if not numero:
        return _r("INCOMPLETE", manque="telephone")
    numero_e164 = vers_e164(numero)
    if numero_e164 is None:
        b.pop("telephone_dit", None)
        return _r("ARGUMENT_INVALIDE", {"numero_illisible": True}, manque="telephone")
    # le créneau demandé est-il libre ? sinon les plus proches, jamais un créneau inventé
    libres = await source.disponibilites(debut.date(), b["personnes"])
    if libres.statut != "OK":
        return _suite_du_grand_groupe(etat, grand, libres)
    creneaux = libres.faits.get("creneaux") or []
    if not any(c["debut"] == debut for c in creneaux):
        return _sans_place(etat, grand) if grand is not None and not creneaux else _complet(creneaux, debut, etat, grand)
    empreinte = _empreinte(b["personnes"], debut.isoformat(), b["prenom"], numero_e164, b.get("note"))
    relue = etat.get("lecture")
    if not confirmer and relue and relue.get("empreinte") == empreinte:
        # M106/M107 : ``reserver`` rappelé sans rien de nouveau pendant la relecture (une question de la personne) : rien n'est redit, la parole
        # revient au modèle avec les faits pour qu'il lui réponde ; la relecture reste valable et un « oui » ensuite enregistre.
        return _r(
            "INCOMPLETE", {"a_confirmer": True, "relecture_deja_dite": True, "rien_de_nouveau": True, "personnes": b["personnes"], "quand": quand_dit,
                           "prenom": b["prenom"]}, "reponse_a_la_relecture",
        )
    if not (confirmer and relue and relue.get("empreinte") == empreinte):
        etat["lecture"] = {"empreinte": empreinte, "jeton": uuid.uuid4().hex}
        faits = {"a_confirmer": True, "personnes": b["personnes"], "quand": quand_dit, "heure": resolu.faits["heure_dite"], "prenom": b["prenom"]}
        return _r("INCOMPLETE", faits, "relecture")
    r = await source.creer(
        {"debut": debut, "personnes": b["personnes"], "prenom": b["prenom"], "telephone": numero_e164, "note": b.get("note"), "appel_id": appelant.appel_id}
    )
    r = _suite_du_grand_groupe(etat, grand, r)
    if r.statut in ("ENREGISTREE", "DEJA_FAIT"):
        etat.update(derniere=(num := r.faits.get("numero")), cible=num, numero_de_rappel=numero_e164)  # D2-36 (I1) : le numéro validé reste quand le brouillon s'efface
        etat.pop("brouillon", None)
        etat.pop("lecture", None)
        etat.pop(dates_futures.CLE_DU_MOMENT, None)
    return r


def vers_e164(brut: str) -> str | None:
    from api.schemas.apres_appel import numero_e164

    return numero_e164(brut)


# --------------------------------------------------------------------------- #
# retrouver, désigner, modifier, annuler
# --------------------------------------------------------------------------- #


def _resume(r: dict[str, Any]) -> dict[str, Any]:
    return {k: r.get(k) for k in ("numero", "quand_dit", "personnes", "prenom", "statut")}


async def _la_reservation(source: Source, etat: dict[str, Any]) -> tuple[dict | None, Resultat | None]:
    """La réservation VISÉE (``etat["cible"]`` : celle de l'appel, ou retrouvée) relue dans le classeur par son numéro, que le code a rangé : jamais un
    numéro attendu du modèle (B08). Aucune visée : on demande laquelle, par le nom et le jour."""
    numero = etat.get("cible")
    if not numero:
        return None, _r("INCOMPLETE", manque="nom_et_jour_de_la_reservation")
    trouve = await source.retrouver(numero=numero)
    liste = (trouve.faits.get("reservations") or []) if trouve.statut == "OK" else []
    if not liste:
        return None, _r("INTROUVABLE", {})
    return liste[0], None


RECHERCHE_SANS_RESULTAT = "recherche_sans_resultat"  # B6 : la clé du journal pour une recherche de réservation vaine


async def retrouver_une_reservation(source: Source, etat: dict[str, Any], appelant: Appelant, *, nom: str | None = None, jour: str | None = None) -> Resultat:
    """R05 : retrouver une réservation d'un appel précédent par le nom et le jour dits (toujours parmi celles du numéro qui s'affiche : d'un autre numéro, ``INTROUVABLE``, C2-a), sinon par le numéro qui s'affiche (le jour dit la filtre quand
    elle existe ce jour-là). Une seule : elle devient la réservation visée. Plusieurs : ``AMBIGU`` avec les candidats, que la porte numérote et que
    ses mots désignent (``choisir_le_candidat``). Le nom dit ici sert à retrouver, jamais à changer le nom de la réservation."""
    etat["recherche"] = True
    le_jour = None
    jours_a_chercher: list[date] = []
    if jour:
        resolu = await source.resoudre_une_date(jour, None)
        le_jour = jour_de(resolu) if resolu.statut in ("RETENU", "INCOMPLETE") else None
        if le_jour is None:
            candidats = resolu.faits.get("candidats") if resolu.statut == "AMBIGU" else None
            if isinstance(candidats, list) and candidats and (nom or appelant.telephone_affiche):
                # Un jour ambigu (« jeudi » dit un jeudi) ne se redemande pas : on cherche une réservation à venir CHAQUE jour possible, et les données décident.
                jours_a_chercher = [date.fromisoformat(c["jour"]) for c in candidats if isinstance(c, dict) and c.get("jour")]
            if not jours_a_chercher:
                if resolu.statut == "AMBIGU":   # un doute sur le JOUR n'est pas un choix entre des réservations : on redemande le jour
                    faits = {k: v for k, v in _le_doute(resolu).faits.items() if k != "candidats"}  # F5 : les jours possibles, dits ; les candidats datés, retirés
                    return _r("INCOMPLETE", faits, "jour")
                return _le_doute(resolu)
    par_le_nom = bool(nom and (le_jour or jours_a_chercher))
    if not appelant.telephone_affiche:   # C2-a (point 8, G2 de l'audit) : sans numéro qui s'affiche (le jour ambigu, lui, se redemande avant), ni le nom ni le jour ne prouvent qu'elle est la sienne : fait de sortie, rien à redemander
        etat["recherche"] = False
        J.noter(etat, RECHERCHE_SANS_RESULTAT)
        return _r("INTROUVABLE", {"raison": "numero_masque"})
    liste: list[dict[str, Any]] = []
    for un_jour in (jours_a_chercher or [le_jour]):
        if par_le_nom:
            trouve = await source.retrouver(prenom=nom, jour=un_jour, telephone=appelant.telephone_affiche)  # C2-a : le nom et le jour cherchent parmi SES réservations, jamais celles d'un autre numéro
        else:
            trouve = await source.retrouver(telephone=appelant.telephone_affiche, **({"jour": un_jour} if un_jour else {}))
            if trouve.statut != "OK" and un_jour:
                trouve = await source.retrouver(telephone=appelant.telephone_affiche)  # le jour dit ne la filtre que s'il en trouve une ce jour-là
        if trouve.statut == "OK":
            liste += trouve.faits.get("reservations") or []
    if not liste:
        J.noter(etat, RECHERCHE_SANS_RESULTAT)  # P2 (B6, rustine 38 : au journal de ce qui est dit) : la recherche ne se redemande pas sans fin
        return _r("INTROUVABLE", {})
    etat["recherche"] = False
    if len(liste) == 1:
        etat["cible"] = liste[0]["numero"]
        faits = {"reservation": _resume(liste[0])}
        return _r("OK", faits)
    dites = [f"{r['quand_dit']}, pour {personnes_dites(r['personnes'])}" for r in liste]
    faits = {"candidats": [{**_resume(r), "debut": r.get("debut"), "dit": d} for r, d in zip(liste, dites)]}
    return _r("AMBIGU", faits, manque="reservation")


_RANGS = (("premiere", "premier", "1"), ("deuxieme", "seconde", "second", "2"), ("troisieme", "3"))
_MOTS_DU_RANG = {"la", "le", "celle", "celui", "numero", "reservation", "de", "du"}  # D2-35 : un chiffre n'est un rang que seul ou avec ces mots, sinon c'est une valeur
_MOTS_VIDES = {"la", "le", "de", "du", "celle", "celui", "a", "pour", "personnes", "heures", "heure", "reservation", "novembre"}


def choisir_le_candidat(candidats: list[dict[str, Any]], valeurs: list[str] | None) -> list[dict[str, Any]]:
    """B08, R04 : les candidats que ses MOTS désignent (le jour, l'heure, le nom, le nombre de personnes, ou le rang dans l'ordre où le code les a dits :
    « la deuxième », « la dernière »), jamais un numéro de réservation. Valeurs seulement, jamais l'intention : un seul gagnant est un choix, zéro ou
    plusieurs est un doute que le code redemande (``choix_non_compris``). Recopie de ``banc-b13/reservation_b13.py`` ``_repondre`` (type ``choix``)."""
    from api.services.actions_communes.forme import norm

    bruts = set(norm(" ".join(str(v) for v in (valeurs or []))).split())
    mots = bruts - _MOTS_VIDES
    chiffre_seul = bruts <= (_MOTS_DU_RANG | {m for m in mots if m.isdigit()}) and len([m for m in mots if m.isdigit()]) == 1
    scores = []
    for c in candidats:
        debut = c.get("debut")
        if isinstance(debut, str):   # lot 20 (n5) : la question enregistrée garde l'heure écrite en ISO
            try:
                debut = datetime.fromisoformat(debut)
            except ValueError:
                debut = None
        jetons = set(norm(f"{c.get('quand_dit', '')} {c.get('prenom') or ''} {personnes_dites(c['personnes'])} {c['personnes']}").split())
        if isinstance(debut, datetime):
            jetons |= {str(debut.day), f"{debut.hour}h"}
        scores.append([len(mots & jetons), c])
    for rang, mots_du_rang in enumerate(_RANGS):
        mots_du_rang = [m for m in mots_du_rang if chiffre_seul or not m.isdigit()]  # « celle de 3 personnes » : 3 est un nombre de personnes, pas le rang
        if mots & set(mots_du_rang) and rang < len(scores):
            scores[rang][0] += 5
    if mots & {"derniere"} and scores:
        scores[-1][0] += 5
    meilleur = max((s for s, _ in scores), default=0)
    return [c for s, c in scores if s == meilleur and s > 0]


def renoncer(etat: dict[str, Any]) -> Resultat:
    """Elle ne veut plus de la réservation commencée : rien n'est enregistré, rien n'est gardé (banc : ``annuler_la_reservation``)."""
    for cle in ("brouillon", "lecture", "modification", "lecture_modification", "annulation", dates_futures.CLE_DU_MOMENT):
        etat.pop(cle, None)
    CONV.poser_question(etat, None)
    return _r("OK", {"rien_enregistre": True})


async def modifier(
    source: Source, etat: dict[str, Any], appelant: Appelant, *, jour: str | None = None, heure: str | None = None, personnes: int | None = None,
    prenom: str | None = None, note: str | None = None, confirmer: bool = False,
) -> Resultat:
    """Change l'heure, le nombre de personnes, le nom ou la note de la réservation VISÉE, après relecture confirmée. R03 : ce qui est dit est gardé dans
    ``etat["modification"]`` d'une fiche à l'autre (le jour dit sans l'heure reste ; l'heure seule se résout sur le jour gardé, jamais sur l'ancien).
    La source revérifie la place (les unités de la réservation comptent comme libres). Seul le jour sans l'heure : l'heure est redemandée. C6 n° 8 : la relecture du
    changement rend ``ce_qui_change`` en faits (quand, heure, personnes, prénom, note) ; le modèle le dit."""
    numero = etat.get("cible")
    if numero and numero in (etat.get("annulees") or []):
        return _r("DEJA_FAIT", {"deja_annulee": True})
    r, refus = await _la_reservation(source, etat)
    if refus is not None:
        return refus
    m = etat.setdefault("modification", {})
    if jour and jour.strip():
        m["jour"] = jour.strip()
    if heure and heure.strip():
        m["heure"] = heure.strip()
    if isinstance(personnes, int) and not isinstance(personnes, bool):
        m["personnes"] = personnes
    if prenom and prenom.strip():
        m["prenom"] = " ".join(prenom.split())[:60]
    if note and note.strip():
        m["note"] = note.strip()[:NOTE_MAX]
    changements: dict[str, Any] = {}
    ce_qui_change: dict[str, Any] = {}  # C6 n° 8 : ce qui change, en faits (le modèle le dit avec ses mots)
    if m.get("jour"):
        voulu = await source.resoudre_une_date(m["jour"], None)
        if voulu.statut not in ("RETENU", "INCOMPLETE"):
            doute_leve_sur(m, voulu)
            return _le_doute(voulu)
        if jour_de(voulu) == jour_de(await source.resoudre_une_date(r["jour_dit"], None)):
            m.pop("jour")  # le jour redit tel qu'il est n'est pas un changement
    if m.get("jour") and not m.get("heure"):
        return _r("INCOMPLETE", {"reservation": r["quand_dit"]}, manque="heure")
    if m.get("heure"):
        dates_futures.retenir_le_moment(etat, m.get("jour"))
        resolu = await source.resoudre_une_date(m.get("jour") or r["jour_dit"], dates_futures.heure_avec_le_moment(etat, m["heure"]))
        if resolu.statut != "RETENU":
            doute_leve_sur(m, resolu)
            return _le_doute(resolu)
        changements["debut"] = datetime.fromisoformat(resolu.faits["heure_voulue"])
        ce_qui_change.update({"quand": f"{resolu.faits['jour_dit']} à {resolu.faits['heure_dite']}", "heure": resolu.faits["heure_dite"]})
    # M103 : seul ce qui CHANGE est pris et relu ; ce que le modèle renvoie tel quel (« au nom de Martin », déjà Martin) ne se redit pas.
    if changements.get("debut") is not None and r.get("debut") == changements["debut"]:
        changements.pop("debut")
        ce_qui_change.clear()
    if isinstance(m.get("personnes"), int) and m["personnes"] != r.get("personnes"):
        changements["personnes"] = ce_qui_change["personnes"] = m["personnes"]
    if m.get("prenom") and m["prenom"].casefold() != (r.get("prenom") or "").strip().casefold():
        changements["prenom"] = ce_qui_change["prenom"] = m["prenom"]
    if m.get("note") and m["note"] != (r.get("note") or "").strip():
        changements["note"] = ce_qui_change["note"] = m["note"]
    if not changements and m:
        etat.pop("modification", None)
        faits = {"reservation": r["numero"], "inchangee": True, "quand_dit": r["quand_dit"], "personnes": r["personnes"]}
        return _r("DEJA_FAIT", faits)
    if not changements:
        return _r("INCOMPLETE", {"reservation": r["quand_dit"]}, manque="changement")
    grand = None
    if "debut" in changements or "personnes" in changements:
        # V-7 (audit, 03/12 (d)) : modifier suit la règle de créer : un grand groupe, réglage allumé : le transfert d'abord, avant toute relecture.
        # F18 (Q-N6) : et comme créer, les places du grand groupe sont lues AVANT (la relecture, et le transfert d'abord : second audit V-7 (1)), ses propres tables comptées libres
        grand = await _grand_groupe(source, changements.get("personnes", r.get("personnes")))
        if (refus := await _places_du_changement(source, etat, grand, r, changements)) is not None:
            return refus
    empreinte = _empreinte(r["numero"], {k: str(v) for k, v in changements.items()})
    relue = etat.get("lecture_modification")
    if not (confirmer and relue and relue.get("empreinte") == empreinte):
        etat["lecture_modification"] = {"empreinte": empreinte, "jeton": uuid.uuid4().hex}
        # Q-N13 (coordinateur 05/12 07 h 20) : ce que le changement remplace est un fait (« de quatre à six personnes » : quatre ne contredit pas la relecture exigée)
        avant = {k: v for k, v in (("heure", r.get("heure_dite")), ("personnes", r.get("personnes"))) if k in ce_qui_change and v not in (None, "")}
        return _r("INCOMPLETE", {"a_confirmer": True, "reservation": r["numero"], "ce_qui_change": ce_qui_change, **({DU.CLE_AVANT_LE_CHANGEMENT: avant} if avant else {})}, "relecture")
    ecrit = _suite_du_grand_groupe(etat, grand, await source.modifier(r["numero"], changements))
    if ecrit.statut in ("OK", "DEJA_FAIT"):
        etat.pop("lecture_modification", None)
        etat.pop("modification", None)
    return ecrit


async def annuler(source: Source, etat: dict[str, Any], appelant: Appelant, *, confirmer: bool = False) -> Resultat:
    """Annule la réservation VISÉE EN DEUX TEMPS : d'abord on la lui dit et on demande, puis seulement sur son « oui » ``confirmer`` (pour CETTE
    réservation) on annule. Un second « oui » rend ``DEJA_FAIT`` ; une réservation passée est figée."""
    numero = etat.get("cible")
    if numero and numero in (etat.get("annulees") or []):
        return _r("DEJA_FAIT", {"deja_annulee": True})
    r, refus = await _la_reservation(source, etat)
    if refus is not None:
        return refus
    if not (confirmer and etat.get("annulation") == r["numero"]):
        etat["annulation"] = r["numero"]
        # B5 (audit des textes § 2.5) : avant d'annuler, le déplacement est proposé (règle du métier) ; C6 n° 8 : par le modèle, d'après les faits et la consigne de la porte
        faits = {"a_confirmer": True, "reservation": r["numero"], "quand": r["quand_dit"], "heure": r.get("heure_dite"), "personnes": r["personnes"]}
        return _r("INCOMPLETE", faits, "confirmation")
    fait = await source.annuler(r["numero"])
    if fait.statut in ("OK", "DEJA_FAIT"):
        etat.pop("annulation", None)
        etat.setdefault("annulees", []).append(r["numero"])
    return fait
