"""[.mark] Correctifs D2 (02/12), point 37 de l'audit de Pierre : le SMS de la réservation était attendu DANS le tour de l'outil (``source_reservation.apres_le_geste``), donc un
envoi lent faisait tomber l'outil au délai (5 s) alors que la réservation était écrite ; et un envoi coupé au délai gardait sa clé à usage unique, jamais renvoyé.
Décision : l'envoi part dans une tâche à part, avec son propre délai (``DELAI_D_ENVOI_S``) et son repli dit (échec au journal, clé rendue, aucune relance : un SMS de courtoisie,
pas une promesse) ; le tour n'attend que les lectures de base. Le modèle n'a aucun fait de rappel ni d'envoi : il ne peut pas dire « on vous rappellera ».
Client « Je réserve pour 4 » (SMS lent) : l'outil répond tout de suite, le SMS part ensuite. Agent (modèle) : « C'est enregistré. » sans mention du SMS.

Lecteurs (``git grep envoyer_un_sms``) : ``envois.envoyer_et_dire_pourquoi`` (réservation en tâche, les autres inchangés), ``sms_restauration`` (la clé rendue à l'annulation).
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from loguru import logger

from api.db.bases_clients import connexion as schema
from api.db.bases_clients import restauration_ecran
from api.services.restauration.appel_et_memoire import flux
from api.services.restauration.appel_et_memoire.appel import Lieu
from api.services.restauration.envois_et_sms import envois
from api.services.restauration.envois_et_sms import sms_restauration as sms_resto
from api.services.restauration.envois_et_sms.sms_restauration import Envoi
from api.services.restauration.source_reservation import SourceReservation

from api.tests.mark import test_base_client as _base
from api.tests.mark.partie_1.test_p1f_lot8_retenue_migration import _site

base_prete = _base.base_prete
MOBILE = "+33612345678"
CTX = SimpleNamespace(organization_id=7)
CREEE = SimpleNamespace(faits={"numero": "00000000-0000-0000-0000-000000000001", "prenom": "Karim", "quand_dit": "demain 20 h", "personnes": 4, "debut": "2026-12-02T20:00", "statut": "confirmee"})


@pytest.fixture
def decor(monkeypatch):
    class Decor:
        parties: list = []
        cles: set = set()

    d = Decor()
    d.parties, d.cles = [], set()

    async def actif(*_):
        return {"texte": "Votre réservation {{prenom}} {{quand}}"}

    async def telephone(*_):
        return MOBILE

    async def emettre(*_a, **_k):
        return None

    monkeypatch.setattr(envois.liaison_db, "envoi_actif", actif)
    monkeypatch.setattr("api.services.restauration.source_reservation.telephone_de_la_reservation", telephone)
    monkeypatch.setattr(flux, "emettre", emettre)

    async def une_fois(cle):
        if cle in d.cles:
            return False
        d.cles.add(cle)
        return True

    async def oublier(cle):
        d.cles.discard(cle)

    monkeypatch.setattr(sms_resto, "une_seule_fois", une_fois)
    monkeypatch.setattr(sms_resto, "oublier_une_fois", oublier)

    async def identifiants(_):
        return ("sid", "jeton", "+33700000000")

    monkeypatch.setattr(sms_resto, "identifiants_d_envoi", identifiants)
    return d


async def test_un_envoi_plus_long_que_le_delai_de_l_outil_ne_retient_pas_le_tour_et_part(decor, monkeypatch):
    async def lent(*_a):
        await asyncio.sleep(0.4)
        decor.parties.append(_a[-1])

    monkeypatch.setattr(sms_resto.sms, "envoyer", lent)
    source = SourceReservation(None, Lieu("base", 1, 1))
    await asyncio.wait_for(source.apres_le_geste("reserver", CREEE, CTX), timeout=0.15)  # le délai de l'outil, réduit : le tour ne doit pas l'atteindre
    assert decor.parties == []  # l'envoi n'a pas encore fini
    await envois.attendre_les_envois()
    assert len(decor.parties) == 1, decor.parties  # le SMS est parti, hors du tour


async def test_un_envoi_annule_rend_sa_cle_pour_qu_un_autre_puisse_partir(decor, monkeypatch):
    async def bloque(*_a):
        await asyncio.sleep(30)

    monkeypatch.setattr(sms_resto.sms, "envoyer", bloque)
    tache = asyncio.ensure_future(sms_resto.envoyer_un_sms(7, MOBILE, "Bonjour", {}, "cle-annulee"))
    await asyncio.sleep(0.05)
    assert decor.cles  # la clé est posée pendant l'envoi
    tache.cancel()
    with pytest.raises(asyncio.CancelledError):
        await tache
    assert decor.cles == set()  # rendue : rien n'est parti, une reprise pourra renvoyer


async def test_temoin_un_envoi_rapide_part_une_seule_fois(decor, monkeypatch):
    async def vite(*_a):
        decor.parties.append(_a[-1])

    monkeypatch.setattr(sms_resto.sms, "envoyer", vite)
    source = SourceReservation(None, Lieu("base", 1, 1))
    await source.apres_le_geste("reserver", CREEE, CTX)
    await source.apres_le_geste("reserver", CREEE, CTX)  # la même réservation rejouée
    await envois.attendre_les_envois()
    assert len(decor.parties) == 1, decor.parties


def test_le_delai_de_l_envoi_en_tache_est_dit():
    assert hasattr(envois, "DELAI_D_ENVOI_S") and envois.DELAI_D_ENVOI_S > 5


async def _site_de_la_base(base):
    c = await schema.connecter_proprietaire(base)
    try:
        return await _site(c)
    finally:
        await c.close()


async def _echecs(base, site):
    c = await schema.connecter(base)
    try:
        return await restauration_ecran.envois_en_echec(c, site, 10)
    finally:
        await c.close()


async def test_un_envoi_coupe_a_son_delai_est_dit_rendu_non_relance_et_ecrit_au_journal_du_portail(decor, monkeypatch, base_prete):
    """I5 et P5 (audit D2) : le délai de l'envoi est réellement joué (réduit ici) : avertissement, clé rendue, aucune relance, ligne lisible par la lecture du portail."""
    site = await _site_de_la_base(base_prete)
    monkeypatch.setattr(envois, "DELAI_D_ENVOI_S", 0.1)
    appels = []

    async def bloque(*_a):
        appels.append(1)
        await asyncio.sleep(5)

    monkeypatch.setattr(sms_resto.sms, "envoyer", bloque)
    messages = []
    id_log = logger.add(lambda m: messages.append(str(m)), level="WARNING")
    try:
        await SourceReservation(None, Lieu(base_prete, site, 1)).apres_le_geste("reserver", CREEE, CTX)
        await envois.attendre_les_envois()
    finally:
        logger.remove(id_log)
    assert any("timeout" in m for m in messages), messages
    assert decor.cles == set() and appels == [1]  # clé rendue, un seul essai
    assert [(e["declencheur"], e["cause"]) for e in await _echecs(base_prete, site)] == [("reservation_enregistree", "delai")]


