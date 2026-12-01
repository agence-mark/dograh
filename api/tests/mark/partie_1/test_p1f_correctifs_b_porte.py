"""[.mark] Tranche des correctifs B (01/12), la porte de la commande : Pierre 4, Pierre 1, T80.

Pierre 1 : deux commandes du même téléphone : la question « quelle commande » est posée, et « la T1 » est reçue par la case de recherche.
Pierre 4 : « Une margherita. » puis « Une autre margherita, c'est tout. » : « c'est tout » n'est pas une information neuve sur l'article redit (T36 ne vaut que pour le paiement,
le prénom, le numéro, l'adresse, l'heure). La fiche reste la fiche identique : rien n'est appliqué, le modèle demande « un de plus ou le même ? »."""

from __future__ import annotations

from collections import Counter

from api.services.actions_communes import conversation as CONV
from api.services.commande import contrat as K
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.aides_de_la_commande import a_emporter
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import premiere_commande, second_appel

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


# --------------------------------------------------------------------------- Pierre 1


async def _deux_commandes_du_meme_telephone(essai_de):
    """Deux commandes enregistrées et envoyées par deux appels du même téléphone (margherita, puis regina) : rend le premier essai, les deux numéros courts."""
    e1, _, court1 = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await a_emporter(e2)
    await AC.premier_article(e2, "regina")
    await AC.refuser_la_proposition(e2)
    await AC.jusqu_a_l_enregistrement(e2)
    court2 = str(e2.p["enregistree"]["numero_court"])
    await e2.finir_l_appel()
    assert court1 != court2
    return e1, court1, court2


async def test_pierre1_deux_commandes_la_question_quelle_commande_est_posee(essai_de):
    """Client « Ma commande de tout à l'heure. » (deux commandes) : la question est posée, ses candidats sont les deux numéros, la case de recherche reste offerte (la réponse y passe)."""
    e1, court1, court2 = await _deux_commandes_du_meme_telephone(essai_de)
    e3 = await second_appel(e1)
    r = await e3.tour("ma commande de tout à l'heure", **{K.CASE_RETROUVER: {}})
    q = CONV.question_de(e3.p) or {}
    assert q.get("type") == "quelle_commande" and (r.get("question") or {}).get("type") == "quelle_commande", r
    assert sorted(q.get("choix") or []) == sorted([court1, court2]), q
    assert K.CASE_RETROUVER in K.cases_visibles(e3.fiche_de_l_appel), q
    assert "reponse" not in K.cases_visibles(e3.fiche_de_l_appel), q


async def test_pierre1_la_reponse_par_le_numero_est_recue(essai_de):
    """« La T1. » : la case de recherche reçoit le numéro, la commande est retrouvée, la question tombe."""
    e1, court1, court2 = await _deux_commandes_du_meme_telephone(essai_de)
    e3 = await second_appel(e1)
    await e3.tour("ma commande de tout à l'heure", **{K.CASE_RETROUVER: {}})
    r = await e3.tour(f"la {court1}", **{K.CASE_RETROUVER: {"numero_de_commande": court1}})
    assert r.get("raison") != "case_sans_objet" and CONV.question_de(e3.p) is None, r
    assert (e3.fiche_de_l_appel.get(K.CLE_COMMANDE_VISEE) or {}).get("numero_court") == court1, e3.fiche_de_l_appel


async def test_pierre1_la_reponse_par_le_contenu_est_recue(essai_de):
    """« La regina. » : le contenu départage les deux commandes."""
    e1, court1, court2 = await _deux_commandes_du_meme_telephone(essai_de)
    e3 = await second_appel(e1)
    await e3.tour("ma commande de tout à l'heure", **{K.CASE_RETROUVER: {}})
    await e3.tour("celle avec une regina", **{K.CASE_RETROUVER: {"articles": ["une regina"]}})
    assert CONV.question_de(e3.p) is None and (e3.fiche_de_l_appel.get(K.CLE_COMMANDE_VISEE) or {}).get("numero_court") == court2, e3.fiche_de_l_appel


# --------------------------------------------------------------------------- T78


def test_t78_allergie_aucune_n_est_pas_une_note():
    """« Allergie : aucune » n'est jamais écrite en note (une seule règle, celle de ``note.py``) ; une vraie allergie l'est toujours."""
    from api.services.commande.briques.consigne_d_allergie import brique_inf6_repeter_et_noter as r

    for dit in ("aucune", "Aucune", "  aucune ", "AUCUNE"):
        assert r("Prévenez la cuisine", dit)["note"] is None, dit
    assert r(None, "noix") == {"consigne": None, "note": "Allergie : noix"}


# --------------------------------------------------------------------------- T66a


def _fiche_avec(enregistree: dict) -> dict:
    from api.services.commande import panier as P

    p = P.nouveau()
    p["enregistree"] = enregistree
    return {P.CLE: p}


def test_t66a_commande_reprise_n_est_pas_dite_de_cet_appel():
    """Client « Ajoutez une boisson à ma commande de tout à l'heure » : la commande reprise d'un autre appel n'est pas « de cet appel » (le modèle pourrait annoncer une commande neuve)."""
    from api.services.commande import etat_pour_le_modele as EM

    reprise = {"numero": "n-1", "numero_court": "T1", "remplace": "n-1", "ou_en_est": "en_caisse", "total": 1090}
    for dit in (EM.ligne_de_l_appel(_fiche_avec(reprise)), EM.texte(_fiche_avec(reprise)) or ""):
        assert "de cet appel enregistrée" not in dit and "de cet appel : enregistrée" not in dit, dit
        assert "d'un appel précédent" in dit and "T1" in dit and "en_caisse" in dit, dit


def test_t66a_commande_ecrite_par_cet_appel_reste_dite_de_cet_appel():
    """Une commande ordinaire garde ses phrases d'avant."""
    from api.services.commande import etat_pour_le_modele as EM

    ordinaire = {"numero": "n-2", "numero_court": "T2", "ou_en_est": "en_caisse", "total": 1090}
    assert EM.ligne_de_l_appel(_fiche_avec(ordinaire)) == "- Commande de cet appel : enregistrée (numéro T2)."
    assert "Commande de cet appel enregistrée (numéro T2)" in (EM.texte(_fiche_avec(ordinaire)) or "")


# --------------------------------------------------------------------------- T58c


def test_t58c_la_consigne_d_une_case_ecartee_dit_le_reste_fait_une_seule_fois():
    """Refus partiel d'une case écartée (« pas ouvert maintenant ») : la consigne ne colle pas deux fois « le reste de la fiche est fait »."""
    from api.services.actions_communes import barrieres as B

    ecartee = B.refus("case_sans_objet", ["rendu_sur"], a_faire="pas ouvert maintenant, rien n'en est pris ; le reste de la fiche est fait")
    texte = B.a_faire_du_refus_partiel(ecartee, ["ajouter"])
    assert texte.count("le reste de la fiche est") == 1 and "ajouter" in texte and "rendu_sur refusé" in texte, texte
    ordinaire = B.refus("valeur_pas_dans_ses_mots", ["prenom"], reste="le prénom se prend seulement s'il est dit")
    assert B.a_faire_du_refus_partiel(ordinaire, ["ajouter"]) == "prenom refusé : le prénom se prend seulement s'il est dit ; le reste de la fiche est déjà fait (ajouter)"
