"""[.mark] Décision d'Evan T32 (29/11 20 h 53, fiche ``decisions-evan-annulation-ambigue-fiche.md``) : une annulation dite avec un article ou une valeur dans la même fiche ne fait rien.

Client « Une regina, et annulez tout. » : on ne sait pas s'il garde la regina ou s'il annule. Le code n'exécute RIEN (ni l'annulation, ni l'article, ni la valeur), rend le fait brut
``annulation_ou_suite`` avec les noms des cases en conflit, et le modèle demande ce que veut le client. Aucune phrase n'est composée par le code.
Avant : panier vidé puis regina ajoutée (« annulez tout, finalement en livraison » : annulée puis mode posé) / après : rien ne bouge, le modèle redemande.
Inchangés : « Annulez tout » seul (annulée), « Annulez tout, une regina à la place » dit avec ``vider_le_panier`` + ``ajouter`` (la regina reste, sans question), « Non, et annulez tout »
(réponse refuse + annuler), « Annulez tout, c'est tout » (``c_est_tout`` est hors du conflit)."""

from __future__ import annotations

from api.tests.mark.partie_1.aides_de_la_commande import annuler_en_confirmant

from api.services.actions_communes import conversation as CONV
from api.services.actions_communes.enveloppe import REFUS_DE_LA_FICHE
from api.tests.mark.partie_1 import glossaire as GL
from api.tests.mark.partie_1.aides_de_la_commande import a_emporter, jusqu_a_l_enregistrement, premier_article, question_posee, refuser_la_proposition

RAISON = "annulation_ou_suite"
REGINA = {"article": "regina", "quantite": 1, "variante": "Normale"}


def _etat(e) -> dict:
    """Ce qu'une fiche refusée entière ne doit pas toucher : les lignes, le mode, l'étape, les drapeaux d'annulation et d'enregistrement."""
    return {c: repr(e.p.get(c)) for c in ("lignes", "mode", "etape", "annulee", "enregistree", "adresse", "heure")}


async def _commande_commencee(essai_de):
    """À emporter, une margherita, plus aucune question en attente."""
    e = await essai_de("casa-italia")
    await a_emporter(e)
    await premier_article(e)
    await refuser_la_proposition(e)
    assert e.p.get("lignes") and not e.p.get("annulee"), e.p
    return e


def _rien_ne_bouge(r: dict, cases: list[str]) -> None:
    assert r.get("statut") == "REJETEE" and r.get("raison") == RAISON, r
    assert (r.get("faits") or {}).get("cases") == cases and r.get("fiche_appliquee") is False, r


async def test_annuler_et_un_article_rien_ne_bouge(essai_de):
    """A1. Client « Une regina, et annulez tout. » / avant : panier vidé, regina gardée / après : le panier est identique, le fait ``annulation_ou_suite`` dit la case ``ajouter``."""
    e = await _commande_commencee(essai_de)
    avant = _etat(e)
    r = await e.tour("une regina, et annulez tout", annuler_la_commande=True, ajouter=[REGINA])
    _rien_ne_bouge(r, ["ajouter"])
    assert _etat(e) == avant, (avant, _etat(e))


async def test_annuler_et_une_valeur_rien_ne_bouge(essai_de):
    """A2. Client « Annulez tout, finalement en livraison. » ou « annulez, pour dix-neuf heures » / avant : annulée puis la valeur posée / après : étape, mode et panier inchangés."""
    e = await _commande_commencee(essai_de)
    avant = _etat(e)
    r = await e.tour("annulez tout, finalement en livraison", annuler_la_commande=True, mode_de_retrait="livraison")
    _rien_ne_bouge(r, ["mode_de_retrait"])
    assert _etat(e) == avant, (avant, _etat(e))
    r = await e.tour("annulez tout, pour dix-neuf heures", annuler_la_commande=True, heure="dix-neuf heures")
    _rien_ne_bouge(r, ["heure"])
    assert _etat(e) == avant, (avant, _etat(e))


