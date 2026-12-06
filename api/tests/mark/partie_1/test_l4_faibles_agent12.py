"""[.mark] Faibles du lot 4, agent 12 (06/12) : tests neufs.

1. La durée doit précéder JUSTE avant le nombre (sans traverser un nouveau verbe ou sujet) : Client « Dans combien de temps ? » / Agent « Comptez trente minutes, je vous en mets deux si vous voulez. » passe.
2. Q-N26 (coordinateur) : « offert », « gratuit », « cadeau »… dans le nom dit désignent la ligne OFFERTE : Client « Le Coca offert, mettez-le en Zéro. » / Agent : vise la ligne offerte.
3. La demi-heure redite se compare au DÉLAI seul, dans les deux ordres : avec un total de 30 € et un délai de 45, « Comptez une demi-heure, trente minutes. » est retenue.
"""

from __future__ import annotations

import pytest

from api.services.actions_communes.barriere_des_chiffres import chiffre_dans_la_phrase
from api.services.commande.moteur import articles

FAITS_30 = {"delai_minutes": 30}


@pytest.mark.parametrize("phrase", [
    "Comptez trente minutes, je vous en mets deux si vous voulez.",
    "Je vous en mets deux si vous voulez.",
])
def test_une_duree_loin_derriere_une_virgule_n_annonce_pas_le_nombre(phrase):
    assert not chiffre_dans_la_phrase(phrase, faits=FAITS_30), phrase


@pytest.mark.parametrize("phrase", [
    "Comptez vingt si ça va vite.",
    "Comptez vingt, si ça va vite.",
    "Comptez trente minutes, quarante si ça bouchonne.",
    "Vingt minutes si ça va vite.",
])
def test_une_duree_juste_avant_le_nombre_reste_retenue(phrase):
    assert chiffre_dans_la_phrase(phrase, faits=FAITS_30), phrase


def _coca(n: int, offerte: bool) -> dict:
    return {"n": n, "nom": "Coca-Cola", "choix": [], **({"offerte_dite": True} if offerte else {})}


@pytest.mark.parametrize("dit", ["coca offert", "coca offerte", "coca gratuit", "coca gratuite", "coca cadeau", "le coca offert"])
async def test_un_mot_d_offre_dans_le_nom_vise_la_ligne_offerte(dit):
    p = {"lignes": [_coca(1, False), _coca(2, True)]}
    ligne, refus = await articles._trouver_la_ligne(p, dit)
    assert refus is None and ligne["n"] == 2, (dit, refus and (refus.statut, refus.faits))


async def test_un_mot_d_offre_sans_ligne_offerte_n_est_pas_la_payee():
    p = {"lignes": [_coca(1, False), _coca(2, False)]}
    _, refus = await articles._trouver_la_ligne(p, "coca offert")
    assert refus is not None, "aucune ligne offerte : pas la payée"


async def test_sans_mot_d_offre_la_regle_de_la_reprise_a_reste():
    p = {"lignes": [_coca(1, True), _coca(2, False)]}
    ligne, refus = await articles._trouver_la_ligne(p, "coca")
    assert refus is None and ligne["n"] == 2


@pytest.mark.parametrize("phrase", [
    "Comptez trente minutes, une demi-heure.",
    "Comptez une demi-heure, trente minutes.",
    "Une demi-heure, trente minutes.",
])
def test_la_demi_heure_redite_passe_dans_les_deux_ordres_avec_un_delai_de_trente(phrase):
    assert not chiffre_dans_la_phrase(phrase, faits=FAITS_30), phrase


@pytest.mark.parametrize("phrase", ["Comptez une demi-heure, trente minutes.", "Comptez trente minutes, une demi-heure."])
def test_la_demi_heure_redite_ne_se_compare_qu_au_delai_pas_au_total(phrase):
    faits = {"delai_minutes": 45, "pieces": 30}
    assert chiffre_dans_la_phrase(phrase, faits=faits), phrase
