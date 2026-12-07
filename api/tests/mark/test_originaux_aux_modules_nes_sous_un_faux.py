"""[.mark] Un module importé pendant qu'un test remplace une fonction par ``monkeypatch`` ne garde pas ce faux après le test (instable ``test_transfert_repondeur``, 07/12).

Cause : ``test_passages_fiables_revue::test_6_sortie_transfert_au_rejeu_rien_ne_part`` pose ``monkeypatch.setattr("api.services.equipe.appel.cles_de_lappel", faux)``,
puis ``sorties.transferer_a`` importe pour la première fois ``api.services.equipe.diriger`` (``from ...appel import cles_de_lappel``) : le module lie le faux
pour toute la séance, et ``diriger`` refuse « camille » (« not a key of the team ») dans le test suivant qui l'utilise. Vert quand un autre test avait importé
``diriger`` avant : l'instabilité dépendait de l'ordre. Garde : la fixture automatique de ``conftest.py`` rend l'original aux modules nés pendant le test.
"""

import sys
import types

from api.tests.mark.conftest import rendre_leur_original_aux_modules_nes_pendant_un_test


def test_un_module_ne_avec_un_faux_retrouve_l_original():
    def original():
        return "vrai"

    def faux():
        return "faux"

    avant = set(sys.modules)
    nom = "api._module_fictif_ne_avec_un_faux"
    module = types.ModuleType(nom)
    module.fonction = faux  # ce que fait « from x import fonction » à un premier import sous le faux
    module.autre = original
    sys.modules[nom] = module
    try:
        assert rendre_leur_original_aux_modules_nes_pendant_un_test(avant, [(faux, original)]) == [f"{nom}.fonction"]
        assert module.fonction is original and module.autre is original
    finally:
        sys.modules.pop(nom, None)


def test_un_module_deja_la_n_est_pas_touche():
    def original():
        return "vrai"

    def faux():
        return "faux"

    existant = types.ModuleType("api._module_fictif_deja_la")
    existant.fonction = faux
    avant = set(sys.modules) | {"api._module_fictif_deja_la"}
    sys.modules["api._module_fictif_deja_la"] = existant
    try:
        assert rendre_leur_original_aux_modules_nes_pendant_un_test(avant, [(faux, original)]) == []
        assert existant.fonction is faux
    finally:
        sys.modules.pop("api._module_fictif_deja_la", None)


# Branchement de la fixture automatique : les deux tests qui suivent se jouent dans cet ordre. Le premier remplace une fonction par monkeypatch
# pendant qu'un module naît qui la lie ; le second, après le démontage du premier, exige que ce module ait retrouvé l'original. Sans la fixture : rouge.
_NOM = "api._module_fictif_garde_du_branchement_des_originaux"


def test_branchement_1_un_module_nait_sous_un_faux(monkeypatch):
    from api.services.equipe import appel

    monkeypatch.setattr(appel, "cles_de_lappel", lambda ctx: (["faux"], None))
    module = types.ModuleType(_NOM)
    module.cles_de_lappel = appel.cles_de_lappel  # le faux, comme à un premier import paresseux
    sys.modules[_NOM] = module


def test_branchement_2_apres_le_test_il_voit_l_original():
    from api.services.equipe import appel

    module = sys.modules.pop(_NOM)
    assert module.cles_de_lappel is appel.cles_de_lappel
    assert module.cles_de_lappel({}) == ([], None)


# Gardes NÉGATIVES (audit 07/12) : la fixture ne rend l'original qu'au module qui tient le faux sous le NOM remplacé, jamais à une valeur simple
# partagée (``"cle_api"`` posé dans chaque test par ``_sources_des_cerveaux_sur_cle_api_par_defaut`` : un module né avec ``CLE = "cle_api"`` ne doit pas
# devenir ``"claude_code"``), jamais à un module d'aide de tests (``api.tests.``), jamais à un attribut d'un autre nom qui tient le même objet.
_NOM_VALEUR = "api._module_fictif_garde_valeur_simple"
_NOM_AIDE = "api.tests.mark._module_fictif_garde_aide_de_tests"
_NOM_AUTRE = "api._module_fictif_garde_autre_nom"


def test_negatif_1_un_module_nait_avec_une_valeur_simple_partagee(monkeypatch):
    from api.services import sources_cerveaux

    assert sources_cerveaux.DEFAUT == "cle_api"  # posé par la fixture automatique
    module = types.ModuleType(_NOM_VALEUR)
    module.CLE = sources_cerveaux.DEFAUT  # le même objet texte, sous un autre nom
    sys.modules[_NOM_VALEUR] = module


def test_negatif_2_la_valeur_simple_est_restee():
    module = sys.modules.pop(_NOM_VALEUR)
    assert module.CLE == "cle_api"


def test_negatif_3_un_module_d_aide_de_tests_nait_sous_un_faux(monkeypatch):
    from api.services.equipe import appel

    monkeypatch.setattr(appel, "cles_de_lappel", lambda ctx: (["faux"], None))
    module = types.ModuleType(_NOM_AIDE)
    module.cles_de_lappel = appel.cles_de_lappel
    module.AIDE_FAUX = appel.cles_de_lappel
    sys.modules[_NOM_AIDE] = module
    test_negatif_3_un_module_d_aide_de_tests_nait_sous_un_faux.faux = appel.cles_de_lappel


def test_negatif_4_le_module_d_aide_a_garde_son_faux():
    module = sys.modules.pop(_NOM_AIDE)
    faux = test_negatif_3_un_module_d_aide_de_tests_nait_sous_un_faux.faux
    assert module.cles_de_lappel is faux and module.AIDE_FAUX is faux


def test_negatif_5_un_attribut_d_un_autre_nom_tient_le_faux(monkeypatch):
    from api.services.equipe import appel

    monkeypatch.setattr(appel, "cles_de_lappel", lambda ctx: (["faux"], None))
    module = types.ModuleType(_NOM_AUTRE)
    module.autre_nom = appel.cles_de_lappel
    sys.modules[_NOM_AUTRE] = module
    test_negatif_5_un_attribut_d_un_autre_nom_tient_le_faux.faux = appel.cles_de_lappel


def test_negatif_6_l_attribut_d_un_autre_nom_est_reste():
    module = sys.modules.pop(_NOM_AUTRE)
    assert module.autre_nom is test_negatif_5_un_attribut_d_un_autre_nom_tient_le_faux.faux
