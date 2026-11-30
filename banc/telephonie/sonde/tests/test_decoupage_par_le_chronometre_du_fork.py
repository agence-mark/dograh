"""Comportement 2, phase 2.1 : un tour découpé par le chronomètre du fork.

Postes de la partie 10 du plan, calculés sur les étapes en millisecondes depuis le
tour déclaré fini. Polarité : ACCEPTE = le poste porte une durée, REFUSE = le
poste vaut None."""

from __future__ import annotations

import pytest
from latence import decouper_par_le_chronometre

# Les étapes de l'exemple du besoin (E1), puis celles d'un tour à zéro (E2).
E1 = {
    "turn_closed": 54.0,
    "request_sent": 515.0,
    "first_model_word": 922.0,
    "first_sentence": 926.0,
    "sent_to_voice": 927.0,
    "first_sound": 1021.0,
}
E2 = {
    "turn_closed": 0.0,
    "request_sent": 0.0,
    "first_model_word": 410.0,
    "first_sentence": 419.0,
    "sent_to_voice": 422.0,
    "first_sound": 512.0,
}
POSTES_DE_E1 = {
    "cloture_du_tour": 54.0,
    "passes_avant_celle_qui_parle": 461.0,
    "modele_qui_parle": 407.0,
    "premiere_phrase": 4.0,
    "remise_a_la_voix": 1.0,
    "voix_premier_son": 94.0,
}


def test_un_tour_dont_les_six_etapes_sont_relevees_est_decoupe_en_six_postes() -> None:
    assert decouper_par_le_chronometre(E1) == {
        "cloture_du_tour": 54.0,
        "passes_avant_celle_qui_parle": 461.0,
        "modele_qui_parle": 407.0,
        "premiere_phrase": 4.0,
        "remise_a_la_voix": 1.0,
        "voix_premier_son": 94.0,
    }


def test_une_etape_relevee_a_zero_est_une_borne_presente_et_une_duree_nulle_est_une_mesure() -> (
    None
):
    # Borne absente (complément 3) : « Une borne absente (None ou clé manquante) :
    # le poste vaut None, jamais zéro. » Polarité : ACCEPTE quand les deux bornes
    # du poste sont des nombres, zéro compris, lecture inversée interdite :
    # confondre zéro et absence, dans un sens ou dans l'autre.
    assert decouper_par_le_chronometre(E2) == {
        "cloture_du_tour": 0.0,
        "passes_avant_celle_qui_parle": 0.0,
        "modele_qui_parle": 410.0,
        "premiere_phrase": 9.0,
        "remise_a_la_voix": 3.0,
        "voix_premier_son": 90.0,
    }


def test_un_poste_dont_une_borne_manque_vaut_none_et_les_autres_postes_restent_mesures() -> (
    None
):
    # Polarité : REFUSE quand une des deux bornes du poste vaut None, lecture
    # inversée interdite : rendre 0.0, sauter la borne absente pour mesurer jusqu'à
    # la suivante (ici 5.0), ou annuler tout le découpage.
    sans_premiere_phrase = {**E1, "first_sentence": None}

    assert decouper_par_le_chronometre(sans_premiere_phrase) == {
        "cloture_du_tour": 54.0,
        "passes_avant_celle_qui_parle": 461.0,
        "modele_qui_parle": 407.0,
        "premiere_phrase": None,
        "remise_a_la_voix": None,
        "voix_premier_son": 94.0,
    }


@pytest.mark.parametrize(
    ("etapes", "postes_sans_duree"),
    [
        (
            {**E1, "turn_closed": None},
            {"cloture_du_tour", "passes_avant_celle_qui_parle"},
        ),
        (
            {**E1, "request_sent": None},
            {"passes_avant_celle_qui_parle", "modele_qui_parle"},
        ),
        (
            {**E1, "first_model_word": None},
            {"modele_qui_parle", "premiere_phrase"},
        ),
        (
            {**E1, "sent_to_voice": None},
            {"remise_a_la_voix", "voix_premier_son"},
        ),
        ({**E1, "first_sound": None}, {"voix_premier_son"}),
        (
            {nom: valeur for nom, valeur in E1.items() if nom != "first_sound"},
            {"voix_premier_son"},
        ),
        ({}, set(POSTES_DE_E1)),
    ],
    ids=[
        "turn_closed",
        "request_sent",
        "first_model_word",
        "sent_to_voice",
        "first_sound",
        "cle_first_sound_manquante",
        "dictionnaire_vide",
    ],
)
def test_chaque_etape_absente_n_annule_que_les_postes_qui_la_touchent(
    etapes: dict[str, float | None], postes_sans_duree: set[str]
) -> None:
    # Polarité : REFUSE pour tout poste dont une borne manque, lecture inversée
    # interdite : laisser None déborder sur un poste dont les deux bornes sont là.
    assert decouper_par_le_chronometre(etapes) == {
        nom: None if nom in postes_sans_duree else duree
        for nom, duree in POSTES_DE_E1.items()
    }


def test_chaque_poste_est_arrondi_au_dixieme_de_milliseconde() -> None:
    # Complément 3 : « Arrondi à 0,1 ms. » En flottants, 54.3 - 12.1 vaut
    # 42.199999999999996.
    etapes = {**E1, "turn_closed": 12.1, "request_sent": 54.3}

    assert decouper_par_le_chronometre(etapes)["passes_avant_celle_qui_parle"] == 42.2
