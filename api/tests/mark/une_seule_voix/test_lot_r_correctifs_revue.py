"""[.mark] Une seule voix, lot R : les correctifs de la revue Fable (points 1 à 8). Fonctions pures, sans base, sans modèle.

Plan : Labo-agent-vocal/plans/une-seule-voix/lot-e/2026-12-08-plan-lot-e-lecture-sure.md. Esprit : zéro faux sûr, dans le doute on tait, sauf l'allergie
(on penche vers l'alerte). Chaque test est vu rouge sur ``5b4110ca4`` avant le correctif.
"""

from __future__ import annotations

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pytest

from api.tests.mark.une_seule_voix.test_lot_e_souffle import FauxClient, recherche_fausse  # noqa: F401

MAINTENANT = datetime(2026, 12, 8, 15, 0, tzinfo=ZoneInfo("Europe/Paris"))  # un mardi
SAMEDI, DIMANCHE = date(2026, 12, 12), date(2026, 12, 13)

# --------------------------------------------------------------------------- R1 : « plutôt que » garde ce qui précède

CAS_PLUTOT_QUE_JOUR = [
    ("samedi plutôt que dimanche", SAMEDI),
    ("dimanche plutôt qu'samedi", DIMANCHE),
    ("samedi 20h plutôt que 19h", SAMEDI),
]


@pytest.mark.parametrize("phrase, attendu", CAS_PLUTOT_QUE_JOUR)
def test_r1_plutot_que_jour(phrase, attendu):
    from api.db.bases_clients.dates_futures import RETENU, resoudre_une_date

    r = resoudre_une_date(phrase, MAINTENANT)
    assert (r.statut, r.jour) == (RETENU, attendu), phrase


def test_r1_plutot_que_heure():
    from api.db.bases_clients.dates_futures import resoudre_l_heure

    assert resoudre_l_heure("samedi 20h plutôt que 19h").heure == time(20, 0)


@pytest.mark.parametrize("phrase, attendu", [("samedi plutôt que dimanche", "annule"), ("dimanche plutôt que samedi", "dit")])
def test_r1_plutot_que_etiquette(phrase, attendu):
    from api.services import contexte_de_la_parole as c

    plat = c._plat(phrase)
    i = plat.find("dimanche" if attendu == "dit" else "dimanche")
    if phrase.startswith("samedi"):
        assert c.etiquette(phrase, plat.find("samedi"), plat.find("samedi") + 6) == "dit"
        assert c.etiquette(phrase, i, i + 8) == "annule"
    else:
        assert c.etiquette(phrase, 0, 8) == "dit"
        j = plat.find("samedi")
        assert c.etiquette(phrase, j, j + 6) == "annule"


@pytest.mark.parametrize(
    "phrase, attendu",
    [
        ("une regina plutôt qu'une calzone", ["1 × Regina"]),
        ("une regina plutôt que la calzone", ["1 × Regina"]),
        ("une calzone plutôt qu'une regina", ["1 × Calzone"]),
        ("une regina ou plutôt une calzone", ["1 × Calzone"]),  # « ou plutôt » reste une correction
    ],
)
async def test_r1_plutot_que_plats(recherche_fausse, phrase, attendu):  # noqa: F811
    from api.services.commande import souffle

    assert await souffle._plats(FauxClient(), None, phrase, "livraison") == attendu
