"""[.mark] Tranche 10B-d0 (T-d1 = A) : quand l'agent dit « je vous passe le restaurant », il transfère vraiment.

Ce qu'il faut protéger (méthode § 14), et tous les chemins :
- l'outil de transfert n'est montré au modèle QU'AVEC un numéro réglé (un seul endroit : ``_transfert_expose``, appelé pour chaque outil de transfert d'un nœud) ;
- UN seul renvoi par appel : un renvoi raté cache l'outil, et le geste lui-même refuse le second (déjà en place, lot 6 A7) ;
- hors ouverture, l'outil reste caché (lot 6 K3) ;
- la version 6 du gabarit ne le porte jamais ; la 7 le porte sur l'étape commande seulement ;
- un agent ordinaire (destination écrite, ou résolue à l'appel) garde exactement son comportement d'avant ;
- une commande ordinaire, sans transfert, ne change pas.
"""

from __future__ import annotations

import hashlib
import json
from types import SimpleNamespace

import pytest

from api.services.annonce.constantes import FERME, OUVERT, SUR_RENDEZ_VOUS
from api.services.equipe.transferts_humains import CLE as CLE_TRANSFERTS
from api.services.gabarits import formulaire as F
from api.services.gabarits import gabarit as G
from api.services.gabarits import installation as I
from api.services.gabarits import styles as ST
from api.services.gabarits import trous as T
from api.services.gabarits.restauration import textes as TX
from api.services.gabarits.restauration.textes import banc as B
from api.services.workflow.pipecat_engine_custom_tools import CustomToolManager
from api.tests.mark.partie_1.test_l17_gabarit import FORMULAIRE_COMPLET

GROUPE = {"agents_specialises": [1]}


def _gestionnaire(variables=None, *, gathered=None, reglages=GROUPE) -> CustomToolManager:
    moteur = SimpleNamespace(_call_context_vars=variables or {}, _gathered_context=gathered or {}, reglages_appel=reglages)
    return CustomToolManager(moteur, agent=SimpleNamespace())


def _transfert(destination: str, source: str = "static") -> SimpleNamespace:
    return SimpleNamespace(category="transfer_call", definition={"type": "transfer_call", "config": {"destination_source": source, "destination": destination}})


DESTINATION_DU_GABARIT = "{{numero_transfert}}"


def _transfert_du_gabarit() -> SimpleNamespace:
    """L'outil que le gabarit pose : seul le marqueur ``pose_par`` le désigne (jamais le nom de la variable de destination)."""
    return SimpleNamespace(category="transfer_call", definition={"type": "transfer_call", "config": {"destination_source": "static", "destination": DESTINATION_DU_GABARIT, "pose_par": "gabarit"}})


def test_l_outil_est_montre_avec_un_numero_regle():
    assert _gestionnaire({"numero_transfert": "+33611223344"})._transfert_expose(_transfert_du_gabarit()) is True


@pytest.mark.parametrize("variables", [{}, {"numero_transfert": ""}, {"numero_transfert": "   "}, {"numero_transfert": None}])
def test_l_outil_est_cache_sans_numero_regle(variables):
    """Sans numéro réglé : outil caché (et le fait ``transfert`` vaut ``impossible``, jamais une promesse sans geste)."""
    assert _gestionnaire(variables)._transfert_expose(_transfert_du_gabarit()) is False


def test_l_outil_est_cache_apres_un_renvoi_rate_meme_avec_un_numero():
    fiche = {CLE_TRANSFERTS: [{"issue": "sans_reponse"}]}
    g = _gestionnaire({"numero_transfert": "+33611223344"}, gathered=fiche)
    assert g._transfert_expose(_transfert_du_gabarit()) is False


def test_un_renvoi_decroche_ne_cache_pas_l_outil():
    fiche = {CLE_TRANSFERTS: [{"issue": "decroche"}]}
    assert _gestionnaire({"numero_transfert": "+33611223344"}, gathered=fiche)._transfert_expose(_transfert_du_gabarit()) is True


