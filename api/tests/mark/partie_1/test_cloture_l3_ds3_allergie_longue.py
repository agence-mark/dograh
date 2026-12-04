"""[.mark] Clôture du moteur, lot 3, DS-3 (INV-11), reprise : l'allergie dite n'est jamais coupée (D23), la marque d'alerte non plus.

Défaut de l'audit du 03/12 : la 067 bornait ``resto_alerte.allergie`` à 300 signes ; une allergie plus longue levait ``CheckViolationError``, aucune alerte ne partait, la fin d'appel
s'arrêtait (annulations demandées non réglées). Décision du coordinateur (03/12 15 h 10) : la clé unique porte une empreinte de l'allergie, le texte reste sans borne ; une marque
d'allergie sans texte est refusée (INV-11, ``03-envoi-et-alertes.md`` ligne ``allergie_non_transmise``).

| Test | Ce qu'il prouve |
|---|---|
| ``test_une_allergie_de_plus_de_300_signes_alerte_une_fois`` | allergie très longue : une alerte, le texte entier en base, rejouée : toujours une |
| ``test_la_fin_d_appel_va_au_bout_avec_une_allergie_longue`` | fin d'appel : l'alerte part ET l'annulation demandée est réglée |
| ``test_une_marque_d_allergie_sans_texte_est_refusee`` | ``allergie=None`` pour ``allergie_non_transmise`` : erreur claire, rien noté |
| ``test_la_descente_067_avec_deux_marques_d_allergie`` | la descente garde la plus ancienne et la montée remet la colonne |
| ``test_noix_et_noix_avec_casse_et_blancs_font_une_seule_marque`` | F31 : « Noix » et «  noix  » ont la même empreinte : une marque |
| ``test_la_montee_067_jouee_deux_fois`` | F31 : la 067 rejouée : une version, la même clé, les marques gardées |
"""

from __future__ import annotations

import uuid

import pytest

from api.db.bases_clients import connexion as schema
from api.db.bases_clients import restauration_liaison as liaison_db
from api.tests.mark.partie_1.aides_briques import descendre_jusqu_a
from api.tests.mark.partie_1.test_cloture_l2_invariants import _enregistree, _secours_qui_note
from api.tests.mark.partie_1.test_p1f_lot10b_c_audit_fable import _alertes
from api.tests.mark.partie_1.test_p1f_lot10b_c_audit_pierre_3 import _allergie_dite_au_rappel
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import premiere_commande, retrouver, second_appel
from api.tests.mark.equipe_commun import sans_preparation_des_organisations  # noqa: F401
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401
from api.tests.mark.test_contacts_portail import seconde_base  # noqa: F401
from api.tests.mark.test_restauration_reservation import salle  # noqa: F401
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")

LONGUE = ", ".join(f"allergie numero {i} tres grave" for i in range(14))
assert len(LONGUE) > 300


async def test_une_allergie_de_plus_de_300_signes_alerte_une_fois(essai_de):
    """Client « Allergique aux noix, noix de cajou, pistaches, amandes, sésame, moutarde… » (plus de 300 signes) / le restaurant est alerté une fois, avec tout le texte ;
    la fin rejouée n'alerte pas deux fois."""
    from api.services.restauration.caisse.envoi_a_la_fin import alerter_l_allergie_de_l_appel

    vus: list[str] = []
    e, numero = await _enregistree(essai_de)
    await alerter_l_allergie_de_l_appel(e.monde.c, None, str(e.ctx.run_id), numero, LONGUE, _secours_qui_note(vus))
    await alerter_l_allergie_de_l_appel(e.monde.c, None, str(e.ctx.run_id), numero, LONGUE, _secours_qui_note(vus))
    assert len(vus) == 1 and LONGUE in vus[0], vus
    assert await e.monde.c.fetchval("SELECT allergie FROM mark.resto_alerte WHERE raison = 'allergie_non_transmise'") == LONGUE


async def test_la_fin_d_appel_va_au_bout_avec_une_allergie_longue(essai_de, monkeypatch):
    """Client « Ma fille est allergique à … » (plus de 300 signes), raccroche ; le même appel avait demandé l'annulation d'une autre commande, remise entre-temps / le restaurant
    est alerté de l'allergie ET de l'annulation (la fin d'appel ne s'arrête pas)."""
    alertes = _alertes(monkeypatch)
    e1, ancienne, court = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await retrouver(e2)
    _allergie_dite_au_rappel(e2, LONGUE)
    await e2.tour("ma fille est allergique à plein de choses")
    remise = await e2.monde.c.fetchval(
        "INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, appel_id, annulation_demandee_par, annulation_demandee_le) "
        "VALUES (gen_random_uuid(), 'X8', $1, 'emporter', 0, 'terminee', 'appel-d-avant', $2, now()) RETURNING numero::text", e2.monde.a, str(e2.ctx.run_id))
    await e2.finir_l_appel()
    assert await e2.monde.c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE raison = 'allergie_non_transmise'") == 1
    assert await e2.monde.c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE raison = 'prete_annulee' AND numero = $1::uuid", remise) == 1, alertes


