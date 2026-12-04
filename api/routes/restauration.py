"""[.mark] Module Restauration, lots 22 et 6 : les routes du fork pour le portail (contrat portail ↔ fork § 2 et 3) : le flux en direct, la puce du temps.

``GET /restauration/flux?etablissements=1,2&role=equipe`` : un flux ``text/event-stream`` des établissements DE L'ORGANISATION de la clé
(ou de la session), jamais d'une autre. Permission : ``conversations.voir`` (ouverte à la clé du portail, registre des routes).

- L'organisation est celle de la requête ; chaque établissement demandé est relu contre la base de CETTE organisation avant
  d'ouvrir quoi que ce soit : un identifiant inconnu d'elle (d'une autre organisation, ou qui n'existe pas) fait refuser toute la
  demande (404, sans dire lequel), rien n'est lu.
- ``Last-Event-ID`` : la reprise rejoue ce qui a été manqué (sans perte ni doublon) ; ``event: flux.reprise_impossible`` quand des
  événements ont été retirés depuis : le client relit la base.
- ``role=tablette`` (Employé) : ``appel.tour`` (transcription) ne lui est jamais envoyé. Le portail, qui tient la clé, déclare le rôle
  de la personne qu'il sert ; sans ``role`` : ``equipe``.
- Aucune connexion de base n'est gardée pendant que le flux dure.

``GET`` et ``PUT /restauration/etablissements/{etablissement_id}/temps`` (lot 6 ; TA-13, le bouton : le chiffre d'un type ou d'une zone, V-5) : la puce du
temps du portail. Une zone est relue contre l'établissement (404 sinon) ; elle ne vient jamais de la caisse (TA-4). Lire = voir les conversations ;
écrire = l'écriture du portail (``portail.ecrire`` pour une clé). L'établissement est relu contre la base de l'organisation de la requête (404
sinon, sans dire pourquoi) ; l'écriture est journalisée avec son auteur, diffusée sur le flux (``temps.change``) et refusée quand la caisse porte
l'état (409 : la puce l'affiche sans le modifier, E-49).

Lot 15 : ``POST /restauration/etablissements/{id}/commandes/{numero}/statut`` ``{de, vers}`` : un pas du chemin fermé fait par le restaurant
depuis le portail (Rush). Permission ``portail.ecrire`` pour une clé (``agents.modifier`` pour une session). L'établissement est relu
contre la base de CETTE organisation (404 sinon), la commande contre l'établissement (404 sinon). 409 ``DEJA_FAIT`` (le même geste
rejoué : rien n'est écrasé, rien n'est émis) ou ``INTERDIT`` (le pas n'est pas permis, ou ``de`` n'est plus le statut actuel).

Lot 8 : les réservations faites par le restaurant depuis le portail (notre moteur de réservation par capacité) :
``POST /restauration/etablissements/{id}/reservations``, ``PATCH …/reservations/{rid}``, ``POST …/reservations/{rid}/annuler``. Même permission
(``portail.ecrire`` pour une clé), même relecture de l'établissement (404 sinon) et de la réservation contre l'établissement (404 sinon). La place est
REVÉRIFIÉE à l'enregistrement : complet = 409 ``COMPLET`` (avec les créneaux libres les plus proches) ; réservation passée ou plus modifiable = 409
(``passee``, ``plus_modifiable``) ; une règle (trop tôt, trop loin, hors grille, pause) = 422 avec sa raison fermée ; le même geste
rejoué = 409 ``DEJA_FAIT``. ``reservation.creee`` et ``reservation.changee`` sont émis ICI (un seul émetteur du flux).
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from api.db.bases_clients.restauration_commande import STATUTS_DU_PORTAIL
from api.db.bases_clients.restauration_commun import Resultat, etablissements_existants
from api.db.bases_clients.restauration_signalement_carte import signalements_de_la_carte
from api.db.bases_clients.restauration_temps import PAS_DE_CHANGEMENT, ecrire_chiffre_de_la_zone, ecrire_temps, temps_par_type
from api.db.models import UserModel
from api.routes.restauration_base import base_de_l_etablissement, connexion_de_l_etablissement, connexion_de_l_organisation, refus
from api.schemas.restauration import TempsDemande, TempsRendu
from api.services.auth.depends import get_user_with_selected_organization
from api.services.base_client import rattachement
from api.services.restauration.appel_et_memoire import flux
from api.services.restauration.caisse import statut

router = APIRouter(prefix="/restauration", tags=["restauration"])

MAX_ETABLISSEMENTS = 50
_LISTE = re.compile(r"^[0-9]{1,12}(,[0-9]{1,12})*$")


async def _etablissements_de_l_organisation(organization_id: int, demandes: str) -> list[int]:
    if not _LISTE.match(demandes.strip()):
        raise refus(422, "etablissements: a comma-separated list of establishment identifiers.")
    ids = list(dict.fromkeys(int(x) for x in demandes.strip().split(",")))
    if len(ids) > MAX_ETABLISSEMENTS or 0 in ids:
        raise refus(422, f"etablissements: between 1 and {MAX_ETABLISSEMENTS} identifiers.")
    connexion = await connexion_de_l_organisation(organization_id)
    try:
        existants = await etablissements_existants(connexion, ids)
    finally:
        await connexion.close()
    if existants != set(ids):
        raise refus(404, "Establishment not found.")  # sans dire lequel : jamais un moyen de sonder les identifiants d'une autre organisation
    return ids


@router.get(
    "/flux",
    responses={200: {"description": "Server-sent events: one event per change, resumable with Last-Event-ID.", "content": {"text/event-stream": {"schema": {"type": "string"}}}}},
)
async def get_flux(
    request: Request,
    etablissements: str = Query(description="Establishment identifiers of the organization, separated by commas."),
    role: Literal["equipe", "tablette"] = Query(default="equipe", description="``tablette``: the transcription (appel.tour) is never sent."),
    last_event_id: str | None = Header(default=None, alias="Last-Event-ID"),
    user: UserModel = Depends(get_user_with_selected_organization),
):
    """The live feed of the establishments, for the portal and the fork screens."""
    ids = await _etablissements_de_l_organisation(user.selected_organization_id, etablissements)
    generateur = flux.ecouter(
        user.selected_organization_id, ids, role=role, reprise=last_event_id, est_deconnecte=request.is_disconnected,
        nb_battements_max=_battements_max(),
    )
    return StreamingResponse(
        generateur, media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"}
    )


def _battements_max() -> int:
    """Une seule valeur de production ; les tests la baissent pour qu'une réponse en flux se termine."""
    return flux.NB_BATTEMENTS_MAX


