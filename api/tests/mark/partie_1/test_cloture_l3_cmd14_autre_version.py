"""[.mark] Clôture lot 3, CMD-14, audit du 04/12 02 h 03 (décision du coordinateur) : aucun SMS « annulée » quand l'AUTRE version d'un remplacement est vivante (une neuve vivante
remplace celle qu'on annule, ou celle qu'on annule remplace une version vivante). Même règle pour tout chemin qui dit « annulée » (le portail, la caisse par message) ;
la caisse qui annule par message une neuve dont l'ancienne tient : aucun SMS et une alerte ``neuve_non_prise``.

Client « Plutôt une regina. » / la caisse est en panne / le restaurant annule la regina → aucun SMS, la margherita C1A tient.
"""

from __future__ import annotations

import uuid

import pytest

from api.db.bases_clients import connexion as schema
from api.services.restauration.caisse.prises import hubrise_reception as hr
from api.services.restauration.envois_et_sms import envois
from api.services.restauration.envois_et_sms import sms_restauration as sms_resto
from api.services.restauration.envois_et_sms.sms_restauration import Envoi
from api.tests.mark.equipe_commun import client_http, sans_preparation_des_organisations  # noqa: F401
from api.tests.mark.partie_1.test_cloture_l3_cmd14_portail_annule import _allumer_la_confirmation, commande_a_statut, _url, flux_court  # noqa: F401
from api.tests.mark.test_base_client import base_essai  # noqa: F401
from api.tests.mark.test_contacts_portail import _cle, seconde_base  # noqa: F401
from api.tests.mark.test_restauration_caisse_routes import _caisse_enregistree, application_configuree  # noqa: F401
from api.tests.mark.test_restauration_flux import _deux_organisations_avec_des_etablissements, organisations  # noqa: F401
from api.tests.mark.test_restauration_hubrise_reception import _commande_envoyee, _etablissement_branche, _message, _ordre
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")

TELEPHONE = "+33612345678"


@pytest.fixture
def sms_vus(monkeypatch):
    vus: list[dict] = []

    async def sms(organization_id, destinataire, modele, fiche, cle_unique):
        vus.append({"a": destinataire, "cle": cle_unique})
        return Envoi.PARTI

    monkeypatch.setattr(sms_resto, "envoyer_un_sms", sms)
    return vus


async def _executer(base: str, requete: str, *args) -> None:
    c = await schema.connecter(base)
    try:
        await c.execute(requete, *args)
    finally:
        await c.close()


async def _remplace(base: str, neuve: str, ancienne: str) -> None:
    await _executer(base, "UPDATE mark.resto_commande SET remplace = $2 WHERE numero = $1", uuid.UUID(neuve), uuid.UUID(ancienne))


async def _annuler_au_portail(cas, etab: int, numero: str, de: str) -> int:
    async with client_http() as c:
        r = await c.post(_url(etab, numero), json={"de": de, "vers": "annulee"}, headers=_cle(cas.cle_a))
    return r.status_code


# --------------------------------------------------------------------------- le portail


async def test_a_le_portail_annule_la_neuve_restee_envoyee_l_ancienne_tient_aucun_sms(db_session, seconde_base, sans_preparation_des_organisations, sms_vus):  # noqa: F811
    cas = await _deux_organisations_avec_des_etablissements(db_session, seconde_base)
    etab = cas.sites_a[0]
    await _allumer_la_confirmation(cas.base_a, etab)
    ancienne = await commande_a_statut(cas.base_a, etab, "acceptee")  # la margherita, en caisse
    neuve = await commande_a_statut(cas.base_a, etab, "envoyee")  # la regina, restée envoyee (caisse en panne)
    await _remplace(cas.base_a, neuve, ancienne)
    assert await _annuler_au_portail(cas, etab, neuve, "envoyee") == 200
    assert sms_vus == []  # la margherita tient : jamais « C1A annulée »


