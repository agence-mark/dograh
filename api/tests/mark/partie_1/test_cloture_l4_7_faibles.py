"""[.mark] L4-7, faible de l'audit 1 : l'offre presque atteinte est triée avec la meilleure vente d'abord (C4).

Client « Une margherita mega. » (« deux pizzas achetées, une boisson offerte » : presque atteinte) : les idées qui la débloquent sont des pizzas, la meilleure vente calculée
de la rubrique en tête (avant le cœur et l'ordre de la carte), comme pour toute autre idée de vente (C4, 20-decisions-modules).
"""

from __future__ import annotations

from datetime import timedelta

from api.tests.mark.banc_a.commun import carte_de
from api.tests.mark.partie_1 import aides_de_la_commande as AC


async def test_offre_presque_atteinte_meilleure_vente_d_abord(essai_de):
    from api.tests.mark.moteur_trois.test_co1_meilleures_ventes import poser
    from api.tests.mark.test_restauration_remises_classeur import _poser

    carte = carte_de("casa-italia")
    exigeants = {g["id"] for g in carte["groupes"] if g["min"] >= 1}  # un article qui exige un choix passe toujours après (C4)
    pizzas = [p for p in carte["produits"] if p["categorie_id"] == "pizzas-tomate" and not exigeants & set(p["groupes"])]
    derniere = pizzas[-1]  # la dernière de la rubrique : sans la meilleure vente, elle ne passerait jamais devant
    e = await essai_de()
    await poser(e.monde.c, e.monde.a, timedelta(weeks=6), [("PIZ-MARGHERITA-NORMALE", 1)])  # l'historique dépasse les 4 semaines du réglage
    await poser(e.monde.c, e.monde.a, timedelta(weeks=1), [(derniere["declinaisons"][0]["code_caisse"], 5)])
    await _poser(e.monde.c, e.monde.a, "DEUX-UNE", "x_achetes_y_offert", {"achetes": 2}, {"offerts": 1, "perimetre_offert": {"categories": ["boissons"]}},
                 {"categories": ["pizzas-tomate"]})
    await AC.a_emporter(e)
    r = await e.tour("une margherita mega", ajouter=[{"article": "margherita", "quantite": 1, "variante": "Mega"}])
    proposee = e.p.get("proposition_en_plus") or {}
    assert proposee.get("geste") == "offre", (proposee, r)
    assert proposee["idees"][0]["nom"] == derniere["nom"], [i["nom"] for i in proposee["idees"]]


async def test_reponse_de_la_vente_notee_meme_quand_retrouver_refuse_la_suite(essai_de):
    """L4-7 (audit 2, ``porte.py`` ``_appliquer``) : la question de vente attend ; Client « Non, plutôt un Orangina, et retrouvez ma commande de Karim » : retrouver n'a rien
    repris, la suite (l'Orangina) est refusée ; la réponse à la vente n'en est pas moins reçue : elle est notée (« non »), jamais laissée sans réponse."""
    from api.services.actions_communes import conversation as CONV
    from api.services.commande import moteur

    e = await essai_de()
    await AC.a_emporter(e)
    await AC.premier_article(e)
    q = CONV.question_de(e.p) or {}
    assert q.get("type") == "proposition", q
    famille = moteur.famille_en_attente(e.p)
    assert famille and e.p["ventes"][famille]["reponse"] is None, e.p.get("ventes")
    r = await e.tour("non, plutôt un orangina, et retrouvez la commande de Karim", reponse={"question_id": q["id"], "sens": "refuse"},
                     ajouter=[{"article": "orangina", "quantite": 1}],
                     retrouver_une_commande_enregistree={"prenom": "Karim", "adresse": "12 rue de la République"})
    assert e.p["ventes"][famille]["reponse"] is not None, (e.p["ventes"], r)
