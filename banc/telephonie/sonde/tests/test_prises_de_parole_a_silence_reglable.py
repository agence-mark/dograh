"""Comportement 1 : le silence entre deux prises de parole devient réglable.

Polarité : ACCEPTE = les paquets restent dans la même prise de parole, REFUSE =
ils sont séparés en deux."""

from __future__ import annotations

from analyser import Paquet
from latence import Parole, ReglagesDeLecture, mesurer_les_tours, prises_de_parole
from montage import blanc, ms, numerotes, paquets, son


def test_deux_suites_sonores_separees_de_plus_de_100_ms_font_deux_prises_de_parole() -> (
    None
):
    # Polarité : REFUSE quand l'écart entre deux paquets sonores consécutifs dépasse
    # 100 ms sans réglage, lecture inversée interdite : réunir les deux suites parce
    # que la valeur par défaut aurait grandi.
    suite = [
        Paquet(ms(0) + 140_000_001, 0, 5600.0),
        Paquet(ms(0) + 160_000_001, 0, 5600.0),
        Paquet(ms(0) + 180_000_001, 0, 5600.0),
    ]
    envoyes = numerotes(son(0, 40) + suite)

    assert prises_de_parole(envoyes) == [
        Parole(ms(0), ms(40)),
        Parole(ms(0) + 140_000_001, ms(0) + 180_000_001),
    ]


def test_deux_suites_sonores_separees_d_exactement_100_ms_restent_une_seule_prise_de_parole() -> (
    None
):
    # Polarité : ACCEPTE quand l'écart vaut exactement le silence, lecture inversée
    # interdite : séparer à l'égalité.
    envoyes = numerotes(son(0, 40) + son(140, 180))

    assert prises_de_parole(envoyes) == [Parole(ms(0), ms(180))]


def test_un_creux_de_300_ms_ne_coupe_pas_la_phrase() -> None:
    # Polarité : ACCEPTE quand l'écart entre deux paquets sonores consécutifs ne
    # dépasse pas le silence réglé, lecture inversée interdite : couper la phrase au
    # creux.
    envoyes = numerotes(son(0, 200) + blanc(220, 500) + son(520, 700))
    assert len(prises_de_parole(envoyes)) == 2  # témoin : sans réglage

    assert prises_de_parole(envoyes, silence_ns=600_000_000) == [Parole(ms(0), ms(700))]


def test_la_fin_de_parole_est_le_dernier_paquet_au_seuil_de_son_meme_suivi_d_un_souffle_sous_le_seuil() -> (
    None
):
    # Polarité : ACCEPTE un paquet de niveau 200.0, REFUSE un paquet de niveau 199.9,
    # lecture inversée interdite : compter le souffle comme de la parole.
    envoyes = numerotes(
        son(0, 80) + paquets(100, 100, 200.0) + paquets(120, 300, 199.9)
    )

    assert prises_de_parole(envoyes, silence_ns=600_000_000) == [Parole(ms(0), ms(100))]


def test_la_latence_d_un_tour_part_de_la_fin_de_la_phrase_entiere_quand_le_silence_regle_couvre_son_creux() -> (
    None
):
    # Polarité : ACCEPTE le creux de 320 ms, REFUSE le silence de 3 300 ms entre les
    # deux phrases, lecture inversée interdite : mesurer la latence depuis T0+200, le
    # milieu de la phrase.
    envoyes = numerotes(son(0, 200) + blanc(220, 500) + son(520, 700) + son(4000, 4200))
    recus = numerotes(son(1500, 1600) + son(5100, 5200))
    assert len(mesurer_les_tours(envoyes, recus)) == 3  # témoin : sans réglage
    silence_de_600_ms = ReglagesDeLecture(
        silence_ns=600_000_000,
        fenetre_agent_parlait_ns=100_000_000,
        trou_qui_finit_le_son_ns=60_000_000,
        exclure_les_coupures=False,
    )

    assert mesurer_les_tours(envoyes, recus, silence_de_600_ms) == [
        {
            "tour": 1,
            "fin_de_parole_ns": ms(700),
            "premier_son_ns": ms(1500),
            "agent_parlait": False,
            "latence_ms": 800.0,
        },
        {
            "tour": 2,
            "fin_de_parole_ns": ms(4200),
            "premier_son_ns": ms(5100),
            "agent_parlait": False,
            "latence_ms": 900.0,
        },
    ]


