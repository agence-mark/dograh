"""[.mark] Plan final Partie 1, lot 8b-3 (défaut créé par 8b-2, audit 8b-2 « À vérifier ») : « Annulez, et mettez-moi une salmone. » (deux « Salmone » à la carte)
annule puis ajoute un article ambigu : la question « laquelle ? » naît ; le panier n'est pas vide (une question est ouverte sur un article), la commande continue : le client
entend la question, jamais l'annulation seule, et l'issue ``commande_annulee`` n'est pas posée (plan § 17 l.407 : annuler = vider, on recommande dans le même appel).
Réécrit selon T32 (Evan, 29/11 20 h 53, ``decisions-evan-annulation-ambigue-fiche.md``) : annuler + un article dans la même fiche ne fait plus rien (annulation_ou_suite) ; la salmone ambiguë
se dit avec ``vider_le_panier`` (« annulez tout, une salmone à la place »), qui vide puis ajoute : la question « laquelle ? » naît dans le panier vidé."""

from __future__ import annotations

from api.services.actions_communes import issues as ISSUES
from api.tests.mark.partie_1 import combinaisons as C

SALMONE_DITE = {"ajouter": [{"article": "salmone", "quantite": 1}]}


async def test_videz_et_une_salmone_la_question_laquelle_est_posee_et_la_commande_continue(faire_monde, monkeypatch):
    """Client (commande commencée) « Annulez tout, une salmone à la place. » (dit avec ``vider_le_panier``) / avant : le panier compte vide, « laquelle ? » peut ne pas être posée
    / après : modèle « Une Salmone … ou … ? » ; la commande continue, pas d'issue ``commande_annulee``."""
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    await partie._executer("recette", "à emporter", {"mode_de_retrait": "emporter"}, C._inchange)
    await partie._executer("recette", "une margherita normale", {"ajouter": [{"article": "margherita", "quantite": 1, "variante": "Normale"}]}, C._plus(C.MARGHERITA))
    o = await partie._executer("G12", "annulez tout, une salmone à la place", {"vider_le_panier": True, **SALMONE_DITE}, C._inchange)
    assert C.question(o.apres).get("type") == "ambiguite", (C.question(o.apres), o.retour)
    assert (o.fiche or {}).get(ISSUES.CLE_DE_L_ISSUE) != "commande_annulee", ((o.fiche or {}).get(ISSUES.CLE_DE_L_ISSUE), o.textes)
    assert ((o.textes or {}).get("fait_accompli") or {}).get("fait") not in ("annulee", "annulee_en_cours"), o.textes  # le code ne répond pas pour l'annulation avant la question née
    assert not o.apres.get("lignes"), o.apres.get("lignes")  # la margherita est bien retirée : vider le panier


async def test_annulez_et_une_salmone_ne_fait_rien(faire_monde, monkeypatch):
    """T32 : le même client, dit avec ``annuler_la_commande`` : rien ne bouge (la margherita reste), aucune question « laquelle ? », le fait ``annulation_ou_suite`` revient au modèle."""
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    await partie._executer("recette", "à emporter", {"mode_de_retrait": "emporter"}, C._inchange)
    await partie._executer("recette", "une margherita normale", {"ajouter": [{"article": "margherita", "quantite": 1, "variante": "Normale"}]}, C._plus(C.MARGHERITA))
    o = await partie._executer("G13", "annulez, et une salmone", {"annuler_la_commande": True, **SALMONE_DITE}, C._inchange)
    assert o.retour.get("raison") == "annulation_ou_suite" and C.question(o.apres).get("type") != "ambiguite", (o.retour, C.question(o.apres))
    assert dict(C.lignes_de(o.apres)) == {C.MARGHERITA: 1} and not o.apres.get("annulee"), o.apres.get("lignes")
