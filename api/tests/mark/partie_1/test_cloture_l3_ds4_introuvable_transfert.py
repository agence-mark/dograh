"""[.mark] Clôture du moteur, lot 3 : DS-4 (``20-decisions-sensibles.md``), une commande introuvable après deux essais : le TRANSFERT d'abord, l'alerte en repli (P7, comme R-3).

De bout en bout, la vraie porte, la vraie base, et le vrai OUTIL de transfert (celui que le modèle appelle, le testeur décide si quelqu'un décroche).

- introuvable deux fois : le transfert est possible (fait ``transfert``), l'outil le passe, et si quelqu'un décroche aucune alerte ne part ;
- personne ne décroche : UNE alerte, une seule, celle de la demande non réglée (jamais une seconde « demande à rappeler » pour le même renvoi) ;
- la porte du service (chercher sa commande) fait pareil : elle note la demande à la seconde recherche vaine.

Client « J'appelle pour ma commande, au nom de Karim. » / (deux essais, introuvable) / Agent « Je vous passe le restaurant. » / personne ne décroche : l'alerte part au restaurant.
"""

from __future__ import annotations

import json

from api.services.apres_appel.rappels import CLE_RAPPEL
from api.services.commande import contrat as K
from api.services.commande import porte_du_service
from api.services.equipe.transferts_humains import CLE as CLE_TRANSFERTS
from api.tests.mark.partie_1.test_cloture_l3_v7_suites import _transfert_par_l_outil
from api.tests.mark.partie_1.test_p1f_lot10b_d_prete import NUMERO_DU_RESTAURANT, _enregistreurs, _introuvable_deux_fois
import pytest
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")



async def _introuvable_puis_transfert(essai_de, monkeypatch, decision: str):
    e = await essai_de()
    f = await _introuvable_deux_fois(e, numero_transfert=NUMERO_DU_RESTAURANT)
    assert f["il_manque"] == "rien" and f["transfert"] == "possible", f
    entendu = await _transfert_par_l_outil(e, monkeypatch, decision)
    return e, entendu


async def test_introuvable_deux_fois_le_transfert_est_possible_et_decroche_aucune_alerte(essai_de, monkeypatch):
    """Quelqu'un du restaurant décroche : il a eu la demande en direct, le restaurant n'est pas alerté, aucune demande à rappeler."""
    courriels, textos = _enregistreurs(monkeypatch)
    e, _ = await _introuvable_puis_transfert(essai_de, monkeypatch, "accepte")
    assert [t["issue"] for t in e.fiche_de_l_appel[CLE_TRANSFERTS]] == ["decroche"], e.fiche_de_l_appel
    await e.finir_l_appel()
    assert (courriels, textos) == ([], []), (courriels, textos)
    assert not e.fiche_de_l_appel.get(CLE_RAPPEL), e.fiche_de_l_appel.get(CLE_RAPPEL)


async def test_introuvable_deux_fois_personne_ne_decroche_une_seule_alerte(essai_de, monkeypatch):
    """Personne ne décroche : l'alerte de la demande non réglée part (courriel et SMS, une fois) ; le renvoi raté n'écrit pas en plus une demande à rappeler pour la même chose."""
    courriels, textos = _enregistreurs(monkeypatch)
    e, entendu = await _introuvable_puis_transfert(essai_de, monkeypatch, "refuse")
    assert [t["issue"] for t in e.fiche_de_l_appel[CLE_TRANSFERTS]] != ["decroche"], e.fiche_de_l_appel
    await e.finir_l_appel()
    assert (len(courriels), len(textos)) == (1, 1) and e.ctx.appel["caller_number"] in courriels[0][1], (courriels, textos)
    assert not e.fiche_de_l_appel.get(CLE_RAPPEL), (e.fiche_de_l_appel.get(CLE_RAPPEL), entendu)
    assert "rappel" not in json.dumps(entendu, ensure_ascii=False).lower(), entendu   # le modèle ne promet pas un rappel : l'alerte part au restaurant, sans promesse fausse


async def test_introuvable_sans_numero_de_transfert_l_alerte_part_seule(essai_de, monkeypatch):
    """Pas de transfert réglé : le fait dit ``impossible`` ; l'alerte part à la fin, une seule (comme aujourd'hui)."""
    courriels, textos = _enregistreurs(monkeypatch)
    e = await essai_de()
    f = await _introuvable_deux_fois(e)
    assert f["il_manque"] == "rien" and f["transfert"] == "impossible", f
    await e.finir_l_appel()
    assert (len(courriels), len(textos)) == (1, 1), (courriels, textos)


async def test_la_porte_du_service_note_la_demande_a_la_seconde_recherche_vaine(essai_de, monkeypatch):
    """La fiche du service (chercher sa commande) : deux recherches vaines disent ``rien`` et le fait ``transfert``, notent la demande, et l'alerte part si personne ne décroche."""
    courriels, textos = _enregistreurs(monkeypatch)
    e = await essai_de()
    e.ctx.appel.update(numero_transfert=NUMERO_DU_RESTAURANT, version_du_gabarit=7)
    for _ in range(2):
        e.dit("c'est Zoe, pour ma commande de tout à l'heure")
        r = await porte_du_service.executer_la_fiche_du_service({"retrouver_une_commande_enregistree": {"prenom": "Zoe"}, "a_dire": "x"}, e.ctx)
    texte = json.dumps(r, ensure_ascii=False)
    assert '"il_manque": "rien"' in texte and '"transfert": "possible"' in texte, r
    assert e.fiche_de_l_appel[K.CLE_DEMANDE_NON_REGLEE]["raison"] == "introuvable", e.fiche_de_l_appel
    await e.finir_l_appel()
    assert (len(courriels), len(textos)) == (1, 1), (courriels, textos)
