"""[.mark] Clôture lot 3, A-3 suite 2 (03-envoi-et-alertes § A et B, ligne « allergie_non_transmise (base illisible) » ; INV-24 ; 99-a-valider A-3 ; décision du coordinateur du 03/12 18 h 58).

La base répond à la connexion, puis une lecture ou une écriture lève : c'est la même panne que « base illisible ». L'alerte part au restaurant ET à .mark (portée « tous »), UNE fois
(même clé que la panne à la connexion), et plus rien n'est avalé au journal seul.

Ex. Client « Mon fils est allergique aux noix. » / la base répond à la connexion puis tombe / le restaurant reçoit « allergie non transmise », et .mark aussi, une seule fois.
"""

from __future__ import annotations

from typing import Any

import pytest

from api.services.apres_appel import notification
from api.services.restauration.caisse import demande_non_reglee as DNR


class _Connexion:
    def transaction(self):
        class _T:
            async def __aenter__(self_):
                return None

            async def __aexit__(self_, *_):
                return False

        return _T()

    async def close(self) -> None:
        return None


def _decor(monkeypatch) -> list[tuple[Any, str]]:
    appels: list[tuple[Any, str]] = []
    prises: set[str] = set()

    async def notifier(organisation, _sujet, _texte, *, portee: str = "tous"):
        appels.append((organisation, portee))
        return ["quelqu-un@essai.test"]

    async def une_fois(cle):
        if cle in prises:
            return False
        prises.add(cle)
        return True

    async def oublier(cle):
        prises.discard(cle)

    async def connexion(*_a, **_k):
        return _Connexion()

    monkeypatch.setattr(notification, "notifier", notifier)
    monkeypatch.setattr(DNR, "une_seule_fois", une_fois)
    monkeypatch.setattr(DNR, "oublier_une_fois", oublier)
    monkeypatch.setattr(DNR, "_se_connecter", connexion)
    return appels


def _fiche_allergie() -> dict:
    return {DNR.contrat.CLE_PRETE_RETROUVEE: {"numero": "n-1", "numero_court": "L12", "telephone": "+33611111111", "etablissement_id": 1}, "allergie": "noix"}


async def _tombe(*_a, **_k):
    raise OSError("la base est tombée")


@pytest.mark.asyncio
async def test_base_qui_leve_a_la_lecture_des_sites_previent_le_restaurant_et_mark_une_fois(monkeypatch):
    appels = _decor(monkeypatch)
    monkeypatch.setattr(DNR.liaison_db, "ids_des_sites", _tombe)
    await DNR.alerter_la_demande_non_reglee(7, "appel-1", _fiche_allergie())
    await DNR.alerter_la_demande_non_reglee(7, "appel-1", _fiche_allergie())  # la fin rejouée
    assert appels == [(7, "tous")], appels


@pytest.mark.asyncio
async def test_base_qui_leve_a_la_pose_de_la_marque_previent_le_restaurant_et_mark_une_fois(monkeypatch):
    appels = _decor(monkeypatch)

    async def sites(*_a, **_k):
        return [1]

    async def etat(*_a, **_k):
        return "prete"

    async def aucune(*_a, **_k):
        return []

    monkeypatch.setattr(DNR.liaison_db, "ids_des_sites", sites)
    monkeypatch.setattr(DNR.liaison_db, "etat_de_la_commande", etat)
    monkeypatch.setattr(DNR.liaison_db, "allergies_deja_alertees", aucune)
    monkeypatch.setattr(DNR.liaison_db, "marquer_l_allergie_alertee", _tombe)
    await DNR.alerter_la_demande_non_reglee(7, "appel-1", _fiche_allergie())
    await DNR.alerter_la_demande_non_reglee(7, "appel-1", _fiche_allergie())
    assert appels == [(7, "tous")], appels


@pytest.mark.asyncio
async def test_demande_non_reglee_base_qui_leve_a_la_lecture_des_sites_previent_une_fois(monkeypatch):
    """La famille : la demande non réglée, même chemin, même panne : le courriel « panne de base » part, une fois."""
    appels = _decor(monkeypatch)
    monkeypatch.setattr(DNR.liaison_db, "ids_des_sites", _tombe)
    fiche = {DNR.contrat.CLE_DEMANDE_NON_REGLEE: {"raison": "introuvable", "etablissement_id": 1, "telephone": "+33611111111", "le": None}}
    await DNR.alerter_la_demande_non_reglee(7, "appel-2", fiche)
    await DNR.alerter_la_demande_non_reglee(7, "appel-2", fiche)
    assert len(appels) == 1 and appels[0][0] == 7, appels
