"""[.mark] Lot propreté P1 : faibles de l'audit 23 et Q-N27.

| Test | Ce qu'il prouve |
|---|---|
| ventes proposées à 90 jours | la purge de nuit efface les propositions de vente de plus de 90 jours (Q-N27), garde celles de moins de 90 jours, tous sites ; rejouée, rien de plus |
| jointure inutile | la purge n'a plus de jointure ``USING mark.site`` qui ne filtre rien (seule celle des compteurs, qui lit le fuseau, reste) et la docstring des alertes ne dit plus « site par site » |
| demande de rappel | la demande « rappel » créée après coup prend l'heure de la source d'heure, jamais le ``now()`` du serveur |
| action envoyée | ``noter_action`` pose ``envoyee_le`` à l'heure de la source d'heure |
| index de la purge | la migration 078 pose un index sur ``proposee_le`` seul (la purge filtre sur lui sans site) ; la descente le retire, la montée le remet |
"""

from __future__ import annotations

import inspect
from datetime import UTC, datetime, timedelta
from pathlib import Path

from api.db.bases_clients import apres_appel, horloge, restauration_purge
from api.db.bases_clients import connexion as schema
from api.db.bases_clients.restauration_purge import purger
from api.tests.mark.test_restauration_classeur_carte import JEUDI_MIDI
from api.tests.mark.test_restauration_conservation import resto  # noqa: F401  (fixture)


async def _vente(resto, site, quand, appel):
    await resto.c.execute(
        "INSERT INTO mark.resto_vente_proposee (site_id, appel_id, famille, geste, proposee, sous_total_avant, proposee_le) "
        "VALUES ($1, $2, 'completer', 'dessert', '[]'::jsonb, 1000, $3)", site, appel, quand)


async def test_la_purge_efface_les_ventes_proposees_de_plus_de_90_jours(resto):
    await _vente(resto, resto.a, JEUDI_MIDI - timedelta(days=91), "vieille-a")
    await _vente(resto, resto.b, JEUDI_MIDI - timedelta(days=91), "vieille-b")
    await _vente(resto, resto.a, JEUDI_MIDI - timedelta(days=89), "recente-a")
    await _vente(resto, resto.b, JEUDI_MIDI - timedelta(days=45), "recente-b")  # plus de 30 jours : le reste de la purge ne la touche pas
    with horloge.remplacer(resto.base, JEUDI_MIDI):
        bilan = await purger(resto.c, JEUDI_MIDI - timedelta(days=30))
        rejouee = await purger(resto.c, JEUDI_MIDI - timedelta(days=30))
    assert bilan["ventes_proposees"] == 2 and rejouee["ventes_proposees"] == 0
    restantes = {r["appel_id"] for r in await resto.c.fetch("SELECT appel_id FROM mark.resto_vente_proposee")}
    assert restantes == {"recente-a", "recente-b"}


def test_la_purge_n_a_pas_de_jointure_sur_le_site_qui_ne_filtre_rien():
    source = inspect.getsource(restauration_purge)
    assert source.count("USING mark.site") == 1  # les compteurs, qui lisent le fuseau du site
    assert "site par site" not in inspect.getdoc(restauration_purge._alertes_sans_commande)


async def test_la_demande_de_rappel_prend_l_heure_de_la_source_d_heure(resto):
    debut = datetime(2020, 1, 1, 12, tzinfo=UTC)  # loin de l'heure réelle du serveur : son now() se verrait tout de suite
    version = await resto.c.fetchval(
        "WITH ag AS (INSERT INTO mark.agent (dograh_workflow_id, nom) VALUES (1, 'x') RETURNING id) "
        "INSERT INTO mark.version_agent (agent_id, dograh_definition_id) SELECT id, 1 FROM ag RETURNING id")
    appel_id = await resto.c.fetchval(
        "INSERT INTO mark.appel (dograh_run_id, version_agent_id, site_id, canal, debut) VALUES (1, $1, $2, 'telephone', $3) RETURNING id", version, resto.a, debut)
    quand = debut + timedelta(minutes=5)
    with horloge.remplacer(resto.base, quand):
        demande_id = await apres_appel.demande_de_rappel_ecriture_perdue(resto.c, appel_id, "rappeler le client")
    assert await resto.c.fetchval("SELECT creee_le FROM mark.demande WHERE id = $1", demande_id) == quand


async def test_noter_action_prend_l_heure_de_la_source_d_heure(resto):
    quand = datetime(2020, 1, 1, 12, tzinfo=UTC)
    with horloge.remplacer(resto.base, quand):
        action = await apres_appel.noter_action(resto.c, appel_id=None, demande_id=None, canal="mail", destinataire="a@b.fr", statut="envoyee")
    assert await resto.c.fetchval("SELECT envoyee_le FROM mark.action WHERE id = $1", action) == quand


async def _index_sur_proposee_le(c):
    return await c.fetchval(
        "SELECT count(*) FROM pg_indexes WHERE schemaname = 'mark' AND tablename = 'resto_vente_proposee' "
        "AND indexdef LIKE '%USING btree (proposee_le)%'")


async def test_un_index_sur_proposee_le_sert_la_purge_des_ventes_proposees(resto):
    assert await _index_sur_proposee_le(resto.c) == 1
    descente = Path(schema.__file__).parent / "migrations" / "descentes" / "078-descente.sql"
    p = await schema.connecter_proprietaire(resto.base)  # le propriétaire seul descend et monte (l'index lui appartient)
    try:
        await p.execute(descente.read_text(encoding="utf-8"))
        assert await _index_sur_proposee_le(resto.c) == 0
        assert await p.fetchval("SELECT count(*) FROM mark.schema_version WHERE version = 78") == 0
        assert 78 in await schema.appliquer_migrations(p)
        assert await _index_sur_proposee_le(resto.c) == 1
    finally:
        await p.close()
