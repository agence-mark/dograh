"""[.mark] Lot 4, Q-N25 (coordinateur, 06/12, appliquée en attendant Evan) : une durée dite sans unité collée ou en approximation vient d'un fait du code.
Client « C'est long ? » / Agent « Comptez trente minutes. » (jamais « une vingtaine » ni « vingt si ça va vite », avec un fait à 30).

| Test | Ce qu'il prouve |
|---|---|
| ``test_une_duree_approchee_ou_conditionnelle_est_retenue`` | « vingt si ça va vite », « trente minutes, vingt si ça va vite », « une vingtaine de minutes » : retenues avec un fait à 30 |
| ``test_une_phrase_juste_passe`` | garde : « deux pizzas, trente minutes », « trente minutes », « si vous voulez », une quantité dite par le client : jamais bloquées |
"""

from __future__ import annotations

import pytest

from api.services.actions_communes.barriere_des_chiffres import chiffre_dans_la_phrase

PAROLES = ["C'est long ?"]
FAITS = {"delai_minutes": 30}


@pytest.mark.parametrize(
    "phrase",
    [
        "Comptez vingt si ça va vite.",
        "Comptez trente minutes, vingt si ça va vite.",
        "Comptez une vingtaine de minutes.",
        "Comptez une trentaine de minutes.",
        "Comptez une dizaine de minutes, voire plus.",
    ],
)
def test_une_duree_approchee_ou_conditionnelle_est_retenue(phrase):
    assert chiffre_dans_la_phrase(phrase, paroles=PAROLES, faits=FAITS), phrase


@pytest.mark.parametrize(
    ("phrase", "paroles"),
    [
        ("Comptez trente minutes.", PAROLES),
        ("Deux pizzas, trente minutes.", ["deux pizzas"]),
        ("Comptez trente minutes si vous venez la chercher.", PAROLES),
        ("Je mets deux margheritas si vous voulez.", ["deux margheritas"]),
        ("Vous avez une douzaine de choix, voulez-vous les entendre ?", PAROLES),
    ],
)
def test_une_phrase_juste_passe(phrase, paroles):
    assert not chiffre_dans_la_phrase(phrase, paroles=paroles, faits=FAITS), phrase
