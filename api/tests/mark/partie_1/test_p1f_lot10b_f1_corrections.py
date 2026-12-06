"""[.mark] Plan final Partie 1, tranche 10B-f1, corrections de l'audit : le contrat v6 ne bouge pas, les passages suivent la version, une commande d'un appel précédent a toujours une sortie.

Sans modèle. Le code donne les faits et bloque ; aucune phrase n'est composée par le code vers la voix.

| N° | Exigence | Test |
|---|---|---|
| F1 | quand la case « retrouver » est cachée (panier en cours, réglage éteint), la sortie ``rendre_la_main`` de la commande nomme le cas, et le texte du service le reprend | ``test_une_commande_d_un_appel_precedent_a_une_case_ou_une_sortie`` · ``test_les_textes_ferment_la_boucle_de_la_commande_d_un_appel_precedent`` |
| F2 | le contrat composé v6 (description de ``passer_a`` comprise) est celui de la base ``86c0668d5`` | ``test_contrat_compose_v6_identique_a_la_base`` |
| F2 | les passages suivent la version du gabarit : v6 = textes d'avant, v7 = nouveaux | ``test_les_passages_suivent_la_version`` · ``test_poser_les_passages_d_une_version`` |
| F2 | les passages ne s'écrivent que quand la version du groupe change vraiment (jamais sur une diffusion en conflit ni sur une branche qui attend), et reviennent à ceux de l'ancienne version si la fusion est défaite | ``test_diffusion_en_conflit_ne_reecrit_pas_les_passages`` · ``test_diffusion_en_attente_ne_reecrit_pas_les_passages`` · ``test_diffusion_toute_en_ligne_ecrit_les_passages_de_la_nouvelle_version`` · ``test_la_fusion_ecrit_les_passages_quand_la_version_change`` · ``test_defaire_la_fusion_remet_les_passages_de_l_ancienne_version`` |
| F3 | ``garder_la_commande`` ne cite pas « c'est bon comme ça » (un client qui clôt son panier relâcherait la commande visée) | ``test_garder_la_commande_sans_exemple_ambigu`` |
"""

from __future__ import annotations

import copy
import hashlib
import itertools
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from api.services.commande import contrat as K
from api.services.gabarits import diffusion as D
from api.services.gabarits import gabarit as G
from api.services.gabarits import installation as I
from api.services.gabarits.restauration import textes as TX

PASSAGES_V6 = {
    "commande": "une commande à emporter ou en livraison, ce qu'elle veut manger, une question sur un plat de la carte (ce qu'il contient, son prix), ou finir ou changer la commande de cet appel.",
    "reservation": "réserver une table, savoir s'il reste de la place, changer, annuler ou retrouver une réservation.",
    "service": "une commande d'un appel précédent, une réclamation, parler à l'équipe, un message, un démarchage ou une administration.",
}
EMPREINTE_DU_CONTRAT_V6_COMPOSE = "a33dfdd8aabce9d6f80c13b02c41fd1c98037182a1aa77ce957a755baf7be2a8"  # contrat 6 composé à la base 86c0668d5 (JSON canonique, clés triées)


def _contrat(n: int) -> dict:
    return json.loads((TX.DOSSIER / TX.TEMOIN / "contrats" / f"{n}.json").read_text(encoding="utf-8"))


def _fonction(contrat: dict, etape: str, nom: str) -> dict:
    return next(o["function"] for o in contrat["etapes"][etape]["outils"] if o["function"]["name"] == nom)


# --------------------------------------------------------------------------- F1


def _vues():
    """Les états qui comptent : ordinaire, panier en cours, réglage éteint, commande enregistrée, commande visée, question en attente."""
    return {
        "ordinaire": K.VueDeLaCommande(),
        "panier en cours": K.VueDeLaCommande(mode="emporter", lignes=1),
        "reglage eteint": K.VueDeLaCommande(objets_de_la_carte={"retrouver": False}),
        "enregistree": K.VueDeLaCommande(mode="emporter", lignes=1, enregistree=True),
        "visee": K.VueDeLaCommande(commande_visee=True),
        "question": K.VueDeLaCommande(question={"posee": True}),
    }