def test_un_son_de_l_agent_dans_la_fenetre_reglee_avant_la_fin_de_parole_retire_la_latence_du_tour() -> (
    None
):
    # Fenêtre de fin (complément 2) : « La fenêtre de fin utilise elle aussi
    # fenetre_agent_parlait_ns. » Polarité : REFUSER la latence quand un son de
    # l'agent tombe dans la fenêtre réglée avant la FIN de parole de l'appelant.
    # Lecture inversée (INTERDITE) : mesurer une latence courte jusqu'à la reprise
    # de l'agent.
    envoyes = numerotes(son(1000, 1200))
    recus = numerotes(son(0, 900) + son(2000, 2100))
    assert mesurer_les_tours(envoyes, recus)[0]["latence_ms"] == 800.0  # témoin
    fenetre_de_500_ms = ReglagesDeLecture(
        silence_ns=100_000_000,
        fenetre_agent_parlait_ns=500_000_000,
        trou_qui_finit_le_son_ns=60_000_000,
        exclure_les_coupures=False,
    )

    assert mesurer_les_tours(envoyes, recus, fenetre_de_500_ms) == [
        {
            "tour": 1,
            "fin_de_parole_ns": ms(1200),
            "premier_son_ns": ms(2000),
            "agent_parlait": True,
            "latence_ms": None,
        }
    ]


def _fenetre_de_500_ms(exclure_les_coupures: bool) -> ReglagesDeLecture:
    return ReglagesDeLecture(
        silence_ns=100_000_000,
        fenetre_agent_parlait_ns=500_000_000,
        trou_qui_finit_le_son_ns=60_000_000,
        exclure_les_coupures=exclure_les_coupures,
    )


def test_un_tour_ou_l_agent_parlait_au_debut_de_la_parole_de_l_appelant_n_est_pas_un_tour_simple_quand_les_coupures_sont_exclues() -> (
    None
):
    # C8 (complément 2) : « Avec exclure_les_coupures vrai, un tour où l'agent
    # parlait AU DÉBUT de la prise de parole de l'appelant (un son de l'agent dans
    # la fenêtre fenetre_agent_parlait_ns avant ce début) n'est pas un tour simple :
    # latence_ms vaut None, et le tour porte agent_parlait_au_debut: True. Avec
    # exclure_les_coupures faux (synthèse), rien ne change : seul compte, comme
    # aujourd'hui, le fait que l'agent parlait à la FIN de la prise de parole. »
    # Polarité : REFUSER la latence quand exclure_les_coupures est vrai et qu'un son
    # de l'AGENT tombe dans la fenêtre qui précède le DÉBUT de la parole de
    # l'APPELANT. Lecture inversée (INTERDITE) : refuser ce tour en synthèse,
    # regarder la fin au lieu du début, ou chercher un son de l'appelant au début de
    # la parole de l'agent.
    envoyes = numerotes(son(1000, 1600))
    recus = numerotes(son(0, 950) + son(2400, 2500))
    assert mesurer_les_tours(envoyes, recus, _fenetre_de_500_ms(False)) == [
        {
            "tour": 1,
            "fin_de_parole_ns": ms(1600),
            "premier_son_ns": ms(2400),
            "agent_parlait": False,
            "latence_ms": 800.0,
        }
    ]  # témoin : en synthèse, le tour garde ses cinq champs de jeudi

    assert mesurer_les_tours(envoyes, recus, _fenetre_de_500_ms(True)) == [
        {
            "tour": 1,
            "fin_de_parole_ns": ms(1600),
            "premier_son_ns": ms(2400),
            "agent_parlait": False,
            "agent_parlait_au_debut": True,
            "latence_ms": None,
        }
    ]


def test_un_tour_ou_l_agent_s_est_tu_avant_la_fenetre_reste_un_tour_simple_et_le_dit_quand_les_coupures_sont_exclues() -> (
    None
):
    # Écart 8 : « La clé agent_parlait_au_debut n'est portée que si
    # exclure_les_coupures est vrai. » Polarité : ACCEPTER la latence quand le
    # dernier son de l'agent tombe hors de la fenêtre qui précède le début de la
    # parole de l'appelant (borne basse exclue). Lecture inversée (INTERDITE) :
    # refuser ce tour, ou taire la clé quand les coupures sont exclues.
    envoyes = numerotes(son(1000, 1600))
    recus = numerotes(son(0, 500) + son(2400, 2500))

    assert mesurer_les_tours(envoyes, recus, _fenetre_de_500_ms(True)) == [
        {
            "tour": 1,
            "fin_de_parole_ns": ms(1600),
            "premier_son_ns": ms(2400),
            "agent_parlait": False,
            "agent_parlait_au_debut": False,
            "latence_ms": 800.0,
        }
    ]
