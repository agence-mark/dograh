"""[.mark] Clôture du moteur, lot 3, A-1 (second audit, décision du coordinateur du 03/12 23 h 05, INV-23 + CMD-9) : une alerte par cause, par commande, par appel ET par accord.

Une alerte posée après le dernier « oui » s'écrit toujours, en NOUVELLE ligne au portail ; l'ancienne (d'avant ce « oui ») reste avec son « vu ».

Exemple : Client « Oui. » (après l'alerte du filet), puis l'appel reste bloqué plus de 3 h → le portail montre une seconde alerte filet.
"""

from __future__ import annotations

from api.db.bases_clients.restauration_commun import maintenant
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.test_p1f_correctifs_audit_final_f1_version_remplacee import _alertes_recues
from api.tests.mark.partie_1.test_p1f_lot8_a1_allergie_apres_le_oui import _enregistree, _lignes
from api.tests.mark.test_base_client import _serveur, base_essai, base_prete  # noqa: F401
import pytest
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")


def _greffier(e, allergie: str) -> None:
    async def rattraper(delai: float) -> bool:
        e.fiche_de_l_appel["allergie"] = allergie
        return True

    e.ctx.rattraper = rattraper


async def _alerte_partie_et_vue(e, numero: str, raison: str) -> None:
    """Décor : l'alerte ``raison`` de cette ligne est partie (confirmée) et le portail l'a vue."""
    m = await maintenant(e.monde.c)
    await e.monde.c.execute("INSERT INTO mark.resto_alerte (site_id, numero, raison, appel_id, le, courriel, vu_le) SELECT site_id, numero, $2, appel_id, $3, 'parti', $3 "
                            "FROM mark.resto_commande WHERE numero = $1::uuid", numero, raison, m)


async def _au_portail(e, numero: str, raison: str) -> list[bool]:
    """Les lignes ``raison`` de la commande, dans l'ordre : vue au portail ou non."""
    return [r["vu_le"] is not None for r in await e.monde.c.fetch(
        "SELECT vu_le FROM mark.resto_alerte WHERE numero = $1::uuid AND raison = $2 ORDER BY id", numero, raison)]


async def test_filet_puis_nouveau_oui_puis_l_appel_reste_bloque_une_seconde_alerte_filet(essai_de):
    """Le filet a alerté, le client redonne son « oui », l'appel reste bloqué bien au-delà de la limite : une seconde alerte filet part et s'écrit en nouvelle ligne."""
    e, numero = await _enregistree(essai_de)
    _greffier(e, "noix")
    await e.tour("ah, et mon fils est allergique aux noix", note_generale="allergique aux noix")
    await _alerte_partie_et_vue(e, numero, "filet")
    await AC.jusqu_a_l_enregistrement(e, prenom="Léa", telephone="0612345678")  # le nouveau « oui »
    assert await _lignes(e) == [(numero, "retenue")]

    from api.services.restauration.caisse import rattrapage
    from api.services.restauration.caisse.prises.prise import poser_prise_de_test

    run = str(e.ctx.run_id)
    await e.monde.c.execute("UPDATE mark.resto_commande SET maj_le = maj_le - interval '24 hours', accord_donne_le = accord_donne_le - interval '24 hours' WHERE appel_id = $1", run)
    await e.monde.c.execute("UPDATE mark.resto_alerte SET le = le - interval '24 hours', vu_le = vu_le - interval '24 hours' WHERE appel_id = $1", run)
    await e.monde.c.execute("INSERT INTO mark.resto_liaison (site_id, prise) VALUES ($1, 'test') ON CONFLICT (site_id) DO NOTHING", e.monde.a)
    alertes: list = []

    async def secours(_organisation, sujet, texte):
        alertes.append((sujet, texte))

    async def appel_inconnu(cles: list[str], organization_id: int) -> dict:
        return {}  # l'appel n'est pas noté fini : la ligne reste bloquée

    poser_prise_de_test(e.source.prise)
    try:
        for _ in range(2):  # rejoué : une seule seconde alerte
            await rattrapage.rattrapage_des_envois(bases=[(7, e.monde.base)], etats_des_appels=appel_inconnu, secours=secours)
    finally:
        poser_prise_de_test(None)
    assert len(alertes) == 1 and e.source.prise.recues == [], (alertes, e.source.prise.recues)
    assert await _au_portail(e, numero, "filet") == [True, False]  # l'ancienne garde son « vu », la nouvelle est à voir


async def test_accord_retire_puis_nouveau_oui_puis_nouvelle_allergie_une_seconde_alerte_accord_retire(essai_de, monkeypatch):
    """« Accord retiré » est déjà parti (la ligne est restée ``retenue``), le client redonne son « oui », puis dit une autre allergie et raccroche : la version bloquée est
    signalée (seconde alerte « accord retiré », nouvelle ligne), jamais annulée sans alerte."""
    vues = _alertes_recues(monkeypatch)
    e, numero = await _enregistree(essai_de)
    _greffier(e, "noix")
    await e.tour("ah, et mon fils est allergique aux noix", note_generale="allergique aux noix")
    await _alerte_partie_et_vue(e, numero, "accord_retire")
    await AC.jusqu_a_l_enregistrement(e, prenom="Léa", telephone="0612345678")  # le nouveau « oui »
    assert await _lignes(e) == [(numero, "retenue")]
    _greffier(e, "sésame")
    await e.tour("et au sésame aussi", note_generale="allergique aux noix et au sésame")
    await e.finir_l_appel()
    assert e.source.prise.recues == [] and await _lignes(e) == [(numero, "annulee")], (e.source.prise.recues, await _lignes(e))
    assert len([s for s, _ in vues if "accord" in s.lower()]) == 1, vues
    assert await _au_portail(e, numero, "accord_retire") == [True, False]


