"""Coupures de parole d'un appel du fork : ce que l'appelant entend, et la file d'Asterisk.

    coupures.py <mesure> [dossier des résultats] [--vraie-parole]

L'option choisit la même lecture que latence.py (LECTURE_DE_VRAIE_PAROLE) ; sans
elle, la capture est lue comme jeudi.

Une coupure : l'appelant prend la parole alors que l'agent parle encore. Pour
chacune, trois sources sont croisées, toutes à l'horloge du noyau :

- la capture réseau de SIPp (<mesure>.pcap) : quand l'appelant commence à
  parler, et quand le son de l'agent cesse d'arriver chez lui ;
- le journal des faux fournisseurs (faux.jsonl) : quand la transcription rend
  le premier mot, c'est-à-dire quand le fork apprend que l'appelant parle ;
- les relevés du relais (relais.jsonl) : la commande de vidage envoyée ou non
  par le fork, et la longueur de la file d'Asterisk, lue toutes les 100 ms.

Pour chaque coupure :

- détection : du début de parole de l'appelant au premier mot rendu ;
- son après détection : du premier mot rendu au dernier paquet sonore de
  l'agent reçu par SIPp. C'est ce que la file d'Asterisk joue encore ;
- sans premier mot rendu (mode vrai, aucun journal des faux), la coupure est
  repérée par la commande de vidage du fork : vidage après le début de parole,
  puis son après le vidage. Sans vidage non plus, elle est comptée sans repère ;
- son après le début de parole : du début de parole de l'appelant au dernier
  paquet sonore de l'agent, lu sur la seule capture, quel que soit le repère ;
- file avant : dernière lecture de la file avant la prise de parole ;
- file après : médiane basse des lectures entre 300 et 900 ms après la prise
  de parole. L'agent s'est tu, le fork envoie son flux de silence : c'est le
  retard que portera sa prochaine phrase.
"""

from __future__ import annotations

import json
import statistics
import sys
from pathlib import Path
from typing import Any

from analyser import PORT_SON_SIPP, SEUIL_SON, Paquet, lire_paquets_son
from latence import (
    FENETRE_AGENT_PARLAIT_NS,
    LECTURE_DE_SYNTHESE,
    TROU_QUI_FINIT_LE_SON_NS,
    ReglagesDeLecture,
    _premier,
    agent_parlait,
    arguments_positionnels,
    lire_la_commande,
    prises_de_parole,
)
from latence import analyser as analyser_la_latence

# Ce qui a repéré la coupure : le premier mot rendu, ou la commande de vidage.
REPERE_TRANSCRIPTION = "transcription"
REPERE_VIDAGE = "vidage"
# Une coupure que ni le premier mot rendu ni un vidage ne suivent : comptée, sans
# repère ni durée (jamais 0.0 pour une durée absente).
SANS_REPERE: dict[str, Any] = {
    "repere": None,
    "detection_ms": None,
    "vidage_envoye": False,
    "vidage_apres_detection_ms": None,
    "son_apres_detection_ms": None,
    "vidage_apres_debut_de_parole_ms": None,
    "son_apres_vidage_ms": None,
}
FENETRE_DE_VIDAGE_NS = (-50_000_000, 500_000_000)
FENETRE_DE_FILE_NS = (300_000_000, 900_000_000)


def fin_du_son(
    sonores: list[int],
    depuis_ns: int,
    fenetre_agent_parlait_ns: int = FENETRE_AGENT_PARLAIT_NS,
    trou_qui_finit_le_son_ns: int = TROU_QUI_FINIT_LE_SON_NS,
) -> int | None:
    """Le dernier paquet sonore de la suite en cours à l'instant donné."""
    fin = None
    for instant in sonores:
        if instant < depuis_ns - fenetre_agent_parlait_ns:
            continue
        if fin is not None and instant - fin > trou_qui_finit_le_son_ns:
            break
        fin = instant
    return fin


def lire(fichier: Path, debut_ns: int, fin_ns: int) -> list[dict[str, Any]]:
    if not fichier.exists():
        return []
    lignes = [
        json.loads(ligne) for ligne in fichier.read_text(encoding="utf-8").splitlines()
    ]
    return [ligne for ligne in lignes if debut_ns <= ligne["t_ns"] <= fin_ns]


