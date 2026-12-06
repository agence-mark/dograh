"""[.mark] Chantier final de la Partie 1, vente en plus (décision d'Evan, 30/11 00 h 55) : le prix de l'article proposé en plus n'est dit que si la personne le demande.

Avant : Client « Une regina. » / Agent « Avec ça, un Coca à deux euros ? » (le prix exigé de la phrase du modèle, relancée sans lui).
Après : Client « Une regina. » / Agent « Une boisson avec ça ? » (dit tel quel) / Client « C'est combien le Coca ? » / Agent « Deux euros. »
Le prix reste un fait donné au modèle (``faits.proposition_a_poser``, l'état de la question) ; la barrière n'exige plus de le dire, elle exige toujours que la phrase pose la question.
Sur la vraie source et la vraie porte, sans modèle.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

from api.services.actions_communes import conversation as CONV
from api.services.actions_communes import du as DU
from api.services.actions_communes import parole as PAROLE
from api.services.commande import porte as PORTE
from api.services.commande.etat_pour_le_modele import texte as etat_du_modele
from api.services.mots_dits import montant_en_lettres
from api.services.workflow import parole_de_la_fiche as PF

from .aides_de_la_commande import a_emporter, dire_du_modele, jusqu_a_l_enregistrement_de_la_proposition, premier_article

# La consigne de relance sans question ni valeur à redire, et la consigne de DC4 : textes au commit de départ (test E6 et E7)
BASE_DE_LA_QUESTION_DUE = ("- Ta réponse précédente n'a pas été dite : elle ne posait pas la question en attente. Redis-la en posant cette question à la fin (ta phrase finit par « ? »), "
                           "avec ces valeurs, telles que les faits les donnent")


async def _proposition(essai_de):
    e = await essai_de()
    await a_emporter(e)
    r = await premier_article(e)
    q = CONV.question_de(e.p) or {}
    assert q.get("type") == "proposition" and not q.get("offerte"), (q, r)
    return e, r, q


def _textes(e) -> dict:
    return dict(e.fiche_de_l_appel.get(PORTE.CLE_TEXTES_DU_CODE) or {})


def _prix_dit(r) -> str:
    return montant_en_lettres(r["faits"]["proposition_a_poser"]["prix"])


def _retenue(e, phrase: str):
    return PF.VerificateurDeLaFiche(SimpleNamespace(_gathered_context=e.fiche_de_l_appel)).controler(phrase)


async def test_e1_la_proposition_sans_prix_est_dite(essai_de):
    e, r, q = await _proposition(essai_de)
    phrase = f"Avec ça, {q['article_propose']} ?"
    d = PF.decider_apres_la_fiche(e.fiche_de_l_appel, r, {"a_dire": phrase})
    assert (d.mode, d.a_dire) == (PAROLE.A_DIRE_SEUL, phrase), d  # dite au premier passage, sans relance, rien ajouté par le code


async def test_e2_le_prix_n_est_plus_exige(essai_de):
    e, r, _ = await _proposition(essai_de)
    textes = _textes(e)
    assert textes.get("chiffres_exiges") == {} and not textes.get("suffixe"), textes  # la clé reste : elle garde la vérification de la question (E6)


async def test_e3_le_prix_reste_un_fait(essai_de):
    e, r, q = await _proposition(essai_de)
    assert r["faits"]["proposition_a_poser"] == {"article": q["article_propose"], "prix": q["prix"]} and isinstance(q["prix"], int) and q["prix"] > 0, r["faits"]
    assert f"son prix : {_prix_dit(r)}" in (etat_du_modele(e.fiche_de_l_appel) or "")  # toujours en lettres, donné au modèle pour répondre


async def test_e4_la_consigne_et_l_etat_disent_sur_demande(essai_de):
    e, r, q = await _proposition(essai_de)
    consigne = r.get("a_faire") or ""
    assert "seulement si elle le demande" in consigne and "en disant son prix" not in consigne, consigne
    etat = etat_du_modele(e.fiche_de_l_appel) or ""
    assert "seulement si elle le demande" in etat and "que tu dis" not in etat, etat


async def test_e5_bon_prix_passe_autre_prix_retenu(essai_de):
    e, r, q = await _proposition(essai_de)
    bonne = f"Avec ça, {q['article_propose']} à {_prix_dit(r)} ?"
    assert dire_du_modele(e, r, bonne) == bonne  # le prix juste, un fait du retour, passe la barrière des chiffres
    fausse = f"Avec ça, {q['article_propose']} à {montant_en_lettres(r['faits']['proposition_a_poser']['prix'] + 700)} ?"
    assert dire_du_modele(e, r, fausse) != fausse  # un autre prix est retenu


async def test_e6_sans_question_relancee_sans_valeurs(essai_de):
    e, r, q = await _proposition(essai_de)
    affirme = f"Avec ça, je vous mets {q['article_propose']}."
    assert PF.decider_apres_la_fiche(e.fiche_de_l_appel, r, {"a_dire": affirme}).mode == PAROLE.SECOND_PASSAGE
    retenue = _retenue(e, affirme)
    assert retenue is not None and retenue.raison == PAROLE.CHIFFRES_EXIGES and retenue.consigne, retenue
    assert "?" in retenue.consigne and "valeurs" not in retenue.consigne and "{}" not in retenue.consigne, retenue.consigne


async def _annulation(essai_de):
    e = await essai_de("casa-italia")
    await jusqu_a_l_enregistrement_de_la_proposition(e)
    r = await e.tour("annulez ma commande", annuler_une_commande_enregistree=True)
    montant = montant_en_lettres(e.p["enregistree"]["total"])
    assert _textes(e).get("chiffres_exiges") == {"montant": montant}, _textes(e)
    return e, r, montant


async def test_e7_dc4_inchange_montant_manquant(essai_de):
    e, r, montant = await _annulation(essai_de)
    sans_montant = "D'accord, j'annule votre commande, c'est bien ça ?"
    assert PF.decider_apres_la_fiche(e.fiche_de_l_appel, r, {"a_dire": sans_montant}).mode == PAROLE.SECOND_PASSAGE
    retenue = _retenue(e, sans_montant)
    assert retenue is not None and retenue.raison == PAROLE.CHIFFRES_EXIGES, retenue
    assert retenue.consigne.endswith(" : " + json.dumps({"montant": montant}, ensure_ascii=False)) and "avec ces valeurs" in retenue.consigne, retenue.consigne


async def test_e7_dc4_inchange_sans_question(essai_de):
    e, r, montant = await _annulation(essai_de)
    affirme = f"C'est entendu, j'annule votre commande de {montant}."
    assert PF.decider_apres_la_fiche(e.fiche_de_l_appel, r, {"a_dire": affirme}).mode == PAROLE.SECOND_PASSAGE
    retenue = _retenue(e, affirme)
    assert retenue is not None and retenue.consigne == BASE_DE_LA_QUESTION_DUE + " : " + json.dumps({"montant": montant}, ensure_ascii=False), retenue


async def test_e8_reste_de_d33_inchange(essai_de):
    for cle in ("minimum_de_la_commande", "regle_de_la_ligne", "proposition_a_poser"):
        assert cle in DU.CLES_DES_FAITS_DU_REFUS, cle
    e = await essai_de("casa-italia", minimum=5000)
    await e.tour("en livraison au 9 avenue du Bouteiller à Chantilly", mode_de_retrait="livraison", commune="Chantilly", adresse="9 avenue du Bouteiller")
    r = await e.tour("une margherita normale", ajouter=[{"article": "margherita", "quantite": 1, "variante": "Normale"}])
    assert r["faits"]["minimum_de_la_commande"] == {"commune": "Chantilly", "minimum": 5000, "manque": 3910, "minimum_dit": "cinquante euros", "manque_dit": "trente-neuf euros dix"}, r["faits"]
    assert PORTE.A_FAIRE_DU_MINIMUM in r["a_faire"], r["a_faire"]


async def test_e9_proposition_offerte_inchangee(essai_de):
    e = await essai_de("casa-italia")
    await a_emporter(e)
    r = await premier_article(e)
    q = CONV.question_de(e.p) or {}
    q["offerte"], q["offre"], q["prix"] = True, "une offre", None  # la même question, devenue offerte
    r2 = PORTE._a_faire_de_la_proposition(q)
    assert "offert" in r2 and "prix" not in r2 and "demande" not in r2, r2
    assert "proposition_a_poser" not in PORTE._faits_de_la_fiche(e.p, False, SimpleNamespace(statut="OK", faits={}, manque=None), [], [], q), r
