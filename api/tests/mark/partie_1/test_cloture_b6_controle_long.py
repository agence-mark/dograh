"""[.mark] Clôture de la Partie 1, correctifs du contrôle long (23/11), sous-agent 1 : trois règles tenues à la source, jamais un cas de plus.

* Famille 1, RC2 + RC13 : tout ou rien PAR CASE, jamais par fiche. « Une regina et un bubble tea » : la regina entre (ou reste gardée du mode et de la zone),
  le bubble tea est dit introuvable ; aucun article connu n'est perdu parce qu'un autre est inconnu.
* Famille 2, RC4 + RC8 + DC5 : une fiche qui annule la commande n'y laisse rien entrer (l'article, le mode, « c'est tout » de la même fiche sont refusés avec
  la raison) et l'annulation est dite (par le modèle depuis C6 n° 7, décision d'Evan 25/11 9 h 30).
* Famille 3, RC10 : « c'est tout » avec un article encore en doute dans le registre ne marque pas la relecture comme faite sans la dire : on finit ce qui
  est commencé avant de relire (ordre du registre), la question en doute reste la seule posée.
"""

from __future__ import annotations

from api.tests.mark.partie_1.aides_de_la_commande import annuler_en_confirmant

from api.services.actions_communes import journal_du_dit as J
from api.services.actions_communes import conversation as CONV
from api.services.commande import etape as ETAPE_
from api.services.commande import registre as RQ
from api.services.commande.porte import CLE_TEXTES_DU_CODE
from api.tests.mark.partie_1.aides_de_la_commande import casa_sans_dessert  # décor, L4-7

REGINA = {"article": "regina", "quantite": 1, "variante": "Normale"}
BUBBLE_TEA = {"article": "bubble tea", "quantite": 1}


def _dit_par_le_code(e) -> str:
    # C6 (décision d'Evan 25/11 9 h 30) : ce que le code dit à la voix : ``avant`` et ``suffixe`` (les autres textes, valeurs exigées et fait gardé au journal, ne sont pas dits)
    return " ".join(str(v) for k, v in (e.fiche_de_l_appel.get(CLE_TEXTES_DU_CODE) or {}).items() if k in ("avant", "suffixe") and v)


def _noms(e) -> list[str]:
    return [l["nom"] for l in e.p.get("lignes") or []]


def _l_inconnu_est_un_fait_pour_le_modele(r) -> bool:
    """7b-B (Q1) et R = A : l'introuvable n'est plus dit par le code d'avance, c'est un refus donné au modèle en faits (``refus_de_la_fiche``), et sa phrase est celle du fait bloquant, lue par le repli."""
    refus = (r.get("faits") or {}).get("refus_de_la_fiche") or []
    return [(x["statut_du_module"], x["faits"].get("dit")) for x in refus] == [("INTROUVABLE", "bubble tea")]


async def test_famille_1_l_article_connu_entre_a_cote_d_un_inconnu(essai_de):
    e = await essai_de()
    await e.tour("à emporter", mode_de_retrait="emporter")
    r = await e.tour("une regina et un bubble tea", ajouter=[REGINA, BUBBLE_TEA])
    assert _noms(e) == ["Regina Normale"], e.p.get("lignes")
    assert _l_inconnu_est_un_fait_pour_le_modele(r), r.get("faits")  # l'inconnu est dit introuvable (par le modèle), il ne prend pas la regina avec lui
    # C6 n° 11 (décision d'Evan 25/11 9 h 30) : le prix de la proposition de boisson qui suit est un fait que le modèle dit ; le code ne dit plus l'introuvable
    assert "bubble tea" not in _dit_par_le_code(e), _dit_par_le_code(e)


async def test_famille_1_l_article_connu_est_garde_du_mode_a_cote_d_un_inconnu(essai_de):
    """Avant le mode, les deux sont gardés tels que dits : la regina n'est pas perdue, le bubble tea est dit introuvable quand le mode les prend."""
    e = await essai_de()
    await e.tour("une regina et un bubble tea", ajouter=[REGINA, BUBBLE_TEA])
    assert {d["texte"] for d in e.p.get("dits_en_attente") or []} == {"regina", "bubble tea"}, e.p.get("dits_en_attente")
    r = await e.tour("à emporter", mode_de_retrait="emporter")
    assert _noms(e) == ["Regina Normale"], e.p.get("lignes")
    assert _l_inconnu_est_un_fait_pour_le_modele(r), r.get("faits")
    assert "bubble tea" not in _dit_par_le_code(e), _dit_par_le_code(e)


async def test_famille_2_annuler_dans_la_fiche_vide_puis_l_article_entre(essai_de):
    """Périmé (§ 17 l.407, décision d'Evan du 24/11 12 h 10, ``decisions-du-coordinateur.md:37`` : « annuler = vider, DC5 tombe ») puis réécrit selon T32 (Evan, 29/11 20 h 53, ``decisions-evan-annulation-ambigue-fiche.md``) :
    « Annulez tout, une regina à la place. » n'est plus dit avec ``annuler_la_commande`` (annuler + article ne fait plus rien, voir ``test_decisions_evan_annulation_ambigue.py``) mais avec ``vider_le_panier`` :
    l'ordre des cases (vider, puis ajouter) fait que la regina entre dans le panier vidé, sans question."""
    e = await essai_de()
    await e.tour("à emporter", mode_de_retrait="emporter")
    await e.tour("une margherita normale", ajouter=[{"article": "margherita", "quantite": 1, "variante": "Normale"}])
    if CONV.question_de(e.p):  # la proposition qui suit la margherita est refusée : plus aucune question n'attend
        await e.tour("non", reponse={"question_id": CONV.question_de(e.p)["id"], "sens": "refuse"})
    r = await annuler_en_confirmant(e, "annulez tout, une regina à la place", ajouter=[REGINA], vider_le_panier=True)
    assert _noms(e) == ["Regina Normale"] and not e.p.get("annulee") and not r.get("refus"), (e.p.get("lignes"), r.get("refus"))
    assert _dit_par_le_code(e) == "", _dit_par_le_code(e)  # C6 n° 7 : rien n'est dit par le code


