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
from api.services.gabarits import trous as T

CLE_CONFLITS = "conflits_d_actualisation"  # dans ``retouches`` de l'application : {étape: [trous que l'étape retouchée à la main n'a pas reçus]}
TEXTE_PERIME = ("the agent's texts still carry « non renseigné » for data the establishment now has: save the establishment sheet again to rewrite them", "texte_non_a_jour")
RAISONS = {
    "adresse": ("the establishment's town is not filled in: the agent cannot say where the restaurant is", "donnee_manquante_commune"),
    "services": ("no service is open (takeaway, delivery, dine-in): the agent cannot say what the restaurant offers", "donnee_manquante_services"),
    "zones.minimum": ("a delivery zone has no minimum order filled in: the agent cannot say it", "donnee_manquante_zone_minimum"),
    "horaires": ("no opening hours are filled in: the agent cannot say when the restaurant is open", "donnee_manquante_horaires"),
}


def _feuilles(o: Any, sortie: list[str]) -> list[str]:
    if isinstance(o, dict):
        for v in o.values():
            _feuilles(v, sortie)
    elif isinstance(o, list):
        for v in o:
            _feuilles(v, sortie)
    elif isinstance(o, str):
        sortie.append(o)
    return sortie


def le_brouillon_porte_un_trou_vide(brouillon: Any) -> bool:
    """10B-f2 (D1) : le brouillon dit encore « non renseigné » (le marqueur d'un trou vide, ``trous.NON_RENSEIGNE``) : ses textes n'ont pas suivi la fiche."""
    return any(T.NON_RENSEIGNE in feuille for feuille in _feuilles(getattr(brouillon, "workflow_json", None) or {}, []))


def _zones_dites(formulaire: Any, faits: dict[str, Any], cle: str) -> str:
    """« zone X : minimum à compléter », une par zone (D3) ; rien pour les autres refus."""
    if cle != "zones.minimum":
        return ""
    return " (" + "; ".join(f"zone {z} : minimum à compléter" for z in F.zones_sans_minimum(F.completer(formulaire), faits)) + ")"


async def donnees_manquantes_pour_la_mise_en_ligne(organization_id: int, workflow_id: int, brouillon: Any = None) -> list[dict[str, Any]]:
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
    refus = [
        {"slug": f"genere-donnee-{cle}", "nom": f"Donnée à renseigner : {F.DONNEES[cle].libelle}", "raison": RAISONS[cle][0] + _zones_dites(formulaire, faits, cle), "code": RAISONS[cle][1], "parametres": {}}
        for cle in F.controler(formulaire, {k: faits[k] for k in ("adresse", "services", "horaires", "zones.ecrites") if k in faits}).mise_en_ligne_refusee
    ]
    conflits = (application.get("retouches") or {}).get(CLE_CONFLITS) or {}
    if conflits or le_brouillon_porte_un_trou_vide(brouillon):  # D2-33 : tout conflit est annoncé, même quand la retouche a retiré le marqueur « non renseigné »
        dit = "".join(f" ; étape {etape} retouchée à la main : {', '.join(trous) or 'une valeur de la fiche'} n'a pas pu y être mis" for etape, trous in sorted(conflits.items()))
        refus.append({"slug": "genere-donnee-textes", "nom": "Textes de l'agent à réécrire d'après la fiche", "raison": TEXTE_PERIME[0] + dit, "code": TEXTE_PERIME[1], "parametres": {"conflits": conflits}})
    return refus
