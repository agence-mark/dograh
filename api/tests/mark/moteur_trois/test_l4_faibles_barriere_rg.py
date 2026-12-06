"""[.mark] Lot 4, faibles de la barrière : recos R-G appliquées en attendant Pierre (coordinateur, 05/12 03 h ; notées dans ``99-a-valider.md``).

| Test | Ce qu'il prouve |
|---|---|
| ``test_un_nombre_nu_apres_une_duree_est_retenu`` | (1) un nombre sans unité, dit après une durée dans la même phrase et dans aucun fait, est lu comme une durée : retenu |
| ``test_une_duree_sans_nombre_est_retenue`` | (2) « une bonne heure », « plusieurs heures » : retenues (simplification L4-1 : le modèle dit les minutes) |
| ``test_les_phrases_justes_passent`` | garde (P12, aucun rail neuf) : une quantité nommée, une autre phrase, un nombre des faits passent |
"""

from __future__ import annotations

import pytest

from api.services.actions_communes.barriere_des_chiffres import chiffre_dans_la_phrase

PAROLES = ["C'est long ?"]


# R-G (1) : Client « C'est long ? » / Agent « Comptez soixante minutes, peut-être deux. » passait (« deux » nu, sans unité).
@pytest.mark.parametrize(
    ("phrase", "faits"),
    [
        ("Comptez soixante minutes, peut-être deux.", {"delai_minutes": 60}),
        ("Comptez vingt minutes, ou trente.", {"delai_minutes": 20}),
        ("Comptez vingt minutes, voire trente-cinq !", {"delai_minutes": 20}),
        ("Prête vers vingt heures, ou vingt et une.", {"quand_dit": "vingt heures"}),
    ],
)
def test_un_nombre_nu_apres_une_duree_est_retenu(phrase, faits):
    assert chiffre_dans_la_phrase(phrase, paroles=PAROLES, faits=faits), phrase


# R-G (2) : fait 45 : Agent « Comptez une bonne heure. » passait.
@pytest.mark.parametrize(
    "phrase",
    ["Comptez une bonne heure.", "Comptez plusieurs heures.", "Comptez une bonne demi-heure.", "Ça prend plusieurs minutes."],
)
def test_une_duree_sans_nombre_est_retenue(phrase):
    assert chiffre_dans_la_phrase(phrase, paroles=PAROLES, faits={"delai_minutes": 45}), phrase


@pytest.mark.parametrize(
    ("phrase", "faits", "paroles"),
    [
        ("Comptez vingt minutes pour vos deux pizzas.", {"delai_minutes": 20}, ["deux pizzas"]),
        ("Comptez vingt minutes. Vous êtes deux ?", {"delai_minutes": 20}, []),
        ("Comptez quarante-cinq minutes, vers dix-neuf heures quarante-cinq.", {"delai_minutes": 45, "quand_dit": "dix-neuf heures quarante-cinq"}, []),
        ("C'est noté pour quatre personnes à vingt heures.", {"heure_a_dire": "vingt heures", "personnes": 4}, []),
        ("C'est noté à vingt heures, pour quatre.", {"heure_a_dire": "vingt heures", "personnes": 4}, []),
        ("Comptez vingt minutes, à tout à l'heure.", {"delai_minutes": 20}, []),
    ],
)
def test_les_phrases_justes_passent(phrase, faits, paroles):
    assert not chiffre_dans_la_phrase(phrase, paroles=paroles, faits=faits), phrase