@pytest.mark.parametrize("etat,attendu", [(OUVERT, True), (SUR_RENDEZ_VOUS, True), (FERME, False)])
def test_l_outil_suit_l_ouverture(etat, attendu):
    g = _gestionnaire({"numero_transfert": "+33611223344", "etat_ouverture": etat})
    assert g._transfert_expose(_transfert_du_gabarit()) is attendu


def test_un_agent_ordinaire_garde_son_comportement():
    """Destination écrite, destination résolue à l'appel (dynamique) ou appel sans outil donné : exposé comme avant."""
    g = _gestionnaire({})
    assert g._transfert_expose(_transfert("+33600000000")) is True
    assert g._transfert_expose(_transfert("", source="dynamic")) is True
    assert g._transfert_expose(_transfert("", source="context_mapping")) is True
    assert g._transfert_expose() is True


def test_un_agent_ordinaire_dont_la_destination_se_rend_vide_garde_son_outil():
    """Défaut B : ``{{gathered_context.num}}`` pas encore dit : l'outil reste exposé comme avant la tranche (le geste dira l'échec). Seul l'outil du gabarit se cache sans numéro."""
    g = _gestionnaire({}, gathered={})
    assert g._transfert_expose(_transfert("{{gathered_context.num}}")) is True
    assert g._transfert_expose(_transfert("{{initial_context.numero}}")) is True


def test_l_outil_marque_gabarit_se_cache_sans_numero_meme_avec_une_autre_destination_modele():
    marque = SimpleNamespace(category="transfer_call", definition={"type": "transfer_call", "config": {"destination_source": "static", "destination": "{{numero_transfert}}", "pose_par": "gabarit"}})
    assert _gestionnaire({})._transfert_expose(marque) is False
    marque_ailleurs = SimpleNamespace(category="transfer_call", definition={"type": "transfer_call", "config": {"destination_source": "static", "destination": "{{initial_context.autre}}", "pose_par": "gabarit"}})
    assert _gestionnaire({})._transfert_expose(marque_ailleurs) is False


# --------------------------------------------------------------------------- l'outil au gabarit : posé en v7 sur la commande, absent en v6



NOM_DE_L_OUTIL = "transferer_au_restaurant"
FICHE_DE_LA_COMMANDE_V7 = "44c6ab1829bc7c20254a6a01ce026982d48078686a1a27cb42b909b51c880f05"  # la fiche de la commande ordinaire : seule la description de garder_la_commande a changé depuis l'avant-tranche (10B-f1, F3 : usages décrits, sans exemple ambigu)


async def _noeuds_de_chaque_etape(monkeypatch, version: int) -> dict[str, list[str]]:
    """Les outils posés sur le nœud de chaque étape, d'après la définition construite par l'installation (aucun outil créé en base)."""
    async def action(*_a, **_k):
        return "outil-action"

    async def transfert(*_a, **_k):
        return "outil-transfert"

    monkeypatch.setattr(I, "_outil_d_action", action)
    monkeypatch.setattr(I, "_outil_de_transfert", transfert)
    g = G.charger()
    g = G.Gabarit(g.nom, version, g.definition, g.textes, g.reglages, "x")
    valeurs = T.valeurs_des_trous(g.trous, F.completer(FORMULAIRE_COMPLET), ST.textes())
    sortie: dict[str, list[str]] = {}
    for etape in g.definition["etapes"]:
        definition = await I.definition_de_l_etape(g, etape, valeurs, 1, 1, [])
        sortie[etape] = [u for n in definition["nodes"] for u in (n["data"].get("tool_uuids") or [])]
    return sortie


async def test_l_outil_est_pose_en_version_7_sur_la_commande_seulement(monkeypatch):
    poses = await _noeuds_de_chaque_etape(monkeypatch, 7)
    assert "outil-transfert" in poses["commande"]
    assert [e for e, u in poses.items() if "outil-transfert" in u] == ["commande"]


