"""[.mark] L4-0, faibles du lot 4 (audit de L4-0, ``porte.py`` ``_fiche_redite``) : la redite d'une fiche rangée avec ``confirme: False``, jouée en forme directe (la fiche telle
que le modèle l'envoie), quelle que soit la forme de la redite : ``confirme`` faux, absent, ou vrai.

Client « On recommence tout, une regina. » (fiche rangée avec ``confirme: False``) puis la même redite / Agent « Une deuxième regina, ou c'était la même ? » : jamais deux
reginas, jamais « vous êtes sûr ? » (T34, T80, L4-0b).
"""

from __future__ import annotations

import pytest

from api.tests.mark.partie_1 import combinaisons as C

REGINA = {"article": "regina", "quantite": 1, "variante": "Normale"}
FORMES = ({"confirme": False}, {}, {"confirme": True})


def _raisons(r: dict) -> set[str]:
    return {str(x) for x in [r.get("raison"), *((x or {}).get("raison") for x in r.get("refus") or [])] if x}


@pytest.mark.parametrize("redite", FORMES, ids=("confirme_faux", "sans_confirme", "confirme_vrai"))
async def test_fiche_rangee_avec_confirme_faux_redite_sous_toutes_les_formes(faire_monde, monkeypatch, redite):
    monde = await faire_monde("casa-italia")
    with C.horloge.remplacer(monde.base, C.OUVERTURE):
        partie = C.Partie(monde, monkeypatch)
        assert await partie.recette("E1")
        e = partie.e
        e.dit("on recommence tout, une regina normale")
        await e.fiche(vider_le_panier=True, ajouter=[REGINA], confirme=False)
        assert dict(C.lignes_de(e.p)) == {C.REGINA: 1}
        e.dit("on recommence tout, une regina normale")
        r = await e.fiche(vider_le_panier=True, ajouter=[REGINA], **redite)
    assert dict(C.lignes_de(e.p)) == {C.REGINA: 1}, r
    assert "fiche_identique_au_tour_d_avant" in _raisons(r), r
    assert "confirmation_necessaire" not in _raisons(r), r
