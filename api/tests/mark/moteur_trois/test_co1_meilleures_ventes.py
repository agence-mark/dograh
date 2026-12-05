"""[.mark] Lot 4, L4-2 (fiche « temps d'attente et conseil », lot C-1 « MV ») : la meilleure vente de chaque catégorie, calculée (D1, D3 d'Evan ; CO-6, CO-7).

Sur la vraie base, l'horloge passée en argument (piège 10). La meilleure vente se calcule, ne se stocke pas : une fonction des quantités
(``meilleures_ventes``, une requête filtrée par site) et une fonction pure des gagnants (``gagnants_par_categorie``).

| N° | Exigence | Test |
|---|---|---|
| C1 | migration 073 : montée, descente (rejouée deux fois), montée ; ``schema_version`` juste ; ``NOT NULL DEFAULT 4 CHECK (1..4)`` (Q-N7 : 52 avant le 04/12) | ``test_migration_073`` |
| C2 | par catégorie, la plus grosse quantité sur N semaines ; égalité : l'ordre de la carte ; 0 vente jamais gagnant | ``test_par_categorie`` |
| C3 | historique plus court que N semaines : ``{}`` | ``test_historique_trop_court`` |
| C3 bis | pile à N semaines : ``{}`` (« PLUS de N semaines », borne stricte ; décision du coordinateur, 04/12 12 h 42) | ``test_historique_pile_a_n_semaines`` |
| C3 ter | l'ancienneté survit à la purge de 30 jours (``resto_recap_jour``), cloisonnée par site, hors réservations ; réglage borné à 4 (Q-N7, 04/12) | ``test_anciennete_survit_a_la_purge``, ``test_anciennete_du_recapitulatif_cloisonnee``, ``test_reglage_borne_a_quatre_semaines`` |
| C4 | ni ``retenue``, ni annulée, ni refusée, ni échec, ni ligne offerte, ni commande remplacée (CO-6, piège 24) | ``test_ce_qui_ne_compte_pas`` |
| C4 bis | une commande remplacée par une neuve qui ne compte pas (échec, annulée, refusée, retenue) compte ; décision du coordinateur, 04/12 12 h 28 | ``test_remplacee_par_une_neuve_qui_ne_compte_pas`` |
| C5 | cloisonnement (INV-53, P17) : les ventes et l'historique d'un autre établissement ne comptent jamais | ``test_autre_etablissement`` |
| C6 | réglage ``meilleure_vente_semaines`` lu, défaut 4, jamais NULL (piège 8) ; lu une fois par appel (``stable``) | ``test_reglage`` |
"""

from __future__ import annotations

import importlib
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import asyncpg
import pytest

from api.db.bases_clients import connexion as schema
from api.db.bases_clients import horloge
from api.db.bases_clients.restauration_purge import purger
from api.db.bases_clients.instantane import Instantane
from api.db.bases_clients.restauration_reglage import PAR_DEFAUT_DU_MODULE, reglages_du_module
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401

PARIS = ZoneInfo("Europe/Paris")
MOMENT = datetime(2026, 11, 12, 12, 0, tzinfo=PARIS)  # un jeudi midi, passé en argument (jamais l'heure réelle)
DESCENTES = Path(schema.__file__).parent / "migrations" / "descentes"


def _rv():
    """Le module des ventes, importé dans chaque test : son absence rougit chaque exigence, pas le fichier entier."""
    return importlib.import_module("api.db.bases_clients.restauration_ventes")


@pytest.fixture
async def deux_sites(base_prete):
    """Deux établissements de la même base (a, b), chacun avec sa ligne de réglage aux défauts de la migration."""
    c = await schema.connecter(base_prete)
    try:
        await c.execute("INSERT INTO mark.entreprise (raison_sociale) VALUES ('Entreprise')")
        ids = {}
        for cle in ("a", "b"):
            ids[cle] = await c.fetchval("INSERT INTO mark.site (entreprise_id, cle, nom, fuseau) SELECT id, $1, $1, 'Europe/Paris' FROM mark.entreprise RETURNING id", cle)
            await c.execute("INSERT INTO mark.resto_reglage (site_id) VALUES ($1)", ids[cle])
        yield c, ids["a"], ids["b"]
    finally:
        await c.close()


