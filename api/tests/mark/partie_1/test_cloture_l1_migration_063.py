"""[.mark] Clôture du moteur, lot 1 : la migration 063 (une colonne par sens, ``resto_alerte``) se monte, se descend, se remonte, sans rien perdre.

| Test | Ce qu'il prouve |
|---|---|
| montée, descente, remontée | les colonnes, la table et ses droits suivent ; les marques d'avant passent dans ``resto_alerte`` et en reviennent ; la descente se rejoue |
| une marque par cause | la contrainte ``NULLS NOT DISTINCT`` refuse un double sans appel |
"""

from __future__ import annotations

import uuid

from api.db.bases_clients import connexion as schema
from api.tests.mark import test_base_client as _base
from api.tests.mark.partie_1.aides_briques import descendre_jusqu_a

base_essai = _base.base_essai
base_prete = _base.base_prete

NEUVES = ("accord_donne_le", "dernier_essai_le", "annulation_demandee_le", "annulee_par_le_client_le", "cause_annulation")
ANCIENNES = ("filet_alerte_le", "annulation_alertee_le", "alerte_nouvelle_le", "allergies_alertees_par")


async def _colonnes(c) -> set[str]:
    return {r["column_name"] for r in await c.fetch(
        "SELECT column_name FROM information_schema.columns WHERE table_schema = 'mark' AND table_name = 'resto_commande'")}


async def test_la_063_se_monte_se_descend_et_se_remonte_sans_perdre_une_marque(base_prete):
    c = await schema.connecter_proprietaire(base_prete)
    try:
        assert await c.fetchval("SELECT 1 FROM mark.schema_version WHERE version = 63") == 1
        assert set(NEUVES) <= await _colonnes(c) and not set(ANCIENNES) & await _colonnes(c)
        await c.execute("INSERT INTO mark.entreprise (raison_sociale) VALUES ('E')")
        site = await c.fetchval("INSERT INTO mark.site (entreprise_id, cle, nom) SELECT id, 'a', 'A' FROM mark.entreprise LIMIT 1 RETURNING id")
        retenue, partie = uuid.uuid4(), uuid.uuid4()
        await c.execute("INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, appel_id, accord_donne_le) "
                        "VALUES ($1, 'C1', $2, 'emporter', 1000, 'retenue', '1', now() - interval '1 hour')", retenue, site)
        await c.execute("INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, dernier_essai_le) VALUES ($1, 'C2', $2, 'emporter', 1000, 'envoyee', now())", partie, site)
        await c.execute("INSERT INTO mark.resto_alerte (site_id, numero, raison) VALUES ($1, $2, 'filet'), ($1, $3, 'restee_nouvelle')", site, retenue, partie)
        await c.execute("INSERT INTO mark.resto_alerte (site_id, numero, raison, appel_id) VALUES ($1, $2, 'allergie_non_transmise', 'appel-9')", site, partie)

        for _ in range(2):  # la descente se rejoue
            await descendre_jusqu_a(c, 63)
        assert await c.fetchval("SELECT 1 FROM mark.schema_version WHERE version = 63") is None
        assert set(ANCIENNES) <= await _colonnes(c) and not set(NEUVES) & await _colonnes(c)
        assert await c.fetchval("SELECT to_regclass('mark.resto_alerte')") is None
        assert await c.fetchval("SELECT filet_alerte_le IS NOT NULL FROM mark.resto_commande WHERE numero = $1", retenue)
        ligne = await c.fetchrow("SELECT alerte_nouvelle_le, allergies_alertees_par FROM mark.resto_commande WHERE numero = $1", partie)
        assert ligne["alerte_nouvelle_le"] is not None and ligne["allergies_alertees_par"] == ["appel-9"], dict(ligne)

        # (CMD-3, ajout de Pierre 02/12) avant la 063 : la neuve d'un appel qui a demandé l'annulation de la commande qu'elle remplace porte « accord retiré » ;
        # une autre retenue le porte pour une allergie (aucune demande d'annulation de son appel)
        racine, neuve, allergie = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        await c.execute("INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, annulation_demandee_par) "
                        "VALUES ($1, 'R1', $2, 'emporter', 1000, 'envoyee', 'appel-7')", racine, site)
        await c.execute("INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, appel_id, remplace, accord_retire_le) "
                        "VALUES ($1, 'N1', $2, 'emporter', 1000, 'retenue', 'appel-7', $3, now()), ($4, 'A1', $2, 'emporter', 1000, 'retenue', 'appel-8', NULL, now())",
                        neuve, site, racine, allergie)
        assert 63 in await schema.appliquer_migrations(c)
        marques = {str(r["numero"]): (r["accord_retire_le"] is not None, r["annulee_par_le_client_le"] is not None) for r in await c.fetch(
            "SELECT numero, accord_retire_le, annulee_par_le_client_le FROM mark.resto_commande WHERE numero = ANY($1::uuid[])", [neuve, allergie])}
        assert marques == {str(neuve): (False, True), str(allergie): (True, False)}, marques
        assert set(NEUVES) <= await _colonnes(c) and not set(ANCIENNES) & await _colonnes(c)
        raisons = {(str(r["numero"]), r["raison"], r["appel_id"]) for r in await c.fetch("SELECT numero, raison, appel_id FROM mark.resto_alerte")}
        # Règle 2, décision du coordinateur du 03/12 (A-1, 068 remontée avec la 063) : une marque sans appel prend l'appel de sa commande (la retenue est de l'appel « 1 ») ;
        # la commande sans appel (``partie``) garde sa marque sans appel
        assert (str(retenue), "filet", "1") in raisons and (str(partie), "restee_nouvelle", None) in raisons and (str(partie), "allergie_non_transmise", "appel-9") in raisons, raisons
        assert await c.fetchval("SELECT accord_donne_le IS NOT NULL FROM mark.resto_commande WHERE numero = $1", retenue)  # l'âge revient de ``maj_le``
    finally:
        await c.close()


async def test_resto_alerte_refuse_un_double_sans_appel(base_prete):
    c = await schema.connecter_proprietaire(base_prete)
    try:
        await c.execute("INSERT INTO mark.entreprise (raison_sociale) VALUES ('E')")
        site = await c.fetchval("INSERT INTO mark.site (entreprise_id, cle, nom) SELECT id, 'a', 'A' FROM mark.entreprise LIMIT 1 RETURNING id")
        numero = uuid.uuid4()
        await c.execute("INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, dernier_essai_le) VALUES ($1, 'C1', $2, 'emporter', 1000, 'envoyee', now())", numero, site)
        pose = "INSERT INTO mark.resto_alerte (site_id, numero, raison) VALUES ($1, $2, 'prete_annulee') ON CONFLICT DO NOTHING RETURNING 1"
        assert await c.fetchval(pose, site, numero) == 1
        assert await c.fetchval(pose, site, numero) is None
        assert await c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE numero = $1", numero) == 1
    finally:
        await c.close()
