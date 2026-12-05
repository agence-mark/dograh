"""[.mark] Clôture lot 3, CMD-14 et CMD-15 (tables ``01-commande.md`` E17 et E11, ``03-envoi-et-alertes.md`` § E, ``99-a-valider.md``) : ce que le portail fait d'une commande,
par la vraie route (clé d'API de l'organisation, vraie base du client, SMS du fournisseur enregistrés).

- CMD-14 : le restaurant annule une commande au portail : le client reçoit le SMS « annulée » si le SMS de confirmation est allumé (P14, éteint par défaut), UNE fois
  (même clé ``{numero}:annulee`` que l'annulation par la caisse ou par un autre appel : jamais deux SMS) ; éteint : rien ; sans téléphone : rien, une ligne au journal.
- CMD-15 : « Renvoyer » (ligne S, Partie 2 : l'écran du portail) : côté serveur, le portail remet une commande ``echec`` en ``envoyee`` et la reprise la renvoie.
"""

from __future__ import annotations

import logging
import uuid

import pytest

from api.db.bases_clients import connexion as schema
from api.db.bases_clients import restauration_liaison as liaison_db
from api.services.restauration.appel_et_memoire import flux
from api.services.restauration.caisse.envoi_a_la_fin import dire_la_commande_annulee_par_la_caisse
from api.services.restauration.envois_et_sms import envois
from api.services.restauration.envois_et_sms import sms_restauration as sms_resto
from api.services.restauration.envois_et_sms.sms_restauration import Envoi
from api.tests.mark.equipe_commun import client_http, sans_preparation_des_organisations  # noqa: F401
from api.tests.mark.test_base_client import base_essai  # noqa: F401
from api.tests.mark.test_contacts_portail import _cle, seconde_base  # noqa: F401
from api.tests.mark.test_restauration_flux import _deux_organisations_avec_des_etablissements, organisations  # noqa: F401

TELEPHONE = "+33612345678"


@pytest.fixture(autouse=True)
def flux_court(monkeypatch):
    monkeypatch.setattr(flux, "BLOCAGE_LECTURE_MS", 150)
    monkeypatch.setattr(flux, "NB_BATTEMENTS_MAX", 1)


@pytest.fixture
def sms_vus(monkeypatch):
    """Les SMS que le fournisseur recevrait, enregistrés : jamais un tiers appelé."""
    vus: list[dict] = []

    async def sms(organization_id, destinataire, modele, fiche, cle_unique):
        if cle_unique in {s["cle"] for s in vus}:
            return Envoi.DEJA_FAIT
        vus.append({"a": destinataire, "cle": cle_unique, "fiche": fiche})
        return Envoi.PARTI

    monkeypatch.setattr(sms_resto, "envoyer_un_sms", sms)
    return vus


async def commande_a_statut(base: str, etab: int, statut: str, *, telephone: str | None = TELEPHONE) -> str:
    """Décor : une commande de l'établissement à ``statut``, avec les horloges que le statut exige (063) et, si donné, le téléphone du client."""
    numero = uuid.uuid4()
    c = await schema.connecter(base)
    try:
        await c.execute(
            "INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, telephone, prenom, accord_donne_le, dernier_essai_le) "
            "VALUES ($1, $2, $3, 'emporter', 1500, $4, $5, 'Lea', CASE WHEN $4 = 'retenue' THEN now() END, CASE WHEN $4 IN ('nouvelle', 'envoyee') THEN now() END)",
            numero, f"C{numero.hex[:3]}", etab, statut, telephone,
        )
    finally:
        await c.close()
    return str(numero)


async def _allumer_la_confirmation(base: str, etab: int) -> None:
    c = await schema.connecter(base)
    try:
        await c.execute("INSERT INTO mark.resto_envoi (site_id, type, declencheur, texte, actif) VALUES ($1, 'sms', $2, 'Merci {{prenom}} : {{numero_court}}', true)", etab, envois.COMMANDE_ENREGISTREE)
    finally:
        await c.close()


async def _statut_et_cause(base: str, numero: str) -> tuple[str, str | None]:
    c = await schema.connecter(base)
    try:
        r = await c.fetchrow("SELECT statut, cause_annulation FROM mark.resto_commande WHERE numero = $1", uuid.UUID(numero))
        return r["statut"], r["cause_annulation"]
    finally:
        await c.close()


def _url(etab: int, numero: str) -> str:
    return f"/api/v1/restauration/etablissements/{etab}/commandes/{numero}/statut"


# --------------------------------------------------------------------------- CMD-14


