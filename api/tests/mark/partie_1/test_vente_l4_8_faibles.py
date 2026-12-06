"""Faibles du lot 4 (L4-8) : deux preuves que le code d'avant donnait déjà, sans test dédié.

| Test | Case |
|---|---|
| ``test_taille_acceptee_garde_le_retrait_de_la_ligne`` | E24, décision du coordinateur du 05/12 (retraits gardés) |
| ``test_la_ligne_suivante_prend_le_relais_du_trou_taille`` | E24, C17 (la première ligne qui a une taille au-dessus) |
"""
from __future__ import annotations

from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.test_vente_l3_fin_et_livraison import PIZZA, _carte, _fin, _geste, _sans_supplement_en_mega, _trous_de_la_fin

REGINA = {"article": "regina", "quantite": 1, "variante": "Normale"}


async def test_taille_acceptee_garde_le_retrait_de_la_ligne(essai_de):
    """Client « Trois margheritas sans basilic, c'est tout. » / Agent « En Mega, deux euros de plus par pizza ? » / Client « Oui. » : trois Mega, le retrait suit (un
    ingrédient se retire à toute taille du même plat : la carte le dit par plat, pas par taille ; un retrait que le chiffrage ne connaît pas est refusé dès l'ajout)."""
    e = await _fin(essai_de, [{**PIZZA, "quantite": 3, "sans": ["basilic frais"]}], carte=_carte(taille=True))
    assert e.p["lignes"][0]["retires"], e.p["lignes"]  # le décor : le retrait est bien sur la ligne
    e.ctx.configurations = {}
    await e.tour("non c'est tout", c_est_tout=True)
    q = AC.question_posee(e)
    assert e.p["proposition_en_plus"]["geste"] == "taille", e.retours[-1]
    await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    [ligne] = e.p["lignes"]
    assert (ligne["nom"], ligne["quantite"]) == ("Margherita Mega", 3) and ligne["retires"], ligne


async def test_la_ligne_suivante_prend_le_relais_du_trou_taille(essai_de):
    """Client « Deux margheritas jambon et une regina, c'est tout. » (la Mega de la margherita ne prend aucun supplément) / Agent : la première ligne ne se propose pas
    en Mega, la SUIVANTE la prend : « En Mega, la regina ? » (cible : la ligne 2, jamais un silence ni la ligne 1)."""
    e = await _fin(essai_de, [{**PIZZA, "quantite": 2, "supplements": ["Jambon"]}, REGINA], carte=_sans_supplement_en_mega(_carte(taille=True)))
    trou = _geste(await _trous_de_la_fin(e), "taille")
    assert trou is not None, await _trous_de_la_fin(e)
    assert trou["cibles"] == [2] and trou["idees"][0]["article"] == "Regina", trou