async def test_un_echec_du_fournisseur_est_ecrit_au_journal_du_portail(decor, monkeypatch, base_prete):
    site = await _site_de_la_base(base_prete)

    async def refuse(*_a):
        raise sms_resto.sms.EchecTwilio("refus", False)

    monkeypatch.setattr(sms_resto.sms, "envoyer", refuse)
    await SourceReservation(None, Lieu(base_prete, site, 1)).apres_le_geste("reserver", CREEE, CTX)
    await envois.attendre_les_envois()
    assert [(e["declencheur"], e["cause"]) for e in await _echecs(base_prete, site)] == [("reservation_enregistree", "fournisseur")]


async def test_temoin_un_envoi_reussi_n_ecrit_aucun_echec(decor, monkeypatch, base_prete):
    site = await _site_de_la_base(base_prete)

    async def vite(*_a):
        return None

    monkeypatch.setattr(sms_resto.sms, "envoyer", vite)
    await SourceReservation(None, Lieu(base_prete, site, 1)).apres_le_geste("reserver", CREEE, CTX)
    await envois.attendre_les_envois()
    assert await _echecs(base_prete, site) == []


async def test_a_l_arret_du_serveur_un_envoi_en_cours_est_attendu(decor, monkeypatch):
    """P5 : l'arrêt propre (``api.app``, les autres tâches d'arrêt) attend les envois en cours."""
    fini = []

    async def lent(*_a):
        await asyncio.sleep(0.2)
        fini.append(1)

    monkeypatch.setattr(sms_resto.sms, "envoyer", lent)
    await SourceReservation(None, Lieu("base", 1, 1)).apres_le_geste("reserver", CREEE, CTX)
    await envois.attendre_les_envois_a_l_arret()
    assert "attendre_les_envois_a_l_arret" in (Path(__file__).resolve().parents[3] / "app.py").read_text(encoding="utf-8")  # branché sur l'arrêt propre du serveur
    assert fini == [1]


async def test_le_journal_des_envois_est_sous_rls_le_portail_lit_sans_ecrire(base_prete):
    """062 : la table lue par le portail a sa sécurité par ligne, une politique de lecture pour le portail, et le portail n'a aucun droit d'écriture."""
    c = await schema.connecter_proprietaire(base_prete)
    try:
        assert await c.fetchval("SELECT relrowsecurity FROM pg_class WHERE oid = 'mark.resto_envoi_echec'::regclass") is True
        politiques = {r["policyname"] for r in await c.fetch("SELECT policyname FROM pg_policies WHERE schemaname = 'mark' AND tablename = 'resto_envoi_echec'")}
        assert politiques == {"resto_envoi_echec_autres", "resto_envoi_echec_portail"}
        portail = f"{base_prete}_portail"
        assert await c.fetchval("SELECT has_table_privilege($1, 'mark.resto_envoi_echec', 'SELECT')", portail) is True
        assert await c.fetchval("SELECT has_table_privilege($1, 'mark.resto_envoi_echec', 'INSERT')", portail) is False
    finally:
        await c.close()
