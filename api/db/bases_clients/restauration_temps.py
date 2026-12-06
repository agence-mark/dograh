"""[.mark] Module Restauration, lot 6 : le temps annoncé, la puce du temps (coup de feu, pause par type), l'état par type (contrat § 4, E-04 à E-06, E-42, E-49).

Hors des 17 fonctions du contrat (elles lisent et écrivent ce que le comptoir, la route du temps et le portail réclament) :

- ``annonce_pour``    : l'heure que le code annoncerait MAINTENANT pour un type (et une zone) : le chiffre seul, en entier (V-5, D6), ``None`` sans chiffre (V-6)
- ``temps_par_type``  : l'état de chaque type (ouvert, pause) et ce que l'agent annonce, par zone pour la livraison (lu par la puce)
- ``ecrire_temps``    : le bouton d'un type : le chiffre (``delai_annonce``) et la pause ; refusé quand la caisse porte l'état (E-49, TA-4) ; journalisé
- ``ecrire_chiffre_de_la_zone`` : le bouton d'une zone de livraison : son chiffre (``resto_zone.delai``) ; jamais porté par la caisse
- ``fin_du_service``  : la fin du service du jour, lue dans les horaires de l'établissement (une seule source, T-02)

L'heure vient de la source d'heure de l'organisation (D6). Le calcul est dans ``annonce_heure.py`` (mécanisme commun, pur).
"""

from __future__ import annotations

import uuid
from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import asyncpg

from api.db.bases_clients import annonce_heure
from api.db.bases_clients.annonce_heure import Annonce
from api.db.bases_clients.horaires_caisse import horaires_du_classeur
from api.db.bases_clients.restauration_carte import etat_caisse, etat_combine
from api.db.bases_clients.restauration_commun import (
    STATUTS_MORTS,
    TYPES,
    Resultat,
    _debut_du_jour_de_service,
    fuseau_de,
    instant_de_la_fin,
    maintenant,
    poser_session,
)
from api.db.bases_clients.restauration_zone import zone_de_l_etablissement
from api.db.bases_clients.restauration_reglage import reglage_du_type, reglages_du_module

# TA-13 (fiche du temps d'attente, D2 d'Evan) : le chiffre du bouton, de 5 à 240 minutes, un clic = 5. Bornes de l'écran (posées le 01/12), pas des valeurs
# métier d'un restaurant : des constantes du mécanisme du bouton.
CHIFFRE_MIN_MINUTES = 5
CHIFFRE_MAX_MINUTES = 240
PAS_DU_BOUTON = 5
PAUSE_MAX_MINUTES = 720
TYPES_AU_CHIFFRE = ("emporter", "sur_place")  # le chiffre d'un type ; celui de la livraison est porté par chaque zone (E-42), la réservation n'en a pas
ETATS_FINAUX = STATUTS_MORTS  # la condition commune « commande morte » (10B-c, audit de Pierre, point 8)
ORDRE_DES_TYPES = ("emporter", "livraison", "sur_place", "reservation")
PAS_DE_CHANGEMENT = object()  # ``pause`` absente de la demande : la pause n'est pas touchée


async def _charges_par_quart(
    connexion: asyncpg.Connection, etablissement_id: int, type_: str, prete: datetime, sans: uuid.UUID | None = None,
) -> dict[datetime, int]:
    """Ce qui est déjà annoncé dans chaque quart d'heure qui suit ``prete`` (les demandes de CE type et de CET établissement, encore vivantes). ``sans`` (10B-c, audit de
    Pierre, point 11) : la racine d'une commande qu'on remplace ; ni elle ni ses versions ne prennent la place de la neuve."""
    debut = annonce_heure.quart_de(prete)
    fin = debut + timedelta(minutes=annonce_heure.QUART * annonce_heure.QUARTS_MAX)
    lignes = await connexion.fetch(
        "SELECT heure_annoncee FROM mark.resto_commande WHERE site_id = $1 AND mode = $2 AND heure_annoncee >= $3 AND heure_annoncee < $4 "
        "AND statut <> ALL($5::text[]) AND ($6::uuid IS NULL OR (numero <> $6 AND remplace IS DISTINCT FROM $6))",
        etablissement_id, type_, debut, fin, list(ETATS_FINAUX), sans,
    )
    charges: dict[datetime, int] = {}
    for ligne in lignes:
        quart = annonce_heure.quart_de(ligne["heure_annoncee"].astimezone(prete.tzinfo))
        charges[quart] = charges.get(quart, 0) + 1
    return charges


