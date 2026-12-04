"""[.mark] Lot 4, L4-1 (TA-1) : la barrière des chiffres et les durées (fiche ``temps-d-attente-et-conseil-fiche.md`` TA-10, § 1.5 T4 et T5).

Décision du coordinateur, 04/12 14 h 59 (simplification acceptée par Pierre, 99-a-valider.md « Pour Evan ») : après quatre audits, plus aucune durée
en mots n'est acceptée par la barrière, même couverte par son fait (la table ``DUREES_EN_MOTS`` est retirée) ; le modèle dit les minutes en nombre.
Les attendus « passe » de T4, T5 et du piège 21 sont devenus « retenue » (chacun rejoué rouge sur 126ed73f9, le code d'avant).

| Test | Ce qu'il prouve |
|---|---|
| T4 ``test_duree_en_mots_couverte`` | « environ trois quarts d'heure » est retenue avec le fait 45 comme sans fait ; « quarante-cinq minutes » passe avec 45 |
| T5 ``test_chaque_forme_de_duree_est_retenue`` | chaque forme de durée en mots est retenue, même couverte (la seule liste reste ``_DUREE_EN_MOTS``) |
| ``test_phrases_de_d5`` | piège 21 changé par décision de Pierre : les exemples en mots sont retenus ; l'exemple en minutes passe avec ses faits |
| les autres | les cas des trois audits restent retenus |
"""

from __future__ import annotations

import pytest

from api.services.actions_communes.barriere_des_chiffres import (
    _DUREE_EN_MOTS,
    chiffre_dans_la_phrase,
)
from api.services.actions_communes.forme import norm

PHRASE_D_EVAN = "Comptez environ trois quarts d'heure, vers dix-neuf heures quarante-cinq."
QUAND_DIT_19_45 = {"delai_minutes": 45, "delai_renseigne": True, "quand_dit": "dix-neuf heures quarante-cinq"}


def test_duree_en_mots_couverte():
    # Décision du 04/12 14 h 59 : retenue même couverte (avant : passait avec le fait 45).
    assert chiffre_dans_la_phrase("Comptez environ trois quarts d'heure.", faits={"delai_minutes": 45})
    assert chiffre_dans_la_phrase("Comptez environ trois quarts d'heure.", faits={"delai_minutes": 35})
    assert chiffre_dans_la_phrase("Comptez environ trois quarts d'heure.")  # aucun fait : retenue comme avant (Pierre 12, P1)
    assert chiffre_dans_la_phrase(PHRASE_D_EVAN, faits=QUAND_DIT_19_45)
    assert chiffre_dans_la_phrase("Comptez une demi-heure.", faits={"delai_minutes": 30})
    # Les minutes en nombre passent avec leurs faits (P8 du 04/12 14 h 59 : l'heure dite est une heure des faits, ``quand_dit``).
    assert not chiffre_dans_la_phrase("Comptez environ quarante-cinq minutes, vers dix-neuf heures quarante-cinq.", faits=QUAND_DIT_19_45)
    assert not chiffre_dans_la_phrase("Vers vingt heures.", faits={"quand_dit": "vingt heures"})


@pytest.mark.parametrize(("forme", "minutes"), [("un quart d'heure", 15), ("une demi-heure", 30), ("demi-heure", 30), ("trois quarts d'heure", 45),
                                                ("une heure", 60), ("une heure et quart", 75), ("une heure et demie", 90)])
def test_chaque_forme_de_duree_est_retenue(forme, minutes):
    assert _DUREE_EN_MOTS.search(norm(forme)), forme
    assert chiffre_dans_la_phrase(f"Comptez {forme}.")
    assert chiffre_dans_la_phrase(f"Comptez {forme}.", faits={"delai_minutes": minutes})  # décision du 04/12 14 h 59 : avant, passait


@pytest.mark.parametrize(
    ("phrase", "faits"),
    [
        (PHRASE_D_EVAN, {"mode": "emporter", **QUAND_DIT_19_45}),
        ("Environ une heure, vers vingt heures trente.", {"mode": "livraison", "delai_minutes": 60, "delai_renseigne": True, "quand_dit": "vingt heures trente"}),
        ("Comptez environ trois quarts d’heure, vers dix-neuf heures quarante-cinq.", QUAND_DIT_19_45),  # apostrophe typographique
        ("Une heure et quart environ, vers vingt heures trente-cinq.", {"delai_minutes": 75, "quand_dit": "vingt heures trente-cinq"}),
    ],
)
def test_phrases_de_d5(phrase, faits):
    assert chiffre_dans_la_phrase(phrase, faits=faits), phrase  # piège 21 changé par décision de Pierre (04/12 14 h 59) : avant, passait


