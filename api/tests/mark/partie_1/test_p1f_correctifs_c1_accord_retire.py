"""[.mark] Correctifs C1 (01/12), point 14 de l'audit complet de Pierre : un accord retiré puis raccroché alerte le restaurant UNE fois (piège 37).

Client « Un gâteau aux noix. » / « Oui. » / « Ah, je suis allergique aux noix. » (l'accord est retiré, la commande rouverte) / raccroche / avant : la ligne est annulée en silence, le
restaurant ne sait rien d'une commande que le client croit prise / après : UNE alerte « accord retiré », la ligne reste annulée, rejouer la fin n'alerte pas deux fois.
"""

from __future__ import annotations

from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.aides_briques import brique
from api.tests.mark.partie_1.test_p1f_lot10b_c_audit_fable import _alertes
import pytest
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")


async def _accord_retire(essai_de):
    e = await brique(essai_de, "INF6")
    await e.tour("un gâteau aux noix", ajouter=[{"article": "gâteau aux noix", "quantite": 1}])
    await AC.refuser_la_proposition(e)
    await AC.jusqu_a_l_enregistrement(e, prenom="Léa", telephone="0612345678")

    async def rattraper(_delai):
        e.fiche_de_l_appel["allergie"] = "noix"
        return True

    e.ctx.rattraper = rattraper
    await e.tour("ah, je suis allergique aux noix")
    return e


async def test_accord_retire_puis_raccroche_alerte_une_fois(essai_de, monkeypatch):
    alertes = _alertes(monkeypatch)
    e = await _accord_retire(essai_de)
    assert e.p["etape"] != "enregistree", e.p["etape"]
    await e.finir_l_appel()
    assert e.source.prise.recues == [], "le retrait reste : rien ne part"
    assert len(alertes) == 1 and "accord" in alertes[0][0].lower(), alertes
    await e.finir_l_appel()  # la fin rejouée n'alerte pas deux fois
    assert len(alertes) == 1, alertes


async def test_temoin_commande_ordinaire_sans_retrait_part_sans_alerte(essai_de, monkeypatch):
    alertes = _alertes(monkeypatch)
    e = await brique(essai_de, "INF6")
    await e.tour("un gâteau aux noix", ajouter=[{"article": "gâteau aux noix", "quantite": 1}])
    await AC.refuser_la_proposition(e)
    await AC.jusqu_a_l_enregistrement(e, prenom="Léa", telephone="0612345678")
    await e.finir_l_appel()
    assert len(e.source.prise.recues) == 1 and not alertes, (e.source.prise.recues, alertes)


def test_inventaire_la_fin_et_le_filet_jouent_la_meme_porte_de_l_accord_retire():
    """C1-b, piège 37 : l'alerte d'un accord retiré n'a qu'une définition (``alerter_l_accord_retire``) ; la fin de l'appel (``envoyer_les_commandes_retenues``) et le filet (``rattrapage``) la
    jouent toutes les deux, aucun des deux ne refait la marque à la main."""
    from pathlib import Path

    racine = Path(__file__).resolve().parents[3] / "services" / "restauration" / "caisse"
    fin, filet = (racine / "envoi_a_la_fin.py").read_text(encoding="utf-8"), (racine / "rattrapage.py").read_text(encoding="utf-8")
    assert fin.count("async def alerter_l_accord_retire(") == 1 and filet.count("async def alerter_l_accord_retire(") == 0
    assert "await alerter_l_accord_retire(" in fin and "await alerter_l_accord_retire(" in filet
    assert "RAISON_ACCORD_RETIRE" not in filet  # le filet ne pose aucune marque lui-même : une seule porte
