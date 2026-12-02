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

import asyncio
from datetime import UTC, datetime

from loguru import logger

from api.db import db_client
from api.db.gabarits_client import etapes_de
from api.db.protection_principale import PrincipaleProtegee
from api.services.gabarits import diffusion as D
from api.services.gabarits import gabarit as G
from api.services.gabarits import installation as I
from api.services.gabarits.mise_en_ligne import CLE_CONFLITS

NOM_DE_LA_BRANCHE = "Mise à jour d'après la fiche"
ESPACE_DES_ACTUALISATIONS = 7_301  # le même espace que les fiches (``stockage.ESPACE_DU_VERROU``), une autre clé : les deux ne s'attendent pas


def formulaire_d_apres_la_base(formulaire: dict, faits: dict) -> dict:
    """Le formulaire gardé à l'installation, où l'adresse et les services sont ceux que la base dit AUJOURD'HUI (elle fait foi, comme pour la porte de mise en ligne)."""
    return {**formulaire, "adresse": dict(faits.get("adresse") or {}), "services": list(faits.get("services") or [])}


def _base_apres(base: dict, nouvelle: dict, prendre: list[str], actuelle: dict | None = None) -> dict:
    """La base des retouches (ce que le gabarit a installé) une fois les morceaux ``prendre`` réécrits ; les morceaux gardés (retouchés) restent ceux d'avant.
    Un morceau dont le texte actuel est DÉJÀ le nouveau (une réécriture coupée après son écriture, avant la base) s'aligne aussi : ce n'est pas une retouche."""
    sortie = {**base, "noeuds": dict(base.get("noeuds") or {})}
    neuf, present = D._morceaux(nouvelle), D._morceaux(actuelle or {})
    deja = [k for k, v in present.items() if k in neuf and neuf[k] == v and k not in prendre]
    for k in [*prendre, *deja]:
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


def _valeur_portee(neuve: str, ancienne: str | None, definition: dict) -> bool:
    """D2-33 : l'étape porte déjà la valeur neuve du trou (une personne l'a écrite) ; une valeur neuve vide est portée quand l'ancienne n'y est plus."""
    texte = "\n".join(_feuilles_du_texte(definition))
    return (neuve in texte) if neuve else not (ancienne and ancienne in texte)


def _feuilles_du_texte(o, sortie: list[str] | None = None) -> list[str]:
    sortie = [] if sortie is None else sortie
    if isinstance(o, dict):
        for v in o.values():
            _feuilles_du_texte(v, sortie)
    elif isinstance(o, list):
        for v in o:
            _feuilles_du_texte(v, sortie)
    elif isinstance(o, str):
        sortie.append(o)
    return sortie


async def _valeurs_de_la_fiche(g, a: dict, connexion) -> tuple[dict, dict]:
    """La fiche relue dans la base et les valeurs des trous qui en découlent (``(formulaire, valeurs)``)."""
    from api.db.bases_clients.restauration_formulaire import faits_des_textes

    formulaire = formulaire_d_apres_la_base(a["formulaire"], await faits_des_textes(connexion, a["formulaire"]["etablissement_id"]))
    return formulaire, D.valeurs_des_trous_de_l_application(g, {**a, "formulaire": formulaire})


async def garder_la_retouche(organization_id: int, workflow_id: int, etape: str, user_id: int) -> bool:
    """I4 (audit D2) : « garder ma retouche » : la personne dit que le texte de CETTE étape, écrit à la main, est le bon malgré la fiche. Le conflit de l'étape est levé jusqu'au
    prochain changement de la fiche pour ces trous ; qui et quand sont écrits dans ``retouches["gardees"]``. ``False`` s'il n'y a pas de conflit sur cette étape. Rien n'est réécrit dans l'agent."""
    a = await db_client.application_de(organization_id, workflow_id)
    if a is None:
        return False
    retouches = dict(a.get("retouches") or {})
    conflits = dict(retouches.get(CLE_CONFLITS) or {})
    trous = conflits.get(etape)
    if not trous:
        return False
    g = G.charger(a["gabarit_nom"])
    connexion = await I._base_du_client(organization_id)
    try:
        _, valeurs = await _valeurs_de_la_fiche(g, a, connexion)
    finally:
        await connexion.close()
    gardees = dict(retouches.get("gardees") or {})
    gardees[etape] = {"par": user_id, "le": datetime.now(UTC).isoformat(), "trous": sorted(trous), "signature": I.empreinte({k: valeurs[k] for k in trous})}
    del conflits[etape]
    retouches["gardees"] = gardees
    if conflits:
        retouches[CLE_CONFLITS] = conflits
    else:
        retouches.pop(CLE_CONFLITS, None)
    await db_client.ecrire_l_application(organization_id, a["workflow_id"], retouches=retouches)
    return True


