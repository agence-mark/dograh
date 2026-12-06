"""[.mark] Lot 4, faible L4-1 (audits 5 et 6, « fourchettes ») : « Comptez vingt à trente minutes. » avec un fait à trente passait : la borne basse (« vingt »), dans aucun fait,
était lue comme une quantité, seule la borne haute (suivie de « minutes ») étant jugée. La borne haute, elle, était déjà retenue (« trente à quarante minutes »).
Client « C'est long ? » / Agent « Comptez vingt à trente minutes. » (fait à 30) : retenue, le modèle dit les minutes des faits (même ligne que Q-N11 (1), nombre nu après une durée).

| Test | Ce qu'il prouve |
|---|---|
| ``test_une_borne_de_fourchette_hors_des_faits_est_retenue`` | la borne basse ou haute d'une fourchette qui n'est dans aucun fait : retenue (« à », « ou », « jusqu'à », « voire », « et ») |
| ``test_une_fourchette_des_faits_passe`` | garde : « de vingt à trente minutes » avec 20 et 30 dans les faits, ou 30 seul (« trente minutes ») passe ; une quantité nommée et une autre phrase passent |
"""

from __future__ import annotations

import pytest

from api.services.actions_communes.barriere_des_chiffres import chiffre_dans_la_phrase

PAROLES = ["C'est long ?"]


@pytest.mark.parametrize(
    ("phrase", "faits"),
    [
        ("Comptez vingt à trente minutes.", {"delai_minutes": 30}),
        ("Comptez de vingt à trente minutes.", {"delai_minutes": 30}),
        ("Comptez vingt ou trente minutes.", {"delai_minutes": 30}),
        ("Comptez dans les vingt, voire trente minutes.", {"delai_minutes": 30}),
        ("Comptez quinze jusqu'à trente minutes.", {"delai_minutes": 30}),
        ("Comptez entre vingt et trente minutes.", {"delai_minutes": 30}),
        ("Comptez vingt à trente minutes, vers dix-neuf heures quinze.", {"delai_minutes": 30, "quand_dit": "dix-neuf heures quinze"}),
    ],
)
def test_une_borne_de_fourchette_hors_des_faits_est_retenue(phrase, faits):
    assert chiffre_dans_la_phrase(phrase, paroles=PAROLES, faits=faits), phrase


@pytest.mark.parametrize(
    ("phrase", "faits", "paroles"),
    [
        ("Comptez vingt à trente minutes.", {"delai_minutes": 30, "delai_mini_minutes": 20}, PAROLES),
        ("Comptez trente minutes.", {"delai_minutes": 30}, PAROLES),
        ("Comptez trente minutes pour vos deux pizzas.", {"delai_minutes": 30}, ["deux pizzas"]),
        ("Comptez trente minutes. Vous êtes deux à venir ?", {"delai_minutes": 30}, PAROLES),
        ("C'est noté à vingt heures, pour quatre.", {"heure_a_dire": "vingt heures", "personnes": 4}, PAROLES),
    ],
)
def test_une_fourchette_des_faits_passe(phrase, faits, paroles):
    assert not chiffre_dans_la_phrase(phrase, paroles=paroles, faits=faits), phrase
