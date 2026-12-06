"""[.mark] Chantier Partie 1, tranche 10B-f2 (D4) : X24 par MOTIFS. Les sources du gabarit ne portent aucune valeur de restaurant, même sans nom propre :
un numéro de téléphone, une heure, un montant en euros, une rue. Couvre aussi ``6.json`` (lecture), ``ecarts_v7.json``, ``attentes.json`` et ``styles.json``.

La liste blanche est EXACTE (fichier, motif, extrait) et justifiée ; un extrait qui n'est plus là fait échouer le test (pas de liste blanche qui s'épaissit en silence).
"""

from __future__ import annotations

import re

import pytest

from api.tests.mark.partie_1.test_p1f_lot10b_f2_valeurs import GABARIT, _sources_du_gabarit

MOTIFS = {
    "telephone": re.compile(r"(?<!\d)(?:\+33|0033|0)\s?[1-9](?:[\s.\-]?\d{2}){4}(?!\d)"),
    "heure": re.compile(r"(?<!\d)(?:[01]?\d|2[0-3])\s?(?:h\s?[0-5]\d|h(?![a-zà-ÿ])|:[0-5]\d)(?!\d)", re.IGNORECASE),
    "euros": re.compile(r"\d+(?:[.,]\d+)?\s?(?:€|euros?\b)", re.IGNORECASE),
    "rue": re.compile(r"\b(?:\d+\s?(?:bis|ter)?\s*,?\s*)?(?:rue|avenue|boulevard|bd|chemin|place|impasse|allée|route|quai)\s+(?:de\s+la\s+|de\s+l['’]|du\s+|des\s+|de\s+|d['’])?[A-ZÉ][\wéèêàç\-]+"),
}
# Les fichiers en plus de ceux de X24 (``_sources_du_gabarit``) : la lecture des chiffres, l'historique des écarts, les attentes et les styles.
EN_PLUS = ("textes/gemma-4/contrats/6.json", "textes/gemma-4/banc/ecarts_v7.json", "attentes.json", "styles.json")
# (fichier, motif, extrait exact) : une heure dite par un APPELANT dans un scénario générique, ou la date-heure d'une décision d'Evan, jamais une valeur d'un restaurant.
LISTE_BLANCHE = {
    ("serie_de_base.json", "heure", "20 h 30"): "heure dite par l'appelant dans un scénario de la série de base (« demain soir 20 h 30 »), la même sur chaque carte",
    ("serie_de_base.json", "heure", "21 h"): "heure dite par l'appelant (« on arrivera vers 21 h »), scénario générique",
    ("textes/gemma-4/banc/ecarts_v7.json", "heure", "20 h 53"): "horodatage d'une consigne d'Evan (29/11) dans l'historique des écarts, pas une horaire d'ouverture",
}


def _sources() -> dict[str, str]:
    sources = dict(_sources_du_gabarit())
    for nom in EN_PLUS:
        sources[nom] = (GABARIT / nom).read_text(encoding="utf-8")
    return sources


def _trouves(sources: dict[str, str]) -> set[tuple[str, str, str]]:
    return {(nom, motif, m.group(0).strip()) for nom, texte in sources.items() for motif, regle in MOTIFS.items() for m in regle.finditer(texte)}


def test_x24_motifs_aucun_numero_heure_montant_ou_rue_dans_les_sources_du_gabarit():
    trouves = _trouves(_sources())
    assert not (trouves - set(LISTE_BLANCHE)), sorted(trouves - set(LISTE_BLANCHE))


def test_x24_motifs_la_liste_blanche_ne_garde_que_ce_qui_existe_encore():
    assert set(LISTE_BLANCHE) <= _trouves(_sources()), sorted(set(LISTE_BLANCHE) - _trouves(_sources()))


def test_x24_motifs_les_fichiers_en_plus_sont_lus():
    sources = _sources()
    assert set(EN_PLUS) <= set(sources) and all(len(sources[n]) > 50 for n in EN_PLUS)


@pytest.mark.parametrize(
    ("motif", "intrus"),
    [("telephone", "appelez le 03 44 12 34 56"), ("telephone", "au +33344123456"), ("heure", "ouvert de 11:07 à 14:13"), ("heure", "fermé à 22 h 15"),
     ("euros", "minimum 15 euros"), ("euros", "livraison 2,50 €"), ("rue", "12 rue de la République"), ("rue", "au quai des Mariniers")],
)
def test_x24_motifs_chaque_motif_voit_rouge_quand_on_reinjecte_une_valeur(motif, intrus):
    """Chaque motif est vu rouge : une valeur de restaurant glissée dans une source est trouvée, jamais écartée par la liste blanche."""
    source = {"textes_a_trous/essai.txt": f"Bienvenue. {intrus}. Que puis-je faire ?"}
    trouves = _trouves(source)
    assert any(m == motif for _f, m, _x in trouves) and not (trouves <= set(LISTE_BLANCHE)), trouves