async def poser(c, site: int, il_y_a: timedelta, lignes, *, statut: str = "terminee", remplace: str | None = None) -> str:
    """Une commande passée ``il_y_a`` avant ``MOMENT`` ; ``lignes`` : ``(code_caisse, quantite)`` ou ``(code_caisse, quantite, offerte)``."""
    numero = uuid.uuid4()
    await c.execute(
        "INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, cree_le, remplace, accord_donne_le, dernier_essai_le) "
        "VALUES ($1, 'C1', $2, 'emporter', 1000, $3::text, $4, $5::uuid, CASE WHEN $3::text = 'retenue' THEN now() END, "
        "CASE WHEN $3::text IN ('nouvelle', 'envoyee') THEN now() END)",  # décor : les horloges que le statut exige (063)
        numero, site, statut, MOMENT - il_y_a, remplace,
    )
    for rang, ligne in enumerate(lignes, 1):
        code, quantite, offerte = (*ligne, False) if len(ligne) == 2 else ligne
        await c.execute(
            "INSERT INTO mark.resto_commande_ligne (numero, site_id, rang, code_caisse, nom, prix_unitaire, quantite, offerte) VALUES ($1, $2, $3, $4, $4, 800, $5, $6)",
            numero, site, rang, code, quantite, offerte,
        )
    return str(numero)


ANCIENNE = timedelta(weeks=6)  # la première commande : l'historique dépasse les 4 semaines du défaut


# ---------------------------------------------------------------------------------------------------------------- C1


async def test_migration_073(base_prete):
    c = await schema.connecter_proprietaire(base_prete)  # le propriétaire seul descend
    try:
        async def colonne():
            return await c.fetchrow(
                "SELECT is_nullable, column_default, data_type FROM information_schema.columns "
                "WHERE table_schema = 'mark' AND table_name = 'resto_reglage' AND column_name = 'meilleure_vente_semaines'"
            )

        async def versions():
            return [r["version"] for r in await c.fetch("SELECT version FROM mark.schema_version ORDER BY version")]

        col = await colonne()
        assert col is not None, "la 073 n'a pas posé meilleure_vente_semaines"
        assert (col["is_nullable"], col["column_default"], col["data_type"]) == ("NO", "4", "integer"), dict(col)
        assert 73 in await versions()
        site = await c.fetchval(
            "WITH e AS (INSERT INTO mark.entreprise (raison_sociale) VALUES ('E') RETURNING id) "
            "INSERT INTO mark.site (entreprise_id, cle, nom, fuseau) SELECT id, 'x', 'x', 'Europe/Paris' FROM e RETURNING id"
        )
        await c.execute("INSERT INTO mark.resto_reglage (site_id) VALUES ($1)", site)
        assert await c.fetchval("SELECT meilleure_vente_semaines FROM mark.resto_reglage WHERE site_id = $1", site) == 4
        for hors in (0, 5, 53, None):
            with pytest.raises((asyncpg.CheckViolationError, asyncpg.NotNullViolationError)):
                async with c.transaction():
                    await c.execute("UPDATE mark.resto_reglage SET meilleure_vente_semaines = $2 WHERE site_id = $1", site, hors)
        for bornes in (1, 4):  # Q-N7 (04/12) : borné à 4, le détail des commandes n'est gardé que 30 jours (règle 2 ; 5 refusé ci-dessus)
            await c.execute("UPDATE mark.resto_reglage SET meilleure_vente_semaines = $2 WHERE site_id = $1", site, bornes)

        sql = (DESCENTES / "073-descente.sql").read_text(encoding="utf-8")
        # décor (L4-3) : la 074 est posée au-dessus ; les migrations plus hautes descendent d'abord (comme ``descendre_jusqu_a``), la 073 redevient la tête
        tete = max(await versions())
        for v in range(tete, 73, -1):
            async with c.transaction():
                await c.execute((DESCENTES / f"{v:03d}-descente.sql").read_text(encoding="utf-8"))
        for _ in range(2):  # la descente se rejoue sans erreur
            async with c.transaction():
                await c.execute(sql)
            assert await colonne() is None
            assert 73 not in await versions()
        assert await schema.appliquer_migrations(c) == list(range(73, tete + 1))  # décor (L4-3) : la 073, puis les plus hautes
        assert await colonne() is not None and 73 in await versions()
        assert await c.fetchval("SELECT meilleure_vente_semaines FROM mark.resto_reglage WHERE site_id = $1", site) == 4  # la ligne d'avant reprend le défaut
    finally:
        await c.close()


