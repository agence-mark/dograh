"""[.mark] Clôture du lot 4, final c (agent 21) : deux faibles de l'audit de l'agent 20.

1. ``faits_du_refus`` : un ``delai_minutes`` en 20.0 ou "20" reste un délai annoncé.
   Client : « Ça prend combien de temps ? » / Agent : « Comptez vingt minutes. » : passe.
2. Un fait écrit en texte qui contient une heure n'est écarté que pour son heure : son nombre de personnes reste connu.
   Fait « Complet pour 8 personnes à 20 h » : « Complet pour huit personnes à vingt heures ; quatre personnes à vingt heures, je confirme ? » passe.
   Règle « Au-delà de 10 personnes le midi » : « Au-delà de dix personnes le midi ; quatre personnes à vingt heures, je confirme ? » passe.
"""

import pytest

from api.services.actions_communes.barriere_des_chiffres import chiffre_dans_la_phrase, porte_les_chiffres
from api.services.actions_communes.du import faits_du_refus


@pytest.mark.parametrize("delai", [20, 20.0, "20"])
def test_un_delai_en_valeur_entiere_reste_annonce_par_le_refus(delai):
    faits = faits_du_refus({"faits": {"delai_minutes": delai}})
    assert not chiffre_dans_la_phrase("Comptez vingt minutes.", faits=faits)
    assert chiffre_dans_la_phrase("Ça fait vingt euros.", faits=faits)


ATTENDUS = {"personnes": "4", "heure": "vingt heures"}
FAITS = {"personnes": 4, "heure": "vingt heures"}


@pytest.mark.parametrize("fait, phrase", [
    ("Complet pour 8 personnes à 20 h", "Complet pour huit personnes à vingt heures ; quatre personnes à vingt heures, je confirme ?"),
    ("Au-delà de 10 personnes le midi", "Au-delà de dix personnes le midi ; quatre personnes à vingt heures, je confirme ?"),
])
def test_un_fait_texte_avec_une_heure_garde_son_nombre_de_personnes(fait, phrase):
    assert porte_les_chiffres(phrase, ATTENDUS, [FAITS, fait])


def test_le_20_d_une_heure_d_un_fait_texte_n_admet_pas_vingt_personnes():
    assert not porte_les_chiffres("Quatre personnes à vingt heures, vingt couverts", ATTENDUS, [FAITS, "Complet pour 8 personnes à 20 h"])
