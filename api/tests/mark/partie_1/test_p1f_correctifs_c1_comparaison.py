"""[.mark] Correctifs C1 (01/12), point 1 de l'audit complet de Pierre : une allergie, un retrait ou une consigne ne se comparent jamais par inclusion de texte (piège 33).

Client « Je suis allergique au lait. » (la commande reprise porte « lait de soja ») / avant : « lait » est jugé déjà dit parce que le mot est DANS « lait de soja » : il ne reste que
« lait de soja », aucune alerte / après : les deux sont gardés (mots entiers, élément par élément ; dans le doute, on garde les deux). Témoin : « noix » et « kiwi » (aucun mot commun),
et un texte redit à l'identique (« noix » puis « noix ») ne se double pas.

| Test | Ce qu'il prouve |
|---|---|
| paires, sens 1 et 2, réunion des allergies | lait / lait de soja, œuf / bœuf, ail / volaille, pois / poisson, noix / noix de coco : les deux restent |
| paires, retrait en note | « sans noix de coco » puis « sans noix » : les deux notés (et dans l'autre sens) |
| paires, consigne du livreur | la consigne qui contient seulement un mot d'une note de la fiche est gardée |
| paires, alerte de la fin | l'allergie dite, contenue dans le mot de celle de la commande reprise, alerte |
| inventaire (C1-c) | aucun ``in`` entre deux textes libres de note, d'allergie, de retrait ou de consigne dans le code : une seule fonction |
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from api.services.commande import etape as ETAPE
from api.services.commande import panier as P
from api.services.commande.moteur.articles import retrait_en_note
from api.services.commande.moteur.socle import CLE_NOTES_DU_GREFFIER
from api.services.commande.note import composer_la_note_de_commande, reunir_les_allergies
from api.services.restauration.caisse.envoi_a_la_fin import allergie_non_transmise

PAIRES = [("lait", "lait de soja"), ("œuf", "bœuf"), ("ail", "volaille"), ("pois", "poisson"), ("noix", "noix de coco")]
SENS = [(a, b) for a, b in PAIRES] + [(b, a) for a, b in PAIRES]


def _morceaux(texte: str | None) -> set[str]:
    return {m.strip().lower() for m in re.split(r"[,;]", texte or "") if m.strip()}


@pytest.mark.parametrize(("dite", "reprise"), SENS)
def test_les_deux_allergies_restent_quel_que_soit_le_sens(dite, reprise):
    """Client « allergique à {dite} » sur une commande reprise qui porte « {reprise} » : les deux sont gardées."""
    assert _morceaux(reunir_les_allergies(dite, reprise)) == {dite, reprise}, (dite, reprise, reunir_les_allergies(dite, reprise))


def test_temoin_noix_et_kiwi_gardes_et_un_texte_redit_ne_se_double_pas():
    assert _morceaux(reunir_les_allergies("noix", "kiwi")) == {"noix", "kiwi"}
    assert reunir_les_allergies("noix", "noix") == "noix"
    assert reunir_les_allergies("Noix", "noix, arachides") == "noix, arachides"  # un mot entier déjà dit n'est pas redit
    assert reunir_les_allergies("noix, arachides", "noix") == "noix, arachides"


@pytest.mark.parametrize(("premier", "second"), SENS)
def test_deux_retraits_ou_l_un_contient_le_mot_de_l_autre_sont_tous_les_deux_notes(premier, second):
    """Client « sans {premier} » puis « sans {second} » sur la même ligne : les deux retraits sont écrits en note de ligne."""
    ligne: dict = {"note": None}
    assert retrait_en_note({}, ligne, premier) and retrait_en_note({}, ligne, second)
    assert _morceaux(ligne["note"].replace(" ; ", ",")) == {f"sans {premier}", f"sans {second}"}, ligne["note"]


def test_temoin_un_retrait_redit_n_est_note_qu_une_fois():
    ligne: dict = {"note": None}
    retrait_en_note({}, ligne, "coriandre")
    retrait_en_note({}, ligne, "coriandre")
    assert ligne["note"] == "sans coriandre"


@pytest.mark.parametrize(("dans_la_note", "consigne"), SENS)
def test_la_consigne_du_livreur_qui_contient_un_mot_de_la_note_est_gardee(dans_la_note, consigne):
    note = composer_la_note_de_commande([{"texte": f"sans {dans_la_note}"}], {"consigne_livreur": f"sans {consigne}"})
    assert f"Pour le livreur : sans {consigne}" in note, note


def test_temoin_la_consigne_deja_dans_la_note_n_est_pas_redite():
    note = composer_la_note_de_commande([{"texte": "digicode 4512 ; sonner deux fois"}], {"consigne_livreur": "sonner deux fois"})
    assert note == "digicode 4512 ; sonner deux fois", note


def _fiche_reprise(reprise: str, dite: str) -> dict:
    p = P.nouveau()
    p["etape"] = ETAPE.ENREGISTREE
    p["enregistree"] = {"numero": "L1", "numero_court": "T1", "remplace": "L1", "ou_en_est": "pas_encore_partie"}
    p[ETAPE.CLE_ALLERGIE_DE_LA_REPRISE] = reprise
    p[CLE_NOTES_DU_GREFFIER] = {"allergie": dite}
    return {P.CLE: p}


@pytest.mark.parametrize(("dite", "reprise"), SENS)
def test_l_alerte_de_la_fin_part_quand_l_allergie_dite_est_contenue_dans_le_mot_de_celle_de_la_commande(dite, reprise):
    """Client (commande reprise « {reprise} ») « Au fait, allergique à {dite}. » puis raccroche : la cuisine ne connaît que « {reprise} » : l'alerte part avec « {dite} »."""
    assert allergie_non_transmise(_fiche_reprise(reprise, dite)) == ("L1", dite), (dite, reprise)


