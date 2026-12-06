"""[.mark] Lot 7b-C6, commit 6 (décision d'Evan 25/11 9 h 30, § 8 bis) : le changement d'une commande déjà enregistrée passe au modèle.

Avant : code « C'est changé : votre commande fait maintenant trente euros. Puis-je faire autre chose pour vous ? ».
Après (C6 n° 6, et CMD-11 : décisions du coordinateur du 03/12, la seconde à 13 h 12, « qui dit le total ») : modèle « C'est fait, j'ai changé la commande. » + code « Ça fait
maintenant trente euros, c'est bon ? » (motif ``total_apres_correction`` : le nouveau total et la question « c'est bon ? », comme la relecture ; un « non » remet la version d'avant).
Le total n'est jamais dit par le modèle (barrière) : il est dit par la phrase réglée ; M108 n'est plus dit après un changement (une seule question). Sur la vraie source et la vraie
porte, sans modèle.
"""

from __future__ import annotations

from types import SimpleNamespace

from api.services.actions_communes import conversation as CONV
from api.services.actions_communes import parole as PAROLE
from api.services.commande import porte as PORTE
from api.services.mots_dits import montant_en_lettres
from api.services.phrases.catalogue import MOTIFS, TOTAL_APRES_CORRECTION
from api.services.workflow import parole_de_la_fiche as PF

from .aides_de_la_commande import a_emporter, jusqu_a_l_enregistrement, premier_article, refuser_la_proposition

CHANGEE_PAR_LE_MODELE = "C'est fait, j'ai changé la commande."


async def _changee(essai_de):
    e = await essai_de("casa-italia")
    await a_emporter(e)
    await premier_article(e)
    await refuser_la_proposition(e)
    await jusqu_a_l_enregistrement(e)
    ligne = e.p["lignes"][0]["n"]
    r = await e.tour("finalement mettez-en deux", changer_quantite=[{"ligne": ligne, "quantite": 2}])
    assert (e.p.get("enregistree") or {}).get("total") and r["resultats"], r
    return e, r


def _phrases_du_total_et_de_la_question(e) -> list[str]:
    total = montant_en_lettres(e.p["enregistree"]["total"])
    return [v.replace("{total}", total) for v in MOTIFS[TOTAL_APRES_CORRECTION].variantes_defaut]


def _dire(e, r, phrase: str) -> str | None:
    d = PF.decider_apres_la_fiche(e.fiche_de_l_appel, r, {"a_dire": phrase})
    if d.mode == PAROLE.A_DIRE_SEUL:
        return d.a_dire
    retenue = PF.VerificateurDeLaFiche(SimpleNamespace(_gathered_context=e.fiche_de_l_appel)).controler(phrase)
    return retenue.a_dire if retenue is not None else phrase


async def test_le_changement_est_dit_par_le_modele_le_code_dit_le_nouveau_total_et_la_question_c_est_bon(essai_de):
    """Attendu changé par décision (règle 2) : décisions du coordinateur du 03/12 (CMD-11, P8 ; puis 13 h 12, « qui dit le total » : C6 n° 6, décision d'Evan du 25/11 9 h 30 et
    ``30-contrats.md`` tiennent). L'ancien test voulait « le code dit le nouveau total, puis M108 » ; la reprise 1 de CMD-11 faisait dire le total au modèle, ce qui est retiré.
    Maintenant : le modèle dit que c'est changé, sans prix ; le code dit le nouveau total ET pose la question « c'est bon ? » (``total_apres_correction``) ; la question du changement
    est ouverte (un id) ; M108 n'est pas dit (une seule question). Vérification de remplacement : la phrase dite est la phrase du modèle puis la phrase réglée, mot pour mot."""
    e, r = await _changee(essai_de)
    textes = e.fiche_de_l_appel.get(PORTE.CLE_TEXTES_DU_CODE) or {}
    assert not textes.get("avant"), textes  # le code ne dit plus « C'est changé »
    assert "montant" not in (textes.get("chiffres_exiges") or {}) and "changement_a_relire" not in (r.get("faits") or {}), (textes, r.get("faits"))  # le modèle ne dit pas le total
    dit = _dire(e, r, CHANGEE_PAR_LE_MODELE) or ""
    assert dit.startswith(CHANGEE_PAR_LE_MODELE), dit
    reste = dit[len(CHANGEE_PAR_LE_MODELE):].strip()
    assert reste in _phrases_du_total_et_de_la_question(e), dit
    ouverte = CONV.question_de(e.p) or {}
    assert ouverte.get("id") and ouverte.get("type") == "changement_a_relire", ouverte


async def test_le_total_dit_par_le_modele_est_retenu_la_phrase_du_code_le_dit(essai_de):
    """Le modèle qui dit le nouveau total : sa phrase n'est pas dite (barrière des chiffres) ; le total ne part que par la phrase réglée."""
    e, r = await _changee(essai_de)
    total = montant_en_lettres(e.p["enregistree"]["total"])
    dit = _dire(e, r, f"C'est changé, ça fait {total}.") or ""
    assert not dit.startswith("C'est changé, ça fait"), dit
