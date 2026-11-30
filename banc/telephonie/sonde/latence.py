"""Latence côté appelant, tour par tour, lue sur la capture réseau de SIPp.

    latence.py <mesure> [dossier des résultats] [--vraie-parole]

Sans l'option, la capture est lue comme jeudi (LECTURE_DE_SYNTHESE) ; avec, elle
est lue comme un appel joué avec de vrais fournisseurs (LECTURE_DE_VRAIE_PAROLE).

La mesure : de la fin de parole de l'appelant (dernier paquet sonore envoyé par
SIPp) au premier paquet sonore de l'agent reçu par SIPp. Les deux instants sont
lus dans la même capture, prise dans le conteneur SIPp : une seule horloge, et
rien de ce que le fork dit de lui-même.

Quand le journal des faux fournisseurs est là (faux.jsonl, même horloge), chaque
tour est découpé en sept temps, dont la somme est la latence mesurée :

- aller : du dernier paquet sonore envoyé à sa réception par la transcription
  (Asterisk, puis l'entrée du fork) ;
- fin de tour : la transcription attend le silence et rend la fin de tour ;
- fork avant le modèle : de la fin de tour à la requête reçue par le modèle ;
- modèle : de la requête au premier morceau de la passe qui parle (toutes les
  passes d'un tour à outil comprises) ;
- fork avant la voix : du premier morceau au texte reçu par la voix ;
- voix : du texte au premier son rendu ;
- retour : du premier son rendu à son arrivée chez SIPp (la sortie du fork, puis
  Asterisk).

Quand l'analyse du run est là (<mesure>.analyse.json, relevée par
fork/lire_analyse.py), la mesure M2 du chronomètre du fork est mise à côté. Le
champ appariement dit quelle règle a accolé le chronomètre aux tours : "rang",
"mesures" ou "aucun" (voir apparier).

Sans journal des faux (vrais fournisseurs), c'est le chronomètre du fork qui
découpe chaque tour accolé, en six postes depuis le tour déclaré fini, plus trois
champs calculés : ce qui précède le modèle, la fin de tour mesurée par le fork et
le reste non attribué (aller, retour, attaque de la voix).
"""

from __future__ import annotations

import json
import statistics
import sys
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any

from analyser import PORT_SON_SIPP, SEUIL_SON, Paquet, lire_paquets_son

OPTION_VRAIE_PAROLE = "--vraie-parole"
DOSSIER_PAR_DEFAUT = Path("/resultats")
# Deux prises de parole de l'appelant sont séparées par au moins ce silence.
SILENCE_ENTRE_DEUX_PAROLES_NS = 100_000_000
# L'agent « parlait encore » s'il a envoyé du son dans cette fenêtre avant la
# fin de parole de l'appelant : le tour est alors une coupure de parole, pas une
# réponse, et il n'est pas mesuré.
FENETRE_AGENT_PARLAIT_NS = 100_000_000
# Le son de l'agent est fini au premier trou plus long que celui-ci.
TROU_QUI_FINIT_LE_SON_NS = 60_000_000
TEMPS = (
    "aller",
    "fin_de_tour",
    "fork_avant_modele",
    "modele",
    "fork_avant_voix",
    "voix",
    "retour",
)

# Les postes du chronomètre du fork (partie 10 du plan), chacun entre deux de ses
# étapes. Leur origine est l'instant où le fork déclare le tour fini.
ORIGINE_DU_CHRONOMETRE_MS = 0.0
POSTES_DU_CHRONOMETRE: dict[str, tuple[str | None, str]] = {
    "cloture_du_tour": (None, "turn_closed"),
    "passes_avant_celle_qui_parle": ("turn_closed", "request_sent"),
    "modele_qui_parle": ("request_sent", "first_model_word"),
    "premiere_phrase": ("first_model_word", "first_sentence"),
    "remise_a_la_voix": ("first_sentence", "sent_to_voice"),
    "voix_premier_son": ("sent_to_voice", "first_sound"),
}

# Les trois champs calculés d'un tour que le chronomètre découpe (complément 3).
CHAMPS_CALCULES = (
    "avant_le_modele_ms",
    "fin_de_tour_du_fork_ms",
    "reste_non_attribue_ms",
)
COLONNES_RESUMEES = (
    "latence_ms",
    *TEMPS,
    "m2_du_fork_ms",
    "hors_m2_ms",
    *POSTES_DU_CHRONOMETRE,
    *CHAMPS_CALCULES,
)
COLONNES_DE_JEUDI = (
    "latence_ms",
    *TEMPS,
    "passes_du_modele",
    "m2_du_fork_ms",
    "hors_m2_ms",
)


