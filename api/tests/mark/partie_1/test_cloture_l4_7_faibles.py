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


async def test_retrouver_est_sans_objet_tant_que_la_question_de_vente_attend(essai_de):
    """L4-7 (audit 2, ``porte.py`` ``_appliquer``) : le chemin « retrouver refuse la suite pendant que la vente attend sa réponse » n'existe pas : retrouver est cachée dès qu'une
    question autre que « quelle commande » attend, donc la fiche « Non, plutôt un Orangina, et retrouvez la commande de Karim » est refusée en entier (``case_sans_objet``),
    rien n'est pris, et la question de vente reste posée, sans réponse notée à tort."""
    from api.services.actions_communes import conversation as CONV
    from api.services.commande import contrat, moteur

    vue = contrat.VueDeLaCommande(lignes=1, question={"type": "proposition"})
    assert contrat.CASE_RETROUVER in contrat.cases_cachees(vue)
    e = await essai_de()
    await AC.a_emporter(e)
    await AC.premier_article(e)
    q = CONV.question_de(e.p) or {}
    assert q.get("type") == "proposition", q
    famille = moteur.famille_en_attente(e.p)
    r = await e.tour("non, plutôt un orangina, et retrouvez la commande de Karim", reponse={"question_id": q["id"], "sens": "refuse"},
                     ajouter=[{"article": "orangina", "quantite": 1}],
                     retrouver_une_commande_enregistree={"prenom": "Karim", "adresse": "12 rue de la République"})
    assert r.get("raison") == "case_sans_objet" and e.p["ventes"][famille]["reponse"] is None, (e.p["ventes"], r)
    assert (CONV.question_de(e.p) or {}).get("id") == q["id"]
