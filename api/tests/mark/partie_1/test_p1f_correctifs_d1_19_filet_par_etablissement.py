"""[.mark] Correctifs D1 (02/12), point 19 de l'audit complet de Pierre : un établissement mal relié ne bloque pas les suivants de la même base.

Avant : ``PrisePasBranchee`` (la prise d'un établissement n'a pas son accès) traversait le rattrapage et arrêtait TOUTE la base, à chaque passage : l'établissement 2 n'était jamais repris.
Après : un ``try`` par établissement et par commande, la panne est au journal, le site 2 est repris.
Ex. Client « Une regina » commandée chez le site 2 pendant que la liaison du site 1 est cassée / avant : l'annulation du site 2 n'arrive jamais en caisse ; après : elle arrive.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

from api.db.bases_clients import connexion as schema
from api.services.restauration.caisse import rattrapage as rat
from api.services.restauration.caisse.prises.prise import PrisePasBranchee
from api.tests.mark import equipe_commun as _EQUIPE_COMMUN
sans_preparation_des_organisations = _EQUIPE_COMMUN.sans_preparation_des_organisations
from api.tests.mark import test_base_client as _TEST_BASE_CLIENT
base_essai = _TEST_BASE_CLIENT.base_essai
from api.tests.mark import test_contacts_portail as _TEST_CONTACTS_PORTAIL
seconde_base = _TEST_CONTACTS_PORTAIL.seconde_base
from api.tests.mark import test_restauration_caisse_routes as _TEST_RESTAURATION_CAISSE_ROUTES
_etablissements_propres = _TEST_RESTAURATION_CAISSE_ROUTES._etablissements_propres
application_configuree = _TEST_RESTAURATION_CAISSE_ROUTES.application_configuree
from api.tests.mark.test_restauration_envoi_caisse import Secours, commande_en_base


class PriseQuiAnnule:
    def __init__(self):
        self.annulees: list[str] = []
        self.capacites = SimpleNamespace(annulation=True)

    async def annuler_commande(self, numero, **_plus):
        self.annulees.append(numero)
        return SimpleNamespace(statut="ENVOYEE")


async def _a_dire(base: str, numero: str) -> bool:
    c = await schema.connecter(base)
    try:
        return bool(await c.fetchval("SELECT annulation_a_dire_le IS NOT NULL FROM mark.resto_commande WHERE numero = $1", uuid.UUID(numero)))
    finally:
        await c.close()


async def _deux_sites_avec_une_annulation_a_dire(cas):
    assert len(cas.sites_a) >= 2, cas.sites_a
    un, deux = sorted(cas.sites_a)[:2]
    numeros = {}
    for site in (un, deux):
        numeros[site] = await commande_en_base(cas.base_a, site, statut="annulee", tentatives=1)
    c = await schema.connecter(cas.base_a)
    try:
        await c.execute("UPDATE mark.resto_commande SET annulation_a_dire_le = now() - interval '1 hour' WHERE numero = ANY($1::uuid[])", [uuid.UUID(n) for n in numeros.values()])
    finally:
        await c.close()
    return un, deux, numeros


async def test_un_site_mal_relie_ne_bloque_pas_le_suivant(db_session, seconde_base, sans_preparation_des_organisations, application_configuree, monkeypatch):
    cas = await _etablissements_propres(db_session, seconde_base)
    un, deux, numeros = await _deux_sites_avec_une_annulation_a_dire(cas)
    prise = PriseQuiAnnule()

    async def prise_de_l_etablissement(contexte):
        if contexte.etablissement_id == un:
            raise PrisePasBranchee("la liaison du site 1 est mal reliée")
        return prise

    monkeypatch.setattr(rat, "prise_de_l_etablissement", prise_de_l_etablissement)
    await rat.rattrapage_des_envois(None, bases=[(cas.a, cas.base_a)], secours=Secours())
    assert prise.annulees == [numeros[deux]], "le site 2 est repris"
    assert not await _a_dire(cas.base_a, numeros[deux]) and await _a_dire(cas.base_a, numeros[un]), "le site 1 reste à reprendre, vu au journal"


async def test_temoin_deux_sites_bien_relies_sont_repris(db_session, seconde_base, sans_preparation_des_organisations, application_configuree, monkeypatch):
    cas = await _etablissements_propres(db_session, seconde_base)
    un, deux, numeros = await _deux_sites_avec_une_annulation_a_dire(cas)
    prise = PriseQuiAnnule()

    async def prise_de_l_etablissement(_contexte):
        return prise

    monkeypatch.setattr(rat, "prise_de_l_etablissement", prise_de_l_etablissement)
    await rat.rattrapage_des_envois(None, bases=[(cas.a, cas.base_a)], secours=Secours())
    assert sorted(prise.annulees) == sorted(numeros.values())


async def test_une_commande_qui_leve_ne_bloque_pas_la_suivante_du_meme_site(db_session, seconde_base, sans_preparation_des_organisations, application_configuree, monkeypatch):
    """Reprise de l'audit : deux annulations à redire sur le MÊME site, la première lève : la seconde est tout de même redite (un ``try`` par commande)."""
    from api.services.restauration.caisse import annulation_caisse

    cas = await _etablissements_propres(db_session, seconde_base)
    un = sorted(cas.sites_a)[0]
    numeros = [await commande_en_base(cas.base_a, un, statut="annulee", tentatives=1) for _ in range(2)]
    c = await schema.connecter(cas.base_a)
    try:
        await c.execute("UPDATE mark.resto_commande SET annulation_a_dire_le = now() - interval '1 hour' WHERE numero = ANY($1::uuid[])", [uuid.UUID(n) for n in numeros])
    finally:
        await c.close()
    vues = []

    async def dire_l_annulation(_connexion, _org, _etab, _prise, numero, **_plus):
        vues.append(str(numero))
        if len(vues) == 1:
            raise RuntimeError("panne sur la première")

    async def prise_de_l_etablissement(_contexte):
        return PriseQuiAnnule()

    monkeypatch.setattr(rat, "prise_de_l_etablissement", prise_de_l_etablissement)
    monkeypatch.setattr(annulation_caisse, "dire_l_annulation", dire_l_annulation)
    await rat.rattrapage_des_envois(None, bases=[(cas.a, cas.base_a)], secours=Secours())
    assert sorted(vues) == sorted(numeros), vues
