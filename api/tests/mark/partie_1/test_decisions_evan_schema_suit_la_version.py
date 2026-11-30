"""[.mark] T49 (décision d'Evan) : le schéma des outils suit la version du gabarit de l'agent.

| N° | Exigence | Test |
|---|---|---|
| S6 | ``definition_de_l_etape`` pose la marque (``gabarit_version``) sur chaque nœud, et le DTO la garde | ``test_installation_ecrit_la_version`` |
| S7 | Diffusion 6 → 7 : la marque voyage avec les textes, un nœud que la 7 ne change pas (retouché ou non) passe aussi à 7, sans conflit ; un agent en conflit garde 6 | ``test_diffusion_fait_suivre_la_marque`` |
"""

from __future__ import annotations

import copy
from types import SimpleNamespace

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
    assert g.version == 7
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
