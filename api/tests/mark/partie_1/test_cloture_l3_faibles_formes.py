"""[.mark] Faibles du lot 3, lot 4 « Textes et tests seuls » : F11, le test de forme du fait ``heure_annoncee_passee``.

Coordinateur 03/12 23 h 05 bis (4e refus du juge E18 : on simplifie) : ``version_d_avant_reste``, ``version_d_avant_non_remise`` et ``heure_annoncee_passee`` ne portent plus
jamais de question à eux ; ils disent seulement le fait. La seule question du tour est celle de l'outil (« c'est bon ? »…), sinon le modèle enchaîne avec ses mots (Q-N4).
Les deux premiers ont leur test de bout en bout (``test_cloture_l3_changement.py``) ; ``heure_annoncee_passee`` n'avait que l'absence de « demande-lui » (faible F11).

Client (sa commande pour 19 h, changée à 19 h 10) : « Mettez-en quatre. » / Agent : « C'est changé ; l'heure annoncée, dix-neuf heures, est déjà passée. Vous avez quatre
margherita, c'est bon ? » : une seule question, celle de l'outil ; le fait de l'heure n'en pose aucune.
"""

from __future__ import annotations

import pytest

from api.services.actions_communes import consignes as C
from api.services.actions_communes.parole import pose_une_question
from api.services.commande import porte as PORTE
from api.services.commande.resultat import Resultat

FAIT = "heure_annoncee_passee"
MOTS_D_UNE_QUESTION = ("demande", "pose la question", "c'est bon", "si elle", "si il", "s'il")


def _porte_une_question(texte: str) -> bool:
    """La consigne demande-t-elle au modèle de poser une question (ses mots de consigne, ou une question écrite telle quelle) ?"""
    bas = texte.lower()
    return pose_une_question(texte) or any(mot in bas for mot in MOTS_D_UNE_QUESTION)


def test_f11_heure_annoncee_passee_dit_le_fait_seul_sans_question():
    """Le fait seul : une consigne, au rang « reste » (jamais « question »), qui dit l'heure annoncée passée et rien d'autre ; aucune question, sous aucune forme."""
    consignes = PORTE.consignes_des_faits([Resultat("ENREGISTREE", {FAIT: True}, "")])
    assert consignes == [(C.RESTE, PORTE.A_FAIRE_DES_FAITS[FAIT])], consignes
    texte = consignes[0][1]
    assert "heure annoncée" in texte and "déjà passée" in texte, texte
    assert not _porte_une_question(texte), f"le fait porte une question : {texte}"
    assert C.une_consigne(consignes) == texte, "la consigne du fait seul part telle quelle, rien n'y est ajouté"


def test_f11_avec_la_question_de_l_outil_une_seule_question():
    """L'heure changée à relire (la question de l'outil, « c'est bon ? ») et le fait de l'heure passée dans le même retour : une seule question, celle de l'outil."""
    outil = (C.RESTE, PORTE.A_FAIRE_DE_L_HEURE_CHANGEE_A_RELIRE)
    a_faire = C.une_consigne([outil, *PORTE.consignes_des_faits([Resultat("ENREGISTREE", {FAIT: True}, "")])]) or ""
    assert PORTE.A_FAIRE_DES_FAITS[FAIT] in a_faire, a_faire
    assert a_faire.count("demande-lui") == 1, f"plus d'une question dans le retour : {a_faire}"


@pytest.mark.parametrize("en_plus", [", puis demande-lui ce qu'elle veut", " : c'est bon ?", ", puis pose la question"])
def test_f11_la_forme_vue_rouge(monkeypatch, en_plus):
    """Vu rouge : le même fait qui porterait une question (l'ancienne forme « puis demande-lui ce qu'elle veut », ou une autre) est vu par la vérification de forme."""
    monkeypatch.setitem(PORTE.A_FAIRE_DES_FAITS, FAIT, PORTE.A_FAIRE_DES_FAITS[FAIT] + en_plus)
    texte = PORTE.consignes_des_faits([Resultat("ENREGISTREE", {FAIT: True}, "")])[0][1]
    assert _porte_une_question(texte), texte
