"""Filet des tests du fork : aucune tâche de fond de nos modules ne survit à son test.

La boucle asyncio est partagée par toute la session (``asyncio_default_test_loop_scope=session``).
Une tâche laissée en vie par un test (une veille sur un faux moteur qui n'est jamais clos) tourne
donc pendant tous les tests suivants. Le 20/10/2026, une telle veille a tourné à vide sous un
``asyncio.sleep`` remplacé par un test de l'amont et porté le processus à plus de 100 Go.
"""

import sys
import warnings
from pathlib import Path

import pytest
from _pytest.compat import NOTSET

# ``scripts/mark`` est à la RACINE du dépôt ; lancés depuis ``api/``, les tests voyaient ``scripts`` sur ``api/scripts`` seul (modules introuvables : ``generer_openapi``,
# ``retirer_delai_modele_panne``). La racine est posée dans ``sys.path`` pour toute la suite.
_RACINE_DU_DEPOT = str(Path(__file__).resolve().parents[3])
if _RACINE_DU_DEPOT not in sys.path:
    sys.path.append(_RACINE_DU_DEPOT)

from api.services.analyse_run import silences  # noqa: E402
from api.services.etablissements import copie
from api.services.travail import retour

# Les registres de tâches de fond tenus au niveau du module par notre code.
_REGISTRES = (
    retour._VEILLES,
    silences._EN_COURS,
    copie._EN_ARRIERE_PLAN,
)


@pytest.fixture(autouse=True)
def _aucune_tache_de_fond_ne_survit():
    yield
    for registre in _REGISTRES:
        for tache in list(registre):
            if not tache.done():
                tache.cancel()

    # [.mark] builder partie 2, U5: the chat's background work (a dict of tasks, not a set).
    from api.services.builder import fil as builder_fil

    for tache in list(builder_fil._TACHES.values()):
        if not tache.done():
            tache.cancel()


def rendre_la_vraie_base_aux_modules_nes_pendant_un_test(avant: set[str], reel) -> list[str]:
    """Un module importé pour la première fois pendant qu'un test remplace ``api.db.db_client`` (``monkeypatch.setattr("api.db.db_client",
    faux)``) garde ce faux à vie : le monkeypatch ne défait que ce qu'il a posé, il rend au module ce qu'il y a trouvé, donc le faux.
    Cause de l'instable ``test_boucle_u8`` (07/12) : ``tests_rejouables.creation`` importé sous le faux de ``test_builder_tests_agent``, puis la
    route ``…/test`` lisait le run dans la base factice. On rend la vraie base à tout module né pendant le test."""
    rendus = []
    for nom in set(sys.modules) - avant:
        module = sys.modules.get(nom)
        if module is not None and nom.startswith("api.") and getattr(module, "db_client", reel) is not reel:
            module.db_client = reel
            rendus.append(nom)
    return sorted(rendus)


@pytest.fixture(autouse=True)
def _les_modules_nes_pendant_un_test_gardent_la_vraie_base():
    from api.db import db_client as reel

    avant = set(sys.modules)
    yield
    rendre_la_vraie_base_aux_modules_nes_pendant_un_test(avant, reel)


def boucle_fermee(enregistrement) -> bool:
    """Vrai si la connexion du pool est liée à une boucle fermée ; structure inconnue = vrai (on vide par prudence)."""
    try:
        return bool(enregistrement.dbapi_connection._connection._loop.is_closed())
    except AttributeError as erreur:
        warnings.warn(f"pool de la base : structure attendue introuvable ({erreur}) ; on le vide par prudence (``_connection._loop``, SQLAlchemy/asyncpg a changé ?)", stacklevel=2)
        return True


def fermer_la_connexion_du_pool(enregistrement) -> None:
    """Coupe tout de suite le transport ``asyncpg`` d'une connexion du pool, sans l'attendre : ``terminate()`` est synchrone (SQLAlchemy 2.0.43
    ``AsyncAdapt_asyncpg_connection.terminate``, hors greenlet = ``self._connection.terminate()``, asyncpg 0.30 ``Connection.terminate``).
    Sur une boucle fermée, ``transport.abort()`` ne peut plus planifier sa fin (``RuntimeError``) , d'où la prise fermée à la main, dans tous les cas."""
    connexion = enregistrement.dbapi_connection
    try:
        connexion.terminate()
    except Exception:  # noqa: BLE001 -- boucle morte : la fin du transport ne se planifie plus
        pass
    try:
        transport = connexion._connection._transport
        transport._sock.close()  # la prise elle-même (``TransportSocket`` n'a pas de ``close``) : le serveur voit la fin tout de suite
    except Exception as erreur:  # noqa: BLE001
        warnings.warn(f"pool de la base : prise introuvable ou déjà fermée ({type(erreur).__name__}: {erreur}) ; la connexion reste ouverte jusqu'au ramasse-miettes", stacklevel=2)


def ecarter_les_connexions_en_boucle_morte() -> None:
    """Vide le pool de la vraie base s'il garde une connexion née dans une boucle fermée (``TestClient``, ``asyncio.run``) : sans cela, ``pool_pre_ping``
    du test suivant lève ``Event loop is closed``. Chaque connexion du pool est FERMÉE (``fermer_la_connexion_du_pool``) avant que le pool soit oublié
    (``dispose(close=False)``, qui n'attend rien sur la boucle morte) : sinon elles restent ouvertes au serveur jusqu'au ramasse-miettes."""
    from api.db import db_client

    moteur = db_client.engine.sync_engine
    try:
        file = list(moteur.pool._pool._queue._queue)
    except AttributeError as erreur:
        warnings.warn(f"pool de la base : file des connexions introuvable ({erreur}, ``pool._pool._queue._queue``) ; le pool est vidé par prudence", stacklevel=2)
        file = None
    if file is None or any(boucle_fermee(r) for r in file):
        for enregistrement in file or []:
            fermer_la_connexion_du_pool(enregistrement)
        moteur.dispose(close=False)