async def annonce_pour(
    connexion: asyncpg.Connection, etablissement_id: int, type_: str, moment: datetime | None = None, zone_id: int | None = None, *, etat: dict | None = None,
) -> dict[str, Any]:
    """Ce que le code annonce maintenant pour ce type (et cette zone pour la livraison) : ``{annonce, delai_minutes, delai_renseigne}``. D2, D5 (Evan) et TA-14 : le
    chiffre est celui du type (le bouton, ou la caisse qui le porte : ``etat_combine``), ou celui de la ZONE pour une livraison, EN ENTIER (E-42) ; rien ne s'y ajoute
    (V-5 : plus de durée ajoutée ni de soir chargé ; D6 : ni l'attente de capacité, qui appartient au mode automatique, ni le format réglé, TA-6). L'heure est
    ``annonce_heure.estimer`` (minute pleine + chiffre, arrondie à 5). TA-8, V-6 : un chiffre vide rend ``annonce`` ``None`` et ``delai_renseigne`` faux, jamais 0.
    Une zone d'un autre établissement : ``LookupError`` (jamais le délai d'une autre)."""
    if type_ not in TYPES or type_ == "reservation":
        raise ValueError(f"Pas d'heure annoncée pour le type {type_!r}")
    moment = moment or await maintenant(connexion)
    etat = etat or await etat_combine(connexion, etablissement_id, type_, moment)
    delai = etat["delai_minutes"]  # le chiffre du type (ou de la caisse), ``None`` si vide
    if type_ == "livraison":
        delai = None
        if zone_id:
            zone = await zone_de_l_etablissement(connexion, etablissement_id, zone_id)
            if zone is None:
                raise LookupError("Zone inconnue de cet établissement.")
            delai = zone["delai"]  # le chiffre de la zone, en entier (E-42) ; ``None`` si vide (C2 point 29)
    if delai is None:
        return {"annonce": None, "delai_minutes": None, "delai_renseigne": False}
    return {"annonce": annonce_heure.estimer(moment, delai), "delai_minutes": delai, "delai_renseigne": True}


async def creneau_complet(connexion: asyncpg.Connection, etablissement_id: int, type_: str, heure: datetime, sans: uuid.UUID | None = None) -> datetime | None:
    """``None`` quand le quart d'heure de ``heure`` a de la place (ou qu'aucune capacité n'est réglée) ; sinon le début du premier quart d'heure
    suivant qui en a. Les demandes déjà annoncées de CE type et de CET établissement comptent, les terminées et annulées non (ni ``sans``, comme ``_charges_par_quart``)."""
    reglage = await reglage_du_type(connexion, etablissement_id, type_)
    capacite = reglage["capacite_quart_heure"] if reglage else None
    if not capacite:
        return None
    attente = annonce_heure.attente_par_quart(heure, await _charges_par_quart(connexion, etablissement_id, type_, heure, sans), capacite)
    return heure + timedelta(minutes=attente) if attente else None


def _rendre(annonce: Annonce, fuseau: ZoneInfo) -> dict[str, Any]:
    return {
        "format": annonce.format, "minutes": annonce.minutes, "prete": annonce.prete, "debut": annonce.debut, "fin": annonce.fin,
        "phrase": annonce_heure.dite(annonce, fuseau),
    }


