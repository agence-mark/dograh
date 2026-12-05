"""[.mark] L4-rouges-3 : rouges nés de L4-7, vus aux tests longs sur 248bbef75, rejoués ici seuls (la fusion ou la suite précise, sans les tests longs).

Famille 2 (``test_fusions_de_deux[E8]``, G1+G27) : Q-N14 (1) écarte SEULE une réponse PÉRIMÉE (le numéro d'une question déjà posée, la fiche redite) ; un numéro que le
code n'a jamais donné (« Q-99 ») n'est pas périmé : sa forme est jugée (B4, M9 : ``sens`` devant une étape de formule refuse la fiche entière, l'article dit avec elle compris).
Famille 3 (``test_profondeur_2[E5]``, ``test_suites_tirees``, G26 · G20) : la question de la boisson et celle de la fin sont deux propositions à plusieurs idées ; leur objet
(le geste de la vente) les distingue (``CONV.identite_de_la_question``), sinon la question de la fin passe pour la même, renumérotée (RC9)."""

from __future__ import annotations

import pytest

from api.services.actions_communes import conversation as CONV
from api.tests.mark.partie_1 import combinaisons as C

pytestmark = pytest.mark.combinaisons


async def test_e8_un_article_et_une_reponse_a_un_numero_jamais_donne_la_fiche_est_refusee_entiere(faire_monde, monkeypatch):
    """Client : « Une regina, oui. » (le modèle écrit ``reponse`` à « Q-99 », jamais posée, devant l'étape « Pizza » du menu) / Agent : rien n'est pris, la question de
    l'étape est reposée (B4, M9) ; la regina n'entre pas à côté du menu."""
    monde = await faire_monde("casa-italia")
    r = await C.jouer(monde, monkeypatch, "E8", ("G1+G27",))
    assert r.atteint and r.joues == 1
    assert not r.fautes, r.fautes


async def test_e8_une_reponse_perimee_rejouee_reste_ecartee_seule(faire_monde, monkeypatch):
    """Q-N14 (1) tenue : une réponse au numéro d'une question DÉJÀ posée (la fiche redite) est écartée seule, le reste de la fiche est lu (« je répète », G32)."""
    monde = await faire_monde("casa-italia")
    r = await C.jouer(monde, monkeypatch, "E7", ("G23+G1", "G32"))
    assert r.atteint and r.joues == 2
    assert not r.fautes, r.fautes


async def test_e5_la_question_de_la_fin_n_est_pas_la_question_de_la_boisson_renumerotee(faire_monde, monkeypatch):
    """Client : « La grande. » (Agent : « Avec une boisson ? ») puis « C'est tout. » / Agent : « Un dessert pour finir ? » : une autre question, un autre numéro (RC9)."""
    monde = await faire_monde("casa-italia")
    r = await C.jouer(monde, monkeypatch, "E5", ("G26", "G20"))
    assert r.atteint and r.joues == 2
    assert not r.fautes, r.fautes


def test_deux_propositions_a_plusieurs_idees_de_deux_gestes_ne_sont_pas_la_meme_question():
    boisson = {"id": "Q-2", "type": "proposition", "geste": "boisson", "idees": ["Coca-Cola", "Orangina"], "article_propose": None, "objet": "proposition:boisson"}
    fin = {"id": "Q-3", "type": "proposition", "geste": "fin", "idees": ["Mousse au chocolat", "Flan Savary nature"], "article_propose": None, "objet": "proposition:fin"}
    assert CONV.identite_de_la_question(boisson)[1:] != CONV.identite_de_la_question(fin)[1:]
    assert CONV.identite_de_la_question({**boisson, "texte": "autre texte"}) == CONV.identite_de_la_question(boisson)  # le texte ne compte toujours pas (C7 B3)
