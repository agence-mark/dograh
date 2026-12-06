"""[.mark] Clôture du lot 4, final c, point 2 : une heure ne rend jamais admis un nombre de personnes, et l'inverse.

Réservation pour 4 personnes à 20 h (faits : personnes 4, heure « vingt heures »).
Client : « Oui, c'est bon. » / Agent : « Quatre personnes à vingt heures, ou vingt personnes ? » : retenue (le 20 de l'heure n'est pas un nombre de personnes).
Client : « Oui, c'est bon. » / Agent : « Vingt heures, quatre personnes, je confirme ? » : passe.
« Vingt heures, vingt personnes » seule est déjà retenue (le nombre de personnes exigé n'est pas dit).
"""

import pytest

from api.services.actions_communes.barriere_des_chiffres import porte_les_chiffres

ATTENDUS = {"personnes": "4", "heure": "vingt heures"}
FAITS = {"personnes": 4, "prenom": "Paul", "heure": "vingt heures"}


@pytest.mark.parametrize("phrase", [
    "Vingt heures, vingt personnes, je confirme ?",
    "Quatre personnes à vingt heures, ou vingt personnes ?",
    "Pour quatre personnes, soit vingt personnes à vingt heures ?",
    "Quatre personnes à vingt heures, vingt couverts, je confirme ?",
    "Quatre personnes à 20 h, 20 couverts, je confirme ?",
])
def test_une_heure_ne_rend_pas_admis_un_nombre_de_personnes(phrase):
    assert not porte_les_chiffres(phrase, ATTENDUS, FAITS)


@pytest.mark.parametrize("phrase", [
    "Vingt heures, quatre personnes, je confirme ?",
    "Quatre personnes à vingt heures, c'est bon ?",
])
def test_les_bonnes_valeurs_passent(phrase):
    assert porte_les_chiffres(phrase, ATTENDUS, FAITS)


def test_l_ancien_compte_d_un_changement_reste_connu():
    assert porte_les_chiffres("Votre table passe de quatre personnes à six personnes, à vingt heures, c'est bon ?", {"personnes": "6", "heure": "vingt heures"}, [{"personnes": 4}])