async def test_annuler_seul_annule(essai_de):
    """A3. Client « Annulez tout. » : annulée comme avant, la fiche n'est pas refusée."""
    e = await _commande_commencee(essai_de)
    r = await annuler_en_confirmant(e, "annulez tout", annuler_la_commande=True)
    assert e.p.get("annulee") and not e.p.get("lignes") and r.get("raison") != RAISON, (e.p, r)


async def test_vider_puis_regina_sans_question(essai_de):
    """A4. Client « Annulez tout, une regina à la place. » dit avec ``vider_le_panier`` + ``ajouter`` : le panier vidé, la regina seule, aucune question de refus."""
    e = await _commande_commencee(essai_de)
    r = await annuler_en_confirmant(e, "annulez tout, une regina à la place", vider_le_panier=True, ajouter=[REGINA])
    assert [l["nom"] for l in e.p["lignes"]] == ["Regina Normale"] and r.get("raison") != RAISON, (e.p.get("lignes"), r)
    assert (question_posee(e) or {}).get("type") not in ("annulation_a_confirmer",), question_posee(e)


async def test_cases_exclues_inchangees(essai_de):
    """A5. « Non, et annulez tout » (réponse refuse + annuler) et « Annulez tout, c'est tout » (annuler + c_est_tout) : annulée, comme avant."""
    e = await _commande_commencee(essai_de)
    await annuler_en_confirmant(e, "annulez tout, c'est tout", annuler_la_commande=True, c_est_tout=True)
    assert e.p.get("annulee") and not e.p.get("lignes"), e.p
    e = await essai_de("casa-italia")
    await a_emporter(e)
    await premier_article(e)
    q = question_posee(e)
    assert q.get("type") == "proposition", q
    await annuler_en_confirmant(e, "non, et annulez tout", reponse={"question_id": q["id"], "sens": "refuse"}, annuler_la_commande=True)
    assert e.p.get("annulee") and not e.p.get("lignes"), e.p


def test_mot_annulation_ou_suite_range():
    """A6. Le mot est une raison de la fiche (``REFUS_DE_LA_FICHE``, pas du métier) et il est au glossaire de test, à côté de ``fiche_identique_au_tour_d_avant``."""
    assert RAISON in REFUS_DE_LA_FICHE
    assert RAISON in GL.GLOSSAIRE and GL.GLOSSAIRE[RAISON][0] == frozenset(["raison"]), GL.GLOSSAIRE.get(RAISON)


async def test_annuler_pendant_une_question_de_taille(essai_de):
    """A8. Une taille est demandée (« une regina »). « Annulez tout » seul : annulée, la question est fermée. Avec une regina de plus : rien ne bouge, la question reste posée."""
    e = await essai_de("casa-italia")
    await a_emporter(e)
    await e.tour("une regina", ajouter=[{"article": "regina", "quantite": 1}])
    q = question_posee(e)
    assert q.get("type") == "variante", (q, e.retours[-1])
    avant = _etat(e)
    r = await e.tour("annulez tout, et une margherita", annuler_la_commande=True, ajouter=[{"article": "margherita", "quantite": 1, "variante": "Normale"}])
    _rien_ne_bouge(r, ["ajouter"])
    assert _etat(e) == avant and question_posee(e).get("id") == q["id"], (avant, _etat(e), question_posee(e))
    await annuler_en_confirmant(e, "annulez tout", annuler_la_commande=True)
    assert e.p.get("annulee") and not e.p.get("lignes") and (CONV.question_de(e.p) or {}).get("type") != "variante", (e.p, CONV.question_de(e.p))


async def test_annuler_et_article_sur_commande_envoyee(essai_de):
    """A9. La commande est enregistrée. « Annulez tout, et une regina » (annuler + ajouter) : rien ne bouge, ``enregistree`` est intacte ; rien n'est retenu ni alerté."""
    e = await essai_de("casa-italia")
    await a_emporter(e)
    await premier_article(e)
    await refuser_la_proposition(e)
    await jusqu_a_l_enregistrement(e)
    avant = _etat(e)
    assert e.p.get("enregistree"), e.p
    r = await e.tour("annulez tout, et une regina", annuler_la_commande=True, ajouter=[REGINA])
    _rien_ne_bouge(r, ["ajouter"])
    assert _etat(e) == avant, (avant, _etat(e))
