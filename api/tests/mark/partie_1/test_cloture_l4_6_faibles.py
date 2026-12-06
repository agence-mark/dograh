"""[.mark] L4-6, faibles de l'audit : un article refusé n'est plus reproposé de tout l'appel (Q-N24, 99-a-valider) ; relecture « offert / pressé ».

Client « Non merci » au Coca / Agent ne dit pas ensuite « Et la boisson offerte, un Coca ? » ; une autre boisson reste possible.
"""

from __future__ import annotations

from api.services.actions_communes import conversation as CONV
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.test_vente_l2_completer import MARGHERITA_MEGA, _carte, _idees, _offre


async def test_article_refuse_jamais_repropose_dans_une_autre_famille(essai_de):
    """Q-N24 : « Non merci » à la question de boisson (Coca, Coca Zéro, Orangina) ; l'offre « un burger acheté, une boisson offerte » devient à portée avec le
    burger suivant : ses idées sont des boissons, mais jamais celles que le client vient de refuser."""
    e = await essai_de(carte=_carte())
    await _offre(e.monde.c, e.monde.a, "BURGER-BOISSON", ["burgers"], ["boissons"])
    await AC.a_emporter(e)
    await e.tour("une margherita mega", ajouter=[MARGHERITA_MEGA])
    q = CONV.question_de(e.p) or {}
    assert e.p["proposition_en_plus"]["famille"] == "completer" and "Coca-Cola" in _idees(e), (q, _idees(e))
    await e.tour("non merci", reponse={"question_id": q["id"], "sens": "refuse"})
    assert e.p["ventes"]["completer"]["reponse"] == "non", e.p["ventes"]
    await e.tour("et un cheeseburger ketchup", ajouter=[{"article": "cheeseburger", "quantite": 1, "supplements": ["Ketchup"]}])
    proposee = e.p.get("proposition_en_plus") or {}
    assert proposee.get("geste") == "offre" and proposee.get("idees"), (proposee, e.retours[-1])
    refuses = {"Coca-Cola", "Coca-Cola Zéro", "Orangina"}
    assert not refuses & set(_idees(e)) and _idees(e), _idees(e)


async def _offre_automatique(essai_de, **presse):
    """Le décor : « dès dix euros, un Coca offert » (``seuil_panier``, l'article offert part au panier de lui-même : c'est ce qui produit ``offerts`` au chiffrage) ; la
    question de boisson est fermée par « non merci » (``presse`` : en le disant dans la même fiche) : à la fin du décor aucune question de vente ne reste posée."""
    from api.tests.mark.test_restauration_remises_classeur import _poser

    e = await essai_de(carte=_carte())
    await _poser(e.monde.c, e.monde.a, "SEUIL", "seuil_panier", {"minimum": 1000}, {"offert": {"codes": ["BOI-COCA-COLA-33-CL"]}}, {})
    await AC.a_emporter(e)
    await e.tour("une margherita mega", ajouter=[MARGHERITA_MEGA])
    q = CONV.question_de(e.p) or {}
    assert q.get("type") == "proposition", (q, e.retours[-1])
    await e.tour("non merci", reponse={"question_id": q["id"], "sens": "refuse"}, **presse)
    assert not e.p.get("proposition_en_plus") and (CONV.question_de(e.p) or {}).get("type") != "proposition", (e.p.get("proposition_en_plus"), e.retours[-1])
    return e


async def _relecture(e):
    from api.services.commande import moteur

    return moteur.poser_la_relecture(e.source, e.p, await moteur.chiffrer_le_panier(e.source, e.p, moteur.Reglages()))


async def test_relecture_offert_dit_sans_presse_tu_avec_presse(essai_de):
    """L4-6 (d), E7 : Client « Une margherita mega. » / Agent « Une boisson avec ça ? » / Client « Non merci. » : la relecture nomme le Coca offert (contrôle, sans ``presse`` :
    le décor produit bien ``offerts``) ; Client pressé (« Non non, juste ça ») : la relecture ne dit aucune offre (``reglement.py``, ``presse``)."""
    libre = await _offre_automatique(essai_de)
    r = await _relecture(libre)
    assert r.faits.get("offerts") == [{"nom": "Coca-Cola", "quantite": 1}], r.faits  # le contrôle : sans presse, l'offre se dit

    presse = await _offre_automatique(essai_de, presse=True)
    assert presse.p.get("presse") is True and not presse.p.get("proposition_en_plus")
    r = await _relecture(presse)
    assert "offerts" not in r.faits and [l["nom"] for l in r.faits["lignes"]] == ["Margherita Mega"], r.faits
