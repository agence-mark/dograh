"""[.mark] Clôture lot 4, final C : trois points de la revue `revue-archi-secu`.

| Test | Ce qu'il prouve |
|---|---|
| purge des alertes sans commande | une alerte sans commande (téléphone du client + détail) de plus de 30 jours est effacée par la purge ; celle de 29 jours reste ; celle d'un autre site, récente, reste |
| écritures par site | l'allergie et la note du courriel d'une alerte ne touchent jamais l'alerte d'un autre site portant le même id demandé |
| demande vide | à heure réglée, ``close_le`` n'est jamais avant ``creee_le`` |
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from api.db.bases_clients import horloge
from api.db.bases_clients import restauration_liaison as liaison
from api.db.bases_clients.restauration_purge import purger
from api.tests.mark.test_restauration_conservation import resto  # noqa: F401  (fixture)
from api.tests.mark.test_restauration_classeur_carte import JEUDI_MIDI


async def _alerte_sans_commande(resto, site, quand, tel, raison="filet"):
    with horloge.remplacer(resto.base, quand):
        return await liaison.ecrire_l_alerte_au_portail(resto.c, site, None, raison, appel_id=f"x-{tel}", telephone=tel, detail="detail perso")


async def test_la_purge_efface_les_alertes_sans_commande_de_plus_de_30_jours_site_par_site(resto):
    vieille = await _alerte_sans_commande(resto, resto.a, JEUDI_MIDI - timedelta(days=31), "+33600000001")
    recente = await _alerte_sans_commande(resto, resto.a, JEUDI_MIDI - timedelta(days=29), "+33600000002")
    autre_site = await _alerte_sans_commande(resto, resto.b, JEUDI_MIDI - timedelta(days=29), "+33600000003")
    assert None not in (vieille, recente, autre_site)
    await purger(resto.c, JEUDI_MIDI - timedelta(days=30))
    restantes = {r["id"] for r in await resto.c.fetch("SELECT id FROM mark.resto_alerte")}
    assert restantes == {recente, autre_site}


async def test_les_ecritures_d_alerte_ne_touchent_pas_une_alerte_d_un_autre_site(resto):
    mienne = await _alerte_sans_commande(resto, resto.a, JEUDI_MIDI, "+33600000004")
    autre = await _alerte_sans_commande(resto, resto.b, JEUDI_MIDI, "+33600000005")
    await liaison.poser_l_allergie_de_l_alerte_au_portail(resto.c, resto.a, autre, "arachide")
    await liaison.noter_le_courriel_de_l_alerte(resto.c, resto.a, autre, True)
    assert await liaison.allergie_de_l_alerte_au_portail(resto.c, resto.a, autre) is None
    ligne = await resto.c.fetchrow("SELECT allergie, courriel FROM mark.resto_alerte WHERE id = $1", autre)
    assert ligne["allergie"] is None and ligne["courriel"] is None
    await liaison.poser_l_allergie_de_l_alerte_au_portail(resto.c, resto.a, mienne, "arachide")
    await liaison.noter_le_courriel_de_l_alerte(resto.c, resto.a, mienne, True)
    ligne = await resto.c.fetchrow("SELECT allergie, courriel FROM mark.resto_alerte WHERE id = $1", mienne)
    assert ligne["allergie"] == "arachide" and ligne["courriel"] == "parti"


async def test_la_demande_vide_n_est_jamais_close_avant_d_etre_creee(resto):
    from api.db.bases_clients import apres_appel

    debut = datetime.now(UTC).replace(microsecond=0) + timedelta(days=365)  # la source d'heure est réglée APRÈS l'heure réelle du serveur : son now() serait avant la création
    version = await resto.c.fetchval(
        "WITH ag AS (INSERT INTO mark.agent (dograh_workflow_id, nom) VALUES (1, 'x') RETURNING id) "
        "INSERT INTO mark.version_agent (agent_id, dograh_definition_id) SELECT id, 1 FROM ag RETURNING id")
    appel_id = await resto.c.fetchval(
        "INSERT INTO mark.appel (dograh_run_id, version_agent_id, site_id, canal, debut) VALUES (1, $1, $2, 'telephone', $3) RETURNING id", version, resto.a, debut)
    with horloge.remplacer(resto.base, debut + timedelta(minutes=5)):
        demande_id = await apres_appel.demande_vide_de_l_appel(resto.c, appel_id)
    ligne = await resto.c.fetchrow("SELECT creee_le, close_le FROM mark.demande WHERE id = $1", demande_id)
    assert ligne["close_le"] >= ligne["creee_le"]
