"""[.mark] Settings templates, on screen and without it (cloture-code-avant-migration, lot 5).

All routes are scoped to the user's selected organization; no route takes an organization in its path or
body (M1). Routes (prefix ``/organizations/modeles-de-reglages``):

- ``GET    ""``                  the templates of the organization, and the sections a template is applied by;
- ``POST   ""``                  (équipe .mark, au Labo) freeze the active settings of an agent under a name (M7);
- ``POST   "/import"``           bring in a file exported from another organization (refuses what it does not know);
- ``GET    "/agent/{id}"``       the mention an agent keeps of the last template applied (M4);
- ``PATCH  "/{id}"``             rename;  ``DELETE "/{id}"`` delete (no agent already set changes, M4);
- ``GET    "/{id}/export"``      the file of a template: no key of access, ever (M3);
- ``POST   "/{id}/appliquer"``   apply to the DRAFT of an agent, sections ticked (M5); ``a_blanc`` says what would
  happen, and which providers have no key, and writes nothing.
"""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, HTTPException
from loguru import logger
from pydantic import ValidationError

from api.db.models import UserModel
from api.schemas.modeles_reglages import (
    DemandeApplication,
    DemandeCreation,
    DemandeRenommer,
    FichierDeModele,
    ListeDesModeles,
    MentionDeLagent,
    ModeleDeReglages,
    ResultatApplication,
    ResumeDuModele,
)
from api.services.auth.depends import get_user_with_selected_organization
from api.services.modeles_reglages import classement as cl
from api.services.modeles_reglages import service

router = APIRouter(prefix="/organizations/modeles-de-reglages", tags=["organizations"])


def _auteur(user: UserModel) -> str:
    """Le nom écrit dans l'historique de la bibliothèque : l'identifiant du compte, jamais un nom ni une adresse."""
    from api.services.builder.bibliotheque.droits import nom_de_l_auteur

    return nom_de_l_auteur(user)


async def _exiger_l_equipe(user: UserModel) -> None:
    """[.mark] RA-A (R2, audit du 04/11, rouge n° 7) : écrire un modèle est un geste de l'équipe .mark, depuis le Labo
    (décision 10 : les modèles sont l'outil de .mark). La lecture reste ouverte à tout membre."""
    from api.services.builder.bibliotheque import droits
    from api.services.builder.bibliotheque.service import ErreurBibliotheque

    try:
        await droits.exiger_l_equipe_au_labo(user)
    except ErreurBibliotheque as erreur:
        raise HTTPException(status_code=erreur.statut, detail=str(erreur)) from None


def _refus(erreur: service.ModeleRefuse) -> HTTPException:
    detail: object = erreur.message
    if erreur.statut == 422 and erreur.cle:
        detail = [{"msg": erreur.message, "loc": ["body", "valeurs", erreur.cle]}]
    return HTTPException(status_code=erreur.statut, detail=detail)


def _stock_illisible(erreur: Exception) -> HTTPException:
    logger.warning(f"[.mark] Settings templates unreadable: {type(erreur).__name__}")
    return HTTPException(
        status_code=500,
        detail="The templates saved for this organization cannot be read. Nothing was changed; saving now would replace them.",
    )


def _resume(modele: ModeleDeReglages) -> ResumeDuModele:
    return ResumeDuModele(
        id=modele.id,
        nom=modele.nom,
        cree_le=modele.cree_le,
        origine=modele.origine,
        sections=modele.sections,
        nombre_de_reglages=len(modele.valeurs),
        statut=modele.statut,
        version=modele.version,
    )


@router.get("", response_model=ListeDesModeles)
async def lister_les_modeles(user: UserModel = Depends(get_user_with_selected_organization)):
    """⛔ Strict: shown empty because unreadable, the next save would replace them."""
    try:
        stock = await service.lire_le_stock(user.selected_organization_id)
    except (ValidationError, ValueError) as erreur:
        raise _stock_illisible(erreur) from None
    return ListeDesModeles(modeles=[_resume(m) for m in stock.modeles], sections=list(cl.SECTIONS))


@router.post("", response_model=ResumeDuModele)
async def creer_un_modele(
    demande: DemandeCreation,
    user: UserModel = Depends(get_user_with_selected_organization),
):
    await _exiger_l_equipe(user)
    try:
        return _resume(
            await service.creer_un_modele(
                user.selected_organization_id, demande.nom, demande.workflow_id, _auteur(user)
            )
        )
    except service.ModeleRefuse as erreur:
        raise _refus(erreur) from None
    except (ValidationError, ValueError) as erreur:
        raise _stock_illisible(erreur) from None