@dataclass(frozen=True)
class ReglagesDeLecture:
    """Comment lire la capture, le même objet pour latence.py et coupures.py.

    - silence_ns : deux prises de parole de l'appelant sont séparées par plus que
      ce silence entre deux paquets sonores ;
    - fenetre_agent_parlait_ns : l'agent parlait s'il a envoyé du son dans cette
      fenêtre avant l'instant regardé ;
    - trou_qui_finit_le_son_ns : le son de l'agent est fini au premier trou plus
      long que celui-ci ;
    - exclure_les_coupures : un tour où l'agent parlait au début de la prise de
      parole de l'appelant n'est pas mesuré."""

    silence_ns: int
    fenetre_agent_parlait_ns: int
    trou_qui_finit_le_son_ns: int
    exclure_les_coupures: bool


# La lecture de jeudi, faite pour le ton continu des faux fournisseurs : le défaut.
LECTURE_DE_SYNTHESE = ReglagesDeLecture(
    silence_ns=SILENCE_ENTRE_DEUX_PAROLES_NS,
    fenetre_agent_parlait_ns=FENETRE_AGENT_PARLAIT_NS,
    trou_qui_finit_le_son_ns=TROU_QUI_FINIT_LE_SON_NS,
    exclure_les_coupures=False,
)

# La lecture d'un appel joué avec de vrais fournisseurs (condition C8 de la revue
# à froid) : l'appelant marque des creux dans ses phrases, la voix de l'agent
# laisse des trous entre ses mots et ses phrases.
LECTURE_DE_VRAIE_PAROLE = ReglagesDeLecture(
    silence_ns=600_000_000,
    fenetre_agent_parlait_ns=500_000_000,
    trou_qui_finit_le_son_ns=500_000_000,
    exclure_les_coupures=True,
)


@dataclass(frozen=True)
class Parole:
    debut_ns: int
    fin_ns: int


def prises_de_parole(
    envoyes: list[Paquet], silence_ns: int = SILENCE_ENTRE_DEUX_PAROLES_NS
) -> list[Parole]:
    """Les suites de paquets sonores envoyés par l'appelant."""
    paroles: list[Parole] = []
    debut = fin = 0
    for paquet in envoyes:
        if paquet.niveau < SEUIL_SON:
            continue
        if debut and paquet.t_ns - fin > silence_ns:
            paroles.append(Parole(debut, fin))
            debut = 0
        if not debut:
            debut = paquet.t_ns
        fin = paquet.t_ns
    if debut:
        paroles.append(Parole(debut, fin))
    return paroles


def agent_parlait(sonores: list[int], instant_ns: int, fenetre_ns: int) -> bool:
    """L'agent a envoyé du son dans la fenêtre qui précède cet instant, borne basse
    exclue."""
    return any(instant_ns - fenetre_ns < t_ns <= instant_ns for t_ns in sonores)


def mesurer_les_tours(
    envoyes: list[Paquet],
    recus: list[Paquet],
    reglages: ReglagesDeLecture = LECTURE_DE_SYNTHESE,
) -> list[dict[str, Any]]:
    paroles = prises_de_parole(envoyes, silence_ns=reglages.silence_ns)
    sonores = [paquet.t_ns for paquet in recus if paquet.niveau >= SEUIL_SON]
    fin_de_capture = max((p.t_ns for p in envoyes + recus), default=0)
    fenetre = reglages.fenetre_agent_parlait_ns
    tours = []
    for rang, parole in enumerate(paroles):
        suivante = (
            paroles[rang + 1].debut_ns if rang + 1 < len(paroles) else fin_de_capture
        )
        reponse = next((t for t in sonores if parole.fin_ns < t < suivante), None)
        tour: dict[str, Any] = {
            "tour": rang + 1,
            "fin_de_parole_ns": parole.fin_ns,
            "premier_son_ns": reponse,
            "agent_parlait": agent_parlait(sonores, parole.fin_ns, fenetre),
        }
        simple = reponse is not None and not tour["agent_parlait"]
        if reglages.exclure_les_coupures:
            # Condition C8 : l'appelant a coupé l'agent, ce n'est pas une réponse.
            tour["agent_parlait_au_debut"] = agent_parlait(
                sonores, parole.debut_ns, fenetre
            )
            simple = simple and not tour["agent_parlait_au_debut"]
        tour["latence_ms"] = (
            round((reponse - parole.fin_ns) / 1e6, 1)
            if simple and reponse is not None
            else None
        )
        tours.append(tour)
    return tours


