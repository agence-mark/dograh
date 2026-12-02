"""[.mark] Correctifs D2, revérification du 02/12 : (1) la route « garder ma retouche » a sa décision d'accès, jamais ouverte à une clé d'API ; (2) « 0033 04 72… » est un numéro français."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from api.services.equipe_mark import registre_routes as registre
from api.services.equipe_mark.droits_effectifs import permissions_de
from api.services.gabarits import formulaire as F

CHEMIN = "/gabarits/agents/{workflow_id}/retouches/{etape}/garder"


def test_la_route_garder_a_une_decision_agents_modifier_sans_cle():
    trouvee = registre.decision_de("POST", CHEMIN)
    assert trouvee is not None, "route sans décision d'accès"
    decision = trouvee[0]
    assert isinstance(decision, registre.Permission) and decision.cle == "agents.modifier" and decision.pour_cle is None  # comme « appels/relu » : un geste de l'équipe


async def test_une_cle_d_api_sans_role_n_a_pas_la_permission_de_la_route_garder():
    cle = SimpleNamespace(id=1, selected_organization_id=1, par_cle_api=True, cle_api_role_id=None)
    decision = registre.decision_de("POST", CHEMIN)[0]
    assert decision.cle not in await permissions_de(cle)


@pytest.mark.parametrize("brut", ["0033 04 72 00 00 00", "0033 (0)4 72 00 00 00", "+33 (0)4 72 00 00 00", "04 72 00 00 00"])
def test_zero_zero_trente_trois_donne_le_meme_numero(brut):
    assert F.numero_de_transfert(brut) == "+33472000000"


def test_zero_zero_trente_trois_trop_court_est_refuse():
    with pytest.raises(ValueError):
        F.numero_de_transfert("0033 4 72 00 00")
