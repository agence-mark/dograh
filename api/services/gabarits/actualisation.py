"""[.mark] Chantier Partie 1, tranche 10B-f2 (D1) : le prompt d'un agent installé suit ce que la base du client dit, jamais le formulaire figé à l'installation.

Consigne d'Evan : « un nouveau restau se configure en quelques clics, que des valeurs dynamiques ». Un restaurant installé au nom seul a un prompt qui dit « non renseigné » ;
quand la commune, la salle ou l'emporter sont complétés à l'écran, les textes de l'agent sont réécrits d'après la base, par le même calcul que l'installation (les trous du
formulaire complété des faits de la base, ``definition_de_l_etape``) et la même fusion à trois que la diffusion d'une version (``diffusion.fusion_a_trois``) : une retouche
faite à la main est gardée, un morceau intact est réécrit.

* Les chemins qui écrivent la fiche ou les services l'appellent après leur écriture (inventaire : ``test_p1f_lot10b_f2_valeurs_vivantes.py``) ; la fonction ne lève jamais :
  une réécriture ratée ne fait pas échouer l'enregistrement d'une fiche, mais la porte de mise en ligne refuse alors tant que le marqueur d'un trou vide reste dans le brouillon.
* L'agent dont la branche principale est protégée (publié par une personne) n'est pas écrit en place : la réécriture va sur une branche de brouillon, relue puis fusionnée.
* Un agent d'une AUTRE version du gabarit que celle du serveur est laissé à la diffusion (jamais une montée de version par une simple fiche).
* Aucune dépense : ni modèle ni tiers.
"""

from __future__ import annotations

import asyncpg
from loguru import logger
from sqlalchemy.exc import SQLAlchemyError

from api.db import db_client
from api.db.gabarits_client import etapes_de
from api.db.protection_principale import PrincipaleProtegee
from api.services.gabarits import diffusion as D
from api.services.gabarits import formulaire as F
from api.services.gabarits import gabarit as G
from api.services.gabarits import installation as I
from api.services.gabarits import styles as ST
from api.services.gabarits import trous as T
from api.services.gabarits.forme import FormeAMonter

NOM_DE_LA_BRANCHE = "Mise à jour d'après la fiche"
# Ce qui peut rater sans que l'enregistrement d'une fiche ne rate : la base, la couche de données, un trou ou un style que le gabarit ne sait pas remplir.
ECHECS_PERMIS = (OSError, asyncpg.PostgresError, SQLAlchemyError, ValueError, KeyError, TypeError, I.ErreurInstallation, T.TrouManquant, ST.StyleInconnu, FormeAMonter)


def formulaire_d_apres_la_base(formulaire: dict, faits: dict) -> dict:
    """Le formulaire gardé à l'installation, où l'adresse et les services sont ceux que la base dit AUJOURD'HUI (elle fait foi, comme pour la porte de mise en ligne)."""
    return {**formulaire, "adresse": dict(faits.get("adresse") or {}), "services": list(faits.get("services") or [])}


def _base_apres(base: dict, nouvelle: dict, prendre: list[str]) -> dict:
    """La base des retouches (ce que le gabarit a installé) une fois les morceaux ``prendre`` réécrits ; les morceaux gardés (retouchés) restent ceux d'avant."""
    sortie = {**base, "noeuds": dict(base.get("noeuds") or {})}
    for k in prendre:
        if k == "sorties":
            sortie["sorties"] = nouvelle.get("sorties") or []
        elif k == D.MORCEAU_VERSION:
            if I.CLE_DE_LA_VERSION in nouvelle:
                sortie[I.CLE_DE_LA_VERSION] = nouvelle[I.CLE_DE_LA_VERSION]
        else:
            ident = k.split(":", 1)[1]
            if ident in (nouvelle.get("noeuds") or {}):
                sortie["noeuds"][ident] = nouvelle["noeuds"][ident]
            else:
                sortie["noeuds"].pop(ident, None)
    return sortie


