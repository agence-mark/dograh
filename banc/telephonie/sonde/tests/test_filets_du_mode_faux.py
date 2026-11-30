"""Filets de l'extraction : en mode faux, les deux outils rendent ce qu'ils
rendaient avant le changement (commit b64f1f39).

Les références sont écrites en dur ici : ./banc.sh latence et ./banc.sh coupures
réécrivent resultats/, ils ne peuvent pas réécrire ce fichier. Les mesures sont
lues dans resultats/ (ignoré par git) : le test se saute quand elles manquent ou
quand le journal des faux ne porte plus l'appel. Il n'écrit rien."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import coupures
import latence
import pytest
from analyser import lire_paquets_son

RESULTATS = Path(__file__).resolve().parents[2] / "resultats"

# Ce que le changement ajoute au résultat de latence.py, et rien d'autre.
AJOUTS_PERMIS_AU_RESULTAT = {"appariement"}
AJOUTS_PERMIS_AU_RESUME = {
    "cloture_du_tour",
    "passes_avant_celle_qui_parle",
    "modele_qui_parle",
    "premiere_phrase",
    "remise_a_la_voix",
    "voix_premier_son",
    "avant_le_modele_ms",
    "fin_de_tour_du_fork_ms",
    "reste_non_attribue_ms",
}
# Ce que le changement ajoute à chaque coupure, et rien d'autre.
AJOUTS_PERMIS_A_UNE_COUPURE = {
    "repere",
    "vidage_apres_debut_de_parole_ms",
    "son_apres_vidage_ms",
    "son_apres_debut_de_parole_ms",
}

REFERENCE_REF_FAUX_AVANT = {
    "mesure": "ref-faux-avant",
    "paquets_envoyes": 800,
    "paquets_recus": 935,
    "tours": [
        {
            "tour": 1,
            "fin_de_parole_ns": 1795442659570699000,
            "premier_son_ns": 1795442660394985000,
            "agent_parlait": False,
            "latence_ms": 824.3,
            "passes_du_modele": 1,
            "aller": 1.1,
            "fin_de_tour": 222.3,
            "fork_avant_modele": 19.8,
            "modele": 401.4,
            "fork_avant_voix": 6.1,
            "voix": 93.0,
            "retour": 80.8,
            "chronometre_du_fork": {
                "turn_closed": 13.0,
                "request_sent": 13.0,
                "first_model_word": 422.0,
                "first_sentence": 424.0,
                "sent_to_voice": 425.0,
                "first_sound": 519.0,
            },
            "m2_du_fork_ms": 519.0,
            "hors_m2_ms": 305.3,
        },
        {
            "tour": 2,
            "fin_de_parole_ns": 1795442663570692000,
            "premier_son_ns": 1795442664395497000,
            "agent_parlait": False,
            "latence_ms": 824.8,
            "passes_du_modele": 1,
            "aller": 1.0,
            "fin_de_tour": 223.7,
            "fork_avant_modele": 28.3,
            "modele": 400.5,
            "fork_avant_voix": 5.9,
            "voix": 93.0,
            "retour": 72.5,
            "chronometre_du_fork": {
                "turn_closed": 27.0,
                "request_sent": 27.0,
                "first_model_word": 432.0,
                "first_sentence": 434.0,
                "sent_to_voice": 435.0,
                "first_sound": 528.0,
            },
            "m2_du_fork_ms": 528.0,
            "hors_m2_ms": 296.8,
        },
        {
            "tour": 3,
            "fin_de_parole_ns": 1795442667570690000,
            "premier_son_ns": 1795442668355085000,
            "agent_parlait": False,
            "latence_ms": 784.4,
            "passes_du_modele": 1,
            "aller": 1.0,
            "fin_de_tour": 221.3,
            "fork_avant_modele": 13.2,
            "modele": 400.6,
            "fork_avant_voix": 8.8,
            "voix": 92.7,
            "retour": 46.8,
            "chronometre_du_fork": {
                "turn_closed": 9.0,
                "request_sent": 9.0,
                "first_model_word": 416.0,
                "first_sentence": 421.0,
                "sent_to_voice": 421.0,
                "first_sound": 515.0,
            },
            "m2_du_fork_ms": 515.0,
            "hors_m2_ms": 269.4,
        },
    ],
    "tours_du_chronometre_du_fork": 3,
    "resume": {
        "latence_ms": {"n": 3, "min": 784.4, "mediane": 824.3, "max": 824.8},
        "aller": {"n": 3, "min": 1.0, "mediane": 1.0, "max": 1.1},
        "fin_de_tour": {"n": 3, "min": 221.3, "mediane": 222.3, "max": 223.7},
        "fork_avant_modele": {"n": 3, "min": 13.2, "mediane": 19.8, "max": 28.3},
        "modele": {"n": 3, "min": 400.5, "mediane": 400.6, "max": 401.4},
        "fork_avant_voix": {"n": 3, "min": 5.9, "mediane": 6.1, "max": 8.8},
        "voix": {"n": 3, "min": 92.7, "mediane": 93.0, "max": 93.0},
        "retour": {"n": 3, "min": 46.8, "mediane": 72.5, "max": 80.8},
        "m2_du_fork_ms": {"n": 3, "min": 515.0, "mediane": 519.0, "max": 528.0},
        "hors_m2_ms": {"n": 3, "min": 269.4, "mediane": 296.8, "max": 305.3},
    },
}

REFERENCE_APRES_D_JSON = {
    "mesure": "apres-d-json",
    "commandes_de_vidage_du_fork": 11,
    "lectures_de_file": 520,
    "file_toutes_les_secondes": [
        0,
        3,
        4,
        3,
        3,
        4,
        3,
        4,
        3,
        2,
        3,
        3,
        4,
        3,
        4,
        3,
        3,
        4,
        3,
        2,
        4,
        3,
        2,
        4,
        3,
        2,
        3,
        3,
        2,
        4,
        3,
        2,
        3,
        2,
        3,
        3,
        4,
        3,
        2,
        3,
        2,
        3,
        3,
        2,
        1,
        2,
        4,
        4,
        3,
        5,
        4,
        3,
    ],
    "coupures": [
        {
            "coupure": 1,
            "prise_de_parole": 2,
            "detection_ms": 1.6,
            "vidage_envoye": True,
            "vidage_apres_detection_ms": 6.9,
            "son_apres_detection_ms": 4.5,
            "file_avant_blocs": 3,
            "file_apres_blocs": 2,
            "lectures_de_file_apres": [2, 3, 2, 3, 2, 3],
            "retour_de_la_reponse_suivante_ms": 91.9,
        },
        {
            "coupure": 2,
            "prise_de_parole": 3,
            "detection_ms": 1.2,
            "vidage_envoye": True,
            "vidage_apres_detection_ms": 3.3,
            "son_apres_detection_ms": 3.8,
            "file_avant_blocs": 3,
            "file_apres_blocs": 2,
            "lectures_de_file_apres": [2, 3, 2, 3, 2, 3],
            "retour_de_la_reponse_suivante_ms": 50.6,
        },
        {
            "coupure": 3,
            "prise_de_parole": 4,
            "detection_ms": 3.3,
            "vidage_envoye": True,
            "vidage_apres_detection_ms": 8.3,
            "son_apres_detection_ms": 2.7,
            "file_avant_blocs": 3,
            "file_apres_blocs": 3,
            "lectures_de_file_apres": [3, 2, 3, 4, 3, 4],
            "retour_de_la_reponse_suivante_ms": 53.7,
        },
        {
            "coupure": 4,
            "prise_de_parole": 5,
            "detection_ms": 1.9,
            "vidage_envoye": True,
            "vidage_apres_detection_ms": 6.3,
            "son_apres_detection_ms": 4.3,
            "file_avant_blocs": 3,
            "file_apres_blocs": 3,
            "lectures_de_file_apres": [3, 4, 3, 4, 3, 3],
            "retour_de_la_reponse_suivante_ms": 55.4,
        },
        {
            "coupure": 5,
            "prise_de_parole": 6,
            "detection_ms": 1.5,
            "vidage_envoye": True,
            "vidage_apres_detection_ms": 4.3,
            "son_apres_detection_ms": 4.5,
            "file_avant_blocs": 2,
            "file_apres_blocs": 2,
            "lectures_de_file_apres": [2, 3, 2, 3, 2, 3],
            "retour_de_la_reponse_suivante_ms": 76.3,
        },
        {
            "coupure": 6,
            "prise_de_parole": 7,
            "detection_ms": 1.5,
            "vidage_envoye": True,
            "vidage_apres_detection_ms": 5.8,
            "son_apres_detection_ms": 2.2,
            "file_avant_blocs": 3,
            "file_apres_blocs": 2,
            "lectures_de_file_apres": [2, 3, 2, 3, 4, 2],
            "retour_de_la_reponse_suivante_ms": 83.6,
        },
        {
            "coupure": 7,
            "prise_de_parole": 8,
            "detection_ms": 1.9,
            "vidage_envoye": True,
            "vidage_apres_detection_ms": 7.6,
            "son_apres_detection_ms": -0.7,
            "file_avant_blocs": 3,
            "file_apres_blocs": 2,
            "lectures_de_file_apres": [2, 3, 2, 3, 2, 3],
            "retour_de_la_reponse_suivante_ms": 59.9,
        },
        {
            "coupure": 8,
            "prise_de_parole": 9,
            "detection_ms": 1.3,
            "vidage_envoye": True,
            "vidage_apres_detection_ms": 5.7,
            "son_apres_detection_ms": 4.7,
            "file_avant_blocs": 3,
            "file_apres_blocs": 2,
            "lectures_de_file_apres": [2, 3, 2, 3, 4, 2],
            "retour_de_la_reponse_suivante_ms": 58.3,
        },
        {
            "coupure": 9,
            "prise_de_parole": 10,
            "detection_ms": 1.8,
            "vidage_envoye": True,
            "vidage_apres_detection_ms": 5.9,
            "son_apres_detection_ms": 2.9,
            "file_avant_blocs": 2,
            "file_apres_blocs": 3,
            "lectures_de_file_apres": [3, 4, 3, 2, 2, 3],
            "retour_de_la_reponse_suivante_ms": 66.3,
        },
        {
            "coupure": 10,
            "prise_de_parole": 11,
            "detection_ms": 2.2,
            "vidage_envoye": True,
            "vidage_apres_detection_ms": 5.9,
            "son_apres_detection_ms": 1.7,
            "file_avant_blocs": 2,
            "file_apres_blocs": 2,
            "lectures_de_file_apres": [2, 3, 2, 3, 2, 3],
            "retour_de_la_reponse_suivante_ms": 51.6,
        },
    ],
}


def _lignes(fichier: Path, debut_ns: int, fin_ns: int) -> list[dict[str, Any]]:
    lignes = [json.loads(ligne) for ligne in fichier.read_text().splitlines()]
    return [ligne for ligne in lignes if debut_ns <= ligne["t_ns"] <= fin_ns]


def _sauter_sans(*fichiers: Path) -> None:
    for fichier in fichiers:
        if not fichier.exists():
            pytest.skip(f"{fichier} absent")


def test_latence_rend_en_mode_faux_les_tours_de_ref_faux_avant_tels_quels() -> None:
    mesure = "ref-faux-avant"
    _sauter_sans(
        RESULTATS / f"{mesure}.pcap",
        RESULTATS / f"{mesure}.analyse.json",
        RESULTATS / "faux.jsonl",
    )
    tours = REFERENCE_REF_FAUX_AVANT["tours"]
    if not _lignes(
        RESULTATS / "faux.jsonl",
        tours[0]["fin_de_parole_ns"],
        tours[-1]["premier_son_ns"],
    ):
        pytest.skip("faux.jsonl ne porte plus l'appel ref-faux-avant")

    resultat = latence.analyser(mesure, RESULTATS)

    assert resultat["tours"] == REFERENCE_REF_FAUX_AVANT["tours"]
    for cle, valeur in REFERENCE_REF_FAUX_AVANT.items():
        if cle != "resume":
            assert resultat[cle] == valeur, cle
    assert set(resultat) - set(REFERENCE_REF_FAUX_AVANT) == AJOUTS_PERMIS_AU_RESULTAT
    # 4 tours au chronomètre, le premier non mesuré, pour 3 prises de parole.
    assert resultat["appariement"] == "rang"
    for nom, valeurs in REFERENCE_REF_FAUX_AVANT["resume"].items():
        assert resultat["resume"][nom] == valeurs, nom
    ajouts = set(resultat["resume"]) - set(REFERENCE_REF_FAUX_AVANT["resume"])
    assert ajouts == AJOUTS_PERMIS_AU_RESUME
    assert all(resultat["resume"][nom] is None for nom in ajouts)


def test_coupures_rend_en_mode_faux_les_coupures_d_apres_d_json_telles_quelles() -> (
    None
):
    mesure = "apres-d-json"
    capture = RESULTATS / f"{mesure}.pcap"
    _sauter_sans(capture, RESULTATS / "faux.jsonl", RESULTATS / "relais.jsonl")
    instants = [
        paquet.t_ns for paquet in lire_paquets_son(capture, port_destination=None)
    ]
    debut, fin = min(instants), max(instants)
    vidages = [
        ligne
        for ligne in _lignes(RESULTATS / "relais.jsonl", debut, fin)
        if "FLUSH_MEDIA" in ligne.get("texte", "")
    ]
    mots = [
        ligne
        for ligne in _lignes(RESULTATS / "faux.jsonl", debut, fin)
        if ligne.get("evenement") == "premier_mot_rendu"
    ]
    if not vidages or not mots:
        pytest.skip("relais.jsonl ou faux.jsonl ne porte plus l'appel apres-d-json")

    resultat = coupures.analyser(mesure, RESULTATS)

    assert set(resultat) == set(REFERENCE_APRES_D_JSON)
    for cle, valeur in REFERENCE_APRES_D_JSON.items():
        if cle != "coupures":
            assert resultat[cle] == valeur, cle
    assert len(resultat["coupures"]) == len(REFERENCE_APRES_D_JSON["coupures"])
    for obtenue, attendue in zip(
        resultat["coupures"], REFERENCE_APRES_D_JSON["coupures"], strict=True
    ):
        for cle, valeur in attendue.items():
            assert obtenue[cle] == valeur, (attendue["coupure"], cle)
        assert set(obtenue) - set(attendue) <= AJOUTS_PERMIS_A_UNE_COUPURE
