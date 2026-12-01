"""[.mark] Tranche des correctifs B (01/12), T80 : ``annuler_la_commande`` ne vide pas un panier qui a des lignes sans la confirmation du client.

Client « Annulez ma commande de tout à l'heure. » alors que le panier de cet appel a une pizza : au premier appel la porte REFUSE et rend le fait ``lignes`` (le panier a N lignes,
confirmation du client nécessaire) ; le modèle demande « Vous voulez annuler la commande qu'on est en train de faire ? » ; au second appel ``confirme=true`` vide le panier.
Aucune phrase n'est écrite par le code. Un panier sans ligne (mode seul) s'annule comme avant. La case ``confirme`` vient du contrat de la version 7 (jamais de la 6)."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from api.services.commande import contrat
from api.tests.mark.partie_1.aides_de_la_commande import a_emporter, premier_article, refuser_la_proposition

RACINE = Path(__file__).resolve().parents[3]
RAISON = "confirmation_necessaire"
EMPREINTE_DU_CONTRAT_6 = "6c6e1c47b5cbe24b66a27ae7783517d82abe18387544ee6300dd26c34f80d324"  # sha256 de 6.json en fins de ligne LF (le blob git de la base)


async def _avec_une_pizza(essai_de):
    e = await essai_de("casa-italia")
    await a_emporter(e)
    await premier_article(e)
    await refuser_la_proposition(e)
    assert e.p.get("lignes"), e.p
    return e


def _refus(r: dict) -> list[dict]:
    return [x for x in [r, *(r.get("refus") or [])] if isinstance(x, dict) and x.get("raison") == RAISON]


async def test_t80_le_premier_appel_refuse_et_rend_le_fait(essai_de):
    e = await _avec_une_pizza(essai_de)
    lignes = len(e.p["lignes"])
    r = await e.tour("annulez ma commande de tout à l'heure", annuler_la_commande=True)
    assert _refus(r), r
    assert _refus(r)[-1].get("lignes") == lignes, r
    assert len(e.p["lignes"]) == lignes and not e.p.get("annulee"), e.p  # rien n'est vidé


async def test_t80_le_second_appel_confirme_vide_le_panier(essai_de):
    e = await _avec_une_pizza(essai_de)
    await e.tour("annulez ma commande de tout à l'heure", annuler_la_commande=True)
    r = await e.tour("oui, celle-là", annuler_la_commande=True, confirme=True)
    assert not _refus(r) and not e.p.get("lignes") and e.p.get("annulee"), (e.p, r)


async def test_t80_confirme_sans_question_d_abord_est_refuse(essai_de):
    """Le modèle qui pose ``confirme`` dès le premier appel n'a rien demandé au client : refusé comme un premier appel."""
    e = await _avec_une_pizza(essai_de)
    r = await e.tour("annulez", annuler_la_commande=True, confirme=True)
    assert _refus(r) and e.p.get("lignes") and not e.p.get("annulee"), (e.p, r)


async def test_t80_un_panier_sans_ligne_s_annule_comme_avant(essai_de):
    e = await essai_de("casa-italia")
    await a_emporter(e)
    assert not e.p.get("lignes")
    r = await e.tour("annulez", annuler_la_commande=True)
    assert not _refus(r) and e.p.get("annulee"), (e.p, r)


def test_t80_la_case_est_dans_le_contrat_7_et_pas_dans_le_6():
    octets = (RACINE / "services/gabarits/restauration/textes/gemma-4/contrats/6.json").read_bytes().replace(b"\r\n", b"\n")  # fins de ligne LF : le poste Windows écrit CRLF, le checkout Linux LF
    assert hashlib.sha256(octets).hexdigest() == EMPREINTE_DU_CONTRAT_6
    sept = (RACINE / "services/gabarits/restauration/textes/gemma-4/contrats/7.json").read_text(encoding="utf-8")
    six = (RACINE / "services/gabarits/restauration/textes/gemma-4/contrats/6.json").read_text(encoding="utf-8")
    assert '"confirme"' in sept and '"confirme"' not in six
    assert "confirme" in contrat.tous_les_chemins()


def test_t80_une_seule_porte_vide_le_panier_en_cours():
    """§ 14 : l'inventaire des endroits de la porte qui vident le panier d'une commande en cours. ``annuler`` n'est appelée qu'à un endroit, et la confirmation est sa garde."""
    texte = (RACINE / "services/commande/porte.py").read_text(encoding="utf-8")
    assert len(re.findall(r"\bawait annuler\(", texte)) == 1, "une seule porte appelle annuler()"
    assert "_refuse_faute_de_confirmation(f, case)" in texte


