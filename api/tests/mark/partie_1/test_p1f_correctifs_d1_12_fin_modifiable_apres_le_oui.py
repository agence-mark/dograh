"""[.mark] Correctifs D1 (02/12), point 12 de l'audit complet de Pierre : le billet, le moyen et le numéro dits après le « oui » se traitent comme le prénom (T18) : ils changent la commande, ils ne sont pas « déjà fait ».

Ex. Client « Oui c'est bon, en espèces avec un billet de 20 » (commande enregistrée), puis « en fait j'ai un billet de 50 ».
Avant : refusé « déjà enregistrée », la base garde 20 € ; après : la base a 50 €, le rendu de monnaie est juste. Le même billet redit ne change rien (T12).
"""

from __future__ import annotations

import pytest

from api.db.bases_clients.restauration_commande import commande_complete
from api.tests.mark.partie_1 import aides_de_la_commande as AC


async def _la_commande(e) -> dict:
    c = e.monde.c
    return await commande_complete(c, e.monde.a, str(e.p["enregistree"]["numero"]))


def _operations(retour: dict) -> list:
    return [x.get("operation") for x in (retour or {}).get("resultats") or []]


async def test_un_billet_dit_apres_le_oui_remplace_le_premier(essai_de):
    e, _ = await AC.jusqu_a_la_confirmation(essai_de, moyen="especes", rendu_sur=20)
    assert (await _la_commande(e))["paiement"]["rendu_sur"] == 2000
    r = await e.tour("en fait j'ai un billet de cinquante", rendu_sur=50)
    assert "changer_la_commande_enregistree" in _operations(r), r
    paiement = (await _la_commande(e))["paiement"]
    assert paiement["rendu_sur"] == 5000, paiement


async def test_un_moyen_dit_apres_le_oui_remplace_le_premier(essai_de):
    e, _ = await AC.jusqu_a_la_confirmation(essai_de, moyen="carte_bancaire")
    r = await e.tour("finalement je paie en espèces", moyen_de_paiement="especes")
    assert "changer_la_commande_enregistree" in _operations(r), r
    assert [m["moyen"] for m in (await _la_commande(e))["paiement"]["moyens"]] == ["especes"]


async def test_un_numero_dit_apres_le_oui_remplace_le_premier(essai_de):
    e, _ = await AC.jusqu_a_la_confirmation(essai_de)
    avant = (await _la_commande(e))["client"]["telephone"]
    r = await e.tour("rappelez-moi plutôt au zéro six quatre cinq six sept huit neuf zéro un", telephone="0645678901")
    assert "changer_la_commande_enregistree" in _operations(r), r
    apres = (await _la_commande(e))["client"]["telephone"]
    assert apres != avant and apres.endswith("645678901"), (avant, apres)


@pytest.mark.parametrize("case,valeur", [("rendu_sur", 20), ("moyen_de_paiement", "especes")])
async def test_temoin_la_meme_valeur_redite_ne_reecrit_rien(essai_de, case, valeur):
    e, _ = await AC.jusqu_a_la_confirmation(essai_de, moyen="especes", rendu_sur=20)
    r = await e.tour("oui, en espèces, un billet de vingt", **{case: valeur})
    assert "changer_la_commande_enregistree" not in _operations(r), r