def test_temoin_l_allergie_deja_sur_la_commande_ne_declenche_aucune_alerte():
    assert allergie_non_transmise(_fiche_reprise("noix", "noix")) is None
    assert allergie_non_transmise(_fiche_reprise("noix, lait", "lait")) is None


RACINES = ("services/commande", "services/restauration/caisse", "services/restauration/carte_et_allergenes")
INCLUSION_DE_TEXTE = re.compile(r"norm\([^)]*\)\s+(?:not\s+)?in\s+norm\(|\bnote\s+(?:not\s+)?in\s+\(?(?:ligne|p)\b")


def test_inventaire_aucune_inclusion_de_texte_libre_ne_revient_dans_le_code():
    """C1-c, piège 33 : la seule comparaison des textes libres d'une note est ``note.deja_dit`` ; un ``norm(a) in norm(b)`` ou un ``note in ligne[...]`` qui revient fait échouer ce test."""
    racine = Path(__file__).resolve().parents[3]
    trouves = []
    for dossier in RACINES:
        for fichier in (racine / dossier).rglob("*.py"):
            for n, ligne in enumerate(fichier.read_text(encoding="utf-8").splitlines(), 1):
                if INCLUSION_DE_TEXTE.search(ligne) and not ligne.lstrip().startswith("#"):
                    trouves.append(f"{fichier.relative_to(racine).as_posix()}:{n}")
    assert not trouves, trouves


def test_inventaire_cumuler_de_la_fiche_ne_compare_que_par_deja_dit():
    """B2 (piège 33) : ``cumuler`` (``workflow/fiche_au_fil_de_leau.py``), qui tient les champs cumulatifs de la fiche (l'allergie du greffier), ne compare plus par sous-ensemble de mots ni par
    ``in`` : il passe par ``note.deja_dit``. Un ``<=``, un ``issubset`` ou un ``in`` qui revient dans sa fonction fait échouer ce test."""
    import ast

    racine = Path(__file__).resolve().parents[3]
    arbre = ast.parse((racine / "services" / "workflow" / "fiche_au_fil_de_leau.py").read_text(encoding="utf-8"))
    cumuler = next(n for n in ast.walk(arbre) if isinstance(n, ast.FunctionDef) and n.name == "cumuler")
    comparaisons = [type(op).__name__ for n in ast.walk(cumuler) if isinstance(n, ast.Compare) for op in n.ops if isinstance(op, (ast.LtE, ast.Lt, ast.In, ast.NotIn, ast.Gt, ast.GtE))]
    sous_ensembles = [n.attr for n in ast.walk(cumuler) if isinstance(n, ast.Attribute) and n.attr in {"issubset", "issuperset"}]
    appels = {n.func.id for n in ast.walk(cumuler) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    assert not comparaisons and not sous_ensembles and "deja_dit" in appels, (comparaisons, sous_ensembles, appels)
