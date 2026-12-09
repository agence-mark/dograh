"""[.mark] T49 (décision d'Evan) : le schéma des outils suit la version du gabarit de l'agent.

| N° | Exigence | Test |
|---|---|---|
| S6 | ``definition_de_l_etape`` pose la marque (``gabarit_version``) sur chaque nœud, et le DTO la garde | ``test_installation_ecrit_la_version`` |
| S7 | Diffusion 6 → 7 : la marque voyage avec les textes, un nœud que la 7 ne change pas (retouché ou non) passe aussi à 7, sans conflit ; un agent en conflit garde 6 | ``test_diffusion_fait_suivre_la_marque`` |
| S1 | Un nœud marqué 6 : la fonction vue par le modèle (``fiche``, ``lire``) = celle de ``6.json`` (description, cases, requis) | ``test_agent_en_6_recoit_le_schema_6`` |
| S2 | Un nœud marqué 7 : idem avec ``7.json`` | ``test_agent_en_7_recoit_le_schema_7`` |
| S3 | Barrière : en 6, ``second_numero`` n'est pas montré et la fiche qui le porte est refusée sur cette case ; en 7, acceptée | ``test_barriere_refuse_en_6_une_case_de_7`` |
| S4 | En 6, le texte d'état de ``reponse.obligatoire`` est celui de la 6 (crochet du connecteur et mécanisme commun) | ``test_textes_d_etat_suivent_la_version`` |
| S5 | Nœud sans marque : schéma courant, une ligne de journal par appel | ``test_agent_sans_marque_repli_dit`` |
| — | La réservation ignore la version : appelée avec, elle rend exactement la même chose (feu vert du coordinateur, 30/11) | ``test_la_reservation_ignore_la_version`` |

« À l'octet » : la fonction est comparée en JSON canonique (clés triées) ; l'ordre des clés à l'intérieur d'une case n'est pas celui du fichier
aujourd'hui déjà, en 7 comme en 6 (le rendu ``outil._propriete`` écrit ``description`` avant ``items``).
"""

from __future__ import annotations

import copy
import json
from types import SimpleNamespace

import pytest

from api.services.gabarits import diffusion as D
from api.services.gabarits import formulaire as F
from api.services.gabarits import gabarit as G
from api.services.gabarits import installation as I
from api.services.gabarits import styles as ST
from api.services.gabarits import trous as T
from api.services.gabarits.forme import FORME_ACTUELLE
from api.services.workflow.dto import get_node_data_model
from api.tests.mark.partie_1.test_l17_gabarit import FORMULAIRE_COMPLET


# --------------------------------------------------------------------------- S6 : l'installation écrit la marque


async def test_installation_ecrit_la_version(monkeypatch):
    g = G.charger()

    async def outil_pose(*_args, **_kwargs):
        return "outil-uuid"

    monkeypatch.setattr(I, "_outil_d_action", outil_pose)  # aucun outil créé en base : seule la définition compte ici
    monkeypatch.setattr(I, "_outil_de_transfert", outil_pose)  # idem pour l'outil de transfert de la version 7 (10B-d0)
    valeurs = T.valeurs_des_trous(g.trous, F.completer(FORMULAIRE_COMPLET), ST.textes())
    for etape in g.definition["etapes"]:
        definition = await I.definition_de_l_etape(g, etape, valeurs, 1, 1, [])
        types = {n["type"] for n in definition["nodes"]}
        assert {"globalNode", "endCall"} <= types, (etape, types)
        for n in definition["nodes"]:
            assert n["data"].get("gabarit_version") == g.version, (etape, n["id"])
            # le DTO de chaque type de nœud garde la marque (jamais perdue à la lecture du graphe)
            assert get_node_data_model(n["type"]).model_validate(n["data"]).gabarit_version == g.version, (etape, n["type"])
        assert I.forme_de_l_agent(definition)["gabarit_version"] == g.version
    assert I.forme_de_l_agent(definition)["forme"] == FORME_ACTUELLE  # la forme ne change pas de numéro (clé facultative)