def _premier(
    evenements: list[dict[str, Any]], apres_ns: int, **criteres: Any
) -> dict | None:
    for evenement in evenements:
        if evenement["t_ns"] > apres_ns and all(
            evenement.get(cle) == valeur for cle, valeur in criteres.items()
        ):
            return evenement
    return None


def decouper(tour: dict[str, Any], journal: list[dict[str, Any]]) -> dict[str, Any]:
    """Les sept temps d'un tour, lus dans le journal des faux fournisseurs."""
    fin_de_parole, premier_son = tour["fin_de_parole_ns"], tour["premier_son_ns"]
    # Le silence vu par la transcription pour CE tour : le premier après la fin de parole.
    silence = _premier(journal, fin_de_parole - 1, evenement="premier_silence")
    if silence is None or premier_son is None:
        return {}
    fin_de_tour = _premier(journal, silence["t_ns"] - 1, evenement="fin_de_tour_rendue")
    if fin_de_tour is None:
        return {}
    texte = _premier(
        journal, fin_de_tour["t_ns"], service="voix", evenement="texte_recu"
    )
    if texte is None or texte["t_ns"] > premier_son:
        return {}
    son = _premier(
        journal,
        texte["t_ns"] - 1,
        service="voix",
        evenement="premier_son_rendu",
        connexion=texte["connexion"],
    )
    passes = [
        e
        for e in journal
        if e["service"] == "modele"
        and e["evenement"] == "requete_recue"
        and fin_de_tour["t_ns"] < e["t_ns"] < texte["t_ns"]
    ]
    if son is None or not passes:
        return {}
    morceau = _premier(
        journal,
        passes[-1]["t_ns"] - 1,
        evenement="premier_morceau_rendu",
        numero=passes[-1]["numero"],
    )
    if morceau is None:
        return {}
    bornes = [
        fin_de_parole,
        silence["dernier_son_ns"],
        fin_de_tour["t_ns"],
        passes[0]["t_ns"],
        morceau["t_ns"],
        texte["t_ns"],
        son["t_ns"],
        premier_son,
    ]
    temps = {
        nom: round((bornes[rang + 1] - bornes[rang]) / 1e6, 1)
        for rang, nom in enumerate(TEMPS)
    }
    return {"passes_du_modele": len(passes), **temps}


def _difference(fin: float | None, debut: float | None) -> float | None:
    """fin moins debut, au dixième ; rien dès qu'une des deux valeurs manque."""
    return None if fin is None or debut is None else round(fin - debut, 1)


def _somme(premier: float | None, second: float | None) -> float | None:
    """La somme au dixième ; rien dès qu'une des deux valeurs manque."""
    return None if premier is None or second is None else round(premier + second, 1)


def decouper_par_le_chronometre(
    etapes: dict[str, float | None],
) -> dict[str, float | None]:
    """Les six postes d'un tour, en ms, lus sur les étapes du chronomètre du fork.

    Une borne absente (None ou clé manquante) laisse le poste sans durée, jamais à
    zéro ; une étape relevée à zéro est une borne présente."""
    postes: dict[str, float | None] = {}
    for nom, (depuis, jusqua) in POSTES_DU_CHRONOMETRE.items():
        debut = ORIGINE_DU_CHRONOMETRE_MS if depuis is None else etapes.get(depuis)
        fin = etapes.get(jusqua)
        postes[nom] = _difference(fin, debut)
    return postes


def _accoler(
    tour: dict[str, Any], du_fork: dict[str, Any], avec_les_postes: bool
) -> None:
    """Accole à un tour mesuré les étapes du chronomètre du même tour, M2 et ce
    qui est hors de M2 ; et ses postes quand le chronomètre découpe la mesure."""
    etapes = du_fork["etapes"]
    tour["chronometre_du_fork"] = etapes
    tour["m2_du_fork_ms"] = etapes["first_sound"]
    tour["hors_m2_ms"] = round(tour["latence_ms"] - etapes["first_sound"], 1)
    if avec_les_postes:
        tour.update(decouper_par_le_chronometre(etapes))
        # Complément 3 : la fin de tour est celle que le fork a mesurée, jamais une
        # déduction de hors M2.
        tour["avant_le_modele_ms"] = _somme(tour["hors_m2_ms"], tour["cloture_du_tour"])
        tour["fin_de_tour_du_fork_ms"] = du_fork["fin_de_tour_ms"]
        tour["reste_non_attribue_ms"] = _difference(
            tour["avant_le_modele_ms"], tour["fin_de_tour_du_fork_ms"]
        )


class Appariement(StrEnum):
    """La règle qui a accolé le chronomètre du fork aux tours de la capture."""

    RANG = "rang"
    MESURES = "mesures"
    AUCUN = "aucun"


