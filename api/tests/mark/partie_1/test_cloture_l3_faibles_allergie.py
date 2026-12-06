"""[.mark] Clôture du moteur, lot 3, faibles « Allergie et fin d'appel » (``cloture/faibles-lot-3-lots.md`` § 1, lot 3 ; DS-2, DS-3, A-3).

| Test | Faible | Ce qu'il prouve |
|---|---|---|
| ``test_elements_nouveaux_et_deja_dit`` | F28 | la docstring de ``elements_nouveaux`` dit vrai : vide exactement quand ``deja_dit`` est vrai, sauf candidat vide ou « aucune » ; minuscules |
| ``test_sans_identifiant_mark_est_prevenu_une_fois`` | F35 | sans ``run_id``, la clé est tirée de la fiche (site, raison, heure de la demande) : .mark prévenu une fois, pas à chaque passage |
| ``test_sans_identifiant_l_allergie_d_une_prete_previent_mark_une_fois`` | F35 | même règle pour l'allergie d'une prête sans demande (la clé prend le numéro de la prête) |
| ``test_sans_identifiant_deux_demandes_deux_courriels`` | F35 | deux demandes différentes (heures différentes) : deux courriels, rien de tu |
| ``test_le_sujet_dit_sans_identifiant`` | F36 | organisation là, ``run_id`` absent : le sujet dit « sans identifiant », pas « sans organisation » |
| ``test_une_erreur_de_code_alerte_et_se_journalise_a_part`` | F37 | une erreur de code sur le chemin de l'allergie : la même alerte (restaurant et .mark, une fois), journal « erreur de code » |
| ``test_une_panne_de_base_reste_base_illisible`` | F37 | témoin : une panne de base garde son journal « base » |
| ``test_la_descente_069_compte_les_allergies_effacees`` | F42 | la descente 069 dit combien d'alertes perdent leur allergie ; aucune ligne perdue |
| ``test_la_montee_069_jouee_deux_fois`` | F43 | la 069 rejouée : même clé, une seule version, la donnée reste |
| ``test_la_descente_067_sur_une_base_avec_des_alertes`` | F30 | la descente 067 sur une base peuplée : seules les marques d'allergie en plus d'une même cause partent |
| ``test_une_marque_non_confirmee_puis_une_allergie_plus_large`` | F29 | témoin : rien de perdu ni de doublé quand une marque non confirmée précède une allergie plus large |
| ``test_une_marque_non_confirmee_ne_reste_pas_orpheline`` | F29 | corrigé au lot 5 (``envoi_a_la_fin._confirmer_les_marques_dites``) : la marque dite par l'alerte plus large est confirmée |
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import pytest
from loguru import logger

from api.db.bases_clients import connexion as schema
from api.db.bases_clients import restauration_liaison as liaison_db
from api.services.apres_appel import notification
from api.services.commande.note import deja_dit, elements_nouveaux
from api.services.restauration.caisse import demande_non_reglee as DNR
from api.tests.mark.partie_1.aides_briques import descendre_jusqu_a
from api.tests.mark.partie_1.test_cloture_l2_invariants import _enregistree, _secours_qui_note
from api.tests.mark.equipe_commun import sans_preparation_des_organisations  # noqa: F401
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401
from api.tests.mark.test_contacts_portail import seconde_base  # noqa: F401
from api.tests.mark.test_restauration_reservation import salle  # noqa: F401
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")

MIGRATIONS = Path(schema.__file__).parent / "migrations"


# ---------------------------------------------------------------- F28


def test_elements_nouveaux_et_deja_dit():
    """F28 : « vide exactement quand ``deja_dit`` est vrai » tient pour un candidat qui a un élément et n'est pas « aucune » ; vide ou « aucune » : vide, ``deja_dit`` faux."""
    for candidat, textes in [("noix", ("noix",)), ("Noix, sésame", ("noix",)), ("lait", ("lait de soja",)), ("noix et noix", ())]:
        assert (elements_nouveaux(candidat, *textes) == "") == deja_dit(candidat, *textes), (candidat, textes)
    for candidat in ("", "  ", None, "aucune", "pas d'allergie"):
        assert elements_nouveaux(candidat, "noix") == "" and not deja_dit(candidat, "noix"), candidat
    assert elements_nouveaux("Sésame Noir", "noix") == "sésame noir"  # minuscules, accents et mots gardés


