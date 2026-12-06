"""[.mark] Tranche 10B-c : la migration 058 et le cloisonnement du changement sur vraie base (garde 8, base).

| N° | Test | Ce qu'il prouve |
|---|---|---|
| garde 8 | ``test_cloisonnement_du_changement`` | deux établissements d'une base : un numéro de l'autre n'est jamais marqué, lu comme « demandé », réglé ni annulé (``site_id`` dans chaque requête) |
| base | ``test_migration_058_monte_et_descend`` | montée (deux colonnes de la commande, deux du réglage, leurs défauts), descente rejouée, remontée ; ``schema_version`` 58 puis absent ; rien de perdu |
"""

from __future__ import annotations

import uuid

from api.db.bases_clients import connexion as schema
from api.db.bases_clients import restauration_commande as RC
from api.db.bases_clients import restauration_liaison as liaison_db
from api.services.restauration.caisse import envoi_a_la_fin as FIN
from api.tests.mark.partie_1 import test_p1f_lot10b_b_retrouver as _retrouver
from api.tests.mark.partie_1.aides_briques import descendre_jusqu_a
from api.tests.mark.partie_1.test_p1f_lot10b_b_retrouver import poser

base_essai, base_prete, commerce, monde = _retrouver.base_essai, _retrouver.base_prete, _retrouver.commerce, _retrouver.monde  # les fixtures du monde de la tranche 10B-b, reprises telles quelles

APPEL = "appel-qui-annule"


async def test_cloisonnement_du_changement(monde):
    chez_b = await poser(monde, "L77", site=monde.b, statut="envoyee")
    assert await liaison_db.demander_l_annulation(monde.c, monde.a, chez_b, APPEL) is False  # le numéro d'un autre établissement : rien n'est marqué
    assert await monde.c.fetchval("SELECT annulation_demandee_par FROM mark.resto_commande WHERE numero = $1", uuid.UUID(chez_b)) is None

    await monde.c.execute("UPDATE mark.resto_commande SET annulation_demandee_par = $2, annulation_demandee_le = now() WHERE numero = $1", uuid.UUID(chez_b), APPEL)  # décor (clôture lot 1) : l'horloge que le statut exige (063)
    assert await liaison_db.annulations_demandees(monde.c, monde.a, [APPEL]) == []
    assert await liaison_db.annulations_demandees(monde.c, monde.b, [APPEL]) == [chez_b]
    await FIN.regler_les_annulations_demandees(monde.c, None, monde.base, monde.a, [APPEL])
    assert await monde.c.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1", uuid.UUID(chez_b)) == "envoyee"
    assert await RC.commande_complete(monde.c, monde.a, chez_b) is None


async def _colonnes(c) -> dict[str, tuple[str, str | None]]:
    rows = await c.fetch(
        "SELECT table_name || '.' || column_name AS nom, data_type, column_default FROM information_schema.columns "
        "WHERE table_schema = 'mark' AND ((table_name = 'resto_commande' AND column_name IN ('remplace', 'annulation_demandee_par')) "
        "OR (table_name = 'resto_reglage' AND column_name IN ('marque_modification', 'changer_d_un_appel_a_l_autre', 'aucun_article_change', 'mot_du_retrait')))")
    return {r["nom"]: (r["data_type"], r["column_default"]) for r in rows}


async def test_migration_058_monte_et_descend(base_prete):
    c = await schema.connecter_proprietaire(base_prete)
    try:
        assert await c.fetchval("SELECT 1 FROM mark.schema_version WHERE version = 58") == 1
        monte = await _colonnes(c)
        assert monte["resto_commande.remplace"][0] == "uuid" and monte["resto_commande.annulation_demandee_par"][0] == "text", monte
        assert "MODIFICATION COMMANDE EN COURS" in (monte["resto_reglage.marque_modification"][1] or ""), monte
        assert (monte["resto_reglage.changer_d_un_appel_a_l_autre"][1] or "").lower() == "true", monte
        assert "aucun article changé" in (monte["resto_reglage.aucun_article_change"][1] or "") and "sans" in (monte["resto_reglage.mot_du_retrait"][1] or ""), monte  # audit M4
        await c.execute("INSERT INTO mark.entreprise (raison_sociale) VALUES ('E')")
        site = await c.fetchval("INSERT INTO mark.site (entreprise_id, cle, nom) SELECT id, 'a', 'A' FROM mark.entreprise LIMIT 1 RETURNING id")
        numero = uuid.uuid4()
        await c.execute("INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, dernier_essai_le) VALUES ($1, 'C1', $2, 'emporter', 1500, 'envoyee', now())", numero, site)  # décor (clôture lot 1) : l'horloge que le statut exige (063)

        for _ in range(2):  # la descente se rejoue
            await descendre_jusqu_a(c, 58)
            assert await _colonnes(c) == {}
        assert await c.fetchval("SELECT 1 FROM mark.schema_version WHERE version = 58") is None
        assert await c.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1", numero) == "envoyee"  # rien de perdu

        assert 58 in await schema.appliquer_migrations(c)
        assert await _colonnes(c) == monte
        assert await c.fetchval("SELECT remplace FROM mark.resto_commande WHERE numero = $1", numero) is None
        assert await c.fetchval("SELECT count(*) FROM mark.schema_version WHERE version = 58") == 1
    finally:
        await c.close()