async def _actualiser_une_application(a: dict, connexion) -> bool:
    """Réécrit les textes d'une application d'après la base ; rend vrai si quelque chose a changé."""
    g = G.charger(a["gabarit_nom"])
    if g.version != a["gabarit_version"]:
        return False  # une autre version du gabarit : c'est à la diffusion de la poser
    org = a["organization_id"]
    formulaire, valeurs = await _valeurs_de_la_fiche(g, a, connexion)
    if valeurs == a["trous"] and formulaire == a["formulaire"]:
        return False
    etapes = etapes_de(a["agents"])
    passages, _a_poser = await I._passages_a_poser(org, etapes)  # lu seulement : les outils de passage existent déjà
    base_par_etape = dict((a.get("retouches") or {}).get("base") or {})
    changes = sorted(k for k in valeurs if valeurs[k] != a["trous"].get(k))  # les trous qui changent : ce qu'une étape retouchée ne reçoit pas
    conflits_par_etape: dict[str, list[str]] = {}
    gardees = dict((a.get("retouches") or {}).get("gardees") or {})
    non_recus: set[str] = set()  # D2-33 : les trous qu'une étape retouchée n'a pas reçus : ils n'avancent pas (rien n'a été écrit)
    for etape, wid in etapes.items():
        actuel = await D._etat_actuel(wid)
        actuelle_def = getattr(actuel, "workflow_json", None) or {}
        agent = await db_client.get_workflow(wid, organization_id=org)
        nouvelle_def = await I.definition_de_l_etape(g, etape, valeurs, org, agent.user_id, passages)
        nouvelle_forme = I.forme_de_l_agent(nouvelle_def)
        base = base_par_etape.get(etape) or {}
        forme_actuelle = I.forme_de_l_agent(actuelle_def)
        prendre, conflits = D.fusion_a_trois(base, forme_actuelle, nouvelle_forme)
        if conflits:
            # D2-33 : gardé et annoncé par la porte de mise en ligne (une retouche à la main n'est jamais remplacée en silence) ; seuls restent en conflit les trous
            # que l'étape ne porte pas encore (la personne a pu écrire la valeur de la fiche elle-même).
            restants = [k for k in changes if not _valeur_portee(valeurs[k], a["trous"].get(k), actuelle_def)]
            gardee = (gardees.get(etape) or {})
            if restants and gardee.get("signature") == I.empreinte({k: valeurs[k] for k in restants}):
                restants = []  # I4 : « garder ma retouche » tient tant que la fiche n'a pas changé pour ces trous
            elif restants:
                gardees.pop(etape, None)  # la fiche a changé depuis le geste : il ne vaut plus, le conflit revient
            if restants:
                conflits_par_etape[etape] = restants
                non_recus.update(restants)
        if prendre:
            await _ecrire(org, wid, agent.user_id, D.appliquer_la_fusion(actuelle_def, nouvelle_def, prendre))
        base_par_etape[etape] = _base_apres(base, nouvelle_forme, prendre, forme_actuelle)
    await db_client.ecrire_l_application(
        org, a["workflow_id"], trous={k: v for k, v in {**valeurs, **{k: a["trous"].get(k) for k in non_recus}}.items() if v is not None}, formulaire=formulaire,
        retouches={**{k: v for k, v in (a.get("retouches") or {}).items() if k != CLE_CONFLITS}, "base": base_par_etape, **({"gardees": gardees} if gardees else {}), **({CLE_CONFLITS: conflits_par_etape} if conflits_par_etape else {})},
        empreinte_retouches=I.empreinte(base_par_etape),
    )
    return True


async def _sans_lever(coroutine, quoi: str):
    """Le résultat de la coroutine, ou ``None`` : toute exception est journalisée (son type seulement : ni donnée de la fiche ni texte du client) et jamais relevée.
    ``gather(return_exceptions=True)`` la rend en valeur ; une annulation de l'appelant reste une annulation."""
    resultat = (await asyncio.gather(coroutine, return_exceptions=True))[0]
    if isinstance(resultat, BaseException):
        logger.warning(f"[.mark] Texts of the installed agents not refreshed ({quoi}, {type(resultat).__name__}); the go-live gate will say so.")
        return None
    return resultat


async def _de_l_organisation(organization_id: int, etablissement_id: int | None, cle: str | None) -> list[dict]:
    applications = await D._toutes_les_applications(G.RESTAURATION, organization_id)
    return [a for a in applications if (etablissement_id is None or a["formulaire"].get("etablissement_id") == etablissement_id) and (cle is None or a["formulaire"].get("cle") == cle)]


async def actualiser_les_textes(organization_id: int, *, etablissement_id: int | None = None, cle: str | None = None) -> list[int]:
    """Réécrit les textes des agents installés de CETTE organisation qui servent l'établissement (``etablissement_id`` de la base, ou ``cle`` de la fiche) ; sans l'un ni l'autre,
    tous ceux de l'organisation. Rend les agents principaux dont les textes ont changé. Ne lève JAMAIS, quelle que soit l'exception (voir l'en-tête)."""
    voulues = await _sans_lever(_de_l_organisation(organization_id, etablissement_id, cle), "reading the agents")
    if not voulues:
        return []
    connexion = await _sans_lever(I._base_du_client(organization_id), "reading the client database")
    if connexion is None:
        return []
    try:
        return await _sans_lever(_sous_verrou(connexion, organization_id, etablissement_id, cle), "refreshing under the lock") or []
    finally:
        await _sans_lever(connexion.close(), "closing the client database")


async def _sous_verrou(connexion, organization_id: int, etablissement_id: int | None, cle: str | None) -> list[int]:
    """T85 : les réécritures d'une même organisation se font l'une après l'autre (verrou consultatif de transaction dans la base du client, comme celui des fiches mais
    à part : la réécriture est appelée DEPUIS une écriture de fiche qui tient déjà le sien). La seconde relit les applications et la base APRÈS la première ; sinon la
    plus lente écrivait d'après une base périmée et laissait une base des retouches fausse (le changement suivant passait pour une retouche à la main)."""
    ecrits: list[int] = []
    async with connexion.transaction():
        await connexion.execute("SELECT pg_advisory_xact_lock($1, $2)", ESPACE_DES_ACTUALISATIONS, 2)
        for a in await _de_l_organisation(organization_id, etablissement_id, cle):
            if await _sans_lever(_actualiser_une_application(a, connexion), f"agent {a['workflow_id']}"):
                ecrits.append(a["workflow_id"])
    return ecrits
