"""[.mark] Lot R2 : les 18 phrases du corpus rouges après le lot R, corrigées par mécanisme (D-13, D-14). Chaque exigence a son test, vu rouge puis vert.

A. coupures dans l'allergie (« à part », « si » qui rouvre la suite) ; B. faux ami « pas sans allergie » ; C. renvoi à soi ou à un proche ;
D. vocabulaire de l'allergie (cœliaque, réaction, « plus le droit de manger ») ; E. quantité lue après un verbe de commande ou une hésitation.
Les phrases du corpus (``tests/mark/corpus_parole``) restent la preuve d'ensemble ; ici, les mécanismes et leurs limites (ce qui ne doit PAS changer).
"""

from __future__ import annotations

import pytest

from api.services.commande.lecture import decouper, une_quantite
from api.services.restauration.carte_et_allergenes import signalements as S
from api.services.restauration.carte_et_allergenes.signalements import codes_nommes, signalement_d_allergie


# --------------------------------------------------------------------------- A. coupures
@pytest.mark.parametrize(
    "phrase, attendu",
    [
        ("pas d'allergie, à part le gluten", ["gluten"]),  # AL007 : « à part » agit comme « sauf »
        ("aucune allergie à signaler à part les fruits de mer", ["crustaces", "mollusques"]),  # AL036
        ("pas d'allergie sauf le gluten", ["gluten"]),  # « sauf » : inchangé
        ("je n'ai pas d'allergie, enfin si, les crevettes", ["crustaces"]),  # AL009 : « si » rouvre la proposition d'APRÈS
        ("pas d'allergie. ah si le poisson", ["poissons"]),  # AL028
        ("pas d'allergie, si, les noix", ["fruits_a_coque"]),  # AL047
        ("pas d'allergie, si, les noix et le lait", ["lait", "fruits_a_coque"]),  # la suite entière
    ],
)
def test_a_les_coupures_rouvrent_ce_qui_suit(phrase, attendu):
    assert sorted(signalement_d_allergie(phrase) or []) == sorted(attendu)


@pytest.mark.parametrize(
    "phrase",
    [
        "pas d'allergie",
        "pas d'allergie, si j'ai le choix une regina",
        "pas d'allergie, une pizza part en livraison",  # « part » seul n'est pas « à part »
    ],
)
def test_a_ce_qui_ne_rouvre_pas(phrase):
    assert signalement_d_allergie(phrase) is None


def test_a_un_allergene_hors_du_complement_nie_compte():
    # lot R3, D-15 (remplace l'attente R2 « None ») : la négation ne couvre que « allergie » ; « lait » est nommé hors d'elle, la famille est dite
    assert signalement_d_allergie("pas d'allergie, si vous avez du lait je prends") == ["lait"]


def test_a_un_nouveau_non_referme_la_suite():
    # lot R3, D-15 (remplace l'attente R2 « fruits_a_coque » seul) : la seconde négation ne couvre que son complément « allergie » ;
    # « le lait » est nommé hors d'elle et compte, comme « les noix » après le « si »
    assert signalement_d_allergie("pas d'allergie, si, les noix, enfin pas d'allergie, le lait") == ["lait", "fruits_a_coque"]


# --------------------------------------------------------------------------- B. faux ami
def test_b_pas_sans_allergie_n_est_pas_une_negation():
    assert signalement_d_allergie("je ne suis pas sans allergie, j'ai le gluten") == ["gluten"]  # AL022
    assert signalement_d_allergie("je ne suis pas sans intolérance au lait") == ["lait"]
    assert signalement_d_allergie("je suis sans allergie") is None  # « sans allergie » seul nie toujours


# --------------------------------------------------------------------------- C. renvoi à soi ou à un proche
@pytest.mark.parametrize(
    "phrase, attendu",
    [
        ("je ne suis pas allergique aux oeufs c'est mon fils qui l'est", ["oeufs"]),  # AL034
        ("je ne suis pas allergique au gluten mais ma femme oui", ["gluten"]),  # AL109
        ("comment vous gérez les allergies, moi c'est le gluten", ["gluten"]),  # AL020
    ],
)
def test_c_le_renvoi_rend_son_allergene(phrase, attendu):
    lu = signalement_d_allergie(phrase)
    assert (sorted(lu) if lu else lu) == attendu


@pytest.mark.parametrize(
    "phrase",
    [
        "je ne suis pas allergique aux oeufs",  # sans renvoi : rien
        "je ne suis pas allergique aux oeufs, c'est mon fils qui prend la regina",  # « qui prend » est une commande, pas un renvoi à l'allergie
        "moi c'est le gluten",  # aucune proposition d'allergie avant : pas de renvoi
    ],
)
def test_c_sans_allergie_avant_pas_de_renvoi(phrase):
    assert signalement_d_allergie(phrase) is None


