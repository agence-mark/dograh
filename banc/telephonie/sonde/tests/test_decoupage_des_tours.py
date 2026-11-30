"""Comportement 2, phase 2.2 : le découpage des tours mesurés, par le journal des
faux fournisseurs ou par le chronomètre du fork, et l'appariement de la capture
avec le chronomètre (complément 4, arbitrage « rang d'abord »).

Polarité : ACCEPTE = le poste porte une durée, REFUSE = le poste vaut None ou le
découpage n'est pas appliqué."""

from __future__ import annotations

from typing import Any

from latence import decouper_les_tours, resumer_les_tours
from montage import ms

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
POSTES_DE_E2 = {
    "cloture_du_tour": 0.0,
    "passes_avant_celle_qui_parle": 0.0,
    "modele_qui_parle": 410.0,
    "premiere_phrase": 9.0,
    "remise_a_la_voix": 3.0,
    "voix_premier_son": 90.0,
}
TEMPS_DU_JOURNAL = {
    "passes_du_modele",
    "aller",
    "fin_de_tour",
    "fork_avant_modele",
    "modele",
    "fork_avant_voix",
    "voix",
    "retour",
}


def tour_mesure(rang: int, fin_ms: float, latence_ms: float) -> dict[str, Any]:
    return {
        "tour": rang,
        "fin_de_parole_ns": ms(fin_ms),
        "premier_son_ns": ms(fin_ms + latence_ms),
        "agent_parlait": False,
        "latence_ms": latence_ms,
    }


def tour_non_mesure(rang: int, fin_ms: float) -> dict[str, Any]:
    return {
        "tour": rang,
        "fin_de_parole_ns": ms(fin_ms),
        "premier_son_ns": ms(fin_ms + 500),
        "agent_parlait": True,
        "latence_ms": None,
    }


def chrono(
    numero: int,
    etapes: dict[str, float | None] | None,
    fin_de_tour_ms: float | None = None,
) -> dict[str, Any]:
    """Un tour du chronomètre, tel que tours_du_chronometre le rend ; sans étapes,
    un tour que le fork n'a pas mesuré."""
    return {
        "tour": numero,
        "mesure": etapes is not None,
        "passes": 1,
        "etapes": etapes if etapes is not None else dict.fromkeys(E1),
        "fin_de_tour_ms": fin_de_tour_ms,
    }


def test_le_journal_des_faux_fait_foi_et_le_tour_garde_ses_champs_de_jeudi() -> None:
    # B5 (complément 4) : « si le journal a découpé au moins un tour, on ne découpe
    # aucun tour par le chronomètre » Polarité : REFUSE le découpage du chronomètre
    # quand le journal a découpé au moins un tour, lecture inversée interdite :
    # mêler dans une même mesure deux découpages qui portent les mêmes noms de
    # postes ; ni refuser aussi l'accolement (M2 et hors M2 restent posés, comme
    # jeudi), ni trancher tour par tour.
    tours = [tour_mesure(1, 0, 824.8), tour_mesure(2, 4000, 867.0)]
    journal = [
        {
            "t_ns": ms(21),
            "service": "transcription",
            "evenement": "premier_silence",
            "dernier_son_ns": ms(1),
        },
        {
            "t_ns": ms(221),
            "service": "transcription",
            "evenement": "fin_de_tour_rendue",
        },
        {
            "t_ns": ms(236),
            "service": "modele",
            "evenement": "requete_recue",
            "numero": 1,
        },
        {
            "t_ns": ms(638),
            "service": "modele",
            "evenement": "premier_morceau_rendu",
            "numero": 1,
        },
        {"t_ns": ms(646), "service": "voix", "evenement": "texte_recu", "connexion": 1},
        {
            "t_ns": ms(739),
            "service": "voix",
            "evenement": "premier_son_rendu",
            "connexion": 1,
        },
    ]
    etapes_1 = {
        "turn_closed": 10.0,
        "request_sent": 10.0,
        "first_model_word": 420.0,
        "first_sentence": 424.0,
        "sent_to_voice": 425.0,
        "first_sound": 519.0,
    }
    etapes_2 = {
        "turn_closed": 40.0,
        "request_sent": 40.0,
        "first_model_word": 461.0,
        "first_sentence": 473.0,
        "sent_to_voice": 475.0,
        "first_sound": 572.0,
    }

    decoupes, appariement = decouper_les_tours(
        tours, journal, [chrono(2, etapes_1, 204.1), chrono(3, etapes_2, 203.6)]
    )

    assert appariement == "rang"
    assert decoupes == [
        {
            **tour_mesure(1, 0, 824.8),
            "passes_du_modele": 1,
            "aller": 1.0,
            "fin_de_tour": 220.0,
            "fork_avant_modele": 15.0,
            "modele": 402.0,
            "fork_avant_voix": 8.0,
            "voix": 93.0,
            "retour": 85.8,
            "chronometre_du_fork": etapes_1,
            "m2_du_fork_ms": 519.0,
            "hors_m2_ms": 305.8,
        },
        {
            **tour_mesure(2, 4000, 867.0),
            "chronometre_du_fork": etapes_2,
            "m2_du_fork_ms": 572.0,
            "hors_m2_ms": 295.0,
        },
    ]


