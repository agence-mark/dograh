"""[.mark] Clôture du moteur, lot 3, A-1 (reprise, moyen 3 de l'audit du 03/12 21 h 33) : un nouveau « oui » n'efface plus l'alerte du portail.

Décision du coordinateur (03/12 21 h 33, R-G tranchée, INV-23, P3) : la ligne de ``resto_alerte`` d'une alerte du filet ou « accord retiré » déjà partie reste au portail
(avec son « vu ») quand le client redonne son « oui » ; ce dont le filet a besoin pour relire la commande se pose à part, sans toucher la ligne du portail.

Exemple : Client « Oui. » (après une alerte « à saisir » du filet) → le portail garde l'alerte du filet ; la nouvelle version part normalement.
"""

from __future__ import annotations

from api.db.bases_clients.restauration_commun import maintenant
from api.tests.mark.partie_1.test_p1f_lot8_a1_allergie_apres_le_oui import _enregistree, _greffier_qui_note_l_allergie, _lignes
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.test_base_client import _serveur, base_essai, base_prete  # noqa: F401


async def _alertes_vues_au_portail(e, numero: str) -> None:
    """Décor : l'alerte du filet et l'alerte « accord retiré » de cette ligne sont parties (confirmées) à l'instant, après le premier « oui », et le portail les a vues."""
    m = await maintenant(e.monde.c)
    await e.monde.c.execute(
        "INSERT INTO mark.resto_alerte (site_id, numero, raison, appel_id, le, reprendre_le, courriel, vu_le) "
        "SELECT site_id, numero, r, appel_id, $2::timestamptz, NULL, 'parti', $2::timestamptz "
        "FROM mark.resto_commande, unnest(ARRAY['filet', 'accord_retire']) r WHERE numero = $1::uuid", numero, m)


async def _au_portail(e, numero: str) -> list[tuple[str, bool]]:
    return [(r["raison"], r["vu_le"] is not None) for r in await e.monde.c.fetch(
        "SELECT raison, vu_le FROM mark.resto_alerte WHERE numero = $1::uuid ORDER BY raison", numero)]


async def _le_filet_une_heure_plus_tard_appel_termine(e) -> None:
    """Le filet une heure plus tard (toute l'heure de la base avance d'une heure : la commande ET les alertes), l'appel noté terminé : tout ce qui est encore ``retenue`` part."""
    from api.services.restauration.appel_et_memoire.memoire_de_l_appel import EtatDeLAppel
    from api.services.restauration.caisse import rattrapage
    from api.services.restauration.caisse.prises.prise import poser_prise_de_test

    run = str(e.ctx.run_id)
    await e.monde.c.execute("UPDATE mark.resto_commande SET maj_le = maj_le - interval '60 minutes', accord_donne_le = accord_donne_le - interval '60 minutes' WHERE appel_id = $1", run)
    await e.monde.c.execute("UPDATE mark.resto_alerte SET le = le - interval '60 minutes', vu_le = vu_le - interval '60 minutes' WHERE appel_id = $1", run)
    await e.monde.c.execute("INSERT INTO mark.resto_liaison (site_id, prise) VALUES ($1, 'test') ON CONFLICT (site_id) DO NOTHING", e.monde.a)

    async def etats_des_appels(cles: list[str], organization_id: int) -> dict[str, EtatDeLAppel]:
        return {c: EtatDeLAppel(termine=True, au_clavier=False) for c in cles if c == run}

    poser_prise_de_test(e.source.prise)
    try:
        await rattrapage.rattrapage_des_envois(bases=[(7, e.monde.base)], etats_des_appels=etats_des_appels)
    finally:
        poser_prise_de_test(None)


async def test_un_nouveau_oui_garde_les_alertes_du_portail_et_leur_vu(essai_de):
    """Le client redonne son « oui » (réécriture de la même ligne) : les alertes du filet et « accord retiré » restent au portail, vues."""
    e, numero = await _enregistree(essai_de)
    _greffier_qui_note_l_allergie(e)
    await e.tour("ah, et mon fils est allergique aux noix", note_generale="allergique aux noix")
    await _alertes_vues_au_portail(e, numero)
    await AC.jusqu_a_l_enregistrement(e, prenom="Léa", telephone="0612345678")  # le nouveau « oui »
    assert str(e.p["enregistree"]["numero"]) == numero and await _lignes(e) == [(numero, "retenue")], await _lignes(e)
    assert await _au_portail(e, numero) == [("accord_retire", True), ("filet", True)]


