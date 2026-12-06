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


# --- Agent 13 (06/12) : une durée dite plus tôt compte, sauf nouveau sujet entre elle et le nombre ---
@pytest.mark.parametrize("phrase", [
    "Comptez trente minutes, voire quarante si ça bouchonne.",
    "Comptez trente minutes environ, quarante si ça bouchonne.",
    "Il faut compter, disons, vingt si ça roule.",
    "Comptez trente minutes, ou quarante si ça bouchonne.",
    "Comptez trente minutes, sinon quarante si ça bouchonne.",
    "Comptez trente minutes, mettons quarante si ça bouchonne.",
    "Comptez trente minutes, et même quarante si ça bouchonne.",
    "Comptez trente minutes, jusqu'à quarante si ça bouchonne.",
])
def test_une_duree_dite_plus_tot_compte_malgre_les_petits_mots(phrase):
    assert chiffre_dans_la_phrase(phrase, faits=FAITS_30), phrase


@pytest.mark.parametrize("phrase", [
    "Comptez trente minutes, je vous en mets deux si vous voulez.",
    "Je vous en mets deux si vous voulez.",
    "Deux pizzas, trente minutes, c'est noté.",
    "Comptez trente minutes, on vous en met deux si vous voulez.",
])
def test_un_nouveau_sujet_coupe_la_duree(phrase):
    assert not chiffre_dans_la_phrase(phrase, faits=FAITS_30), phrase


@pytest.mark.parametrize("phrase", [
    "Comptez trente minutes, quarante s'il y a du monde.",
    "Comptez trente minutes, voire quarante s'il pleut.",
    "Quarante si ça bouchonne, sinon trente minutes.",
    "Quarante, si ça bouchonne, sinon trente minutes.",
    "Trente minutes, il faut parfois quarante si ça bouchonne.",
    "Trente minutes, il en faut parfois quarante si ça bouchonne.",
    "Comptez trente minutes, quarante quand ça bouchonne.",
    "Comptez trente minutes, quarante le samedi soir.",
    "Comptez trente minutes, quarante en cas de rush.",
])
def test_un_nombre_hors_des_faits_pres_d_une_duree_est_retenu_quel_que_soit_le_mot_suivant(phrase):
    assert chiffre_dans_la_phrase(phrase, faits=FAITS_30), phrase


@pytest.mark.parametrize("phrase", [
    "Comptez trente minutes, je vous en mets deux si vous voulez.",
    "Je vous en mets deux si vous voulez.",
    "Deux pizzas, trente minutes, c'est noté.",
    "Comptez trente minutes.",
    "Une demi-heure, trente minutes.",
])
def test_les_phrases_justes_restent_passantes_apres_le_durcissement(phrase):
    assert not chiffre_dans_la_phrase(phrase, faits=FAITS_30), phrase


def _menu(n: int, nom: str, offerte: bool) -> dict:
    return {"n": n, "nom": nom, "choix": [], **({"offerte_dite": True} if offerte else {})}


async def test_cadeau_dans_le_nom_vise_la_ligne_de_ce_nom():
    p = {"lignes": [_menu(1, "Menu cadeau", False), _menu(2, "Menu enfant", True)]}
    ligne, refus = await articles._trouver_la_ligne(p, "menu cadeau")
    assert refus is None and ligne["n"] == 1, refus and (refus.statut, refus.faits)


async def test_deux_lignes_au_nom_cadeau_sont_ambigues():
    p = {"lignes": [_menu(1, "Menu cadeau", False), _menu(2, "Menu cadeau", False)]}
    _, refus = await articles._trouver_la_ligne(p, "menu cadeau")
    assert refus is not None and refus.statut == "AMBIGU", refus and refus.statut