def test_forme_sans_marque_inchangee():
    """Un agent installé avant la tranche (aucune marque) : sa forme reste celle d'avant, octet pour octet (aucune base à monter)."""
    graphe = {"nodes": [{"id": "1", "type": "startCall", "data": {"prompt": "a"}}], "edges": []}
    assert set(I.forme_de_l_agent(graphe)) == {"forme", "noeuds", "sorties"}


# --------------------------------------------------------------------------- S7 : la diffusion fait suivre la marque


def _definition(version: int, textes: dict[str, str]) -> dict:
    noeuds = [{"id": "g", "type": "globalNode", "position": {"x": 0, "y": 0}, "data": {"name": "g", "prompt": "Général", "gabarit_version": version}}]
    for i, (ident, texte) in enumerate(textes.items()):
        type_ = "startCall" if i == 0 else "agentNode"
        noeuds.append({"id": ident, "type": type_, "position": {"x": 0, "y": 0}, "data": {"name": ident, "prompt": texte, "gabarit_version": version}})
    return {"nodes": noeuds, "edges": [], "viewport": {"x": 0, "y": 0, "zoom": 1}}


def _retouche(definition: dict, ident: str, texte: str) -> dict:
    d = copy.deepcopy(definition)
    next(n for n in d["nodes"] if n["id"] == ident)["data"]["prompt"] = texte
    return d


def _marques(definition: dict) -> dict[str, int | None]:
    return {n["id"]: n["data"].get("gabarit_version") for n in definition["nodes"]}


def test_diffusion_fait_suivre_la_marque_dans_la_fusion():
    v6 = _definition(6, {"a": "A", "b": "B"})
    v7 = _definition(7, {"a": "A", "b": "B v7"})  # la 7 ne change pas le nœud « a »
    retouche = _retouche(v6, "a", "A propre au restaurant")  # le restaurateur a retouché « a »
    prendre, conflits = D.fusion_a_trois(I.forme_de_l_agent(v6), I.forme_de_l_agent(retouche), I.forme_de_l_agent(v7))
    assert conflits == [] and "version" in prendre and "noeud:b" in prendre and "noeud:a" not in prendre
    fusionnee = D.appliquer_la_fusion(retouche, v7, prendre)
    assert set(_marques(fusionnee).values()) == {7}  # tous ses nœuds, le retouché compris
    assert next(n for n in fusionnee["nodes"] if n["id"] == "a")["data"]["prompt"] == "A propre au restaurant"  # la retouche reste
    assert next(n for n in fusionnee["nodes"] if n["id"] == "b")["data"]["prompt"] == "B v7"  # les textes de la 7
    # une 7 qui ne change aucun texte de cet agent : seule la marque est prise
    seule = _definition(7, {"a": "A", "b": "B"})
    prendre, conflits = D.fusion_a_trois(I.forme_de_l_agent(v6), I.forme_de_l_agent(v6), I.forme_de_l_agent(seule))
    assert (prendre, conflits) == (["version"], [])
    assert set(_marques(D.appliquer_la_fusion(v6, seule, prendre)).values()) == {7}


def test_agent_d_avant_sans_marque_prend_la_marque_sans_conflit():
    """Un agent installé avant la tranche : sa base et sa définition n'ont pas de marque ; la diffusion de la 7 la pose, jamais en conflit."""
    ancien = _definition(6, {"a": "A"})
    for n in ancien["nodes"]:
        n["data"].pop("gabarit_version")
    v7 = _definition(7, {"a": "A"})
    prendre, conflits = D.fusion_a_trois(I.forme_de_l_agent(ancien), I.forme_de_l_agent(ancien), I.forme_de_l_agent(v7))
    assert (prendre, conflits) == (["version"], [])
    assert set(_marques(D.appliquer_la_fusion(ancien, v7, prendre)).values()) == {7}


