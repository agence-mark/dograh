"""[.mark] Tranche des correctifs B (01/12), le prix et l'alerte : T58a, T76.

T58a : « 300 g de houmous avec la découpe fine » (18 EUR le kilo, découpe fine +0,50 EUR par portion) : le prix de la ligne donné au modèle est celui du chiffrage de la commande,
supplément compris (5,90 EUR), jamais le seul prix du poids (5,40 EUR) : une seule source de calcul."""

from __future__ import annotations

from api.services.commande import contrat
from api.services.commande import etat_pour_le_modele as ETAT
from api.tests.mark.partie_1.aides_briques import brique


async def _houmous(essai_de, quantite: int = 1, **plus):
    e = await brique(essai_de, "QTE1S")
    _, objets = await e.source.charger_pour_l_appel()
    e.fiche_de_l_appel[contrat.CLE_DES_OBJETS] = objets
    r = await e.tour("trois cents grammes de houmous", ajouter=[{"article": "houmous", "quantite": quantite, "poids": "trois cents grammes", **plus}])
    return e, r


async def test_t58a_le_supplement_entre_dans_le_prix_de_la_ligne(essai_de):
    e, r = await _houmous(essai_de, composition=["découpe fine"])
    assert [x["prix"] for x in r["faits"]["prix_au_poids"]] == [590], r["faits"]
    ligne = e.p["lignes"][0]
    assert ligne["choix"], ligne  # la découpe fine est bien prise : le test ne passe pas à vide
    assert "cinq euros quatre-vingt-dix" in ETAT._libelle_de_la_ligne(ligne), ETAT._libelle_de_la_ligne(ligne)


async def test_t58a_deux_portions_avec_supplement(essai_de):
    e, r = await _houmous(essai_de, quantite=2, composition=["découpe fine"])
    assert [x["prix"] for x in r["faits"]["prix_au_poids"]] == [1180], r["faits"]


async def test_t58a_sans_supplement_le_prix_ne_change_pas(essai_de):
    """Une commande ordinaire au poids : le même fait qu'avant (540)."""
    e, r = await _houmous(essai_de)
    assert [x["prix"] for x in r["faits"]["prix_au_poids"]] == [540], r["faits"]


async def test_d3_le_supplement_ajoute_apres_coup_entre_dans_le_prix_dit(essai_de):
    """Client « 300 g de houmous. » / « 5,40 EUR » ; Client « Avec la découpe fine. » (``changer_quantite`` avec ``composition``) : le prix de la ligne que le modèle lit est celui du chiffrage
    (5,90 EUR), égal au total enregistré ensuite : une seule source du prix."""
    from api.tests.mark.partie_1 import aides_de_la_commande as AC

    e, r = await _houmous(essai_de)
    assert [x["prix"] for x in r["faits"]["prix_au_poids"]] == [540], r["faits"]
    await e.tour("avec la découpe fine", changer_quantite=[{"ligne": e.p["lignes"][0]["n"], "composition": ["découpe fine"]}])
    ligne = e.p["lignes"][0]
    assert ligne["choix"], ligne  # le supplément est bien pris : le test ne passe pas à vide
    assert ligne["prix_du_poids"] == 590, ligne
    assert "cinq euros quatre-vingt-dix" in ETAT._libelle_de_la_ligne(ligne), ETAT._libelle_de_la_ligne(ligne)
    await AC.refuser_la_proposition(e)
    await AC.jusqu_a_l_enregistrement(e)
    assert float(e.p["enregistree"]["total"]) in (5.9, 590.0), e.p["enregistree"]  # le total enregistré est celui du prix dit (selon l'unité du total : euros ou centimes)