# ---------------------------------------------------------------- F35, F36 (fin d'appel sans organisation ou sans identifiant)


def _decor(monkeypatch) -> list[tuple[Any, str, str]]:
    appels: list[tuple[Any, str, str]] = []
    prises: set[str] = set()

    async def notifier(organisation, sujet, _texte, *, portee: str = "tous"):
        appels.append((organisation, portee, sujet))
        return ["quelqu-un@essai.test"]

    async def une_fois(cle):
        if cle in prises:
            return False
        prises.add(cle)
        return True

    async def oublier(cle):
        prises.discard(cle)

    monkeypatch.setattr(notification, "notifier", notifier)
    monkeypatch.setattr(DNR, "une_seule_fois", une_fois)
    monkeypatch.setattr(DNR, "oublier_une_fois", oublier)
    return appels


def _demande(le: str = "2026-12-04T12:00:00+01:00") -> dict:
    return {DNR.contrat.CLE_DEMANDE_NON_REGLEE: {"raison": "introuvable", "telephone": "+33611111111", "etablissement_id": 1, "le": le}}


@pytest.mark.asyncio
@pytest.mark.parametrize("organisation", [None, 7])
async def test_sans_identifiant_mark_est_prevenu_une_fois(monkeypatch, organisation):
    """F35 : Client « Je n'ai pas retrouvé ma commande. » / l'appel finit sans identifiant / la fin rejouée : .mark prévenu UNE fois."""
    appels = _decor(monkeypatch)
    await DNR.alerter_la_demande_non_reglee(organisation, None, _demande())
    await DNR.alerter_la_demande_non_reglee(organisation, None, _demande())
    assert [(o, p) for o, p, _ in appels] == [(None, "mark")], appels


@pytest.mark.asyncio
async def test_sans_identifiant_l_allergie_d_une_prete_previent_mark_une_fois(monkeypatch):
    """F35 : Client « Mon fils est allergique aux noix. » (commande prête retrouvée) / l'appel finit sans identifiant, deux fois : .mark prévenu une fois."""
    appels = _decor(monkeypatch)
    fiche = {DNR.contrat.CLE_PRETE_RETROUVEE: {"numero": "n-1", "numero_court": "L12", "telephone": "+33611111111", "etablissement_id": 1}, "allergie": "noix"}
    await DNR.alerter_la_demande_non_reglee(7, None, fiche)
    await DNR.alerter_la_demande_non_reglee(7, None, fiche)
    assert [(o, p) for o, p, _ in appels] == [(None, "mark")], appels


@pytest.mark.asyncio
async def test_sans_identifiant_deux_demandes_deux_courriels(monkeypatch):
    """F35 : deux demandes notées à deux heures différentes (deux appels sans identifiant) : deux courriels à .mark, aucune tue par l'autre."""
    appels = _decor(monkeypatch)
    await DNR.alerter_la_demande_non_reglee(None, None, _demande("2026-12-04T12:00:00+01:00"))
    await DNR.alerter_la_demande_non_reglee(None, None, _demande("2026-12-04T12:07:00+01:00"))
    assert [(o, p) for o, p, _ in appels] == [(None, "mark"), (None, "mark")], appels


@pytest.mark.asyncio
async def test_le_sujet_dit_sans_identifiant(monkeypatch):
    """F36 : l'organisation est là, l'identifiant de l'appel manque : le sujet ne dit pas « sans organisation »."""
    appels = _decor(monkeypatch)
    await DNR.alerter_la_demande_non_reglee(7, None, _demande())
    assert len(appels) == 1, appels
    sujet = appels[0][2]
    assert "sans identifiant" in sujet and "sans organisation" not in sujet, sujet
    assert "without an id" in sujet and "without its organization" not in sujet, sujet


# ---------------------------------------------------------------- F37 (erreur de code sur le chemin de l'allergie)


