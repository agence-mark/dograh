"""[.mark] L4-7, reprise (coordinateur 05/12 08 h 45 ; Q-N14, recos R-G appliquées en attendant Pierre) : quatre règles, une exigence chacune.

| Test | Règle |
|---|---|
| ``test_une_reponse_perimee_rejouee_est_ecartee_seule`` | R-G 1 : une réponse à une question qui n'est plus posée est écartée SEULE (B1), avant le contrôle de forme |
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