async def temps_par_type(connexion: asyncpg.Connection, etablissement_id: int, moment: datetime | None = None) -> dict[str, Any]:
    """L'état de chaque type et ce que l'agent annonce maintenant (par zone pour la livraison). La caisse qui porte l'état le rend en lecture seule
    (E-49) : la puce l'affiche et ne le modifie pas."""
    moment = moment or await maintenant(connexion)
    fuseau = ZoneInfo(await fuseau_de(connexion, etablissement_id))
    caisse = await etat_caisse(connexion, etablissement_id)
    temps_de_la_caisse = await _temps_lu_dans_la_caisse(connexion, etablissement_id)
    zones = await connexion.fetch(
        "SELECT id, nom, delai FROM mark.resto_zone WHERE site_id = $1 ORDER BY ordre, id", etablissement_id
    )
    types = []
    for type_ in ORDRE_DES_TYPES:
        etat = await etat_combine(connexion, etablissement_id, type_, moment)
        reglage = await reglage_du_type(connexion, etablissement_id, type_)
        # TA-13 et TA-8 (coordinateur, 04/12 14 h 5x) : le bouton lit SON chiffre (``delai_annonce``), jamais un total ; vide = ``None``, jamais 0
        chiffre = reglage["delai_annonce"] if reglage is not None and type_ in TYPES_AU_CHIFFRE else None
        ligne: dict[str, Any] = {
            "type": type_, "ouvert": etat["ouvert"], "raison": etat["raison"], "reprise": etat["reprise"],
            "pause_jusqu_a": reglage["pause_jusqu_a"] if reglage and reglage["pause_jusqu_a"] and reglage["pause_jusqu_a"] > moment else None,
            # TA-4 (coordinateur, 04/12 13 h 55) : le chiffre de ce type vient de la caisse ; le bouton est en lecture seule pour lui seulement
            "chiffre_de_la_caisse": temps_de_la_caisse and type_ in TYPES_AU_CHIFFRE,
            "chiffre": chiffre,
            "format": reglage["annonce"] if reglage else "duree", "delai_minutes": None, "annonce": None, "par_zone": [],
            # E6 : la fin posée pour aujourd'hui seulement (``None`` un autre jour : effacée seule à minuit du lieu)
            "fin_aujourd_hui": fin_d_aujourd_hui(reglage, moment, fuseau),
        }
        if type_ == "livraison":
            for zone in zones:
                a = await annonce_pour(connexion, etablissement_id, type_, moment, zone["id"], etat=etat)
                ligne["par_zone"].append({
                    "zone_id": zone["id"], "nom": zone["nom"], "delai_zone": zone["delai"],
                    "annonce": None if a["annonce"] is None else _rendre(a["annonce"], fuseau),  # TA-8 : sans chiffre, rien d'annoncé (l'écran dit « à renseigner »)
                })
        elif type_ != "reservation":
            a = await annonce_pour(connexion, etablissement_id, type_, moment, None, etat=etat)
            if a["annonce"] is not None:  # TA-8, geste 3 : sans chiffre (ni temps de la caisse), ni délai ni annonce, jamais 0 ; l'écran montre ce que l'agent dit (P13)
                ligne["delai_minutes"], ligne["annonce"] = a["delai_minutes"], _rendre(a["annonce"], fuseau)
        types.append(ligne)
    return {
        "types": types,
        "source_de_l_etat": "caisse" if caisse is not None else "portail",
        "lecture_seule": caisse is not None,
        "etat_caisse": None if caisse is None else {
            "mode": caisse["mode"], "minutes_en_plus": caisse["minutes_en_plus"], "reprise": caisse["reprise"], "temps_preparation": caisse["temps_preparation"],
        },
        "moment": moment,
    }


async def fin_du_service(connexion: asyncpg.Connection, etablissement_id: int, moment: datetime | None = None) -> datetime:
    """La fin du service de ce jour dans les horaires de l'établissement : la fermeture de la plage en cours (ou la dernière du jour), sinon la fin
    de la journée locale. Aware."""
    moment = moment or await maintenant(connexion)
    fuseau = ZoneInfo(await fuseau_de(connexion, etablissement_id))
    local = moment.astimezone(fuseau)
    plages = sorted(
        (h for h in await horaires_du_classeur(connexion, etablissement_id) if h["jour"] == local.isoweekday()), key=lambda h: h["fermeture"]
    )  # M57 : les horaires de la caisse quand elle fait foi, sinon ceux du classeur
    fermetures = [datetime.combine(local.date(), p["fermeture"], tzinfo=fuseau) for p in plages]
    a_venir = [f for f in fermetures if f > local]
    if a_venir:
        return a_venir[0].astimezone(moment.tzinfo)
    return datetime.combine(local.date() + timedelta(days=1), datetime.min.time(), tzinfo=fuseau).astimezone(moment.tzinfo)


async def _temps_lu_dans_la_caisse(connexion: asyncpg.Connection, etablissement_id: int) -> bool:
    """TA-4 (décision du coordinateur, 04/12 13 h 55) : l'état est lu dans la caisse (pas « tenu ici », F4, comme ``etat_combine``) ET la caisse porte
    ``temps_preparation`` : son temps est alors le chiffre de l'emporter (et du sur place), le bouton ne le change pas."""
    if (await reglages_du_module(connexion, etablissement_id))["sources"].get("etat") == "ici":
        return False
    caisse = await etat_caisse(connexion, etablissement_id)
    return caisse is not None and caisse["temps_preparation"] is not None