# --------------------------------------------------------------------------- D4 : la confirmation ne se contourne pas

async def _pizza_et_coca(essai_de):
    e = await _avec_une_pizza(essai_de)
    await e.tour("et un coca", ajouter=[{"article": "coca", "quantite": 1}])
    await refuser_la_proposition(e)
    assert len(e.p["lignes"]) == 2, e.p["lignes"]
    return e


async def test_d4_gardez_la_puis_plus_tard_annulez_pose_une_nouvelle_question(essai_de):
    """Client « Annulez. » / Agent « Vous êtes sûre ? » / Client « Non, gardez-la. » (une autre case est jouée) ; plus tard « Annulez. » : le ``confirme`` du modèle n'a rien demandé, nouvelle question."""
    e = await _pizza_et_coca(essai_de)
    await e.tour("annulez ma commande", annuler_la_commande=True)
    await e.tour("non, gardez-la, c'est à emporter", mode_de_retrait="emporter")
    r = await e.tour("bon finalement annulez", annuler_la_commande=True, confirme=True)
    assert _refus(r) and len(e.p["lignes"]) == 2 and not e.p.get("annulee"), (e.p, r)


async def test_d4_un_tour_sans_case_entre_deux_ne_garde_pas_la_confirmation(essai_de):
    e = await _pizza_et_coca(essai_de)
    await e.tour("annulez ma commande", annuler_la_commande=True)
    await e.tour("non, gardez-la")
    await e.tour("combien ça fait ?")
    r = await e.tour("bon finalement annulez", annuler_la_commande=True, confirme=True)
    assert _refus(r) and len(e.p["lignes"]) == 2 and not e.p.get("annulee"), (e.p, r)


async def test_d4_retirer_le_coca_puis_ajouter_une_regina_pose_une_nouvelle_question(essai_de):
    """Même nombre de lignes avant et après (2), mais le panier a changé : la confirmation d'avant ne vaut plus."""
    e = await _pizza_et_coca(essai_de)
    await e.tour("annulez ma commande", annuler_la_commande=True)
    await e.tour("non, sans le coca", retirer_article=[e.p["lignes"][-1]["n"]])
    await e.tour("et une regina", ajouter=[{"article": "regina", "quantite": 1, "variante": "Normale"}])
    await refuser_la_proposition(e)
    assert len(e.p["lignes"]) == 2, e.p["lignes"]
    r = await e.tour("oui, annulez", annuler_la_commande=True, confirme=True)
    assert _refus(r) and len(e.p["lignes"]) == 2 and not e.p.get("annulee"), (e.p, r)


async def test_d4_vider_le_panier_passe_par_la_meme_confirmation(essai_de):
    """Client « Videz tout. » / Agent « Je retire la pizza et le Coca ? » : la même case ``confirme``, le même fait ``confirmation_necessaire``."""
    e = await _pizza_et_coca(essai_de)
    r = await e.tour("videz tout", vider_le_panier=True)
    assert _refus(r) and _refus(r)[-1].get("lignes") == 2 and len(e.p["lignes"]) == 2, (e.p, r)
    r = await e.tour("oui, videz", vider_le_panier=True, confirme=True)
    assert not _refus(r) and not e.p.get("lignes"), (e.p, r)


async def test_d4_vider_avec_confirme_des_le_premier_appel_est_refuse(essai_de):
    e = await _pizza_et_coca(essai_de)
    r = await e.tour("videz tout", vider_le_panier=True, confirme=True)
    assert _refus(r) and len(e.p["lignes"]) == 2, (e.p, r)


async def test_d4_un_vidage_non_confirme_refuse_la_fiche_en_entier(essai_de):
    """Coordinateur : « On recommence tout, note-le sans oignon » : rien n'est écrit, aucun fait de réussite, le refus porte les lignes et nomme l'autre case ; la confirmation rejoue la fiche."""
    e = await _pizza_et_coca(essai_de)
    avant = e.p.get("note_generale")
    r = await e.tour("on recommence tout, sans oignon", vider_le_panier=True, note_generale="sans oignon")
    assert _refus(r) and _refus(r)[-1].get("lignes") == 2 and len(e.p["lignes"]) == 2, (e.p, r)
    assert "note_generale" in _refus(r)[-1].get("cases", []), r
    assert not r.get("resultats") and e.p.get("note_generale") == avant, (e.p, r)
    r = await e.tour("oui", vider_le_panier=True, note_generale="sans oignon", confirme=True)
    assert not _refus(r) and not e.p.get("lignes"), (e.p, r)
