"""[.mark] Plan final Partie 1, lot 10 (A4) : un refus DÉFINITIF de HubRise est reconnu comme tel et prévient le restaurant tout de suite.

Accès retiré (401), droits manquants (403), point de vente ou adresse disparus (404) : rejouer cinq fois ne change rien, et le restaurant n'est prévenu qu'au cinquième essai (trente minutes plus
tard). Un 503 reste une panne qu'on réessaie, sans déranger personne. Le refus définitif met la commande en ``echec`` (cause ``caisse``), UNE alerte avec la commande jointe, plus aucun envoi.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import httpx
import pytest

from api.db.bases_clients import connexion as schema
from api.db.bases_clients import restauration_liaison as lia
from api.db.bases_clients.horloge import horloge
from api.services.restauration.caisse import envoi_caisse as ec
from api.services.restauration.caisse import rattrapage as rat
from api.tests.mark import equipe_commun as _equipe
from api.tests.mark import test_contacts_portail as _contacts
from api.tests.mark import test_restauration_caisse_routes as _routes
from api.tests.mark.test_restauration_envoi_caisse import Secours, commande_en_base, _etablissement_branche, _etat

sans_preparation_des_organisations = _equipe.sans_preparation_des_organisations
seconde_base = _contacts.seconde_base
application_configuree = _routes.application_configuree


def _transport(code: int) -> httpx.MockTransport:
    return httpx.MockTransport(lambda r: httpx.Response(code, json={}))


async def _au_portail(base: str, numero: str) -> list[str]:
    """Ce que le portail dit au restaurant : les raisons des lignes de ``resto_alerte`` écrites pour cette commande."""
    c = await schema.connecter(base)
    try:
        return [r["raison"] for r in await c.fetch("SELECT raison FROM mark.resto_alerte WHERE numero = $1::uuid ORDER BY raison", uuid.UUID(numero))]
    finally:
        await c.close()


@pytest.mark.parametrize("code", [401, 403, 404])
async def test_un_refus_definitif_de_hubrise_previent_le_restaurant_au_premier_essai(code, db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    cas, etab = await _etablissement_branche(db_session, seconde_base)
    numero = await commande_en_base(cas.base_a, etab)
    secours = Secours()
    await ec.envoyer_la_commande(cas.a, cas.base_a, etab, numero, transport=_transport(code), secours=secours)
    assert (await _etat(cas.base_a, numero))["statut"] == "echec"  # avant : « envoyee », réessayée cinq fois
    assert len(secours.messages) == 1 and "Commande C7." in secours.messages[0][2]  # P3 (§ 2a, Q-N1) : courriel de .mark seul, court : le numéro est dans le texte, plus dans le sujet
    assert await _au_portail(cas.base_a, numero) == ["acces_refuse"]  # le restaurant est prévenu par la ligne du portail, au même instant


async def test_une_panne_de_hubrise_reste_une_panne_reessayee_sans_deranger_personne(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    cas, etab = await _etablissement_branche(db_session, seconde_base)
    numero = await commande_en_base(cas.base_a, etab)
    secours = Secours()
    await ec.envoyer_la_commande(cas.a, cas.base_a, etab, numero, transport=_transport(503), secours=secours)
    assert (await _etat(cas.base_a, numero))["statut"] == "envoyee" and secours.messages == []


async def _etat_de_la_liaison(base: str, etab: int) -> str:
    c = await schema.connecter(base)
    try:
        return (await lia.liaison(c, etab))["etat"]
    finally:
        await c.close()


@pytest.mark.parametrize("code", [401, 403, 404])
async def test_tout_refus_definitif_rompt_la_liaison_et_pas_seulement_le_401(code, db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    """Reprise 4 de l'audit : la liaison n'était rompue que sur 401 ; sur 403 ou 404 elle restait « branchée » alors que la commande était en échec."""
    cas, etab = await _etablissement_branche(db_session, seconde_base)
    numero = await commande_en_base(cas.base_a, etab)
    await ec.envoyer_la_commande(cas.a, cas.base_a, etab, numero, transport=_transport(code), secours=Secours())
    assert await _etat_de_la_liaison(cas.base_a, etab) == "rompue"


@pytest.mark.parametrize("code", [401, 403, 404])
async def test_un_acces_retire_entre_le_premier_envoi_et_le_renvoi_previent_tout_de_suite(code, db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    """Reprise 3 de l'audit : premier envoi en panne passagère (503), puis accès retiré ; au renvoi, la RECHERCHE avant renvoi reçoit le refus : c'est définitif, pas une panne (avant :
    cinq essais, alerte au dernier)."""
    cas, etab = await _etablissement_branche(db_session, seconde_base)
    numero = await commande_en_base(cas.base_a, etab)
    secours = Secours()
    await ec.envoyer_la_commande(cas.a, cas.base_a, etab, numero, transport=_transport(503), secours=secours)
    assert (await _etat(cas.base_a, numero))["statut"] == "envoyee" and secours.messages == []
    await ec.envoyer_la_commande(cas.a, cas.base_a, etab, numero, transport=_transport(code), secours=secours)
    assert (await _etat(cas.base_a, numero))["statut"] == "echec"
    assert len(secours.messages) == 1 and "Commande C7." in secours.messages[0][2]  # P3 (§ 2a, Q-N1) : courriel de .mark seul, court : le numéro est dans le texte, plus dans le sujet
    assert await _au_portail(cas.base_a, numero) == ["acces_refuse"]  # le restaurant est prévenu par la ligne du portail, au même instant


async def test_un_404_sur_une_commande_precise_ne_rompt_pas_la_liaison(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    """Un 404 sur UNE commande (annulée côté caisse, effacée) n'est pas la perte de l'accès : la liaison reste branchée."""
    cas, etab = await _etablissement_branche(db_session, seconde_base)
    numero = await commande_en_base(cas.base_a, etab)
    secours = Secours()
    await ec.envoyer_la_commande(cas.a, cas.base_a, etab, numero, transport=_transport(503), secours=secours)
    c = await schema.connecter(cas.base_a)
    try:
        prise = await rat.prise_de_l_etablissement(rat.ContexteDePrise(c, cas.a, etab, cas.base_a, _transport(404)))
        with pytest.raises(Exception) as erreur:
            await prise.relire_la_commande("ref-effacee")
        assert getattr(erreur.value, "definitif", False) is False
    finally:
        await c.close()
    assert await _etat_de_la_liaison(cas.base_a, etab) != "rompue"


async def test_pas_d_annonce_ni_d_alerte_quand_le_statut_n_est_pas_passe_a_echec(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    """Reprise 5 de l'audit : HubRise vient de marquer la commande « reçue » pendant que notre envoi se voit refuser l'accès. Le passage à « echec » est refusé (la commande est reçue) : ni
    annonce « echec » au flux, ni alerte au restaurant pour une commande qui est en caisse."""
    from api.db.bases_clients import restauration

    cas, etab = await _etablissement_branche(db_session, seconde_base)
    numero = await commande_en_base(cas.base_a, etab)

    async def la_caisse_recoit_puis_refuse(requete):
        c = await schema.connecter(cas.base_a)
        try:
            await restauration.changer_statut(c, etab, numero, "envoyee", "recue", "caisse")
        finally:
            await c.close()
        return httpx.Response(403, json={})

    secours = Secours()
    await ec.envoyer_la_commande(cas.a, cas.base_a, etab, numero, transport=httpx.MockTransport(la_caisse_recoit_puis_refuse), secours=secours)
    assert (await _etat(cas.base_a, numero))["statut"] == "recue"
    assert secours.messages == []


async def test_pas_d_annonce_ni_d_alerte_pour_une_commande_a_reprendre_dont_le_passage_a_echec_est_refuse(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    """Reprise 5 de l'audit, branche « à reprendre » (panne de la caisse, heure promise dans la marge) : la caisse marque la commande « reçue » pendant que la réponse est une panne. Le passage à « echec »
    est refusé : ni annonce « echec » au flux, ni alerte « la caisse ne répond pas » pour une commande qui est en caisse."""
    from api.db.bases_clients import restauration

    cas, etab = await _etablissement_branche(db_session, seconde_base)
    numero = await commande_en_base(cas.base_a, etab)
    c = await schema.connecter(cas.base_a)
    try:
        await c.execute("UPDATE mark.resto_commande SET heure_annoncee = $2 WHERE numero = $1", uuid.UUID(numero), horloge(cas.base_a).maintenant() + timedelta(minutes=5))
    finally:
        await c.close()

    async def la_caisse_recoit_puis_tombe_en_panne(requete):
        c = await schema.connecter(cas.base_a)
        try:
            await restauration.changer_statut(c, etab, numero, "envoyee", "recue", "caisse")
        finally:
            await c.close()
        return httpx.Response(503, json={})

    secours = Secours()
    await ec.envoyer_la_commande(cas.a, cas.base_a, etab, numero, transport=httpx.MockTransport(la_caisse_recoit_puis_tombe_en_panne), secours=secours)
    assert (await _etat(cas.base_a, numero))["statut"] == "recue"
    assert secours.messages == []
