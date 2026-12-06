"""[.mark] Clôture du moteur, lot 3, CMD-5 / R3-R4 (INV-22b) : une alerte « accord retiré » par appel au plus.

Règle (décisions du coordinateur : réaudit du 02/12 14 h 27 R3/R4, CMD-5 du 03/12 0 h 47) : la ligne de la fiche part, ou est alertée si l'accord est retiré ; les autres lignes
``retenue`` de l'appel sont annulées SANS alerte ; sans fiche, l'alerte unique s'attache à la plus récente. Client E9 « Oui. » … change en E12 … « Ah, allergique aux noix. »
(raccroche) : une seule alerte, sur E12 ; E9 annulée sans alerte. Le test rouge de l'invariant est ``test_cloture_l2_invariants.py::test_inv22b_…``.

| Test | Ce qu'il prouve |
|---|---|
| ``test_fin_d_appel_…`` | fin d'appel normale : une alerte, sur la ligne de la fiche ; la seconde ligne est annulée sans alerte |
| ``test_filet_sans_fiche_…`` | filet sans fiche : une alerte, sur la ligne la plus récente (dans les deux sens d'âge) |
| ``test_rejeu_…`` | la fin d'appel rejouée, puis le filet : toujours une seule alerte |
"""

from __future__ import annotations

import pytest

from api.db.bases_clients.restauration_commun import maintenant

from api.tests.mark.partie_1 import invariants_moteur as INV
from api.tests.mark.partie_1 import test_cloture_l1_structure as L1
from api.tests.mark.partie_1.test_p1f_correctifs_audit_final_f1_version_remplacee import _alertes_recues
from api.tests.mark.partie_1.test_p1f_lot8_a1_allergie_apres_le_oui import _enregistree, _greffier_qui_note_l_allergie
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")


async def _allergie_apres_le_oui_et_une_autre_ligne_marquee(essai_de):
    """Décor commun : « Oui, c'est bon. » / « Ah, allergique aux noix. » (la ligne de la fiche est annulée, accord retiré) ; une seconde ligne de l'appel, marquée, reste ``retenue``
    (coupure entre deux écritures)."""
    e, numero = await _enregistree(essai_de)
    _greffier_qui_note_l_allergie(e)
    await e.tour("ah, et mon fils est allergique aux noix", note_generale="allergique aux noix")
    autre = await e.monde.c.fetchval(
        "INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, appel_id, accord_retire_le, accord_donne_le) "
        "VALUES (gen_random_uuid(), 'X9', $1, 'emporter', 0, 'retenue', $2, now(), now()) RETURNING numero::text", e.monde.a, str(e.ctx.run_id))
    return e, numero, autre


async def _alertes_en_base(e) -> list[str]:
    return [r["numero"] for r in await e.monde.c.fetch(
        "SELECT a.numero::text AS numero FROM mark.resto_alerte a JOIN mark.resto_commande k ON k.numero = a.numero "
        "WHERE a.raison = 'accord_retire' AND k.appel_id = $1", str(e.ctx.run_id))]


async def _statut(e, numero: str) -> str:
    return await e.monde.c.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1::uuid", numero)


async def test_fin_d_appel_une_seule_alerte_sur_la_ligne_de_la_fiche(essai_de, monkeypatch):
    """Client « Oui, c'est bon. » / « Ah, allergique aux noix. » / raccroche, avec une autre ligne sans accord restée ``retenue`` : une alerte, sur la ligne de la fiche ;
    l'autre ligne est annulée sans alerte."""
    alertes = _alertes_recues(monkeypatch)
    e, numero, autre = await _allergie_apres_le_oui_et_une_autre_ligne_marquee(essai_de)
    await e.finir_l_appel()
    assert len(alertes) == 1, alertes
    assert await _alertes_en_base(e) == [numero]
    assert await _statut(e, autre) == "annulee" and await _statut(e, numero) == "annulee"
    assert e.source.prise.recues == []
    assert await INV.inv22b_une_alerte_par_appel_pour_les_lignes_non_accordees(e.monde.c) == []


@pytest.mark.parametrize("age_de_la_fiche, age_de_l_autre, plus_recente", [(60, 90, "fiche"), (90, 60, "autre")])
async def test_filet_sans_fiche_une_seule_alerte_sur_la_plus_recente(essai_de, monkeypatch, age_de_la_fiche, age_de_l_autre, plus_recente):
    """Client « Oui. » (E9) / change (E12) / « Ah, allergique aux noix. » / raccroche, la fin d'appel est perdue et la fiche aussi : le filet ne lit que les marques ; deux lignes
    marquées : une alerte, sur la plus récente ; l'autre est annulée sans alerte."""
    e, numero = await _enregistree(essai_de)
    autre = await e.monde.c.fetchval(
        "INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, appel_id, accord_retire_le, accord_donne_le) "
        "VALUES (gen_random_uuid(), 'X9', $1, 'emporter', 0, 'retenue', $2, now(), now()) RETURNING numero::text", e.monde.a, str(e.ctx.run_id))
    await e.monde.c.execute("UPDATE mark.resto_commande SET accord_retire_le = now() WHERE numero = $1::uuid", numero)
    alertes = _alertes_recues(monkeypatch)
    ages = {numero: age_de_la_fiche, autre: age_de_l_autre}

    async def vieillir(c, appel_id: str, minutes: int) -> None:  # décor : deux âges d'accord différents (l'original met les deux lignes au même âge)
        for n, age in ages.items():
            await c.execute("UPDATE mark.resto_commande SET maj_le = $3::timestamptz - make_interval(mins => $2), accord_donne_le = $3::timestamptz - make_interval(mins => $2) WHERE numero = $1::uuid",
                            n, age, await maintenant(c))

    monkeypatch.setattr(L1, "_vieillir", vieillir)
    libres: list = []
    await L1._le_filet_sans_fiche(e, libres)
    attendue = numero if plus_recente == "fiche" else autre
    assert await _alertes_en_base(e) == [attendue], (await _alertes_en_base(e), libres)
    assert len(alertes) + len(libres) == 1, (alertes, libres)
    assert await _statut(e, numero) == "annulee" and await _statut(e, autre) == "annulee"
    assert e.source.prise.recues == []
    assert await INV.inv22b_une_alerte_par_appel_pour_les_lignes_non_accordees(e.monde.c) == []


async def test_rejeu_de_la_fin_d_appel_toujours_une_seule_alerte(essai_de, monkeypatch):
    """La fin d'appel jouée deux fois, avec une autre ligne sans accord : une seule alerte pour l'appel."""
    alertes = _alertes_recues(monkeypatch)
    e, numero, autre = await _allergie_apres_le_oui_et_une_autre_ligne_marquee(essai_de)
    await e.finir_l_appel()
    await e.finir_l_appel()
    assert len(alertes) == 1, alertes
    assert await _alertes_en_base(e) == [numero]
    assert await INV.inv22b_une_alerte_par_appel_pour_les_lignes_non_accordees(e.monde.c) == []
