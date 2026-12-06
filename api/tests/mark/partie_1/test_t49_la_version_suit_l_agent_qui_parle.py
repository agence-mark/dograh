"""[.mark] T49, reprise après audit : la version du gabarit se lit sur le nœud courant de l'agent qui parle, jamais dans le contexte partagé de l'appel.

Le défaut : préparer un collègue (pendant l'annonce d'une passation, avant le commit) chargeait ses outils et posait SA version dans le contexte partagé ;
si la passation échouait, l'agent resté lisait la version du collègue (textes d'état, barrière de format) alors que ses outils étaient ceux de la sienne.

| Id | Exigence | Test |
|---|---|---|
| a | Préparer un collègue en 7 ne change rien pour l'agent en 6 qui parle : textes d'état, barrière de format et cases montrées restent de la 6 | ``test_preparer_un_collegue_en_7_ne_change_rien_pour_l_agent_en_6`` |
| b | Passation préparée puis échouée : l'agent resté lit toujours sa version, et ses outils rechargés aussi | ``test_passation_echouee_l_agent_reste_lit_sa_version`` |
| c | Passation réussie : le collègue lit la sienne (sa fiche, ses textes d'état, sa barrière) | ``test_passation_reussie_le_collegue_lit_la_sienne`` |
| d | ``lire`` refuse en 6 une case de la 7 (le filtre des arguments suit la version) | ``test_lire_refuse_en_6_une_case_de_7`` |
| e | ``prepare_agent`` qui échoue après avoir posé le nœud du collègue ne change rien pour l'agent qui parle | ``test_prepare_agent_qui_echoue_ne_change_rien_pour_l_agent_qui_parle`` |
| f | Aucune clé de version dans le contexte partagé après le chargement d'outils (le défaut ne revient pas) | ``test_aucune_version_dans_le_contexte_partage`` |
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

CLE = "version_du_gabarit"  # la clé où la version voyage dans la COPIE du contexte d'UN appel d'outil, jamais dans le contexte partagé


def _outil() -> SimpleNamespace:
    return SimpleNamespace(
        name="fiche", description="Description de la base, écrite par une autre version.", category="integration", tool_uuid="u",
        definition={"config": {"connecteur": "commande", "action": "fiche"}},
    )


def _noeud(version: int | None, ident: str) -> SimpleNamespace:
    return SimpleNamespace(id=ident, name=ident, is_end=False, data=SimpleNamespace(gabarit_version=version), tool_uuids=["u"], document_uuids=[],
                           out_edges=[], mcp_tool_filters=None)


def _agent(noeud: SimpleNamespace | None) -> SimpleNamespace:
    return SimpleNamespace(current_node=noeud, mcp_sessions={}, workflow=None, llm=None, reglages={})


def _moteur(parleur: SimpleNamespace) -> SimpleNamespace:
    return SimpleNamespace(_call_context_vars={}, _gathered_context={}, _workflow_run_id=None, active_agent=parleur,
                           _get_organization_id=AsyncMock(return_value=1))


def _gestionnaire_d_outils(monkeypatch, moteur: SimpleNamespace, agent: SimpleNamespace):
    from api.services.workflow import pipecat_engine_custom_tools as CT

    m = CT.CustomToolManager(moteur, agent)
    monkeypatch.setattr(m, "_lire_outils", AsyncMock(return_value=[_outil()]))
    monkeypatch.setattr("api.services.modules.appel.outil_coupe_dans_l_appel", lambda *_a, **_k: False)
    return m


async def _charger_les_outils(monkeypatch, moteur: SimpleNamespace, agent: SimpleNamespace, noeud: SimpleNamespace):
    """Le chargement des outils d'un nœud, par le chemin du moteur (``_prepare_node`` → ``compose_functions_for_node``)."""
    from api.services.workflow.pipecat_engine_context_composer import compose_functions_for_node

    fonctions = await compose_functions_for_node(node=noeud, custom_tool_manager=_gestionnaire_d_outils(monkeypatch, moteur, agent))
    return next(f for f in fonctions if f.name == "fiche")


def _fiche_au_recapitulatif(tour: int = 1) -> dict:
    from api.services.actions_communes import conversation as CONV
    from api.services.commande import contrat as K
    from api.services.commande import panier as P

    fiche = {K.CLE_DES_OBJETS: {"choix": True}, K.CLE_DU_TOUR: tour}
    p = P.du_dossier(fiche)
    CONV.poser_question(p, {"id": "Q-3", "type": "relecture", "texte": "x", "nee_au_tour": 0})
    p.update(mode="emporter", lignes=[{"n": 1, "nom": "Margherita", "quantite": 1, "choix": [], "retires": []}])
    return fiche


