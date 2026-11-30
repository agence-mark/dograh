"""Comportement 3 : le repère d'une coupure de parole sans journal des faux.

Polarité : ACCEPTE = la coupure ou le repère nommé est retenu, REFUSE = il ne
l'est pas.

Montage commun : D = T0 + 10 000. L'appelant parle de T0+1000 à T0+1200 (l'agent
se tait), puis à partir de D. Lectures de la file d'Asterisk autour de D : file
avant 3, lectures après [2, 3, 2], file après 2 (les lectures à D+200 et D+1000
fixent les deux bords de la fenêtre)."""

from __future__ import annotations

from typing import Any

from analyser import Paquet
from coupures import fin_du_son, relever_les_coupures
from latence import ReglagesDeLecture
from montage import blanc, ms, numerotes, son

D_MS = 10_000
LECTURES_COMMUNES = {-150: 4, -50: 3, 200: 9, 300: 2, 500: 3, 900: 2, 1000: 8}


def envoyes_communs() -> list[Paquet]:
    return numerotes(son(1000, 1200) + son(D_MS, D_MS + 600))


def releves(
    lectures: dict[int, int], vidages_ms: list[float], depuis_ms: float = D_MS
) -> list[dict[str, Any]]:
    """Les lignes du relais : lectures de la file (décalées depuis D) et commandes de
    vidage (instants depuis T0), dans l'ordre du temps."""
    lignes = [
        {"t_ns": ms(depuis_ms + decalage), "evenement": "file", "blocs": blocs}
        for decalage, blocs in lectures.items()
    ] + [
        {"t_ns": ms(instant), "evenement": "fork_dit", "texte": "FLUSH_MEDIA"}
        for instant in vidages_ms
    ]
    return sorted(lignes, key=lambda ligne: ligne["t_ns"])


def premier_mot_rendu(instant_ms: float) -> dict[str, Any]:
    return {
        "t_ns": ms(instant_ms),
        "service": "transcription",
        "evenement": "premier_mot_rendu",
    }


def test_une_coupure_reperee_par_le_premier_mot_rendu_garde_ses_mesures_de_jeudi() -> (
    None
):
    recus = numerotes(son(8006, D_MS + 6))

    coupures = relever_les_coupures(
        envoyes_communs(),
        recus,
        [premier_mot_rendu(D_MS + 2)],
        releves(LECTURES_COMMUNES, [D_MS + 7]),
        {2: 82.1},
    )

    assert coupures == [
        {
            "coupure": 1,
            "prise_de_parole": 2,
            "repere": "transcription",
            "detection_ms": 2.0,
            "vidage_envoye": True,
            "vidage_apres_detection_ms": 5.0,
            "son_apres_detection_ms": 4.0,
            "vidage_apres_debut_de_parole_ms": None,
            "son_apres_vidage_ms": None,
            "son_apres_debut_de_parole_ms": 6.0,
            "file_avant_blocs": 3,
            "file_apres_blocs": 2,
            "lectures_de_file_apres": [2, 3, 2],
            "retour_de_la_reponse_suivante_ms": 82.1,
        }
    ]


def test_le_son_de_l_agent_finit_au_premier_trou_plus_long_que_le_trou_regle() -> None:
    # Polarité : ACCEPTE un trou de 200 ms quand le trou réglé est de 300 ms, REFUSE
    # un trou de 500 ms, lecture inversée interdite : suivre le son jusqu'à la
    # phrase suivante de l'agent.
    decalages = [-40, -20, 0, 20, 40, 240, 260, 280, 300, 800, 820]
    sonores = [ms(D_MS + decalage) for decalage in decalages]
    assert fin_du_son(sonores, ms(D_MS)) == ms(D_MS + 40)  # témoin : sans réglage

    assert fin_du_son(sonores, ms(D_MS), trou_qui_finit_le_son_ns=300_000_000) == ms(
        D_MS + 300
    )


def test_un_creux_de_la_voix_de_l_agent_ne_cache_pas_la_coupure_quand_les_reglages_le_couvrent() -> (
    None
):
    # Polarité : ACCEPTE la coupure quand le dernier son de l'agent précède le début
    # de parole de moins que la fenêtre réglée, lecture inversée interdite : ignorer
    # la coupure parce que l'agent reprenait son souffle.
    recus = numerotes(son(8000, D_MS - 260) + son(D_MS + 20, D_MS + 400))
    faux = [premier_mot_rendu(D_MS + 2)]
    relais = releves(LECTURES_COMMUNES, [D_MS + 7])
    assert relever_les_coupures(envoyes_communs(), recus, faux, relais, {}) == []
    creux_couverts = ReglagesDeLecture(
        silence_ns=100_000_000,
        fenetre_agent_parlait_ns=400_000_000,
        trou_qui_finit_le_son_ns=300_000_000,
        exclure_les_coupures=False,
    )

    coupures = relever_les_coupures(
        envoyes_communs(), recus, faux, relais, {}, creux_couverts
    )

    assert [
        {cle: coupure[cle] for cle in ("prise_de_parole", "repere", "detection_ms")}
        for coupure in coupures
    ] == [{"prise_de_parole": 2, "repere": "transcription", "detection_ms": 2.0}]
    assert coupures[0]["son_apres_detection_ms"] == 398.0


