"""[.mark] Settings templates: create, apply, export, import (cloture-code-avant-migration, lot 5).

The rules, from the plan ``modeles-de-reglages`` (M1 to M11):

- a template lives in the LIBRARY (builder partie 2, D1, E45: family ``modeles-reglages``, ``bibliotheque.py``): one
  versioned element per template, shared by the team's spaces. What stays per organization is the MENTION of the last
  template applied to each agent (``MODELES_REGLAGES.applications``); applying is still scoped to the agent's organization;
- it holds the BEHAVIOUR settings only (M6, ``classement.py``), and never a key of access nor a reference
  to a key (M3): the keys are removed when it is created and refused when a file brings one;
- applying is a COPY on the DRAFT (M4, M5): the sections ticked replace exactly their settings, a setting
  the template does not set goes back to its default, everything else is kept; the agent keeps its OWN
  keys (carried over by provider), and a brick the agent cannot run for lack of a key is NOT written (an
  incomplete override would stop the calls) -- the answer says so, the rest is applied.

The write of the configuration reaches the database only through ``db_client`` (the layer boundary).
"""

from __future__ import annotations

import copy
import json
import os
import uuid
from datetime import UTC, datetime
from typing import Any, Mapping

from loguru import logger
from pydantic import ValidationError

from api.db import db_client
from api.enums import OrganizationConfigurationKey
from api.schemas.modeles_reglages import (
    FORMAT_DU_FICHIER,
    MAX_MODELES,
    MAX_OCTETS_DES_VALEURS,
    VERSION_DU_FORMAT,
    FichierDeModele,
    MentionApplication,
    ModeleDeReglages,
    OrigineDuModele,
    ReglageNonApplique,
    ResultatApplication,
    StockModeles,
)
from api.services.groupe.passations import agent_principal_de
from api.services.groupe.reglages import CLES_COMMUNES, CLES_SUIVENT_LE_CERVEAU, a_son_cerveau
from api.services.builder.bibliotheque.modele import Statut
from api.services.builder.bibliotheque.service import ErreurBibliotheque
from api.services.modeles_reglages import bibliotheque as lib
from api.services.modeles_reglages import classement as cl

CLE = OrganizationConfigurationKey.MODELES_REGLAGES.value
VARIABLE_DU_COMMIT = "RAILWAY_GIT_COMMIT_SHA"
_CLE_V2 = "model_configuration_v2_override"
_CLE_PAR_SERVICE = "model_overrides"


class ModeleRefuse(Exception):
    """A template, a file or a gesture refused, with the setting that causes it when there is one."""

    def __init__(self, message: str, cle: str | None = None, statut: int = 422):
        super().__init__(message)
        self.message = message
        self.cle = cle
        self.statut = statut


# --------------------------------------------------------------------------- #
# Storage
# --------------------------------------------------------------------------- #


def _traduire(erreur: ErreurBibliotheque) -> ModeleRefuse:
    return ModeleRefuse(str(erreur), statut=erreur.statut)


async def _mentions(organization_id: int) -> dict[str, MentionApplication]:
    """⛔ Strict: a row that exists and cannot be read raises, so the next write never replaces mentions the screen could
    not show. The templates the row may still hold (before the move to the library) are not read here."""
    ligne = await db_client.get_configuration(organization_id, CLE)
    if ligne is None or not ligne.value:
        return {}
    return StockModeles.model_validate(ligne.value).applications


async def lire_le_stock(organization_id: int) -> StockModeles:
    """The templates (library) and the mentions of the organization's agents."""
    try:
        elements = await lib.lister_les_elements()
    except ErreurBibliotheque as erreur:
        raise _traduire(erreur) from None
    modeles = sorted((lib.vers_le_modele(e) for e in elements), key=lambda m: (m.nom.casefold(), m.id))
    return StockModeles(modeles=modeles, applications=await _mentions(organization_id))


