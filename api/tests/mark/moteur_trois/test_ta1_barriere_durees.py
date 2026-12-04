"""[.mark] Lot 4, L4-1 (TA-1) : la barrière des chiffres apprend les durées en mots (fiche ``temps-d-attente-et-conseil-fiche.md`` TA-10, § 1.5 T4 et T5).

| Test | Ce qu'il prouve |
|---|---|
| T4 ``test_duree_en_mots_couverte`` | « environ trois quarts d'heure » passe quand 45 est un fait du tour, reste retenue quand le fait est 35 ou absent (règle de VALEUR) |
| T5 ``test_table_et_motif_d_accord`` | chaque entrée de ``DUREES_EN_MOTS`` (la seule table, piège 9) est reconnue par ``_DUREE_EN_MOTS`` |
| ``test_phrases_de_d5_passent_avec_leurs_faits`` | piège 21 : les phrases-exemples de D5 (§ 1.1) passent la barrière avec les faits prévus (TA-9 : ``delai_minutes``, ``quand_dit``), INV-5 |
| ``test_une_duree_non_couverte_reste_retenue`` | rien ne s'affaiblit : une durée plus longue non couverte n'est pas avalée par une plus courte couverte ; un autre chiffre de la phrase reste retenu |
"""

from __future__ import annotations

import pytest

from api.services.actions_communes.barriere_des_chiffres import (
    _DUREE_EN_MOTS,
    DUREES_EN_MOTS,
    chiffre_dans_la_phrase,
    sans_durees_couvertes,
)
from api.services.actions_communes.forme import norm

PHRASE_D_EVAN = "Comptez environ trois quarts d'heure, vers dix-neuf heures quarante-cinq."


def test_duree_en_mots_couverte():
    assert not chiffre_dans_la_phrase("Comptez environ trois quarts d'heure.", faits={"delai_minutes": 45})
    assert chiffre_dans_la_phrase("Comptez environ trois quarts d'heure.", faits={"delai_minutes": 35})
    assert chiffre_dans_la_phrase("Comptez environ trois quarts d'heure.")  # aucun fait : retenue comme avant (Pierre 12, P1)
    # Le rejeu du 01/12 (fiche § 1.3 point 9), les mêmes faits : la phrase d'Evan était retenue, elle passe.
    faits_du_rejeu = {"delai_minutes": 45, "heure": 19, "minute": 45}
    assert not chiffre_dans_la_phrase(PHRASE_D_EVAN, faits=faits_du_rejeu)
    assert not chiffre_dans_la_phrase("Comptez environ quarante-cinq minutes, vers dix-neuf heures quarante-cinq.", faits=faits_du_rejeu)
    assert not chiffre_dans_la_phrase("Comptez une demi-heure.", faits={"delai_minutes": 30})
    assert not chiffre_dans_la_phrase("Vers vingt heures.", faits={"heure": 20, "minute": 0})


@pytest.mark.parametrize("cle", sorted(DUREES_EN_MOTS))
def test_table_et_motif_d_accord(cle):
    assert _DUREE_EN_MOTS.search(norm(cle)), cle  # la barrière retient chaque durée de la table quand aucun fait ne la couvre
    assert norm(cle) == cle  # la table est écrite sous la forme normalisée (une seule norme, ``forme.norm``)
    assert chiffre_dans_la_phrase(f"Comptez {cle}.")
    assert not chiffre_dans_la_phrase(f"Comptez {cle}.", faits={"delai_minutes": DUREES_EN_MOTS[cle]})


def test_table_des_durees():
    assert DUREES_EN_MOTS == {
        "un quart d heure": 15, "une demi heure": 30, "demi heure": 30, "trois quarts d heure": 45,
        "une heure": 60, "une heure et quart": 75, "une heure et demie": 90,
    }  # TA-10 : la table de la fiche, une seule (piège 9)