@pytest.fixture
def journal_de_production():
    """Le filtre de production de loguru (``enrich_log_record``, R-EV6) posé pour le test, puis le réglage d'AVANT remis tel quel en sortie.
    Hors production il n'est jamais posé (``setup_logging`` s'arrête en test) : le remettre à la sortie le ferait fuir aux tests suivants
    (il vide ``record["exception"]``). Le patcher de loguru n'a pas de lecture publique : ``logger._core.patcher``, sinon avertissement et patcher neutre."""
    from loguru import logger

    from api.logging_config import enrich_log_record

    try:
        avant = logger._core.patcher
    except AttributeError as erreur:
        warnings.warn(f"loguru n'a plus de ``logger._core.patcher`` ({erreur}) : le réglage d'avant ne peut pas être rendu, patcher neutre remis en sortie", stacklevel=2)
        avant = NOTSET
    logger.configure(patcher=enrich_log_record)
    yield
    if avant is NOTSET:
        logger.configure(patcher=lambda r: None)
    else:
        logger._core.patcher = avant


@pytest.fixture(autouse=True)
def _aucune_connexion_en_boucle_morte_ne_survit():
    yield
    ecarter_les_connexions_en_boucle_morte()


_VALEURS_SIMPLES = (str, bytes, int, float, complex, bool, type(None))


def rendre_leur_original_aux_modules_nes_pendant_un_test(avant: set[str], remplacements: list[tuple[str, object, object]]) -> list[str]:
    """Même cause que ci-dessus, pour TOUT ce qu'un test remplace par ``monkeypatch.setattr`` (instable ``test_transfert_repondeur``, 07/12) :
    ``monkeypatch.setattr("api.services.equipe.appel.cles_de_lappel", faux)`` puis premier import (paresseux) de ``api.services.equipe.diriger``,
    qui fait ``from ...appel import cles_de_lappel`` : le module lie le faux et le garde pour tous les tests suivants (une personne de l'équipe
    refusée, ``transferts_humains`` jamais écrit). ``remplacements`` = triplets (nom remplacé, faux posé, original). Tout module ``api.`` né pendant
    le test et qui tient le faux SOUS LE NOM REMPLACÉ (ce que produit ``from x import nom``) retrouve l'original. Jamais : une valeur simple
    (texte, nombre, ``None``… : objets partagés, ``"cle_api"`` est posé dans chaque test), un module d'aide ``api.tests.``, un attribut d'un autre nom.
    Rend les ``module.nom`` rendus."""
    rendus = []
    for nom in sorted(set(sys.modules) - avant):
        module = sys.modules.get(nom)
        if module is None or not nom.startswith("api.") or nom.startswith("api.tests."):
            continue
        for attribut, faux, original in remplacements:
            if isinstance(faux, _VALEURS_SIMPLES):
                continue
            if vars(module).get(attribut, NOTSET) is faux:
                setattr(module, attribut, original)
                rendus.append(f"{nom}.{attribut}")
    return rendus


@pytest.fixture(autouse=True)
def _les_modules_nes_pendant_un_test_gardent_leurs_originaux(monkeypatch):
    """Démontée AVANT ``monkeypatch`` (elle en dépend) : les faux posés par le test sont encore là, on les reconnaît dans les modules nés pendant le test."""
    avant = set(sys.modules)
    yield
    remplacements = []
    if not hasattr(monkeypatch, "_setattr"):
        warnings.warn("monkeypatch n'a plus de ``_setattr`` : la garde des originaux rendus aux modules nés pendant un test est inopérante", stacklevel=2)
    for cible, nom, ancien in list(getattr(monkeypatch, "_setattr", [])):
        try:
            pose = getattr(cible, nom)
        except AttributeError:
            continue
        if ancien is not pose and ancien is not NOTSET:
            remplacements.append((nom, pose, ancien))
    if remplacements:
        rendre_leur_original_aux_modules_nes_pendant_un_test(avant, remplacements)


@pytest.fixture(autouse=True)
def _sources_des_cerveaux_sur_cle_api_par_defaut(monkeypatch):
    """U12 : en production tout est sur Claude Code au départ ; les tests des autres lots jouent leurs cerveaux sur clé (un faux cerveau,
    aucun appel). Les tests de la source par défaut (``test_sources_u12``) remettent la vraie valeur."""
    from api.services import sources_cerveaux

    monkeypatch.setattr(sources_cerveaux, "DEFAUT", "cle_api")


@pytest.fixture(scope="session", autouse=True)
def _modules_inscrits():
    """Lot 8a (75) : le métier (l'allergie) s'inscrit au démarrage de chaque processus, plus à l'import ; la séance de tests se démarre comme l'API."""
    from api.services.modules import crochets

    crochets.au_demarrage()


# [.mark] builder-agent-vocal : la fixture ``monde`` (base en mémoire) est offerte à tous les tests du builder.
from api.tests.mark.builder_commun import monde  # noqa: E402, F401

# [.mark] Clôture A3 : la base migrée une fois par séance, copiée par ``base_prete`` (fixture de séance, visible de tous les tests de .mark).
from api.tests.mark.test_base_client import base_modele  # noqa: E402, F401