def test_une_coupure_sans_premier_mot_rendu_est_reperee_par_la_commande_de_vidage() -> (
    None
):
    # Polarité : ACCEPTE le repère « vidage » quand le premier mot rendu manque et
    # qu'un vidage suit le début de parole, lecture inversée interdite : ignorer la
    # coupure, ou ranger le délai du vidage sous detection_ms.
    recus = numerotes(son(8000, D_MS + 400))

    coupures = relever_les_coupures(
        envoyes_communs(), recus, [], releves(LECTURES_COMMUNES, [D_MS + 350]), {}
    )

    assert coupures == [
        {
            "coupure": 1,
            "prise_de_parole": 2,
            "repere": "vidage",
            "detection_ms": None,
            "vidage_envoye": True,
            "vidage_apres_detection_ms": None,
            "son_apres_detection_ms": None,
            "vidage_apres_debut_de_parole_ms": 350.0,
            "son_apres_vidage_ms": 50.0,
            "son_apres_debut_de_parole_ms": 400.0,
            "file_avant_blocs": 3,
            "file_apres_blocs": 2,
            "lectures_de_file_apres": [2, 3, 2],
            "retour_de_la_reponse_suivante_ms": None,
        }
    ]


def test_une_coupure_sans_premier_mot_ni_vidage_reste_comptee_une_fois_avec_ses_reperes_vides() -> (
    None
):
    # Polarité : ACCEPTE la coupure, REFUSE tout repère, quand ni premier mot rendu
    # ni vidage ne suivent le début de parole, lecture inversée interdite : ignorer
    # la coupure, ou écrire 0.0 à la place d'une durée absente.
    envoyes = numerotes(
        son(1000, 1200)
        + son(D_MS, D_MS + 200)
        + blanc(D_MS + 220, D_MS + 500)
        + son(D_MS + 520, D_MS + 700)
    )
    recus = numerotes(son(8000, D_MS + 1500))
    silence_de_600_ms = ReglagesDeLecture(
        silence_ns=600_000_000,
        fenetre_agent_parlait_ns=100_000_000,
        trou_qui_finit_le_son_ns=60_000_000,
        exclure_les_coupures=False,
    )

    coupures = relever_les_coupures(
        envoyes,
        recus,
        [],
        releves({-50: 5, 300: 7, 500: 6, 900: 7}, []),
        {},
        silence_de_600_ms,
    )

    assert coupures == [
        {
            "coupure": 1,
            "prise_de_parole": 2,
            "repere": None,
            "detection_ms": None,
            "vidage_envoye": False,
            "vidage_apres_detection_ms": None,
            "son_apres_detection_ms": None,
            "vidage_apres_debut_de_parole_ms": None,
            "son_apres_vidage_ms": None,
            "son_apres_debut_de_parole_ms": 1500.0,
            "file_avant_blocs": 5,
            "file_apres_blocs": 7,
            "lectures_de_file_apres": [7, 6, 7],
            "retour_de_la_reponse_suivante_ms": None,
        }
    ]


def test_le_vidage_d_une_autre_prise_de_parole_n_est_pas_prete_a_une_coupure_sans_vidage() -> (
    None
):
    # Vidage (complément 6) : « Le vidage retenu pour une coupure : le premier
    # FLUSH_MEDIA entre le début de cette prise de parole et le début de la
    # suivante. » Polarité : ACCEPTER le premier vidage vu depuis le début de cette
    # prise de parole et avant le début de la suivante, REFUSER tout autre. Lecture
    # inversée (INTERDITE) : montrer comme vidée une coupure qui ne l'a pas été.
    envoyes = numerotes(son(1000, 1200) + son(D_MS, D_MS + 600) + son(16_000, 16_600))
    recus = numerotes(son(8000, D_MS + 400) + son(14_000, 16_400))

    coupures = relever_les_coupures(envoyes, recus, [], releves({}, [1300, 16_350]), {})

    assert [
        {
            cle: coupure[cle]
            for cle in (
                "prise_de_parole",
                "repere",
                "vidage_envoye",
                "vidage_apres_debut_de_parole_ms",
                "son_apres_vidage_ms",
            )
        }
        for coupure in coupures
    ] == [
        {
            "prise_de_parole": 2,
            "repere": None,
            "vidage_envoye": False,
            "vidage_apres_debut_de_parole_ms": None,
            "son_apres_vidage_ms": None,
        },
        {
            "prise_de_parole": 3,
            "repere": "vidage",
            "vidage_envoye": True,
            "vidage_apres_debut_de_parole_ms": 350.0,
            "son_apres_vidage_ms": 50.0,
        },
    ]