# --------------------------------------------------------------------------- la puce du temps (lot 6)


@router.get("/etablissements/{etablissement_id}/temps", response_model=TempsRendu)
async def get_temps(etablissement_id: int, user: UserModel = Depends(get_user_with_selected_organization)) -> TempsRendu:
    """The state of each order type of the establishment and what the agent announces now (by zone for delivery)."""
    async with base_de_l_etablissement(user.selected_organization_id, etablissement_id) as connexion:
        return TempsRendu.model_validate(await temps_par_type(connexion, etablissement_id))


@router.put("/etablissements/{etablissement_id}/temps", response_model=TempsRendu)
async def put_temps(etablissement_id: int, corps: TempsDemande, user: UserModel = Depends(get_user_with_selected_organization)) -> TempsRendu:
    """Set the announced waiting time (the button: 5 to 240 minutes, step 5) of an order type, or of a delivery zone with ``zone_id``, and the type's pause.
    Refused (409) when the till carries the state of the type: the chip shows it, never changes it. A zone is never carried by the till."""
    async with base_de_l_etablissement(user.selected_organization_id, etablissement_id) as connexion:
        auteur = rattachement.auteur_de(user)
        if corps.zone_id is not None:
            r = await _chiffre_de_la_zone(connexion, etablissement_id, corps, auteur)
        else:
            pause = PAS_DE_CHANGEMENT
            if "pause" in corps.model_fields_set:
                pause = None if corps.pause is None else corps.pause.model_dump(exclude_none=True)
            r = await ecrire_temps(connexion, etablissement_id, corps.type, corps.minutes, pause, source="portail", auteur=auteur)
        if r.statut == "REFUSEE":
            raise refus(409, "The state is carried by the till: it is shown here and changed there.")
        if r.statut == "INTROUVABLE":
            raise refus(404, "Zone not found.")
        if r.statut != "OK":
            raise refus(422, f"Invalid value: {r.manque or 'request'}.")
        rendu = TempsRendu.model_validate(await temps_par_type(connexion, etablissement_id))
    await flux.emettre(user.selected_organization_id, etablissement_id, "temps.change", {"type": corps.type})
    return rendu


