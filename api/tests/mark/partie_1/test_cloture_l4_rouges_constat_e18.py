"""[.mark] Clôture lot 4 : constat du CODE pour la suite ``E18 → G11 · G7+G24`` (et sa sœur ``G8+G24``), sans le juge des combinaisons.

Commande enregistrée (une margherita accordée), quantité changée à deux (« c'est bon ? » attend) ; « remplacez-la par une regina » (la ligne 1 sort, la regina entre en ligne 2) ;
puis « non, enlevez la première » (le modèle vise la ligne 2, la première qu'il voit). Tables : 01-commande § A.3 case 10 (CMD-11) : au « non », la version accordée revient ;
la ligne 2 n'existe plus dans cette version : la case qui la vise est refusée (INTROUVABLE), dite au modèle comme un refus (P8 : rien de faux dit comme fait), la base garde la version
accordée. Le juge (``combinaisons._panier_revenu``) ne sait pas calculer cet effet : question R-G rendue au coordinateur ; ce test prouve seulement que le code suit les tables.
"""

from __future__ import annotations

from collections import Counter

import pytest

from api.tests.mark.partie_1 import combinaisons as C


@pytest.mark.parametrize("geste", ["G7", "G8"])
async def test_non_puis_ligne_disparue_la_version_accordee_reste_et_le_refus_est_dit(faire_monde, monkeypatch, geste):
    monde = await faire_monde("casa-italia")
    with C.horloge.remplacer(monde.base, C.OUVERTURE):
        partie = C.Partie(monde, monkeypatch)
        assert await partie.recette("E18")
        assert partie.version_accordee == Counter({C.MARGHERITA: 1})
        o = await partie.geste("G11")
        assert C.lignes_de(o.apres) == Counter({C.REGINA: 1}) and o.apres["lignes"][0]["n"] == 2, o.apres.get("lignes")
        o = await partie.fusion((geste, "G24"))
    r = o.retour or {}
    visee = (o.fiche.get("retirer_article") or [None])[0] if geste == "G7" else o.fiche["changer_quantite"][0]["ligne"]
    assert visee == 2, o.fiche
    assert C.lignes_de(o.apres) == Counter({C.MARGHERITA: 1}), o.apres.get("lignes")                     # case 10 : la version accordée revient
    assert o.base_accordee and C._lignes_de_la_base(o.base) == C._lignes_de_la_base(o.base_accordee), (o.base, o.base_accordee)   # et la base la garde
    assert any(x.get("operation") == "reponse" and (x.get("faits") or {}).get("version_d_avant_reste") for x in r.get("resultats") or []), r
    refus = (r.get("faits") or {}).get("refus_de_la_fiche") or []
    assert r["statut"] == "PARTIEL" and any(x.get("statut_du_module") == "INTROUVABLE" and (x.get("faits") or {}).get("ligne") == 2 for x in refus), r   # P8 : la ligne 2 est dite introuvable
    assert getattr(o.decision, "motif", None) == "refus", o.decision                                     # la parole dit le refus, jamais « c'est retiré » ni « c'est changé »
