"""[.mark] Audit final, décision F-a (02/12) : une ligne ``retenue`` jamais envoyée que le client a annulée EN CONFIRMANT (« Oui ») passe à ``annulee`` SANS alerte (le restaurant ne
l'a jamais reçue). L'alerte « accord retiré » (D1-18) reste pour l'autre sens : accord retiré sans annulation confirmée ; si elle ne parvient à personne, la ligne reste ``retenue``.

Les deux sens se séparent par une donnée qui existe déjà : le numéro gardé dans la fiche (``CLE_ANNULATION_A_REFAIRE``, écrit par ``tenter_l_annulation`` quand la base tombe au « oui »,
lu par ``refaire_l_annulation``, les crochets et, depuis F-a, la fin d'appel et le filet) ; la marque ``accord_retire_le`` de la ligne dit seulement « accord retiré ».
"""

from __future__ import annotations

from api.tests.mark.partie_1.test_p1f_correctifs_audit_final_f1_version_remplacee import _alertes_recues
from api.tests.mark.partie_1.test_p1f_correctifs_c1_accord_retire import _accord_retire
from api.tests.mark.partie_1.test_p1f_t37_annulation_base_en_panne import _enregistree, _lignes, _oui_pendant_la_panne
import pytest
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")


async def test_annulation_confirmee_puis_raccroche_annulee_sans_alerte(essai_de, monkeypatch):
    alertes = _alertes_recues(monkeypatch)
    e, numero = await _enregistree(essai_de)
    await _oui_pendant_la_panne(e, monkeypatch)
    await e.finir_l_appel()
    assert e.source.prise.recues == [] and await _lignes(e) == [(numero, "annulee")], (e.source.prise.recues, await _lignes(e))
    assert alertes == [], alertes


async def test_accord_retire_sans_annulation_confirmee_personne_prevenu_la_ligne_reste_retenue_puis_alerte_au_passage_suivant(essai_de, monkeypatch):
    from api.services.apres_appel import notification

    e = await _accord_retire(essai_de)
    await e.monde.c.execute("DELETE FROM mark.resto_commande WHERE appel_id = $1", str(e.ctx.run_id))
    await e.monde.c.execute(  # l'annulation n'a pas abouti : la ligne reste « retenue », marquée « accord retiré », sans annulation confirmée dans la fiche
        "INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, appel_id, accord_retire_le, accord_donne_le) "  # décor (clôture lot 1) : l'horloge que le statut exige (063)
        "VALUES (gen_random_uuid(), 'X2', $1, 'emporter', 0, 'retenue', $2, now(), now())",
        e.monde.a, str(e.ctx.run_id))
    destinataires: list[list[str]] = [[]]
    vues: list[tuple[str, str]] = []

    async def notifier(_organisation, sujet, texte, *, portee: str = "tous"):  # A-3 : le secours dit sa portée (décor)
        vues.append((sujet, texte))
        return destinataires[0]

    monkeypatch.setattr(notification, "notifier", notifier)
    await e.finir_l_appel()
    # Règle 2, décision du coordinateur du 03/12 (R-G de la fiche 6, A-1 ; 03-envoi-et-alertes § B : « parti » = au moins écrite au portail) : sans adresse, l'alerte
    # « accord retiré » est écrite au portail (courriel raté lisible) : partie ; la ligne est annulée (jamais envoyée) et la fin rejouée ne la redit pas
    assert [s for _, s in await _lignes(e)] == ["annulee"] and e.source.prise.recues == [], (await _lignes(e), e.source.prise.recues)
    assert await e.monde.c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE raison = 'accord_retire' AND appel_id = $1 AND courriel = 'rate' AND reprendre_le IS NULL",
                                    str(e.ctx.run_id)) == 1
    destinataires[0] = ["restaurant@essai.test"]
    await e.finir_l_appel()
    assert [s for _, s in await _lignes(e)] == ["annulee"] and e.source.prise.recues == [], (await _lignes(e), e.source.prise.recues)
    assert len(vues) == 1 and "accord" in vues[-1][0].lower(), vues
