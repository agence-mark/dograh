"""[.mark] Tranche 10B-d0 : le marqueur ``pose_par`` ``gabarit`` de l'outil de transfert survit, et ne se pose pas de l'extérieur.

- une édition par la route outil (PUT) garde le marqueur, même si le corps ne le porte pas ; un client de l'API ne peut pas le poser (PUT ou POST : valeur ignorée, jamais un refus,
  car l'écran renvoie la configuration lue telle quelle) ;
- l'installation reprend l'outil existant de même nom et même destination (un seul en base) et lui pose le marqueur.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from api.schemas.tool import TransferCallToolDefinition
from api.services.gabarits import installation as I
from api.tests.mark import equipe_commun
from api.tests.mark.equipe_commun import client_http, creer_compte, creer_organisation, entetes

sans_preparation_des_organisations = equipe_commun.sans_preparation_des_organisations  # la fixture est reprise sous son nom

NOM = "transferer_au_restaurant"
DESTINATION = "{{numero_transfert}}"


def _definition(**config) -> dict:
    return {"schema_version": 1, "type": "transfer_call", "config": {"destination_source": "static", "destination": DESTINATION, "messageType": "none", **config}}


def test_le_schema_de_la_route_porte_le_marqueur_sans_le_perdre():
    d = TransferCallToolDefinition.model_validate(_definition(pose_par="gabarit")).model_dump()
    assert d["config"]["pose_par"] == "gabarit"


@pytest.mark.usefixtures("sans_preparation_des_organisations")
async def test_la_route_garde_le_marqueur_a_l_edition_et_ne_le_pose_pas_de_l_exterieur(db_session):
    org = await creer_organisation(db_session, "marqueur")
    user, jeton = await creer_compte(db_session, "marqueur@example.com", role="Administrateur", organisations=[org])
    pose = await db_session.create_tool(organization_id=org, user_id=user.id, name=NOM, definition=_definition(pose_par="gabarit"), category="transfer_call", description="x")
    ordinaire = await db_session.create_tool(organization_id=org, user_id=user.id, name="autre", definition=_definition(), category="transfer_call", description="x")
    async with client_http() as c:
        # édition d'un outil marqué, corps sans marqueur (ou avec une autre valeur) : gardé
        for corps in (_definition(timeout=40), _definition(timeout=40, pose_par="autre")):
            r = await c.put(f"/api/v1/tools/{pose.tool_uuid}", headers=entetes(jeton, org), json={"definition": corps})
            assert r.status_code == 200, r.text
            assert (await db_session.get_tool_by_uuid(pose.tool_uuid, org)).definition["config"]["pose_par"] == "gabarit"
        # un client ne le pose pas sur un outil qui ne l'a pas : valeur ignorée
        r = await c.put(f"/api/v1/tools/{ordinaire.tool_uuid}", headers=entetes(jeton, org), json={"definition": _definition(pose_par="gabarit")})
        assert r.status_code == 200, r.text
        assert "pose_par" not in (await db_session.get_tool_by_uuid(ordinaire.tool_uuid, org)).definition["config"]
        # ni à la création
        r = await c.post("/api/v1/tools/", headers=entetes(jeton, org), json={"name": "cree", "category": "transfer_call", "definition": _definition(pose_par="gabarit")})
        assert r.status_code == 200, r.text
        cree = await db_session.get_tool_by_uuid(r.json()["tool_uuid"], org)
        assert "pose_par" not in cree.definition["config"]


async def test_la_reinstallation_pose_le_marqueur_sur_l_outil_existant_sans_en_creer_un_second():
    base: list = []

    class Db:
        async def get_tools_for_organization(self, org, status=None, category=None):
            return list(base)

        async def create_tool(self, **k):
            o = SimpleNamespace(tool_uuid=f"u{len(base)}", name=k["name"], definition=k["definition"])
            base.append(o)
            return o

        async def update_tool(self, tool_uuid, organization_id, definition=None, **_k):
            o = next(o for o in base if o.tool_uuid == tool_uuid)
            o.definition = definition
            return o

    with patch.object(I, "db_client", Db()):
        premier = await I._outil_de_transfert(1, 1, DESTINATION, NOM, "d")
        base[0].definition = _definition()  # un outil posé avant le marqueur
        second = await I._outil_de_transfert(1, 1, DESTINATION, NOM, "d")
    assert premier == second and len(base) == 1
    assert base[0].definition["config"]["pose_par"] == "gabarit"
