"""[.mark] L4-0b, famille de L4-0 (faibles du lot 4, audit de L4-0) : la fiche qui change le panier, redite au tour suivant.

T34 (Pierre, 27/11 10 h 49) : une fiche redite au tour suivant, avec ou sans les autres cases (paiement, prénom, mode, réponse, « c'est tout »), est la même fiche ; la fiche qui
change aussi le panier (vider, annuler, retirer, changer une ligne) se compare sur ce qu'elle fait au panier (coordinateur 04/12 13 h 01 : un remplacement n'est jamais pris pour une
redite). Le code relance le modèle, qui demande ; rien n'entre deux fois.

(1) Client « Remplacez-la par une regina. » … « Enlevez-la, une regina, c'est tout. » / Agent « Une deuxième regina, ou c'était la même ? » : jamais deux reginas.
(2) Une fiche rangée avec ``confirme: False`` (T80), redite sans ``confirme`` : « un de plus ou le même ? », pas « vous êtes sûr ? ».
"""

from __future__ import annotations

from api.tests.mark.partie_1 import combinaisons as C

REGINA = {"article": "regina", "quantite": 1, "variante": "Normale"}


def _raisons(r: dict) -> set[str]:
    return {str(x) for x in [r.get("raison"), *((x or {}).get("raison") for x in r.get("refus") or [])] if x}


async def test_fiche_qui_remplace_redite_avec_c_est_tout_jamais_deux_reginas(faire_monde, monkeypatch):
    monde = await faire_monde("casa-italia")
    with C.horloge.remplacer(monde.base, C.OUVERTURE):
        partie = C.Partie(monde, monkeypatch)
        assert await partie.recette("E7")
        e = partie.e
        n = C._n1(e.p)
        e.dit("remplacez-la par une regina normale")
        await e.fiche(retirer_article=[n], ajouter=[REGINA])
        assert dict(C.lignes_de(e.p)) == {C.REGINA: 1}
        e.dit("enlevez-la, une regina normale, c'est tout")
        r = await e.fiche(retirer_article=[n], ajouter=[REGINA], c_est_tout=True)
    assert dict(C.lignes_de(e.p)) == {C.REGINA: 1}, r
    assert "fiche_identique_au_tour_d_avant" in _raisons(r), r


async def test_fiche_rangee_avec_confirme_false_redite_sans_confirme(faire_monde, monkeypatch):
    monde = await faire_monde("casa-italia")
    with C.horloge.remplacer(monde.base, C.OUVERTURE):
        partie = C.Partie(monde, monkeypatch)
        assert await partie.recette("E1")
        e = partie.e
        e.dit("on recommence, une regina normale")
        await e.fiche(vider_le_panier=True, ajouter=[REGINA], confirme=False)
        assert dict(C.lignes_de(e.p)) == {C.REGINA: 1}
        e.dit("on recommence, une regina normale")
        r = await e.fiche(vider_le_panier=True, ajouter=[REGINA])
    assert dict(C.lignes_de(e.p)) == {C.REGINA: 1}, r
    assert "fiche_identique_au_tour_d_avant" in _raisons(r), r
    assert "confirmation_necessaire" not in _raisons(r), r