def _porte(tour: dict[str, Any], attendu: dict[str, Any]) -> bool:
    return {cle: tour.get(cle, "absente") for cle in attendu} == attendu


def test_le_chronometre_du_fork_decoupe_les_tours_mesures_quand_le_journal_des_faux_est_vide() -> (
    None
):
    # Polarité : ACCEPTE quand le journal est vide et que les deux listes ont la
    # même longueur (lue selon le complément 4 : ici le repli, autant de tours
    # mesurés des deux côtés), lecture inversée interdite : accoler le chronomètre
    # aux prises de parole plutôt qu'aux tours mesurés.
    tours = [
        tour_mesure(1, 0, 1335.4),
        tour_non_mesure(2, 4000),
        tour_mesure(3, 8000, 824.8),
    ]

    decoupes, appariement = decouper_les_tours(
        tours, [], [chrono(2, E1), chrono(3, E2)]
    )

    assert appariement == "mesures"
    assert _porte(
        decoupes[0],
        {
            **tour_mesure(1, 0, 1335.4),
            **POSTES_DE_E1,
            "chronometre_du_fork": E1,
            "m2_du_fork_ms": 1021.0,
            "hors_m2_ms": 314.4,
        },
    )
    assert decoupes[1] == tour_non_mesure(2, 4000)
    assert _porte(
        decoupes[2],
        {
            **tour_mesure(3, 8000, 824.8),
            **POSTES_DE_E2,
            "chronometre_du_fork": E2,
            "m2_du_fork_ms": 512.0,
            "hors_m2_ms": 312.8,
        },
    )
    assert not TEMPS_DU_JOURNAL & (set(decoupes[0]) | set(decoupes[2]))


def test_aucun_tour_n_est_decoupe_par_le_chronometre_quand_il_n_a_pas_mesure_autant_de_tours_que_la_capture() -> (
    None
):
    # Règle 3 (complément 4) : « Sinon : aucun accolement, aucun poste. »
    # Polarité : REFUSE quand les deux listes n'ont pas la même longueur, lecture
    # inversée interdite : découper les premiers tours et laisser les autres.
    tours = [tour_mesure(1, 0, 1335.4), tour_mesure(2, 4000, 824.8)]

    decoupes, appariement = decouper_les_tours(tours, [], [chrono(2, E1)])

    assert appariement == "aucun"
    assert decoupes == [tour_mesure(1, 0, 1335.4), tour_mesure(2, 4000, 824.8)]


def test_un_chronometre_qui_compte_l_accueil_en_plus_est_accole_par_rang_de_prise_de_parole() -> (
    None
):
    # Rang d'abord : « L'accolement par rang (ta règle 2) passe AVANT l'accolement
    # mesuré à mesuré (ta règle 1), qui devient le repli, puis aucun. » Polarité :
    # ACCEPTER l'accolement par rang dès que son compte tient, même si le nombre de
    # tours mesurés est aussi le même des deux côtés. Lecture inversée (INTERDITE) :
    # essayer d'abord mesuré à mesuré.
    tours = [
        tour_mesure(1, 0, 1335.4),
        tour_mesure(2, 4000, 824.8),
        tour_mesure(3, 8000, 1335.4),
    ]
    accueil = chrono(1, None)

    decoupes, appariement = decouper_les_tours(
        tours, [], [accueil, chrono(2, E1), chrono(3, E2), chrono(4, E1)]
    )

    assert appariement == "rang"
    assert [tour["chronometre_du_fork"] for tour in decoupes] == [E1, E2, E1]