@pytest.mark.parametrize(
    ("phrase", "faits"),
    [
        ("Comptez environ quarante-cinq minutes, vers dix-neuf heures quarante-cinq.", QUAND_DIT_19_45),
        ("Environ soixante minutes, vers vingt heures trente.", {"delai_minutes": 60, "quand_dit": "vingt heures trente"}),
        ("C'est noté, elle sera prête vers vingt heures, environ trente-cinq minutes.", {"delai_minutes": 35, "delai_renseigne": True, "quand_dit": "vingt heures"}),
    ],
)
def test_phrases_de_d5_en_minutes_passent(phrase, faits):
    assert not chiffre_dans_la_phrase(phrase, faits=faits), phrase


def test_une_duree_non_couverte_reste_retenue():
    assert chiffre_dans_la_phrase("Comptez une heure et demie.", faits={"delai_minutes": 60})
    assert chiffre_dans_la_phrase("Comptez une heure et quart.", faits={"delai_minutes": 60})
    assert chiffre_dans_la_phrase("Comptez un quart d'heure.", faits={"delai_minutes": 45})
    assert chiffre_dans_la_phrase(PHRASE_D_EVAN, faits={"delai_minutes": 45, "quand_dit": "vingt heures"})
    assert chiffre_dans_la_phrase("Trois quarts d'heure, et c'est 12 €.", faits={"delai_minutes": 45})
    assert chiffre_dans_la_phrase("Trois quarts d'heure, et c'est douze €.", faits={"delai_minutes": 45})
    assert chiffre_dans_la_phrase("Vers vingt et une heures.", faits={"delai_minutes": 60})
    assert chiffre_dans_la_phrase("Vers vingt et une heure.", faits={"delai_minutes": 60})
    assert chiffre_dans_la_phrase("Comptez deux heures et trois quarts d'heure.", faits={"delai_minutes": 45})
    assert chiffre_dans_la_phrase("Comptez une heure minutes.", faits={"delai_minutes": 60})


@pytest.mark.parametrize(
    ("phrase", "faits"),
    [
        # Audit de L4-1 (décision du coordinateur, 04/12 13 h 53) : une durée en mots n'est retirée que COMPLÈTE (ni « et … », ni un nombre derrière).
        ("Comptez une heure et demi.", {"delai_minutes": 60}),
        ("Comptez une heure trente, vers vingt heures trente.", {"delai_minutes": 60, "quand_dit": "vingt heures trente"}),
        ("Comptez une heure quinze, vers vingt heures quinze.", {"delai_minutes": 60, "quand_dit": "vingt heures quinze"}),
        # La même règle pour toutes les entrées de la table.
        ("Comptez une demi-heure et dix.", {"delai_minutes": 30}),
        ("Comptez trois quarts d'heure trente.", {"delai_minutes": 45}),
        ("Comptez un quart d'heure 5.", {"delai_minutes": 15}),
        ("Comptez une heure et quart et cinq.", {"delai_minutes": 75}),
        # « une heure » d'horloge n'est pas une durée couverte.
        ("Nous fermons à une heure.", {"delai_minutes": 60}),
        ("Vers une heure, c'est prêt.", {"delai_minutes": 60}),
        ("Ouvert jusqu'à une heure.", {"delai_minutes": 60}),
        ("Ce sera prêt à une heure et quart.", {"delai_minutes": 75}),
    ],
)
def test_une_duree_incomplete_ou_d_horloge_reste_retenue(phrase, faits):
    assert chiffre_dans_la_phrase(phrase, faits=faits), phrase


@pytest.mark.parametrize(
    ("phrase", "faits"),
    [
        ("Comptez une heure, vers vingt heures trente.", {"delai_minutes": 60, "quand_dit": "vingt heures trente"}),
        ("C'est prêt dans une heure.", {"delai_minutes": 60}),
        ("Une heure et quart environ.", {"delai_minutes": 75}),
    ],
)
def test_une_duree_complete_couverte_est_retenue(phrase, faits):
    assert chiffre_dans_la_phrase(phrase, faits=faits), phrase  # décision du 04/12 14 h 59 : avant, passait