def _ce_que_voit_le_modele(moteur: SimpleNamespace, fonction) -> tuple[dict, list[str]]:
    """La requête d'un tour : la fonction chargée, réduite selon l'état par le mécanisme commun. Rend (cases envoyées, chemins montrés)."""
    from pipecat.adapters.schemas.tools_schema import ToolsSchema

    from api.services.workflow import cases_selon_l_etat as CS
    from api.services.workflow.etat_des_connecteurs import ATTRIBUT

    moteur._gathered_context = _fiche_au_recapitulatif()
    setattr(moteur, ATTRIBUT, {"fiche": "commande"})
    outils, montrees = CS.outils_selon_l_etat(moteur, ToolsSchema(standard_tools=[fonction]))
    return outils.standard_tools[0].properties, montrees["fiche"]


async def _appel_de_l_outil(monkeypatch, moteur: SimpleNamespace, agent: SimpleNamespace) -> dict:
    """Le contexte (``appel``) que le gestionnaire de l'outil ``fiche`` de CET agent remet à l'action, donc à la barrière de format."""
    from api.services.integrations.connectors import outil as O

    vu: dict = {}

    async def executer(*_args, appel=None, **_kwargs):
        vu.update(appel or {})
        return SimpleNamespace(statut="erreur", donnees={"manque": ["a_dire"]}, duree_ms=0, message="x")

    class Patience:
        def __init__(self, *_a):
            pass

        def demarrer(self):
            pass

        def arreter(self):
            pass

    monkeypatch.setattr(O, "executer", executer)
    monkeypatch.setattr(O, "Patience", Patience)
    monkeypatch.setattr(O, "resoudre", AsyncMock(return_value=({}, [])))
    monkeypatch.setattr(O, "configurations_de_l_etape", lambda *_a: {})
    gestionnaire = O.creer_gestionnaire(_gestionnaire_d_outils(monkeypatch, moteur, agent), _outil(), "fiche")
    await gestionnaire(SimpleNamespace(arguments={"a_dire": "x"}, result_callback=AsyncMock(), function_name="fiche", tool_call_id="t"))
    return vu


def _la_barriere_accepte_second_numero(appel: dict) -> bool:
    from api.services.commande import porte as PO

    return "second_numero" in PO._schema_de_la_fiche(SimpleNamespace(appel=appel))


def _textes_de(version: int) -> dict[str, str]:
    from api.services.gabarits.restauration import textes as TX

    return {chemin: texte for chemin, texte in TX.variantes(TX.TEMOIN, version).items()}


async def _groupe_mixte(monkeypatch, version_parleur: int = 6, version_collegue: int = 7):
    """Un groupe mixte : l'agent qui parle en ``version_parleur``, son collègue en ``version_collegue`` ; le collègue est préparé comme le fait ``prepare_agent``
    (son nœud posé sur SON agent, puis ses outils chargés)."""
    n_parleur, n_collegue = _noeud(version_parleur, "commande"), _noeud(version_collegue, "reservation")
    parleur, collegue = _agent(n_parleur), _agent(None)
    moteur = _moteur(parleur)
    fiche_du_parleur = await _charger_les_outils(monkeypatch, moteur, parleur, n_parleur)
    collegue.current_node = n_collegue
    fiche_du_collegue = await _charger_les_outils(monkeypatch, moteur, collegue, n_collegue)
    return moteur, parleur, collegue, fiche_du_parleur, fiche_du_collegue


# --------------------------------------------------------------------------- a


async def test_preparer_un_collegue_en_7_ne_change_rien_pour_l_agent_en_6(monkeypatch):
    moteur, parleur, _collegue, fiche_du_parleur, _ = await _groupe_mixte(monkeypatch)
    assert "second_numero" not in fiche_du_parleur.properties  # ses outils : ceux de la 6
    cases, montrees = _ce_que_voit_le_modele(moteur, fiche_du_parleur)
    assert cases["reponse"]["description"] == _textes_de(6)["reponse.obligatoire"] != _textes_de(7)["reponse.obligatoire"]  # textes d'état de la 6
    assert "second_numero" not in montrees
    assert not _la_barriere_accepte_second_numero(await _appel_de_l_outil(monkeypatch, moteur, parleur))  # barrière de la 6


# --------------------------------------------------------------------------- b


