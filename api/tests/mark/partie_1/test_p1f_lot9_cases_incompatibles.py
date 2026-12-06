"""[.mark] Plan final Partie 1, lot 9b, E9b-5 : des cases qui posent deux questions à la fois → ``ARGUMENT_INVALIDE`` et le fait ``cases_incompatibles``,
aucune phrase, aucune priorité cachée. Les paires de la fiche, plus toute autre paire de cases de recherche (``a_eviter``+``regime``, ``la_liste``+``a_eviter``) :
le code ne choisit jamais l'une en taisant l'autre.

Client « Une pizza avec du jambon, c'est la Reine ? » / ``lire(contient="jambon", article="Reine")`` / ``{"cases_incompatibles":["contient","article"]}`` :
le modèle refait l'appel, sans question de plus au client.
"""

from __future__ import annotations

import pytest

from api.tests.mark.partie_1.aides_lot9 import carte, fiche_de, lire

FICHES = {"Reine": fiche_de("Reine", signalements=["lait"], ingredients=["jambon"])}


@pytest.mark.parametrize("cases, attendues", [
    ({"contient": "jambon", "article": "Reine"}, ["contient", "article"]),
    ({"contient": "jambon", "a_eviter": "lait"}, ["contient", "a_eviter"]),
    ({"contient": "jambon", "la_liste": True}, ["contient", "la_liste"]),
    ({"regime": "halal", "la_liste": True, "article": "Reine"}, ["regime", "la_liste"]),
    ({"regime": "halal", "a_eviter": "lait"}, ["a_eviter", "regime"]),
    ({"a_eviter": "lait", "la_liste": True, "article": "Reine"}, ["a_eviter", "la_liste"]),
])
async def test_des_cases_incompatibles_rendent_le_fait_et_aucune_phrase(cases, attendues):
    r = await lire(carte(FICHES), sujet="allergenes", **cases)
    assert r["resultats"][0]["statut_du_module"] == "ARGUMENT_INVALIDE"
    assert r["faits"] == {"cases_incompatibles": attendues} and "a_faire" not in r and r.get("texte") in (None, "")
