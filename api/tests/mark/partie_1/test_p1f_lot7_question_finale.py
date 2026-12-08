"""[.mark] Lot 7a, ligne 60, repris pour une seule voix (07/12) : le code ne dit plus la question finale (M108), ni le total, ni le rendu : plus de ``suffixe``. La confirmation et le changement
rendent à ``textes_du_code`` une consigne (``a_faire``) et les valeurs exigées de la phrase du modèle (``chiffres_exiges``) ; la question, en attente ou du réglage, est posée par le modèle, une seule fois."""


from __future__ import annotations

import json

from api.services.actions_communes import conversation as CONV
from api.services.actions_communes import journal_du_dit as J
from api.services.commande.porte import A_FAIRE_DE_LA_CONFIRMATION, A_FAIRE_DU_CHANGEMENT, textes_du_code
from api.services.commande.resultat import Resultat

from .aides_de_la_commande import a_emporter, jusqu_a_l_enregistrement, premier_article, refuser_la_proposition


def _enregistree() -> Resultat:
    return Resultat("ENREGISTREE", {"quand_dit": "pour dix-neuf heures", "mode": "emporter"})


def test_la_confirmation_ne_porte_aucune_phrase_du_code():
    textes = textes_du_code({}, _enregistree(), None, [], False, None)
    assert not textes.get("avant") and "suffixe" not in textes and textes["chiffres_exiges"] == {"quand": "pour dix-neuf heures"}, textes
    assert textes["a_faire"] == A_FAIRE_DE_LA_CONFIRMATION, textes


def test_la_question_en_attente_ne_change_ni_la_consigne_ni_ne_fait_dire_une_phrase_au_code():
    p: dict = {}
    CONV.poser_question(p, {"id": "Q-1", "type": "variante", "texte": "Quelle taille pour la margherita ?"})
    textes = textes_du_code(p, _enregistree(), None, [], False, None)
    assert "suffixe" not in textes and textes["a_faire"] == A_FAIRE_DE_LA_CONFIRMATION, textes  # le modèle pose la question en attente, le code n'ajoute rien


def test_le_changement_exige_le_nouveau_total_et_ne_dit_aucune_phrase():
    # le modèle dit le changement avec le nouveau total (exigé de sa phrase, en lettres) ; le code ne dit plus ni le total ni la question
    p = {"enregistree": {"total": 2180}}
    textes = textes_du_code(p, Resultat("ENREGISTREE", {"remplace": 12}), None, [], True, 1090)
    assert not textes.get("avant") and "suffixe" not in textes and textes["a_faire"] == A_FAIRE_DU_CHANGEMENT, textes
    assert textes["chiffres_exiges"] == {"montant": "vingt et un euros quatre-vingts"}, textes
    CONV.poser_question(p, {"id": "Q-2", "type": "variante", "texte": "Quelle taille ?"})
    pose = textes_du_code(p, Resultat("ENREGISTREE", {"remplace": 12}), None, [], True, 1090)
    assert "suffixe" not in pose and pose["chiffres_exiges"] == textes["chiffres_exiges"], pose


async def test_de_bout_en_bout_la_confirmation_porte_sa_question_une_fois(essai_de):
    e = await essai_de()
    await a_emporter(e)
    await premier_article(e)
    await refuser_la_proposition(e)
    r = await jusqu_a_l_enregistrement(e)
    textes = e.fiche_de_l_appel.get("textes_du_code_de_la_fiche") or {}
    assert not textes.get("suffixe"), textes  # le code ne dit rien après la phrase du modèle : la question est la sienne
    assert (J.fait_accompli(e.p) or {}).get("fait") == "enregistree", J.fait_accompli(e.p)  # le fait gardé au journal en faits seulement (reprise R1 : jamais redit par le code ; B9)
    assert "Votre commande est enregistrée" not in json.dumps(r, ensure_ascii=False, default=str)  # le texte de secours n'est jamais donné au modèle
