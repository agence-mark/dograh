"""[.mark] Lot 4, faibles 2 de la barrière des chiffres (moyen ancien, audit des faibles, décisions du coordinateur 05/12 03 h 27).

Une espace insécable ou un caractère invisible entre deux mots ne cache jamais une valeur : la phrase est lue comme avec une espace normale. Famille :
les durées, les montants, les nombres collés, le nombre nu après une durée, avant ou après l'unité (la correction du 04/12 17 h 39 ne couvrait que les heures).

| Test | Ce qu'il prouve |
|---|---|
| ``test_une_espace_speciale_ne_cache_pas_la_duree`` | fait à 45 : « Comptez vingt<U+00A0>minutes. » (et U+202F, U+2009, U+2007, U+3000, U+200B, U+2060, U+FEFF, U+200D, U+00AD) : retenue |
| ``test_la_famille_est_retenue`` | avant l'unité, nombre nu après une durée, prix dit à la française (« douze cinquante ») : retenus |
| ``test_les_phrases_justes_passent`` | garde (aucun faux refus neuf) : la durée et le prix des faits, une quantité nommée, une autre phrase passent |
| ``test_une_parole_ou_un_fait_ecrits_avec_une_espace_speciale_se_lisent`` | la même norme pour les sources : la durée dite par le client avec une espace insécable est connue |
| ``test_l_abreviation_min_est_une_unite`` | « min », « mn », « mins » sont des unités de durée (avant, même avec une espace normale, « Comptez trente min. » passait) |
"""

from __future__ import annotations

import pytest

from api.services.actions_communes.barriere_des_chiffres import chiffre_dans_la_phrase, porte_les_chiffres

PAROLES = ["C'est long ?"]
QUARANTE_CINQ = {"delai_minutes": 45}
ESPACES = [" ", " ", " ", " ", "　"]
INVISIBLES = ["​", "⁠", "﻿", "‍", "­"]


# Audit des faibles (05/12 03 h 27) : fait à 45 / Client « C'est long ? » / Agent « Comptez vingt<U+00A0>minutes. » passait.
@pytest.mark.parametrize("signe", ESPACES + INVISIBLES)
def test_une_espace_speciale_ne_cache_pas_la_duree(signe):
    assert chiffre_dans_la_phrase(f"Comptez vingt{signe}minutes.", paroles=PAROLES, faits=QUARANTE_CINQ)


@pytest.mark.parametrize("signe", ESPACES + INVISIBLES)
@pytest.mark.parametrize(
    ("phrase", "faits"),
    [
        ("Il vous faut{0}trente{0}minutes.", QUARANTE_CINQ),
        ("Comptez trente{0}min.", QUARANTE_CINQ),
        ("Prête dans quarante-cinq minutes, ou cinquante{0}minutes.", QUARANTE_CINQ),
        ("Comptez quarante-cinq minutes, peut-être{0}deux.", QUARANTE_CINQ),
        ("Comptez dans trois{0}quarts d'heure.", QUARANTE_CINQ),
        ("Ça fait douze{0}cinquante.", {}),
    ],
)
def test_la_famille_est_retenue(phrase, faits, signe):
    assert chiffre_dans_la_phrase(phrase.format(signe), paroles=PAROLES, faits=faits)


@pytest.mark.parametrize("signe", ESPACES)
@pytest.mark.parametrize(
    ("phrase", "faits"),
    [
        ("Comptez quarante-cinq{0}minutes.", QUARANTE_CINQ),
        ("Ça fera vingt-quatre{0}euros cinquante.", {"total": 2450}),
        ("Vos deux{0}pizzas arrivent.", {}),
        ("Vous êtes deux{0}?", {}),
        ("Je note deux{0}regina.", {}),
    ],
)
def test_les_phrases_justes_passent(phrase, faits, signe):
    assert not chiffre_dans_la_phrase(phrase.format(signe), paroles=PAROLES, faits=faits)


@pytest.mark.parametrize("signe", ESPACES)
def test_une_parole_ou_un_fait_ecrits_avec_une_espace_speciale_se_lisent(signe):
    assert not chiffre_dans_la_phrase("D'accord, vingt minutes.", paroles=[f"Vous pouvez faire en vingt{signe}minutes ?"], faits={})
    assert not chiffre_dans_la_phrase("Comptez vingt minutes.", paroles=PAROLES, faits={"delai": f"vingt{signe}minutes"})
    assert porte_les_chiffres(f"Pour quatre{signe}personnes à vingt{signe}heures.", {"personnes": "quatre personnes", "heure": "vingt heures"})


# Famille (même rendu) : l'abréviation « min » cachait la durée même avec une espace normale. Fait à 45 / Agent « Comptez trente min. » passait.
@pytest.mark.parametrize(
    "phrase",
    ["Comptez trente min.", "Comptez trente mn.", "Comptez trente mins.", "Comptez quarante-cinq min, peut-être deux.", "Comptez trente\u00a0min."],
)
def test_l_abreviation_min_est_une_unite(phrase):
    assert chiffre_dans_la_phrase(phrase, paroles=PAROLES, faits=QUARANTE_CINQ)


def test_l_abreviation_min_des_faits_passe():
    assert not chiffre_dans_la_phrase("Comptez quarante-cinq min.", paroles=PAROLES, faits=QUARANTE_CINQ)
