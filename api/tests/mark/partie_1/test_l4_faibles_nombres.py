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
