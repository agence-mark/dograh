"""[.mark] Clôture, lot propreté (point 4) : un test qui règle le patcher de loguru le rend EN L'ÉTAT en sortie.

Les trois tests de journal finissaient par ``logger.configure(patcher=lambda r: None)``, puis (première version de la fixture) par la pose du filtre
de production, qui n'est jamais posé en test (``setup_logging`` s'arrête avant) : dans les deux cas l'état fuyait aux tests suivants.
Ici : le réglage du journal (``logger._core.patcher``) relevé au début du module doit être identique après un test qui utilise la fixture.
"""

from __future__ import annotations

import pytest
from loguru import logger

from api.tests.mark import test_journal_protege_pile as autre_test

_AVANT: list = []


@pytest.fixture(scope="module", autouse=True)
def _releve_du_reglage_au_debut_du_module():
    _AVANT.append(logger._core.patcher)
    yield
    _AVANT.clear()


def test_a_un_test_qui_utilise_la_fixture_est_joue_d_abord(journal_de_production):
    autre_test.test_le_journal_loguru_garde_la_pile_d_un_journal_de_l_amont()


def test_b_le_reglage_du_journal_est_identique_apres_ce_test():
    assert logger._core.patcher is _AVANT[0]
