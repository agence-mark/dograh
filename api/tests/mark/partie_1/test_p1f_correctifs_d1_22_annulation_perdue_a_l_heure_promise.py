"""[.mark] Correctifs D1 (02/12), point 22 de l'audit complet de Pierre : une annulation que la caisse en panne ne reçoit pas alerte dès que l'heure promise approche.

Ex. Client « J'annule ma commande de 19 h » à 18 h 52, la caisse est en panne : avant, le restaurant n'était prévenu qu'au 5e essai (des heures plus tard : la pizza est faite) ;
après, il l'est dès le premier essai raté, parce que l'heure promise est dans 8 minutes (même marge que l'envoi, ``MARGE_AVANT_L_HEURE``).
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

from api.db.bases_clients import connexion as schema
from api.services.restauration.caisse import annulation_caisse as AN
from api.tests.mark import equipe_commun as _EQUIPE_COMMUN
sans_preparation_des_organisations = _EQUIPE_COMMUN.sans_preparation_des_organisations
from api.tests.mark.partie_1.test_p1f_correctifs_d1_18_porte_de_l_alerte import SecoursEnPanne, _refusee
from api.tests.mark import test_base_client as _TEST_BASE_CLIENT
base_essai = _TEST_BASE_CLIENT.base_essai
from api.tests.mark import test_contacts_portail as _TEST_CONTACTS_PORTAIL
seconde_base = _TEST_CONTACTS_PORTAIL.seconde_base
from api.tests.mark import test_restauration_caisse_routes as _TEST_RESTAURATION_CAISSE_ROUTES
application_configuree = _TEST_RESTAURATION_CAISSE_ROUTES.application_configuree
from api.tests.mark.test_restauration_envoi_caisse import commande_en_base
from api.tests.mark.test_restauration_rattrapage import branche_de_la_caisse
import pytest
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")


async def _annulation_a_dire(db_session, seconde_base, minutes_avant_l_heure: int):
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    numero = await commande_en_base(cas.base_a, etab, statut="annulee", tentatives=1)
    c = await schema.connecter(cas.base_a)
    await c.execute(
        "UPDATE mark.resto_commande SET annulation_a_dire_le = now(), heure_annoncee = now() + make_interval(mins => $2) WHERE numero = $1", uuid.UUID(numero), minutes_avant_l_heure)
    return cas, etab, numero, c


async def _un_essai(cas, etab, numero, c) -> list:
    prise = SimpleNamespace(capacites=SimpleNamespace(annulation=True), annuler_commande=_refusee)
    secours = SecoursEnPanne(0)
    await AN.dire_l_annulation(c, cas.a, etab, prise, numero, secours=secours)
    return secours.messages


async def test_heure_promise_dans_huit_minutes_alerte_des_le_premier_essai(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    cas, etab, numero, c = await _annulation_a_dire(db_session, seconde_base, 8)
    try:
        assert len(await _un_essai(cas, etab, numero, c)) == 1
    finally:
        await c.close()


async def test_temoin_heure_promise_lointaine_n_alerte_pas_avant_le_dernier_essai(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    cas, etab, numero, c = await _annulation_a_dire(db_session, seconde_base, 180)
    try:
        assert await _un_essai(cas, etab, numero, c) == []
    finally:
        await c.close()


def test_le_texte_de_l_alerte_s_accorde_au_singulier_apres_un_seul_essai():
    """Reprise de l'audit : « après 1 essais » : l'accord se fait, en français et en anglais."""
    from api.services.restauration.caisse.annulation_caisse import texte_de_l_annulation_perdue

    commande = {"numero": "11111111-2222-3333-4444-555555555555", "numero_court": "L12", "client": {"telephone": "+33611111111"}}
    _sujet, un = texte_de_l_annulation_perdue(commande, 1)
    assert "après 1 essai." in un and "after 1 try." in un and "1 essais" not in un and "1 tries" not in un, un
    _sujet, cinq = texte_de_l_annulation_perdue(commande, 5)
    assert "après 5 essais" in cinq and "after 5 tries" in cinq
