"""Les tours du chronomètre du fork, lus dans l'analyse d'un run : tous, dans
l'ordre, mesurés ou non, avec la fin de tour mesurée par le fork (complément 3).

Forme lue : resultats/<mesure>.analyse.json, clé "analyse"."""

from __future__ import annotations

from latence import tours_du_chronometre

ETAPES_EN_SECONDES = {
    "turn_closed": 0.012,
    "request_sent": 0.439,
    "first_model_word": 0.846,
    "first_sentence": 0.848,
    "sent_to_voice": 0.85,
    "first_sound": 0.945,
}
ETAPES_EN_MS = {
    "turn_closed": 12.0,
    "request_sent": 439.0,
    "first_model_word": 846.0,
    "first_sentence": 848.0,
    "sent_to_voice": 850.0,
    "first_sound": 945.0,
}


def test_un_tour_mesure_rend_son_numero_ses_etapes_en_ms_et_sa_fin_de_tour() -> None:
    analyse = {
        "chrono": {
            "turns": [
                {
                    "turn": 2.0,
                    "measured": True,
                    "not_measured_reason": None,
                    "passes": 1,
                    "stages": ETAPES_EN_SECONDES,
                }
            ]
        },
        "latency": {
            "turns": [{"turn": 2, "measured": True, "end_of_turn_wait_secs": 0.2008}]
        },
    }

    assert tours_du_chronometre(analyse) == [
        {
            "tour": 2,
            "mesure": True,
            "passes": 1,
            "etapes": ETAPES_EN_MS,
            "fin_de_tour_ms": 200.8,
        }
    ]


def test_les_tours_non_mesures_restent_dans_la_liste_a_leur_rang() -> None:
    # Les valeurs de ref-faux-avant.analyse.json : l'accueil n'est pas mesuré.
    sans_etape = dict.fromkeys(ETAPES_EN_SECONDES)
    analyse = {
        "chrono": {
            "turns": [
                {"turn": 1.0, "measured": False, "passes": 1, "stages": sans_etape},
                {
                    "turn": 2.0,
                    "measured": True,
                    "passes": 1,
                    "stages": {
                        "turn_closed": 0.013,
                        "request_sent": 0.013,
                        "first_model_word": 0.422,
                        "first_sentence": 0.424,
                        "sent_to_voice": 0.425,
                        "first_sound": 0.519,
                    },
                },
                {
                    "turn": 3.0,
                    "measured": True,
                    "passes": 2,
                    "stages": ETAPES_EN_SECONDES,
                },
            ]
        },
        "latency": {
            "turns": [
                {"turn": 1, "end_of_turn_wait_secs": None},
                {"turn": 2, "end_of_turn_wait_secs": 0.20412230491638184},
                {"turn": 3, "end_of_turn_wait_secs": 0.2035837173461914},
            ]
        },
    }

    assert tours_du_chronometre(analyse) == [
        {
            "tour": 1,
            "mesure": False,
            "passes": 1,
            "etapes": dict.fromkeys(ETAPES_EN_MS),
            "fin_de_tour_ms": None,
        },
        {
            "tour": 2,
            "mesure": True,
            "passes": 1,
            "etapes": {
                "turn_closed": 13.0,
                "request_sent": 13.0,
                "first_model_word": 422.0,
                "first_sentence": 424.0,
                "sent_to_voice": 425.0,
                "first_sound": 519.0,
            },
            "fin_de_tour_ms": 204.1,
        },
        {
            "tour": 3,
            "mesure": True,
            "passes": 2,
            "etapes": ETAPES_EN_MS,
            "fin_de_tour_ms": 203.6,
        },
    ]


def test_un_tour_sans_attente_de_fin_de_tour_relevee_n_a_pas_de_fin_de_tour() -> None:
    # Règle dure (complément 3) : « None dès qu'une des valeurs sources manque.
    # Règle dure : on ne publie jamais « hors M2 moins 70 ms » comme une fin de
    # tour. » Polarité : REFUSER fin_de_tour_du_fork_ms quand end_of_turn_wait_secs
    # manque pour ce tour. Lecture inversée (INTERDITE) : la déduire d'une
    # soustraction sur hors M2.
    analyse = {
        "chrono": {
            "turns": [
                {
                    "turn": 2.0,
                    "measured": True,
                    "passes": 1,
                    "stages": ETAPES_EN_SECONDES,
                },
                {
                    "turn": 3.0,
                    "measured": True,
                    "passes": 1,
                    "stages": ETAPES_EN_SECONDES,
                },
            ]
        },
        "latency": {"turns": [{"turn": 2, "measured": True}]},
    }

    assert [tour["fin_de_tour_ms"] for tour in tours_du_chronometre(analyse)] == [
        None,
        None,
    ]


def test_la_fin_de_tour_est_celle_du_meme_numero_de_tour_et_non_du_meme_rang() -> None:
    # Complément 3 : « accolé au chronomètre par le numéro de tour turn, qui est un
    # entier d'un côté et un flottant de l'autre ». Accueil en texte fixe : le
    # chronomètre n'a pas de tour 1, la latence en a un, et une ligne sans numéro.
    etape = {"turn": 0.0, "measured": True, "passes": 1, "stages": ETAPES_EN_SECONDES}
    analyse = {
        "chrono": {
            "turns": [
                {**etape, "turn": 2.0},
                {**etape, "turn": 3.0},
                {**etape, "turn": 4.0},
            ]
        },
        "latency": {
            "turns": [
                {"turn": 1, "end_of_turn_wait_secs": None},
                {"turn": 2, "end_of_turn_wait_secs": 0.20412230491638184},
                {"turn": 3, "end_of_turn_wait_secs": 0.2035837173461914},
                {"turn": 4, "end_of_turn_wait_secs": 0.20286798477172852},
                {"turn": None, "end_of_turn_wait_secs": None},
            ]
        },
    }

    assert [tour["fin_de_tour_ms"] for tour in tours_du_chronometre(analyse)] == [
        204.1,
        203.6,
        202.9,
    ]


def test_une_analyse_sans_chronometre_ni_latence_ne_rend_aucun_tour_et_aucune_fin_de_tour() -> (
    None
):
    etape = {"turn": 2.0, "measured": True, "passes": 1, "stages": ETAPES_EN_SECONDES}

    assert tours_du_chronometre({}) == []
    assert tours_du_chronometre({"chrono": None, "latency": None}) == []
    assert tours_du_chronometre({"chrono": {"turns": [etape]}}) == [
        {
            "tour": 2,
            "mesure": True,
            "passes": 1,
            "etapes": ETAPES_EN_MS,
            "fin_de_tour_ms": None,
        }
    ]