class _Connexion:
    def transaction(self):
        class _T:
            async def __aenter__(self_):
                return None

            async def __aexit__(self_, *_):
                return False

        return _T()

    async def close(self) -> None:
        return None


def _journal() -> tuple[list[str], int]:
    lignes: list[str] = []
    return lignes, logger.add(lambda m: lignes.append(m.record["message"]), level="DEBUG")


def _decor_base_qui_repond(monkeypatch, marquer) -> list[tuple[Any, str, str]]:
    appels = _decor(monkeypatch)

    async def connexion(*_a, **_k):
        return _Connexion()

    async def sites(*_a, **_k):
        return [1]

    async def etat(*_a, **_k):
        return "prete"

    async def aucune(*_a, **_k):
        return []

    monkeypatch.setattr(DNR, "_se_connecter", connexion)
    monkeypatch.setattr(DNR.liaison_db, "ids_des_sites", sites)
    monkeypatch.setattr(DNR.liaison_db, "etat_de_la_commande", etat)
    monkeypatch.setattr(DNR.liaison_db, "allergies_deja_alertees", aucune)
    monkeypatch.setattr(DNR.liaison_db, "marquer_l_allergie_alertee", marquer)
    return appels


def _fiche_allergie() -> dict:
    return {DNR.contrat.CLE_PRETE_RETROUVEE: {"numero": "n-1", "numero_court": "L12", "telephone": "+33611111111", "etablissement_id": 1}, "allergie": "noix"}


@pytest.mark.asyncio
async def test_une_erreur_de_code_alerte_et_se_journalise_a_part(monkeypatch):
    """F37 : une erreur de NOTRE code (pas la base) sur le chemin de l'allergie : la même alerte part (restaurant, puis .mark par un envoi court, une fois : rien de perdu), mais le journal dit
    « erreur de code », jamais « base illisible »."""
    async def bogue(*_a, **_k):
        raise KeyError("champ")

    appels = _decor_base_qui_repond(monkeypatch, bogue)
    lignes, puits = _journal()
    try:
        await DNR.alerter_la_demande_non_reglee(7, "appel-1", _fiche_allergie())
        await DNR.alerter_la_demande_non_reglee(7, "appel-1", _fiche_allergie())
    finally:
        logger.remove(puits)
    assert [(o, p) for o, p, _ in appels] == [(7, "organisation"), (7, "mark")], appels  # P3 (lot propreté, note du 04/12 § 2a, Q-N1 ; décision d'Evan du 05/12) : le restaurant lit son courriel complet, .mark un envoi court à part
    assert "noix" not in appels[1][2] and "+33611111111" not in appels[1][2], appels  # .mark ne reçoit ni l'allergie ni le téléphone
    assert any("code error" in ligne for ligne in lignes), lignes
    assert not any("database failed" in ligne for ligne in lignes), lignes


@pytest.mark.asyncio
async def test_une_panne_de_base_reste_base_illisible(monkeypatch):
    """F37, témoin : une panne de base garde son journal « base illisible »."""
    async def tombe(*_a, **_k):
        raise OSError("la base est tombée")

    appels = _decor_base_qui_repond(monkeypatch, tombe)
    lignes, puits = _journal()
    try:
        await DNR.alerter_la_demande_non_reglee(7, "appel-1", _fiche_allergie())
    finally:
        logger.remove(puits)
    assert [(o, p) for o, p, _ in appels] == [(7, "organisation"), (7, "mark")], appels  # P3 (lot propreté, note du 04/12 § 2a, Q-N1 ; décision d'Evan du 05/12) : le restaurant lit son courriel complet, .mark un envoi court à part
    assert "noix" not in appels[1][2] and "+33611111111" not in appels[1][2], appels  # .mark ne reçoit ni l'allergie ni le téléphone
    assert any("database failed" in ligne for ligne in lignes) and not any("code error" in ligne for ligne in lignes), lignes


# ---------------------------------------------------------------- F42, F43, F30 (migrations 067 et 069)


