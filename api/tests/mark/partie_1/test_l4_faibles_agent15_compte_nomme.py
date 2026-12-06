"""[.mark] Faibles du lot 4, agent 15 : la règle « Faibles agent 14 (3) » ne vise que le nombre NU.

Un compte d'articles précédé d'un déterminant ou d'une préposition, ou suivi d'un nom, n'est pas une durée : Délai 30, Client « une margherita et une reine » /
Agent « Comptez trente minutes pour vos deux pizzas. » passe. Un nombre nu suivi d'une condition ou d'un groupe de temps (« le samedi soir ») reste retenu.
"""

from __future__ import annotations

import pytest

from api.services.actions_communes.barriere_des_chiffres import chiffre_dans_la_phrase

FAITS = {"delai_minutes": 30}
PAROLES = ["Je voudrais une margherita et une reine s'il vous plaît"]


@pytest.mark.parametrize("phrase", [
    "Comptez trente minutes pour vos deux pizzas.",
    "Prêt dans trente minutes, vos deux pizzas vous attendront.",
    "Comptez trente minutes, le temps de cuire les deux pizzas.",
    "Comptez trente minutes pour deux pizzas.",
    "Comptez trente minutes, mes deux pizzas sont au four.",
])
def test_un_compte_d_articles_apres_une_duree_passe(phrase):
    assert not chiffre_dans_la_phrase(phrase, faits=FAITS, paroles=PAROLES), phrase


@pytest.mark.parametrize("phrase", [
    "Comptez trente minutes, quarante si ça bouchonne.",
    "Comptez trente minutes, quarante quand ça bouchonne.",
    "Comptez trente minutes, quarante le samedi soir.",
    "Comptez trente minutes, quarante en cas de rush.",
])
def test_un_nombre_nu_apres_une_duree_reste_retenu(phrase):
    assert chiffre_dans_la_phrase(phrase, faits=FAITS, paroles=PAROLES), phrase