async def test_les_oracles_inv22_comptent_par_accord(essai_de, monkeypatch):
    """Vérification de remplacement (attendus d'INV-22 changés par la décision du 03/12 23 h 05) : les deux « accord retiré » de deux accords de la même ligne ne sont pas
    une faute ; deux du même accord restent impossibles (la base les refuse) ; une seconde ligne du même appel, dans son accord en cours, reste une faute INV-22b."""
    import asyncpg
    import pytest

    from api.tests.mark.partie_1.invariants_moteur import inv22a_une_alerte_par_cause_et_par_commande, inv22b_une_alerte_par_appel_pour_les_lignes_non_accordees

    _alertes_recues(monkeypatch)
    e, numero = await _enregistree(essai_de)
    _greffier(e, "noix")
    await e.tour("ah, et mon fils est allergique aux noix", note_generale="allergique aux noix")
    await _alerte_partie_et_vue(e, numero, "accord_retire")
    await AC.jusqu_a_l_enregistrement(e, prenom="Léa", telephone="0612345678")
    _greffier(e, "sésame")
    await e.tour("et au sésame aussi", note_generale="allergique aux noix et au sésame")
    await e.finir_l_appel()
    c = e.monde.c
    assert await inv22a_une_alerte_par_cause_et_par_commande(c) == [] and await inv22b_une_alerte_par_appel_pour_les_lignes_non_accordees(c) == []
    with pytest.raises(asyncpg.UniqueViolationError):  # deux alertes du même accord : la base les refuse toujours
        await c.execute("INSERT INTO mark.resto_alerte (site_id, numero, raison, appel_id, le, accord) SELECT site_id, numero, raison, appel_id, le, accord "
                        "FROM mark.resto_alerte WHERE numero = $1::uuid AND raison = 'accord_retire' ORDER BY id DESC LIMIT 1", numero)
    autre = await c.fetchval(  # décor : une autre ligne du même appel, alertée « accord retiré » dans son accord en cours
        "INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, appel_id, maj_le, accord_donne_le) "
        "SELECT gen_random_uuid(), 'B1', site_id, 'emporter', 0, 'retenue', appel_id, maj_le, accord_donne_le FROM mark.resto_commande WHERE numero = $1::uuid RETURNING numero",
        numero)
    await c.execute("INSERT INTO mark.resto_alerte (site_id, numero, raison, appel_id, le) SELECT site_id, numero, 'accord_retire', appel_id, now() FROM mark.resto_commande "
                    "WHERE numero = $1", autre)
    fautes = await inv22b_une_alerte_par_appel_pour_les_lignes_non_accordees(c)
    assert len(fautes) == 1 and "2 alertes" in fautes[0], fautes


async def test_l_accord_monte_avec_la_068_et_sa_descente_garde_une_alerte_par_cle_d_avant(base_prete):  # noqa: F811
    """Bonnes pratiques du serveur : ``resto_alerte.accord`` (068) monte (dans la clé « une par cause ») et descend ; descendue, de deux alertes de la même cause d'accords
    différents la plus récente reste (la clé d'avant n'en tient qu'une) ; remontée, la colonne revient ; la descente se rejoue."""
    from api.db.bases_clients import connexion as schema
    from api.tests.mark.test_cloture_descentes_migrations_clientes import _jouer

    c = await schema.connecter_proprietaire(base_prete)
    try:
        async def colonne() -> bool:
            return bool(await c.fetchval("SELECT 1 FROM information_schema.columns WHERE table_schema = 'mark' AND table_name = 'resto_alerte' AND column_name = 'accord'"))

        site = await c.fetchval("INSERT INTO mark.site (entreprise_id, cle, nom, fuseau) SELECT id, 's68c', 's68c', 'Europe/Paris' FROM mark.entreprise LIMIT 1 RETURNING id") \
            or await c.fetchval("WITH e AS (INSERT INTO mark.entreprise (raison_sociale) VALUES ('E') RETURNING id) "
                                "INSERT INTO mark.site (entreprise_id, cle, nom, fuseau) SELECT id, 's68c', 's68c', 'Europe/Paris' FROM e RETURNING id")
        numero = await c.fetchval("INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, appel_id, maj_le, accord_donne_le) "
                                  "VALUES (gen_random_uuid(), 'L1', $1, 'emporter', 0, 'retenue', 'appel-68c', now(), now()) RETURNING numero", site)
        for accord in (0, 7):  # la même cause, deux accords
            await c.execute("INSERT INTO mark.resto_alerte (site_id, numero, raison, appel_id, le, accord) VALUES ($1, $2, 'restee_nouvelle', 'appel-68c', now(), $3)",
                            site, numero, accord)
        plus_recente = await c.fetchval("SELECT max(id) FROM mark.resto_alerte WHERE numero = $1", numero)
        assert await colonne()
        from api.tests.mark.partie_1.aides_briques import descendre_jusqu_a

        await descendre_jusqu_a(c, 69)  # décor (DS-2, 069) : les migrations au-dessus de la 068 descendent d'abord ; la 068 reste celle qu'on descend et remonte
        for _ in range(2):  # rejouable
            await _jouer(c, "068-descente.sql")
        assert not await colonne()
        assert [r["id"] for r in await c.fetch("SELECT id FROM mark.resto_alerte WHERE numero = $1", numero)] == [plus_recente]
        await schema.appliquer_migrations(c)
        assert await colonne()
        assert "accord" in await c.fetchval("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'resto_alerte_une_par_cause'")
    finally:
        await c.close()
