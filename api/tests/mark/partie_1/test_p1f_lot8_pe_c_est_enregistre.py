"""[.mark] Lot 8, PE-2, Q4, réécrit pour « une seule voix » (lot C, geste 2.1 et 2.4) : le code ne dit plus « C'est enregistré. » à la place du modèle.

Avant : quand la relance de la confirmation échouait, le code disait « C'est enregistré. Puis-je faire autre chose pour vous ? » (motif réglé ``confirmation_reglee``).
Après : le motif n'existe plus. Le modèle dit la confirmation (l'heure exigée de sa phrase), le code ne dit rien ; sa phrase sort telle quelle ; un modèle muet n'est jamais remplacé par une
phrase du code qui annonce la commande enregistrée."""

from __future__ import annotations

from types import SimpleNamespace

from api.services.phrases import catalogue as CAT
from api.services.workflow import parole_de_la_fiche as PF
from api.tests.mark.partie_1.aides_de_la_commande import dire_du_modele, jusqu_a_la_confirmation, quand_dit

CONFIRMATION = "C'est enregistré."


async def test_le_modele_muet_deux_fois_le_code_ne_dit_pas_c_est_enregistre(essai_de):
    e, r = await jusqu_a_la_confirmation(essai_de)
    PF.decider_apres_la_fiche(e.fiche_de_l_appel, r, {"a_dire": ""})
    verif = PF.VerificateurDeLaFiche(SimpleNamespace(_gathered_context=e.fiche_de_l_appel))
    retenue = verif.controler_le_silence(None)  # le modèle n'a rien dit au second passage
    assert retenue is not None and CONFIRMATION not in str(retenue.a_dire or ""), retenue


async def test_la_relance_sans_l_heure_n_est_jamais_dite_par_le_code(essai_de):
    e, r = await jusqu_a_la_confirmation(essai_de, moyen="especes", rendu_sur=50)
    dit = dire_du_modele(e, r, "Très bien.", relance="Très bien.") or ""
    assert CONFIRMATION not in dit and "billet de cinquante" not in dit, dit  # le code ne dit ni la confirmation ni le rendu


async def test_le_modele_a_parle_sa_phrase_sort_telle_quelle(essai_de):
    e, r = await jusqu_a_la_confirmation(essai_de)
    phrase = f"Parfait, c'est enregistré, prête {quand_dit(e)}. Puis-je faire autre chose pour vous ?"
    dit = dire_du_modele(e, r, phrase) or ""
    assert dit == phrase and dit.count("enregistré") == 1, dit


def test_le_motif_n_existe_plus():
    assert "confirmation_reglee" not in CAT.MOTIFS and "confirmation_reglee" not in CAT.PHRASES_DU_CODE
