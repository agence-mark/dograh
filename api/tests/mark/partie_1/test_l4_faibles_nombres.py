"""[.mark] Faibles du lot 4, Q-N23 (Faibles-2, 06/12 02 h 00, appliquée en attendant Evan) : une heure n'est jamais une quantité ni une durée.
« 20h », « 20 h 30 » dits par la personne ne couvrent jamais le nombre 20 (ni 30) dans une phrase du modèle.
Client « Pour 20 h 30. » / Agent « Comptez vingt minutes. » : retenue (le 20 n'est pas une valeur dite) ; Agent « Pour vingt heures trente. » : passe (une heure couvre une heure)."""

from __future__ import annotations

import pytest

from api.services.actions_communes.barriere_des_chiffres import chiffre_dans_la_phrase, nombre_nu_apres_une_duree
from api.services.actions_communes.forme import CASE_D_UN_NOMBRE, valeur_dite_par_elle

HEURES_DITES = ["pour 20 h", "pour 20 h 30", "à 20 heures", "20 heures 30", "vers vingt heures", "pour vingt heures trente"]


@pytest.mark.parametrize("parole", HEURES_DITES)
def test_une_heure_dite_ne_vaut_jamais_la_quantite_ou_la_duree_vingt(parole):
    assert not valeur_dite_par_elle(20, CASE_D_UN_NOMBRE, [parole]), parole
    assert not valeur_dite_par_elle(30, CASE_D_UN_NOMBRE, [parole]), parole
    assert chiffre_dans_la_phrase("Comptez vingt minutes.", paroles=[parole]), parole  # retenue : « vingt » n'est pas une valeur dite
    assert chiffre_dans_la_phrase("Je note 20 pizzas.", paroles=[parole]), parole  # en chiffres : « vingt pizzas » en lettres n est jamais contrôlé, avec ou sans parole (comportement d avant)


@pytest.mark.parametrize("parole", HEURES_DITES)
def test_temoin_une_heure_dite_couvre_la_meme_heure_dite_par_le_modele(parole):
    assert valeur_dite_par_elle(20, CASE_D_UN_NOMBRE, [parole], heure=True)


def test_temoin_vingt_heures_trente_couvre_vingt_heures_trente():
    assert not chiffre_dans_la_phrase("Pour vingt heures trente.", paroles=["pour 20 h 30"])
    assert not chiffre_dans_la_phrase("Pour vingt heures trente.", paroles=["pour vingt heures trente"])


def test_temoin_une_quantite_dite_reste_une_quantite():
    assert valeur_dite_par_elle(20, CASE_D_UN_NOMBRE, ["je voudrais 20 pizzas"])
    assert not chiffre_dans_la_phrase("Je note vingt pizzas.", paroles=["je voudrais 20 pizzas"])


def test_un_nombre_nu_apres_une_duree_n_est_pas_excuse_par_une_heure_dite():
    assert nombre_nu_apres_une_duree("Comptez trente minutes, peut-être vingt.", ["pour 20 h"])


def test_temoin_une_quantite_dite_avec_une_heure_reste_dite():
    """Q-N23 : « deux pizzas pour 20 h » : la quantité deux reste dite (rien de perdu), l'heure 20 ne vaut pas une quantité."""
    paroles = ["je voudrais deux pizzas pour 20 h", "20 pizzas pour 20 h"]
    assert valeur_dite_par_elle(2, CASE_D_UN_NOMBRE, paroles[:1])
    assert not valeur_dite_par_elle(20, CASE_D_UN_NOMBRE, paroles[:1])
    assert valeur_dite_par_elle(20, CASE_D_UN_NOMBRE, paroles[1:])


def test_une_quantite_en_chiffres_dite_en_lettres_par_la_personne_reste_dite():
    """Faible (audit, 06/12) : la version qui prouve de « une quantité dite reste une quantité » : « 20 pizzas » en chiffres face à « vingt pizzas » dit en lettres
    par la personne passe ; la même phrase sans cette parole, ou face à une autre quantité, est retenue (un chiffre hors des paroles). Vue rouge par mutation de la lecture des lettres."""
    assert valeur_dite_par_elle(20, CASE_D_UN_NOMBRE, ["je voudrais vingt pizzas"])
    assert not chiffre_dans_la_phrase("Je note 20 pizzas.", paroles=["je voudrais vingt pizzas"])
    assert chiffre_dans_la_phrase("Je note 20 pizzas.", paroles=[])
    assert chiffre_dans_la_phrase("Je note 20 pizzas.", paroles=["je voudrais deux pizzas"])


FAITS_30 = {"delai_minutes": 30}


@pytest.mark.parametrize("phrase", [
    "Je vous en mets deux si vous voulez.",
    "Il vous en faut trois si vous êtes trois ?",
    "Deux pizzas si possible, c'est noté.",
    "Deux pizzas, trente minutes.",
    "Comptez trente minutes.",
])
def test_temoin_une_phrase_juste_n_est_pas_retenue(phrase):
    """Moyen 1 (audit, 06/12) : un nombre hors des faits suivi de « si » n'est une durée que si une durée précède dans la phrase (Q-N25 : « Comptez vingt si ça va vite »)."""
    assert not chiffre_dans_la_phrase(phrase, faits=FAITS_30), phrase


@pytest.mark.parametrize("phrase", [
    "Comptez vingt si ça va vite.",
    "Comptez vingt, si ça va vite.",
    "Comptez vingt, trente minutes.",
    "Comptez trente minutes, trente-cinq au plus.",
    "Comptez trente minutes, quarante maximum.",
    "Comptez une petite heure.",
])
def test_une_duree_que_le_code_ne_dit_pas_reste_retenue_malgre_la_virgule(phrase):
    """Moyen 2 (audit, 06/12) : la virgule est une respiration ; avec un délai réel de 30, ces durées ne sont dans aucun fait."""
    assert chiffre_dans_la_phrase(phrase, faits=FAITS_30), phrase


@pytest.mark.parametrize("phrase", [
    "Comptez trente minutes, je vous en mets deux au plus.",
    "Comptez une demi-heure, trente minutes.",
])
def test_une_phrase_juste_n_est_pas_retenue_borne_et_redite(phrase):
    """P1 (l'agent 11, 06/12) : « au plus » ne rend un nombre nu suspect que juste après une durée dite ; une demi-heure redite « trente minutes » est la même durée que le délai."""
    assert not chiffre_dans_la_phrase(phrase, faits=FAITS_30), phrase


@pytest.mark.parametrize("phrase", [
    "Comptez une demi-heure, quarante minutes.",
    "Comptez trente minutes, trente-cinq au plus.",
    "Comptez trente minutes, quarante maximum.",
    "Comptez vingt, trente minutes.",
    "Comptez une petite heure.",
    "Comptez vingt, si ça va vite.",
])
def test_une_fausse_duree_reste_retenue_apres_la_borne_et_la_redite(phrase):
    assert chiffre_dans_la_phrase(phrase, faits=FAITS_30), phrase