@pytest.mark.parametrize("depart", ["nouvelle", "envoyee", "recue", "acceptee", "en_preparation", "prete"])
async def test_cmd14_le_portail_annule_sms_annulee_une_fois_si_la_confirmation_est_allumee(db_session, seconde_base, sans_preparation_des_organisations, sms_vus, depart):  # noqa: F811
    cas = await _deux_organisations_avec_des_etablissements(db_session, seconde_base)
    etab = cas.sites_a[0]
    await _allumer_la_confirmation(cas.base_a, etab)
    numero = await commande_a_statut(cas.base_a, etab, depart)
    async with client_http() as c:
        r = await c.post(_url(etab, numero), json={"de": depart, "vers": "annulee"}, headers=_cle(cas.cle_a))
        rejoue = await c.post(_url(etab, numero), json={"de": depart, "vers": "annulee"}, headers=_cle(cas.cle_a))
    assert r.status_code == 200 and rejoue.status_code == 409
    assert await _statut_et_cause(cas.base_a, numero) == ("annulee", "portail")
    assert [s["a"] for s in sms_vus] == [TELEPHONE]  # le client est prévenu, une fois (le geste rejoué ne repasse pas)
    assert sms_vus[0]["cle"] == f"{envois.COMMANDE_ANNULEE}:{etab}:{numero}:annulee"  # la clé de toute annulation de cette commande
    # un seul geste qui envoie, même clé : la caisse qui redit « annulée » ensuite ne fait pas un second SMS
    c = await schema.connecter(cas.base_a)
    try:
        await dire_la_commande_annulee_par_la_caisse(c, cas.a, etab, numero)
    finally:
        await c.close()
    assert len(sms_vus) == 1


async def test_cmd14_sms_eteint_aucun_sms(db_session, seconde_base, sans_preparation_des_organisations, sms_vus):  # noqa: F811
    cas = await _deux_organisations_avec_des_etablissements(db_session, seconde_base)
    etab = cas.sites_a[0]
    numero = await commande_a_statut(cas.base_a, etab, "acceptee")
    async with client_http() as c:
        r = await c.post(_url(etab, numero), json={"de": "acceptee", "vers": "annulee"}, headers=_cle(cas.cle_a))
    assert r.status_code == 200 and await _statut_et_cause(cas.base_a, numero) == ("annulee", "portail")
    assert sms_vus == []


async def test_cmd14_sans_telephone_aucun_sms_et_une_ligne_au_journal(db_session, seconde_base, sans_preparation_des_organisations, sms_vus, caplog, monkeypatch):  # noqa: F811
    cas = await _deux_organisations_avec_des_etablissements(db_session, seconde_base)
    etab = cas.sites_a[0]
    await _allumer_la_confirmation(cas.base_a, etab)
    numero = await commande_a_statut(cas.base_a, etab, "prete", telephone=None)
    # décor : le journal du geste est le journal standard (``envoi_a_la_fin.logger``, pas loguru), lu par ``caplog`` ; dans les tests, les migrations de la base d'essai
    # (``alembic/env.py`` : ``fileConfig``) éteignent les journaux déjà créés : on rallume celui-ci pour ce test seulement (le serveur ne joue pas les migrations en route)
    nom = "api.services.restauration.caisse.envoi_a_la_fin"
    monkeypatch.setattr(logging.getLogger(nom), "disabled", False)
    caplog.set_level(logging.INFO, logger=nom)
    async with client_http() as c:
        r = await c.post(_url(etab, numero), json={"de": "prete", "vers": "annulee"}, headers=_cle(cas.cle_a))
    assert r.status_code == 200 and await _statut_et_cause(cas.base_a, numero) == ("annulee", "portail")
    assert sms_vus == []
    journal = "\n".join(ligne.getMessage() for ligne in caplog.records)
    assert TELEPHONE not in journal
    assert f"Order {numero}: cancelled, no client phone number" in journal, journal


async def test_cmd14_un_autre_pas_du_portail_n_envoie_pas_annulee(db_session, seconde_base, sans_preparation_des_organisations, sms_vus):  # noqa: F811
    cas = await _deux_organisations_avec_des_etablissements(db_session, seconde_base)
    etab = cas.sites_a[0]
    await _allumer_la_confirmation(cas.base_a, etab)
    numero = await commande_a_statut(cas.base_a, etab, "acceptee")
    async with client_http() as c:
        r = await c.post(_url(etab, numero), json={"de": "acceptee", "vers": "prete"}, headers=_cle(cas.cle_a))
    assert r.status_code == 200 and sms_vus == []


# --------------------------------------------------------------------------- CMD-15 (côté serveur seulement ; l'écran « Renvoyer » est la ligne S de la Partie 2)


async def test_cmd15_le_portail_renvoie_une_commande_en_echec_et_la_reprise_la_reprend(db_session, seconde_base, sans_preparation_des_organisations, sms_vus):  # noqa: F811
    cas = await _deux_organisations_avec_des_etablissements(db_session, seconde_base)
    etab = cas.sites_a[0]
    await _allumer_la_confirmation(cas.base_a, etab)
    numero = await commande_a_statut(cas.base_a, etab, "echec")
    async with client_http() as c:
        r = await c.post(_url(etab, numero), json={"de": "echec", "vers": "envoyee"}, headers=_cle(cas.cle_a))
    assert r.status_code == 200 and r.json()["statut"] == "envoyee"
    c = await schema.connecter(cas.base_a)
    try:
        # l'horloge des essais repart au geste (``changer_statut``) : la reprise espacée la reprend à son heure, jamais tout de suite deux fois
        await c.execute("UPDATE mark.resto_commande SET dernier_essai_le = now() - interval '1 hour' WHERE numero = $1", uuid.UUID(numero))  # décor : l'heure de la reprise est venue
        assert numero in await liaison_db.commandes_a_reprendre(c, etab)
    finally:
        await c.close()
    assert sms_vus == []  # renvoyer n'est pas annuler : aucun SMS au client
