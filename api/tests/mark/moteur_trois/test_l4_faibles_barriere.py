"""[.mark] Lot 4, faibles de la barrière des chiffres (famille L4-1 / L4-1b ; ``etat.md`` « Faibles du lot 4 » ; décisions du coordinateur 04/12 17 h 39).

Chaque phrase porte une heure ou une durée qu'aucun fait ne donne : elle doit être retenue (P8), quelle que soit l'écriture qui la cache.

| Test | Ce qu'il prouve |
|---|---|
| ``test_un_caractere_invisible_ne_cache_pas_l_heure`` | espace de largeur nulle, U+2060, U+200D, U+FEFF, accent combinant : effacés comme ``norm`` (décision 04/12 17 h 39), l'heure reste lue |
| ``test_un_tiret_long_dans_un_nombre_se_lit_comme_un_trait_d_union`` | « trente\u2014cinq », « trente\u2212cinq » : un nombre composé (suite du 04/12 14 h 59, tirets typographiques) |
| ``test_un_signe_colle_entre_deux_mots_ne_cache_pas_l_heure`` | « heures:quinze », « heures+quinze », « dix-neuf+heures » : une lecture où le signe collé est une espace est aussi jugée |
| ``test_une_espace_insecable_ne_cache_pas_l_heure`` | « dix-neuf heures » écrit avec une espace insécable (U+00A0, U+202F, U+2009) |
| ``test_le_fait_11h_14h_ne_se_lit_pas_11_h_14`` | le fait « 11h-14h, 18h-22h » sans espaces : 11 h et 14 h, jamais 11 h 14 (rail réparé, comme « 11 h - 14 h » au 04/12 17 h 26) |
| ``test_septante_huitante_nonante_sont_des_nombres`` | « septante minutes » : 70, lu comme « soixante-dix » |
"""

from __future__ import annotations

import pytest

from api.services.actions_communes.barriere_des_chiffres import chiffre_dans_la_phrase

QUAND_DIT = {"delai_minutes": 45, "delai_renseigne": True, "quand_dit": "dix-neuf heures quarante-cinq"}
DIX_NEUF_HEURES = {"delai_minutes": 45, "quand_dit": "dix-neuf heures"}
VINGT_HEURES = {"heure_a_dire": "vingt heures"}


# Décision du 04/12 17 h 39 : Client « C'est long ? » / Agent « Prête vers dix-neuf heu<U+200B>res quinze. » passait (le caractère séparait « heures »).
@pytest.mark.parametrize(
    ("phrase", "faits"),
    [
        ("Prête vers dix-neuf heu\u200bres quinze.", QUAND_DIT),
        ("Prête vers dix-neuf\u2060 heures quinze.", QUAND_DIT),
        ("Prête vers dix-ne\u200duf heures quinze.", QUAND_DIT),
        ("Prête vers dix-neuf heu\u0301res quinze.", QUAND_DIT),
        ("Prête vers vingt heu\ufeffres quinze.", VINGT_HEURES),
    ],
)
def test_un_caractere_invisible_ne_cache_pas_l_heure(phrase, faits):
    assert chiffre_dans_la_phrase(phrase, paroles=["C'est long ?"], faits=faits), phrase


@pytest.mark.parametrize(
    ("phrase", "faits"),
    [
        ("Comptez trente\u2014cinq minutes.", {"delai_minutes": 30}),
        ("Comptez trente\u2212cinq minutes.", {"delai_minutes": 30}),
        ("Comptez trente\u2015cinq minutes.", {"delai_minutes": 30}),
        ("Prête vers dix-neuf heures quarante\u2014cinq.", {"quand_dit": "dix-neuf heures quarante"}),
    ],
)
def test_un_tiret_long_dans_un_nombre_se_lit_comme_un_trait_d_union(phrase, faits):
    assert chiffre_dans_la_phrase(phrase, faits=faits), phrase