async def test_l_outil_est_absent_en_version_6(monkeypatch):
    """Un agent installé en version 6 (ou reconstruit à cette version) n'a jamais l'outil : la version figée n'est jamais réécrite."""
    poses = await _noeuds_de_chaque_etape(monkeypatch, 6)
    assert not any("outil-transfert" in u for u in poses.values())
    assert poses["commande"] == ["outil-action", "outil-action"]  # fiche, lire : comme avant


class _Base:
    """La base d'outils d'une organisation, en mémoire."""

    def __init__(self):
        self.outils: list[SimpleNamespace] = []

    async def get_tools_for_organization(self, organization_id, status=None, category=None):
        return [o for o in self.outils if o.organization_id == organization_id and (category is None or o.category == category)]

    async def create_tool(self, *, organization_id, user_id, name, description, category, definition, **_):
        o = SimpleNamespace(organization_id=organization_id, name=name, description=description, category=category, definition=definition, tool_uuid=f"u{len(self.outils) + 1}")
        self.outils.append(o)
        return o


async def test_l_installation_est_idempotente_deux_installations_un_outil(monkeypatch):
    base = _Base()
    monkeypatch.setattr(I, "db_client", base)
    premier = await I._outil_de_transfert(1, 7, "{{numero_transfert}}", NOM_DE_L_OUTIL, "Passe l'appelant au restaurant.")
    second = await I._outil_de_transfert(1, 7, "{{numero_transfert}}", NOM_DE_L_OUTIL, "Passe l'appelant au restaurant.")
    assert premier == second and len(base.outils) == 1
    # une autre organisation a le sien ; un outil de transfert d'un autre nom ou d'une autre destination n'est jamais repris
    autre = await I._outil_de_transfert(2, 7, "{{numero_transfert}}", NOM_DE_L_OUTIL, "x")
    assert autre != premier and len(base.outils) == 2
    base.outils.append(SimpleNamespace(organization_id=3, name="un_autre", description="", category="transfer_call", definition={"config": {"destination": "{{numero_transfert}}"}}, tool_uuid="ua"))
    base.outils.append(SimpleNamespace(organization_id=3, name=NOM_DE_L_OUTIL, description="", category="transfer_call", definition={"config": {"destination": "+33600000000"}}, tool_uuid="ub"))
    neuf = await I._outil_de_transfert(3, 7, "{{numero_transfert}}", NOM_DE_L_OUTIL, "x")
    assert neuf not in ("ua", "ub") and len(base.outils) == 5


async def test_l_outil_cree_est_un_transfert_natif_sans_parametre_vers_le_numero_du_restaurant(monkeypatch):
    from api.schemas.tool import TransferCallToolDefinition

    base = _Base()
    monkeypatch.setattr(I, "db_client", base)
    await I._outil_de_transfert(1, 7, "{{numero_transfert}}", NOM_DE_L_OUTIL, "Passe l'appelant au restaurant.")
    cree = base.outils[0]
    assert cree.category == "transfer_call" and cree.name == NOM_DE_L_OUTIL and cree.description == "Passe l'appelant au restaurant."
    definition = TransferCallToolDefinition.model_validate(cree.definition)
    assert definition.config.destination == "{{numero_transfert}}" and definition.config.destination_source == "static"
    assert definition.config.messageType == "none"  # le modèle parle, jamais le code
    assert not definition.config.parameters  # aucun paramètre : l'outil ne reçoit rien du modèle


def test_le_gabarit_declare_l_outil_natif_depuis_la_version_7_sur_la_commande_seulement():
    g = G.charger()
    d = g.definition["outils"][NOM_DE_L_OUTIL]
    assert d == {"natif": "transfer_call", "destination": "{{numero_transfert}}", "depuis_la_version": 7}
    porteurs = [e for e, x in g.definition["etapes"].items() for n in x["noeuds"] if NOM_DE_L_OUTIL in n.get("outils", [])]
    assert porteurs == ["commande"]
    assert G.outils_sans_action(g) == {}  # un outil natif n'est pas une action de catalogue manquante


# --------------------------------------------------------------------------- le contrat 7 porte l'outil, le 6 jamais ; le reste ne bouge pas


