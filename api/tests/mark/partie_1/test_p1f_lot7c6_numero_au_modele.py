"""[.mark] Lot 7b-C6, commit 10, réécrit par « une seule voix » (V1, T10) : « Quel numéro je note ? » et la proposition du numéro qui s'affiche passent au modèle ; le numéro dicté est
relu et dit par Gemma, jamais par le code.

Avant : le code disait « Je note le zéro six …, c'est bon ? » (``numero_dicte_relu``) ou « Je note le zéro six … . » (``numero_retenu``). Maintenant : le code garde la valeur exigée
(``telephone``, en lettres par paires) et la question ; Gemma dit le numéro avec ses mots ; la barrière ne vérifie que le chiffre. DC10 éteint (réglage de moteur
``commande_relire_le_numero_dicte``) : enregistré dès qu'il est dit, le numéro est dans les faits, le code ne dit rien. Sur la vraie source et la vraie porte, sans modèle.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

from api.services.actions_communes import conversation as CONV
from api.services.actions_communes import parole as PAROLE
from api.services.actions_communes.resultat import Resultat, avec_numeros_retenus
from api.services.commande import porte as PORTE
from api.services.mots_dits import numero_en_lettres
from api.services.workflow import parole_de_la_fiche as PF

from .aides_de_la_commande import jusqu_au_numero

E164 = "+33612345678"
DIT = numero_en_lettres(E164)
DC10_ETEINT = {"commande_relire_le_numero_dicte": False}


def _manques(r: dict) -> list:
    return [x.get("manque") for x in r.get("resultats") or []]


async def _jusqu_au_numero(essai_de, appelant: bool, configurations: dict | None = None):
    return await jusqu_au_numero(await essai_de("casa-italia"), appelant, configurations)


def test_le_resultat_d_un_outil_porte_le_numero_retenu_en_fait_sans_phrase():
    r = avec_numeros_retenus(Resultat("INCOMPLETE", {}, "", "prenom"), E164)
    assert r.faits["numero_retenu_dit"] == DIT and r.suggestion == "", r


async def test_la_proposition_du_numero_qui_s_affiche_est_dite_par_le_modele(essai_de):
    """Avant : code « Je note le numéro qui s'affiche, c'est bon ? » / après : le modèle la pose d'après la question née (type ``numero_affiche``), sans texte du code."""
    e = await _jusqu_au_numero(essai_de, appelant=True)
    r = e.retours[-1]
    assert "confirmer_numero" in _manques(r), r
    assert "s'affiche, c'est bon" not in json.dumps(r, ensure_ascii=False), r
    posee = CONV.question_de(e.p) or {}
    assert posee.get("type") == "numero_affiche" and posee.get("texte") == "", posee  # le registre ne garde plus de phrase du code pour cette question
    textes = e.fiche_de_l_appel.get(PORTE.CLE_TEXTES_DU_CODE) or {}
    assert not textes.get("avant") and not textes.get("suffixe"), textes


async def test_dc10_allume_le_numero_dicte_est_exige_a_gemma_le_code_ne_dit_rien(essai_de):
    e = await _jusqu_au_numero(essai_de, appelant=False)
    await e.tour("Léa, au zéro six douze trente-quatre cinquante-six soixante-dix-huit", telephone="0612345678", prenom="Léa")
    r = e.retours[-1]
    assert "confirmer_numero_dicte" in _manques(r), r
    textes = e.fiche_de_l_appel.get(PORTE.CLE_TEXTES_DU_CODE) or {}
    assert not textes.get("suffixe") and not textes.get("avant"), textes  # le code ne dit rien
    assert textes.get("chiffres_exiges") == {"telephone": DIT}, textes  # le numéro exigé, en lettres par paires (K2)


async def test_dc10_allume_la_phrase_de_gemma_sort_telle_quelle_une_deuxieme_question_repasse(essai_de):
    """Client « Léa, au zéro six, douze… » / Gemma « Merci Léa, je note le {numéro}, c'est bon ? » : sortie telle quelle. Une phrase qui ne dit pas le numéro ne vaut pas accord."""
    e = await _jusqu_au_numero(essai_de, appelant=False)
    await e.tour("Léa, au zéro six douze trente-quatre cinquante-six soixante-dix-huit", telephone="0612345678", prenom="Léa")
    r = e.retours[-1]
    phrase = f"Merci Léa, je note le {DIT}, c'est bon ?"
    d = PF.decider_apres_la_fiche(e.fiche_de_l_appel, r, {"a_dire": phrase})
    assert d.mode == PAROLE.A_DIRE_SEUL and d.a_dire == phrase, d
    sans = PF.decider_apres_la_fiche(e.fiche_de_l_appel, r, {"a_dire": "Merci Léa, c'est bon ?"})
    assert not (sans.mode == PAROLE.A_DIRE_SEUL and sans.a_dire == "Merci Léa, c'est bon ?"), sans  # sans le numéro exigé, la phrase ne sort pas telle quelle


async def test_dc10_eteint_enregistre_au_numero_dit_le_code_ne_dit_rien(essai_de):
    """DC10 éteint : client « Léa, au zéro six, douze… » / enregistré d'un coup ; le numéro est dans les faits, Gemma le dit, le code ne dit ni le numéro ni M108."""
    e = await _jusqu_au_numero(essai_de, appelant=False, configurations=DC10_ETEINT)
    await e.tour("Léa, au zéro six douze trente-quatre cinquante-six soixante-dix-huit", telephone="0612345678", prenom="Léa")
    r = e.retours[-1]
    assert e.p.get("enregistree"), r
    textes = e.fiche_de_l_appel.get(PORTE.CLE_TEXTES_DU_CODE) or {}
    assert not textes.get("suffixe") and not textes.get("avant"), textes
    phrase = f"C'est enregistré, prête {e.p['enregistree']['quand_dit']}."
    d = PF.decider_apres_la_fiche(e.fiche_de_l_appel, r, {"a_dire": phrase})
    assert d.mode == PAROLE.A_DIRE_SEUL and d.a_dire == phrase, d
