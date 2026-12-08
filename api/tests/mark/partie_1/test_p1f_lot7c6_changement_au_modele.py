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


def _dire(e, r, phrase: str) -> str | None:
    d = PF.decider_apres_la_fiche(e.fiche_de_l_appel, r, {"a_dire": phrase})
    if d.mode == PAROLE.A_DIRE_SEUL:
        return d.a_dire
    retenue = PF.VerificateurDeLaFiche(SimpleNamespace(_gathered_context=e.fiche_de_l_appel)).controler(phrase)
    return retenue.a_dire if retenue is not None else phrase


async def test_le_changement_est_dit_par_le_modele_seul_le_nouveau_total_est_exige(essai_de):
    """Réécrit (V1, une seule voix) : le code ne dit plus le nouveau total ni « c'est bon ? ». Gemma dit tout ; le code garde la valeur exigée (``montant``) et ouvre la question
    du changement (un id), puis la barrière ne vérifie que le chiffre. La phrase de Gemma part telle quelle."""
    e, r = await _changee(essai_de)
    textes = e.fiche_de_l_appel.get(PORTE.CLE_TEXTES_DU_CODE) or {}
    assert not textes.get("avant") and not textes.get("suffixe"), textes  # le code ne dit rien
    assert "montant" in (textes.get("chiffres_exiges") or {}), textes  # le total exigé est tenu par le code
    ouverte = CONV.question_de(e.p) or {}
    assert ouverte.get("id") and ouverte.get("type") == "changement_a_relire", ouverte


async def test_le_modele_qui_dit_le_bon_total_est_dit_tel_quel(essai_de):
    """Réécrit (V1) : le total dit par Gemma, égal au total exigé, passe sans changement (aucune phrase du code ne se met à sa place)."""
    e, r = await _changee(essai_de)
    total = montant_en_lettres(e.p["enregistree"]["total"])
    phrase = f"C'est changé, ça fait {total}, c'est bon ?"
    dit = _dire(e, r, phrase) or ""
    assert dit == phrase, dit