# --------------------------------------------------------------------------- D. vocabulaire
@pytest.mark.parametrize(
    "phrase, attendu",
    [
        ("je suis cœliaque", ["gluten"]),
        ("je suis coeliaque", ["gluten"]),  # AL075
        ("ma femme est coeliaque", ["gluten"]),  # AL013
        ("est-ce que c'est sans gluten ? ma femme est coeliaque", ["gluten"]),  # AL012
        ("je fais une réaction aux cacahuètes", ["arachides"]),  # AL016
        ("je fais une réaction allergique aux noix", ["fruits_a_coque"]),
        ("je n'ai plus le droit de manger de gluten", ["gluten"]),  # AL070
        ("je ne peux plus manger de lactose", ["lait"]),  # AL071
    ],
)
def test_d_le_vocabulaire_de_l_allergie(phrase, attendu):
    assert signalement_d_allergie(phrase) == attendu


def test_d_plus_allergique_reste_rien_et_ne_peux_plus_manger_signale():
    # les DEUX sens, côte à côte (décision du lot E : « je ne suis plus allergique » = rien)
    assert signalement_d_allergie("je ne suis plus allergique au gluten") is None
    assert signalement_d_allergie("je ne suis plus allergique") is None
    assert signalement_d_allergie("je ne peux plus manger de gluten") == ["gluten"]
    assert signalement_d_allergie("je n'ai plus le droit de manger de lait") == ["lait"]


def test_d_les_mots_de_l_appelant_ne_sont_pas_ceux_de_la_fiche_produit():
    # « cœliaque » et « fruits de mer » servent à LIRE la parole ; un nom d'option qui les porte n'affirme aucun allergène
    assert codes_nommes("Pâte coeliaque") == []
    assert codes_nommes("Assiette fruits de mer") == []
    assert S._MOTS_PARLES["gluten"][-2:] == ("cœliaque", "coeliaque")
    assert codes_nommes("Pistache") == ["fruits_a_coque"]  # la fiche produit, inchangée


# --------------------------------------------------------------------------- E. quantité
@pytest.mark.parametrize(
    "dit, attendu",
    [
        ("donnez-moi 3 regina", (3, "regina")),  # PL006 (après « en_chiffres »)
        ("donnez-moi trois regina", (3, "regina")),
        ("je voudrais deux vestes", (2, "vestes")),
        ("je prends 4 chemises", (4, "chemises")),
        ("mettez-moi une veste", (1, "veste")),
        ("euh 2… 3 regina", (3, "regina")),  # PL015 : le dernier nombre dit remplace le premier
        ("euh deux… trois vestes", (3, "vestes")),
        ("2 ... 3 vestes", (3, "vestes")),
        ("deux vestes", (2, "vestes")),  # inchangé
        ("une veste", (1, "veste")),
        ("veste 4", (1, "veste 4")),  # un nombre qui n'est pas en tête reste sans quantité
        ("pizza 4 fromages", (1, "pizza 4 fromages")),  # le nom qui porte un chiffre n'est pas une quantité sans verbe de commande
        ("bonjour je voudrais passer une commande", (1, "bonjour je voudrais passer une commande")),
        ("je voudrais 33 cl de coca", (1, "je voudrais 33 cl de coca")),  # une unité n'est jamais une quantité
    ],
)
def test_e_la_quantite_lue_ailleurs_qu_en_tete(dit, attendu):
    assert une_quantite(dit) == attendu


def test_e_decouper_garde_la_quantite_des_phrases_pl006_et_pl015():
    assert [(m.quantite, m.texte) for m in decouper("donnez-moi trois regina")] == [(3, "regina")]
    assert [(m.quantite, m.texte) for m in decouper("euh deux… trois regina")] == [(3, "regina")]
    assert [(m.quantite, m.texte) for m in decouper("donnez-moi trois regina et deux vestes")] == [(3, "regina"), (2, "vestes")]


# --------------------------------------------------------------------------- les expressions sont compilées une fois
def test_les_expressions_du_lot_sont_compilees_une_fois():
    import re

    from api.services.commande import lecture

    # lot R3 (contrat A) : les anciennes expressions de l'allergie sont supprimées, la règle simple D-15 a les siennes
    for objet in (S._FAMILLE, S._NIE_AVANT, S._RENVOI, S._PAS_SANS, S._COUPE, S._ROUVRE, S._PAR_CODE["lait"], S._UN_CODE, lecture._QUANTITE):
        assert isinstance(objet, re.Pattern)
