"""[.mark] T37 reprise : la lecture de la fiche finale des appels, sur la vraie base de test (cloisonnement par organisation, dans la requête).

| Test | Ce qu'il prouve |
|---|---|
| F5 | la fiche d'un appel d'une autre organisation n'est jamais lue (4e = ``None``) ; celle de la bonne est lue ; sans les deux arguments, 4e = ``None`` |
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import delete

from api.db import db_client
from api.db.models import OrganizationModel, WorkflowModel, WorkflowRunModel

CLE = "cle_de_la_fiche_d_essai"
FICHE = {"etape": "annulee"}


async def _un_appel(organisation: int) -> tuple[int, int]:
    async with db_client.async_session() as session:
        agent = WorkflowModel(name="agent", organization_id=organisation, workflow_definition={}, workflow_configurations={})
        session.add(agent)
        await session.flush()
        appel = WorkflowRunModel(name="appel", workflow_id=agent.id, mode="twilio", is_completed=True, gathered_context={CLE: FICHE, "autre": 1})
        session.add(appel)
        await session.flush()
        ids = (agent.id, appel.id)
        await session.commit()
    return ids


@pytest.fixture
async def deux_organisations():
    organisations = []
    async with db_client.async_session() as session:
        for _ in range(2):
            org = OrganizationModel(provider_id=f"test-t37b-{uuid.uuid4()}")
            session.add(org)
            await session.flush()
            organisations.append(org.id)
        await session.commit()
    appels = [await _un_appel(o) for o in organisations]
    agents = [a for a, _ in appels]
    yield organisations, [i for _, i in appels]
    async with db_client.async_session() as session:
        await session.execute(delete(WorkflowRunModel).where(WorkflowRunModel.workflow_id.in_(agents)))
        await session.execute(delete(WorkflowModel).where(WorkflowModel.id.in_(agents)))
        await session.execute(delete(OrganizationModel).where(OrganizationModel.id.in_(organisations)))
        await session.commit()


async def test_f5_la_fiche_d_une_autre_organisation_n_est_pas_lue(deux_organisations):
    (org_a, _), (appel_a, appel_b) = deux_organisations
    lues = {i: reste for i, _, _, reste in await db_client.get_workflow_runs_completion([appel_a, appel_b], organization_id=org_a, cle_de_la_fiche=CLE)}
    assert lues == {appel_a: FICHE, appel_b: None}, lues
    sans = await db_client.get_workflow_runs_completion([appel_a, appel_b], organization_id=org_a)
    assert [ligne[3] for ligne in sans] == [None, None], sans
    sans = await db_client.get_workflow_runs_completion([appel_a, appel_b], cle_de_la_fiche=CLE)
    assert [ligne[3] for ligne in sans] == [None, None], sans
