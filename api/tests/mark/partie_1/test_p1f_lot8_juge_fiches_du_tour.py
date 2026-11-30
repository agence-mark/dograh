"""[.mark] Plan final Partie 1, lot 8b-2 (T28 (a), registre) : le juge des combinaisons garde les fiches appliquées du tour comme le code (``porte.CLE_DES_FICHES_AJOUTEES``, plusieurs), et
ne les vide qu'au changement de tour ; avant, il ne gardait que la dernière, et une fiche appliquée plus tôt dans le même tour, redite au tour d'après (« je répète »), passait pour
nouvelle : une fausse faute RC2 (jamais un vert muet).

| Test | Ce qu'il prouve |
|---|---|
| deux fiches dans un tour | la première, redite au tour suivant, est « identique au tour d'avant » pour le juge, comme pour le code |
| changement de tour | au tour suivant la liste ne garde que ce tour-là : la fiche du tour d'avant, redite deux tours plus tard, n'est plus identique |
"""

from __future__ import annotations

import copy

from api.tests.mark.partie_1 import combinaisons as C

MARGHERITA_DITE = {"ajouter": [{"article": "margherita", "quantite": 1, "variante": "Normale"}]}
REGINA_DITE = {"ajouter": [{"article": "regina", "quantite": 1, "variante": "Normale"}]}


async def _deux_fiches_dans_un_tour(faire_monde, monkeypatch) -> C.Partie:
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    await partie._executer("recette", "à emporter", {"mode_de_retrait": "emporter"}, C._inchange)
    await partie._executer("A", "une margherita normale", MARGHERITA_DITE, C._plus(C.MARGHERITA))
    await partie._executer("B", None, REGINA_DITE, C._plus(C.REGINA))  # la même phrase, un second passage du modèle : le même tour
    return partie


async def test_deux_fiches_appliquees_dans_un_tour_sont_toutes_deux_celles_du_tour_d_avant(faire_monde, monkeypatch):
    partie = await _deux_fiches_dans_un_tour(faire_monde, monkeypatch)
    partie.e.dit("je répète")  # le tour suivant
    assert partie._identique_au_tour_d_avant(MARGHERITA_DITE, partie.p), "la première fiche du tour d'avant n'est plus vue"
    assert partie._identique_au_tour_d_avant(REGINA_DITE, partie.p)


async def test_au_changement_de_tour_la_liste_ne_garde_que_le_tour_d_avant(faire_monde, monkeypatch):
    partie = await _deux_fiches_dans_un_tour(faire_monde, monkeypatch)
    partie.e.dit("je répète")
    await partie._executer("C", None, {"ajouter": [{"article": "margherita", "quantite": 2, "variante": "Normale"}]}, C._plus(C.MARGHERITA, 2))
    partie.e.dit("encore")
    assert not partie._identique_au_tour_d_avant(MARGHERITA_DITE, partie.p), "deux tours plus tard, la fiche du premier tour n'est plus celle du tour d'avant"


async def _depart_avec_une_ligne_et_un_article_garde(faire_monde, monkeypatch) -> C.Partie:
    """E4 (à emporter, une margherita au panier), « finalement en livraison » (sans adresse), puis « une regina normale » : 1 ligne au panier, 1 regina gardée de côté (faute d'adresse)."""
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await partie.recette("E4")
    await partie.geste("G15")
    await partie.geste("G1")
    assert C.lignes_de(partie.p) and C.en_attente(partie.p) == 1, (C.lignes_de(partie.p), C.en_attente(partie.p))
    return partie


async def test_vider_et_redire_un_article_garde_n_est_pas_une_faute_rc2(faire_monde, monkeypatch):
    """§ 17 l.407 (le vidage emporte l'article gardé d'avant, l'article dit ensuite entre) ; T32 (Evan, 29/11 20 h 53) : « vider ET annuler » avec un article est refusé (``annulation_ou_suite``), le
    vidage se dit seul (G12, ``vider_le_panier``). Une ligne au panier, une regina gardée ; « on recommence tout, une regina normale » : la ligne part, l'ancien article gardé part avec elle, le nouveau est gardé
    à son tour. Le compte des gardés ne bouge pas (1 avant, 1 après) : le juge RC2 ne doit pas y voir un article perdu. Le vidage a bien eu lieu (la ligne a disparu), sinon ce test serait creux."""
    partie = await _depart_avec_une_ligne_et_un_article_garde(faire_monde, monkeypatch)
    o = await partie.fusion(("G12", "G1"))
    assert "vider_le_panier" in ((o.retour or {}).get("cases_executees") or []) and C.lignes_de(o.avant) and not C.lignes_de(o.apres), (o.retour.get("cases_executees"), C.lignes_de(o.apres))
    assert C.en_attente(o.avant) == 1 == C.en_attente(o.apres), (C.en_attente(o.avant), C.en_attente(o.apres))
    assert C.rc2(o) == [], C.rc2(o)


def _mutation_du_vidage_qui_garde_l_attente(monkeypatch):
    from api.services.commande import moteur

    vrai_vidage = moteur.vider_commande

    async def vidage_qui_garde_l_attente(source, p, regles):
        gardes = copy.deepcopy(p.get("dits_en_attente"))
        resultat = await vrai_vidage(source, p, regles)
        p["dits_en_attente"] = gardes  # la faute : ce qui était gardé avant la fiche survit au vidage
        return resultat

    monkeypatch.setattr(moteur, "vider_commande", vidage_qui_garde_l_attente)


async def test_le_vidage_qui_garde_un_article_d_avant_est_une_faute_rc2(faire_monde, monkeypatch):
    """R1 de l'audit 8b-2 : « on recommence, une regina » : la fiche vide le panier ET ajoute une regina. Si le vidage laisse l'ancien article gardé de côté (mutation : ``vider_commande`` garde l'attente),
    l'ancien reste en plus du nouveau (2 gardés) : le juge ne doit pas l'excuser comme « gardé de côté », même quand le compte gardé ne baisse pas. Rejoué selon T32 : le vidage se dit seul (G12)."""
    _mutation_du_vidage_qui_garde_l_attente(monkeypatch)
    partie = await _depart_avec_une_ligne_et_un_article_garde(faire_monde, monkeypatch)
    o = await partie.fusion(("G12", "G1"))
    assert o is not None and C.en_attente(o.apres) == 2, C.en_attente(o.apres)  # l'ancien reste et le nouveau s'ajoute
    assert any(code == "RC2" for code, _ in C.rc2(o)), "le juge excuse un article d'avant gardé après le vidage"


async def test_l_annulation_qui_garde_un_article_d_avant_est_une_faute_rc2(faire_monde, monkeypatch):
    """Même garde par l'annulation seule (G13, T32 : annuler ne se dit plus avec un article) : l'annulation vide aussi les articles gardés ; la mutation les laisse survivre, le juge le voit."""
    _mutation_du_vidage_qui_garde_l_attente(monkeypatch)
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await partie.recette("E2")
    await partie.geste("G1")
    o = await partie.geste("G13")
    assert o is not None and C.en_attente(o.apres) == 1, C.en_attente(o.apres)  # l'ancien article survit à l'annulation
    assert any(code == "RC2" for code, _ in C.rc2(o)), "le juge excuse un article d'avant gardé après l'annulation"
