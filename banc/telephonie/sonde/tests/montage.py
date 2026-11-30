"""Montage commun des tests : des paquets écrits en instants, sans fichier.

T0 n'est jamais 0 : latence.py prend un instant nul pour « pas de parole en
cours » (trou T5 du plan). « T0 + 250 » se lit T0 + 250 ms."""

from __future__ import annotations

from analyser import Paquet

T0 = 1_000_000_000_000
NIVEAU_DE_SON = 5600.0
PAS_MS = 20


def ms(valeur: float) -> int:
    """L'instant T0 + valeur millisecondes, en nanosecondes."""
    return T0 + round(valeur * 1_000_000)


def paquets(debut_ms: float, fin_ms: float, niveau: float) -> list[Paquet]:
    """Un paquet toutes les 20 ms de T0 + debut à T0 + fin, bornes comprises."""
    nombre = round((fin_ms - debut_ms) / PAS_MS) + 1
    return [Paquet(ms(debut_ms + rang * PAS_MS), 0, niveau) for rang in range(nombre)]


def son(debut_ms: float, fin_ms: float) -> list[Paquet]:
    return paquets(debut_ms, fin_ms, NIVEAU_DE_SON)


def blanc(debut_ms: float, fin_ms: float) -> list[Paquet]:
    return paquets(debut_ms, fin_ms, 0.0)


def numerotes(liste: list[Paquet]) -> list[Paquet]:
    """La même liste, chaque paquet numéroté par son rang."""
    return [Paquet(p.t_ns, rang, p.niveau) for rang, p in enumerate(liste)]
