"""[.mark] Lot 8b-2 (commit dd64d0e8, RC4) : le refus d'une AUTRE case de la fiche n'écarte pas l'annulation voulue ; réécrit selon T32 (Evan, 29/11 20 h 53,
``decisions-evan-annulation-ambigue-fiche.md``).

Client (commande commencée, une margherita, pas encore relue) « Annulez tout, et livrez-moi par drone. » / le mode « drone » n'est pas à la carte (valeur hors liste)
/ avant T32 : le panier était vidé, l'annulation était le fait gardé / après T32 : un mode dit avec l'annulation la rend ambiguë (avant même de juger la valeur), le code n'exécute rien,
rend le fait ``annulation_ou_suite`` et le modèle demande ce que veut le client.

La garde RC4 elle-même (``_garder_l_annulation_voulue``) est retirée : après T32 aucune case de la fiche d'annulation n'est refusée pour elle-même (audit T32 n° 2, Evan 30/11)."""

from __future__ import annotations

from api.tests.mark.partie_1 import combinaisons as C


async def test_un_mode_dit_avec_l_annulation_ne_fait_rien(faire_monde, monkeypatch):
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    await partie._executer("recette", "à emporter", {"mode_de_retrait": "emporter"}, C._inchange)
    await partie._executer("recette", "une margherita normale", {"ajouter": [{"article": "margherita", "quantite": 1, "variante": "Normale"}]}, C._plus(C.MARGHERITA))
    o = await partie._executer("G13", "annulez tout, et livrez-moi par drone", {"annuler_la_commande": True, "mode_de_retrait": "drone"}, C._inchange)
    assert o.retour.get("raison") == "annulation_ou_suite" and o.retour.get("cases_refusees") == ["mode_de_retrait"], o.retour
    assert not o.retour.get("cases_executees"), o.retour.get("cases_executees")
    assert not o.apres.get("annulee") and o.apres.get("lignes") == o.avant.get("lignes"), (o.apres.get("annulee"), o.apres.get("lignes"))
    assert not (o.textes or {}).get("fait_accompli"), o.textes
