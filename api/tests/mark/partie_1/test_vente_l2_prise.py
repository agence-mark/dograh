"""[.mark] L4-7, audit 1 (coordinateur 05/12 09 h 35) : C21 et C10, une famille : un article est « pris » dès qu'il entre au panier, quel que soit le sens de la réponse et
qu'il ouvre une ligne ou s'ajoute à une ligne déjà là (fiche de la vente additionnelle, lot 2, geste 8 ; jamais jugé par les seuls numéros de ligne).

| Test | Règle |
|---|---|
| ``test_non_plutot_un_autre_article_est_note_autre_article`` | C21 : « non » et un ajout dans la même fiche : ``autre_article`` avec son montant, jamais « non », 0 € |
| ``test_un_article_ajoute_a_une_ligne_deja_la_est_pris`` | C21 : l'article qui s'ajoute à une ligne déjà là est pris : ``autre_article`` avec son montant |
| ``test_un_article_ajoute_a_une_ligne_deja_la_declenche_la_vente`` | C10 : la vente suit l'article pris dans le tour, même ajouté à une ligne déjà là |
"""

from __future__ import annotations

from api.services.actions_communes import conversation as CONV
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.test_vente_l1_trace_et_signal import _ventes


def _q(e) -> dict:
    return CONV.question_de(e.p) or {}


async def _question_de_vente(essai_de):
    """Client « Une margherita normale. » : la question de vente (le menu, famille *compléter*) attend."""
    e = await essai_de()
    await AC.a_emporter(e)
    await AC.premier_article(e)
    q = _q(e)
    assert q.get("type") == "proposition" and e.p["proposition_en_plus"]["famille"] == "completer", q
    return e, q


async def test_non_plutot_un_autre_article_est_note_autre_article(essai_de):
    """C21 : Agent « Je vous la mets en menu ? » / Client « Non, plutôt un Orangina. » (sens refuse et ajout) / avant : la trace gardait « non », 0 €, l'Orangina au panier /
    après : ``autre_article``, son montant (le prix de l'Orangina)."""
    e, q = await _question_de_vente(essai_de)
    await e.tour("non, plutôt un orangina", reponse={"question_id": q["id"], "sens": "refuse"}, ajouter=[{"article": "orangina", "quantite": 1}])
    assert any("Orangina" in str(l.get("nom")) for l in e.p["lignes"]), e.p["lignes"]
    vente = e.p["ventes"]["completer"]
    assert vente["reponse"] == "autre_article" and vente["montant"] > 0, vente
    trace = [(v["famille"], v["reponse"], v["montant_ajoute"]) for v in await _ventes(e)]
    assert ("completer", "autre_article", vente["montant"]) in trace, trace


async def test_un_article_ajoute_a_une_ligne_deja_la_est_pris(essai_de):
    """C21 : Agent « Je vous la mets en menu ? » / Client « Mettez-moi une autre margherita. » (elle s'ajoute à la ligne déjà là) / avant : aucune ligne neuve, la vente notée
    « non » / après : ``autre_article``, le montant de la margherita ajoutée."""
    e, q = await _question_de_vente(essai_de)
    lignes = len(e.p["lignes"])
    fiche = {"reponse": {"question_id": q["id"], "sens": "autre"}, "ajouter": [{"article": "margherita", "quantite": 1, "variante": "Normale"}]}
    await e.tour("une margherita", **fiche)  # le décor (Q1/Q2) : la même margherita redite, « un de plus ou la même ? », rien n'est appliqué
    assert _q(e).get("id") == q["id"], _q(e)
    await e.tour("une autre margherita, une de plus", **fiche)  # « un de plus » : redite une seconde fois, elle passe
    assert len(e.p["lignes"]) == lignes and int(e.p["lignes"][0]["quantite"]) == 2, e.p["lignes"]  # le décor : l'article s'ajoute bien à la ligne déjà là
    vente = e.p["ventes"]["completer"]
    assert vente["reponse"] == "autre_article" and vente["montant"] > 0, vente


async def test_un_article_ajoute_a_une_ligne_deja_la_declenche_la_vente(essai_de):
    """C10 : Client « Une margherita normale. » (la vente éteinte à ce tour), puis « Une autre margherita, une de plus. » (la vente rallumée ; elle s'ajoute à la ligne déjà là) / avant :
    aucune ligne neuve, aucune vente / après : l'article est pris dans ce tour, la question de vente suit."""
    e = await essai_de()
    e.ctx.configurations = {"commande_vente_en_plus": False}
    await AC.a_emporter(e)
    await AC.premier_article(e)
    assert _q(e).get("type") != "proposition", _q(e)
    e.ctx.configurations = {"commande_vente_en_plus": True}
    fiche = {"ajouter": [{"article": "margherita", "quantite": 1, "variante": "Normale"}]}
    await e.tour("une margherita", **fiche)  # le décor (Q1/Q2) : la même margherita redite, « un de plus ou la même ? », rien n'est appliqué
    await e.tour("une autre margherita, une de plus", **fiche)  # « un de plus » : redite une seconde fois, elle passe
    assert len(e.p["lignes"]) == 1 and int(e.p["lignes"][0]["quantite"]) == 2, e.p["lignes"]
    assert _q(e).get("type") == "proposition", (_q(e), e.retours[-1])
