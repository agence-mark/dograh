"""[.mark] Tranche des correctifs B (01/12), la porte de la commande : Pierre 4, Pierre 1, T80.

Pierre 4 : « Une margherita. » puis « Une autre margherita, c'est tout. » : « c'est tout » n'est pas une information neuve sur l'article redit (T36 ne vaut que pour le paiement,
le prénom, le numéro, l'adresse, l'heure). La fiche reste la fiche identique : rien n'est appliqué, le modèle demande « un de plus ou le même ? »."""

from __future__ import annotations

from collections import Counter

from api.tests.mark.partie_1.aides_de_la_commande import a_emporter

MARGHERITA = {"article": "margherita", "quantite": 1, "variante": "Normale"}
RAISON = "fiche_identique_au_tour_d_avant"


def _margheritas(e) -> int:
    c: Counter = Counter()
    for ligne in e.p["lignes"]:
        c[ligne["nom"].casefold()] += ligne["quantite"]
    return sum(q for nom, q in c.items() if "margherita" in nom)


def _raisons(r: dict) -> set[str]:
    return {str(x) for x in [r.get("raison"), *((x or {}).get("raison") for x in r.get("refus") or [])] if x}


# --------------------------------------------------------------------------- Pierre 4


async def test_pierre4_une_autre_margherita_c_est_tout_pose_la_question(essai_de):
    """« Une margherita. » / « Une autre margherita, c'est tout. » : la question de la quantité est posée, une seule margherita au panier, « c'est tout » rendu au modèle (non pris)."""
    e = await essai_de("casa-italia")
    await a_emporter(e)
    await e.tour("une margherita normale", ajouter=[MARGHERITA])
    assert _margheritas(e) == 1
    r = await e.tour("une autre margherita, c'est tout", ajouter=[MARGHERITA], c_est_tout=True)
    assert RAISON in _raisons(r) and _margheritas(e) == 1, r
    assert "c_est_tout" in (r["faits"].get("cases_non_prises") or []), r
    assert "article_deja_note" not in r["faits"], r