def lectures_de_file(relais: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in relais if r["evenement"] == "file" and r["blocs"] is not None]


def commandes_de_vidage(relais: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        r
        for r in relais
        if r["evenement"] == "fork_dit" and "FLUSH_MEDIA" in r["texte"]
    ]


def duree_ms(depuis_ns: int, jusqua_ns: int) -> float:
    return round((jusqua_ns - depuis_ns) / 1e6, 1)


def _reperes_par_la_transcription(
    debut_ns: int, mot: dict[str, Any], vidages: list[dict[str, Any]], fin_son: int
) -> dict[str, Any]:
    """Les mesures de jeudi, depuis le premier mot rendu par la transcription."""
    vidage = next(
        (
            v
            for v in vidages
            if FENETRE_DE_VIDAGE_NS[0]
            <= v["t_ns"] - mot["t_ns"]
            <= FENETRE_DE_VIDAGE_NS[1]
        ),
        None,
    )
    return {
        "repere": REPERE_TRANSCRIPTION,
        "detection_ms": duree_ms(debut_ns, mot["t_ns"]),
        "vidage_envoye": vidage is not None,
        "vidage_apres_detection_ms": None
        if vidage is None
        else duree_ms(mot["t_ns"], vidage["t_ns"]),
        "son_apres_detection_ms": duree_ms(mot["t_ns"], fin_son),
        "vidage_apres_debut_de_parole_ms": None,
        "son_apres_vidage_ms": None,
    }


def _reperes_par_le_vidage(
    debut_ns: int,
    suivante_ns: int | None,
    vidages: list[dict[str, Any]],
    fin_son: int,
) -> dict[str, Any]:
    """Sans premier mot rendu (mode vrai) : depuis la commande de vidage du fork,
    la première vue entre le début de cette prise de parole (compris) et le début
    de la suivante (exclu), sans borne haute pour la dernière."""
    vidage = next(
        (
            v
            for v in vidages
            if debut_ns <= v["t_ns"]
            and (suivante_ns is None or v["t_ns"] < suivante_ns)
        ),
        None,
    )
    if vidage is None:
        return {**SANS_REPERE}
    return {
        "repere": REPERE_VIDAGE,
        "detection_ms": None,
        "vidage_envoye": True,
        "vidage_apres_detection_ms": None,
        "son_apres_detection_ms": None,
        "vidage_apres_debut_de_parole_ms": duree_ms(debut_ns, vidage["t_ns"]),
        "son_apres_vidage_ms": duree_ms(vidage["t_ns"], fin_son),
    }


def relever_les_coupures(
    envoyes: list[Paquet],
    recus: list[Paquet],
    faux: list[dict[str, Any]],
    relais: list[dict[str, Any]],
    retours: dict[int, float | None],
    reglages: ReglagesDeLecture = LECTURE_DE_SYNTHESE,
) -> list[dict[str, Any]]:
    files = lectures_de_file(relais)
    vidages = commandes_de_vidage(relais)
    sonores = [p.t_ns for p in recus if p.niveau >= SEUIL_SON]
    coupures = []
    paroles = prises_de_parole(envoyes, silence_ns=reglages.silence_ns)
    for rang, parole in enumerate(paroles, start=1):
        if not agent_parlait(
            sonores, parole.debut_ns, reglages.fenetre_agent_parlait_ns
        ):
            continue
        mot = _premier(
            faux,
            parole.debut_ns - 1,
            service="transcription",
            evenement="premier_mot_rendu",
        )
        fin_son = fin_du_son(
            sonores,
            parole.debut_ns,
            fenetre_agent_parlait_ns=reglages.fenetre_agent_parlait_ns,
            trou_qui_finit_le_son_ns=reglages.trou_qui_finit_le_son_ns,
        )
        if fin_son is None:
            continue
        avant = [f["blocs"] for f in files if f["t_ns"] <= parole.debut_ns]
        apres = [
            f["blocs"]
            for f in files
            if FENETRE_DE_FILE_NS[0]
            <= f["t_ns"] - parole.debut_ns
            <= FENETRE_DE_FILE_NS[1]
        ]
        reperes = (
            _reperes_par_la_transcription(parole.debut_ns, mot, vidages, fin_son)
            if mot is not None
            else _reperes_par_le_vidage(
                parole.debut_ns,
                paroles[rang].debut_ns if rang < len(paroles) else None,
                vidages,
                fin_son,
            )
        )
        coupures.append(
            {
                "coupure": len(coupures) + 1,
                "prise_de_parole": rang,
                **reperes,
                "son_apres_debut_de_parole_ms": duree_ms(parole.debut_ns, fin_son),
                "file_avant_blocs": avant[-1] if avant else None,
                "file_apres_blocs": statistics.median_low(apres) if apres else None,
                "lectures_de_file_apres": apres,
                "retour_de_la_reponse_suivante_ms": retours.get(rang),
            }
        )
    return coupures