async def ecrire_le_stock(organization_id: int, stock: StockModeles) -> StockModeles:
    """Writes the MENTIONS only; a template is written in the library, never in the organization's row. The templates an
    old row still holds are kept as they are (nothing is deleted)."""
    ligne = await db_client.get_configuration(organization_id, CLE)
    brut = dict(ligne.value) if ligne is not None and isinstance(ligne.value, dict) else {}
    brut["applications"] = {c: m.model_dump(mode="json") for c, m in stock.applications.items()}
    await db_client.upsert_configuration(organization_id, CLE, brut)
    return stock


def _nom_pris(stock: StockModeles, nom: str, sauf: str | None = None) -> bool:
    vise = nom.strip().casefold()
    return any(m.nom.strip().casefold() == vise and m.id != sauf for m in stock.modeles)


def _nom_libre(stock: StockModeles, nom: str) -> str:
    """A name no template carries: the file's name, then « (2) », « (3) »..."""
    if not _nom_pris(stock, nom):
        return nom
    rang = 2
    while _nom_pris(stock, f"{nom} ({rang})"):
        rang += 1
    return f"{nom} ({rang})"


def trouver(stock: StockModeles, modele_id: str) -> ModeleDeReglages:
    for modele in stock.modeles:
        if modele.id == modele_id:
            return modele
    raise ModeleRefuse("Template not found.", statut=404)


# --------------------------------------------------------------------------- #
# What an agent runs with: the active settings (draft if any, else the published version)
# --------------------------------------------------------------------------- #


async def configuration_active(workflow_id: int, organization_id: int) -> dict[str, Any]:
    """The settings the page of the agent shows, with where they come from. 404 for another organization's
    agent (the lookup is scoped)."""
    workflow = await db_client.get_workflow(workflow_id, organization_id=organization_id)
    if not workflow:
        raise ModeleRefuse("Agent not found.", statut=404)
    brouillon = await db_client.get_draft_version(workflow_id)
    if brouillon is not None:
        definition, statut = brouillon, "draft"
    else:
        definition, statut = getattr(workflow, "released_definition", None), "published"
    configurations = copy.deepcopy(getattr(definition, "workflow_configurations", None) or {})
    return {
        "configurations": configurations,
        "version_number": getattr(definition, "version_number", None),
        "version_status": statut,
        "agent_nom": workflow.name,
    }


# --------------------------------------------------------------------------- #
# Create, rename, delete
# --------------------------------------------------------------------------- #


def valeurs_du_modele(configurations: Mapping[str, Any]) -> dict[str, Any]:
    """The settings of an agent a template can hold, without any key of access (M3, M6)."""
    valeurs: dict[str, Any] = {}
    for cle in cl.cles_du_modele():
        if configurations.get(cle) is None:
            continue
        valeurs[cle] = cl.valeur_pour_le_modele(cle, configurations[cle])
    return valeurs


def _auteur(organization_id: int, auteur: str | None) -> str:
    return auteur or f"organisation:{organization_id}"


async def creer_un_modele(
    organization_id: int, nom: str, workflow_id: int, auteur: str | None = None
) -> ModeleDeReglages:
    stock = await lire_le_stock(organization_id)
    if len(stock.modeles) >= MAX_MODELES:
        raise ModeleRefuse(f"The library holds {MAX_MODELES} settings templates at most.")
    if _nom_pris(stock, nom):
        raise ModeleRefuse("Another template already has this name.", statut=409)
    active = await configuration_active(workflow_id, organization_id)
    valeurs = valeurs_du_modele(active["configurations"])
    try:
        element = await lib.creer(
            nom,
            valeurs,
            OrigineDuModele(
                workflow_id=workflow_id,
                agent_nom=active["agent_nom"],
                version_number=active["version_number"],
                version_status=active["version_status"],
            ),
            os.getenv(VARIABLE_DU_COMMIT) or None,
            _auteur(organization_id, auteur),
            notes=f"Gelé depuis l'agent « {active['agent_nom']} ».",
        )
    except ErreurBibliotheque as erreur:
        raise _traduire(erreur) from None
    return lib.vers_le_modele(element)