async def poser_le_chiffre(connexion: asyncpg.Connection, etablissement_id: int, type_: str, minutes: int | None, moment: datetime) -> None:
    """LA seule écriture de ``resto_reglage_type.delai_annonce`` : le bouton (``ecrire_temps``) et l'installation (``restauration_formulaire``, son chiffre passé par
    ``chiffre_saisi`` : plan du lot 4 § 2 bis, coordinateur 04/12 14 h 30) ; la section « Format et délais » ne l'écrit plus (décision du coordinateur du 04/12 16 h 4x,
    V-5, P10 : une donnée, une écriture). Le chiffre (5 à 240, pas de 5) ou ``None`` (vide =
    « non renseigné », jamais 0 : piège 38). Dans la transaction de l'appelant, sa session posée. ``ValueError`` hors bornes : rien d'écrit."""
    if minutes is not None and chiffre_invalide(minutes):
        raise ValueError(f"Chiffre hors bornes : {minutes!r}")
    await connexion.execute(
        "INSERT INTO mark.resto_reglage_type (site_id, type, maj_le) VALUES ($1, $2, $3) ON CONFLICT (site_id, type) DO NOTHING", etablissement_id, type_, moment
    )
    await connexion.execute(
        "UPDATE mark.resto_reglage_type SET delai_annonce = $3, maj_le = $4 WHERE site_id = $1 AND type = $2", etablissement_id, type_, minutes, moment
    )


def chiffre_invalide(minutes: Any) -> bool:
    """TA-13 : le chiffre d'un bouton est un entier, multiple de ``PAS_DU_BOUTON``, de ``CHIFFRE_MIN_MINUTES`` à ``CHIFFRE_MAX_MINUTES``."""
    return (
        not isinstance(minutes, int) or isinstance(minutes, bool)
        or not CHIFFRE_MIN_MINUTES <= minutes <= CHIFFRE_MAX_MINUTES or minutes % PAS_DU_BOUTON != 0
    )


def chiffre_saisi(valeur: Any) -> int | None:
    """Plan du lot 4 § 2 bis (coordinateur 04/12 14 h 30 ; P10, piège 38) : un chiffre SAISI hors du bouton (installation, écran Livraison) suit la règle du bouton :
    vide ou 0 = ``None`` (non renseigné, jamais écrit 0) ; sinon le chiffre du bouton (5 à 240, pas de 5) ; tout autre : ``ValueError``, rien n'est écrit."""
    if valeur is None or (isinstance(valeur, int) and not isinstance(valeur, bool) and valeur == 0):
        return None
    if chiffre_invalide(valeur):
        raise ValueError(f"Chiffre hors bornes : {valeur!r}")
    return valeur


_BORNES_DU_CHIFFRE = {"minimum": CHIFFRE_MIN_MINUTES, "maximum": CHIFFRE_MAX_MINUTES, "pas": PAS_DU_BOUTON}


async def _fin_de_la_pause(connexion: asyncpg.Connection, etablissement_id: int, pause: Any, moment: datetime) -> tuple[bool, datetime | None]:
    """``(valide, fin)`` d'une pause demandée : ``None`` = levée ; ``{"jusqu_a": dt}`` ou ``{"minutes": n}`` = jusqu'à là ; ``{}`` = jusqu'à la fin de la journée."""
    if pause is None:
        return True, None
    if not isinstance(pause, dict):
        return False, None
    if pause.get("jusqu_a") is not None:
        fin = pause["jusqu_a"]
        return (fin.tzinfo is not None and fin > moment), fin
    if pause.get("minutes") is not None:
        minutes = pause["minutes"]
        if not isinstance(minutes, int) or isinstance(minutes, bool) or not 1 <= minutes <= PAUSE_MAX_MINUTES:
            return False, None
        return True, moment + timedelta(minutes=minutes)
    fuseau = ZoneInfo(await fuseau_de(connexion, etablissement_id))
    return True, datetime.combine(moment.astimezone(fuseau).date() + timedelta(days=1), datetime.min.time(), tzinfo=fuseau)


