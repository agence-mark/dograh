"""[.mark] Correctifs C1 (01/12), point 4 de l'audit complet de Pierre : ajout, allergie, « annulez », « gardez-la », raccroché : l'allergie dite n'est jamais perdue (piège 37).

Client (commande reprise : une margherita) « Ajoutez une regina. » / « Au fait, allergique aux noix. » / « Non, annulez-la. » « Oui. » / « Non, gardez-la. » / raccroche / avant : selon le
moment de l'allergie, la commande rechargée repart sans elle, ou personne n'est prévenu / après : l'allergie est sur le ticket qui part, ou le restaurant est alerté avec elle ; la neuve
annulée ne repart jamais comme si de rien n'était (jamais un ticket sans l'allergie ET sans alerte).
"""

from __future__ import annotations

import pytest

from api.tests.mark.partie_1.test_p1f_lot10b_c_audit_fable import CASE_GARDER, _alertes, _oui
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import CASE_ANNULER, REGINA, premiere_commande, retrouver, second_appel
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")


@pytest.mark.parametrize("quand", ["avant_annulez", "entre_annulez_et_gardez", "apres_gardez"])
async def test_l_allergie_dite_n_est_jamais_perdue(essai_de, monkeypatch, quand):
    alertes = _alertes(monkeypatch)
    e1, _ancienne, _court = await premiere_commande(essai_de)
    avant = len(e1.source.prise.recues)
    e2 = await second_appel(e1)
    await retrouver(e2)
    await e2.tour("et une regina normale en plus", ajouter=[REGINA])

    async def rattraper(_delai):
        e2.fiche_de_l_appel["allergie"] = "noix"
        return True

    if quand == "avant_annulez":
        e2.ctx.rattraper = rattraper
    await e2.tour("non, annulez-la", **{CASE_ANNULER: True})
    if quand == "entre_annulez_et_gardez":
        e2.fiche_de_l_appel["allergie"] = "noix"  # le greffier la note sans que la porte soit rappelée
    await _oui(e2)
    await e2.tour("non, gardez-la", **{CASE_GARDER: True})
    if quand == "apres_gardez":
        e2.fiche_de_l_appel["allergie"] = "noix"
    await e2.finir_l_appel()
    envoyees = e2.source.prise.recues[avant:]
    sur_le_ticket = any("noix" in str(x["note"]) for x in envoyees)
    dans_une_alerte = any("noix" in t for _, t in alertes)
    assert sur_le_ticket or dans_une_alerte, (quand, envoyees, alertes)
    assert all("noix" in str(x["note"]) for x in envoyees) or dans_une_alerte, "un ticket est parti sans l'allergie et personne n'est prévenu"


async def test_temoin_sans_allergie_gardez_la_part_comme_avant(essai_de, monkeypatch):
    alertes = _alertes(monkeypatch)
    e1, _ancienne, _court = await premiere_commande(essai_de)
    avant = len(e1.source.prise.recues)
    e2 = await second_appel(e1)
    await retrouver(e2)
    await e2.tour("et une regina normale en plus", ajouter=[REGINA])
    await e2.tour("non, annulez-la", **{CASE_ANNULER: True})
    await _oui(e2)
    await e2.tour("non, gardez-la", **{CASE_GARDER: True})
    await e2.finir_l_appel()
    assert len(e2.source.prise.recues[avant:]) == 1 and not alertes, (e2.source.prise.recues[avant:], alertes)