async def renommer_un_modele(organization_id: int, modele_id: str, nom: str) -> ModeleDeReglages:
    stock = await lire_le_stock(organization_id)
    trouver(stock, modele_id)
    if _nom_pris(stock, nom, sauf=modele_id):
        raise ModeleRefuse("Another template already has this name.", statut=409)
    try:
        element = await lib.bibliotheque.renommer(lib.FAMILLE, modele_id, nom)
    except ErreurBibliotheque as erreur:
        raise _traduire(erreur) from None
    return lib.vers_le_modele(element)


async def supprimer_un_modele(organization_id: int, modele_id: str) -> None:
    """M4: no agent already set is touched; the mention they keep carries a copy of the name."""
    stock = await lire_le_stock(organization_id)
    trouver(stock, modele_id)
    try:
        await lib.bibliotheque.supprimer(lib.FAMILLE, modele_id)
    except ErreurBibliotheque as erreur:
        raise _traduire(erreur) from None


# --------------------------------------------------------------------------- #
# Export, import
# --------------------------------------------------------------------------- #


def fichier_du_modele(modele: ModeleDeReglages) -> FichierDeModele:
    """The file of a template. The values are read back through the same filter as at creation: a key that
    would have slipped into a stored row is not exported (M3, the test proves it)."""
    valeurs = {c: cl.valeur_pour_le_modele(c, v) for c, v in modele.valeurs.items()}
    return FichierDeModele(
        commit=modele.commit,
        nom=modele.nom,
        cree_le=modele.cree_le,
        origine=modele.origine,
        valeurs=valeurs,
    )


def verifier_le_fichier(fichier: FichierDeModele) -> dict[str, Any]:
    """The values of a file, or a refusal that NAMES the setting (never kept in silence)."""
    from api.schemas.workflow_configurations import WorkflowConfigurationDefaults

    if fichier.format != FORMAT_DU_FICHIER:
        raise ModeleRefuse(f"Not a settings template file (format « {fichier.format} »).")
    if fichier.version_du_format != VERSION_DU_FORMAT:
        raise ModeleRefuse(f"File format version {fichier.version_du_format} is not read by this server.")
    if len(json.dumps(fichier.valeurs, default=str)) > MAX_OCTETS_DES_VALEURS:
        raise ModeleRefuse("The file is too large to be a settings template.")
    chemin = cl.premiere_cle_trouvee(fichier.valeurs)
    if chemin:
        raise ModeleRefuse(
            f"The file holds a key of access ({chemin}): a template never does. Nothing was kept.", cle=chemin
        )
    admises = set(cl.cles_du_modele())
    for cle, valeur in fichier.valeurs.items():
        if cle not in admises:
            if cle in cl.EXCLUES_DU_MODELE or cle in cl.CLES_PROPRES:
                raison = "it stays with the agent and is never part of a template"
            else:
                raison = "this server does not know it"
            raise ModeleRefuse(f"Setting « {cle} » refused: {raison}.", cle=cle)
        if valeur is None:
            raise ModeleRefuse(f"Setting « {cle} » has no value.", cle=cle)
        if cle in WorkflowConfigurationDefaults.model_fields:
            try:
                WorkflowConfigurationDefaults.model_validate({cle: valeur})
            except ValidationError as erreur:
                premier = erreur.errors()[0]
                raise ModeleRefuse(f"Setting « {cle} » refused: {premier.get('msg', 'invalid value')}.", cle=cle) from None
    return copy.deepcopy(fichier.valeurs)