@router.post("/import", response_model=ResumeDuModele)
async def importer_un_modele(
    fichier: FichierDeModele,
    user: UserModel = Depends(get_user_with_selected_organization),
):
    await _exiger_l_equipe(user)
    try:
        return _resume(await service.importer_un_fichier(user.selected_organization_id, fichier, _auteur(user)))
    except service.ModeleRefuse as erreur:
        raise _refus(erreur) from None
    except (ValidationError, ValueError) as erreur:
        raise _stock_illisible(erreur) from None


@router.get("/agent/{workflow_id}", response_model=MentionDeLagent)
async def mention_de_lagent(
    workflow_id: int,
    user: UserModel = Depends(get_user_with_selected_organization),
):
    try:
        organisation = user.selected_organization_id
        return MentionDeLagent(
            mention=await service.mention_de_l_agent(organisation, workflow_id),
            sections_reglees_par_le_principal=await service.sections_reglees_par_le_principal_de_l_agent(
                organisation, workflow_id
            ),
        )
    except service.ModeleRefuse as erreur:
        raise _refus(erreur) from None
    except (ValidationError, ValueError) as erreur:
        raise _stock_illisible(erreur) from None


@router.patch("/{modele_id}", response_model=ResumeDuModele)
async def renommer_un_modele(
    modele_id: str,
    demande: DemandeRenommer,
    user: UserModel = Depends(get_user_with_selected_organization),
):
    await _exiger_l_equipe(user)
    try:
        return _resume(await service.renommer_un_modele(user.selected_organization_id, modele_id, demande.nom))
    except service.ModeleRefuse as erreur:
        raise _refus(erreur) from None
    except (ValidationError, ValueError) as erreur:
        raise _stock_illisible(erreur) from None


@router.delete("/{modele_id}", status_code=204)
async def supprimer_un_modele(
    modele_id: str,
    user: UserModel = Depends(get_user_with_selected_organization),
):
    await _exiger_l_equipe(user)
    try:
        await service.supprimer_un_modele(user.selected_organization_id, modele_id)
    except service.ModeleRefuse as erreur:
        raise _refus(erreur) from None
    except (ValidationError, ValueError) as erreur:
        raise _stock_illisible(erreur) from None


@router.get("/{modele_id}/export", response_model=FichierDeModele)
async def exporter_un_modele(
    modele_id: str,
    user: UserModel = Depends(get_user_with_selected_organization),
):
    try:
        stock = await service.lire_le_stock(user.selected_organization_id)
        return service.fichier_du_modele(service.trouver(stock, modele_id))
    except service.ModeleRefuse as erreur:
        raise _refus(erreur) from None
    except (ValidationError, ValueError) as erreur:
        raise _stock_illisible(erreur) from None


def _verifier_ce_qui_serait_ecrit(configurations: dict) -> None:
    """The very validators the save of an agent runs (``PUT /workflow/{id}``): what that save would refuse,
    the application refuses too, before anything is written."""
    from api.routes.workflow import UpdateWorkflowRequest

    try:
        UpdateWorkflowRequest(workflow_configurations=configurations)
    except ValidationError as erreur:
        premier = erreur.errors()[0]
        raise service.ModeleRefuse(
            f"The agent's settings would not be accepted with this template: {premier.get('msg', 'invalid')}."
        ) from None


@asynccontextmanager
async def _sans_branche():
    yield None


@router.post("/{modele_id}/appliquer", response_model=ResultatApplication)
async def appliquer_un_modele(
    modele_id: str,
    demande: DemandeApplication,
    user: UserModel = Depends(get_user_with_selected_organization),
):
    await _exiger_l_equipe(user)
    from api.db import db_client
    from api.services.branches.sur_une_branche import sur_une_branche_si_protegee

    try:
        agent = None if demande.a_blanc else await db_client.get_workflow(demande.workflow_id, organization_id=user.selected_organization_id)
        # Clôture, lot B (D7) : sur un agent protégé, le modèle s'applique sur une copie de travail (branche) ; à blanc, rien n'est écrit ni créé.
        async with sur_une_branche_si_protegee(user.selected_organization_id, agent, user, "d'un modèle") if agent is not None else _sans_branche() as branche:
            resultat = await service.appliquer_un_modele(
                user.selected_organization_id,
                modele_id,
                demande.workflow_id,
                demande.sections,
                a_blanc=demande.a_blanc,
                verifier=_verifier_ce_qui_serait_ecrit,
            )
        return resultat.model_copy(update={"branche": branche}) if branche else resultat
    except service.ModeleRefuse as erreur:
        raise _refus(erreur) from None
    except (ValidationError, ValueError) as erreur:
        raise _stock_illisible(erreur) from None