def test_un_noeud_ajoute_a_la_main_ne_fait_pas_de_conflit():
    """Un nœud ajouté par le builder (sans marque) ne rend pas la marque « retouchée » : la diffusion reste sans conflit et le marque aussi."""
    v6 = _definition(6, {"a": "A"})
    ajoute = copy.deepcopy(v6)
    ajoute["nodes"].append({"id": "x", "type": "agentNode", "position": {"x": 0, "y": 0}, "data": {"name": "x", "prompt": "Ajouté"}})
    v7 = _definition(7, {"a": "A v7"})
    prendre, conflits = D.fusion_a_trois(I.forme_de_l_agent(v6), I.forme_de_l_agent(ajoute), I.forme_de_l_agent(v7))
    assert conflits == [] and "version" in prendre
    assert _marques(D.appliquer_la_fusion(ajoute, v7, prendre))["x"] == 7


async def test_diffusion_fait_suivre_la_marque(monkeypatch):
    """Le geste entier (``_diffuser_une_application``) : l'agent intact sur « a » et changé sur « b » part en branche, tout en 7 ; l'agent en
    conflit n'est pas écrit et garde 6 avec ses textes 6."""
    g = G.charger()
    assert g.version >= 7  # D2-P1 : le gabarit chargé est maintenant la 8 ; ce test pose ses propres définitions « nouvelles » (marquées 7), la marque écrite est celle du gabarit
    v6 = {"commande": _definition(6, {"a": "A", "b": "B"}), "reservation": _definition(6, {"c": "C", "d": "D"})}
    v7 = {"commande": _definition(7, {"a": "A", "b": "B v7"}), "reservation": _definition(7, {"c": "C", "d": "D v7"})}
    actuels = {"commande": _retouche(v6["commande"], "a", "A retouché"), "reservation": _retouche(v6["reservation"], "d", "D retouché")}
    wids = {"commande": 11, "reservation": 12}
    ecrites: dict[int, dict] = {}

    async def etat_actuel(wid):
        etape = next(e for e, w in wids.items() if w == wid)
        return SimpleNamespace(workflow_json=copy.deepcopy(actuels[etape]), workflow_configurations=D.etat_des_reglages(g.reglages))

    async def definition(_g, etape, *_args):
        return copy.deepcopy(v7[etape])

    async def passages(*_args):
        return [], []

    async def rien(*_args, **_kwargs):
        return None

    async def reglages(*_args):
        return g.reglages

    async def ecrire(org, wid, user_id, nom, definition_ecrite, reglages_ecrits=None):
        ecrites[wid] = definition_ecrite
        return {"etat": "branche_prete", "branche_id": 100 + wid}

    async def application(*_args, **_kwargs):
        return {}

    monkeypatch.setattr(D, "valeurs_des_trous_de_l_application", lambda *_a: {})
    monkeypatch.setattr(D, "_etat_actuel", etat_actuel)
    monkeypatch.setattr(D, "_reglages_de_la_version", reglages)
    monkeypatch.setattr(D, "_ecrire_sur_une_branche", ecrire)
    monkeypatch.setattr(I, "definition_de_l_etape", definition)
    monkeypatch.setattr(I, "_passages_a_poser", passages)
    monkeypatch.setattr(I, "_poser_les_passages", rien)
    monkeypatch.setattr(D.db_client, "ecrire_l_application", application)
    a = {
        "organization_id": 1, "workflow_id": 11, "gabarit_version": 6, "agents": dict(wids), "formulaire": {},
        "retouches": {"base": {e: I.forme_de_l_agent(d) for e, d in v6.items()}},
    }
    resultat = await D._diffuser_une_application(SimpleNamespace(id=1), g, a)
    assert resultat["commande"]["etat"] == "branche_prete" and "version" in resultat["commande"]["pris"]
    assert set(_marques(ecrites[11]).values()) == {7}  # marque et textes dans la même branche
    assert next(n for n in ecrites[11]["nodes"] if n["id"] == "b")["data"]["prompt"] == "B v7"
    assert resultat["reservation"]["etat"] == "conflit" and 12 not in ecrites  # en conflit : rien d'écrit, il reste en 6 avec ses textes 6
    assert set(_marques(actuels["reservation"]).values()) == {6}