async def importer_un_fichier(
    organization_id: int, fichier: FichierDeModele, auteur: str | None = None
) -> ModeleDeReglages:
    valeurs = verifier_le_fichier(fichier)
    stock = await lire_le_stock(organization_id)
    if len(stock.modeles) >= MAX_MODELES:
        raise ModeleRefuse(f"The library holds {MAX_MODELES} settings templates at most.")
    try:
        # The origin of a file is the organization it came from: its agent means nothing here (M1).
        element = await lib.creer(
            _nom_libre(stock, fichier.nom), valeurs, None, fichier.commit, _auteur(organization_id, auteur), notes="Importé d'un fichier."
        )
    except ErreurBibliotheque as erreur:
        raise _traduire(erreur) from None
    return lib.vers_le_modele(element)


# --------------------------------------------------------------------------- #
# Apply
# --------------------------------------------------------------------------- #


def _valider_les_briques(
    candidat: dict[str, Any], org_effectif: Any | None
) -> None:
    """Raises when the bricks, as they would be written, could not run a call."""
    from api.schemas.ai_model_configuration import (
        EffectiveAIModelConfiguration,
        OrganizationAIModelConfigurationV2,
        compile_ai_model_configuration_v2,
    )
    from api.services.configuration.resolve import resolve_effective_config

    if candidat.get(_CLE_V2):
        compile_ai_model_configuration_v2(OrganizationAIModelConfigurationV2.model_validate(candidat[_CLE_V2]))
    elif candidat.get(_CLE_PAR_SERVICE):
        de_base = org_effectif if org_effectif is not None else EffectiveAIModelConfiguration()
        resolve_effective_config(de_base, copy.deepcopy(candidat[_CLE_PAR_SERVICE]))


RAISON_REGLEE_PAR_LE_PRINCIPAL = "reglee-par-le-principal"


def cles_reglees_par_le_principal(configurations: Mapping[str, Any] | None) -> frozenset[str]:
    """[.mark] The settings a template must NOT write on this agent: on a specialised agent the common
    settings are copied from the main agent at every save of the main one, so a value written here would
    be overwritten (and lost) at the next copy. With its own brain detached, the settings that follow the
    brain stay the specialised agent's: those are writable. Empty for an agent alone or a main agent."""
    if agent_principal_de(configurations) is None:
        return frozenset()
    communes = set(CLES_COMMUNES)
    if a_son_cerveau(configurations):
        communes -= set(CLES_SUIVENT_LE_CERVEAU)
    return frozenset(communes)


def sections_reglees_par_le_principal(configurations: Mapping[str, Any] | None) -> list[str]:
    """The sections whose every setting is set by the main agent (the screen greys them)."""
    bloquees = cles_reglees_par_le_principal(configurations)
    if not bloquees:
        return []
    return [s for s in cl.SECTIONS if (cles := cl.cles_de_la_section(s)) and all(c in bloquees for c in cles)]


def calculer_l_application(
    valeurs: Mapping[str, Any],
    sections: list[str],
    base: Mapping[str, Any],
    *,
    cles_de_l_organisation: Mapping[str, Any] | None = None,
    org_effectif: Any | None = None,
    reglees_par_le_principal: frozenset[str] = frozenset(),
) -> tuple[dict[str, Any], ResultatApplication]:
    """The settings the agent would hold after the template, and what happened to each.

    Pure: ``base`` is the agent's active configuration, ``cles_de_l_organisation`` the organization's
    configuration with its real keys (the same shapes as the agent's: v2 and per-service), only read to
    find a key for a provider the agent has none for. Nothing is mutated."""
    nouveau = copy.deepcopy(dict(base or {}))
    choisies = [s for s in cl.SECTIONS if s in sections]
    posees: list[str] = []
    retirees: list[str] = []
    non_appliquees: list[ReglageNonApplique] = []
    sans_cle: list[str] = []
    vues: set[str] = set()

    for section in choisies:
        for cle in cl.cles_a_appliquer(section):
            if cle in vues:
                continue
            if cle in reglees_par_le_principal:
                # A specialised agent's common setting is the main agent's: never written here.
                vues.add(cle)
                if cle in valeurs or cle in base:
                    non_appliquees.append(ReglageNonApplique(cle=cle, raison=RAISON_REGLEE_PAR_LE_PRINCIPAL))
                continue
            groupe = cl.groupe_atomique_de(cle)
            if groupe is not None:
                vues.update(groupe)
                _appliquer_un_groupe(
                    groupe, valeurs, base, nouveau, cles_de_l_organisation, org_effectif,
                    posees, retirees, non_appliquees, sans_cle,
                )
                continue
            vues.add(cle)
            if cle in valeurs:
                recu = cl.valeur_pour_lagent(cle, valeurs[cle], base.get(cle))
                cl.reporter_les_cles(recu, base.get(cle))
                nouveau[cle] = recu
                posees.append(cle)
            elif cle in nouveau:
                del nouveau[cle]
                retirees.append(cle)
    resultat = ResultatApplication(
        ecrit=False,
        sections=choisies,
        posees=posees,
        retirees=retirees,
        non_appliquees=non_appliquees,
        fournisseurs_sans_cle=sans_cle,
    )
    return nouveau, resultat