async def test_famille_2_annuler_et_le_reste_de_la_fiche_ne_fait_rien(essai_de):
    """Périmé (§ 17 l.407) puis réécrit selon T32 (Evan, 29/11 20 h 53) : « annulez, finalement en livraison, c'est tout » : le mode dit avec l'annulation la rend ambiguë, le code n'exécute rien
    (ni l'annulation, ni le mode, ni « c'est tout »), le fait ``annulation_ou_suite`` revient au modèle. L'ancien test attendait la commande annulée puis le mode posé (DC5, RC8)."""
    e = await essai_de()
    await e.tour("à emporter", mode_de_retrait="emporter")
    await e.tour("une margherita normale", ajouter=[{"article": "margherita", "quantite": 1, "variante": "Normale"}])
    r = await e.tour("annulez, finalement en livraison, c'est tout", annuler_la_commande=True, mode_de_retrait="livraison", c_est_tout=True)
    assert r.get("raison") == "annulation_ou_suite" and (r.get("faits") or {}).get("cases") == ["mode_de_retrait"], r
    assert [l["nom"] for l in e.p.get("lignes")] == ["Margherita Normale"] and e.p.get("mode") == "emporter" and not e.p.get("annulee") and not e.p.get("relecture"), e.p
    assert _dit_par_le_code(e) == "", _dit_par_le_code(e)  # le code ne dit rien : le modèle demande ce que veut le client


async def test_famille_3_c_est_tout_attend_l_article_en_doute(essai_de):
    """RC10 : l'ambiguïté « Salmone » est ouverte ; « une regina, c'est tout » ne fait pas une relecture que la personne n'entendrait pas."""
    e = await essai_de()
    await e.tour("à emporter", mode_de_retrait="emporter")
    await e.tour("une salmone", ajouter=[{"article": "salmone", "quantite": 1}])
    q = CONV.question_de(e.p)
    assert q["type"] == "ambiguite", q
    r = await e.tour("une regina normale, c'est tout", ajouter=[REGINA], c_est_tout=True)
    assert not e.p.get("relecture"), e.p.get("relecture")  # rien de marqué « relu » sans avoir été dit
    assert CONV.question_de(e.p)["type"] == "ambiguite" and CONV.question_de(e.p)["id"] == q["id"], CONV.question_de(e.p)
    assert _noms(e) == ["Regina Normale"] and "c_est_tout" in [x for c in r.get("refus") or [] for x in c["cases"]], r.get("refus")


async def test_famille_2_annuler_et_un_reglement_ne_fait_rien(essai_de):
    """À la relecture, « annulez, par carte, c'est Léa » : réécrit selon T32 (Evan, 29/11 20 h 53). Le règlement dit avec l'annulation la rend ambiguë : rien n'est annulé, rien n'est pris,
    la relecture reste posée. L'ancien test (RC4) attendait le règlement refusé et l'annulation faite et dite."""
    e = await essai_de(carte=casa_sans_dessert())  # décor, L4-7 (F13 fin, C3) : la fin sans dessert, la relecture suit
    await e.tour("à emporter", mode_de_retrait="emporter")
    await e.tour("une margherita normale", ajouter=[{"article": "margherita", "quantite": 1, "variante": "Normale"}])
    await e.tour("non merci", reponse={"question_id": CONV.question_de(e.p)["id"], "sens": "refuse"})
    await e.tour("c'est tout", c_est_tout=True)
    assert CONV.question_de(e.p)["type"] == "relecture", CONV.question_de(e.p)
    r = await e.tour("annulez, par carte, c'est Léa", annuler_la_commande=True, moyen_de_paiement="carte_bancaire", prenom="Léa")
    assert r.get("raison") == "annulation_ou_suite" and (r.get("faits") or {}).get("cases") == ["moyen_de_paiement", "prenom"], r
    assert not e.p.get("annulee") and e.p.get("lignes") and CONV.question_de(e.p)["type"] == "relecture", (e.p.get("lignes"), CONV.question_de(e.p))  # rien n'est annulé, la relecture reste posée
    assert _dit_par_le_code(e) == "" and not J.fait_accompli(e.p), (_dit_par_le_code(e), J.fait_accompli(e.p))


async def test_annulee_dans_la_fiche_puis_c_est_tout_le_fait_dit_est_l_annulation(essai_de):
    """Client « Annulez tout, c'est tout. » (commande commencée) / avant (8b-2) : le dernier geste de la fiche, « c'est tout », parlait à la place de l'annulation / après : le fait gardé est
    l'annulation, puisque la commande est toujours annulée à la fin de la fiche (§ 17 l.407)."""
    e = await essai_de()
    await e.tour("à emporter", mode_de_retrait="emporter")
    await e.tour("une margherita normale", ajouter=[{"article": "margherita", "quantite": 1, "variante": "Normale"}])
    await annuler_en_confirmant(e, "annulez tout, c'est tout", annuler_la_commande=True, c_est_tout=True)
    assert e.p.get("annulee") and J.fait_accompli(e.p) == {"fait": "annulee_en_cours"}, (e.p.get("etape"), J.fait_accompli(e.p))
    assert e.fiche_de_l_appel.get("call_disposition") == "commande_annulee", e.fiche_de_l_appel.get("call_disposition")  # l'issue d'appel est posée (R3 de l'audit 8b-2)
