"""[.mark] Clôture du moteur, lot 3 : jumeau de ``test_p1f_lot8_source_typee.py`` pour la RÉSERVATION (demande du coordinateur 03/12, reprise 3 des suites V-7 : même famille « nom lu
par getattr qui n'est pas un membre déclaré de la source »). Chaque nom lu par ``getattr(source, "…")`` dans ``services/reservation`` est un membre du ``Protocol`` de la source réservation ;
la source du restaurant porte chacun de ces membres."""

from __future__ import annotations

import ast
import typing
from pathlib import Path

from api.services.reservation.source import Source
from api.services.restauration.source_reservation import SourceReservation

RACINE_API = Path(__file__).resolve().parents[3]
DOSSIERS = ("services/reservation",)


def _nom_de_la_source(noeud: ast.expr) -> bool:
    return (isinstance(noeud, ast.Name) and noeud.id == "source") or (isinstance(noeud, ast.Attribute) and noeud.attr in ("_source", "source"))


def _noms_lus_par_getattr() -> dict[str, list[str]]:
    lus: dict[str, list[str]] = {}
    for dossier in DOSSIERS:
        for fichier in sorted((RACINE_API / dossier).rglob("*.py")):
            chemin = fichier.relative_to(RACINE_API).as_posix()
            for noeud in ast.walk(ast.parse(fichier.read_text(encoding="utf-8"))):
                if (isinstance(noeud, ast.Call) and isinstance(noeud.func, ast.Name) and noeud.func.id == "getattr" and len(noeud.args) >= 2
                        and _nom_de_la_source(noeud.args[0]) and isinstance(noeud.args[1], ast.Constant) and isinstance(noeud.args[1].value, str)):
                    lus.setdefault(noeud.args[1].value, []).append(f"{chemin}:{noeud.lineno}")
    return lus


def test_chaque_nom_lu_par_getattr_est_un_membre_de_la_source_reservation():
    membres = set(typing.get_protocol_members(Source))
    lus = _noms_lus_par_getattr()
    assert "grand_groupe" in lus, lus   # le test lit bien ce qu'il garde (V-7 : le moteur demande le grand groupe à la source)
    manquants = {nom: ou for nom, ou in lus.items() if nom not in membres}
    assert manquants == {}


def test_la_source_du_restaurant_porte_chaque_membre_de_la_source_reservation():
    manquants = sorted(nom for nom in typing.get_protocol_members(Source) if not callable(getattr(SourceReservation, nom, None)))
    assert manquants == []