async def _ecrire(org: int, wid: int, user_id: int, definition: dict) -> None:
    """Le brouillon de l'agent ; sur une principale protégée, une branche de brouillon à relire (jamais un refus de l'enregistrement de la fiche)."""
    try:
        await db_client.update_workflow(
            workflow_id=wid, name=None, workflow_definition=definition, template_context_variables=None, workflow_configurations=None, organization_id=org
        )
    except PrincipaleProtegee:
        await D._ecrire_sur_une_branche(org, wid, user_id, NOM_DE_LA_BRANCHE, definition)


async def _actualiser_une_application(a: dict, connexion) -> bool:
    """Réécrit les textes d'une application d'après la base ; rend vrai si quelque chose a changé."""
    g = G.charger(a["gabarit_nom"])
    if g.version != a["gabarit_version"]:
        return False  # une autre version du gabarit : c'est à la diffusion de la poser
    from api.db.bases_clients.restauration_formulaire import faits_des_textes

    org = a["organization_id"]
    formulaire = formulaire_d_apres_la_base(a["formulaire"], await faits_des_textes(connexion, a["formulaire"]["etablissement_id"]))
    valeurs = D.valeurs_des_trous_de_l_application(g, {**a, "formulaire": formulaire})
    if valeurs == a["trous"] and formulaire == a["formulaire"]:
        return False
    etapes = etapes_de(a["agents"])
    passages, _a_poser = await I._passages_a_poser(org, etapes)  # lu seulement : les outils de passage existent déjà
    base_par_etape = dict((a.get("retouches") or {}).get("base") or {})
    for etape, wid in etapes.items():
        actuel = await D._etat_actuel(wid)
        actuelle_def = getattr(actuel, "workflow_json", None) or {}
        agent = await db_client.get_workflow(wid, organization_id=org)
        nouvelle_def = await I.definition_de_l_etape(g, etape, valeurs, org, agent.user_id, passages)
        nouvelle_forme = I.forme_de_l_agent(nouvelle_def)
        base = base_par_etape.get(etape) or {}
        prendre, _conflits = D.fusion_a_trois(base, I.forme_de_l_agent(actuelle_def), nouvelle_forme)
        if prendre:
            await _ecrire(org, wid, agent.user_id, D.appliquer_la_fusion(actuelle_def, nouvelle_def, prendre))
        base_par_etape[etape] = _base_apres(base, nouvelle_forme, prendre)
    await db_client.ecrire_l_application(
        org, a["workflow_id"], trous=dict(valeurs), formulaire=formulaire, retouches={**(a.get("retouches") or {}), "base": base_par_etape},
        empreinte_retouches=I.empreinte(base_par_etape),
    )
    return True


async def actualiser_les_textes(organization_id: int, *, etablissement_id: int | None = None, cle: str | None = None) -> list[int]:
    """Réécrit les textes des agents installés de CETTE organisation qui servent l'établissement (``etablissement_id`` de la base, ou ``cle`` de la fiche) ; sans l'un ni l'autre,
    tous ceux de l'organisation. Rend les agents principaux dont les textes ont changé. Ne lève jamais (voir l'en-tête)."""
    ecrits: list[int] = []
    try:
        applications = await D._toutes_les_applications(G.RESTAURATION, organization_id)
        voulues = [a for a in applications if (etablissement_id is None or a["formulaire"].get("etablissement_id") == etablissement_id) and (cle is None or a["formulaire"].get("cle") == cle)]
        if not voulues:
            return ecrits
        connexion = await I._base_du_client(organization_id)
    except ECHECS_PERMIS as erreur:
        logger.warning(f"[.mark] Texts of the installed agents not refreshed for organization {organization_id} ({type(erreur).__name__}).")
        return ecrits
    try:
        for a in voulues:
            try:
                if await _actualiser_une_application(a, connexion):
                    ecrits.append(a["workflow_id"])
            except ECHECS_PERMIS as erreur:
                logger.warning(f"[.mark] Texts of agent {a['workflow_id']} not refreshed from the establishment ({type(erreur).__name__}); the go-live gate will say so.")
    finally:
        await connexion.close()
    return ecrits