@pytest.mark.parametrize(
    ("phrase", "faits"),
    [
        (PHRASE_D_EVAN, {"mode": "emporter", "delai_minutes": 45, "delai_renseigne": True, "quand_dit": "dix-neuf heures quarante-cinq"}),
        ("Environ une heure, vers vingt heures trente.", {"mode": "livraison", "delai_minutes": 60, "delai_renseigne": True, "quand_dit": "vingt heures trente"}),
        ("C'est noté, elle sera prête vers vingt heures, environ trente-cinq minutes.", {"delai_minutes": 35, "delai_renseigne": True, "quand_dit": "vingt heures"}),
        ("Comptez environ trois quarts d’heure, vers dix-neuf heures quarante-cinq.", {"delai_minutes": 45, "quand_dit": "dix-neuf heures quarante-cinq"}),  # apostrophe typographique
        ("Une heure et quart environ, vers vingt heures trente-cinq.", {"delai_minutes": 75, "quand_dit": "vingt heures trente-cinq"}),
    ],
)
def test_phrases_de_d5_passent_avec_leurs_faits(phrase, faits):
    assert not chiffre_dans_la_phrase(phrase, faits=faits), phrase


def test_une_duree_non_couverte_reste_retenue():
    # Une durée plus longue que le fait n'est pas couverte par sa partie courte : « une heure et demie » avec 60 reste retenue.
    assert chiffre_dans_la_phrase("Comptez une heure et demie.", faits={"delai_minutes": 60})
    assert chiffre_dans_la_phrase("Comptez une heure et quart.", faits={"delai_minutes": 60})
    assert chiffre_dans_la_phrase("Comptez un quart d'heure.", faits={"delai_minutes": 45})
    # La durée couverte, mais une heure que les faits ne portent pas : retenue (D57, valeurs dites).
    assert chiffre_dans_la_phrase(PHRASE_D_EVAN, faits={"delai_minutes": 45, "quand_dit": "vingt heures"})
    # La durée couverte, mais un prix que rien ne porte : retenue (le signe € n'est pas perdu en route).
    assert chiffre_dans_la_phrase("Trois quarts d'heure, et c'est 12 €.", faits={"delai_minutes": 45})
    assert chiffre_dans_la_phrase("Trois quarts d'heure, et c'est douze €.", faits={"delai_minutes": 45})
    # « vingt et une heures » n'est pas la durée « une heure ».
    assert chiffre_dans_la_phrase("Vers vingt et une heures.", faits={"delai_minutes": 60})
    assert chiffre_dans_la_phrase("Vers vingt et une heure.", faits={"delai_minutes": 60})


def test_sans_durees_couvertes():
    # Décision du coordinateur (04/12 14 h, « liste blanche ») : la durée doit suivre un début de phrase ou un mot de durée (« puis » n'en est pas un) ;
    # seuls les mots de la durée partent, sa ponctuation reste (le « € » et le point aussi).
    assert sans_durees_couvertes("Comptez 12 €, puis trois quarts d'heure.", ["45"]) == "Comptez 12 €, puis trois quarts d'heure."
    # Règle stricte (coordinateur, 04/12 14 h 3x) : un autre nombre reste dans la réponse (« 12 ») : rien n'est retiré, la réponse est jugée comme avant.
    assert sans_durees_couvertes("C'est 12 € pour la pizza. Comptez trois quarts d'heure.", ["45"]) == "C'est 12 € pour la pizza. Comptez trois quarts d'heure."
    assert sans_durees_couvertes("Le paiement se fait en €. Comptez trois quarts d'heure.", ["45"]).split() == ["Le", "paiement", "se", "fait", "en", "€.", "Comptez", "."]
    assert sans_durees_couvertes("Comptez trois quarts d'heure.", ["35"]) == "Comptez trois quarts d'heure."  # rien de couvert : le texte tel quel
    assert sans_durees_couvertes("Une demi-heure.", ["30"]) == "."
    # Décision du coordinateur (04/12 13 h 53, audit de L4-1) : après « et », aucune durée n'est couverte (la fin d'un nombre ou d'une durée plus longue).
    assert sans_durees_couvertes("Et trois quarts d'heure.", ["45"]) == "Et trois quarts d'heure."
    assert chiffre_dans_la_phrase("Comptez deux heures et trois quarts d'heure.", faits={"delai_minutes": 45})
    assert chiffre_dans_la_phrase("Comptez une heure minutes.", faits={"delai_minutes": 60})  # une unité derrière : pas complète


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
def test_une_duree_complete_couverte_passe(phrase, faits):
    assert not chiffre_dans_la_phrase(phrase, faits=faits), phrase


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
def test_une_duree_de_forme_sure_passe(phrase, faits):
    assert not chiffre_dans_la_phrase(phrase, faits=faits), phrase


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