@pytest.mark.parametrize(
    ("phrase", "faits"),
    [
        ("Prête à dix-neuf heures:quinze.", DIX_NEUF_HEURES),
        ("Prête à dix-neuf heures:quinze.", QUAND_DIT),
        ("Prête à dix-neuf heures+quinze.", DIX_NEUF_HEURES),
        ("Prête à dix-neuf heures/quinze.", DIX_NEUF_HEURES),
        ("Prête vers dix-neuf heures&quinze.", DIX_NEUF_HEURES),
        ("Prête vers dix-neuf+heures quinze.", QUAND_DIT),
    ],
)
def test_un_signe_colle_entre_deux_mots_ne_cache_pas_l_heure(phrase, faits):
    assert chiffre_dans_la_phrase(phrase, faits=faits), phrase


@pytest.mark.parametrize(
    "phrase",
    [
        "Prête vers dix-neuf\u00a0heures quinze.",
        "Prête vers dix-neuf heures\u00a0quinze.",
        "Prête vers dix-neuf\u202fheures quinze.",
        "Prête vers dix-neuf\u2009heures quinze.",
    ],
)
def test_une_espace_insecable_ne_cache_pas_l_heure(phrase):
    assert chiffre_dans_la_phrase(phrase, faits=QUAND_DIT), phrase


HORAIRES_COLLES = {"horaires": "11h-14h, 18h-22h"}


def test_le_fait_11h_14h_ne_se_lit_pas_11_h_14():
    # Rail : la phrase juste était retenue (le fait se lisait 11 h 14, jamais 11 h).
    assert not chiffre_dans_la_phrase("Nous sommes ouverts de onze heures à quatorze heures, puis de dix-huit heures à vingt-deux heures.", faits=HORAIRES_COLLES)
    # Et l'heure fausse « onze heures quatorze » reste retenue (elle l'était par la lecture des valeurs).
    assert chiffre_dans_la_phrase("Nous ouvrons à onze heures quatorze.", faits=HORAIRES_COLLES)


@pytest.mark.parametrize(
    "phrase",
    ["Comptez septante minutes.", "Comptez nonante minutes.", "Comptez huitante minutes.", "Comptez octante minutes.", "Comptez Septante-cinq minutes."],
)
def test_septante_huitante_nonante_sont_des_nombres(phrase):
    assert chiffre_dans_la_phrase(phrase, faits={"delai_minutes": 45}), phrase


@pytest.mark.parametrize(
    ("phrase", "faits"),
    [
        ("Comptez soixante-dix minutes.", {"delai_minutes": 70}),
        ("Comptez septante minutes.", {"delai_minutes": 70}),
        ("Elle sera prête à dix-neuf heures (45 minutes).", DIX_NEUF_HEURES),
        ("Réservé à vingt heures / 12 euros par personne.", {"heure": "vingt heures", "prix": 1200}),
        ("Prête vers dix-neuf heures quarante-cinq.", QUAND_DIT),
        ("Prête vers dix-neuf\u00a0heures quarante-cinq.", QUAND_DIT),
        ("Prête vers dix-neuf heures quarante\u2014cinq.", QUAND_DIT),
        ("Nous fermons à vingt-deux heures.", HORAIRES_COLLES),
    ],
)
def test_les_phrases_justes_passent(phrase, faits):
    """Garde (P12, jamais un rail neuf) : l'heure ou la durée des faits, quelle que soit son écriture, passe."""
    assert not chiffre_dans_la_phrase(phrase, faits=faits), phrase


@pytest.mark.parametrize("faits", [{"delai_minutes": 60}, {"delai_minutes": 60, "quand_dit": "vingt heures"}, {"delai_minutes": 60, "quand_dit": "treize heures"}])
def test_une_heure_d_horloge_ne_passe_pas_avec_un_fait_a_soixante(faits):
    """Faible L4-1 (agent) : « la barrière compare des valeurs, pas le sens ». Fermé par la simplification (04/12 14 h 32 et 14 h 59 : plus aucune durée en mots,
    le modèle dit les minutes) : « une heure » est retenue, durée ou heure d'horloge. Garde (vert avant et après). Client « C'est long ? » / Agent « Environ une heure,
    vers une heure. » → retenue ; « Environ soixante minutes. » passe."""
    assert chiffre_dans_la_phrase("Environ une heure, vers une heure.", paroles=["C'est long ?"], faits=faits)
    assert not chiffre_dans_la_phrase("Environ soixante minutes.", paroles=["C'est long ?"], faits=faits)
