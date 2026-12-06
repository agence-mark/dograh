"""[.mark] Clôture lot 4 (décision du coordinateur 04/12 17 h 3x) : le CODE, derrière la suite rouge ``E2 → G6 · G31 · G13`` (RC6).

1. ``identite_de_la_question({})`` rendait ``(None, None, (…))`` au lieu de ``()`` (sa doc : « ``()`` sans question ») ; ``du.py`` comptait donc « aucune question, aucun refus »
   comme la même chose redite et, au seuil, la boucle proposait à tort la sortie (P12). Client « En livraison. » / « Une margherita. » (la fiche renvoyée dans le tour) :
   l'agent ne propose plus de laisser un message à l'équipe.
2. Faible ``porte.py:763`` : le fait « ligne retirée » n'est pas posé quand chaque retrait de la fiche est refusé (INTROUVABLE) : rien de faux tenu pour fait (P8).
"""

from __future__ import annotations

from api.services.actions_communes import conversation as CONV
from api.services.actions_communes import journal_du_dit as J
from api.services.actions_communes.du import RETRAIT_D_UNE_LIGNE
from api.tests.mark.partie_1 import combinaisons as C


def test_sans_question_l_identite_est_vide():
    assert CONV.identite_de_la_question({}) == ()
    assert CONV.identite_de_la_question(None) == ()
    assert CONV.identite_de_la_question({"id": "Q-1", "type": "relecture", "jeton": "a"}) != ()   # témoin : une vraie question garde son identité


async def test_livraison_puis_un_article_redit_dans_le_tour_aucune_sortie_a_tort(faire_monde, monkeypatch):
    monde = await faire_monde("casa-italia")
    with C.horloge.remplacer(monde.base, C.OUVERTURE):
        partie = C.Partie(monde, monkeypatch)
        assert await partie.recette("E2")
        dites = []
        for g in ("G6", "G31", "G13"):
            o = await partie.geste(g)
            dites.append((g, str((o.retour or {}).get("a_faire") or "")))
    assert not [g for g, a in dites if J.A_FAIRE_SORTIE in a], dites


def test_retrait_refuse_partout_le_fait_ligne_retiree_n_est_pas_pose():
    from api.services.commande.porte import poser_la_ligne_retiree

    refuse = {"cases_executees": ["reponse", "retirer_article"],
              "resultats": [{"operation": "reponse", "statut_du_module": "OK"}, {"operation": "retirer_article", "statut_du_module": "INTROUVABLE", "faits": {"lignes": 1, "ligne": 2}}]}
    assert poser_la_ligne_retiree(refuse) is None
    fait = {"cases_executees": ["retirer_article"], "resultats": [{"operation": "retirer_article", "statut_du_module": "OK", "faits": {"retire": "Margherita Normale"}}]}
    du = poser_la_ligne_retiree(fait)                                                                     # témoin : un vrai retrait garde son fait
    assert du is not None and RETRAIT_D_UNE_LIGNE in du.faits_qui_engagent
