"""[.mark] Lot 4, L4-3 (fiche « temps d'attente et conseil », lot TA-3) : le bouton côté serveur et le retrait des anciens ajouts (V-5 d'Evan, 02/12).

Le chiffre du bouton EST l'attente annoncée (D2) : ``PUT …/temps`` reçoit le chiffre (``minutes``, 5 à 240, pas de 5) et l'écrit dans
``resto_reglage_type.delai_annonce`` (un type) ou ``resto_zone.delai`` (une zone de livraison, ``zone_id``). Rien ne s'y ajoute plus : la durée ajoutée du
type et de la zone et les soirs toujours chargés sont retirés du code, de l'écran et de la base (migration 074, réversible).

Vraie authentification (clé d'API de l'organisation, session d'un compte de l'équipe), vraies bases de clients, horloge fixée (piège 10).

| Exigence | Ce qu'elle prouve | Test |
|---|---|---|
| T17 | ``PUT …/temps {emporter, 25}`` écrit ``delai_annonce = 25`` ; 3, 245, 27 → 422 ; caisse maître → 409 ; zone d'un autre établissement → 404 ; la zone écrit ``resto_zone.delai``, même caisse branchée (TA-4) | ``test_bouton``, ``test_bouton_d_une_zone`` |
| T18 | plus aucun ``minutes_ajoutees``, ``ajout_jusqu_a``, ``minutes_recurrentes``, ``resto_temps_recurrent``, ``ajout_de_la_zone`` dans ``api/`` hors migrations, descentes et tests, ni dans l'écran | ``test_ajouts_retires`` |
| T19 | la 074 monte, se descend (colonnes et table recréées vides, mêmes types, défauts, contraintes, déclencheurs et droits qu'à l'origine), remonte ; tête unique | ``test_migration_reversible`` |
| R-G 2 de L4-2 (P11, Q-N7) | ``meilleure_vente_semaines`` se lit et se règle à l'écran (1 à 4, défaut 4), hors bornes refusé (422, jamais 500), relu par ``meilleures_ventes`` | ``test_reglage_meilleure_vente_a_l_ecran`` |
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

from api.db.bases_clients import connexion as schema
from api.db.bases_clients import horloge
from api.tests.mark.equipe_commun import (  # noqa: F401
    client_http,
    creer_compte,
    entetes,
    sans_preparation_des_organisations,
)
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401
from api.tests.mark.test_contacts_portail import _cle, seconde_base  # noqa: F401
from api.tests.mark.test_restauration_flux import (
    _deux_organisations_avec_des_etablissements,
)

RACINE = "/api/v1/restauration/etablissements"
DESCENTES = Path(schema.__file__).parent / "migrations" / "descentes"
RACINE_DEPOT = Path(schema.__file__).resolve().parents[3]
MIDI = datetime(2026, 11, 12, 11, 0, tzinfo=UTC)  # un jeudi, midi à Paris : la minute pleine, l'annonce ne dépend pas des secondes
RETRAIT = 74  # la migration de retrait des ajouts (V-5)


def _url(etab: int) -> str:
    return f"{RACINE}/{etab}/temps"


def _type(corps: dict, nom: str) -> dict:
    return next(t for t in corps["types"] if t["type"] == nom)


async def _lire(base: str, requete: str, *args):
    c = await schema.connecter(base)
    try:
        return await c.fetchval(requete, *args)
    finally:
        await c.close()


async def _executer(base: str, requete: str, *args) -> None:
    c = await schema.connecter(base)
    try:
        await c.execute(requete, *args)
    finally:
        await c.close()


async def _zone(base: str, site: int, nom: str, delai: int | None = 30) -> int:
    c = await schema.connecter(base)
    try:
        return await c.fetchval(
            "INSERT INTO mark.resto_zone (site_id, nom, forme, communes, delai) VALUES ($1, $2, 'communes', '{60057}', $3) RETURNING id", site, nom, delai
        )
    finally:
        await c.close()


# --------------------------------------------------------------------------------------------------------------------------------- T17


async def test_bouton(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    """T17 (TA-13) : le bouton d'un type écrit LE CHIFFRE ; hors bornes ou hors pas : 422 sans rien écrire ; la caisse qui porte le temps : 409."""
    cas = await _deux_organisations_avec_des_etablissements(db_session, seconde_base)
    etab = cas.sites_a[0]
    delai = "SELECT delai_annonce FROM mark.resto_reglage_type WHERE site_id = $1 AND type = 'emporter'"
    with horloge.remplacer(cas.base_a, MIDI):
        async with client_http() as c:
            r = await c.put(_url(etab), json={"type": "emporter", "minutes": 25}, headers=_cle(cas.cle_a))
            assert r.status_code == 200, r.text
            assert _type(r.json(), "emporter")["delai_minutes"] == 25  # ce que l'agent annonce : le chiffre, rien d'autre (V-5)
            assert await _lire(cas.base_a, delai, etab) == 25
            r = await c.put(_url(etab), json={"type": "emporter", "minutes": 30}, headers=_cle(cas.cle_a))  # un clic sur + : le nouveau chiffre
            assert r.status_code == 200 and await _lire(cas.base_a, delai, etab) == 30
            for mauvais in (
                {"type": "emporter", "minutes": 3}, {"type": "emporter", "minutes": 245}, {"type": "emporter", "minutes": 27},
                {"type": "emporter", "minutes": 0}, {"type": "emporter", "minutes": True}, {"type": "emporter"},
                {"type": "reservation", "minutes": 25}, {"type": "livraison", "minutes": 25},  # la livraison : le chiffre est celui d'une zone
                {"type": "emporter", "minutes_ajoutees": 10}, {"type": "emporter", "minutes": 25, "jusqu_a": "fin_du_service"},  # V-5 : plus de durée ajoutée
            ):
                r = await c.put(_url(etab), json=mauvais, headers=_cle(cas.cle_a))
                assert r.status_code == 422, (mauvais, r.status_code, r.text)
            assert await _lire(cas.base_a, delai, etab) == 30  # rien d'écrit par un refus
            # La pause seule ne touche pas le chiffre (la pause du type ne change pas).
            r = await c.put(_url(etab), json={"type": "emporter", "pause": {"minutes": 30}}, headers=_cle(cas.cle_a))
            assert r.status_code == 200, r.text
            assert await _lire(cas.base_a, delai, etab) == 30
    # TA-4 : la caisse porte le temps de l'emporter : le bouton est en lecture seule (409), rien ne change.
    await _executer(cas.base_a, "INSERT INTO mark.resto_etat_caisse (site_id, mode, temps_preparation, source) VALUES ($1, 'normal', 25, 'caisse')", etab)
    async with client_http() as c:
        r = await c.put(_url(etab), json={"type": "emporter", "minutes": 40}, headers=_cle(cas.cle_a))
    assert r.status_code == 409, r.text
    assert await _lire(cas.base_a, delai, etab) == 30


