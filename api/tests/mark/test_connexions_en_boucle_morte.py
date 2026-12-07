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
