"""[.mark] Vente additionnelle, fin (L4-8), reprise 2 : test de garde de « offerte » à la taille au-dessus, avec une VRAIE remise posée avant le premier tour.

Le test ``test_taille_acceptee_garde_l_offerte_dite_de_la_ligne_d_avant`` (reprise 1) pose la remise après le premier tour et met les trois pizzas sur une seule ligne :
il ne prouve rien sur la remise. Ici la remise « deux margheritas achetées, la troisième offerte » existe dès le premier tour, le panier a deux lignes (deux payées,
une offerte) et on joue les deux cas : la taille sur une payée, la taille sur la pizza offerte.
"""

from __future__ import annotations

from api.services.commande import moteur
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.test_vente_l3_fin_et_livraison import PIZZA, _carte, _fin
from api.tests.mark.test_restauration_remises_classeur import _poser



async def _jouer_la_taille(essai_de, offerte_en_premier: bool):
    """Client « Deux margheritas, la troisième offerte. C'est tout. » / Agent « En Mega, six euros de plus par pizza ? » / Client « Oui. » : la remise est posée AVANT
    le premier tour ; deux lignes, deux payées et une offerte (dite offerte au client, comme l'offre acceptée la pose) ; la taille porte sur la première ligne."""
    e = await _fin_avec_la_remise(essai_de)
    payees, offerte = e.p["lignes"][0], None
    assert payees["quantite"] == 3, e.p["lignes"]
    payees["quantite"] = 2
    offerte = {**payees, "n": payees["n"] + 1, "quantite": 1, "offerte_dite": True}
    e.p["lignes"][:] = [offerte, payees] if offerte_en_premier else [payees, offerte]
    e.ctx.configurations = {}
    await e.tour("non c'est tout", c_est_tout=True)
    q = AC.question_posee(e)
    assert e.p["proposition_en_plus"]["geste"] == "taille", e.retours[-1]
    return e, q


async def _fin_avec_la_remise(essai_de):
    e = await essai_de(carte=_carte(taille=True))
    await _poser(e.monde.c, e.monde.a, "DEUX-UNE-PIZZA", "x_achetes_y_offert", {"achetes": 2}, {"offerts": 1, "perimetre_offert": {"categories": ["pizzas-tomate"]}},
                 {"categories": ["pizzas-tomate"]})
    e.ctx.configurations = {"commande_vente_en_plus": False}
    await AC.a_emporter(e)
    await e.tour("les articles", ajouter=[{**PIZZA, "quantite": 3}])
    return e


async def _total(e) -> int:
    return int((await moteur.chiffrer_le_panier(e.source, e.p, moteur.Reglages())).faits["total"])


def _vue(e) -> list[tuple[str, int, bool]]:
    return [(l["nom"], int(l["quantite"]), bool(l.get("offerte_dite"))) for l in e.p["lignes"]]


async def test_taille_sur_une_payee_laisse_la_normale_offerte(essai_de):
    """(a) Panier « deux payées, une offerte », la taille porte sur les payées : deux Mega à 16,90 € + la Normale offerte = 33,80 €, la Normale garde « offerte »."""
    e, q = await _jouer_la_taille(essai_de, offerte_en_premier=False)
    assert await _total(e) == 2180
    await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    assert sorted(_vue(e)) == [("Margherita Mega", 2, False), ("Margherita Normale", 1, True)], _vue(e)
    assert await _total(e) == 3380, await _total(e)


async def test_taille_sur_l_offerte_garde_offerte_et_fait_payer_l_ecart(essai_de):
    """(b) Même panier, la taille porte sur la pizza offerte : la ligne Mega garde « offerte », la gratuité porte sur une Normale (la remise se recalcule par le panier),
    l'écart de taille (6 €) est payé : 2 Normales à 10,90 € + 6 € = 27,80 € (et non 21,80 €, ni 33,80 €). Avant ``d55831dd1``, la ligne perdait « offerte »."""
    e, q = await _jouer_la_taille(essai_de, offerte_en_premier=True)
    assert await _total(e) == 2180
    await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    assert sorted(_vue(e)) == [("Margherita Mega", 1, True), ("Margherita Normale", 2, False)], _vue(e)
    assert await _total(e) == 2780, await _total(e)