def apparier(
    tours: list[dict[str, Any]], chrono: list[dict[str, Any]]
) -> tuple[list[tuple[dict[str, Any], dict[str, Any]]], Appariement]:
    """Les couples (tour de la capture, tour du chronomètre) à accoler, selon la
    première règle qui tient (complément 4, arbitrage « rang d'abord ») :

    1. par rang : le chronomètre a autant de tours que la capture a de prises de
       parole, ou un de plus dont le premier n'est pas mesuré (l'accueil généré) ;
       un tour n'est accolé que s'il est mesuré des deux côtés ;
    2. repli : autant de tours mesurés des deux côtés, accolés mesuré à mesuré ;
    3. sinon, aucun."""
    accueil_en_plus = len(chrono) == len(tours) + 1 and not chrono[0]["mesure"]
    if len(chrono) == len(tours) or accueil_en_plus:
        par_rang = zip(tours, chrono[len(chrono) - len(tours) :], strict=True)
        couples = [
            (tour, du_fork)
            for tour, du_fork in par_rang
            if tour["latence_ms"] is not None and du_fork["mesure"]
        ]
        return couples, Appariement.RANG
    mesures = [tour for tour in tours if tour["latence_ms"] is not None]
    mesures_du_fork = [du_fork for du_fork in chrono if du_fork["mesure"]]
    if mesures_du_fork and len(mesures_du_fork) == len(mesures):
        return list(zip(mesures, mesures_du_fork, strict=True)), Appariement.MESURES
    return [], Appariement.AUCUN


def decouper_les_tours(
    tours: list[dict[str, Any]],
    journal: list[dict[str, Any]],
    chrono: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], Appariement]:
    """Les tours mesurés, découpés par le journal des faux fournisseurs, et le
    chronomètre du fork accolé ; avec la règle d'appariement qui a servi."""
    temps_du_journal = [
        decouper(tour, journal) if tour["latence_ms"] is not None else {}
        for tour in tours
    ]
    tours = [
        {**tour, **temps} for tour, temps in zip(tours, temps_du_journal, strict=True)
    ]
    # Décision B5 : un seul découpage par mesure. Le journal des faux fait foi dès
    # qu'il a découpé un tour ; le chronomètre reste alors accolé, sans ses postes.
    journal_a_decoupe = any(temps_du_journal)
    couples, appariement = apparier(tours, chrono)
    for tour, du_fork in couples:
        _accoler(tour, du_fork, avec_les_postes=not journal_a_decoupe)
    return tours, appariement


def lire_journal(fichier: Path, debut_ns: int, fin_ns: int) -> list[dict[str, Any]]:
    if not fichier.exists():
        return []
    evenements = [
        json.loads(ligne) for ligne in fichier.read_text(encoding="utf-8").splitlines()
    ]
    return [e for e in evenements if debut_ns <= e["t_ns"] <= fin_ns]


def lire_l_analyse(fichier: Path) -> dict[str, Any]:
    """L'analyse du run relevée par fork/lire_analyse.py, vide si elle manque."""
    if not fichier.exists():
        return {}
    return json.loads(fichier.read_text(encoding="utf-8")).get("analyse") or {}


def en_ms(secondes: float | None) -> float | None:
    """Des secondes du fork en millisecondes, au dixième ; une absence reste absente."""
    return None if secondes is None else round(secondes * 1000, 1)


def tours_du_chronometre(analyse: dict[str, Any]) -> list[dict[str, Any]]:
    """Tous les tours du chronomètre du fork, dans l'ordre, mesurés ou non, avec
    leurs étapes en ms et la fin de tour que le fork a mesurée pour le même tour
    (latency.turns[].end_of_turn_wait_secs, accolée par le numéro de tour)."""
    attentes = {
        int(latence["turn"]): latence.get("end_of_turn_wait_secs")
        for latence in (analyse.get("latency") or {}).get("turns") or []
        if latence.get("turn") is not None
    }
    return [
        {
            "tour": int(tour["turn"]),
            "mesure": tour["measured"],
            "passes": tour["passes"],
            "etapes": {
                nom: en_ms(valeur) for nom, valeur in (tour.get("stages") or {}).items()
            },
            "fin_de_tour_ms": en_ms(attentes.get(int(tour["turn"]))),
        }
        for tour in (analyse.get("chrono") or {}).get("turns") or []
    ]


def resume(valeurs: list[float]) -> dict[str, float] | None:
    """Minimum, médiane basse (celle du fork) et maximum."""
    if not valeurs:
        return None
    return {
        "n": len(valeurs),
        "min": min(valeurs),
        "mediane": statistics.median_low(valeurs),
        "max": max(valeurs),
    }


