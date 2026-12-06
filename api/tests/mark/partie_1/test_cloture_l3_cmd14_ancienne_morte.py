"""[.mark] Clôture lot 3, CMD-14, audit 2 (décision du coordinateur du 04/12 02 h 23) : le chemin de l'envoi ne dit « l'ancienne reste » (``neuve_non_prise``) que si l'ancienne VIT
encore (``remplace_une_version_vivante``, même règle que ``hubrise_reception``). Ancienne morte (le portail l'a annulée), neuve annulée à l'envoi : plus aucune version ne tient,
le client reçoit le SMS « annulée » (si allumé) et aucune ``neuve_non_prise`` ; refusée : l'alerte ordinaire du refus, jamais « l'ancienne reste ».

Client « Plutôt une regina. » / le restaurant annule la margherita au portail / la caisse rend la regina annulée → « Lea, votre commande … est annulée. »
"""

from __future__ import annotations

import uuid

import pytest

from api.db.bases_clients import connexion as schema
from api.services.restauration.caisse import envoi_caisse as ec
from api.tests.mark.partie_1.test_cloture_l3_neuve_non_prise import (  # noqa: F401
    CaisseQuiAnnule,
    _alertes,
    _ancienne_et_neuve,
    _statut,
    application_configuree,
    sans_preparation_des_organisations,
    seconde_base,
    sms_vus,
)
from api.tests.mark.test_restauration_envoi_caisse import CaisseQuiRegistre, Secours, _etablissement_branche
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")

TELEPHONE = "+33600000001"  # celui de ``commande_en_base``


async def _ancienne_annulee_au_portail(base: str, ancienne: str) -> None:
    c = await schema.connecter(base)
    try:
        await c.execute("UPDATE mark.resto_commande SET statut = 'annulee', cause_annulation = 'portail' WHERE numero = $1", uuid.UUID(ancienne))
    finally:
        await c.close()


async def test_ancienne_morte_neuve_annulee_a_l_envoi_sms_annulee_et_pas_de_neuve_non_prise(db_session, seconde_base, sans_preparation_des_organisations, application_configuree, sms_vus):  # noqa: F811
    cas, etab = await _etablissement_branche(db_session, seconde_base)
    ancienne, neuve = await _ancienne_et_neuve(cas.base_a, etab)
    await _ancienne_annulee_au_portail(cas.base_a, ancienne)
    secours = Secours()
    await ec.envoyer_la_commande(cas.a, cas.base_a, etab, neuve, transport=CaisseQuiAnnule().transport, secours=secours)
    assert await _statut(cas.base_a, neuve) == "annulee"
    assert [s["a"] for s in sms_vus] == [TELEPHONE]  # plus aucune version ne tient : le client l'apprend
    assert "neuve_non_prise" not in [r for r, _ in await _alertes(cas.base_a, neuve)] and secours.messages == []


async def test_ancienne_morte_neuve_refusee_a_l_envoi_alerte_du_refus_pas_neuve_non_prise(db_session, seconde_base, sans_preparation_des_organisations, application_configuree, sms_vus):  # noqa: F811
    cas, etab = await _etablissement_branche(db_session, seconde_base)
    ancienne, neuve = await _ancienne_et_neuve(cas.base_a, etab)
    await _ancienne_annulee_au_portail(cas.base_a, ancienne)
    secours = Secours()
    await ec.envoyer_la_commande(cas.a, cas.base_a, etab, neuve, transport=CaisseQuiRegistre(mode="refus_relu").transport, secours=secours)
    assert [r for r, _ in await _alertes(cas.base_a, neuve)] == ["refus_de_la_caisse"]
    assert len(secours.messages) == 1 and "l'ancienne reste" not in secours.messages[0][2]


@pytest.mark.parametrize("caisse", [CaisseQuiAnnule, lambda: CaisseQuiRegistre(mode="refus_relu")], ids=["annulee", "refusee"])
async def test_temoin_ancienne_vivante_neuve_non_prise_et_aucun_sms(db_session, seconde_base, sans_preparation_des_organisations, application_configuree, sms_vus, caisse):  # noqa: F811
    cas, etab = await _etablissement_branche(db_session, seconde_base)
    ancienne, neuve = await _ancienne_et_neuve(cas.base_a, etab)
    await ec.envoyer_la_commande(cas.a, cas.base_a, etab, neuve, transport=caisse().transport, secours=Secours())
    assert [r for r, _ in await _alertes(cas.base_a, neuve)] == ["neuve_non_prise"] and sms_vus == []
    assert await _statut(cas.base_a, ancienne) == "acceptee"
