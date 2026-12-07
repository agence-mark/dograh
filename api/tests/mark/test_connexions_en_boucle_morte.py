"""[.mark] Une connexion ouverte dans une boucle privée (``TestClient``, ``asyncio.run``) ne reste pas au pool après son test (2e cas de la famille, audit de ``c79ac013b``).

Défaut : la connexion revient au pool avec sa boucle, la boucle est fermée, puis ``pool_pre_ping`` du test suivant l'utilise dans la boucle de séance :
``RuntimeError: Event loop is closed``. Garde : la fixture automatique de ``conftest.py`` appelle ``ecarter_les_connexions_en_boucle_morte`` après chaque test.
"""

from sqlalchemy import text

from api.db import db_client
from api.tests.mark.boucle_isolee import executer_sans_toucher_la_boucle_courante
from api.tests.mark.conftest import (
    boucle_fermee,
    ecarter_les_connexions_en_boucle_morte,
)


def _file_du_pool():
    return list(db_client.engine.sync_engine.pool._pool._queue._queue)


def _lecture_dans_une_boucle_privee():
    async def lire():
        async with db_client.async_session() as session:
            return (await session.execute(text("select 1"))).scalar()

    return executer_sans_toucher_la_boucle_courante(lire())


def test_la_fonction_ecarte_la_connexion_en_boucle_morte():
    db_client.engine.sync_engine.dispose(close=False)  # départ à vide : une connexion vivante de la boucle de séance serait réutilisée dans la boucle privée
    assert _lecture_dans_une_boucle_privee() == 1
    assert any(boucle_fermee(r) for r in _file_du_pool())  # le défaut existe bien
    ecarter_les_connexions_en_boucle_morte()
    assert not any(boucle_fermee(r) for r in _file_du_pool())


# Branchement de la fixture automatique : le premier test laisse une connexion en boucle morte au pool, le second (boucle de séance) doit lire sans erreur.
# Sans ``autouse`` : rouge (``Event loop is closed``).
def test_branchement_1_une_boucle_privee_laisse_une_connexion_morte():
    assert _lecture_dans_une_boucle_privee() == 1


async def test_branchement_2_la_lecture_en_boucle_de_seance_reussit():
    async with db_client.async_session() as session:
        assert (await session.execute(text("select 1"))).scalar() == 1


# Le nombre de connexions ouvertes au Postgres ne monte pas (mesure du 07/12 : la garde oubliait les connexions mortes sans les fermer, elles restaient ouvertes
# au serveur jusqu'au ramasse-miettes). Rouge sur l'ancienne garde (``dispose(close=False)`` seul) tant que le ramasse-miettes ne passe pas.
def _connexions_au_serveur() -> int:
    """Connexions de la base de test vues par le serveur, par une prise à part (hors pool, boucle privée)."""
    import asyncpg

    async def compter():
        c = await asyncpg.connect(str(db_client.engine.url.set(drivername="postgresql").render_as_string(hide_password=False)), timeout=5)
        try:
            return await c.fetchval("select count(*) from pg_stat_activity where datname = current_database() and pid <> pg_backend_pid()")
        finally:
            await c.close()

    return executer_sans_toucher_la_boucle_courante(compter())


def test_la_garde_ferme_les_connexions_mortes_au_lieu_de_les_laisser_ouvertes():
    import gc

    db_client.engine.sync_engine.dispose(close=False)
    gc.collect()
    avant = _connexions_au_serveur()
    gc.disable()  # sans ramasse-miettes : ce qui n'est pas fermé à la main reste ouvert au serveur
    try:
        for _ in range(6):
            assert _lecture_dans_une_boucle_privee() == 1
            ecarter_les_connexions_en_boucle_morte()
        apres = _connexions_au_serveur()
    finally:
        gc.enable()
    gc.collect()
    assert apres <= avant, f"{apres} connexions ouvertes au serveur après 6 boucles privées, {avant} au départ"


# --- Point 8 : une structure interne introuvable se DIT (avertissement), elle ne se replie pas en silence ---

def test_un_enregistrement_sans_boucle_avertit_au_lieu_de_se_replier_en_silence():
    import pytest as _pytest
    from types import SimpleNamespace

    from api.tests.mark.conftest import boucle_fermee

    faux = SimpleNamespace(dbapi_connection=SimpleNamespace(_connection=SimpleNamespace()))  # pas de ``_loop``
    with _pytest.warns(UserWarning, match="_loop"):
        assert boucle_fermee(faux) is True


def test_une_file_de_pool_introuvable_avertit(monkeypatch):
    import pytest as _pytest
    from types import SimpleNamespace

    from api.db import db_client
    from api.tests.mark import conftest

    faux_moteur = SimpleNamespace(pool=SimpleNamespace(), dispose=lambda close=False: None)  # pas de ``_pool``
    monkeypatch.setattr(db_client, "engine", SimpleNamespace(sync_engine=faux_moteur))
    with _pytest.warns(UserWarning, match="_pool"):
        conftest.ecarter_les_connexions_en_boucle_morte()
