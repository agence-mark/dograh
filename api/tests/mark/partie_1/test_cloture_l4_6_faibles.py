"""[.mark] L4-6, faibles de l'audit : un article refusé n'est plus reproposé de tout l'appel (Q-N24, 99-a-valider) ; relecture « offert / pressé » ; question de vente sur
une carte de la fiche de latence (L05-02).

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