# ---------------------------------------------------------------------------------------------------------------- C2


def _carte():
    """Une carte écrite à la main : deux catégories, un produit à deux déclinaisons."""
    def produit(ref, categorie, *codes):
        return {"id": ref, "nom": ref, "categorie_id": categorie, "declinaisons": [{"id": f"{ref}-{i}", "code_caisse": code} for i, code in enumerate(codes)]}

    return {"produits": [
        produit("P-MARGHE", "pizzas", "MARGHE-S", "MARGHE-L"),
        produit("P-REGINA", "pizzas", "REGINA"),
        produit("P-BUFALA", "pizzas", "BUFALA"),
        produit("P-TIRAMISU", "desserts", "TIRA"),
        produit("P-PANNA", "desserts", "PANNA"),
        produit("P-COCA", "boissons", "COCA"),
    ]}


async def test_par_categorie(deux_sites):
    RV = _rv()
    carte = _carte()
    # Les déclinaisons s'additionnent par produit : la margherita (3 + 3) passe devant la regina (5)
    assert RV.gagnants_par_categorie(carte, {"MARGHE-S": 3, "MARGHE-L": 3, "REGINA": 5, "BUFALA": 1, "TIRA": 2}) == {"P-MARGHE", "P-TIRAMISU"}
    # Égalité : l'ordre de la carte (la panna cotta vient après le tiramisu)
    assert RV.gagnants_par_categorie(carte, {"TIRA": 4, "PANNA": 4}) == {"P-TIRAMISU"}
    assert RV.gagnants_par_categorie(carte, {"REGINA": 2, "BUFALA": 2}) == {"P-REGINA"}
    # Une vente à 0, ou un code absent de la carte, n'est jamais gagnante ; aucune vente : aucun gagnant
    assert RV.gagnants_par_categorie(carte, {"COCA": 0, "INCONNU": 9}) == set()
    assert RV.gagnants_par_categorie(carte, {}) == set()

    # Sur la base : la quantité par code de caisse sur les N dernières semaines, rien de plus vieux
    c, a, _b = deux_sites
    await poser(c, a, ANCIENNE, [("REGINA", 9)])  # hors des 4 semaines : ouvre l'historique, ne compte pas
    await poser(c, a, timedelta(days=3), [("MARGHE-S", 2), ("REGINA", 1)])
    await poser(c, a, timedelta(days=10), [("MARGHE-S", 1), ("MARGHE-L", 3), ("TIRA", 2)])
    ventes = await RV.meilleures_ventes(c, a, MOMENT)
    assert ventes == {"MARGHE-S": 3, "MARGHE-L": 3, "REGINA": 1, "TIRA": 2}, ventes
    assert RV.gagnants_par_categorie(carte, ventes) == {"P-MARGHE", "P-TIRAMISU"}


# ---------------------------------------------------------------------------------------------------------------- C3


async def test_historique_trop_court(deux_sites):
    RV = _rv()
    c, a, _b = deux_sites
    assert await RV.meilleures_ventes(c, a, MOMENT) == {}  # aucune commande
    await poser(c, a, timedelta(weeks=3), [("VIEUX", 1)])  # ouvert il y a 3 semaines, N = 4 (exemple de CO-6)
    await poser(c, a, timedelta(days=10), [("REGINA", 4)])
    await poser(c, a, timedelta(days=1), [("MARGHE-S", 2)])
    assert await RV.meilleures_ventes(c, a, MOMENT) == {}
    # la même base, deux semaines plus tard (horloge passée en argument) : l'historique a 5 semaines, il suffit ; la première commande sort de la fenêtre
    assert await RV.meilleures_ventes(c, a, MOMENT + timedelta(weeks=2)) == {"REGINA": 4, "MARGHE-S": 2}


async def test_historique_pile_a_n_semaines(deux_sites):
    """Table CO-6 (« seulement si la première commande a PLUS de N semaines ») : pile à N semaines, pas encore de meilleure vente (borne stricte,
    décision du coordinateur, 04/12 12 h 42) ; une seconde de plus, elle existe."""
    RV = _rv()
    c, a, _b = deux_sites
    await poser(c, a, timedelta(weeks=4), [("REGINA", 4)])  # N = 4, le défaut : la première commande a exactement 4 semaines
    await poser(c, a, timedelta(days=1), [("MARGHE-S", 2)])
    assert await RV.meilleures_ventes(c, a, MOMENT) == {}
    assert await RV.meilleures_ventes(c, a, MOMENT + timedelta(seconds=1)) == {"MARGHE-S": 2}


