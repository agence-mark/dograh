"""[.mark] Correctifs D1 (02/12), point 16 de l'audit complet de Pierre : la clé « déjà exécutée » d'une fiche est retirée quand son exécution LÈVE (commande et réservation).

Ex. Client « À emporter » : la base tombe en panne en plein tour, l'outil dit l'échec, le modèle rejoue la MÊME fiche dans le même tour.
Avant : « déjà fait » (rien n'a été fait) ; après : la fiche est rejouée et prise.
"""

from __future__ import annotations

from api.services.commande import porte as PORTE_COMMANDE
from api.services.reservation import porte as PORTE_RESERVATION
from api.tests.mark.partie_1.porte_essai_reservation import EssaiReservation
from api.tests.mark import test_restauration_reservation as _TEST_RESTAURATION_RESERVATION
salle = _TEST_RESTAURATION_RESERVATION.salle


def _deja_fait(retour: dict) -> bool:
    return bool((retour.get("faits") or {}).get("deja_fait"))


async def _jusqu_a_la_panne(e, appels, **cases) -> None:
    """L'outil attrape la panne et dit l'échec (``porte.executer``) : la fiche a levé une fois, rien n'est fait."""
    retour = await e.fiche(**cases)
    assert appels == [1] and not _deja_fait(retour), (appels, retour)


async def test_commande_une_fiche_qui_leve_est_rejouee_dans_le_meme_tour(essai_de, monkeypatch):
    e = await essai_de("casa-italia")
    e.dit("à emporter")
    vrai = PORTE_COMMANDE.poser_le_mode
    appels = []

    async def tombe_une_fois(*a, **k):
        appels.append(1)
        if len(appels) == 1:
            raise RuntimeError("panne de base")
        return await vrai(*a, **k)

    monkeypatch.setattr(PORTE_COMMANDE, "poser_le_mode", tombe_une_fois)
    await _jusqu_a_la_panne(e, appels, mode_de_retrait="emporter")
    retour = await e.fiche(mode_de_retrait="emporter")
    assert not _deja_fait(retour), retour
    assert e.p.get("mode") == "emporter", e.p.get("mode")


async def test_commande_temoin_une_fiche_qui_reussit_rejouee_reste_deja_faite(essai_de):
    e = await essai_de("casa-italia")
    e.dit("à emporter")
    await e.fiche(mode_de_retrait="emporter")
    assert _deja_fait(await e.fiche(mode_de_retrait="emporter"))


async def test_reservation_une_fiche_qui_leve_est_rejouee_dans_le_meme_tour(salle, monkeypatch):
    e = EssaiReservation(salle, monkeypatch)
    e.dit("une table pour deux, samedi vingt heures, Alice")
    vrai = PORTE_RESERVATION._reserver
    appels = []

    async def tombe_une_fois(*a, **k):
        appels.append(1)
        if len(appels) == 1:
            raise RuntimeError("panne de base")
        return await vrai(*a, **k)

    monkeypatch.setattr(PORTE_RESERVATION, "_reserver", tombe_une_fois)
    cases = {"nom": "Alice", "personnes": 2}
    await _jusqu_a_la_panne(e, appels, **cases)
    retour = await e.fiche(**cases)
    assert not _deja_fait(retour), retour
