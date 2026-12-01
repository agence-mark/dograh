"""[.mark] Tranche des correctifs A, T63a : « sans kiwi ni fraise » se lit morceau par morceau (``chercher_par_ingredient``).

Avant : la chose entière (« kiwi et fraise ») devait tenir dans UN seul ingrédient : la salade « kiwi, fraise » était donnée « sans », alors qu'elle contient les deux.
Règle : l'article contient la chose si UN morceau y est ; il est « sans » seulement si TOUS les morceaux sont absents ; un doute sur un morceau reste un doute."""

from __future__ import annotations

from types import SimpleNamespace

from api.services.restauration.carte_et_allergenes import voir_un_article as V
from api.tests.mark.partie_1.aides_signal import Carte, article_de_carte as article

REGLES = SimpleNamespace()
SALADE = article("Salade de fruits", None, ["kiwi", "fraise"])
KIWI = article("Kiwi seul", None, ["kiwi"])
MELON = article("Melon", None, ["melon"])


async def _chercher(chose: str, *, contient: bool):
    return (await V.chercher_par_ingredient(Carte([SALADE, KIWI, MELON]), {}, REGLES, chose, contient=contient)).faits


async def test_sans_kiwi_ni_fraise_ne_donne_pas_la_salade_qui_contient_les_deux():
    assert (await _chercher("kiwi et fraise", contient=False))["articles"] == ["Melon"]
    assert (await _chercher("kiwi, fraise", contient=False))["articles"] == ["Melon"]


async def test_qui_contient_kiwi_et_fraise_donne_ceux_qui_ont_l_un_des_deux():
    assert (await _chercher("kiwi et fraise", contient=True))["articles"] == ["Salade de fruits", "Kiwi seul"]


async def test_une_chose_simple_ne_bouge_pas():
    assert (await _chercher("kiwi", contient=False))["articles"] == ["Melon"]
    assert (await _chercher("kiwi", contient=True))["articles"] == ["Salade de fruits", "Kiwi seul"]