async def test_anciennete_survit_a_la_purge(deux_sites, base_prete):
    """Décision du coordinateur (04/12, « purge à 30 jours », Q-N7) : la purge de nuit efface le détail des commandes de plus de 30 jours ; l'ancienneté
    du restaurant se lit aussi dans ``resto_recap_jour`` (une ligne par jour, par site et par mode, gardée par la purge). Première commande purgée mais
    récapitulatif ancien : la meilleure vente existe. Le cloisonnement par site et l'écart des réservations sont prouvés par
    ``test_anciennete_du_recapitulatif_cloisonnee`` (faible de L4-2, audit 3 : cette docstring les annonçait sans les vérifier)."""
    RV = _rv()
    c, a, _b = deux_sites
    await poser(c, a, timedelta(days=40), [("VIEUX", 1)])  # la vraie première commande de a, que la purge va effacer
    await poser(c, a, timedelta(days=10), [("REGINA", 2)])
    with horloge.remplacer(base_prete, MOMENT):
        await purger(c, MOMENT - timedelta(days=30))
    assert await c.fetchval("SELECT count(*) FROM mark.resto_commande WHERE site_id = $1", a) == 1, "décor : la purge a gardé la première commande"
    assert await c.fetchval("SELECT count(*) FROM mark.resto_recap_jour WHERE site_id = $1", a) == 1, "décor : la purge n'a pas écrit son récapitulatif"
    assert await RV.meilleures_ventes(c, a, MOMENT) == {"REGINA": 2}


async def test_anciennete_du_recapitulatif_cloisonnee(deux_sites):
    """INV-53 sur l'ancienneté : le récapitulatif d'un autre site, ou une ligne de réservations (pas une commande), n'ouvre pas la meilleure vente."""
    RV = _rv()
    c, a, b = deux_sites
    await poser(c, a, timedelta(days=10), [("REGINA", 2)])
    jour = (MOMENT - timedelta(days=40)).date()
    await c.execute("INSERT INTO mark.resto_recap_jour (site_id, jour, mode, nb_commandes) VALUES ($1, $2, 'emporter', 3)", b, jour)
    await c.execute("INSERT INTO mark.resto_recap_jour (site_id, jour, mode, nb_commandes) VALUES ($1, $2, 'reservation', 3)", a, jour)
    assert await RV.meilleures_ventes(c, a, MOMENT) == {}
    await c.execute("INSERT INTO mark.resto_recap_jour (site_id, jour, mode, nb_commandes) VALUES ($1, $2, 'livraison', 3)", a, jour)
    assert await RV.meilleures_ventes(c, a, MOMENT) == {"REGINA": 2}


async def test_reglage_borne_a_quatre_semaines(deux_sites):
    """Q-N7 (04/12) : le détail des commandes n'est gardé que 30 jours ; au-delà de 4 semaines la fenêtre serait vide. La base refuse 5."""
    c, a, _b = deux_sites
    with pytest.raises(asyncpg.CheckViolationError):
        await c.execute("UPDATE mark.resto_reglage SET meilleure_vente_semaines = 5 WHERE site_id = $1", a)
    await c.execute("UPDATE mark.resto_reglage SET meilleure_vente_semaines = 4 WHERE site_id = $1", a)


# ---------------------------------------------------------------------------------------------------------------- C4


async def test_ce_qui_ne_compte_pas(deux_sites):
    RV = _rv()
    c, a, _b = deux_sites
    await poser(c, a, ANCIENNE, [("VIEUX", 1)])
    await poser(c, a, timedelta(days=2), [("REGINA", 1), ("TIRA", 5, True)])  # la ligne offerte ne compte pas
    for statut in ("retenue", "annulee", "refusee", "echec"):
        await poser(c, a, timedelta(days=2), [("MARGHE-S", 7)], statut=statut)
    ancienne = await poser(c, a, timedelta(days=1), [("BUFALA", 3)], statut="acceptee")
    await poser(c, a, timedelta(hours=20), [("BUFALA", 2)], statut="acceptee", remplace=ancienne)  # le changement compte une fois, la neuve
    for statut in ("nouvelle", "envoyee", "recue", "en_preparation", "prete"):  # les statuts vivants comptent
        await poser(c, a, timedelta(days=1), [("PANNA", 1)], statut=statut)
    ventes = await RV.meilleures_ventes(c, a, MOMENT)
    assert ventes == {"REGINA": 1, "BUFALA": 2, "PANNA": 5}, ventes


