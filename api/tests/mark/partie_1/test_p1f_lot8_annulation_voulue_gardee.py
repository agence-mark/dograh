"""[.mark] Lot 8b-2 (commit dd64d0e8, RC4) : le refus d'une AUTRE case de la fiche n'écarte pas l'annulation voulue ; réécrit selon T32 (Evan, 29/11 20 h 53,
``decisions-evan-annulation-ambigue-fiche.md``).

Client (commande commencée, une margherita, pas encore relue) « Annulez tout, et livrez-moi par drone. » / le mode « drone » n'est pas à la carte (valeur hors liste)
/ avant T32 : le panier était vidé, l'annulation était le fait gardé / après T32 : un mode dit avec l'annulation la rend ambiguë (avant même de juger la valeur), le code n'exécute rien,
rend le fait ``annulation_ou_suite`` et le modèle demande ce que veut le client."""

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


def _la_fiche_qui_annule(partie, ecartees):
    from types import SimpleNamespace

    return SimpleNamespace(fiche={"annuler_la_commande": True}, p=partie.p, ecartees=set(ecartees))


async def test_la_garde_de_l_annulation_voulue_la_retire_des_cases_ecartees_rc4(faire_monde, monkeypatch):
    """RC4 après T32 : la fiche qui annule ne porte plus d'autre case refusable que « c'est tout » ou le vidage (``_annulation_ou_suite`` refuse le reste avant, et un règlement
    avant la relecture est « sans objet ») ; aucune parole ne la déclenche plus de bout en bout, donc la fonction se prouve seule : le refus d'une autre case (le filet des cases liées écarte
    tout, ``DEPEND_DE_TOUT``) n'écarte pas l'annulation voulue ; refusée pour elle-même, ou avec toute la fiche (``*``), elle reste écartée."""
    from api.services.actions_communes.cases_liees import cases_ecartees
    from api.services.commande import porte as PORTE

    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    await partie._executer("recette", "à emporter", {"mode_de_retrait": "emporter"}, C._inchange)
    await partie._executer("recette", "une margherita normale", {"ajouter": [{"article": "margherita", "quantite": 1, "variante": "Normale"}]}, C._plus(C.MARGHERITA))
    f = _la_fiche_qui_annule(partie, cases_ecartees(["c_est_tout"]))
    assert "annuler_la_commande" in f.ecartees  # le filet l'écarte avec le refus d'une autre case
    PORTE._garder_l_annulation_voulue(f, {"c_est_tout"})
    assert "annuler_la_commande" not in f.ecartees and "c_est_tout" in f.ecartees, f.ecartees
    f = _la_fiche_qui_annule(partie, cases_ecartees(["annuler_la_commande"]))
    PORTE._garder_l_annulation_voulue(f, {"annuler_la_commande"})
    assert "annuler_la_commande" in f.ecartees, f.ecartees
    f = _la_fiche_qui_annule(partie, cases_ecartees(["*"]))
    PORTE._garder_l_annulation_voulue(f, set())
    assert f.ecartees == {"*"}, f.ecartees