# --------------------------------------------------------------------------- B : le schéma suit la marque

CLE = "version_du_gabarit"  # la clé où la marque voyage dans la copie du contexte d'UN appel d'outil (``catalogue.CLE_VERSION_DU_GABARIT``)


def _outil_de(action: str) -> SimpleNamespace:
    # la ligne de la base porte une description écrite à l'installation d'une autre version : pour une action à crochet, elle n'est plus lue
    return SimpleNamespace(name=action, description="Description de la base, écrite par une autre version.",
                           definition={"config": {"connecteur": "commande", "action": action}})


def _canon(x) -> str:
    return json.dumps(x, ensure_ascii=False, sort_keys=True)


def _fonction_vue(action: str, version: int | None) -> dict:
    from api.services.integrations.connectors import outil as O

    fs = O.schema(_outil_de(action), action, {}, version)
    return {"name": fs.name, "description": fs.description, "parameters": {"type": "object", "properties": fs.properties, "required": fs.required}}


def _du_contrat(action: str, version: int) -> dict:
    from api.services.gabarits.restauration import textes as TX

    return TX.outil("commande", action, TX.TEMOIN, version)


@pytest.mark.parametrize("action", ["fiche", "lire"])
def test_agent_en_6_recoit_le_schema_6(action):
    vue = _fonction_vue(action, 6)
    assert _canon(vue) == _canon(_du_contrat(action, 6))
    absentes = {"fiche": {"second_numero"}, "lire": {"contient", "rubrique", "regime", "la_liste"}}[action]
    assert not absentes & set(vue["parameters"]["properties"])  # les cases que la 7 ajoute, que son prompt n'explique pas


@pytest.mark.parametrize("action", ["fiche", "lire"])
def test_agent_en_7_recoit_le_schema_7(action):
    assert _canon(_fonction_vue(action, 7)) == _canon(_du_contrat(action, 7))


def _fiche_au_recapitulatif(tour: int = 0) -> dict:
    from api.services.actions_communes import conversation as CONV
    from api.services.commande import contrat as K
    from api.services.commande import panier as P

    fiche = {K.CLE_DES_OBJETS: {"choix": True}, K.CLE_DU_TOUR: tour}
    p = P.du_dossier(fiche)
    CONV.poser_question(p, {"id": "Q-3", "type": "relecture", "texte": "x", "nee_au_tour": 0})
    p.update(mode="emporter", lignes=[{"n": 1, "nom": "Margherita", "quantite": 1, "choix": [], "retires": []}])
    return fiche


def _cases_du_tour(fiche: dict, version: int | None):
    """La requête d'un tour : le schéma de l'outil chargé pour le nœud, réduit par le mécanisme commun selon l'état (les cases montrées)."""
    from pipecat.adapters.schemas.tools_schema import ToolsSchema

    from api.services.integrations.connectors import outil as O
    from api.services.workflow import cases_selon_l_etat as CS
    from api.services.workflow.etat_des_connecteurs import ATTRIBUT

    agent = SimpleNamespace(current_node=SimpleNamespace(data=SimpleNamespace(gabarit_version=version)))
    moteur = SimpleNamespace(_gathered_context=fiche, _call_context_vars={}, active_agent=agent, **{ATTRIBUT: {"fiche": "commande"}})
    outils, montrees = CS.outils_selon_l_etat(moteur, ToolsSchema(standard_tools=[O.schema(_outil_de("fiche"), "fiche", {}, version)]))
    return outils.standard_tools[0], montrees["fiche"]