async def _chiffre_de_la_zone(connexion, etablissement_id: int, corps: TempsDemande, auteur: str):
    """Le bouton d'une zone : la livraison seulement, un chiffre donné, jamais une pause (la pause est celle du type, envoyée sans zone)."""
    if corps.type != "livraison" or "pause" in corps.model_fields_set:
        return Resultat("ARGUMENT_INVALIDE", manque="zone_id" if corps.type != "livraison" else "pause")
    if corps.minutes is None:
        return Resultat("ARGUMENT_INVALIDE", manque="minutes")
    return await ecrire_chiffre_de_la_zone(connexion, etablissement_id, corps.zone_id, corps.minutes, source="portail", auteur=auteur)


# --------------------------------------------------------------------------- les règles de la carte à préciser (chantier Partie 1, lot 8, E29)


class SignalementDeCarte(BaseModel):
    id: int
    produit: str
    texte: str
    cree_le: AwareDatetime


class SignalementsDeCarteRendus(BaseModel):
    signalements: list[SignalementDeCarte]
    suivant: int | None = None  # l'identifiant à passer en ``avant`` pour la page suivante ; ``None`` : c'est la dernière


@router.get("/etablissements/{etablissement_id}/signalements-de-carte", response_model=SignalementsDeCarteRendus)
async def get_signalements_de_carte(
    etablissement_id: int = Path(ge=1, le=10**12),
    limite: int = Query(default=50, ge=1, le=100),
    avant: int | None = Query(default=None, ge=1, le=10**15),
    user: UserModel = Depends(get_user_with_selected_organization),
) -> SignalementsDeCarteRendus:
    """The rules of the establishment's menu the agent cannot apply (noted on the order line, never blocking), newest first, paged."""
    connexion = await connexion_de_l_etablissement(user.selected_organization_id, etablissement_id)
    try:
        return SignalementsDeCarteRendus.model_validate(await signalements_de_la_carte(connexion, etablissement_id, limite, avant))
    finally:
        await connexion.close()


# --------------------------------------------------------------------------- la commande qui se remplit (lot 15)


class LignePanier(BaseModel):
    nom: str
    quantite: int
    prix: int | None = None  # le prix de la ligne, en centimes, quand le panier est chiffré
    sous_ligne: str | None = None  # sous le nom : la taille, les choix et les retraits (« Mega, sauce barbecue, sans oignons »), jamais la note libre


class PanierRendu(BaseModel):
    version: int
    mode: Literal["emporter", "livraison", "sur_place"] | None
    lignes: list[LignePanier]
    total: int | None = None  # le total du panier, en centimes (frais et remises compris), quand il est chiffré
    zone: str | None = None  # le nom de la zone de livraison quand elle est posée (jamais l'adresse)