def test_seul_un_tour_mesure_des_deux_cotes_recoit_le_chronometre_quand_les_rangs_s_alignent() -> (
    None
):
    # Exemple fixé : « capture [mesuré, non mesuré, mesuré], chronomètre [accueil
    # non mesuré, mesuré, mesuré, non mesuré] : seul le tour 1 reçoit le
    # chronomètre, appariement vaut "rang" » Polarité : REFUSER le chronomètre au
    # tour 3 de la capture, mesuré d'un seul côté. Lecture inversée (INTERDITE) :
    # lui donner les étapes du tour qui répond à la prise de parole 2.
    tours = [
        tour_mesure(1, 0, 1335.4),
        tour_non_mesure(2, 4000),
        tour_mesure(3, 8000, 824.8),
    ]
    accueil = chrono(1, None)

    decoupes, appariement = decouper_les_tours(
        tours, [], [accueil, chrono(2, E1), chrono(3, E2), chrono(4, None)]
    )

    assert appariement == "rang"
    assert _porte(decoupes[0], {"chronometre_du_fork": E1, **POSTES_DE_E1})
    assert decoupes[1] == tour_non_mesure(2, 4000)
    assert decoupes[2] == tour_mesure(3, 8000, 824.8)


def test_un_chronometre_sans_accueil_qui_compte_autant_de_tours_que_de_prises_de_parole_est_accole_par_rang() -> (
    None
):
    # Règle par rang (complément 4) : « autant de tours au chronomètre (tous,
    # mesurés ou non) que de prises de parole dans la capture, ou un de plus dont le
    # premier est non mesuré (l'accueil généré) : accolés par rang de prise de
    # parole ; un tour ne reçoit le chronomètre que s'il est mesuré des deux
    # côtés. » Accueil en texte fixe : le chronomètre n'a pas de tour d'accueil.
    # Polarité : ACCEPTER l'accolement par rang quand ce compte tient ; REFUSER le
    # chronomètre à un tour non mesuré d'un des deux côtés. Lecture inversée
    # (INTERDITE) : retirer le chronomètre à tout l'appel pour un seul tour non
    # mesuré, ou le donner à un tour mesuré d'un seul côté.
    tours = [
        tour_mesure(1, 0, 1335.4),
        tour_non_mesure(2, 4000),
        tour_mesure(3, 8000, 1335.4),
    ]

    decoupes, appariement = decouper_les_tours(
        tours, [], [chrono(2, E1), chrono(3, E2), chrono(4, E1)]
    )

    assert appariement == "rang"
    assert _porte(decoupes[0], {"chronometre_du_fork": E1, **POSTES_DE_E1})
    assert decoupes[1] == tour_non_mesure(2, 4000)
    assert _porte(decoupes[2], {"chronometre_du_fork": E1, **POSTES_DE_E1})


def test_un_chronometre_qui_a_un_tour_de_plus_dont_le_premier_est_mesure_n_est_accole_a_aucun_tour() -> (
    None
):
    # Règle 3 (complément 4) : « Sinon : aucun accolement, aucun poste. » Le tour de
    # plus n'est l'accueil que s'il n'est pas mesuré. Polarité : REFUSER tout
    # accolement quand ni la règle par rang ni le repli ne tient. Lecture inversée
    # (INTERDITE) : accoler les premiers tours et laisser les autres.
    tours = [tour_mesure(1, 0, 1335.4), tour_mesure(2, 4000, 824.8)]

    decoupes, appariement = decouper_les_tours(
        tours, [], [chrono(2, E1), chrono(3, E2), chrono(4, E1)]
    )

    assert appariement == "aucun"
    assert decoupes == [tour_mesure(1, 0, 1335.4), tour_mesure(2, 4000, 824.8)]


def test_un_tour_decoupe_par_le_chronometre_porte_ce_qui_precede_le_modele_la_fin_de_tour_du_fork_et_le_reste() -> (
    None
):
    # Complément 3 : avant_le_modele_ms = hors_m2_ms + cloture_du_tour ;
    # fin_de_tour_du_fork_ms = end_of_turn_wait_secs * 1000 du même tour ;
    # reste_non_attribue_ms = avant_le_modele_ms - fin_de_tour_du_fork_ms.
    # Arbitrage 1 : posés sur les seuls tours que le chronomètre découpe.
    tours = [tour_mesure(1, 0, 1335.4), tour_mesure(2, 4000, 824.8)]

    decoupes, _ = decouper_les_tours(
        tours, [], [chrono(2, E1, 204.1), chrono(3, E2, 203.6)]
    )

    assert _porte(
        decoupes[0],
        {
            "hors_m2_ms": 314.4,
            "avant_le_modele_ms": 368.4,
            "fin_de_tour_du_fork_ms": 204.1,
            "reste_non_attribue_ms": 164.3,
        },
    )
    assert _porte(
        decoupes[1],
        {
            "hors_m2_ms": 312.8,
            "avant_le_modele_ms": 312.8,
            "fin_de_tour_du_fork_ms": 203.6,
            "reste_non_attribue_ms": 109.2,
        },
    )