@pytest.mark.parametrize("version, refusee", [(6, True), (7, False)])
def test_barriere_refuse_en_6_une_case_de_7(version, refusee):
    from api.services.actions_communes import barrieres as B
    from api.services.commande import porte as PO

    appel = {CLE: version}  # la copie du contexte que le gestionnaire de l'outil remet à l'action
    _, montrees = _cases_du_tour(_fiche_au_recapitulatif(), version)
    assert ("second_numero" in montrees) is not refusee  # l'état ouvre les cases de fin : seule la version décide
    du_modele = {"a_dire": "Je note le second numéro.", "prenom": "Léa", "second_numero": "0612345678"}
    reste, ecartee, entiere = B.ecarter_les_cases_sans_objet(du_modele, montrees)
    if refusee:
        assert entiere is None and ecartee["raison"] == "case_sans_objet" and ecartee["cases"] == ["second_numero"] and "second_numero" not in reste
    else:
        assert (ecartee, entiere) == (None, None) and reste == du_modele
    assert ("second_numero" in PO._schema_de_la_fiche(SimpleNamespace(appel=appel))) is not refusee  # la barrière de format lit la même version


def test_textes_d_etat_suivent_la_version():
    from api.services.commande import contrat as K
    from api.services.gabarits.restauration import textes as TX

    fiche = _fiche_au_recapitulatif(tour=1)  # la question était déjà là : ``reponse`` obligatoire, avec son texte d'état
    t6, t7 = (TX.variantes(TX.TEMOIN, v)["reponse.obligatoire"] for v in (6, 7))
    assert t6 != t7
    for version, attendu in ((6, t6), (7, t7)):
        assert K.forme_selon_l_etat(fiche, version)["descriptions"]["reponse"] == attendu
        envoye, _ = _cases_du_tour(fiche, version)
        assert envoye.properties["reponse"]["description"] == attendu, version


async def test_agent_sans_marque_repli_dit():
    from loguru import logger

    from api.services.workflow.pipecat_engine_context_composer import compose_functions_for_node

    engine = SimpleNamespace(_call_context_vars={})

    class Gestionnaire:
        _engine = engine

        async def get_tool_schemas(self, _uuids, mcp_tool_filters=None):
            return []

    def noeud(marque):
        return SimpleNamespace(data=SimpleNamespace(gabarit_version=marque), tool_uuids=["u"], document_uuids=[], out_edges=[], mcp_tool_filters=None)

    journal: list[str] = []
    jeton = logger.add(lambda m: journal.append(str(m)), level="WARNING")
    try:
        for marque in (None, None, 6, None):
            await compose_functions_for_node(node=noeud(marque), custom_tool_manager=Gestionnaire())
    finally:
        logger.remove(jeton)
    assert sum("sans version du gabarit" in ligne for ligne in journal) == 1, journal  # une ligne par appel
    assert engine._call_context_vars == {}  # la version n'est jamais posée dans le contexte partagé
    # sans marque : le schéma courant (le contrat 8, gabarit 12)
    assert _canon(_fonction_vue("fiche", None)) == _canon(_du_contrat("fiche", 8))


def test_la_reservation_ignore_la_version():
    from api.services.actions_communes import conversation as CONV
    from api.services.reservation import contrat as R
    from api.services.reservation import moteur as RM

    avec_question = {R.CLE_DU_TOUR: 1}
    CONV.poser_question(RM.etat_du_dossier(avec_question), {"id": "Q-1", "type": "relecture", "texte": "x", "nee_au_tour": 0})
    for fiche in ({}, avec_question):
        for version in (6, 7, None):
            assert R.cases_visibles(fiche, version) == R.cases_visibles(fiche)
            assert R.forme_selon_l_etat(fiche, version) == R.forme_selon_l_etat(fiche)
