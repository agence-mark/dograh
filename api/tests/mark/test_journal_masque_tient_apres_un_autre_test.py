"""[.mark] Clôture, lot propreté (point 4) : un test qui règle le patcher de loguru le rend en sortie.

Les trois tests de journal finissaient par ``logger.configure(patcher=lambda r: None)`` : le filtre de production (``enrich_log_record``,
R-EV6) restait débranché pour tous les tests suivants du même processus. Ici, le premier test rejoue l'un d'eux, le second ne règle RIEN :
son journal doit sortir masqué (type seul, jamais le message de l'erreur). Les deux se jouent dans cet ordre, dans un même processus.
"""

from __future__ import annotations

import loguru

from api.tests.mark import test_journal_protege_pile as autre_test


def test_a_un_test_qui_regle_le_patcher_est_joue_d_abord(journal_de_production):
    autre_test.test_le_journal_loguru_garde_la_pile_d_un_journal_de_l_amont()


def test_b_le_journal_d_un_test_suivant_reste_masque_sans_rien_regler():
    lignes: list[str] = []
    identifiant = loguru.logger.add(lambda m: lignes.append(str(m)), level="ERROR", format="{message}")
    try:
        try:
            raise ValueError("message prive du client")
        except ValueError:
            loguru.logger.exception("panne")
    finally:
        loguru.logger.remove(identifiant)
    texte = "".join(lignes)
    assert "ValueError" in texte and "Traceback" in texte, texte
    assert "message prive" not in texte.replace('raise ValueError("message prive du client")', ""), texte
