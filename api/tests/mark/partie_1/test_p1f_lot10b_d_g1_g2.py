"""[.mark] Tranche 10B-d, deux défauts graves de l'audit : G1 (fausse allergie « aucune » à la cuisine) et G2 (case des lignes élargie sur une commande qui n'est pas prête).

Sans modèle ni tiers : la vraie porte, la vraie base, la prise d'essai ; courriels et SMS recueillis par les enregistreurs de ``test_p1f_lot10b_d_prete``.
Le code donne les faits et bloque ; le modèle dit les mots.

Ex. G1 : le greffier écrit « aucune » dans la fiche, la prête est retrouvée : la cuisine ne reçoit rien (jamais « ALLERGIE aucune »).
Ex. G2 : « Où en est ma commande ? Mettez-en cinq. » sur une commande pas prête : « mettez-en cinq » vise une ligne jamais lue, rien ne change.
"""

from __future__ import annotations

import pytest

from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import faits, ligne, lignes_de_l_appel, premiere_commande, raisons, retrouver, second_appel
from api.tests.mark.partie_1.test_p1f_lot10b_d_prete import NUMERO_DU_RESTAURANT, _enregistreurs, _prete
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")

# --------------------------------------------------------------------------- G1 : « aucune » n'est jamais une allergie


async def test_g1_fiche_aucune_sur_une_prete_retrouvee_n_alerte_pas(essai_de, monkeypatch):
    courriels, textos = _enregistreurs(monkeypatch)
    e, _, _ = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    await retrouver(e)
    e.fiche_de_l_appel["allergie"] = "aucune"
    await e.finir_l_appel()
    assert (courriels, textos) == ([], []), (courriels, textos)


@pytest.mark.parametrize("ecriture", ["aucune", "Aucune", " AUCUNE "])
async def test_g1_aucune_dans_le_panier_et_la_fiche_n_alerte_pas(essai_de, monkeypatch, ecriture):
    from api.services.commande.moteur.socle import CLE_NOTES_DU_GREFFIER

    courriels, textos = _enregistreurs(monkeypatch)
    e, _, _ = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    await retrouver(e)
    e.p[CLE_NOTES_DU_GREFFIER] = {"allergie": ecriture}
    e.fiche_de_l_appel["allergie"] = ecriture
    await e.finir_l_appel()
    assert (courriels, textos) == ([], []), (courriels, textos)


async def test_g1_temoin_noix_dans_la_fiche_alerte_une_fois(essai_de, monkeypatch):
    courriels, textos = _enregistreurs(monkeypatch)
    e, _, court = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    await retrouver(e)
    e.fiche_de_l_appel["allergie"] = "noix"
    await e.finir_l_appel()
    assert (len(courriels), len(textos)) == (1, 1), (courriels, textos)
    assert "noix" in courriels[0][1] and court in courriels[0][1] and "noix" in textos[0], (courriels, textos)


# --------------------------------------------------------------------------- G2 : les cases des lignes ne s'élargissent que sur une commande prête


@pytest.mark.parametrize("case,valeur,parole", [("changer_quantite", [{"ligne": 1, "quantite": 5}], "mettez-en cinq"), ("retirer_article", [1], "enlevez la ligne 1")])
async def test_g2_commande_pas_prete_la_case_des_lignes_est_sans_objet(essai_de, case, valeur, parole):
    """Retrouvée mais pas prête : la case des lignes dite avec la recherche est ``case_sans_objet`` (comme avant R1) ; rien ne change en base ni en caisse."""
    e1, numero, _ = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    avant = await ligne(e2, numero)
    recues = len(e1.source.prise.recues)
    r = await retrouver(e2, **{case: valeur}, _parole=parole)
    assert faits(r, "retrouver_une_commande_enregistree")["ou_en_est"] != "prete", r
    assert "case_sans_objet" in raisons(r), (case, raisons(r), r)
    assert await ligne(e2, numero) == avant and await lignes_de_l_appel(e2) == [], case
    assert len(e1.source.prise.recues) == recues, e1.source.prise.recues
    await e2.finir_l_appel()
    assert len(e1.source.prise.recues) == recues, e1.source.prise.recues


async def test_g2_commande_introuvable_comme_avant_r1(essai_de):
    """Rien de retrouvé : la case des lignes reste ``case_sans_objet`` ; rien n'est changé."""
    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import K

    e1, numero, _ = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    avant = await ligne(e2, numero)
    r = await e2.tour("pour la commande de Zoé, mettez-en cinq", **{K.CASE_RETROUVER: {"prenom": "Zoé"}, "changer_quantite": [{"ligne": 1, "quantite": 5}]})
    assert "case_sans_objet" in raisons(r), (raisons(r), r)
    assert await ligne(e2, numero) == avant and await lignes_de_l_appel(e2) == []
