"""[.mark] Lot 4, L4-1b : faible en tête du lot 4 (audit 6 de L4-1 ; décisions du coordinateur 04/12 16 h 34 et 16 h 46).

| Test | Ce qu'il prouve |
|---|---|
| ``test_une_heure_dite_apres_d_ici_ou_en_est_comparee_aux_faits`` | une heure de 13 à 23, ou suivie de minutes, après « d'ici » ou « en » est une heure dite (P8) : fausse, elle est retenue |
| ``test_la_mise_en_forme_ne_cache_pas_l_heure`` | un astérisque (ou ``, ~, parenthèse) collé à un mot d'heure ne la cache pas au contrôle de l'heure dite |
| ``test_l_heure_juste_apres_d_ici_passe`` | l'heure des faits ou des paroles, dite après « d'ici » ou avec une mise en forme, passe (P12 : aucun rail neuf) |
| ``test_un_delai_reste_un_delai`` | « dans deux heures », « d'ici deux heures » restent des délais, jamais comparés comme une heure |
| ``test_les_phrases_justes_passent_comme_avant`` | horaires, réservation, « en semaine », « en plus » : rien de changé (comparaison à ``23861bc58`` et ``3569fc1ec``) |
"""

from __future__ import annotations

import pytest

from api.services.actions_communes.barriere_des_chiffres import chiffre_dans_la_phrase

QUAND_DIT = {"delai_minutes": 45, "delai_renseigne": True, "quand_dit": "dix-neuf heures quarante-cinq"}
VINGT_HEURES = {"heure_a_dire": "vingt heures"}
HORAIRES = {"horaires": ["onze heures trente", "quatorze heures", "dix-neuf heures", "vingt-deux heures"]}


# Audit 6 de L4-1 : Client « C'est long ? » / Agent « Elle sera prête d'ici dix-neuf heures quinze. » passait (le lecteur commun y voit un délai).
@pytest.mark.parametrize(
    "phrase",
    [
        "Elle sera prête d'ici dix-neuf heures quinze.",
        "D'ici dix-neuf heures quinze, c'est prêt.",
        "Elle sera prête d'ici à dix-neuf heures quinze.",
        "Elle sera prête d'ici environ dix-neuf heures quinze.",
        "Elle sera prête en dix-neuf heures quinze.",
        "Elle sera prête d'ici dix-neuf heures.",
        "Comptez environ quarante-cinq minutes, prête d'ici dix-neuf heures quinze.",
    ],
)
def test_une_heure_dite_apres_d_ici_ou_en_est_comparee_aux_faits(phrase):
    assert chiffre_dans_la_phrase(phrase, paroles=["C'est long ?"], faits=QUAND_DIT), phrase


@pytest.mark.parametrize(
    ("phrase", "faits"),
    [
        ("Prête vers **vingt heures quinze**.", VINGT_HEURES),
        ("Prête vers `vingt heures quinze`.", VINGT_HEURES),
        ("Prête vers ~vingt heures quinze~.", VINGT_HEURES),
        ("Prête vers (vingt heures quinze).", VINGT_HEURES),
        ("Prête vers *dix-neuf* heures quinze.", QUAND_DIT),
        ("Elle sera prête d'ici **dix-neuf** heures quinze.", QUAND_DIT),
    ],
)
def test_la_mise_en_forme_ne_cache_pas_l_heure(phrase, faits):
    assert chiffre_dans_la_phrase(phrase, faits=faits), phrase


@pytest.mark.parametrize(
    ("phrase", "faits", "paroles"),
    [
        ("Elle sera prête d'ici dix-neuf heures quarante-cinq.", QUAND_DIT, []),
        ("D'ici dix-neuf heures quarante-cinq, c'est prêt.", QUAND_DIT, []),
        ("Comptez environ quarante-cinq minutes, vers dix-neuf heures quarante-cinq.", QUAND_DIT, []),
        ("Prête vers **dix-neuf heures quarante-cinq**.", QUAND_DIT, []),
        ("Prête vers **vingt heures**.", VINGT_HEURES, []),
        ("D'accord, d'ici dix-neuf heures trente.", {}, ["je passe la prendre d'ici dix-neuf heures trente"]),
        # même lecture pour les sources (une seule norme) : l'heure que le client dit après « d'ici » est une heure qu'il a dite
        ("C'est noté pour dix-neuf heures trente.", {}, ["je passe la prendre d'ici dix-neuf heures trente"]),
    ],
)
def test_l_heure_juste_apres_d_ici_passe(phrase, faits, paroles):
    assert not chiffre_dans_la_phrase(phrase, paroles=paroles, faits=faits), phrase


