"""[.mark] Une seule voix, lot R3 (partie B) : l'allergie déjà notée, la ligne « non précisée », les plats de la carte lus sans requête.

Contrat : Labo-agent-vocal/plans/une-seule-voix/lot-e/2026-12-08-contrat-lot-r3.md (B, et D-16). Fonctions pures, sans base, sans modèle.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from api.tests.mark.une_seule_voix.test_lot_e_souffle import FauxClient, recherche_fausse  # noqa: F401


def _vraie_source():
    from api.services.restauration.source_commande import SourceClasseur

    return SourceClasseur(SimpleNamespace(), SimpleNamespace(etablissement_id=1))  # aucune connexion de la couche d'accès : lecture sans la carte


class SourceR3(FauxClient):
    """La fausse carte du lot E, avec les vrais gestes d'allergie de la source de la restauration."""

    def __init__(self):
        super().__init__()
        self._vraie = _vraie_source()

    def signalement_d_allergie(self, phrase):
        return self._vraie.signalement_d_allergie(phrase)

    def ligne_du_signalement(self, dits):
        return self._vraie.ligne_du_signalement(dits)

    def signalements_dits(self, texte):
        return self._vraie.signalements_dits(texte)

    def mots_non_reconnus(self, texte):
        return self._vraie.mots_non_reconnus(texte)


def test_b_la_ligne_dit_non_precisee_en_toutes_lettres():
    ligne = _vraie_source().ligne_du_signalement(["gluten", "non_precisee"])
    assert ligne == "allergie possible : gluten, non précisée, à vérifier et noter", ligne


@pytest.mark.parametrize(
    "phrase, notee, attendu",
    [
        ("je suis allergique au gluten et au kiwi", "gluten", "non précisée"),  # le kiwi n'est pas noté : il reste soufflé
        ("je suis allergique au kiwi", "gluten", "non précisée"),
        ("je suis allergique au kiwi et à la fraise", "kiwi", "non précisée"),  # la fraise n'est pas notée
        ("je suis allergique au kiwi", "kiwi", None),  # le même mot redit : la note le dit déjà
        ("je suis allergique au kiwi", "Kiwi, à vérifier", None),
        ("je suis allergique", "noix", None),  # [] avec une note : la note le dit déjà
        ("je suis allergique au gluten et au kiwi", "", "gluten, non précisée"),  # rien de noté : tout est soufflé
    ],
)
async def test_b_allergie_deja_notee(recherche_fausse, phrase, notee, attendu):  # noqa: F811
    from api.services.commande.souffle import souffler

    ligne = await souffler(SourceR3(), None, phrase, {"allergie": notee}, 1)
    if attendu is None:
        assert not (ligne and "allergie possible" in ligne), ligne
    else:
        assert ligne and f"allergie possible : {attendu}" in ligne, ligne


def test_b_le_plat_de_la_carte_se_lit_dans_l_index_en_memoire_sans_requete():
    from api.db.bases_clients import restauration
    from api.db.bases_clients.recherche_liste import Element
    from api.db.bases_clients.recherche_liste_index import GESTIONNAIRE

    connexion = SimpleNamespace(nom_base="base_du_lot_r3")  # aucune méthode de requête : un appel à la base lèverait
    assert restauration.plat_de_la_carte_en_memoire(connexion, 7) is None  # index absent : lecture sans la carte
    elements = [Element(n.lower(), n, categorie="pizzas") for n in ("Regina", "4 Fromages", "Margherita")]
    GESTIONNAIRE.preparer(("base_du_lot_r3", "carte", 7), 1, elements)
    try:
        est_un_plat = restauration.plat_de_la_carte_en_memoire(connexion, 7)
        assert est_un_plat is not None
        assert est_un_plat("quatre fromages") and est_un_plat("4 fromages") and est_un_plat("regina")
        assert not est_un_plat("lait")
    finally:
        GESTIONNAIRE.oublier(("base_du_lot_r3", "carte", 7))


def test_b_la_source_ecarte_un_plat_de_sa_carte_en_memoire():
    from api.db.bases_clients.recherche_liste import Element
    from api.db.bases_clients.recherche_liste_index import GESTIONNAIRE
    from api.services.restauration.source_commande import SourceClasseur

    source = SourceClasseur(SimpleNamespace(nom_base="base_du_lot_r3_b"), SimpleNamespace(etablissement_id=8))
    phrase = "pas d'allergie, moi c'est la quatre fromages"
    assert source.signalement_d_allergie(phrase) == ["lait"]  # sans carte en mémoire : le fromage hors négation compte (D-15)
    GESTIONNAIRE.preparer(("base_du_lot_r3_b", "carte", 8), 1, [Element(n.lower(), n, categorie="pizzas") for n in ("Regina", "4 Fromages")])
    try:
        assert source.signalement_d_allergie(phrase) is None  # « quatre fromages » est un plat de la carte : pas une allergie (D-16)
    finally:
        GESTIONNAIRE.oublier(("base_du_lot_r3_b", "carte", 8))
