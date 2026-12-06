"""[.mark] Faibles de l'audit 22 (P2 du lot propreté) : le lien d'une plage tient compte de la ponctuation, « et » ne lie qu'après « entre ».

Réservation pour 6 personnes à 20 h ; un fait du tour dit « Maximum 8, à 22 h ».
Client : « Oui, c'est bon. » / Agent : « Six personnes à vingt heures, huit personnes maximum. » : passe (le 8 est un compte du fait).
« Entre 8 et 10 personnes » est une plage de 8 à 10 : jamais la fausse valeur « 810 ».
"""

import pytest

from api.services.actions_communes.barriere_des_chiffres import _comptes_d_un_fait, porte_les_chiffres
from api.services.actions_communes.forme import valeurs_et_places

ATTENDUS = {"personnes": "6", "heure": "vingt heures"}


@pytest.mark.parametrize("fait", ["Maximum 8, à 22 h", "Maximum 8 ; à 22 h", "8 et 22 h", "Maximum 8 et 22 h"])
def test_une_ponctuation_ou_un_et_sans_entre_n_est_pas_une_plage(fait):
    assert "8" in _comptes_d_un_fait(fait)


def test_la_phrase_juste_passe_avec_un_compte_suivi_d_une_virgule():
    assert porte_les_chiffres("Six personnes à vingt heures, huit personnes maximum.", ATTENDUS, ["Maximum 8, à 22 h"])


@pytest.mark.parametrize("fait", ["Ouvert de 19 à 22 h", "Ouvert entre 19 et 22 h", "Ouvert entre 8 et 22 h", "Ouvert de dix-neuf à vingt-deux heures"])
def test_une_vraie_plage_d_heures_reste_une_plage(fait):
    assert not (_comptes_d_un_fait(fait) & {"8", "19", "22"})


@pytest.mark.parametrize("texte", ["Entre 8 et 10 personnes", "Entre huit et dix personnes"])
def test_entre_deux_nombres_donne_deux_valeurs(texte):
    places, _ = valeurs_et_places(texte)
    assert [v for _, _, v, _ in places] == ["8", "10"]


@pytest.mark.parametrize("texte, attendu", [("vingt et un", "21"), ("soixante et onze", "71"), ("trente et une", "31")])
def test_vingt_et_un_reste_un_seul_nombre(texte, attendu):
    places, _ = valeurs_et_places(texte)
    assert [v for _, _, v, _ in places] == [attendu]