@router.get("/etablissements/{etablissement_id}/appels/{appel_id}/panier", response_model=PanierRendu)
async def get_panier(
    etablissement_id: int = Path(ge=1, le=10**12),
    appel_id: int = Path(ge=1, le=10**15),
    user: UserModel = Depends(get_user_with_selected_organization),
) -> PanierRendu:
    """What an order being taken on a live call holds right now: the mode, the lines (name, quantity, line price in cents, size and options under the name), the delivery zone name and the total in cents. Never the caller's name or address."""
    connexion = await connexion_de_l_etablissement(user.selected_organization_id, etablissement_id)
    await connexion.close()
    panier = await flux.lire_le_panier(user.selected_organization_id, etablissement_id, appel_id)
    if panier is None:
        raise refus(404, "No order in progress for this call.")
    return PanierRendu.model_validate(panier)


# --------------------------------------------------------------------------- le statut d'une commande (lot 15)


class ChangementDeStatut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    de: Literal[STATUTS_DU_PORTAIL]  # type: ignore[valid-type]
    vers: Literal[STATUTS_DU_PORTAIL]  # type: ignore[valid-type]


class StatutRendu(BaseModel):
    statut: str
    caisse_informee: bool


@router.post("/etablissements/{etablissement_id}/commandes/{numero}/statut", response_model=StatutRendu)
async def post_statut(
    corps: ChangementDeStatut,
    etablissement_id: int = Path(ge=1, le=10**12),
    numero: uuid.UUID = Path(),
    user: UserModel = Depends(get_user_with_selected_organization),
):
    """One step of the closed order path, made by the restaurant from the portal."""
    organisation = user.selected_organization_id
    async with base_de_l_etablissement(organisation, etablissement_id) as connexion:
        resultat, informee = await statut.changer_le_statut(organisation, connexion, etablissement_id, numero, corps.de, corps.vers, await rattachement.nom_de_la_base(organisation))
    if resultat.statut == "OK":
        return StatutRendu(statut=corps.vers, caisse_informee=informee)
    if resultat.statut == "INTROUVABLE":
        raise refus(404, "Order not found.")
    if resultat.statut in ("DEJA_FAIT", "INTERDIT"):
        raise HTTPException(status_code=409, detail={"code": resultat.statut, "statut": resultat.faits.get("statut_actuel")})
    raise refus(422, "Invalid status.")


# --------------------------------------------------------------------------- les réservations du restaurant (lot 8)


class ReservationDemande(BaseModel):
    model_config = ConfigDict(extra="forbid")
    debut: AwareDatetime
    couverts: int = Field(ge=1, le=500)
    prenom: str = Field(min_length=1, max_length=60)
    telephone: str | None = Field(default=None, pattern=r"^\+[1-9][0-9]{6,14}$")
    note: str | None = Field(default=None, max_length=200)


class ReservationChangement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    debut: AwareDatetime | None = None
    couverts: int | None = Field(default=None, ge=1, le=500)
    prenom: str | None = Field(default=None, min_length=1, max_length=60)
    note: str | None = Field(default=None, max_length=200)


class ReservationRendue(BaseModel):
    numero: str
    debut: datetime
    fin: datetime
    duree_minutes: int
    couverts: int
    prenom: str | None
    statut: str
    tables: list[str]
    note: str | None


_COMME_UNE_PLACE_PRISE = {"complet"}
_ETAT_DE_LA_RESERVATION = {"passee", "plus_modifiable"}


def _reservation_rendue(faits: dict) -> ReservationRendue:
    return ReservationRendue(**{k: faits[k] for k in ReservationRendue.model_fields})


def _refus_de_reservation(resultat) -> HTTPException:
    """Le refus fermé d'une réservation vers une réponse d'erreur : jamais un texte de la couche, toujours un code."""
    if resultat.statut == "INTROUVABLE":
        return refus(404, "Reservation not found.")
    if resultat.statut == "DEJA_FAIT":
        return HTTPException(status_code=409, detail={"code": "DEJA_FAIT", "numero": resultat.faits.get("numero")})
    if resultat.statut == "INCOMPLETE":
        return HTTPException(status_code=422, detail={"code": "manque", "manque": resultat.manque})
    detail = resultat.faits.get("detail")
    if resultat.statut == "REFUSEE" and detail in _COMME_UNE_PLACE_PRISE:
        propositions = [{"debut": p["debut"].isoformat(), "fin": p["fin"].isoformat()} for p in resultat.faits.get("propositions") or []]
        return HTTPException(status_code=409, detail={"code": "COMPLET", "propositions": propositions})
    if resultat.statut == "REFUSEE" and detail in _ETAT_DE_LA_RESERVATION:
        return HTTPException(status_code=409, detail={"code": detail})
    if resultat.statut == "REFUSEE" and detail:
        return HTTPException(status_code=422, detail={"code": detail})
    return refus(422, f"Invalid value: {resultat.manque or 'request'}.")