async def _site_et_commande(c) -> tuple[int, uuid.UUID]:
    await c.execute("INSERT INTO mark.entreprise (raison_sociale) VALUES ('E')")
    site = await c.fetchval("INSERT INTO mark.site (entreprise_id, cle, nom) SELECT id, 'a', 'A' FROM mark.entreprise LIMIT 1 RETURNING id")
    numero = uuid.uuid4()
    await c.execute("INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, dernier_essai_le) VALUES ($1, 'C1', $2, 'emporter', 1000, 'envoyee', now())", numero, site)
    return site, numero


async def _alerte(c, site, numero, raison, appel, allergie, le="2026-12-04 12:00+01"):
    await c.execute("INSERT INTO mark.resto_alerte (site_id, numero, raison, appel_id, allergie, le) VALUES ($1, $2, $3, $4, $5, $6::timestamptz)",
                    site, numero, raison, appel, allergie, _heure(le))


def _heure(le: str):
    from datetime import datetime

    return datetime.fromisoformat(le.replace(" ", "T").replace("+01", "+01:00"))


async def _jouer(c, chemin: Path) -> None:
    async with c.transaction():
        await c.execute(chemin.read_text(encoding="utf-8"))


async def test_la_descente_069_compte_les_allergies_effacees(base_prete):
    """F42 : la descente 069 efface l'allergie des alertes d'une autre raison qu'``allergie_non_transmise`` : elle le dit (nombre de lignes), et aucune ligne ne part."""
    c = await schema.connecter_proprietaire(base_prete)
    avis: list[str] = []
    c.add_log_listener(lambda _c, message: avis.append(message.message))
    try:
        site, numero = await _site_et_commande(c)
        await _alerte(c, site, numero, "filet", "appel-1", "noix")
        await _alerte(c, site, numero, "accord_retire", "appel-1", "sésame")
        await _alerte(c, site, numero, "allergie_non_transmise", "appel-1", "noix")
        await descendre_jusqu_a(c, 69)
        assert await c.fetchval("SELECT count(*) FROM mark.resto_alerte") == 3
        assert await c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE allergie IS NOT NULL") == 1
        dits = [a for a in avis if "069" in a]
        assert len(dits) == 1 and " 2 " in f" {dits[0]} ", avis
    finally:
        await c.close()


async def test_la_montee_069_jouee_deux_fois(base_prete):
    """F43 : la 069 jouée deux fois (reprise après un arrêt) : la même clé, une seule version au registre, les alertes et leur allergie restent."""
    c = await schema.connecter_proprietaire(base_prete)
    try:
        site, numero = await _site_et_commande(c)
        await descendre_jusqu_a(c, 69)
        await _alerte(c, site, numero, "allergie_non_transmise", "appel-1", "noix")
        await _alerte(c, site, numero, "filet", "appel-1", None)
        fichier = next(MIGRATIONS.glob("069-*.sql"))
        await _jouer(c, fichier)
        cle = await c.fetchval("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'resto_alerte_une_par_cause'")
        await c.execute("UPDATE mark.resto_alerte SET allergie = 'sésame' WHERE raison = 'filet'")  # toute alerte porte l'allergie (DS-2)
        await _jouer(c, fichier)
        assert await c.fetchval("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'resto_alerte_une_par_cause'") == cle
        assert await c.fetchval("SELECT count(*) FROM mark.schema_version WHERE version = 69") == 1
        assert (await c.fetchval("SELECT generation_expression FROM information_schema.columns WHERE table_schema = 'mark' AND table_name = 'resto_alerte' "
                                 "AND column_name = 'allergie_empreinte'")).count("allergie_non_transmise") == 1
        lignes = {r["raison"]: (r["allergie"], r["allergie_empreinte"]) for r in await c.fetch("SELECT raison, allergie, allergie_empreinte FROM mark.resto_alerte")}
        assert lignes["filet"] == ("sésame", None) and lignes["allergie_non_transmise"][0] == "noix" and lignes["allergie_non_transmise"][1], lignes
        assert 70 in await schema.appliquer_migrations(c)
    finally:
        await c.close()


