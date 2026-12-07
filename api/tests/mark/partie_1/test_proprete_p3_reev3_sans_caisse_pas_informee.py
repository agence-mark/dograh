"""[.mark] Lot propreté P3, R-EV3 (reco validée par Evan, 99-a-valider.md : « sans caisse, l'annulation est notée dite, mais `caisse_informee` reste faux »).

Depuis le point 10 de l'audit de Pierre (30/11), annuler une commande d'un établissement SANS caisse reliée répondait ``caisse_informee = vrai`` : la prise ``portail`` dit « reçue »
et le restaurant pouvait croire sa caisse prévenue. Attendu : l'annulation est notée dite (pas de nouvel essai, pas d'alerte au restaurant), mais ``dire_l_annulation`` rend faux.

Exemple : Client « Une pizza » annulée depuis le portail, le restaurant n'a pas de caisse reliée : la commande est annulée, rien à rejouer, ``caisse_informee`` = faux.

| Test | Ce qu'il prouve |
|---|---|
| ``test_sans_caisse_reliee_l_annulation_est_notee_dite_mais_la_caisse_n_est_pas_informee`` | prise ``portail`` : rend faux, la marque « à dire » est levée, aucun essai compté, aucune alerte |
| ``test_une_vraie_caisse_informee_rend_vrai`` | témoin : une prise de caisse qui reçoit l'annulation rend vrai |
"""

from __future__ import annotations

import pytest

from api.db.bases_clients import restauration_liaison as liaison_db
from api.services.restauration.caisse import annulation_caisse as AC
from api.services.restauration.caisse.prises.prise import PrisePortail
from api.tests.mark.test_restauration_statut_portail import PriseTest


@pytest.fixture
def journal(monkeypatch):
    vu = {"gardee": 0, "dite": 0, "essais": 0, "alertes": 0}

    async def garder(*_a, **_k):
        vu["gardee"] += 1
        return True

    async def dite(*_a, **_k):
        vu["dite"] += 1

    async def essai(*_a, **_k):
        vu["essais"] += 1
        return 1

    async def ref(*_a, **_k):
        return None

    async def alerte(*_a, **_k):
        vu["alertes"] += 1
        return True

    monkeypatch.setattr(liaison_db, "garder_l_annulation_a_dire", garder)
    monkeypatch.setattr(liaison_db, "annulation_dite_a_la_caisse", dite)
    monkeypatch.setattr(liaison_db, "compter_un_essai_d_annulation", essai)
    monkeypatch.setattr(liaison_db, "ref_de_la_commande_de_la_caisse", ref)
    monkeypatch.setattr(AC, "marquer_puis_alerter", alerte)
    return vu


async def test_sans_caisse_reliee_l_annulation_est_notee_dite_mais_la_caisse_n_est_pas_informee(journal):
    assert await AC.dire_l_annulation(object(), 7, 1, PrisePortail(), "n-1") is False
    assert journal == {"gardee": 1, "dite": 1, "essais": 0, "alertes": 0}, journal


async def test_une_vraie_caisse_informee_rend_vrai(journal):
    assert await AC.dire_l_annulation(object(), 7, 1, PriseTest(), "n-1") is True
    assert journal["dite"] == 1 and journal["essais"] == 0 and journal["alertes"] == 0, journal