async def test_passation_echouee_l_agent_reste_lit_sa_version(monkeypatch):
    """Le collègue est préparé, la passation échoue : ``active_agent`` ne change pas ; l'agent resté lit sa version tout de suite (sans recharger
    ses outils), puis après avoir rechargé les siens."""
    moteur, parleur, _collegue, fiche_du_parleur, _ = await _groupe_mixte(monkeypatch)
    assert moteur.active_agent is parleur  # la passation n'a pas eu lieu
    fonction = fiche_du_parleur
    for _ in range(2):  # d'abord sans recharger, puis avec les outils rechargés
        assert "second_numero" not in fonction.properties
        cases, montrees = _ce_que_voit_le_modele(moteur, fonction)
        assert cases["reponse"]["description"] == _textes_de(6)["reponse.obligatoire"] and "second_numero" not in montrees
        assert not _la_barriere_accepte_second_numero(await _appel_de_l_outil(monkeypatch, moteur, parleur))
        fonction = await _charger_les_outils(monkeypatch, moteur, parleur, parleur.current_node)


# --------------------------------------------------------------------------- c


async def test_passation_reussie_le_collegue_lit_la_sienne(monkeypatch):
    """Le collègue est préparé en 7 ; avant le commit l'agent en 6 recharge ses outils (il change d'étape) ; au commit, le collègue lit la 7."""
    moteur, parleur, collegue, _, fiche_du_collegue = await _groupe_mixte(monkeypatch)
    await _charger_les_outils(monkeypatch, moteur, parleur, parleur.current_node)
    moteur.active_agent = collegue  # le commit : le collègue prend la main
    assert "second_numero" in fiche_du_collegue.properties  # ses outils : ceux de la 7
    cases, montrees = _ce_que_voit_le_modele(moteur, fiche_du_collegue)
    assert cases["reponse"]["description"] == _textes_de(7)["reponse.obligatoire"] and "second_numero" in montrees
    assert _la_barriere_accepte_second_numero(await _appel_de_l_outil(monkeypatch, moteur, collegue))


# --------------------------------------------------------------------------- d


@pytest.mark.parametrize("version, passe", [(6, False), (7, True)])
async def test_lire_refuse_en_6_une_case_de_7(monkeypatch, version, passe):
    from api.services.integrations.connectors import execution as EX

    recus: list[dict] = []

    async def appeler(_org, _connecteur, _action, args, _ctx, _delai):
        recus.append(dict(args))
        return {}

    monkeypatch.setattr(EX, "appeler", appeler)
    config = {"connecteur": "commande", "action": "lire"}
    await EX.executer(1, config, {"sujet": "carte", "regime": "vegetarien"}, {}, None, None, appel={CLE: version})
    assert recus and recus[0]["sujet"] == "carte"
    assert ("regime" in recus[0]) is passe  # ``regime`` n'existe qu'en 7 : en 6 le modèle ne l'a jamais reçu, le filtre le coupe


# --------------------------------------------------------------------------- e


async def test_prepare_agent_qui_echoue_ne_change_rien_pour_l_agent_qui_parle(monkeypatch):
    from api.services.workflow.pipecat_engine import PipecatEngine
    from api.services.workflow.pipecat_engine_context_composer import compose_functions_for_node

    n_parleur, n_depart = _noeud(6, "commande"), _noeud(7, "reservation")
    parleur = _agent(n_parleur)
    moteur = _moteur(parleur)
    fiche_du_parleur = await _charger_les_outils(monkeypatch, moteur, parleur, n_parleur)
    collegue = _agent(None)
    collegue.workflow = SimpleNamespace(nodes={"d": n_depart}, start_node_id="d")

    async def preparer_puis_echouer(agent, noeud, **_kw):
        await compose_functions_for_node(node=noeud, custom_tool_manager=_gestionnaire_d_outils(monkeypatch, moteur, agent))
        raise RuntimeError("destination pas prête")

    moteur.mcp_ouverts = AsyncMock()
    moteur._open_mcp_sessions = moteur.mcp_ouverts
    moteur._retour_demande = lambda: False
    moteur._etape_cible_demandee = lambda: None
    moteur._prepare_node = preparer_puis_echouer
    with pytest.raises(RuntimeError, match="pas prête"):
        await PipecatEngine.prepare_agent(moteur, collegue)
    assert moteur.active_agent is parleur and parleur.current_node is n_parleur and n_parleur.data.gabarit_version == 6
    cases, montrees = _ce_que_voit_le_modele(moteur, fiche_du_parleur)
    assert cases["reponse"]["description"] == _textes_de(6)["reponse.obligatoire"] and "second_numero" not in montrees
    assert not _la_barriere_accepte_second_numero(await _appel_de_l_outil(monkeypatch, moteur, parleur))


# --------------------------------------------------------------------------- f


async def test_aucune_version_dans_le_contexte_partage(monkeypatch):
    moteur, *_ = await _groupe_mixte(monkeypatch)
    assert CLE not in moteur._call_context_vars, moteur._call_context_vars  # rien de partagé ne change au chargement des outils d'un collègue