def analyser(
    mesure: str, dossier: Path, reglages: ReglagesDeLecture = LECTURE_DE_SYNTHESE
) -> dict[str, Any]:
    capture = dossier / f"{mesure}.pcap"
    envoyes = lire_paquets_son(
        capture, port_destination=None, port_source=PORT_SON_SIPP
    )
    recus = lire_paquets_son(capture, port_destination=PORT_SON_SIPP)
    instants = [p.t_ns for p in envoyes + recus]
    debut, fin = min(instants), max(instants)
    faux = lire(dossier / "faux.jsonl", debut, fin)
    relais = lire(dossier / "relais.jsonl", debut, fin)
    files = lectures_de_file(relais)
    vidages = commandes_de_vidage(relais)
    # Le même réglage pour les deux outils : ils s'accolent par le rang de la
    # prise de parole (trou T3 du plan).
    retours = {
        tour["tour"]: tour.get("retour")
        for tour in analyser_la_latence(mesure, dossier, reglages)["tours"]
    }
    return {
        "mesure": mesure,
        "commandes_de_vidage_du_fork": len(vidages),
        "lectures_de_file": len(files),
        "file_toutes_les_secondes": [f["blocs"] for f in files[::10]],
        "coupures": relever_les_coupures(
            envoyes, recus, faux, relais, retours, reglages
        ),
    }


def afficher(resultat: dict[str, Any]) -> None:
    print(
        f"Mesure {resultat['mesure']} : {len(resultat['coupures'])} coupure(s) de parole, "
        f"{resultat['commandes_de_vidage_du_fork']} commande(s) de vidage envoyée(s) par le fork, "
        f"{resultat['lectures_de_file']} lectures de la file"
    )
    colonnes = (
        ("coupure", 7),
        ("repere", 13),
        ("detection_ms", 12),
        ("vidage_envoye", 13),
        ("son_apres_detection_ms", 22),
        ("vidage_apres_debut_de_parole_ms", 31),
        ("son_apres_vidage_ms", 19),
        ("son_apres_debut_de_parole_ms", 28),
        ("file_avant_blocs", 16),
        ("file_apres_blocs", 16),
        ("retour_de_la_reponse_suivante_ms", 32),
    )
    print("  ".join(f"{nom:>{largeur}}" for nom, largeur in colonnes))
    for coupure in resultat["coupures"]:
        print("  ".join(f"{coupure[nom]!s:>{largeur}}" for nom, largeur in colonnes))
    print("File d'Asterisk, une lecture par seconde (blocs de 20 ms) :")
    print(" ", resultat["file_toutes_les_secondes"])


def principal(arguments: list[str]) -> int:
    if not arguments_positionnels(arguments):
        print(__doc__, file=sys.stderr)
        return 1
    mesure, dossier, reglages = lire_la_commande(arguments)
    resultat = analyser(mesure, dossier, reglages)
    (dossier / f"{mesure}.coupures.json").write_text(
        json.dumps(resultat, ensure_ascii=False, indent=1)
    )
    afficher(resultat)
    return 0


if __name__ == "__main__":
    sys.exit(principal(sys.argv[1:]))