async def test_remplacee_par_une_neuve_qui_ne_compte_pas(deux_sites):
    """Décision du coordinateur (04/12 12 h 28, P5 et but du piège 24) : l'ancienne n'est écartée que si la neuve compte elle-même (statut vivant, hors
    ``retenue``). Client « Finalement deux regina au lieu d'une. » / Agent « C'est noté. » ; la neuve échoue en caisse : l'ancienne est servie et comptée."""
    RV = _rv()
    c, a, _b = deux_sites
    await poser(c, a, ANCIENNE, [("VIEUX", 1)])
    for statut in ("echec", "annulee", "refusee", "retenue"):  # la neuve ne compte pas : l'ancienne (une regina) compte
        ancienne = await poser(c, a, timedelta(days=2), [("REGINA", 1)], statut="acceptee")
        await poser(c, a, timedelta(days=1), [("REGINA", 2)], statut=statut, remplace=ancienne)
    ancienne = await poser(c, a, timedelta(days=2), [("MARGHE-S", 1)], statut="acceptee")
    await poser(c, a, timedelta(days=1), [("MARGHE-S", 2)], statut="terminee", remplace=ancienne)  # la neuve vivante : elle seule compte
    ventes = await RV.meilleures_ventes(c, a, MOMENT)
    assert ventes == {"REGINA": 4, "MARGHE-S": 2}, ventes


# ---------------------------------------------------------------------------------------------------------------- C5


async def test_autre_etablissement(deux_sites):
    RV = _rv()
    c, a, b = deux_sites
    await poser(c, b, ANCIENNE, [("REGINA", 50)])  # b a un long historique ; a vient d'ouvrir
    await poser(c, b, timedelta(days=1), [("REGINA", 40)])
    await poser(c, a, timedelta(days=1), [("MARGHE-S", 1)])
    assert await RV.meilleures_ventes(c, a, MOMENT) == {}, "l'historique de b a ouvert la meilleure vente de a"
    await poser(c, a, ANCIENNE, [("TIRA", 1)])
    assert await RV.meilleures_ventes(c, a, MOMENT) == {"MARGHE-S": 1}
    assert await RV.meilleures_ventes(c, b, MOMENT) == {"REGINA": 40}


# ---------------------------------------------------------------------------------------------------------------- C6


async def test_reglage(deux_sites):
    RV = _rv()
    c, a, b = deux_sites
    assert PAR_DEFAUT_DU_MODULE["meilleure_vente_semaines"] == 4
    assert (await reglages_du_module(c, a))["meilleure_vente_semaines"] == 4  # la ligne aux défauts de la migration
    await c.execute("DELETE FROM mark.resto_reglage WHERE site_id = $1", b)
    assert (await reglages_du_module(c, b))["meilleure_vente_semaines"] == 4  # sans ligne : le défaut du module
    # N = 2 : une commande d'il y a 3 semaines ouvre l'historique mais sort de la fenêtre
    await c.execute("UPDATE mark.resto_reglage SET meilleure_vente_semaines = 2 WHERE site_id = $1", a)
    await poser(c, a, timedelta(weeks=3), [("REGINA", 4)])
    await poser(c, a, timedelta(days=4), [("MARGHE-S", 1)])
    assert await RV.meilleures_ventes(c, a, MOMENT) == {"MARGHE-S": 1}
    # N = 4 (le défaut) : la même base compte la regina, mais l'historique de 3 semaines est trop court
    await c.execute("UPDATE mark.resto_reglage SET meilleure_vente_semaines = 4 WHERE site_id = $1", a)
    assert await RV.meilleures_ventes(c, a, MOMENT) == {}
    # Lue une fois par appel : sous l'instantané d'un appel, une vente posée pendant l'appel ne change pas le résultat
    await c.execute("UPDATE mark.resto_reglage SET meilleure_vente_semaines = 2 WHERE site_id = $1", a)
    c.instantane = Instantane(a)
    try:
        premiere = await RV.meilleures_ventes(c, a, MOMENT)
        await poser(c, a, timedelta(hours=1), [("REGINA", 9)])
        assert await RV.meilleures_ventes(c, a, MOMENT) == premiere == {"MARGHE-S": 1}
    finally:
        c.instantane = None
    assert await RV.meilleures_ventes(c, a, MOMENT) == {"MARGHE-S": 1, "REGINA": 9}  # hors d'un appel : relue


