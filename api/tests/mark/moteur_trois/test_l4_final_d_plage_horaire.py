"""[.mark] Clôture du lot 4, final d : le premier nombre d'une plage horaire d'un fait n'est pas un nombre de personnes.

Réservation pour 6 personnes à 20 h ; un fait du tour dit « Ouvert de 19 à 22 h ».
Client : « Oui, c'est bon. » / Agent : « Six personnes à vingt heures, dix-neuf personnes ? » : retenue (le 19 est une heure d'ouverture).
Client : « Oui, c'est bon. » / Agent : « Nous sommes ouverts de dix-neuf à vingt-deux heures, six personnes à vingt heures, c'est noté » : passe.
"""

import pytest

from api.services.actions_communes.barriere_des_chiffres import _comptes_d_un_fait, porte_les_chiffres

ATTENDUS = {"personnes": "6", "heure": "vingt heures"}


@pytest.mark.parametrize("fait", [
    "Ouvert de 19 à 22 h",
    "Ouvert de 19 h à 22 h",
    "Ouvert entre 19 et 22 h",
    "Ouvert 19 h - 22 h",
    "Ouvert de 19 h à 22 h 30",
    "Ouvert de dix-neuf à vingt-deux heures",
])
def test_une_plage_horaire_n_est_pas_un_compte(fait):
    assert not (_comptes_d_un_fait(fait) & {"19", "22"})


@pytest.mark.parametrize("fait", ["Ouvert de 19 à 22 h", "Ouvert entre 19 et 22 h", "Ouvert 19 h - 22 h", "Ouvert de 19 h à 22 h"])
def test_dix_neuf_personnes_est_retenu(fait):
    assert not porte_les_chiffres("Six personnes à vingt heures, dix-neuf personnes.", ATTENDUS, [fait])


def test_un_compte_d_un_fait_reste_un_compte():
    assert "8" in _comptes_d_un_fait("Maximum 8 personnes, ouvert de 19 à 22 h")


def test_la_phrase_juste_passe():
    assert porte_les_chiffres("Nous sommes ouverts de dix-neuf à vingt-deux heures, six personnes à vingt heures, c'est noté", ATTENDUS, ["Ouvert de 19 à 22 h"])