def test_un_champ_calcule_dont_une_valeur_source_manque_vaut_none() -> None:
    # Règle dure (complément 3) : « None dès qu'une des valeurs sources manque.
    # Règle dure : on ne publie jamais « hors M2 moins 70 ms » comme une fin de
    # tour. » Polarité : REFUSER fin_de_tour_du_fork_ms quand end_of_turn_wait_secs
    # manque pour ce tour. Lecture inversée (INTERDITE) : la déduire d'une
    # soustraction sur hors M2.
    tours = [tour_mesure(1, 0, 1335.4), tour_mesure(2, 4000, 824.8)]
    sans_cloture = {**E1, "turn_closed": None}

    decoupes, _ = decouper_les_tours(
        tours, [], [chrono(2, sans_cloture, 204.1), chrono(3, E2, None)]
    )

    assert _porte(
        decoupes[0],
        {
            "avant_le_modele_ms": None,
            "fin_de_tour_du_fork_ms": 204.1,
            "reste_non_attribue_ms": None,
        },
    )
    assert _porte(
        decoupes[1],
        {
            "avant_le_modele_ms": 312.8,
            "fin_de_tour_du_fork_ms": None,
            "reste_non_attribue_ms": None,
        },
    )


def test_le_resume_couvre_les_six_postes_du_chronometre_et_les_trois_champs_calcules() -> (
    None
):
    # Complément 5 : « resume couvre en plus : les six postes du chronomètre,
    # avant_le_modele_ms, fin_de_tour_du_fork_ms, reste_non_attribue_ms. »
    tours = [
        {
            **tour_mesure(1, 0, 1335.4),
            **POSTES_DE_E1,
            "avant_le_modele_ms": 368.4,
            "fin_de_tour_du_fork_ms": 204.1,
            "reste_non_attribue_ms": 164.3,
        },
        {
            **tour_mesure(2, 4000, 824.8),
            **POSTES_DE_E2,
            "avant_le_modele_ms": 312.8,
            "fin_de_tour_du_fork_ms": 203.6,
            "reste_non_attribue_ms": 109.2,
        },
    ]

    resume = resumer_les_tours(tours)

    def deux(minimum: float, maximum: float) -> dict[str, float]:
        return {"n": 2, "min": minimum, "mediane": minimum, "max": maximum}

    assert {nom: resume[nom] for nom in [*POSTES_DE_E1, "avant_le_modele_ms"]} == {
        "cloture_du_tour": deux(0.0, 54.0),
        "passes_avant_celle_qui_parle": deux(0.0, 461.0),
        "modele_qui_parle": deux(407.0, 410.0),
        "premiere_phrase": deux(4.0, 9.0),
        "remise_a_la_voix": deux(1.0, 3.0),
        "voix_premier_son": deux(90.0, 94.0),
        "avant_le_modele_ms": deux(312.8, 368.4),
    }
    assert resume["fin_de_tour_du_fork_ms"] == deux(203.6, 204.1)
    assert resume["reste_non_attribue_ms"] == deux(109.2, 164.3)


def test_le_resume_ne_compte_que_les_tours_mesures_et_rend_none_pour_un_poste_que_nul_tour_ne_porte() -> (
    None
):
    tours = [
        {**tour_mesure(1, 0, 800.0), "m2_du_fork_ms": 500.0, "hors_m2_ms": 300.0},
        tour_non_mesure(2, 4000),
        {**tour_mesure(3, 8000, 900.0), "m2_du_fork_ms": 510.0, "hors_m2_ms": 390.0},
    ]

    resume = resumer_les_tours(tours)

    assert list(resume) == [
        "latence_ms",
        "aller",
        "fin_de_tour",
        "fork_avant_modele",
        "modele",
        "fork_avant_voix",
        "voix",
        "retour",
        "m2_du_fork_ms",
        "hors_m2_ms",
        *POSTES_DE_E1,
        "avant_le_modele_ms",
        "fin_de_tour_du_fork_ms",
        "reste_non_attribue_ms",
    ]
    assert resume["latence_ms"] == {
        "n": 2,
        "min": 800.0,
        "mediane": 800.0,
        "max": 900.0,
    }
    assert resume["hors_m2_ms"] == {
        "n": 2,
        "min": 300.0,
        "mediane": 300.0,
        "max": 390.0,
    }
    assert resume["aller"] is None
    assert resume["modele_qui_parle"] is None
    assert resume["reste_non_attribue_ms"] is None
