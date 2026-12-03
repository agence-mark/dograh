"""[.mark] Clôture lot 3, RE-10 / INV-54 (``98-invariants.md``) : un appel = une ligne au portail, après-appel éteint ou non.

Témoins : après-appel éteint, base rattachée -> la ligne seule (jamais synthèse ni courriel) ; essai de l'écran Dograh -> aucune ligne ;
agent sans base -> rien ; après-appel allumé -> inchangé.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from api.schemas.apres_appel import ApresAppelAgent
from api.services.apres_appel import chaine


def _run(mode="twilio"):
    return SimpleNamespace(gathered_context={}, initial_context={}, mode=mode, annotations={})


@pytest.fixture
def avec_base(monkeypatch):
    async def une_base(organization_id):
        return "base_du_client"

    monkeypatch.setattr(chaine, "nom_de_la_base", une_base)


@pytest.fixture
def sans_base(monkeypatch):
    async def aucune(organization_id):
        return None

    monkeypatch.setattr(chaine, "nom_de_la_base", aucune)


@pytest.mark.asyncio
async def test_apres_appel_eteint_la_ligne_seule_ni_synthese_ni_courriel(avec_base):
    agent = ApresAppelAgent(actif=False, synthese=True, mail=True)
    assert await chaine._etapes_a_jouer(_run(), 1, agent) == ["ecriture"]


@pytest.mark.asyncio
async def test_un_essai_de_l_ecran_n_ecrit_aucune_ligne(avec_base):
    agent = ApresAppelAgent(actif=False)
    assert await chaine._etapes_a_jouer(_run(mode="webrtc"), 1, agent) == []


@pytest.mark.asyncio
async def test_un_agent_sans_base_n_ecrit_rien(sans_base):
    assert await chaine._etapes_a_jouer(_run(), 1, ApresAppelAgent(actif=False)) == []


@pytest.mark.asyncio
async def test_apres_appel_allume_inchange(avec_base):
    agent = ApresAppelAgent(actif=True, synthese=True, mail=False)
    assert await chaine._etapes_a_jouer(_run(), 1, agent) == ["ecriture", "synthese"]