def test_une_commande_d_un_appel_precedent_a_une_case_ou_une_sortie():
    """F1 : à chaque état, ou bien la case ``retrouver`` est montrée, ou bien la sortie décrite de la commande (``rendre_la_main``) nomme ce cas. Vue ordinaire : la case est montrée."""
    sortie = _fonction(_contrat(7), "commande", "rendre_la_main")["description"]
    for nom, vue in _vues().items():
        cachee = K.CASE_RETROUVER in K.cases_cachees(vue, True)
        if nom == "ordinaire":
            assert not cachee, nom
        if cachee:
            assert "commande d'un appel précédent" in sortie and "retrouver" in sortie, nom
    assert {n for n, v in _vues().items() if K.CASE_RETROUVER in K.cases_cachees(v, True)} >= {"panier en cours", "reglage eteint"}
    assert "«" not in sortie and "»" not in sortie  # la sortie décrit, elle ne dit aucune phrase
    assert "réponse, un article de plus ou une question sur un plat" in sortie  # le reste de la description est celui d'avant


def test_les_textes_ferment_la_boucle_de_la_commande_d_un_appel_precedent():
    """F1 : la commande lit sa sortie, l'accueil repris ne la renvoie pas à la commande, le service la prend (message à l'équipe) ; « ne rien ajouter sur la cuisine ou le livreur » est repris."""
    g = G.charger()
    commande = g.textes["commande"]
    assert "sans rien ajouter sur la cuisine ou le livreur" in commande
    assert any("rendre_la_main" in l and "retrouver" in l for l in commande.splitlines())
    from api.tests.mark.partie_1.aides_accueil import texte_complet

    repris = texte_complet("accueil_repris")  # D2-31 : rendu avec toutes les missions (le gabarit brut a des lignes d'étape en trous) ; même ligne attendue
    assert any("commande vient de te rendre" in l and "service" in l and "jamais à la commande" in l for l in repris.splitlines())
    service = g.textes["service"]
    assert any("n'a pas pu reprendre" in l and "laisser_un_message" in l for l in service.splitlines())
    for texte in (commande, repris, service):
        assert "«" not in "".join(l for l in texte.splitlines() if "n'a pas pu" in l or "vient de te rendre" in l)


# --------------------------------------------------------------------------- F3


def test_garder_la_commande_sans_exemple_ambigu():
    """F3 : « c'est bon comme ça » clôt aussi un panier ; avec une commande prête visée il relâcherait la commande. La description ne le cite plus, et ne cite aucune phrase toute faite."""
    f = _fonction(_contrat(7), "commande", "fiche")["parameters"]["properties"]["garder_la_commande"]["description"]
    assert "comme ça" not in f and "«" not in f and "»" not in f
    assert "laisse une commande prête telle quelle" in f and "à part" in f and "annul" in f


# --------------------------------------------------------------------------- F2


