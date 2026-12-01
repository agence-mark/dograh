"""[.mark] Correctifs C1, B1 : la lecture de ``gathered_context["allergie"]`` des appels, sur la vraie base de test (cloisonnement par organisation, dans la requête).

| Test | Ce qu'il prouve |
|---|---|
| ``test_l_allergie_d_une_autre_organisation_n_est_pas_lue`` | seule l'allergie de l'appel de la bonne organisation est rendue ; une valeur vide ou absente n'est pas rendue |
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import delete

from api.db import db_client
from api.db.models import OrganizationModel, WorkflowModel, WorkflowRunModel


async def _un_appel(organisation: int, contexte: dict) -> tuple[int, int]:
    async with db_client.async_session() as session:
        agent = WorkflowModel(name="agent", organization_id=organisation, workflow_definition={}, workflow_configurations={})
        session.add(agent)
        await session.flush()
        appel = WorkflowRunModel(name="appel", workflow_id=agent.id, mode="twilio", is_completed=True, gathered_context=contexte)
        session.add(appel)
        await session.flush()
        ids = (agent.id, appel.id)
        await session.commit()
    return ids


@pytest.fixture
async def appels():
    organisations = []
    async with db_client.async_session() as session:
        for _ in range(2):
            org = OrganizationModel(provider_id=f"test-c1-allergie-{uuid.uuid4()}")
            session.add(org)
            await session.flush()
            organisations.append(org.id)
        await session.commit()
    a = await _un_appel(organisations[0], {"allergie": "noix"})
    b = await _un_appel(organisations[1], {"allergie": "lait"})
    vide = await _un_appel(organisations[0], {"allergie": "  "})
    sans = await _un_appel(organisations[0], {"autre": 1})
    agents = [x for x, _ in (a, b, vide, sans)]
    yield organisations[0], a[1], b[1], vide[1], sans[1]
    async with db_client.async_session() as session:
        await session.execute(delete(WorkflowRunModel).where(WorkflowRunModel.workflow_id.in_(agents)))
        await session.execute(delete(WorkflowModel).where(WorkflowModel.id.in_(agents)))
        await session.execute(delete(OrganizationModel).where(OrganizationModel.id.in_(organisations)))
        await session.commit()


async def test_l_allergie_d_une_autre_organisation_n_est_pas_lue(appels):
    org_a, appel_a, appel_b, vide, sans = appels
    lues = await db_client.get_workflow_runs_valeurs_de_la_fiche([appel_a, appel_b, vide, sans], organization_id=org_a, cle="allergie")
    assert lues == [(appel_a, "noix")], lues
