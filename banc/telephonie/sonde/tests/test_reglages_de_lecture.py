"""Les réglages de lecture : un seul objet, reçu par les deux outils depuis la même
ligne de commande (décision T3, complément 1)."""

from __future__ import annotations

from pathlib import Path

from latence import (
    LECTURE_DE_SYNTHESE,
    LECTURE_DE_VRAIE_PAROLE,
    ReglagesDeLecture,
    lire_la_commande,
)


def test_la_lecture_de_synthese_garde_les_reglages_de_jeudi() -> None:
    assert LECTURE_DE_SYNTHESE == ReglagesDeLecture(
        silence_ns=100_000_000,
        fenetre_agent_parlait_ns=100_000_000,
        trou_qui_finit_le_son_ns=60_000_000,
        exclure_les_coupures=False,
    )


def test_la_lecture_de_vraie_parole_suit_les_creux_d_une_vraie_voix() -> None:
    assert LECTURE_DE_VRAIE_PAROLE == ReglagesDeLecture(
        silence_ns=600_000_000,
        fenetre_agent_parlait_ns=500_000_000,
        trou_qui_finit_le_son_ns=500_000_000,
        exclure_les_coupures=True,
    )


def test_sans_option_la_commande_lit_en_synthese_dans_le_dossier_donne_ou_dans_resultats() -> (
    None
):
    assert lire_la_commande(["ref-faux-avant"]) == (
        "ref-faux-avant",
        Path("/resultats"),
        LECTURE_DE_SYNTHESE,
    )
    assert lire_la_commande(["ref-faux-avant", "/ailleurs"]) == (
        "ref-faux-avant",
        Path("/ailleurs"),
        LECTURE_DE_SYNTHESE,
    )


def test_l_option_vraie_parole_choisit_la_lecture_de_vraie_parole_sans_compter_parmi_les_arguments() -> (
    None
):
    assert lire_la_commande(["essai-01", "--vraie-parole"]) == (
        "essai-01",
        Path("/resultats"),
        LECTURE_DE_VRAIE_PAROLE,
    )
    assert lire_la_commande(["--vraie-parole", "essai-01", "/ailleurs"]) == (
        "essai-01",
        Path("/ailleurs"),
        LECTURE_DE_VRAIE_PAROLE,
    )
