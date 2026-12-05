"""[.mark] L4-7, reprise (coordinateur 05/12 08 h 45 ; Q-N14, recos R-G appliquées en attendant Pierre) : quatre règles, une exigence chacune.

| Test | Règle |
|---|---|
| ``test_une_reponse_perimee_rejouee_est_ecartee_seule`` | R-G 1 : une réponse à une question qui n'est plus posée est écartée SEULE (B1), avant le contrôle de forme |
| ``test_la_question_du_changement_reposee_rend_l_heure_d_avant`` | R-G 4 : la question du changement d'heure reposée rend l'heure d'avant, gardée à sa naissance |
"""

from __future__ import annotations

from api.services.actions_communes import conversation as CONV
from api.tests.mark.partie_1 import aides_de_la_commande as AC


def _q(e) -> dict:
    return CONV.question_de(e.p) or {}


def _raisons(r: dict) -> set[str]:
    return {str(x.get("raison")) for x in r.get("refus") or [] if isinstance(x, dict)}


async def test_une_reponse_perimee_rejouee_est_ecartee_seule(essai_de):
    """R-G 1 : Client « Une margherita et une regina, oui. » (le « oui » au menu, qui ouvre l'étape de la boisson), puis la même fiche redite : la réponse vise une question
    qui n'est plus posée (la question en attente est l'étape) : elle est écartée seule ; le reste de la fiche est lu (ici, la même fiche qu'au tour d'avant : « un de plus,
    ou c'était la même ? »), jamais refusé en entier pour une sous-case de réponse sans objet."""
    e = await essai_de()
    await AC.a_emporter(e)
    await AC.premier_article(e)
    q = _q(e)
    assert q.get("geste") == "formule", q
    fiche = {"ajouter": [{"article": "margherita", "quantite": 1, "variante": "Normale"}, {"article": "regina", "quantite": 1, "variante": "Normale"}],
             "reponse": {"question_id": q["id"], "sens": "accepte"}}
    await e.tour("une margherita et une regina, oui", **fiche)
    assert _q(e).get("type") == "etape", _q(e)
    r = await e.tour("une margherita et une regina, oui", **fiche)
    assert "case_sans_objet" not in _raisons(r) and r.get("raison") == "fiche_identique_au_tour_d_avant", r
    assert "reponse" in (r.get("faits") or {}).get("cases_non_prises", []) or "question_inconnue" in _raisons(r), r  # la réponse périmée : écartée seule, et dite


async def test_la_formule_ne_vise_jamais_une_boisson_un_dessert_ou_un_accompagnement(essai_de):
    """R-G 2 (C12 précisé) : Client « Une margherita mega et un Orangina. » à midi : le Menu Entreprise (pizza et boisson) accepte l'Orangina sur sa ligne boisson, mais la
    formule ne vise qu'un plat (une ligne qui n'est ni boisson, ni dessert, ni accompagnement) : jamais « je vous mets l'Orangina en menu ? »."""
    from api.services.commande import moteur

    e = await essai_de()
    e.ctx.configurations = {"commande_vente_en_plus": False}
    await AC.a_emporter(e)
    await e.tour("une margherita mega et un orangina", ajouter=[{"article": "margherita", "quantite": 1, "variante": "Mega"}, {"article": "orangina", "quantite": 1}])
    chiffre = await moteur.chiffrer_le_panier(e.source, e.p, moteur.Reglages())
    trous = await e.source.trous_de_vente(e.p["mode"], chiffre.faits["lignes"], "article")
    assert "formule" not in [t["geste"] for t in trous], trous
    temoin = await essai_de()  # la margherita normale seule : le menu la vise
    temoin.ctx.configurations = {"commande_vente_en_plus": False}
    await AC.a_emporter(temoin)
    await AC.premier_article(temoin)
    chiffre = await moteur.chiffrer_le_panier(temoin.source, temoin.p, moteur.Reglages())
    assert "formule" in [t["geste"] for t in await temoin.source.trous_de_vente(temoin.p["mode"], chiffre.faits["lignes"], "article")]


async def test_offre_presque_atteinte_propose_ce_qui_la_debloque(essai_de):
    """R-G 3 (C11 précisé) : « deux pizzas achetées, une boisson offerte », Client « Une margherita mega. » : l'offre est presque atteinte ; la question de vente (famille
    *proposer*, geste offre) a pour idées les pizzas qui la débloquent, payantes, et le nom de l'offre ; « Oui. » sans pizza nommée : rien n'est pris, la question reste."""
    from api.tests.mark.test_restauration_remises_classeur import _poser

    e = await essai_de()
    await _poser(e.monde.c, e.monde.a, "DEUX-UNE", "x_achetes_y_offert", {"achetes": 2}, {"offerts": 1, "perimetre_offert": {"categories": ["boissons"]}},
                 {"categories": ["pizzas-tomate"]})
    await AC.a_emporter(e)
    r = await e.tour("une margherita mega", ajouter=[{"article": "margherita", "quantite": 1, "variante": "Mega"}])
    proposee = e.p.get("proposition_en_plus") or {}
    assert proposee.get("geste") == "offre" and proposee.get("famille") == "proposer", (proposee, r)
    idees = proposee["idees"]
    assert idees and all(not i["offerte"] and i["prix"] for i in idees) and r["resultats"][-1]["faits"]["vente"]["offre"] == "Remise DEUX-UNE", (idees, r)
    assert {i["nom"] for i in idees} <= {"Margherita", "Regina", "4 Formaggi", "Capre e Miel", "Calzone", "Mediterraneo", "Napoli"}, idees
    q = _q(e)
    await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    assert len(e.p["lignes"]) == 1 and _q(e).get("id") == q["id"], (e.p["lignes"], _q(e))


async def test_la_question_du_changement_reposee_rend_l_heure_d_avant(essai_de):
    """R-G 4 (Q-N13 suite, Q-N14) : Client « Plutôt pour dix-neuf heures. » (rien n'est parti à la voix) / « Oui. » (pas entendue : reposée) : le modèle redit la nouvelle heure
    (``changement_a_confirmer.quand_dit``) et reçoit aussi l'heure d'avant (``changement_a_confirmer.avant_le_changement.quand_dit``), gardée à la naissance de la question :
    « de dix-neuf heures quarante à dix-neuf heures, c'est bon ? » ne contredit plus rien."""
    from api.services.commande import moteur
    from api.services.commande import registre as RQ
    from api.services.commande import porte as PORTE

    e = await essai_de("casa-italia")
    await AC.a_emporter(e)
    await AC.premier_article(e)
    await AC.refuser_la_proposition(e)
    await AC.jusqu_a_l_enregistrement(e)
    avant = (moteur.commande_de_l_appel(e.p) or {}).get("quand_dit")
    assert avant, moteur.commande_de_l_appel(e.p)
    e.voix = False
    await e.tour("Plutôt pour dix-neuf heures.", heure="dix-neuf heures")
    quand = ((e.fiche_de_l_appel.get(PORTE.CLE_TEXTES_DU_CODE) or {}).get("chiffres_exiges") or {}).get("quand")
    assert quand and quand != avant, (quand, avant)
    q = _q(e)
    assert q.get("type") == RQ.TYPE_CHANGEMENT_A_RELIRE, q
    r = await e.tour("Oui.", reponse={"question_id": q["id"], "sens": "accepte"})
    assert _q(e).get("id") == q["id"], _q(e)
    assert r["faits"].get("changement_a_confirmer") == {"quand_dit": quand, "avant_le_changement": {"quand_dit": avant}}, r["faits"]
