"""[.mark] Lot 4, L4-1, reprise 4 : décisions du coordinateur (04/12 14 h 59, simplification acceptée par Pierre ; 99-a-valider.md « Pour Evan »).

| Test | Ce qu'il prouve |
|---|---|
| ``test_une_duree_en_mots_est_toujours_retenue`` | plus aucune durée en mots n'est acceptée par la barrière, même couverte par son fait : le modèle dit les minutes en nombre |
| ``test_piege_21_l_exemple_en_minutes_passe`` | piège 21 changé par décision de Pierre : « Comptez environ quarante-cinq minutes, vers dix-neuf heures quarante-cinq. » passe avec ses faits |
| ``test_une_heure_dite_fausse_est_retenue`` | P8 : une heure dite doit être une heure des faits ou de ses paroles (heures ET minutes) ; « dix-neuf heures quinze » face à 19 h 45 est retenue |
| ``test_une_heure_dite_juste_passe`` | l'heure des faits, et l'heure voulue par la personne (ses paroles), passent toujours |
| ``test_un_tiret_typographique_lie_un_nombre`` | « trente‑cinq » (U+2011), « trente‐cinq » (U+2010), « trente–cinq » (U+2013) se lisent comme « trente-cinq » |
"""

from __future__ import annotations

import pytest

from api.services.actions_communes.barriere_des_chiffres import chiffre_dans_la_phrase

DUREES = {"un quart d'heure": 15, "un quart d’heure": 15, "une demi-heure": 30, "demi-heure": 30, "trois quarts d'heure": 45, "une heure": 60,
          "une heure et quart": 75, "une heure et demie": 90}


@pytest.mark.parametrize(("duree", "minutes"), sorted(DUREES.items()))
@pytest.mark.parametrize("gabarit", ["Comptez {}.", "Comptez environ {}.", "Dans {}, c'est prêt.", "{} environ."])
def test_une_duree_en_mots_est_toujours_retenue(duree, minutes, gabarit):
    phrase = gabarit.format(duree)
    assert chiffre_dans_la_phrase(phrase, faits={"delai_minutes": minutes}), phrase
    assert chiffre_dans_la_phrase(phrase, faits={"delai_minutes": minutes, "delai_renseigne": True, "quand_dit": "vingt heures"}), phrase


def test_piege_21_l_exemple_en_minutes_passe():
    faits = {"mode": "emporter", "delai_minutes": 45, "delai_renseigne": True, "quand_dit": "dix-neuf heures quarante-cinq"}
    assert not chiffre_dans_la_phrase("Comptez environ quarante-cinq minutes, vers dix-neuf heures quarante-cinq.", faits=faits)
    assert chiffre_dans_la_phrase("Comptez environ trois quarts d'heure, vers dix-neuf heures quarante-cinq.", faits=faits)
    assert not chiffre_dans_la_phrase("C'est noté, elle sera prête vers vingt heures, environ trente-cinq minutes.",
                                      faits={"delai_minutes": 35, "delai_renseigne": True, "quand_dit": "vingt heures"})
    assert not chiffre_dans_la_phrase("Environ soixante minutes, vers vingt heures trente.", faits={"delai_minutes": 60, "quand_dit": "vingt heures trente"})


@pytest.mark.parametrize(
    ("phrase", "faits"),
    [
        ("Comptez environ quarante-cinq minutes, vers dix-neuf heures quinze.", {"delai_minutes": 45, "quand_dit": "dix-neuf heures quarante-cinq"}),
        ("Comptez environ quarante-cinq minutes, vers dix-neuf heures cinquante-cinq.", {"delai_minutes": 45, "quand_dit": "dix-neuf heures quarante-cinq"}),
        ("Comptez soixante minutes, vers vingt heures cinquante.", {"delai_minutes": 60, "quand_dit": "vingt heures"}),
        ("Comptez soixante minutes, vers vingt heures et demie.", {"delai_minutes": 60, "quand_dit": "vingt heures"}),
        ("Comptez soixante minutes, vers vingt heures. Ou vingt heures dix.", {"delai_minutes": 60, "quand_dit": "vingt heures"}),
        ("Prête vers vingt heures trente.", {"delai_minutes": 60, "heure": "20 h 00"}),
        ("C'est noté pour vingt heures quinze.", {"heure": "20 h 30"}),
    ],
)
def test_une_heure_dite_fausse_est_retenue(phrase, faits):
    assert chiffre_dans_la_phrase(phrase, faits=faits), phrase


@pytest.mark.parametrize(
    ("phrase", "faits", "paroles"),
    [
        ("Comptez environ quarante-cinq minutes, vers dix-neuf heures quarante-cinq.", {"delai_minutes": 45, "quand_dit": "dix-neuf heures quarante-cinq"}, []),
        ("Vers vingt heures trente.", {"heure": "20 h 30"}, []),
        ("Vers vingt heures et demie.", {"heure": "20 h 30"}, []),
        ("Pour vingt heures, c'est noté.", {}, ["je voudrais venir vers vingt heures"]),
        ("Vers sept heures et quart, c'est noté.", {}, ["plutôt sept heures et quart"]),
        ("Dans soixante minutes.", {"delai_minutes": 60}, []),
    ],
)
def test_une_heure_dite_juste_passe(phrase, faits, paroles):
    assert not chiffre_dans_la_phrase(phrase, paroles=paroles, faits=faits), phrase


@pytest.mark.parametrize("tiret", ["‐", "‑", "‒", "–"])
def test_un_tiret_typographique_lie_un_nombre(tiret):
    assert chiffre_dans_la_phrase(f"Comptez trente{tiret}cinq minutes.", faits={"delai_minutes": 60})
    assert chiffre_dans_la_phrase(f"Comptez une heure. Ou trente{tiret}cinq minutes.", faits={"delai_minutes": 60})
    assert not chiffre_dans_la_phrase(f"Comptez trente{tiret}cinq minutes.", faits={"delai_minutes": 35})