async def test_bouton_d_une_zone(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    """T17 (TA-13, TA-4) : le bouton d'une zone écrit ``resto_zone.delai`` ; la zone d'un autre établissement est un 404 sans rien écrire ; une zone ne vient
    jamais de la caisse : la caisse branchée ne la bloque pas."""
    cas = await _deux_organisations_avec_des_etablissements(db_session, seconde_base)
    etab, autre = cas.sites_a
    nord = await _zone(cas.base_a, etab, "Nord")
    chez_l_autre = await _zone(cas.base_a, autre, "Sud")
    delai = "SELECT delai FROM mark.resto_zone WHERE id = $1"
    async with client_http() as c:
        r = await c.put(_url(etab), json={"type": "livraison", "zone_id": nord, "minutes": 40}, headers=_cle(cas.cle_a))
        assert r.status_code == 200, r.text
        assert [z["delai_zone"] for z in _type(r.json(), "livraison")["par_zone"] if z["zone_id"] == nord] == [40]
        assert await _lire(cas.base_a, delai, nord) == 40
        r = await c.put(_url(etab), json={"type": "livraison", "zone_id": chez_l_autre, "minutes": 40}, headers=_cle(cas.cle_a))
        assert r.status_code == 404, r.text
        assert await _lire(cas.base_a, delai, chez_l_autre) == 30
        for mauvais in (
            {"type": "livraison", "zone_id": nord, "minutes": 3}, {"type": "livraison", "zone_id": nord, "minutes": 245},
            {"type": "livraison", "zone_id": nord, "minutes": 42}, {"type": "livraison", "zone_id": nord},
            {"type": "emporter", "zone_id": nord, "minutes": 40}, {"type": "livraison", "zone_id": nord, "minutes": 40, "pause": None},
        ):
            r = await c.put(_url(etab), json=mauvais, headers=_cle(cas.cle_a))
            assert r.status_code == 422, (mauvais, r.status_code, r.text)
        assert await _lire(cas.base_a, delai, nord) == 40
    await _executer(cas.base_a, "INSERT INTO mark.resto_etat_caisse (site_id, mode, temps_preparation, source) VALUES ($1, 'deborde', 25, 'caisse')", etab)
    async with client_http() as c:
        r = await c.put(_url(etab), json={"type": "livraison", "zone_id": nord, "minutes": 45}, headers=_cle(cas.cle_a))
    assert r.status_code == 200, r.text
    assert await _lire(cas.base_a, delai, nord) == 45


# --------------------------------------------------------------------------------------------------------------------------------- T18


NOMS_RETIRES = (
    "minutes_ajoutees", "ajout_jusqu_a", "minutes_recurrentes", "resto_temps_recurrent", "ajout_de_la_zone", "ajout_actif", "ajouts_des_zones",
    "TempsRecurrent", "_ecrire_les_recurrents",
)


def _fichiers_a_lire():
    api = RACINE_DEPOT / "api"
    for chemin in api.rglob("*"):
        if not chemin.is_file() or chemin.suffix not in (".py", ".json", ".sql", ".md", ".yaml", ".yml") or "__pycache__" in chemin.parts:
            continue
        relatif = chemin.relative_to(api).as_posix()
        if relatif.startswith(("db/bases_clients/migrations/", "tests/", "alembic/")) and relatif != "tests/mark/contrat_portail_fork.json":
            continue
        yield chemin
    ecran = RACINE_DEPOT / "ui" / "src"
    yield from (ecran / "components" / "mark" / "restauration").glob("*.ts*")
    yield ecran / "client" / "types.gen.ts"


def test_ajouts_retires():
    """T18 (V-5) : aucun lecteur ni écrivain des anciens ajouts ne survit (un ajout oublié ajouterait des minutes en cachette, fiche § 1.7)."""
    restes = []
    for chemin in _fichiers_a_lire():
        texte = chemin.read_text(encoding="utf-8", errors="replace")
        for numero, ligne in enumerate(texte.splitlines(), 1):
            restes += [f"{chemin.relative_to(RACINE_DEPOT).as_posix()}:{numero}: {nom}" for nom in NOMS_RETIRES if nom in ligne]
    assert not restes, "\n".join(restes[:40])


# --------------------------------------------------------------------------------------------------------------------------------- T19


COLONNES = (("resto_reglage_type", "minutes_ajoutees"), ("resto_reglage_type", "ajout_jusqu_a"), ("resto_zone", "minutes_ajoutees"), ("resto_zone", "ajout_jusqu_a"))
TABLE = "resto_temps_recurrent"


async def _forme(c) -> dict:
    """Ce que la 074 retire, tel que la base le porte : colonnes (type, défaut, nullabilité), contraintes, et la table entière (colonnes, contraintes, index,
    déclencheurs, sécurité par ligne, politiques, droits). Les positions des colonnes ne comptent pas (une colonne recréée vient en dernier)."""
    colonnes = {}
    for table, colonne in (*COLONNES, *[(TABLE, None)]):
        lignes = await c.fetch(
            "SELECT column_name, data_type, column_default, is_nullable, is_identity FROM information_schema.columns "
            "WHERE table_schema = 'mark' AND table_name = $1 AND ($2::text IS NULL OR column_name = $2) ORDER BY column_name", table, colonne,
        )
        colonnes[f"{table}.{colonne or '*'}"] = [tuple(x) for x in lignes]
    contraintes = sorted(
        tuple(x) for x in await c.fetch(
            "SELECT t.relname, k.conname, pg_get_constraintdef(k.oid) FROM pg_constraint k JOIN pg_class t ON t.oid = k.conrelid "
            "JOIN pg_namespace n ON n.oid = t.relnamespace WHERE n.nspname = 'mark' AND (t.relname = $1 OR pg_get_constraintdef(k.oid) LIKE '%minutes_ajoutees%')", TABLE,
        )
    )
    return {
        "colonnes": colonnes,
        "contraintes": contraintes,
        "index": sorted(tuple(x) for x in await c.fetch("SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'mark' AND tablename = $1", TABLE)),
        "declencheurs": sorted(
            tuple(x) for x in await c.fetch(
                "SELECT g.tgname, p.proname, g.tgtype FROM pg_trigger g JOIN pg_class t ON t.oid = g.tgrelid JOIN pg_proc p ON p.oid = g.tgfoid "
                "WHERE t.relname = $1 AND NOT g.tgisinternal", TABLE,
            )
        ),
        "securite": await c.fetchval("SELECT relrowsecurity FROM pg_class t JOIN pg_namespace n ON n.oid = t.relnamespace WHERE n.nspname = 'mark' AND t.relname = $1", TABLE),
        "politiques": sorted(
            tuple(x) for x in await c.fetch("SELECT policyname, cmd, roles::text, qual, with_check FROM pg_policies WHERE schemaname = 'mark' AND tablename = $1", TABLE)
        ),
        "droits": sorted(
            tuple(x) for x in await c.fetch(
                "SELECT grantee, privilege_type FROM information_schema.role_table_grants WHERE table_schema = 'mark' AND table_name = $1", TABLE,
            )
        ),
    }


async def _versions(c) -> list[int]:
    return [r["version"] for r in await c.fetch("SELECT version FROM mark.schema_version ORDER BY version")]


async def _jouer(c, nom: str) -> None:
    async with c.transaction():
        await c.execute((DESCENTES / nom).read_text(encoding="utf-8"))


async def test_migration_reversible(base_prete):  # noqa: F811
    """T19 : la 074 est la tête unique ; elle retire les colonnes et la table ; sa descente les recrée VIDES, exactement comme les ont créées la 026, la 030 et
    la 045 (la forme d'origine est relue sur une base remontée jusqu'à la 073 seulement) ; elle se rejoue ; la montée retire de nouveau."""
    numeros = [m.version for m in schema.migrations()]
    assert numeros[-1] == RETRAIT and numeros.count(RETRAIT) == 1 and len(list(DESCENTES.parent.glob(f"{RETRAIT:03d}-*.sql"))) == 1, numeros[-3:]
    assert (DESCENTES / f"{RETRAIT:03d}-descente.sql").exists()
    c = await schema.connecter_proprietaire(base_prete)
    try:
        assert (await _versions(c))[-1] == RETRAIT
        retiree = await _forme(c)
        assert all(v == [] for v in retiree["colonnes"].values()), retiree["colonnes"]
        assert (retiree["index"], retiree["declencheurs"], retiree["securite"], retiree["politiques"], retiree["droits"]) == ([], [], None, [], [])

        # La forme d'origine : tout le module descendu, puis remonté de la 025 à la 073 seulement (les fichiers tels quels, comme ``appliquer_migrations``).
        for v in range(RETRAIT, 24, -1):
            await _jouer(c, f"{v:03d}-descente.sql")
        assert (await _versions(c))[-1] == 24
        for m in schema.migrations():
            if 25 <= m.version < RETRAIT:
                async with c.transaction():
                    await c.execute(m.sql.replace("\nBEGIN;\n", "\n").replace("\nCOMMIT;\n", "\n"))
        assert (await _versions(c))[-1] == RETRAIT - 1
        origine = await _forme(c)
        assert all(origine["colonnes"].values()) and origine["index"] and origine["declencheurs"] and origine["securite"] and origine["politiques"], origine

        # Montée, descente : la forme d'origine revient, vide ; la descente se rejoue ; la montée retire de nouveau.
        assert await schema.appliquer_migrations(c) == [RETRAIT]
        assert await _forme(c) == retiree
        await _jouer(c, f"{RETRAIT:03d}-descente.sql")
        assert (await _versions(c))[-1] == RETRAIT - 1
        assert await _forme(c) == origine
        assert await c.fetchval(f"SELECT count(*) FROM mark.{TABLE}") == 0
        await _jouer(c, f"{RETRAIT:03d}-descente.sql")
        assert await _forme(c) == origine
        assert await schema.appliquer_migrations(c) == [RETRAIT]
        assert await _forme(c) == retiree
    finally:
        await c.close()


# --------------------------------------------------------------------------------------------------------------------------------- réglage de la meilleure vente


async def test_reglage_meilleure_vente_a_l_ecran(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    """R-G 2 de L4-2 (coordinateur, 04/12 12 h 28 ; P11) et Q-N7 (Pierre, 04/12 13 h 04) : « Meilleure vente calculée sur [4] semaines » se lit et se règle à
    l'écran des réglages (1 à 4, défaut 4) ; hors bornes ou ``null`` : 422, jamais 500 ; la valeur écrite est celle que ``meilleures_ventes`` relit."""
    from api.db.bases_clients.restauration_ventes import meilleures_ventes
    from api.tests.mark.moteur_trois.test_co1_meilleures_ventes import MOMENT, poser

    cas = await _deux_organisations_avec_des_etablissements(db_session, seconde_base)
    _, jeton = await creer_compte(db_session, f"ta3-{uuid.uuid4().hex[:8]}@example.com", role="Administrateur", organisations=[cas.a])
    session = entetes(jeton)
    etab = cas.sites_a[0]
    url = f"{RACINE}/{etab}/reglages"
    async with client_http() as c:
        assert (await c.get(url, headers=session)).json()["reglage"]["meilleure_vente_semaines"] == 4  # le défaut, sans ligne de réglage
        for mauvais in (0, 5, 52, None, "deux"):
            r = await c.put(url, json={"reglage": {"meilleure_vente_semaines": mauvais}}, headers=session)
            assert r.status_code == 422, (mauvais, r.status_code, r.text)
        r = await c.put(url, json={"reglage": {"meilleure_vente_semaines": 2}}, headers=session)
        assert r.status_code == 200, r.text
        assert r.json()["reglage"]["meilleure_vente_semaines"] == 2
        assert (await c.get(url, headers=session)).json()["reglage"]["meilleure_vente_semaines"] == 2
    base = await schema.connecter(cas.base_a)
    try:
        await poser(base, etab, timedelta(weeks=6), [("VIEUX", 1)])  # l'historique dépasse les 4 semaines
        await poser(base, etab, timedelta(weeks=3), [("REGINA", 4)])  # hors des 2 semaines réglées à l'écran
        await poser(base, etab, timedelta(days=1), [("MARGHE-S", 2)])
        assert await meilleures_ventes(base, etab, MOMENT) == {"MARGHE-S": 2}
        await base.execute("UPDATE mark.resto_reglage SET meilleure_vente_semaines = 4 WHERE site_id = $1", etab)
        assert await meilleures_ventes(base, etab, MOMENT) == {"REGINA": 4, "MARGHE-S": 2}  # décor : le même calcul à 4 semaines compte la regina
    finally:
        await base.close()


# --------------------------------------------------------------------------------------------------------------------------------- reprise 1 (coordinateur, 04/12 13 h 55)


async def test_bouton_refuse_seulement_quand_la_caisse_porte_le_temps(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    """TA-4 (décision du coordinateur, 04/12 13 h 55) : le bouton de l'emporter n'est refusé QUE si l'état est lu dans la caisse ET que la caisse porte
    ``temps_preparation``. Une caisse sans temps de préparation ne bloque pas le bouton ; l'écran le sait par type (``chiffre_de_la_caisse``)."""
    cas = await _deux_organisations_avec_des_etablissements(db_session, seconde_base)
    etab = cas.sites_a[0]
    delai = "SELECT delai_annonce FROM mark.resto_reglage_type WHERE site_id = $1 AND type = 'emporter'"
    await _executer(cas.base_a, "INSERT INTO mark.resto_etat_caisse (site_id, mode, source) VALUES ($1, 'normal', 'caisse')", etab)
    async with client_http() as c:
        r = await c.put(_url(etab), json={"type": "emporter", "minutes": 30}, headers=_cle(cas.cle_a))
        assert r.status_code == 200, r.text
        assert _type(r.json(), "emporter")["chiffre_de_la_caisse"] is False
        assert await _lire(cas.base_a, delai, etab) == 30
    await _executer(cas.base_a, "UPDATE mark.resto_etat_caisse SET temps_preparation = 25 WHERE site_id = $1", etab)
    async with client_http() as c:
        r = await c.put(_url(etab), json={"type": "emporter", "minutes": 35}, headers=_cle(cas.cle_a))
        assert r.status_code == 409, r.text
        assert _type((await c.get(_url(etab), headers=_cle(cas.cle_a))).json(), "emporter")["chiffre_de_la_caisse"] is True
    assert await _lire(cas.base_a, delai, etab) == 30


async def test_bouton_accepte_quand_l_etat_est_tenu_ici(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    """TA-4 (décision du coordinateur, 04/12 13 h 55) : restaurant réglé « Ici » pour l'état (F4) : la caisse porte un temps, mais il n'est pas lu ;
    le bouton marche. Client « C'est long ? » / Agent « Environ trente-cinq minutes. »"""
    cas = await _deux_organisations_avec_des_etablissements(db_session, seconde_base)
    etab = cas.sites_a[0]
    await _executer(cas.base_a, "INSERT INTO mark.resto_etat_caisse (site_id, mode, temps_preparation, source) VALUES ($1, 'normal', 25, 'caisse')", etab)
    await _executer(cas.base_a, "INSERT INTO mark.resto_reglage (site_id, sources) VALUES ($1, '{\"etat\": \"ici\"}'::jsonb)", etab)
    async with client_http() as c:
        r = await c.put(_url(etab), json={"type": "emporter", "minutes": 35}, headers=_cle(cas.cle_a))
    assert r.status_code == 200, r.text
    emporter = _type(r.json(), "emporter")
    assert (emporter["delai_minutes"], emporter["chiffre_de_la_caisse"]) == (35, False)
    assert await _lire(cas.base_a, "SELECT delai_annonce FROM mark.resto_reglage_type WHERE site_id = $1 AND type = 'emporter'", etab) == 35


async def test_format_et_delais_memes_bornes_que_le_bouton(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    """Décision du coordinateur (04/12 13 h 55 ; P10, piège 38) : la section « Format et délais » de l'écran écrit ``delai_annonce`` avec les bornes du
    bouton (5 à 240, pas de 5) ou vide (NULL), jamais 0. Le restaurateur efface le délai : NULL, « le restaurant vous confirmera l'heure »."""
    cas = await _deux_organisations_avec_des_etablissements(db_session, seconde_base)
    _, jeton = await creer_compte(db_session, f"ta3r-{uuid.uuid4().hex[:8]}@example.com", role="Administrateur", organisations=[cas.a])
    session = entetes(jeton)
    etab = cas.sites_a[0]
    url = f"{RACINE}/{etab}/reglages"
    delai = "SELECT delai_annonce FROM mark.resto_reglage_type WHERE site_id = $1 AND type = 'emporter'"
    async with client_http() as c:
        assert (await c.put(url, json={"types": [{"type": "emporter", "delai_annonce": 25}]}, headers=session)).status_code == 200
        assert await _lire(cas.base_a, delai, etab) == 25
        for mauvais in (0, 3, 27, 245, 600):
            r = await c.put(url, json={"types": [{"type": "emporter", "delai_annonce": mauvais}]}, headers=session)
            assert r.status_code == 422, (mauvais, r.status_code, r.text)
        assert await _lire(cas.base_a, delai, etab) == 25
        assert (await c.put(url, json={"types": [{"type": "emporter", "delai_annonce": None}]}, headers=session)).status_code == 200
    assert await _lire(cas.base_a, delai, etab) is None


# --------------------------------------------------------------------------------------------------------------------------------- reprise 2 (coordinateur, 04/12 14 h 5x)


async def test_debordement_sans_temps_de_la_caisse_ne_s_ajoute_pas(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    """Moyen 1 (TA-4, V-5) : caisse lue, débordée de 10, SANS temps de préparation : le chiffre du bouton seul est annoncé, et l'écran part de lui. Bouton 30 :
    Agent « Environ trente minutes. » ; clic + → 35, l'agent dit trente-cinq."""
    cas = await _deux_organisations_avec_des_etablissements(db_session, seconde_base)
    etab = cas.sites_a[0]
    await _executer(cas.base_a, "INSERT INTO mark.resto_etat_caisse (site_id, mode, minutes_en_plus, source) VALUES ($1, 'deborde', 10, 'caisse')", etab)
    with horloge.remplacer(cas.base_a, MIDI):
        async with client_http() as c:
            r = await c.put(_url(etab), json={"type": "emporter", "minutes": 30}, headers=_cle(cas.cle_a))
            emporter = _type(r.json(), "emporter")
            assert (emporter["delai_minutes"], emporter["annonce"]["minutes"]) == (30, 30), emporter  # l'agent dit le chiffre du bouton, sans les 10
            assert emporter.get("chiffre") == 30, emporter  # l'écran part du chiffre du bouton, jamais d'un total
            r = await c.put(_url(etab), json={"type": "emporter", "minutes": emporter["chiffre"] + 5}, headers=_cle(cas.cle_a))
            emporter = _type(r.json(), "emporter")
    assert (emporter["chiffre"], emporter["delai_minutes"], emporter["annonce"]["minutes"]) == (35, 35, 35), emporter


async def test_sans_chiffre_rien_n_est_dit_zero(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    """Moyen 2 (TA-8, pièges 8 et 38) : ``delai_annonce`` NULL : l'état par type rend ``None`` (chiffre, délai, annonce), jamais 0 ni « dans zéro minute » ;
    une zone sans délai n'a pas d'annonce non plus."""
    cas = await _deux_organisations_avec_des_etablissements(db_session, seconde_base)
    etab = cas.sites_a[0]
    sans = await _zone(cas.base_a, etab, "Sans", None)
    async with client_http() as c:
        lue = (await c.get(_url(etab), headers=_cle(cas.cle_a))).json()
    for nom in ("emporter", "sur_place"):
        ligne = _type(lue, nom)
        assert (ligne["delai_minutes"], ligne["annonce"]) == (None, None), ligne  # jamais 0, jamais « dans zéro minute »
        assert "chiffre" in ligne and ligne["chiffre"] is None, ligne
    zone = next(z for z in _type(lue, "livraison")["par_zone"] if z["zone_id"] == sans)
    assert (zone["delai_zone"], zone["annonce"]) == (None, None), zone


# --------------------------------------------------------------------------------------------------------------------------------- reprise 3 (coordinateur, 04/12 16 h 1x)


async def _contrainte_du_delai(c) -> list[str]:
    return sorted(
        r["d"] for r in await c.fetch(
            "SELECT pg_get_constraintdef(k.oid) AS d FROM pg_constraint k JOIN pg_class t ON t.oid = k.conrelid JOIN pg_namespace n ON n.oid = t.relnamespace "
            "WHERE n.nspname = 'mark' AND t.relname = 'resto_reglage_type' AND k.contype = 'c' AND pg_get_constraintdef(k.oid) LIKE '%delai_annonce%'"
        )
    )


async def test_migration_074_un_zero_enregistre_devient_vide(base_prete):  # noqa: F811
    """Piège 38 et TA-8 (coordinateur, 04/12 16 h 1x) : un 0 déjà enregistré dans ``delai_annonce`` (la 026 accepte ``>= 0``) devient NULL à la montée de la 074,
    et la base refuse 0 ensuite ; la descente remet la contrainte d'origine (``>= 0``) et les NULL restent NULL. Un restaurant qui avait 0 entend « le
    restaurant vous confirmera l'heure », jamais « dans zéro minute »."""
    import asyncpg
    import pytest

    c = await schema.connecter_proprietaire(base_prete)
    try:
        await _jouer(c, f"{RETRAIT:03d}-descente.sql")
        origine = await _contrainte_du_delai(c)
        site = await c.fetchval(
            "WITH e AS (INSERT INTO mark.entreprise (raison_sociale) VALUES ('E') RETURNING id) "
            "INSERT INTO mark.site (entreprise_id, cle, nom, fuseau) SELECT id, 'z', 'z', 'Europe/Paris' FROM e RETURNING id"
        )
        await c.execute("INSERT INTO mark.resto_reglage_type (site_id, type, delai_annonce) VALUES ($1, 'emporter', 0), ($1, 'sur_place', 25)", site)
        assert await schema.appliquer_migrations(c) == [RETRAIT]
        lus = {r["type"]: r["delai_annonce"] for r in await c.fetch("SELECT type, delai_annonce FROM mark.resto_reglage_type WHERE site_id = $1", site)}
        assert lus == {"emporter": None, "sur_place": 25}, lus
        with pytest.raises(asyncpg.CheckViolationError):
            async with c.transaction():
                await c.execute("UPDATE mark.resto_reglage_type SET delai_annonce = 0 WHERE site_id = $1 AND type = 'sur_place'", site)
        await _jouer(c, f"{RETRAIT:03d}-descente.sql")
        assert await _contrainte_du_delai(c) == origine  # la contrainte d'origine revient
        assert await c.fetchval("SELECT delai_annonce FROM mark.resto_reglage_type WHERE site_id = $1 AND type = 'emporter'", site) is None  # le NULL reste NULL
        assert await schema.appliquer_migrations(c) == [RETRAIT]
    finally:
        await c.close()


# --------------------------------------------------------------------------------------------------------------------------------- reprise 4 (coordinateur, 04/12 16 h 4x)


async def test_la_route_des_reglages_n_ecrit_plus_le_chiffre(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    """V-5 (le bouton seul compte) et P10 (une donnée, un écrivain) : la route des réglages refuse ``delai_annonce`` (422, champ inconnu) et n'y touche
    pas ; le chiffre posé par le bouton reste. L'équipe clique + (35), enregistre le format : l'agent dit « environ trente-cinq minutes »."""
    cas = await _deux_organisations_avec_des_etablissements(db_session, seconde_base)
    _, jeton = await creer_compte(db_session, f"ta3r4-{uuid.uuid4().hex[:8]}@example.com", role="Administrateur", organisations=[cas.a])
    session = entetes(jeton)
    etab = cas.sites_a[0]
    delai = "SELECT delai_annonce FROM mark.resto_reglage_type WHERE site_id = $1 AND type = 'emporter'"
    async with client_http() as c:
        assert (await c.put(_url(etab), json={"type": "emporter", "minutes": 35}, headers=_cle(cas.cle_a))).status_code == 200
        for valeur in (30, None):
            r = await c.put(f"{RACINE}/{etab}/reglages", json={"types": [{"type": "emporter", "annonce": "duree", "delai_annonce": valeur}]}, headers=session)
            assert r.status_code == 422, (valeur, r.status_code, r.text)
        assert await _lire(cas.base_a, delai, etab) == 35
        r = await c.put(f"{RACINE}/{etab}/reglages", json={"types": [{"type": "emporter", "annonce": "heure_fixe"}]}, headers=session)  # le format, seul
        assert r.status_code == 200, r.text
    assert await _lire(cas.base_a, delai, etab) == 35
