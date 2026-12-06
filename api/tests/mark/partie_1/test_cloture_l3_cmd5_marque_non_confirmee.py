"""Clôture lot 3, CMD-5 (INV-22b, R2 du 03/12) : une marque « accord retiré » posée et jamais confirmée (le serveur est tombé entre la marque et l'envoi) se reprend sur la MÊME
ligne : le choix de la ligne alertée est stable. Base réelle, aucune doublure de la base.

Client « Oui. » (X) / l'agent note une seconde version (Y) / Client « Ah, allergique aux noix. » / (raccroche ; la fin d'appel marque X, le serveur tombe avant l'envoi) : au
passage suivant (filet sans fiche), X est reprise et alertée une fois ; Y est annulée sans alerte."""

from __future__ import annotations

import pytest

from api.db.bases_clients.restauration_commun import maintenant
from api.tests.mark.partie_1 import test_cloture_l1_structure as L1
from api.tests.mark.partie_1.test_p1f_correctifs_audit_final_f1_version_remplacee import _alertes_recues
from api.tests.mark.partie_1.test_p1f_lot8_a1_allergie_apres_le_oui import _enregistree
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent la reprise de la
# marque (CMD-5) et comptent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")


async def _marques(e) -> dict[str, bool]:
    """Les marques « accord retiré » de l'appel : numéro -> confirmée (plus d'heure de reprise)."""
    return {r["numero"]: r["reprendre_le"] is None for r in await e.monde.c.fetch(
        "SELECT a.numero::text AS numero, a.reprendre_le FROM mark.resto_alerte a JOIN mark.resto_commande k ON k.numero = a.numero "
        "WHERE a.raison = 'accord_retire' AND k.appel_id = $1", str(e.ctx.run_id))}


@pytest.mark.parametrize("marquee_sur", ["la_plus_ancienne", "la_plus_recente"])
async def test_la_marque_non_confirmee_est_reprise_sur_sa_ligne(essai_de, monkeypatch, marquee_sur):
    e, numero = await _enregistree(essai_de)
    autre = await e.monde.c.fetchval(
        "INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, appel_id, accord_retire_le, accord_donne_le) "
        "VALUES (gen_random_uuid(), 'X9', $1, 'emporter', 0, 'retenue', $2, now(), now()) RETURNING numero::text", e.monde.a, str(e.ctx.run_id))
    await e.monde.c.execute("UPDATE mark.resto_commande SET accord_retire_le = now() WHERE numero = $1::uuid", numero)
    ages = {numero: 90, autre: 60}  # ``numero`` : la plus ancienne ; ``autre`` : la plus récente (celle que le filet sans fiche choisit sans marque)

    async def vieillir(c, appel_id: str, minutes: int) -> None:
        for n, age in ages.items():
            await c.execute("UPDATE mark.resto_commande SET maj_le = $3::timestamptz - make_interval(mins => $2), accord_donne_le = $3::timestamptz - make_interval(mins => $2) WHERE numero = $1::uuid",
                            n, age, await maintenant(c))

    monkeypatch.setattr(L1, "_vieillir", vieillir)
    marquee = autre if marquee_sur == "la_plus_recente" else numero
    m = await maintenant(e.monde.c)
    # décor (A-1, 068) : une marque posée par le code porte l'appel de sa commande (la 068 le recopie sur les marques d'avant)
    await e.monde.c.execute(  # R2 : marque posée, l'alerte n'est jamais partie, l'heure de reprise est passée
        "INSERT INTO mark.resto_alerte (site_id, numero, raison, appel_id, le, reprendre_le) VALUES ($1, $2::uuid, 'accord_retire', $4, $3::timestamptz - interval '20 minutes', $3::timestamptz - interval '10 minutes')",
        e.monde.a, marquee, m, str(e.ctx.run_id))
    alertes = _alertes_recues(monkeypatch)
    libres: list = []
    await L1._le_filet_sans_fiche(e, libres)
    statuts = {n: await e.monde.c.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1::uuid", n) for n in (numero, autre)}
    assert len(alertes) + len(libres) == 1, (alertes, libres, await _marques(e), statuts)
    assert await _marques(e) == {marquee: True}, (await _marques(e), statuts)
    assert set(statuts.values()) == {"annulee"}, statuts
