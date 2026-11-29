"""[.mark] Plan final Partie 1, lot 9b, E9b-7 : les découpes du texte et le routage par mots sont retirés ; les cases du contrat les remplacent."""

from __future__ import annotations

import pytest

from api.services.restauration.carte_et_allergenes import allergie_de_la_commande as A
from api.services.restauration.carte_et_allergenes import voir_un_article as V


@pytest.mark.parametrize("module, nom", [(V, "_SANS"), (V, "_CONTIENT"), (V, "_SANS_INGREDIENT"), (V, "ingredient_demande"), (A, "_LA_LISTE"),
                                         (A, "_est_la_liste_demandee"), (A, "_nomme_une_categorie"), (V, "_nomme_une_categorie")])
def test_le_nom_retire_n_existe_plus(module, nom):
    assert not hasattr(module, nom), f"{module.__name__}.{nom}"
