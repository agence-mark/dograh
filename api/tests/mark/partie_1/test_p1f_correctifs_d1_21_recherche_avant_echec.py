"""[.mark] Correctifs D1 (02/12), point 21 de l'audit complet de Pierre : avant de dire « à saisir à la main » près de l'heure, on cherche la commande en caisse par notre numéro.

Ex. Client « Une regina pour 19 h » : le POST expire à 18 h 55 mais la caisse l'a reçue.
Avant : la commande passe en échec et le restaurant reçoit « saisissez-la à la main » (deux regina en cuisine) ; après : trouvée par notre numéro = reçue, aucune alerte.
Témoin : la caisse n'a rien reçu (vraie panne) : l'échec et l'alerte partent comme avant.
"""

from __future__ import annotations

import asyncio
import uuid

from api.db.bases_clients import connexion as schema
from api.services.restauration.caisse import envoi_caisse as ec
from api.tests.mark import equipe_commun as _EQUIPE_COMMUN
sans_preparation_des_organisations = _EQUIPE_COMMUN.sans_preparation_des_organisations
from api.tests.mark import test_base_client as _TEST_BASE_CLIENT
base_essai = _TEST_BASE_CLIENT.base_essai
from api.tests.mark import test_contacts_portail as _TEST_CONTACTS_PORTAIL
seconde_base = _TEST_CONTACTS_PORTAIL.seconde_base
from api.tests.mark import test_restauration_caisse_routes as _TEST_RESTAURATION_CAISSE_ROUTES
application_configuree = _TEST_RESTAURATION_CAISSE_ROUTES.application_configuree
from api.tests.mark.test_restauration_envoi_caisse import CaisseQuiRegistre, Secours, _etablissement_branche, _etat, commande_en_base


async def _commande_pour_dans_cinq_minutes(cas, etab) -> str:
    numero = await commande_en_base(cas.base_a, etab)
    c = await schema.connecter(cas.base_a)
    try:
        await c.execute("UPDATE mark.resto_commande SET heure_annoncee = now() + interval '5 minutes' WHERE numero = $1", uuid.UUID(numero))
    finally:
        await c.close()
    return numero


async def test_post_expire_mais_recue_pas_d_echec_ni_d_alerte(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    cas, etab = await _etablissement_branche(db_session, seconde_base)
    numero = await _commande_pour_dans_cinq_minutes(cas, etab)
    caisse, secours = CaisseQuiRegistre(mode="perd_la_reponse"), Secours()
    await ec.envoyer_la_commande(cas.a, cas.base_a, etab, numero, transport=caisse.transport, secours=secours)
    assert (await _etat(cas.base_a, numero))["statut"] != "echec" and secours.messages == [], secours.messages
    assert caisse.posts() == 1, "jamais deux envois"


async def test_temoin_rien_recu_l_echec_et_l_alerte_partent(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    cas, etab = await _etablissement_branche(db_session, seconde_base)
    numero = await _commande_pour_dans_cinq_minutes(cas, etab)
    await ec.envoyer_la_commande(cas.a, cas.base_a, etab, numero, transport=CaisseQuiRegistre(mode="panne").transport, secours=(secours := Secours()))
    assert (await _etat(cas.base_a, numero))["statut"] == "echec" and len(secours.messages) == 1


class PriseQuiPendALaRecherche:
    """La vraie prise, sauf la recherche par notre numéro : elle ne répond jamais."""

    def __init__(self, vraie):
        self._vraie = vraie

    def __getattr__(self, nom):
        return getattr(self._vraie, nom)

    async def chercher_commande(self, *_a, **_k):
        await asyncio.sleep(2)


async def _recherche_qui_expire(db_session, seconde_base, monkeypatch, *, dans: str | None, tentatives: int = ec.TENTATIVES_MAX, passages: int = 1):
    cas, etab = await _etablissement_branche(db_session, seconde_base)
    numero = await commande_en_base(cas.base_a, etab, tentatives=tentatives)
    c = await schema.connecter(cas.base_a)
    try:
        if dans is None:  # aucune heure promise
            await c.execute("UPDATE mark.resto_commande SET heure_annoncee = NULL, heure_voulue = NULL WHERE numero = $1", uuid.UUID(numero))
        else:
            await c.execute(f"UPDATE mark.resto_commande SET heure_annoncee = now() + interval '{dans}' WHERE numero = $1", uuid.UUID(numero))
    finally:
        await c.close()
    vraie = ec.prise_de_l_etablissement

    async def prise_qui_pend(contexte):
        return PriseQuiPendALaRecherche(await vraie(contexte))

    monkeypatch.setattr(ec, "prise_de_l_etablissement", prise_qui_pend)
    monkeypatch.setattr(ec, "DELAI_DE_LA_RECHERCHE", 0.05, raising=False)
    secours = Secours()
    for _ in range(passages):
        await ec.envoyer_la_commande(cas.a, cas.base_a, etab, numero, transport=CaisseQuiRegistre(mode="panne").transport, secours=secours)
    return (await _etat(cas.base_a, numero))["statut"], secours.messages


async def test_recherche_qui_expire_loin_de_l_heure_ni_echec_ni_alerte(db_session, seconde_base, sans_preparation_des_organisations, application_configuree, monkeypatch):
    """Reprise de l'audit : une recherche qui expire n'est ni « reçue » ni « échec » : à 3 h de l'heure promise, la commande reste à vérifier, aucune alerte."""
    statut, messages = await _recherche_qui_expire(db_session, seconde_base, monkeypatch, dans="3 hours")
    assert statut != "echec" and messages == [], (statut, messages)


async def test_recherche_qui_expire_pres_de_l_heure_l_alerte_part(db_session, seconde_base, sans_preparation_des_organisations, application_configuree, monkeypatch):
    statut, messages = await _recherche_qui_expire(db_session, seconde_base, monkeypatch, dans="5 minutes")
    assert statut == "echec" and len(messages) == 1, (statut, messages)


async def test_recherche_qui_expire_sans_heure_promise_echec_et_une_alerte(db_session, seconde_base, sans_preparation_des_organisations, application_configuree, monkeypatch):
    """Reprise 2 de l'audit : sans heure promise, « près de l'heure » n'arrive jamais : une recherche expirée ne laisse pas la commande à vérifier pour toujours."""
    statut, messages = await _recherche_qui_expire(db_session, seconde_base, monkeypatch, dans=None, passages=2)
    assert statut == "echec" and len(messages) == 1, (statut, messages)


async def test_recherche_expiree_plusieurs_fois_d_affilee_loin_de_l_heure_echec_et_alerte(db_session, seconde_base, sans_preparation_des_organisations, application_configuree, monkeypatch):
    statut, messages = await _recherche_qui_expire(db_session, seconde_base, monkeypatch, dans="3 hours", tentatives=ec.TENTATIVES_MAX + getattr(ec, "RECHERCHES_EXPIREES_MAX", 3) - 1, passages=1)
    assert statut == "echec" and len(messages) == 1, (statut, messages)