# Deuxième audit de L4-1, décision du coordinateur (04/12 14 h, « liste blanche ») : une durée en mots n'est couverte que dans une forme sûre
# (après un début de phrase ou un mot de durée d'une liste fermée ; suivie d'une fin, d'une ponctuation ou d'un mot sûr ; aucun nombre autour).
@pytest.mark.parametrize(
    ("phrase", "faits"),
    [
        ("Elle sera prête dans une heure moins le quart.", {"delai_minutes": 60}),
        ("Comptez une heure moins dix.", {"delai_minutes": 60}),
        ("Comptez une heure plus dix.", {"delai_minutes": 60}),
        ("Comptez une heure ou deux.", {"delai_minutes": 60}),
        ("Comptez une heure, à deux près.", {"delai_minutes": 60}),
        ("Comptez un quart d'heure moins cinq.", {"delai_minutes": 15}),
        ("Comptez une demi-heure moins cinq.", {"delai_minutes": 30}),
        ("Livrée une heure du matin.", {"delai_minutes": 60}),
        ("Comptez une heure de l'après-midi.", {"delai_minutes": 60}),
        ("Il sera une heure.", {"delai_minutes": 60}),
        ("Prête vers les une heure.", {"delai_minutes": 60}),
        ("Ouvert à partir d'une heure.", {"delai_minutes": 60}),
        ("Comptez une heure ½.", {"delai_minutes": 60}),
        ("Comptez une heure 1/2.", {"delai_minutes": 60}),
        ("Comptez trois demi-heure.", {"delai_minutes": 30}),
        ("Comptez deux fois une demi-heure.", {"delai_minutes": 30}),
        ("Nous fermons à une heure du matin.", {"delai_minutes": 60}),
        ("Comptez trois quarts d'heure ou une heure.", {"delai_minutes": 45}),
        ("Dans une heure à une heure et demie.", {"delai_minutes": 60}),
        ("Comptez une heure... et demie.", {"delai_minutes": 60}),
        ("Comptez une heure et des poussières.", {"delai_minutes": 60}),
        ("Comptez une heure, deux au plus.", {"delai_minutes": 60}),
        ("Comptez trois quarts d'heure, à cinq près.", {"delai_minutes": 45}),
        ("Comptez une heure et quart, à dix près.", {"delai_minutes": 75}),
    ],
)
def test_une_duree_hors_forme_sure_reste_retenue(phrase, faits):
    assert chiffre_dans_la_phrase(phrase, faits=faits), phrase


@pytest.mark.parametrize(
    ("phrase", "faits"),
    [
        ("Comptez environ une heure.", {"delai_minutes": 60}),
        ("Il faut une heure environ.", {"delai_minutes": 60}),
        ("D'ici une demi-heure, c'est prêt.", {"delai_minutes": 30}),
        ("C'est noté. Une heure et quart environ, vers vingt heures trente-cinq.", {"delai_minutes": 75, "quand_dit": "vingt heures trente-cinq"}),
        ("Comptez trois quarts d'heure, vers dix-neuf heures quarante-cinq.", {"delai_minutes": 45, "quand_dit": "dix-neuf heures quarante-cinq"}),
    ],
)
def test_une_duree_de_forme_sure_est_retenue(phrase, faits):
    assert chiffre_dans_la_phrase(phrase, faits=faits), phrase  # décision du 04/12 14 h 59 : avant, passait


# Troisième audit de L4-1, décision du coordinateur (04/12 14 h 3x, « règle stricte ») : une durée en mots couverte n'est acceptée que si, une fois
# retirée, il ne reste dans toute la réponse aucun autre mot de nombre (« un » et « une » compris), sauf une heure dite ; sinon, jugée comme avant.
@pytest.mark.parametrize(
    ("phrase", "minutes"),
    [
        ("Comptez une heure, peut-être deux.", 60),
        ("Comptez une heure. Ou plutôt deux.", 60),
        ("Dans une heure, voire même deux.", 60),
        ("Comptez une heure. Ou alors deux ou trois.", 60),
        ("Comptez une heure, une et demie.", 60),
        ("Dans une heure, enfin plutôt moins le quart.", 60),
        ("Comptez une heure. Puis encore une pour la livraison.", 60),
        ("Comptez un quart d'heure, peut-être vingt.", 15),
        ("Dans une demi-heure. Ou plutôt quarante.", 30),
        ("Dans trois quarts d'heure, peut-être cinquante.", 45),
        ("Comptez une heure pour une personne.", 60),
        ("Deux personnes ? Comptez une heure.", 60),
        ("COMPTEZ UNE HEURE, PEUT-ÊTRE DEUX.", 60),
        ("Comptez une heure (enfin, plutôt deux).", 60),
        ("Comptez une heure, peut-être le double.", 60),
        ("Comptez une heure, voire plus.", 60),
        ("Comptez une heure, peut-être une deuxième.", 60),
        ("Comptez une heure, et des poussières.", 60),
        ("Comptez une heure, 2 au plus.", 60),
    ],
)
def test_une_duree_couverte_avec_un_autre_nombre_reste_retenue(phrase, minutes):
    assert chiffre_dans_la_phrase(phrase, faits={"delai_minutes": minutes}), phrase
