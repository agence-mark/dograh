"""[.mark] Lot 4, faible L4-5 (audit 2 ; ``99-a-valider.md`` R-EV7, reco appliquée « lot propreté ») : la règle des délais (un chiffre de 5 à 240 minutes par pas de 5, ou vide)
n'était tenue qu'à l'entrée (bouton, écran, installation) ; le portail écrit directement en base et pouvait y mettre 33. Après : la base refuse (``CHECK``), pour
``resto_zone.delai`` et ``resto_reglage_type.delai_annonce``. Client « C'est long ? » / Agent « Environ trente-cinq minutes. », jamais « trente-trois ».

| Test | Ce qu'il prouve |
|---|---|
| ``test_la_base_refuse_un_delai_de_zone_hors_regle`` | 33, 0, 245, 600 refusés ; 5, 35, 240 et vide acceptés (``resto_zone.delai``) |
| ``test_la_base_refuse_un_delai_de_type_hors_regle`` | idem pour ``resto_reglage_type.delai_annonce`` |
| ``test_la_077_monte_se_descend_et_remonte`` | descente (la contrainte part, 33 accepté), remontée (la contrainte revient) ; la tête reste unique et la plus haute |
"""

from __future__ import annotations

import asyncpg
import pytest

from api.db.bases_clients import connexion as schema
from api.tests.mark import test_base_client as BASE
from api.tests.mark.partie_1.aides_briques import descendre_jusqu_a

base_essai, base_prete = BASE.base_essai, BASE.base_prete
MIGRATION = 77
REFUSES = (33, 0, 1, 4, 245, 600, -5)
ACCEPTES = (5, 35, 100, 240, None)


async def _site(c, cle: str) -> int:
    return await c.fetchval(
        "WITH e AS (INSERT INTO mark.entreprise (raison_sociale) VALUES ('E') RETURNING id) "
        "INSERT INTO mark.site (entreprise_id, cle, nom, fuseau) SELECT id, $1, 'Pizzeria', 'Europe/Paris' FROM e RETURNING id",
        cle,
    )


async def _zone(c, site: int, delai) -> None:
    await c.execute("INSERT INTO mark.resto_zone (site_id, nom, forme, communes, delai) VALUES ($1, $2, 'communes', '{}', $3)", site, f"Z{delai}", delai)


async def test_la_base_refuse_un_delai_de_zone_hors_regle(base_prete):  # noqa: F811
    c = await schema.connecter_proprietaire(base_prete)
    try:
        site = await _site(c, "z77")
        for valeur in REFUSES:
            with pytest.raises(asyncpg.CheckViolationError):
                await _zone(c, site, valeur)
        for valeur in ACCEPTES:
            await _zone(c, site, valeur)
        # une écriture directe sur une zone en règle est refusée aussi (le portail écrit en base)
        with pytest.raises(asyncpg.CheckViolationError):
            await c.execute("UPDATE mark.resto_zone SET delai = 33 WHERE site_id = $1 AND delai = 35", site)
    finally:
        await c.close()


async def test_la_base_refuse_un_delai_de_type_hors_regle(base_prete):  # noqa: F811
    c = await schema.connecter_proprietaire(base_prete)
    try:
        site = await _site(c, "t77")
        types = ("emporter", "livraison", "sur_place")
        for valeur in REFUSES:
            with pytest.raises(asyncpg.CheckViolationError):
                await c.execute("INSERT INTO mark.resto_reglage_type (site_id, type, delai_annonce) VALUES ($1, 'emporter', $2)", site, valeur)
        for type_, valeur in zip(types, (5, 35, None)):
            await c.execute("INSERT INTO mark.resto_reglage_type (site_id, type, delai_annonce) VALUES ($1, $2, $3)", site, type_, valeur)
        with pytest.raises(asyncpg.CheckViolationError):
            await c.execute("UPDATE mark.resto_reglage_type SET delai_annonce = 33 WHERE site_id = $1 AND type = 'emporter'", site)
        await c.execute("UPDATE mark.resto_reglage_type SET delai_annonce = 240 WHERE site_id = $1 AND type = 'emporter'", site)
    finally:
        await c.close()


async def test_la_077_monte_se_descend_et_remonte(base_prete):  # noqa: F811
    c = await schema.connecter_proprietaire(base_prete)
    try:
        assert await c.fetchval("SELECT 1 FROM mark.schema_version WHERE version = $1", MIGRATION) == 1
        tete = await c.fetchval("SELECT max(version) FROM mark.schema_version")
        assert tete == max(m.version for m in schema.migrations())  # une seule tête, la plus haute
        site = await _site(c, "d77")
        async with c.transaction():
            await descendre_jusqu_a(c, MIGRATION)
        assert await c.fetchval("SELECT 1 FROM mark.schema_version WHERE version = $1", MIGRATION) is None
        await _zone(c, site, 33)  # la contrainte est partie
        await c.execute("DELETE FROM mark.resto_zone WHERE site_id = $1", site)
        assert MIGRATION in await schema.appliquer_migrations(c)
        with pytest.raises(asyncpg.CheckViolationError):
            await _zone(c, site, 33)
    finally:
        await c.close()
