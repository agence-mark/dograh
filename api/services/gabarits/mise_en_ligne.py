"""[.mark] Chantier Partie 1, tranche 10B-f2 : ce qui refuse la MISE EN LIGNE d'un agent installé depuis un gabarit.

Seul le nom est exigé à l'installation ; la commune et le service ouvert manquants laissent l'agent s'installer « à compléter » mais refusent sa mise en ligne.
Un seul endroit les lit : la porte de publication (``builder/tests_agent/publication.verifier_avant_publication``), par laquelle passent tous les gestes qui mettent
une version en ligne (inventaire : ``test_p1f_lot10b_f2_valeurs.py``). Les refus portent un identifiant ``genere-donnee-…`` : comme les tests générés rouges, ils
ne se forcent que par l'équipe .mark (``diffusion.forcage_permis``).
"""

from __future__ import annotations

from typing import Any

import asyncpg
from loguru import logger

from api.services.gabarits import formulaire as F

RAISONS = {
    "adresse": ("the establishment's town is not filled in: the agent cannot say where the restaurant is", "donnee_manquante_commune"),
    "services": ("no service is open (takeaway, delivery, dine-in): the agent cannot say what the restaurant offers", "donnee_manquante_services"),
}


async def donnees_manquantes_pour_la_mise_en_ligne(organization_id: int, workflow_id: int) -> list[dict[str, Any]]:
    """Les refus de mise en ligne de l'agent ``workflow_id`` (vide s'il n'est pas installé depuis un gabarit ou si tout est dit). Lit la base du client : ce qui a
    été complété à l'écran après l'installation compte, sans réinstaller ; si la base est injoignable, le formulaire gardé à l'installation fait foi."""
    from api.db import db_client
    from api.services.gabarits.installation import ErreurInstallation

    application = await db_client.application_de(organization_id, workflow_id)
    if application is None:
        return []
    formulaire = application["formulaire"]
    try:
        from api.db.bases_clients.restauration_formulaire import faits_de_l_etablissement
        from api.services.gabarits.installation import _base_du_client

        connexion = await _base_du_client(organization_id)
        try:
            faits = await faits_de_l_etablissement(connexion, formulaire["etablissement_id"])
        finally:
            await connexion.close()
    except (OSError, asyncpg.PostgresError, ErreurInstallation) as erreur:  # une base injoignable ne dit pas « donnée manquante » : le formulaire gardé décide
        logger.warning(f"[.mark] Client database not read for the go-live data check of agent {workflow_id} ({type(erreur).__name__}).")
        faits = {}
    return [
        {"slug": f"genere-donnee-{cle}", "nom": f"Donnée à renseigner : {F.DONNEES[cle].libelle}", "raison": RAISONS[cle][0], "code": RAISONS[cle][1], "parametres": {}}
        for cle in F.controler(formulaire, {k: faits[k] for k in ("adresse", "services") if k in faits}).mise_en_ligne_refusee
    ]