def _fichier_du_contrat(n: int) -> dict:
    return json.loads((TX.DOSSIER / TX.TEMOIN / "contrats" / f"{n}.json").read_text(encoding="utf-8"))


def _noms(contrat: dict, etape: str) -> list[str]:
    return [o["function"]["name"] for o in contrat["etapes"][etape]["outils"]]


def test_le_contrat_7_porte_l_outil_sans_parametre_et_le_6_ne_l_a_jamais():
    from api.services.commande.contrat import LISTES

    listes = {"commande": set(LISTES)}
    assert NOM_DE_L_OUTIL in _noms(_fichier_du_contrat(7), "commande")
    assert not any(NOM_DE_L_OUTIL in _noms(_fichier_du_contrat(6), e) for e in _fichier_du_contrat(6)["etapes"])
    assert not any(NOM_DE_L_OUTIL in _noms(_fichier_du_contrat(7), e) for e in ("accueil", "reservation", "service"))
    outil = TX.outil("commande", NOM_DE_L_OUTIL, gabarit_version=7)
    assert outil["parameters"] == {"type": "object", "properties": {}, "required": []}
    assert "transfert" in outil["description"] and "possible" in outil["description"]
    # chacun des deux contrats reste la dérivation exacte de ses rendus du banc (jamais l'un réécrit pour l'autre)
    assert _fichier_du_contrat(6) == B.derivation_du_contrat(B.rendus_du_banc(), listes)
    assert _fichier_du_contrat(7) == B.derivation_du_contrat(B.rendus(), listes)
    # l'outil est montré dans CHAQUE état de la commande (caché par le code, jamais par l'état) et nulle part ailleurs
    for carte, etats in B.rendus()["cartes"].items():
        for e in etats:
            assert (NOM_DE_L_OUTIL in [o["function"]["name"] for o in e["outils"]]) == (e["etape"] == "commande"), (carte, e["etape"], e["etat"])


def test_une_commande_ordinaire_est_inchangee_par_l_outil():
    """La fiche de la commande, les outils des autres étapes et l'ordre des outils de la commande restent ceux d'avant ; seul l'outil de transfert s'ajoute."""
    c7 = _fichier_du_contrat(7)
    fiche = next(o for o in c7["etapes"]["commande"]["outils"] if o["function"]["name"] == "fiche")
    # T80 : la case ``confirme`` (tranche correctifs B) ; V1 (L4-6, décision 11 d'Evan, écart ``V1-presse``) : la case ``presse`` ; les seules différences voulues avec la fiche d'avant
    sans_confirme = json.loads(json.dumps(fiche).replace('"confirme"', '"__"').replace('"presse"', '"__"'))
    def _sans(o):
        return {k: _sans(v) for k, v in o.items() if k != "__"} if isinstance(o, dict) else [_sans(x) for x in o] if isinstance(o, list) else o
    assert hashlib.sha256(json.dumps(_sans(sans_confirme), sort_keys=True, ensure_ascii=False).encode()).hexdigest() == FICHE_DE_LA_COMMANDE_V7
    assert [n for n in _noms(c7, "commande") if n != NOM_DE_L_OUTIL] == ["fiche", "lire", "rendre_la_main", "signaler_un_probleme", "fin"]
    assert _noms(c7, "commande").index(NOM_DE_L_OUTIL) == 2  # après lire : l'ordre du nœud (fiche, lire, transfert), puis ceux du moteur
    for etape in ("accueil", "reservation", "service"):
        assert _noms(c7, etape) == _noms(_fichier_du_contrat(6), etape)


def test_un_agent_ordinaire_avec_la_variable_numero_transfert_garde_son_comportement():
    """``numero_transfert`` est une variable documentée pour tous les agents : sans marqueur, l'outil est montré même sans numéro réglé, comme avant la tranche."""
    g = _gestionnaire({})
    assert g._transfert_expose(_transfert(DESTINATION_DU_GABARIT)) is True
    assert g._transfert_expose(_transfert("appel {{numero_transfert}}")) is True
