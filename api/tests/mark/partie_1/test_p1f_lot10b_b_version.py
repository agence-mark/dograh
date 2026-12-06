"""[.mark] Tranche 10B-b : la case « retrouver » est de la version 7 (T49), hors des cases qui changent le panier (T36), et la version 6 reste celle de la tête de départ.

| N° | Exigence | Test |
|---|---|---|
| X6 | la case n'est pas une case qui change le panier (une redite d'articles n'est pas jugée avec elle) | ``test_retrouver_hors_des_cases_qui_changent_le_panier`` |
| X7 | version 6 : ni schéma, ni exécution (``case_sans_objet``) ; 7 : acceptée ; ``6.json`` sans la case, ``7.json`` avec | ``test_retrouver_case_de_la_7_coupee_en_6`` |
| base | version 6 : le service garde D60 ; version 7 : le même moteur, plus de D60 | ``test_retrouver_version_6_egal_a_la_base`` |
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from api.services.commande import porte as PO
from api.services.commande import porte_du_service
from api.services.gabarits.restauration import textes as TX
from api.tests.mark.partie_1.test_p1f_lot10b_b_retrouver import fiche_de_l_appel
from api.services.integrations.connectors.catalogue import CLE_VERSION_DU_GABARIT as CLE

CASE = "retrouver_une_commande_enregistree"


def test_retrouver_hors_des_cases_qui_changent_le_panier():
    assert CASE in PO.ORDRE_DES_CASES
    assert CASE not in PO.CASES_QUI_CHANGENT_LE_PANIER


def _schema(version: int) -> dict:
    return TX.outil("commande", "fiche", TX.TEMOIN, version)["parameters"]["properties"]


def _mots(texte: str) -> int:
    return len(str(texte).split())


def test_retrouver_case_de_la_7_coupee_en_6():
    from pipecat.adapters.schemas.tools_schema import ToolsSchema

    from api.services.actions_communes import barrieres as B
    from api.services.integrations.connectors import outil as O
    from api.services.workflow import cases_selon_l_etat as CS
    from api.services.workflow.etat_des_connecteurs import ATTRIBUT

    assert CASE not in _schema(6) and CASE in _schema(7)
    case = _schema(7)[CASE]
    sous = case["properties"]
    assert set(sous) == {"numero_de_commande", "telephone", "prenom", "articles", "total", "adresse"}, set(sous)
    assert sous["articles"]["maxItems"] == 2
    assert all(_mots(s["description"]) <= 10 for s in sous.values()), {k: s["description"] for k, s in sous.items()}
    assert _mots(json.dumps(case, ensure_ascii=False)) <= 140  # schéma court : une phrase par sous-case
    for version, refusee in ((6, True), (7, False)):
        agent = SimpleNamespace(current_node=SimpleNamespace(data=SimpleNamespace(gabarit_version=version)))
        moteur = SimpleNamespace(_gathered_context=fiche_de_l_appel(), _call_context_vars={}, active_agent=agent, **{ATTRIBUT: {"fiche": "commande"}})
        _, montrees = CS.outils_selon_l_etat(moteur, ToolsSchema(standard_tools=[O.schema(_outil_de("fiche"), "fiche", {}, version)]))
        du_modele = {"a_dire": "Je cherche.", CASE: {"prenom": "Zoe"}}
        reste, ecartee, entiere = B.ecarter_les_cases_sans_objet(du_modele, montrees["fiche"])
        if refusee:
            refus = ecartee or entiere  # la fiche qui ne porte que cette case est refusée entière ; avec d'autres cases, seule la sienne est écartée
            assert refus["raison"] == "case_sans_objet" and (entiere is not None or CASE not in reste), (version, ecartee, entiere)
        else:
            assert (ecartee, entiere) == (None, None) and CASE in reste
        assert (CASE in PO._schema_de_la_fiche(SimpleNamespace(appel={CLE: version}))) is not refusee


def _outil_de(action: str) -> SimpleNamespace:
    return SimpleNamespace(name=action, description="Description de la base, écrite par une autre version.",
                           definition={"config": {"connecteur": "commande", "action": action}})


def test_7_json_porte_la_case_de_la_fiche_en_plus_de_celle_du_service():
    racine = Path(TX.__file__).parent / "gemma-4" / "contrats"
    sept = (racine / "7.json").read_text(encoding="utf-8")
    assert sept.count(CASE) >= 2  # la case de la fiche s'ajoute à celle de l'étape service, déjà là


@pytest.mark.parametrize("version, doit_demander_le_numero", [(6, True), (7, False)])
async def test_retrouver_version_6_egal_a_la_base(essai_de, version, doit_demander_le_numero):
    """Un numéro dit qui n'est pas celui qui appelle, sans numéro de commande : en 6 le service demande le numéro (D60, comme avant) ; en 7 le même moteur
    que la fiche (une donnée de plus, jamais la commande d'un autre)."""
    e = await essai_de()
    e.ctx.appel = {"caller_number": "+33600000000", CLE: version}
    e.dit("c'est pour ma commande, mon numéro est le 06 11 22 33 44")
    r = await porte_du_service.executer_la_fiche_du_service({CASE: {"telephone": "06 11 22 33 44"}, "a_dire": "x"}, e.ctx)
    texte = json.dumps(r, ensure_ascii=False)
    assert ("numero_de_commande_exige" in texte) is doit_demander_le_numero, r
    assert ("il_manque" in texte) is not doit_demander_le_numero, r
