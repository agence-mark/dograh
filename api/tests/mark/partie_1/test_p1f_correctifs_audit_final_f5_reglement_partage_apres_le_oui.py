"""[.mark] Audit final, défaut F5 (02/12) : la part et le moyen du reste, dits après le « oui », changent la commande comme le moyen et le billet (D1-12) au lieu d'être « déjà enregistrée » ;
le même partage redit ne réécrit rien ; un partage impossible (part au-dessus du total) est refusé sous un nom, la commande d'avant est gardée."""

from __future__ import annotations

from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.test_p1f_correctifs_d1_12_fin_modifiable_apres_le_oui import _la_commande, _operations


async def test_changer_le_reglement_partage_apres_le_oui_reecrit_la_commande(essai_de):
    e, _ = await AC.jusqu_a_la_confirmation(essai_de, moyen="carte_bancaire")
    r = await e.tour("finalement cinq euros en espèces et le reste en carte", moyen_de_paiement="especes", part=5, moyen_reste="carte_bancaire")
    assert "changer_la_commande_enregistree" in _operations(r), r
    moyens = [(m["moyen"], m["montant"]) for m in (await _la_commande(e))["paiement"]["moyens"]]
    assert len(moyens) == 2 and ("especes", 500) in moyens, moyens


async def test_temoin_le_meme_partage_redit_ne_reecrit_rien(essai_de):
    e, _ = await AC.jusqu_a_la_confirmation(essai_de, moyen="carte_bancaire")
    await e.tour("cinq euros en espèces et le reste en carte", moyen_de_paiement="especes", part=5, moyen_reste="carte_bancaire")
    r = await e.tour("oui, cinq euros en espèces et le reste en carte", moyen_de_paiement="especes", part=5, moyen_reste="carte_bancaire")
    assert "changer_la_commande_enregistree" not in _operations(r), r


async def test_une_part_impossible_est_refusee_la_commande_d_avant_est_gardee(essai_de):
    e, _ = await AC.jusqu_a_la_confirmation(essai_de, moyen="carte_bancaire")
    avant = (await _la_commande(e))["paiement"]
    r = await e.tour("finalement zéro euro en espèces et le reste en carte", moyen_de_paiement="especes", part=0, moyen_reste="carte_bancaire")
    assert r.get("raison") != "deja_fait", r  # le geste est joué ou refusé sous son nom, jamais « déjà enregistrée »
    assert (await _la_commande(e))["paiement"] == avant