def resumer_les_tours(tours: list[dict[str, Any]]) -> dict[str, Any]:
    """Minimum, médiane basse et maximum de chaque colonne sur les tours mesurés ;
    None pour une colonne qu'aucun tour mesuré ne porte."""
    mesures = [tour for tour in tours if tour["latence_ms"] is not None]
    return {
        nom: resume([tour[nom] for tour in mesures if tour.get(nom) is not None])
        for nom in COLONNES_RESUMEES
    }


def analyser(
    mesure: str, dossier: Path, reglages: ReglagesDeLecture = LECTURE_DE_SYNTHESE
) -> dict[str, Any]:
    capture = dossier / f"{mesure}.pcap"
    envoyes = lire_paquets_son(
        capture, port_destination=None, port_source=PORT_SON_SIPP
    )
    recus = lire_paquets_son(capture, port_destination=PORT_SON_SIPP)
    tours = mesurer_les_tours(envoyes, recus, reglages)
    instants = [p.t_ns for p in envoyes + recus]
    journal = (
        lire_journal(dossier / "faux.jsonl", min(instants), max(instants))
        if instants
        else []
    )
    chrono = tours_du_chronometre(lire_l_analyse(dossier / f"{mesure}.analyse.json"))
    tours, appariement = decouper_les_tours(tours, journal, chrono)
    return {
        "mesure": mesure,
        "paquets_envoyes": len(envoyes),
        "paquets_recus": len(recus),
        "tours": tours,
        "tours_du_chronometre_du_fork": sum(1 for c in chrono if c["mesure"]),
        "appariement": appariement,
        "resume": resumer_les_tours(tours),
    }


def afficher(resultat: dict[str, Any]) -> None:
    """Le tableau de jeudi ; les colonnes du chronomètre n'y paraissent que si un
    tour les porte (mode vrai)."""
    neuves = [
        nom
        for nom in (*POSTES_DU_CHRONOMETRE, *CHAMPS_CALCULES)
        if any(nom in tour for tour in resultat["tours"])
    ]
    colonnes = (*COLONNES_DE_JEUDI, *neuves)
    print(
        f"Mesure {resultat['mesure']} : {len(resultat['tours'])} prise(s) de parole, "
        f"appariement au chronomètre du fork : {resultat['appariement']}"
    )
    print("tour  " + "  ".join(f"{nom[:17]:>17}" for nom in colonnes))
    for tour in resultat["tours"]:
        if tour["latence_ms"] is None:
            if tour.get("agent_parlait_au_debut"):
                raison = "l'agent parlait au début de la phrase"
            elif tour["agent_parlait"]:
                raison = "l'agent parlait encore"
            else:
                raison = "aucune réponse"
            print(f"{tour['tour']:>4}  non mesuré : {raison}")
            continue
        cellules = ("" if tour.get(nom) is None else tour[nom] for nom in colonnes)
        print(f"{tour['tour']:>4}  " + "  ".join(f"{c!s:>17}" for c in cellules))
    for nom, valeurs in resultat["resume"].items():
        if valeurs:
            print(
                f"{nom:>20} : n={valeurs['n']}  min {valeurs['min']}  "
                f"médiane {valeurs['mediane']}  max {valeurs['max']}"
            )


def arguments_positionnels(arguments: list[str]) -> list[str]:
    return [argument for argument in arguments if argument != OPTION_VRAIE_PAROLE]


def lire_la_commande(arguments: list[str]) -> tuple[str, Path, ReglagesDeLecture]:
    """La mesure, le dossier des résultats et la lecture, communs aux deux outils :
    latence.py et coupures.py lisent ainsi le même découpage en prises de parole."""
    positionnels = arguments_positionnels(arguments)
    dossier = Path(positionnels[1]) if len(positionnels) > 1 else DOSSIER_PAR_DEFAUT
    reglages = (
        LECTURE_DE_VRAIE_PAROLE
        if OPTION_VRAIE_PAROLE in arguments
        else LECTURE_DE_SYNTHESE
    )
    return positionnels[0], dossier, reglages


def principal(arguments: list[str]) -> int:
    if not arguments_positionnels(arguments):
        print(__doc__, file=sys.stderr)
        return 1
    mesure, dossier, reglages = lire_la_commande(arguments)
    resultat = analyser(mesure, dossier, reglages)
    (dossier / f"{mesure}.latence.json").write_text(
        json.dumps(resultat, ensure_ascii=False, indent=1)
    )
    afficher(resultat)
    return 0


if __name__ == "__main__":
    sys.exit(principal(sys.argv[1:]))