# ---------------------------------------------------------------------------------------------------------------- faibles du lot 4 (L4-2, audit 1)


async def test_commande_creee_apres_le_moment(deux_sites):
    """Faible de L4-2 (audit 1) : une commande créée APRÈS ``moment`` (horloge passée en argument) ne compte pas ; la fenêtre finit à ``moment``."""
    RV = _rv()
    c, a, _b = deux_sites
    await poser(c, a, ANCIENNE, [("VIEUX", 1)])
    await poser(c, a, timedelta(days=1), [("REGINA", 1)])
    await poser(c, a, -timedelta(hours=1), [("MARGHE-S", 7)])  # une heure après ``moment``
    assert await RV.meilleures_ventes(c, a, MOMENT) == {"REGINA": 1}
    assert await RV.meilleures_ventes(c, a, MOMENT + timedelta(hours=2)) == {"REGINA": 1, "MARGHE-S": 7}


async def test_lue_une_fois_par_appel_et_par_moment(deux_sites):
    """Faible de L4-2 (audit 1) : la lecture stable de l'appel est gardée par moment ; un autre ``moment`` sous le même instantané n'est jamais servi
    avec le résultat d'un autre (la clé portait le seul établissement)."""
    RV = _rv()
    c, a, _b = deux_sites
    await poser(c, a, timedelta(weeks=3), [("VIEUX", 1)])  # l'historique a 3 semaines à ``moment``, 5 deux semaines plus tard
    await poser(c, a, timedelta(days=1), [("REGINA", 4)])
    c.instantane = Instantane(a)
    try:
        assert await RV.meilleures_ventes(c, a, MOMENT) == {}
        assert await RV.meilleures_ventes(c, a, MOMENT + timedelta(weeks=2)) == {"REGINA": 4}
        await poser(c, a, timedelta(hours=1), [("REGINA", 9)])
        assert await RV.meilleures_ventes(c, a, MOMENT) == {}  # même moment : la lecture gardée
    finally:
        c.instantane = None


def test_un_code_en_double_dans_un_produit_compte_une_fois():
    """Faible de L4-2 (audit 1) : un même ``code_caisse`` porté deux fois par les déclinaisons d'un produit ne double pas ses ventes ; la regina (5)
    passe devant la margherita (3 ventes du code « MARGHE », pas 6)."""
    carte = {"produits": [
        {"id": "P-MARGHE", "categorie_id": "pizzas", "declinaisons": [{"id": "m1", "code_caisse": "MARGHE"}, {"id": "m2", "code_caisse": "MARGHE"}]},
        {"id": "P-REGINA", "categorie_id": "pizzas", "declinaisons": [{"id": "r1", "code_caisse": "REGINA"}]},
    ]}
    assert _rv().gagnants_par_categorie(carte, {"MARGHE": 3, "REGINA": 5}) == {"P-REGINA"}


def test_un_code_partage_par_deux_produits_compte_pour_le_premier():
    """R-G (3) appliquée en attendant Pierre (coordinateur, 05/12 03 h) : un même ``code_caisse`` porté par deux produits compte pour le premier dans l'ordre de la
    carte (comme une égalité, D3), jamais pour les deux. Client « Qu'est-ce qui marche le mieux ? » / Agent « La regina. » : la même vente ne fait plus deux gagnants."""
    def produit(ref, categorie, *codes):
        return {"id": ref, "categorie_id": categorie, "declinaisons": [{"id": f"{ref}-{i}", "code_caisse": c} for i, c in enumerate(codes)]}

    # Deux catégories : le second produit n'a que le code partagé, il n'a aucune vente à lui
    carte = {"produits": [produit("P-REGINA", "pizzas", "X"), produit("P-MENU", "menus", "X")]}
    assert _rv().gagnants_par_categorie(carte, {"X": 5}) == {"P-REGINA"}
    # Même catégorie : la calzone n'a que ses 3 ventes à elle (pas 3 + 5), la regina (5) gagne
    carte = {"produits": [produit("P-REGINA", "pizzas", "X"), produit("P-CALZONE", "pizzas", "X", "Y")]}
    assert _rv().gagnants_par_categorie(carte, {"X": 5, "Y": 3}) == {"P-REGINA"}
