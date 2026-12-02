"""[.mark] Correctifs D1 (02/12), point 16 de l'audit complet de Pierre : la clé « déjà exécutée » d'une fiche est retirée quand son exécution LÈVE (commande et réservation).

Ex. Client « À emporter » : la base tombe en panne en plein tour, l'outil dit l'échec, le modèle rejoue la MÊME fiche dans le même tour.
Avant : « déjà fait » (rien n'a été fait) ; après : la fiche est rejouée et prise.
"""

from __future__ import annotations

import asyncio

import pytest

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


def _quantite(e) -> int:
    return sum(int(l.get("quantite") or 0) for l in e.p["lignes"])


async def test_g1_commande_une_fiche_rejouee_apres_une_panne_n_ajoute_pas_l_article_deux_fois(essai_de, monkeypatch):
    """Client « Une margherita à emporter. » : l'article est pris, le mode plante, le modèle rejoue la même fiche : l'article reste à 1 et le mode est posé."""
    e = await essai_de("casa-italia")
    e.dit("une margherita à emporter")
    vrai = PORTE_COMMANDE.poser_le_mode
    appels = []

    async def tombe_une_fois(*a, **k):
        appels.append(1)
        if len(appels) == 1:
            raise RuntimeError("panne de base")
        return await vrai(*a, **k)

    monkeypatch.setattr(PORTE_COMMANDE, "poser_le_mode", tombe_une_fois)
    cases = {"ajouter": [{"article": "margherita", "quantite": 1, "variante": "Normale"}], "mode_de_retrait": "emporter"}
    await e.fiche(**cases)
    assert appels == [1], appels
    await e.fiche(**cases)
    assert _quantite(e) == 1 and e.p.get("mode") == "emporter", (e.p["lignes"], e.p.get("mode"))


async def test_delai_commande_une_fiche_coupee_par_le_delai_est_rejouee_et_l_annulation_est_relevee(essai_de, monkeypatch):
    """Un outil coupé par ``wait_for`` lève une annulation, pas une ``Exception`` : la clé sort aussi, l'annulation est relevée (jamais avalée)."""
    e = await essai_de("casa-italia")
    e.dit("à emporter")
    vrai = PORTE_COMMANDE.poser_le_mode
    appels = []

    async def coupee_une_fois(*a, **k):
        appels.append(1)
        if len(appels) == 1:
            raise asyncio.CancelledError()
        return await vrai(*a, **k)

    monkeypatch.setattr(PORTE_COMMANDE, "poser_le_mode", coupee_une_fois)
    with pytest.raises(asyncio.CancelledError):
        await e.fiche(mode_de_retrait="emporter")
    retour = await e.fiche(mode_de_retrait="emporter")
    assert not _deja_fait(retour) and e.p.get("mode") == "emporter", retour


async def test_g2_reservation_la_cle_retiree_est_celle_de_la_fiche_sans_la_case_ecartee(salle, monkeypatch):
    """Une case sans objet (``annuler_une_reservation_enregistree`` : faux) est écartée AVANT la clé : la clé retirée est celle de la fiche réduite, la rejouée s'exécute."""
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
    cases = {"nom": "Alice", "personnes": 2, "annuler_une_reservation_enregistree": False}
    await _jusqu_a_la_panne(e, appels, **cases)
    retour = await e.fiche(**cases)
    assert len(appels) == 2 and not _deja_fait(retour), (appels, retour)
