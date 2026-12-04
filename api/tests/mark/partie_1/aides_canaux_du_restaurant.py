"""[.mark] Clôture du moteur, lot 3, P14 : le décor « le site a allumé SMS et courriel au restaurant ».

Depuis P14 (migration 072), SMS et courriel d'alerte au restaurant sont éteints par défaut. Un test existant qui vise AUTRE CHOSE que ce réglage (l'allergie portée par
l'alerte, la porte de l'alerte, le rejeu, le portail…) et qui lit le courriel ou le SMS au restaurant allume les deux canaux dans son décor (règle 2 : décor, pas attendu).
Le réglage lui-même est prouvé par ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
"""

from __future__ import annotations

import pytest

from api.services.restauration.caisse import envoi_caisse as EC
from api.services.restauration.envois_et_sms import secours as SEC


def allumer_sms_et_courriel(monkeypatch) -> None:
    """Le site a allumé SMS et courriel au restaurant (``resto_reglage.sms_au_restaurant`` et ``courriel_au_restaurant`` vrais), pour toute alerte de ce test."""

    async def allumes(_connexion, _etablissement_id):
        return {"sms": True, "courriel": True}

    monkeypatch.setattr(SEC, "canaux_du_restaurant", allumes)
    monkeypatch.setattr(EC, "canaux_du_restaurant", allumes)


@pytest.fixture
def sms_et_courriel_allumes(monkeypatch):
    """Le décor P14 en fixture : ``pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")`` dans un fichier dont tous les tests visent autre chose que le réglage."""
    allumer_sms_et_courriel(monkeypatch)
