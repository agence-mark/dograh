"""[.mark] Clôture du lot 4, relecteurs finaux, défaut 3 : une durée en mots est dite par le code, avec ou sans mot devant « quart d'heure », et « demie-heure » comme « demi-heure ».

Client : « Et ça prend combien de temps ? » / Agent : « Un petit quart d'heure. » avec un délai de trente minutes : retenue (avant : dite). Une durée égale au délai reste dite (règle déjà en place).
"""

from __future__ import annotations

import pytest

from api.services.actions_communes.barriere_des_chiffres import chiffre_dans_la_phrase

QUART_D_HEURE_SANS_ARTICLE = ["Un petit quart d'heure.", "Un bon quart d'heure.", "Quart d'heure maximum.", "Comptez environ quart d'heure."]


@pytest.mark.parametrize("phrase", QUART_D_HEURE_SANS_ARTICLE)
def test_un_quart_d_heure_decore_est_retenu_si_le_delai_est_autre(phrase):
    assert chiffre_dans_la_phrase(phrase, faits={"delai_minutes": 30}), phrase


@pytest.mark.parametrize("phrase", ["Comptez une demie-heure.", "Comptez une demie heure.", "Une petite demie-heure."])
def test_demie_heure_est_retenue_si_le_delai_est_autre(phrase):
    assert chiffre_dans_la_phrase(phrase, faits={"delai_minutes": 45}), phrase


def test_voisins_inchanges():
    """Règle en place (Pierre 12, P1) : une durée en mots est dite par le code, même égale au délai : « un quart d'heure » (15) et « une demi-heure » (30) restent retenus."""
    assert chiffre_dans_la_phrase("Comptez un quart d'heure.", faits={"delai_minutes": 15})
    assert chiffre_dans_la_phrase("Comptez une demi-heure.", faits={"delai_minutes": 30})
    assert chiffre_dans_la_phrase("Comptez une demie-heure.", faits={"delai_minutes": 30})  # « demie-heure » suit « demi-heure »
    assert not chiffre_dans_la_phrase("Votre commande sera prête rapidement.", faits={"delai_minutes": 30})
