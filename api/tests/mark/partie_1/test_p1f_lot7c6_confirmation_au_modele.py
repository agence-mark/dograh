"""[.mark] Lot 7b-C6, commit 5, réécrit pour « une seule voix » (V1, K1 ; lot C) : la confirmation de l'enregistrement est dite en entier par le modèle.

Avant : modèle « C'est enregistré, prête à dix-neuf heures. » + code « Sur votre billet de cinquante euros, on vous rend vingt-six euros. » + code « Puis-je faire autre chose pour vous ? » (M108).
Maintenant : le code ne dit plus rien (ni rendu, ni question) ; il rend au modèle les faits (le rendu, l'heure), la valeur exigée (l'heure) et la consigne « dis-lui ... puis une seule question ».
La phrase du modèle doit dire l'heure (barrière) : sans elle, le modèle est relancé une fois. Sur la vraie source et la vraie porte, sans modèle.
"""

from __future__ import annotations

from types import SimpleNamespace

from api.services.actions_communes import conversation as CONV
from api.services.actions_communes import journal_du_dit as J
from api.services.actions_communes import parole as PAROLE
from api.services.commande import porte as PORTE
from api.services.workflow import parole_de_la_fiche as PF

from .aides_de_la_commande import dire_du_modele, jusqu_a_la_confirmation, quand_dit

async def test_la_confirmation_est_dite_en_entier_par_le_modele_le_code_ne_dit_rien(essai_de):
    """Client « Oui, en espèces, un billet de cinquante. » / modèle « C'est enregistré, prête {quand}. Sur votre billet de cinquante euros, on vous rend ... Autre chose ? » : le code rend
    les faits et la valeur exigée (l'heure), jamais une phrase, jamais le rendu ni la question."""
    e, r = await jusqu_a_la_confirmation(essai_de, moyen="especes", rendu_sur=50)
    textes = e.fiche_de_l_appel.get(PORTE.CLE_TEXTES_DU_CODE) or {}
    assert not textes.get("avant") and not textes.get("suffixe"), textes  # le code ne dit rien : ni la confirmation, ni le rendu, ni la question (V1)
    assert textes.get("chiffres_exiges") == {"quand": quand_dit(e)}, textes  # la seule valeur exigée : l'heure
    assert "rendu" in (e.p["enregistree"] or {}), e.p["enregistree"]  # le rendu est un fait que le modèle reçoit, il le dit lui-même
    phrase = f"C'est enregistré, prête {quand_dit(e)}. Autre chose pour vous ?"
    assert dire_du_modele(e, r, phrase) == phrase  # sa phrase part telle quelle, rien n'est ajouté après elle


async def test_sans_monnaie_a_rendre_la_phrase_du_modele_part_seule(essai_de):
    e, r = await jusqu_a_la_confirmation(essai_de)
    phrase = f"C'est noté, votre commande sera prête {quand_dit(e)}."
    assert dire_du_modele(e, r, phrase) == phrase


async def test_une_confirmation_sans_l_heure_est_relancee_le_code_ne_dit_jamais_le_fait_accompli(essai_de):
    """Heure exigée (barrière) : « C'est enregistré. » n'est pas dite, le modèle repasse ; la relance qui oublie encore l'heure ne fait jamais dire par le code « c'est enregistré » ni une
    question : le fait accompli reste au journal (R1, V1). Sans réponse du modèle, la voix dit la phrase réglée « pas compris » (P3)."""
    e, r = await jusqu_a_la_confirmation(essai_de)
    dit = dire_du_modele(e, r, "C'est enregistré.")
    assert not dit or "enregistré" not in dit, dit  # le code ne dit rien de sa main
    assert (J.fait_accompli(e.p) or {}).get("fait") == "enregistree", J.fait_accompli(e.p)  # le fait gardé au journal en faits (B9), jamais redit par le code (reprise R1 de C6)


async def test_la_relance_qui_dit_l_heure_part_telle_quelle(essai_de):
    e, r = await jusqu_a_la_confirmation(essai_de)
    bonne = f"Parfait, c'est enregistré, prête {quand_dit(e)}."
    assert dire_du_modele(e, r, "Je l'enregistre.", relance=bonne) == bonne


async def test_la_consigne_de_relance_de_la_confirmation_dit_la_valeur_exigee(essai_de):
    """Voisin de la consigne de la proposition (C6 n° 11) : la confirmation dite par le modèle avec sa question ; sa relance dit toujours « sans question » (une seule question)."""
    e, r = await jusqu_a_la_confirmation(essai_de)
    assert PF.decider_apres_la_fiche(e.fiche_de_l_appel, r, {"a_dire": "C'est enregistré."}).mode == PAROLE.SECOND_PASSAGE
    retenue = PF.VerificateurDeLaFiche(SimpleNamespace(_gathered_context=e.fiche_de_l_appel)).controler("C'est enregistré.")
    assert retenue is not None and retenue.raison == PAROLE.CHIFFRES_EXIGES and "sans question" not in retenue.consigne and quand_dit(e) in retenue.consigne, retenue  # V1 : le code ne pose plus de question après elle, la consigne ne dit plus « sans question »


async def test_mineur_tranche_aucune_question_n_attend_apres_l_enregistrement_avec_monnaie_a_rendre(essai_de):
    """Mineur (3) de l'audit de la tranche : Client « Oui, en espèces, un billet de cinquante. » ; après l'enregistrement, aucune question n'attend dans le dossier et le code n'en pose
    aucune : la seule question de la fin est celle de la phrase du modèle (la consigne « une seule question »)."""
    e, _ = await jusqu_a_la_confirmation(essai_de, moyen="especes", rendu_sur=50)
    assert CONV.question_de(e.p) is None, CONV.question_de(e.p)
    textes = e.fiche_de_l_appel.get(PORTE.CLE_TEXTES_DU_CODE) or {}
    assert not textes.get("suffixe") and "une seule question" in str(textes.get("a_faire")), textes