async def test_la_descente_067_sur_une_base_avec_des_alertes(base_prete):
    """F30 : la descente 067 sur une base peuplée : de deux marques d'allergie d'une même cause (commande, appel), la plus ancienne reste ; les marques d'un autre appel,
    d'une autre commande et d'une autre raison restent toutes ; la montée remet les colonnes sans perdre une ligne."""
    c = await schema.connecter_proprietaire(base_prete)
    try:
        site, numero = await _site_et_commande(c)
        autre = uuid.uuid4()
        await c.execute("INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, dernier_essai_le) VALUES ($1, 'C2', $2, 'emporter', 1000, 'envoyee', now())", autre, site)
        await _alerte(c, site, numero, "allergie_non_transmise", "appel-1", "sésame", "2026-12-04 12:05+01")
        await _alerte(c, site, numero, "allergie_non_transmise", "appel-1", "noix", "2026-12-04 12:00+01")
        await _alerte(c, site, numero, "allergie_non_transmise", "appel-2", "noix")
        await _alerte(c, site, autre, "allergie_non_transmise", "appel-1", "noix")
        await _alerte(c, site, numero, "filet", "appel-1", None)
        await descendre_jusqu_a(c, 67)
        restes = sorted((str(r["numero"]), r["raison"], r["appel_id"], r["le"]) for r in await c.fetch("SELECT numero, raison, appel_id, le FROM mark.resto_alerte"))
        attendu = sorted([
            (str(numero), "allergie_non_transmise", "appel-1", _heure("2026-12-04 12:00+01")),  # la plus ancienne des deux
            (str(numero), "allergie_non_transmise", "appel-2", _heure("2026-12-04 12:00+01")),
            (str(autre), "allergie_non_transmise", "appel-1", _heure("2026-12-04 12:00+01")),
            (str(numero), "filet", "appel-1", _heure("2026-12-04 12:00+01")),
        ])
        assert restes == attendu, restes
        assert 67 in await schema.appliquer_migrations(c)
        assert await c.fetchval("SELECT count(*) FROM mark.resto_alerte") == 4
    finally:
        await c.close()


# ---------------------------------------------------------------- F29 (marque d'allergie non confirmée)


async def _marque_non_confirmee_puis_plus_large(essai_de) -> tuple[Any, str, list[str]]:
    """Le processus s'est arrêté entre la marque « noix » et l'envoi (marque posée, jamais confirmée) ; la fin rejouée du même appel dit « noix, sésame »."""
    from api.services.restauration.caisse.envoi_a_la_fin import alerter_l_allergie_de_l_appel

    vus: list[str] = []
    e, numero = await _enregistree(essai_de)
    appel = str(e.ctx.run_id)
    assert await liaison_db.marquer_l_allergie_alertee(e.monde.c, e.monde.a, numero, appel, "noix") is True
    await alerter_l_allergie_de_l_appel(e.monde.c, None, appel, numero, "noix, sésame", _secours_qui_note(vus))
    await alerter_l_allergie_de_l_appel(e.monde.c, None, appel, numero, "noix", _secours_qui_note(vus))  # rejouée encore : rien de plus
    return e, numero, vus


async def test_une_marque_non_confirmee_puis_une_allergie_plus_large(essai_de):
    """F29, témoin : rien de perdu (« noix » est dite avec « sésame »), rien de doublé."""
    _, _, vus = await _marque_non_confirmee_puis_plus_large(essai_de)
    assert len(vus) == 1 and "noix" in vus[0] and "sésame" in vus[0], vus


async def test_une_marque_non_confirmee_ne_reste_pas_orpheline(essai_de):
    """F29 (R2 : une alerte non confirmée est reprise par un autre passage) : la marque « noix » jamais confirmée ne doit pas rester en attente pour toujours au portail une fois
    son allergie dite par une alerte plus large ; aucun passage ne la reprendra (``allergies_deja_alertees`` tient « noix » pour dite)."""
    e, numero, _ = await _marque_non_confirmee_puis_plus_large(essai_de)
    restes = await e.monde.c.fetch("SELECT allergie FROM mark.resto_alerte WHERE numero = $1::uuid AND raison = 'allergie_non_transmise' AND reprendre_le IS NOT NULL", numero)
    assert not restes, [r["allergie"] for r in restes]
