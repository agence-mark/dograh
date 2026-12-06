"""[.mark] Which database an organization is attached to, and what its screen shows (B4).

``BASE_CLIENT`` in ``organization_configurations`` holds the NAME only; the server,
user and password are the installation's (``MARK_BASES_CLIENTS_URL``).

⛔ Tenant isolation: the name is the organization's own setting, read by its
``organization_id``; nothing in a request can point a call or a screen at another
organization's database.
"""

from __future__ import annotations

from datetime import UTC, datetime

from loguru import logger

from api.db import db_client
from api.db.bases_clients.connexion import (
    BaseClientIndisponible,
    CompteSansDroits,
    connecter,
    serveur_configure,
    verifier_nom,
    version_attendue,
)
from api.enums import OrganizationConfigurationKey
from api.schemas.base_client import Conservation, EtatBaseClient, RattachementBaseClient

CLE = OrganizationConfigurationKey.BASE_CLIENT.value


def auteur_de(user) -> str:
    """Who wrote, as ``journal_modif`` records it: never a name or an address, the account's id.
    The one exception (C7): a write made by the portal with the organization's API key carries the
    real author in ``X-Mark-Auteur`` (« portail : first name name »), read by the authentication,
    followed by the key's account (review of 16/10: the journal still says which key wrote)."""
    compte = f"dograh:{getattr(user, 'provider_id', None) or getattr(user, 'id', '?')}"
    reel = getattr(user, "mark_auteur", None)
    if isinstance(reel, str) and reel:
        return f"{reel} ({compte})"
    return compte


async def lire_rattachement(organization_id: int | None) -> RattachementBaseClient:
    """Never raises: unreadable = not attached (the call of before)."""
    if organization_id is None:
        return RattachementBaseClient()
    try:
        ligne = await db_client.get_configuration(organization_id, CLE)
        if ligne is None or not ligne.value:
            return RattachementBaseClient()
        return RattachementBaseClient.model_validate(ligne.value)
    except Exception as erreur:  # noqa: BLE001
        logger.warning(
            f"[.mark] Client database attachment of organization {organization_id} unreadable: {type(erreur).__name__}"
        )
        return RattachementBaseClient()


async def nom_de_la_base(organization_id: int | None) -> str | None:
    return (await lire_rattachement(organization_id)).nom_base


class BaseDejaRattachee(ValueError):
    """The database is another organization's: never attach it (tenant isolation)."""


async def verifier_libre(organization_id: int, nom_base: str) -> None:
    """Refuse a database name already attached to ANOTHER organization."""
    for organisation, nom in await organisations_rattachees():
        if nom == nom_base and organisation != organization_id:
            raise BaseDejaRattachee(
                f"« {nom_base} » is attached to another organization: it cannot be attached here."
            )


async def rattacher(
    organization_id: int, nom_base: str | None
) -> RattachementBaseClient:
    if nom_base:
        verifier_nom(nom_base)
        await verifier_libre(organization_id, nom_base)
    reglage = RattachementBaseClient(
        nom_base=nom_base or None, rattachee_le=datetime.now(UTC) if nom_base else None
    )
    await db_client.upsert_configuration(
        organization_id, CLE, reglage.model_dump(mode="json")
    )
    return reglage


async def organisations_rattachees() -> list[tuple[int, str]]:
    """Every (organization, database name) attached: the night resync's list."""
    lignes = await db_client.get_all_configurations_by_key(CLE)
    sortie = []
    for ligne in lignes:
        try:
            reglage = RattachementBaseClient.model_validate(ligne["value"] or {})
        except Exception:  # noqa: BLE001
            continue
        if reglage.nom_base:
            sortie.append((ligne["organization_id"], reglage.nom_base))
    return sortie


async def etat(organization_id: int, refus: list[str] | None = None) -> EtatBaseClient:
    from api.db.bases_clients.etat import lire_etat

    nom = await nom_de_la_base(organization_id)
    resultat = EtatBaseClient(
        serveur_configure=serveur_configure(),
        nom_base=nom,
        version_attendue=version_attendue(),
        refus=refus or [],
    )
    if not nom:
        return resultat
    try:
        connexion = await connecter(nom)
    except CompteSansDroits as erreur:
        resultat.erreur = str(erreur)
        resultat.a_mettre_a_niveau = True
        return resultat
    except BaseClientIndisponible as erreur:
        resultat.erreur = str(erreur)
        return resultat
    try:
        resultat.joignable = True
        (
            resultat.version,
            resultat.derniere_ecriture,
            resultat.conservation,
        ) = await lire_etat(connexion)
    finally:
        await connexion.close()
    return resultat


async def regler_conservation(
    organization_id: int, lignes: list[Conservation], auteur: str
) -> None:
    """Change durations only (B2: bounded, logged). A table not already in the policy is refused."""
    from api.db.bases_clients.etat import regler_conservation as ecrire_conservation

    nom = await nom_de_la_base(organization_id)
    if not nom:
        raise BaseClientIndisponible(
            "No client database is attached to this organization."
        )
    connexion = await connecter(nom)
    try:
        await ecrire_conservation(connexion, lignes, auteur)
    finally:
        await connexion.close()