async def _geste_de_reservation(user: UserModel, etablissement_id: int, geste, evenement: str):
    """Ouvre la base de CETTE organisation, relit l'établissement, joue ``geste(connexion, auteur)`` et émet l'événement quand il a réussi."""
    async with base_de_l_etablissement(user.selected_organization_id, etablissement_id) as connexion:
        resultat = await geste(connexion, rattachement.auteur_de(user))
    if resultat.statut not in ("ENREGISTREE", "OK"):
        raise _refus_de_reservation(resultat)
    await flux.emettre(user.selected_organization_id, etablissement_id, evenement, {"reservation_id": resultat.faits["numero"]})
    return _reservation_rendue(resultat.faits)


@router.post("/etablissements/{etablissement_id}/reservations", response_model=ReservationRendue, status_code=201)
async def post_reservation(
    corps: ReservationDemande, etablissement_id: int = Path(ge=1, le=10**12), user: UserModel = Depends(get_user_with_selected_organization)
) -> ReservationRendue:
    """A booking made by the restaurant. The room is checked again when it is saved: complete = 409 ``COMPLET`` with the nearest free times."""
    from api.db.bases_clients.restauration_reservation import creer_reservation

    async def geste(connexion, auteur):
        return await creer_reservation(
            connexion, etablissement_id, {"debut": corps.debut, "couverts": corps.couverts, "prenom": corps.prenom, "telephone": corps.telephone, "note": corps.note},
            source="portail", auteur=auteur,
        )

    return await _geste_de_reservation(user, etablissement_id, geste, "reservation.creee")


@router.patch("/etablissements/{etablissement_id}/reservations/{reservation_id}", response_model=ReservationRendue)
async def patch_reservation(
    corps: ReservationChangement, etablissement_id: int = Path(ge=1, le=10**12), reservation_id: uuid.UUID = Path(),
    user: UserModel = Depends(get_user_with_selected_organization),
) -> ReservationRendue:
    """Change the time, the people, the name or the note of a booking; the booking's own tables count as free. A past or cancelled booking cannot change."""
    from api.db.bases_clients.restauration_reservation import modifier_reservation

    changements = {k: v for k, v in corps.model_dump().items() if k in corps.model_fields_set and v is not None}
    if not changements:
        raise refus(422, "Invalid value: nothing to change.")

    async def geste(connexion, auteur):
        return await modifier_reservation(connexion, etablissement_id, reservation_id, changements, source="portail", auteur=auteur)

    return await _geste_de_reservation(user, etablissement_id, geste, "reservation.changee")


@router.post("/etablissements/{etablissement_id}/reservations/{reservation_id}/annuler", response_model=ReservationRendue)
async def post_annuler_reservation(
    etablissement_id: int = Path(ge=1, le=10**12), reservation_id: uuid.UUID = Path(), user: UserModel = Depends(get_user_with_selected_organization)
) -> ReservationRendue:
    """Cancel a booking to come. Played again: 409 ``DEJA_FAIT``, nothing is overwritten. A past booking is frozen."""
    from api.db.bases_clients.restauration_reservation import annuler_reservation

    async def geste(connexion, auteur):
        return await annuler_reservation(connexion, etablissement_id, reservation_id, source="portail", auteur=auteur)

    return await _geste_de_reservation(user, etablissement_id, geste, "reservation.changee")