async def test_une_marque_d_allergie_sans_texte_est_refusee(essai_de):
    """Une alerte d'allergie qui ne dit pas l'allergie n'a pas de marque : erreur claire, rien noté (INV-11)."""
    e, numero = await _enregistree(essai_de)
    with pytest.raises(ValueError, match="allergie"):
        await liaison_db.marquer_l_allergie_alertee(e.monde.c, e.monde.a, numero, str(e.ctx.run_id), None)
    assert await e.monde.c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE raison = 'allergie_non_transmise'") == 0


async def test_la_descente_067_avec_deux_marques_d_allergie(base_prete):
    """Deux allergies d'un même appel sur une commande / la descente garde la plus ancienne (la clé d'avant est unique par appel), la montée remet la colonne."""
    c = await schema.connecter_proprietaire(base_prete)
    try:
        await c.execute("INSERT INTO mark.entreprise (raison_sociale) VALUES ('E')")
        site = await c.fetchval("INSERT INTO mark.site (entreprise_id, cle, nom) SELECT id, 'a', 'A' FROM mark.entreprise LIMIT 1 RETURNING id")
        numero = uuid.uuid4()
        await c.execute("INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, dernier_essai_le) VALUES ($1, 'C1', $2, 'emporter', 1000, 'envoyee', now())", numero, site)
        for allergie in ("noix", LONGUE):
            await c.execute("INSERT INTO mark.resto_alerte (site_id, numero, raison, appel_id, allergie) VALUES ($1, $2, 'allergie_non_transmise', 'appel-1', $3)", site, numero, allergie)
        for _ in range(2):  # la descente se rejoue
            await descendre_jusqu_a(c, 67)
        assert await c.fetchval("SELECT 1 FROM mark.schema_version WHERE version = 67") is None
        assert await c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE numero = $1", numero) == 1
        assert not await c.fetchval("SELECT 1 FROM information_schema.columns WHERE table_schema = 'mark' AND table_name = 'resto_alerte' AND column_name LIKE 'allergie%'")
        assert 67 in await schema.appliquer_migrations(c)
        assert await c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE numero = $1", numero) == 1
        await c.execute("INSERT INTO mark.resto_alerte (site_id, numero, raison, appel_id, allergie) VALUES ($1, $2, 'allergie_non_transmise', 'appel-1', $3)", site, numero, LONGUE)
        assert await c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE numero = $1", numero) == 2
    finally:
        await c.close()


async def test_noix_et_noix_avec_casse_et_blancs_font_une_seule_marque(essai_de):
    """F31 (faibles du lot 3) : « Noix » puis « noix » avec des blancs autour, même appel, même commande : l'empreinte (minuscules, sans blancs aux bouts) est la même, une seule marque."""
    e, numero = await _enregistree(essai_de)
    appel = str(e.ctx.run_id)
    assert await liaison_db.marquer_l_allergie_alertee(e.monde.c, e.monde.a, numero, appel, "Noix") is True
    await liaison_db.confirmer_l_allergie_alertee(e.monde.c, e.monde.a, numero, appel, "Noix")
    assert await liaison_db.marquer_l_allergie_alertee(e.monde.c, e.monde.a, numero, appel, "  noix ") is False
    assert await e.monde.c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE raison = 'allergie_non_transmise'") == 1


async def test_la_montee_067_jouee_deux_fois(base_prete):
    """F31 (faibles du lot 3) : la 067 jouée deux fois (reprise après un arrêt) : une seule version au registre, la même clé, les marques gardées ; la suite remonte."""
    from pathlib import Path

    c = await schema.connecter_proprietaire(base_prete)
    try:
        await c.execute("INSERT INTO mark.entreprise (raison_sociale) VALUES ('E')")
        site = await c.fetchval("INSERT INTO mark.site (entreprise_id, cle, nom) SELECT id, 'a', 'A' FROM mark.entreprise LIMIT 1 RETURNING id")
        numero = uuid.uuid4()
        await c.execute("INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, dernier_essai_le) VALUES ($1, 'C1', $2, 'emporter', 1000, 'envoyee', now())", numero, site)
        await descendre_jusqu_a(c, 67)
        await c.execute("INSERT INTO mark.resto_alerte (site_id, numero, raison, appel_id) VALUES ($1, $2, 'allergie_non_transmise', 'appel-1')", site, numero)
        fichier = next((Path(schema.__file__).parent / "migrations").glob("067-*.sql"))
        for _ in range(2):
            async with c.transaction():
                await c.execute(fichier.read_text(encoding="utf-8"))
        assert await c.fetchval("SELECT count(*) FROM mark.schema_version WHERE version = 67") == 1
        assert "allergie_empreinte" in await c.fetchval("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'resto_alerte_une_par_cause'")
        await c.execute("INSERT INTO mark.resto_alerte (site_id, numero, raison, appel_id, allergie) VALUES ($1, $2, 'allergie_non_transmise', 'appel-1', 'Noix')", site, numero)
        with pytest.raises(Exception, match="resto_alerte_une_par_cause"):
            await c.execute("INSERT INTO mark.resto_alerte (site_id, numero, raison, appel_id, allergie) VALUES ($1, $2, 'allergie_non_transmise', 'appel-1', ' noix ')", site, numero)
        assert await c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE numero = $1", numero) == 2
        assert 68 in await schema.appliquer_migrations(c)
        assert await c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE numero = $1", numero) == 2
    finally:
        await c.close()