async def test_apres_le_nouveau_oui_le_filet_relit_la_commande_et_l_envoie_une_fois(essai_de):
    """Ce dont le filet a besoin : après le nouveau « oui », l'appel plante : le filet relit la ligne (les alertes d'avant ce « oui » ne la retiennent plus), elle part une fois ;
    les alertes du portail sont toujours là."""
    e, numero = await _enregistree(essai_de)
    _greffier_qui_note_l_allergie(e)
    await e.tour("ah, et mon fils est allergique aux noix", note_generale="allergique aux noix")
    await _alertes_vues_au_portail(e, numero)
    await AC.jusqu_a_l_enregistrement(e, prenom="Léa", telephone="0612345678")
    await _le_filet_une_heure_plus_tard_appel_termine(e)
    assert [str(x["numero"]) for x in e.source.prise.recues] == [numero] and await _lignes(e) == [(numero, "acceptee")], (e.source.prise.recues, await _lignes(e))
    await _le_filet_une_heure_plus_tard_appel_termine(e)
    assert len(e.source.prise.recues) == 1
    assert await _au_portail(e, numero) == [("accord_retire", True), ("filet", True)]


async def test_temoin_sans_nouveau_oui_une_alerte_du_filet_retient_la_ligne(essai_de):
    """Témoin : sans nouveau « oui », l'alerte du filet posée après le dernier « oui » retient toujours la ligne (le filet ne la relit pas, rien ne part)."""
    e, numero = await _enregistree(essai_de)
    await _alertes_vues_au_portail(e, numero)
    await e.monde.c.execute("DELETE FROM mark.resto_alerte WHERE numero = $1::uuid AND raison = 'accord_retire'", numero)  # décor : seule l'alerte du filet
    await _le_filet_une_heure_plus_tard_appel_termine(e)
    assert e.source.prise.recues == [] and await _lignes(e) == [(numero, "retenue")], (e.source.prise.recues, await _lignes(e))


async def test_la_marque_du_oui_monte_avec_la_068_et_sa_descente_rend_le_comportement_d_avant(base_prete):  # noqa: F811
    """Bonnes pratiques du serveur : la colonne ``derniere_alerte_avant_le_oui`` (068) monte et descend ; descendue, les alertes qu'un « oui » avait mises de côté sont effacées
    comme le code d'avant l'aurait fait (il les effaçait au « oui ») ; une alerte d'après le « oui » reste ; remontée, la colonne revient ; la descente se rejoue."""
    from api.db.bases_clients import connexion as schema
    from api.tests.mark.test_cloture_descentes_migrations_clientes import _jouer

    c = await schema.connecter_proprietaire(base_prete)
    try:
        async def colonne() -> bool:
            return bool(await c.fetchval("SELECT 1 FROM information_schema.columns WHERE table_schema = 'mark' AND table_name = 'resto_commande' "
                                         "AND column_name = 'derniere_alerte_avant_le_oui'"))

        site = await c.fetchval("INSERT INTO mark.site (entreprise_id, cle, nom, fuseau) SELECT id, 's68b', 's68b', 'Europe/Paris' FROM mark.entreprise LIMIT 1 RETURNING id") \
            or await c.fetchval("WITH e AS (INSERT INTO mark.entreprise (raison_sociale) VALUES ('E') RETURNING id) "
                                "INSERT INTO mark.site (entreprise_id, cle, nom, fuseau) SELECT id, 's68b', 's68b', 'Europe/Paris' FROM e RETURNING id")
        numero = await c.fetchval("INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, appel_id, maj_le, accord_donne_le) "
                                  "VALUES (gen_random_uuid(), 'L1', $1, 'emporter', 0, 'retenue', 'appel-68b', now(), now()) RETURNING numero", site)
        avant = await c.fetchval("INSERT INTO mark.resto_alerte (site_id, numero, raison, appel_id, le) VALUES ($1, $2, 'filet', 'appel-68b', now()) RETURNING id", site, numero)
        await c.execute("UPDATE mark.resto_commande SET derniere_alerte_avant_le_oui = $2 WHERE numero = $1", numero, avant)  # le nouveau « oui »
        apres = await c.fetchval("INSERT INTO mark.resto_alerte (site_id, numero, raison, appel_id, le) VALUES ($1, $2, 'accord_retire', 'appel-68b', now()) RETURNING id",
                                 site, numero)
        assert await colonne()
        from api.tests.mark.partie_1.aides_briques import descendre_jusqu_a

        await descendre_jusqu_a(c, 69)  # décor (DS-2, 069) : les migrations au-dessus de la 068 descendent d'abord ; la 068 reste celle qu'on descend et remonte
        for _ in range(2):  # rejouable
            await _jouer(c, "068-descente.sql")
        assert not await colonne()
        assert [r["id"] for r in await c.fetch("SELECT id FROM mark.resto_alerte WHERE numero = $1", numero)] == [apres]
        await schema.appliquer_migrations(c)
        assert await colonne()
    finally:
        await c.close()
