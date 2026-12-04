"""[.mark] L4-0b, reprise (audit 1, coordinateur 04/12 14 h 15 ; T36, Evan 29/11 20 h 55, et son sens inverse, Pierre 27/11 11 h 22 ; P12) : la fiche qui change le panier,
redite au tour suivant avec une information neuve (paiement, prénom…), se traite comme une fiche d'articles seuls : l'information neuve est prise, le changement n'est pas refait,
le fait ``article_deja_note`` le dit au modèle, aucune question.

Client « Remplacez la margherita par une regina. » … « Par carte, c'est Léa. » (le modèle recopie le remplacement) / Agent « Merci Léa. … » (une seule regina, aucune question).
"""

from __future__ import annotations

from api.tests.mark.partie_1 import combinaisons as C

REGINA = {"article": "regina", "quantite": 1, "variante": "Normale"}


def _raisons(r: dict) -> set[str]:
    return {str(x) for x in [r.get("raison"), *((x or {}).get("raison") for x in r.get("refus") or [])] if x}


async def test_remplacement_redit_avec_paiement_et_prenom_l_information_est_prise(faire_monde, monkeypatch):
    monde = await faire_monde("casa-italia")
    with C.horloge.remplacer(monde.base, C.OUVERTURE):
        partie = C.Partie(monde, monkeypatch)
        assert await partie.recette("E7")
        e = partie.e
        n = C._n1(e.p)
        e.dit("remplacez la margherita par une regina normale")
        await e.fiche(retirer_article=[n], ajouter=[REGINA])
        assert dict(C.lignes_de(e.p)) == {C.REGINA: 1}
        e.dit("par carte, c'est Léa")
        r = await e.fiche(retirer_article=[n], ajouter=[REGINA], moyen_de_paiement="carte_bancaire", prenom="Léa")
    assert dict(C.lignes_de(e.p)) == {C.REGINA: 1}, r
    assert "fiche_identique_au_tour_d_avant" not in _raisons(r), r
    assert "article_deja_note" in (r.get("faits") or {}), r