def _chiffre_refuse(type_: str, minutes: int | None, pause: Any) -> Resultat | None:
    """Ce qui n'a pas de sens dans la demande d'un bouton de type, avant toute lecture : ``None`` quand elle est recevable."""
    if type_ not in TYPES:
        return Resultat("ARGUMENT_INVALIDE", manque="type")
    if minutes is None:
        return Resultat("ARGUMENT_INVALIDE", manque="minutes") if pause is PAS_DE_CHANGEMENT else None  # rien à changer
    if chiffre_invalide(minutes):
        return Resultat("ARGUMENT_INVALIDE", dict(_BORNES_DU_CHIFFRE), manque="minutes")
    if type_ not in TYPES_AU_CHIFFRE:
        raison = "chiffre_par_zone" if type_ == "livraison" else "pas_de_temps_pour_une_reservation"
        return Resultat("ARGUMENT_INVALIDE", {"raison": raison}, manque="zone_id" if type_ == "livraison" else "minutes")
    return None


async def _refus_de_la_caisse(connexion: asyncpg.Connection, etablissement_id: int, minutes: int | None, changer_la_pause: bool) -> bool:
    """Le chiffre : refusé seulement quand la caisse porte le temps (TA-4, ``_temps_lu_dans_la_caisse``). La pause : refusée quand la caisse porte l'état
    (E-49, inchangé)."""
    if minutes is not None and await _temps_lu_dans_la_caisse(connexion, etablissement_id):
        return True
    return changer_la_pause and await etat_caisse(connexion, etablissement_id) is not None


async def ecrire_temps(
    connexion: asyncpg.Connection, etablissement_id: int, type_: str, minutes: int | None = None, pause: Any = PAS_DE_CHANGEMENT,
    *, source: str = "portail", auteur: str | None = None,
) -> Resultat:
    """Le bouton d'un type (TA-13, D2 d'Evan) : ``minutes`` est LE CHIFFRE annoncé (``resto_reglage_type.delai_annonce``, de 5 à 240, pas de 5 ; ``None`` = pas
    touché), et la pause du type. V-5 : plus de durée ajoutée, le chiffre est ce que l'agent dit.

    ``pause`` : absente = pas touchée ; ``None`` = levée ; ``{"jusqu_a": dt}`` ou ``{"minutes": n}`` = en pause jusqu'à là ; ``{}`` = en pause
    jusqu'à la fin de la journée (une pause oubliée ne dure jamais plus d'un jour). Refusé (``REFUSEE``, ``caisse_maitre``) : le chiffre quand l'état est
    lu dans la caisse et qu'elle porte son temps de préparation (TA-4, décision du coordinateur du 04/12 13 h 55), la pause quand la caisse porte l'état
    (E-49) : le portail l'affiche, la caisse le change. Un changement de chiffre
    n'affecte jamais une heure déjà annoncée (elle est écrite sur sa demande). Journalisé par les déclencheurs (``source``, ``auteur``)."""
    refus = _chiffre_refuse(type_, minutes, pause)
    if refus is not None:
        return refus
    moment = await maintenant(connexion)
    changer_la_pause = pause is not PAS_DE_CHANGEMENT
    fin_pause: datetime | None = None
    if changer_la_pause:
        valide, fin_pause = await _fin_de_la_pause(connexion, etablissement_id, pause, moment)
        if not valide:
            return Resultat("ARGUMENT_INVALIDE", {"maximum": PAUSE_MAX_MINUTES}, manque="pause")
    if await _refus_de_la_caisse(connexion, etablissement_id, minutes, changer_la_pause):
        return Resultat("REFUSEE", {"raison": "autre", "detail": "caisse_maitre"}, "L'état est géré par la caisse : on ne le change pas d'ici.")
    async with connexion.transaction():
        await poser_session(connexion, source, auteur or f"puce:{source}")
        await connexion.execute(
            "INSERT INTO mark.resto_reglage_type (site_id, type, maj_le) VALUES ($1, $2, $3) ON CONFLICT (site_id, type) DO NOTHING", etablissement_id, type_, moment
        )
        if minutes is not None:
            await poser_le_chiffre(connexion, etablissement_id, type_, minutes, moment)
        if changer_la_pause:
            await connexion.execute(
                "UPDATE mark.resto_reglage_type SET pause_jusqu_a = $3, maj_le = $4 WHERE site_id = $1 AND type = $2", etablissement_id, type_, fin_pause, moment
            )
    return Resultat("OK", {"type": type_, "minutes": minutes, "pause_jusqu_a": fin_pause if changer_la_pause else None, "pause_changee": changer_la_pause})