@pytest.mark.parametrize(
    ("phrase", "faits"),
    [
        ("Elle sera prête dans deux heures.", {"quand": "dans deux heures"}),
        ("Elle sera prête d'ici deux heures.", {"quand": "d'ici deux heures"}),
    ],
)
def test_un_delai_reste_un_delai(phrase, faits):
    assert not chiffre_dans_la_phrase(phrase, faits=faits), phrase


@pytest.mark.parametrize(
    ("phrase", "faits"),
    [
        ("Nous ouvrons de onze heures trente à quatorze heures, puis de dix-neuf heures à vingt-deux heures.", HORAIRES),
        ("Nous fermons en semaine à vingt-deux heures.", HORAIRES),
        ("Et en plus, à vingt heures, c'est noté.", VINGT_HEURES),
        ("C'est noté pour quatre personnes à vingt heures.", {**VINGT_HEURES, "personnes": 4}),
        ("Elle sera prête en quarante-cinq minutes.", QUAND_DIT),
        ("Votre menu midi est ajouté.", {}),
        ("C'est noté pour ce soir, à vingt heures.", VINGT_HEURES),
    ],
)
def test_les_phrases_justes_passent_comme_avant(phrase, faits):
    assert not chiffre_dans_la_phrase(phrase, faits=faits), phrase


# Audit 7 (L4-1b), décision du coordinateur (04/12 17 h 3x) : parenthèses, crochets, barre oblique, tirets et guillemets SÉPARENT ; seuls « * », « _ »,
# « ` », « ~ » sont effacés. Aucune lecture ne colle deux nombres de part et d'autre d'un signe : le nombre qui suit n'est pas les minutes de l'heure.
DIX_NEUF_HEURES = {"delai_minutes": 45, "quand_dit": "dix-neuf heures"}
QUARANTE_CINQ = {"delai_minutes": 45, "quand_dit": "dix-neuf heures quarante-cinq"}


@pytest.mark.parametrize(
    ("phrase", "faits"),
    [
        ("Elle sera prête à dix-neuf heures (45 minutes).", DIX_NEUF_HEURES),
        ("Je vous propose dix-neuf heures (15 minutes d'attente).", {"creneau": "dix-neuf heures", "attente": 15}),
        ("Réservé à vingt heures / 12 euros par personne.", {"heure": "vingt heures", "prix": 1200}),
        ("Je vous propose dix-neuf heures *15 minutes d'attente*.", {"creneau": "dix-neuf heures", "attente": 15}),
        ("Elle sera prête à dix-neuf heures [45 minutes].", DIX_NEUF_HEURES),
        ("Elle sera prête à dix-neuf heures — 45 minutes.", DIX_NEUF_HEURES),
    ],
)
def test_un_signe_separe_l_heure_du_nombre_qui_suit(phrase, faits):
    assert not chiffre_dans_la_phrase(phrase, faits=faits), phrase


@pytest.mark.parametrize(
    "phrase",
    [
        "Elle sera prête à dix-neuf heures (quarante-cinq minutes).",
        "Elle sera prête à dix-neuf heures *quarante-cinq minutes*.",
        "Elle sera prête à dix-neuf heures – quarante-cinq minutes.",
        "Elle sera prête à dix-neuf heures… quarante-cinq minutes.",
    ],
)
def test_un_signe_ne_colle_pas_les_minutes_a_l_heure(phrase):
    assert chiffre_dans_la_phrase(phrase, faits=QUARANTE_CINQ), phrase
