"""[.mark] Clôture du lot 4, final c, point 1 : un délai rendu en 20.0 ou "20" est une durée, jamais un montant.

Client : « C'est combien ? » / Agent : « Ça fait vingt euros. » (le retour dit delai_minutes 20.0 ou "20") : retenue.
Client : « Ça prend combien de temps ? » / Agent : « Comptez vingt minutes. » : passe.
"""

import pytest

from api.services.actions_communes.barriere_des_chiffres import chiffre_dans_la_phrase


@pytest.mark.parametrize("delai", [20.0, "20", " 20 "])
def test_un_delai_en_valeur_entiere_n_est_pas_un_montant(delai):
    assert chiffre_dans_la_phrase("Ça fait vingt euros.", faits={"delai_minutes": delai})
    assert not chiffre_dans_la_phrase("Comptez vingt minutes.", faits={"delai_minutes": delai})


@pytest.mark.parametrize("delai", [20.5, "vingt", "20 euros", None, True])
def test_un_delai_non_convertible_n_est_admis_sous_aucune_forme(delai):
    assert chiffre_dans_la_phrase("Ça fait vingt euros.", faits={"delai_minutes": delai})
    assert chiffre_dans_la_phrase("Comptez vingt minutes.", faits={"delai_minutes": delai})