def _appliquer_un_groupe(
    groupe: tuple[str, ...],
    valeurs: Mapping[str, Any],
    base: Mapping[str, Any],
    nouveau: dict[str, Any],
    cles_org: Mapping[str, Any] | None,
    org_effectif: Any | None,
    posees: list[str],
    retirees: list[str],
    non_appliquees: list[ReglageNonApplique],
    sans_cle: list[str],
) -> None:
    """The bricks go together or not at all: half a pair (a full configuration and per-service overlays
    of another provider) would run a call on something nobody chose."""
    candidat = {c: v for c, v in nouveau.items() if c not in groupe}
    venant_du_modele = [c for c in groupe if c in valeurs]
    for cle in venant_du_modele:
        recu = cl.valeur_pour_lagent(cle, valeurs[cle], base.get(cle))
        cl.reporter_les_cles(recu, base.get(cle))
        if cles_org is not None and cle in (_CLE_V2, _CLE_PAR_SERVICE):
            cl.reporter_les_cles(recu, cles_org.get(cle) if cle in cles_org else None)
        candidat[cle] = recu
    try:
        _valider_les_briques(candidat, org_effectif)
    except Exception as erreur:  # noqa: BLE001 -- anything that stops the bricks from compiling
        manquants = cl.fournisseurs_sans_cle([candidat.get(_CLE_V2), candidat.get(_CLE_PAR_SERVICE)])
        for fournisseur in manquants:
            if fournisseur not in sans_cle:
                sans_cle.append(fournisseur)
        for cle in venant_du_modele or list(groupe[:1]):
            if cle == "mark_per_service_override":
                continue
            non_appliquees.append(
                ReglageNonApplique(
                    cle=cle,
                    raison="cle-manquante" if manquants else "invalide",
                    detail=None if manquants else type(erreur).__name__,
                )
            )
        return
    for cle in groupe:
        if cle in venant_du_modele:
            nouveau[cle] = candidat[cle]
            posees.append(cle)
        elif cle in nouveau:
            del nouveau[cle]
            retirees.append(cle)


async def _cles_de_l_organisation(organization_id: int) -> tuple[dict[str, Any], Any | None]:
    """The organization's model configuration with its real keys, in the shapes the agent's settings take:
    only used to find a key for a provider the agent holds none for (the same fallback the route that
    saves an agent uses). Unreadable: nothing found, the answer then says which providers lack a key."""
    try:
        from api.services.configuration.ai_model_configuration import (
            get_resolved_ai_model_configuration,
        )

        resolue = await get_resolved_ai_model_configuration(organization_id=organization_id)
        cles: dict[str, Any] = {}
        if resolue.organization_configuration is not None:
            cles[_CLE_V2] = resolue.organization_configuration.model_dump(mode="json", exclude_none=True)
        cles[_CLE_PAR_SERVICE] = resolue.effective.model_dump(mode="json", exclude_none=True)
        return cles, resolue.effective
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[.mark] Model configuration of organization {organization_id} unreadable: {type(erreur).__name__}")
        return {}, None


