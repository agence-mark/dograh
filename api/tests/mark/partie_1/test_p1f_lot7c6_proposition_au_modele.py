"""[.mark] Lot 7b-C6, commit 11c (décision d'Evan 25/11 9 h 30, § 8 bis : les prix D33 passent au modèle, vérifiés par la barrière des chiffres), révisé par la décision d'Evan, 30/11 00 h 55.

Prix de la proposition. Avant C6 : modèle « Avec ça, un Coca ? » + code « Il est à deux euros. ». Après C6 : modèle « Avec ça, un Coca à deux euros ? », le prix exigé de sa question.
Depuis le 30/11 : le prix reste un fait du retour, il n'est plus exigé ; le modèle pose « Avec ça, un Coca ? » et ne dit le prix que si on le lui demande (les exigences : ``test_p1f_prix_proposition_sur_demande.py``).
Reste ici ce que la barrière garde : la question dite telle quelle avec le bon prix, le code qui ne compose rien. Sur la vraie source et la vraie porte, sans modèle.
"""

from __future__ import annotations

from types import SimpleNamespace

from api.services.actions_communes import conversation as CONV
from api.services.actions_communes import parole as PAROLE
from api.services.commande import porte as PORTE
from api.services.mots_dits import montant_en_lettres
from api.services.workflow import parole_de_la_fiche as PF

from .aides_de_la_commande import a_emporter, premier_article


async def _proposition(essai_de):
    e = await essai_de()
    await a_emporter(e)
    r = await premier_article(e)
    q = CONV.question_de(e.p) or {}
    assert q.get("type") == "proposition" and not q.get("offerte"), (q, r)
    return e, r, q


def _textes(e) -> dict:
    return dict(e.fiche_de_l_appel.get(PORTE.CLE_TEXTES_DU_CODE) or {})


def _dire(e, r, phrase: str, relance: str | None = None) -> str | None:
    """Ce qui part à la voix : la phrase du premier passage, sinon celle du second (``relance``, la phrase du modèle relancé)."""
    d = PF.decider_apres_la_fiche(e.fiche_de_l_appel, r, {"a_dire": phrase})
    if d.mode == PAROLE.A_DIRE_SEUL:
        return d.a_dire
    verif = PF.VerificateurDeLaFiche(SimpleNamespace(_gathered_context=e.fiche_de_l_appel))
    texte = relance if relance is not None else phrase
    retenue = verif.controler(texte)
    if retenue is None:
        return texte
    if retenue.a_dire is not None or not retenue.consigne:
        return retenue.a_dire
    suite = verif.controler_la_relance(texte)
    return suite.a_dire if suite is not None else texte


def _prix(r) -> int:
    return r["faits"]["proposition_a_poser"]["prix"]


async def test_la_proposition_donne_le_prix_au_modele_et_le_code_ne_le_dit_plus(essai_de):
    e, r, q = await _proposition(essai_de)
    assert r["faits"]["proposition_a_poser"] == {"article": q["article_propose"], "prix": _prix(r)} and _prix(r) > 0, r["faits"]
    assert "prix_dit_par_le_code_apres_ta_phrase" not in r and "sans aucun chiffre" not in (r.get("a_faire") or ""), r
    assert not _textes(e).get("suffixe") and not q.get("chiffre"), (_textes(e), q)  # le code ne compose plus « Il est à deux euros. »
    assert _textes(e).get("chiffres_exiges") == {}, _textes(e)  # décision d'Evan, 30/11 : le prix n'est plus exigé de la question


async def test_la_question_du_modele_avec_le_prix_est_dite_telle_quelle(essai_de):
    e, r, q = await _proposition(essai_de)
    phrase = f"Avec ça, {q['article_propose']} à {montant_en_lettres(_prix(r))} ?"
    assert _dire(e, r, phrase) == phrase  # rien d'ajouté par le code


async def test_un_autre_prix_est_retenu(essai_de):
    """Décision d'Evan, 30/11 00 h 55 : sans le prix, la question est dite (``test_e1``) ; un prix faux reste retenu par la barrière des chiffres, le modèle repasse avec le bon."""
    e, r, q = await _proposition(essai_de)
    bonne = f"Avec ça, {q['article_propose']} à {montant_en_lettres(_prix(r))} ?"
    assert _dire(e, r, f"Avec ça, {q['article_propose']} à {montant_en_lettres(_prix(r) + 700)} ?", relance=bonne) == bonne


async def test_une_relance_sans_question_laisse_la_phrase_reglee_et_la_question_posee(essai_de):
    """La relance est unique (C5) : encore sans question, la phrase du modèle n'est pas dite ; rien du code (la phrase réglée de l'agent, jamais un tour muet) ; la question reste posée.
    Décision d'Evan, 30/11 00 h 55 : la relance porte sur la question, plus sur le prix."""
    e, r, q = await _proposition(essai_de)
    assert _dire(e, r, f"Avec ça, je vous mets {q['article_propose']}.", relance=f"Je vous ajoute {q['article_propose']}.") is None
    assert (CONV.question_de(e.p) or {}).get("type") == "proposition"


async def test_la_consigne_de_relance_demande_la_question_sans_valeur(essai_de):
    """La relance d'une phrase sans question demande de la poser, à la fin ; elle ne dit plus « sans prix et sans question » (écrit pour un fait accompli suivi de la suite du code), ni de
    valeur à redire : le prix n'est plus exigé (décision d'Evan, 30/11 00 h 55)."""
    e, r, q = await _proposition(essai_de)
    phrase = f"Avec ça, je vous mets {q['article_propose']}."
    assert PF.decider_apres_la_fiche(e.fiche_de_l_appel, r, {"a_dire": phrase}).mode == PAROLE.SECOND_PASSAGE
    retenue = PF.VerificateurDeLaFiche(SimpleNamespace(_gathered_context=e.fiche_de_l_appel)).controler(phrase)
    assert retenue is not None and retenue.raison == PAROLE.CHIFFRES_EXIGES, retenue
    assert "?" in retenue.consigne and "sans question" not in retenue.consigne and "sans prix" not in retenue.consigne and "valeurs" not in retenue.consigne, retenue.consigne
