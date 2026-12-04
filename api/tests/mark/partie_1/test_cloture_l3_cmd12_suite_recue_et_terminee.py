"""[.mark] Clôture lot 3, suite de CMD-12 (décision du coordinateur du 03/12, « suite CMD-12 rendue, trois points tranchés », points (a) et (b)).

(a) Client « Une regina. » / Agent « C'est pris. » : la caisse dit « reçue » d'une commande que nous tenons pour ``echec``, ``refusee`` ou ``annulee`` : la même alerte que pour « acceptée »
(``echouee_tenue_par_la_caisse`` pour echec/refusee, ``annulation_perdue`` pour annulee), une fois, le statut ne bouge pas.
(b) La caisse dit « refusée » ou « annulée » d'une commande ``terminee`` chez nous (remise) : une ligne au journal, aucune alerte, le statut ne bouge pas.
"""

from __future__ import annotations

import uuid

import pytest
from loguru import logger

from api.services.restauration.caisse.prises import hubrise_reception as hr
from api.tests.mark.equipe_commun import sans_preparation_des_organisations  # noqa: F401
from api.tests.mark.partie_1.test_cloture_l3_cmd12_13_reception_caisse import _etat  # noqa: F401
from api.tests.mark.partie_1.test_cloture_l3_cmd12_suite_reception_caisse import _Restaurant, _ordre_dit
from api.tests.mark.test_contacts_portail import seconde_base  # noqa: F401
from api.tests.mark.test_restauration_caisse_routes import _caisse_enregistree, application_configuree  # noqa: F401
from api.tests.mark.test_restauration_hubrise_reception import _commande_envoyee, _etablissement_branche, _message
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")


@pytest.mark.parametrize("chez_nous", ["echec", "refusee", "annulee"])
async def test_a_la_caisse_dit_recue_d_une_commande_echouee_refusee_ou_annulee_une_alerte_une_fois(
    db_session, seconde_base, sans_preparation_des_organisations, application_configuree, chez_nous  # noqa: F811
):
    pdv = "pdv-rc-" + uuid.uuid4().hex[:6]
    cas, etab = await _etablissement_branche(db_session, seconde_base, pdv)
    numero = await _commande_envoyee(cas.base_a, etab, ref="ref-rc", statut=chez_nous)
    caisse = _caisse_enregistree(pdv=pdv, ordres={"ref-rc": _ordre_dit("received", "ref-rc", numero)})
    restaurant = _Restaurant()
    premier = await hr.traiter_le_message(None, _message("m-rc-a", location_id=pdv, order_id="ref-rc"), transport=caisse, secours=restaurant)
    assert premier["statut"] == "traite", premier
    assert (await _etat(cas.base_a, numero))["statut"] == chez_nous  # jamais ressuscitée
    assert len(restaurant.textes) == 1, restaurant.textes
    assert ("annulée mais la caisse ne l'a pas su" in restaurant.textes[0]) == (chez_nous == "annulee")
    assert ("saisie deux fois" in restaurant.textes[0]) == (chez_nous != "annulee")
    await hr.traiter_le_message(None, _message("m-rc-b", location_id=pdv, order_id="ref-rc"), transport=caisse, secours=restaurant)
    assert len(restaurant.textes) == 1  # une alerte par cause et par commande (CMD-9)


@pytest.mark.parametrize("dit_la_caisse", ["rejected", "cancelled"])
async def test_b_la_caisse_dit_refusee_ou_annulee_d_une_commande_terminee_une_ligne_au_journal_sans_alerte(
    db_session, seconde_base, sans_preparation_des_organisations, application_configuree, dit_la_caisse  # noqa: F811
):
    pdv = "pdv-tm-" + uuid.uuid4().hex[:6]
    cas, etab = await _etablissement_branche(db_session, seconde_base, pdv)
    numero = await _commande_envoyee(cas.base_a, etab, ref="ref-tm", statut="terminee")
    caisse = _caisse_enregistree(pdv=pdv, ordres={"ref-tm": _ordre_dit(dit_la_caisse, "ref-tm", numero)})
    restaurant = _Restaurant()
    lignes: list[str] = []
    identifiant = logger.add(lambda m: lignes.append(str(m)), level="INFO")
    try:
        await hr.traiter_le_message(None, _message("m-tm", location_id=pdv, order_id="ref-tm"), transport=caisse, secours=restaurant)
    finally:
        logger.remove(identifiant)
    assert restaurant.textes == [] and (await _etat(cas.base_a, numero))["statut"] == "terminee"
    assert any(numero in ligne and "terminee" in ligne for ligne in lignes), lignes