async def test_b_le_portail_annule_l_ancienne_la_neuve_est_vivante_aucun_sms(db_session, seconde_base, sans_preparation_des_organisations, sms_vus):  # noqa: F811
    cas = await _deux_organisations_avec_des_etablissements(db_session, seconde_base)
    etab = cas.sites_a[0]
    await _allumer_la_confirmation(cas.base_a, etab)
    ancienne = await commande_a_statut(cas.base_a, etab, "acceptee")
    neuve = await commande_a_statut(cas.base_a, etab, "envoyee")
    await _remplace(cas.base_a, neuve, ancienne)
    assert await _annuler_au_portail(cas, etab, ancienne, "acceptee") == 200
    assert sms_vus == []  # la regina tient


async def test_temoin_l_autre_version_est_morte_le_sms_part(db_session, seconde_base, sans_preparation_des_organisations, sms_vus):  # noqa: F811
    """Témoin : l'ancienne est déjà annulée (retirée par la neuve) ; le portail annule la neuve : plus aucune version ne tient, le client l'apprend."""
    cas = await _deux_organisations_avec_des_etablissements(db_session, seconde_base)
    etab = cas.sites_a[0]
    await _allumer_la_confirmation(cas.base_a, etab)
    ancienne = await commande_a_statut(cas.base_a, etab, "annulee")
    neuve = await commande_a_statut(cas.base_a, etab, "acceptee")
    await _remplace(cas.base_a, neuve, ancienne)
    assert await _annuler_au_portail(cas, etab, neuve, "acceptee") == 200
    assert [s["a"] for s in sms_vus] == [TELEPHONE]


# --------------------------------------------------------------------------- la caisse, par message


async def test_la_caisse_annule_la_neuve_par_message_l_ancienne_tient_aucun_sms_et_une_alerte(
    db_session, seconde_base, sans_preparation_des_organisations, application_configuree, sms_vus  # noqa: F811
):
    pdv = "pdv-cmd14-av-" + uuid.uuid4().hex[:6]
    cas, etab = await _etablissement_branche(db_session, seconde_base, pdv)
    ancienne = await _commande_envoyee(cas.base_a, etab, ref="ref-anc", statut="acceptee")
    neuve = await _commande_envoyee(cas.base_a, etab, ref="ref-neu", statut="acceptee")
    await _remplace(cas.base_a, neuve, ancienne)
    await _executer(cas.base_a, "UPDATE mark.resto_commande SET telephone = $1, prenom = 'Lea' WHERE site_id = $2", TELEPHONE, etab)
    await _executer(cas.base_a, "INSERT INTO mark.resto_envoi (site_id, type, declencheur, texte, actif) VALUES ($1, 'sms', $2, 'Merci', true)", etab, envois.COMMANDE_ENREGISTREE)
    caisse = _caisse_enregistree(pdv=pdv, ordres={"ref-neu": {**_ordre("22-commande-refusee.json", id="ref-neu", private_ref=neuve), "status": "cancelled"}})
    prevenus: list[str] = []

    async def secours(organisation, sujet, texte):
        prevenus.append(texte)

    await hr.traiter_le_message(None, _message("m-av-1", location_id=pdv, order_id="ref-neu"), transport=caisse, secours=secours)
    await hr.traiter_le_message(None, _message("m-av-2", location_id=pdv, order_id="ref-neu"), transport=caisse, secours=secours)  # rejoué
    assert sms_vus == []
    c = await schema.connecter(cas.base_a)
    try:
        raisons = [r["raison"] for r in await c.fetch("SELECT raison FROM mark.resto_alerte WHERE numero = $1", uuid.UUID(neuve))]
        statut_ancienne = await c.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1", uuid.UUID(ancienne))
    finally:
        await c.close()
    assert raisons == ["neuve_non_prise"] and len(prevenus) == 1 and "l'ancienne reste" in prevenus[0]
    assert statut_ancienne == "acceptee"