def test_contrat_compose_v6_identique_a_la_base():
    """F2 : le contrat lu en version 6 (variantes et description de ``passer_a`` composées avec les passages) est celui de la base ``86c0668d5``, à l'octet (JSON canonique)."""
    c = G.contrat_du_gabarit(G.RESTAURATION, 6)
    assert hashlib.sha256(json.dumps(c, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest() == EMPREINTE_DU_CONTRAT_V6_COMPOSE
    assert _fonction(c, "accueil", "passer_a")["description"].endswith("".join(f" cible {e} : {t}" for e, t in PASSAGES_V6.items()))
    assert c["variantes"]["passer_a"] == _fonction(c, "accueil", "passer_a")["description"]
    c7 = G.contrat_du_gabarit(G.RESTAURATION, 7)
    assert _fonction(c7, "accueil", "passer_a")["description"] != _fonction(c, "accueil", "passer_a")["description"]  # la 7 porte les nouveaux passages


def test_les_passages_suivent_la_version():
    """F2 : la v6 garde ses textes de passage d'avant, la v7 reçoit les nouveaux ; le gabarit chargé (7) porte les nouveaux."""
    g = G.charger()
    assert g.version >= 7  # D2-P1 : le gabarit chargé est la 8 ; ses passages sont ceux de la 7 (la 8 ne les change pas)
    assert G.passages_de_la_version(g.definition, 6) == PASSAGES_V6
    assert G.passages_de_la_version(g.definition, g.version) == g.passages != PASSAGES_V6
    assert "appel précédent" in g.passages["commande"] and g.passages["commande"] != PASSAGES_V6["commande"]
    assert g.passages["reservation"] == PASSAGES_V6["reservation"]


async def test_poser_les_passages_d_une_version():
    """F2 : ``_passages_a_poser`` règle les outils de passage sur les textes de la version demandée ; sans version, celle du gabarit chargé."""
    g = G.charger()

    def outils():
        return [SimpleNamespace(tool_uuid="u1", description="x", definition={"config": {"workflow_id": 22}}),
                SimpleNamespace(tool_uuid="u2", description="x", definition={"config": {"workflow_id": 44}})]

    for version, attendus in ((6, PASSAGES_V6), (7, g.passages), (None, g.passages)):
        with patch.object(I.db_client, "get_tools_for_organization", new=AsyncMock(return_value=outils())):
            _, a_poser = await I._passages_a_poser(5, {"accueil": 11, "commande": 22, "service": 44}, version) if version else await I._passages_a_poser(5, {"accueil": 11, "commande": 22, "service": 44})
        assert {d["config"]["cible"]: texte for _, texte, d in a_poser} == {"commande": attendus["commande"], "service": attendus["service"]}, version


# --------------------------------------------------------------------------- F2 : quand les passages s'écrivent


def _definition(version: int, textes: dict[str, str]) -> dict:
    noeuds = [{"id": "g", "type": "globalNode", "position": {"x": 0, "y": 0}, "data": {"name": "g", "prompt": "Général", "gabarit_version": version}}]
    for i, (ident, texte) in enumerate(textes.items()):
        noeuds.append({"id": ident, "type": "startCall" if i == 0 else "agentNode", "position": {"x": 0, "y": 0}, "data": {"name": ident, "prompt": texte, "gabarit_version": version}})
    return {"nodes": noeuds, "edges": [], "viewport": {"x": 0, "y": 0, "zoom": 1}}


class _Espions:
    def __init__(self):
        self.calcules: list = []  # les versions demandées à ``_passages_a_poser``
        self.ecrits: list = []  # ce que ``_poser_les_passages`` a écrit


def _brancher(monkeypatch, *, retouche: bool, v7_change: bool):
    """Une application « commande » en version 6 ; ``retouche`` : l'agent a retouché le morceau que la 7 change (conflit) ; ``v7_change`` : la 7 change son texte (sinon rien à prendre : tout en ligne)."""
    g = G.charger()
    v6 = _definition(6, {"a": "A", "b": "B"})
    v7 = _definition(7, {"a": "A", "b": "B v7" if v7_change else "B"})
    actuel = copy.deepcopy(v6 if (retouche or v7_change) else v7)  # rien à prendre : l'agent porte déjà ce que la 7 installe
    if retouche:
        next(n for n in actuel["nodes"] if n["id"] == "b")["data"]["prompt"] = "B retouché"
    esp = _Espions()

    async def etat_actuel(wid):
        return SimpleNamespace(workflow_json=copy.deepcopy(actuel), workflow_configurations=D.etat_des_reglages(g.reglages))

    async def definition(*_a):
        return copy.deepcopy(v7)

    async def passages_a_poser(org, etapes, version=None):
        esp.calcules.append(version)
        return [], [("outil", f"passages v{version}", {})]

    async def poser(org, a_poser):
        esp.ecrits.append(a_poser)

    async def reglages(*_a):
        return g.reglages

    async def ecrire(org, wid, user_id, nom, definition_ecrite, reglages_ecrits=None):
        return {"etat": "branche_prete", "branche_id": 100 + wid}

    async def rien(*_a, **_k):
        return None

    monkeypatch.setattr(D, "valeurs_des_trous_de_l_application", lambda *_a: {})
    monkeypatch.setattr(D, "_etat_actuel", etat_actuel)
    monkeypatch.setattr(D, "_reglages_de_la_version", reglages)
    monkeypatch.setattr(D, "_ecrire_sur_une_branche", ecrire)
    monkeypatch.setattr(D, "_regenerer_les_tests", rien)
    monkeypatch.setattr(I, "definition_de_l_etape", definition)
    monkeypatch.setattr(I, "_passages_a_poser", passages_a_poser)
    monkeypatch.setattr(I, "_poser_les_passages", poser)
    monkeypatch.setattr(D.db_client, "ecrire_l_application", rien)
    a = {"organization_id": 1, "workflow_id": 11, "gabarit_version": 6, "agents": {"commande": 11}, "formulaire": {}, "retouches": {"base": {"commande": I.forme_de_l_agent(v6)}}}
    return g, a, esp


async def test_diffusion_en_conflit_ne_reecrit_pas_les_passages(monkeypatch):
    """F2 : un agent en conflit reste en 6 ; les outils de passage restent ceux de la 6 (sinon un appel 6 enverrait « annulez ma commande de tout à l'heure » à une commande sans la case)."""
    g, a, esp = _brancher(monkeypatch, retouche=True, v7_change=True)
    resultat = await D._diffuser_une_application(SimpleNamespace(id=1), g, a)
    assert resultat["commande"]["etat"] == "conflit"
    assert esp.ecrits == []


async def test_diffusion_en_attente_ne_reecrit_pas_les_passages(monkeypatch):
    """F2 : la 7 attend dans une branche : l'agent en ligne est en 6 et ses appels lisent les passages de la 6 ; rien n'est écrit avant que la version change."""
    g, a, esp = _brancher(monkeypatch, retouche=False, v7_change=True)
    resultat = await D._diffuser_une_application(SimpleNamespace(id=1), g, a)
    assert resultat["commande"]["etat"] == "branche_prete"
    assert esp.ecrits == []


async def test_diffusion_toute_en_ligne_ecrit_les_passages_de_la_nouvelle_version(monkeypatch):
    """F2 : rien à prendre (la 7 ne change aucun texte de cet agent) : la version passe tout de suite à 7, les passages de la 7 s'écrivent alors, une fois."""
    g, a, esp = _brancher(monkeypatch, retouche=False, v7_change=False)
    resultat = await D._diffuser_une_application(SimpleNamespace(id=1), g, a)
    assert resultat["commande"]["etat"] == "inchange"
    assert esp.ecrits == [[("outil", f"passages v{g.version}", {})]]  # D2-P1 : la version du gabarit chargé


async def test_la_fusion_ecrit_les_passages_quand_la_version_change(monkeypatch):
    """F2 : la dernière branche de la diffusion est fusionnée : la version de l'application passe à 7 et les passages de la 7 s'écrivent ; une fusion qui laisse une branche en attente n'écrit rien."""
    _g, _a, esp = _brancher(monkeypatch, retouche=False, v7_change=True)
    application = {
        "organization_id": 1, "workflow_id": 11, "gabarit_version": 6, "agents": {"commande": 11, "service": 12}, "trous": {},
        "retouches": {"base": {}, "en_attente": {"version": 7, "trous": {}, "etapes": {"commande": {"branche_id": 111, "forme": {}}, "service": {"branche_id": 112, "forme": {}}}, "refus": False}},
    }
    monkeypatch.setattr(D.db_client, "application_de", AsyncMock(return_value=copy.deepcopy(application)))
    assert await D.noter_la_fusion(1, 11, 111)  # il reste le service : aucune écriture
    assert esp.ecrits == []
    application["retouches"]["en_attente"]["etapes"].pop("service")
    monkeypatch.setattr(D.db_client, "application_de", AsyncMock(return_value=copy.deepcopy(application)))
    assert await D.noter_la_fusion(1, 11, 111)
    assert esp.calcules == [7] and len(esp.ecrits) == 1


async def test_defaire_la_fusion_remet_les_passages_de_l_ancienne_version(monkeypatch):
    """F2 : la fusion est défaite et la version de l'application revient à 6 : les passages reviennent à ceux de la 6."""
    _g, _a, esp = _brancher(monkeypatch, retouche=False, v7_change=True)
    application = {
        "organization_id": 1, "workflow_id": 11, "gabarit_version": 7, "agents": {"commande": 11}, "trous": {},
        "retouches": {"base": {}, "fusions": {"111": {"etape": "commande", "forme_avant": None, "reglages_version_avant": None, "attente_avant": {"version": 7}, "gabarit_version_avant": 6, "trous_avant": {}}}},
    }
    monkeypatch.setattr(D.db_client, "application_de", AsyncMock(return_value=application))
    assert await D.noter_le_defaire(1, 11, 111)
    assert esp.calcules == [6] and len(esp.ecrits) == 1


def test_les_combinaisons_de_vues_restent_sans_surprise():
    """F1 (vue ordinaire inchangée) : la visibilité des cases ne change pas ; la case ``retrouver`` n'est cachée que par un panier, une commande, une question ou le réglage éteint."""
    for lignes, mode, enregistree, visee, question, regle in itertools.product((0, 1), (None, "emporter"), (False, True), (False, True), (None, {"posee": True}), (None, False)):
        vue = K.VueDeLaCommande(lignes=lignes, mode=mode, enregistree=enregistree, commande_visee=visee, question=question, objets_de_la_carte={} if regle is None else {"retrouver": regle})
        attendu = bool(lignes or mode or enregistree or visee or question or regle is False)
        assert (K.CASE_RETROUVER in K.cases_cachees(vue, True)) == attendu