def fin_d_aujourd_hui(reglage: dict | None, moment: datetime, fuseau: ZoneInfo) -> time | None:
    """Lot des manques (E6) : l'heure (du lieu) de la fin posée pour ce soir, tant qu'elle vaut encore (jusqu'à la fin de son jour de service), sinon ``None``."""
    fin = (reglage or {}).get("fin_aujourd_hui_a")
    if fin is None or moment >= _debut_du_jour_de_service(fin.astimezone(fuseau)) + timedelta(days=1):
        return None
    return fin.astimezone(fuseau).time()


async def ecrire_chiffre_de_la_zone(
    connexion: asyncpg.Connection, etablissement_id: int, zone_id: int, minutes: int, *, source: str = "portail", auteur: str | None = None,
) -> Resultat:
    """Le bouton d'une zone de livraison (TA-13, D2 d'Evan) : LE CHIFFRE annoncé pour CETTE zone (``resto_zone.delai``, de 5 à 240, pas de 5). La zone est relue
    avec l'établissement de l'appelant (``INTROUVABLE`` sinon, jamais celle d'un autre). Les zones ne viennent jamais de la caisse (TA-4) : jamais refusé pour
    elle. Une heure déjà annoncée ne change pas (elle est écrite sur sa demande). Journalisé par les déclencheurs (``source``, ``auteur``)."""
    if chiffre_invalide(minutes):
        return Resultat("ARGUMENT_INVALIDE", dict(_BORNES_DU_CHIFFRE), manque="minutes")
    async with connexion.transaction():
        await poser_session(connexion, source, auteur or f"puce:{source}")
        n = await connexion.fetchval(
            "UPDATE mark.resto_zone SET delai = $3 WHERE site_id = $1 AND id = $2 RETURNING id", etablissement_id, zone_id, minutes,
        )
    if n is None:
        return Resultat("INTROUVABLE", {"zone_id": zone_id})
    return Resultat("OK", {"zone_id": zone_id, "minutes": minutes})


async def ecrire_fin_d_aujourd_hui(
    connexion: asyncpg.Connection, etablissement_id: int, type_: str, heure: time | None, *, source: str = "portail", auteur: str | None = None,
) -> Resultat:
    """Lot des manques (E6) : l'heure (du lieu) où ce type arrête de prendre des commandes AUJOURD'HUI seulement ; ``None`` la retire. Le jour du lieu
    est écrit avec elle : un autre jour, elle ne compte plus. Elle ne repousse jamais une fin plus tôt (``fin_par_jour``, horaires) : la plus tôt gagne.
    Refusée quand la caisse porte l'état (E-49), comme la puce du temps."""
    if type_ not in TYPES or type_ == "reservation":
        return Resultat("ARGUMENT_INVALIDE", manque="type")
    if heure is not None and not isinstance(heure, time):
        return Resultat("ARGUMENT_INVALIDE", manque="heure")
    if await etat_caisse(connexion, etablissement_id) is not None:
        return Resultat("REFUSEE", {"raison": "autre", "detail": "caisse_maitre"}, "L'état est géré par la caisse : on ne le change pas d'ici.")
    moment = await maintenant(connexion)
    fuseau = ZoneInfo(await fuseau_de(connexion, etablissement_id))
    jour = moment.astimezone(fuseau).date() if heure is not None else None
    fin = instant_de_la_fin(heure, moment, fuseau) if heure is not None else None  # lot 19 bis (K7) : un instant, jamais une heure et un jour
    async with connexion.transaction():
        await poser_session(connexion, source, auteur or f"puce:{source}")
        await connexion.execute(
            "INSERT INTO mark.resto_reglage_type (site_id, type, fin_aujourd_hui_a, maj_le) VALUES ($1, $2, $3, $4) "
            "ON CONFLICT (site_id, type) DO UPDATE SET fin_aujourd_hui_a = EXCLUDED.fin_aujourd_hui_a, maj_le = EXCLUDED.maj_le",
            etablissement_id, type_, fin, moment,
        )
    return Resultat("OK", {"type": type_, "fin_aujourd_hui": heure, "le": jour})
