"""[.mark] Essai au clavier au Labo : la fiche de la commande n'est jamais simulée dans l'organisation Labo, même quand l'établissement est lié à un vrai HubRise.

``source_commande.sans_tiers`` (lu par le connecteur « Commande » et par la lecture de la commande) : Labo = compte d'essai (vrai, sans même ouvrir la base) ;
hors Labo, prise absente ou portail = faux (B42), sinon ce que dit la prise. Aucune base : la prise et la garde sont simulées.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace

import pytest

from api.services.restauration import source_commande
from api.services.restauration.appel_et_memoire import memoire_de_l_appel
from api.services.restauration.caisse.caisse_demo import garde
from api.services.restauration.caisse.prises import prise as prises


def _poser(monkeypatch, *, labo: bool, prise) -> list[str]:
    ouvertures: list[str] = []

    async def est_labo(organization_id):
        return labo

    @asynccontextmanager
    async def geste(ctx):
        ouvertures.append("base")
        yield object(), SimpleNamespace(etablissement_id=3, nom_base="b")

    async def la_prise(contexte):
        return prise

    monkeypatch.setattr(garde, "organisation_est_labo", est_labo)
    monkeypatch.setattr(memoire_de_l_appel, "geste", geste)
    monkeypatch.setattr(prises, "prise_de_l_etablissement", la_prise)
    return ouvertures


CTX = SimpleNamespace(organization_id=1)
HUBRISE_REEL = SimpleNamespace(nom="hubrise", sans_tiers=False)


@pytest.mark.asyncio
async def test_au_labo_une_vraie_liaison_hubrise_est_un_compte_d_essai(monkeypatch):
    ouvertures = _poser(monkeypatch, labo=True, prise=HUBRISE_REEL)
    assert await source_commande.sans_tiers(CTX) is True
    assert ouvertures == []  # le Labo se lit d'abord : la base n'est pas ouverte pour rien


@pytest.mark.asyncio
async def test_hors_labo_une_vraie_liaison_hubrise_n_est_pas_simulee(monkeypatch):
    _poser(monkeypatch, labo=False, prise=HUBRISE_REEL)
    assert await source_commande.sans_tiers(CTX) is False


@pytest.mark.asyncio
async def test_hors_labo_la_prise_du_portail_reste_simulee_B42(monkeypatch):
    _poser(monkeypatch, labo=False, prise=SimpleNamespace(nom=prises.PrisePortail.nom, sans_tiers=False))
    assert await source_commande.sans_tiers(CTX) is False
    _poser(monkeypatch, labo=False, prise=None)
    assert await source_commande.sans_tiers(CTX) is False