async def appliquer_un_modele(
    organization_id: int,
    modele_id: str,
    workflow_id: int,
    sections: list[str],
    *,
    a_blanc: bool,
    verifier,
) -> ResultatApplication:
    """Apply a template to the DRAFT of an agent of the organization (M4, M5).

    ``verifier(configurations)`` is the route's own check of what would be written (the same validators as
    the save of an agent: a combination the save refuses is refused here, 422, nothing written)."""
    inconnues = [s for s in sections if s not in cl.SECTIONS]
    if inconnues:
        raise ModeleRefuse(f"Unknown section: {inconnues[0]}.")
    if not sections:
        raise ModeleRefuse("Tick at least one section.")
    stock = await lire_le_stock(organization_id)
    modele = trouver(stock, modele_id)
    element = await lib.lire_le_modele(modele_id)
    if element is not None and element.statut is Statut.REJETE:
        raise ModeleRefuse(
            f"This template is rejected ({element.courante.raison_rejet or 'no reason kept'}): it is not applied."
        )
    active = await configuration_active(workflow_id, organization_id)
    cles_org, effectif = await _cles_de_l_organisation(organization_id)
    nouveau, resultat = calculer_l_application(
        modele.valeurs,
        sections,
        active["configurations"],
        cles_de_l_organisation=cles_org,
        org_effectif=effectif,
        reglees_par_le_principal=cles_reglees_par_le_principal(active["configurations"]),
    )
    verifier(nouveau)
    if a_blanc:
        return resultat
    await db_client.update_workflow(
        workflow_id=workflow_id,
        name=None,
        workflow_definition=None,
        template_context_variables=None,
        workflow_configurations=nouveau,
        organization_id=organization_id,
    )
    # An agent that is the main one of a group hands its common settings to its specialised agents, as
    # every save of the agent does (one gesture, idempotent, never raises).
    from api.services.groupe.groupe import recopier_dans_les_specialises

    await recopier_dans_les_specialises(workflow_id, organization_id)
    stock = await lire_le_stock(organization_id)
    stock.applications[await cle_de_la_mention(workflow_id)] = MentionApplication(
        modele_id=modele.id,
        nom=modele.nom,
        applique_le=datetime.now(UTC),
        sections=resultat.sections,
    )
    await ecrire_le_stock(organization_id, stock)
    return resultat.model_copy(update={"ecrit": True})


async def cle_de_la_mention(workflow_id: int) -> str:
    """[.mark] Partie 3, SA-L3d (audit 12 § 2, « blocs et modèles : suivre ou rester se décide PAR BRANCHE ») : la clé de la mention
    d'un agent. La principale garde la clé d'avant (l'identifiant de l'agent : aucune mention existante n'est réécrite) ; une branche
    ouverte a la sienne (``agent:branche``), donc le modèle appliqué (et sa version) se garde par branche."""
    ouverte = (await db_client.branche_ouverte_de(workflow_id)).branch_id
    return str(workflow_id) if ouverte is None else f"{workflow_id}:{ouverte}"


async def mention_de_l_agent(organization_id: int, workflow_id: int) -> MentionApplication | None:
    """The mention an agent of the organization keeps (M4), the one of the branch the request opened (SA-L3d). 404 for another
    organization's agent."""
    workflow = await db_client.get_workflow(workflow_id, organization_id=organization_id)
    if not workflow:
        raise ModeleRefuse("Agent not found.", statut=404)
    stock = await lire_le_stock(organization_id)
    return stock.applications.get(await cle_de_la_mention(workflow_id))


async def sections_reglees_par_le_principal_de_l_agent(organization_id: int, workflow_id: int) -> list[str]:
    """The sections the main agent sets for this agent (empty unless it is a specialised one)."""
    active = await configuration_active(workflow_id, organization_id)
    return sections_reglees_par_le_principal(active["configurations"])
