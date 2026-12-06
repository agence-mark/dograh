"""[.mark] The notification addresses (A5, PN6): where a failure is told.

Two lists: the organization's own (``adresses_notification`` of its preferences, theme
« Organization »: only its own calls) and the .mark addresses of the installation (all
calls), kept in .mark's organization (decision of Evan, 07/10, n° 319:
``services/apres_appel/installation.py``). A failed after-call step, a failed night task,
a call to call back after a breakdown go to both (P3 ter: two mails, the full text to the
organization, a short one without any customer data to .mark: ``texte_court_de_panne``).

The mail leaves through the organization's mail server; an organization without one uses
the installation's backup server (same settings, its password a key of .mark's « Keys »).
Neither: the failure stays in the log and on screen, never silent. The former variables
``MARK_ADRESSES_NOTIFICATION`` and ``MARK_SMTP_URL`` are gone (one place, on screen).

⛔ A notification never raises: telling a failure must not make a second one.
"""

from __future__ import annotations

from loguru import logger

from api.services.apres_appel import mail
from api.services.apres_appel.installation import lire_installation
from api.services.apres_appel.reglages import adresses_de_lorganisation, lire_reglages


async def smtp_de_secours_configure() -> bool:
    _, reglages = await lire_installation()
    return reglages.smtp.configure


# P3 ter (Q-N1, note de Pierre du 04/12 § 2a) : une panne de NOTRE infrastructure part en deux envois : le restaurant lit le texte complet (il rappelle son client), .mark lit ce texte court,
# fait d'un type de panne (liste fermée, jamais un texte libre) et de l'organisation : aucune donnée du client.
TYPES_DE_PANNE_D_INFRASTRUCTURE = {
    "apres_appel": "étape d'après-appel en échec",
    "purge_de_nuit": "purge de nuit en échec",
    "purge_de_conservation": "purge de conservation en échec",
    "appel_a_rappeler": "appel à rappeler après une panne",
    "appels_perdus": "appels perdus pendant une panne",
}
PANNE_GENERIQUE = "panne de .mark"


def texte_court_de_panne(type_de_panne: str, organization_id: int | None) -> tuple[str, str]:
    """Le sujet et le texte que .mark reçoit pour une panne ``type_de_panne`` (une clé de ``TYPES_DE_PANNE_D_INFRASTRUCTURE``, sinon la panne générique) : jamais une donnée du client."""
    libelle = TYPES_DE_PANNE_D_INFRASTRUCTURE.get(type_de_panne, PANNE_GENERIQUE)
    organisation = f"organisation {organization_id}" if organization_id is not None else "organisation inconnue"
    return f"Panne : {libelle} ({organisation})", f"Panne : {libelle}. Restaurant : {organisation}. Détail au portail.\n"


async def notifier(organization_id: int | None, sujet: str, texte: str, *, portee: str) -> list[str]:
    """Send the alert; returns the addresses it went to (empty: nowhere, logged).

    ``portee`` (clôture, D19 ; P3 ter, Q-N1 : plus de valeur par défaut, chaque appel dit la sienne en clair) : ``organisation`` ou ``mark`` seulement ; ``tous`` (l'organisation et .mark,
    le même texte aux deux) n'existe plus que pour un réglage choisi par l'organisation, jamais en restauration. Une autre valeur n'envoie à personne (jamais un envoi large sur une faute de frappe)."""
    destinataires: list[str] = []
    if portee not in ("tous", "organisation", "mark"):
        logger.warning(f"[.mark] Alert not sent: unknown audience {portee!r}")
        return []
    try:
        if organization_id is not None and portee in ("tous", "organisation"):
            destinataires += await adresses_de_lorganisation(organization_id)
        organisation_mark, installation = await lire_installation()
        for adresse in installation.adresses_notification if portee in ("tous", "mark") else []:
            if adresse.lower() not in {d.lower() for d in destinataires}:
                destinataires.append(adresse)
        if not destinataires:
            logger.error(f"[.mark] Alert with no notification address: {sujet}")
            return []
        sujet_complet = f"[.mark] {sujet}"
        if organization_id is not None:
            reglages = await lire_reglages(organization_id)
            if reglages.smtp.configure:
                await mail.envoyer(
                    reglages.smtp, organization_id, destinataires, sujet_complet, texte
                )
                return destinataires
        if organisation_mark is not None and installation.smtp.configure:
            await mail.envoyer(
                installation.smtp,
                organisation_mark,
                destinataires,
                sujet_complet,
                texte,
            )
            return destinataires
        logger.error(f"[.mark] Alert not mailed (no mail server): {sujet}")
        return []
    except Exception as erreur:  # noqa: BLE001
        logger.error(
            f"[.mark] Alert not mailed ({type(erreur).__name__}: {erreur}): {sujet}"
        )
        return []
