"""[.mark] Chantier final Partie 1, tranche « oui entre deux » (T41) : un « oui » ne choisit pas entre deux tailles proposées (décision d'Evan, 30/11).

Agent « En 30 ou en 40 ? » / Client « Oui. » : le code ne devine pas. Il rend le fait brut ``choix_manquant`` (aucun texte), rien n'est ajouté, la question reste
posée ; le modèle la repose avec ses mots. Un seul choix proposé : le « oui » vaut ce choix. Un choix nommé (« la grande ») : il est pris.

| Test | Ce qu'il prouve |
|---|---|
| O1 | une taille à deux choix + « oui » sans valeur : panier inchangé, ``HORS_CARTE choix_manquant`` avec les deux choix |
| O2 | même cas : la question reste ouverte au registre (``_ferme`` : taille et doute sans article dit) |
| O3 | un seul choix + « oui » : il vaut ce choix (voisin, inchangé) |
| O4 | une valeur nommée : prise, question fermée (voisin, inchangé) |
| O5 | ``garde_article_deja_en_question`` : un « oui » sans mot à deux choix ne complète rien, l'article remis n'est pas refusé |
| O6 | l'hésitation à un seul candidat : « oui » vaut ce candidat (voisin, inchangé) |
| O7 | deux « oui » de suite : deux fois le même fait, rien ne bouge |
| O8 | une question ``variante`` née d'un ``CHOIX_OBLIGATOIRE`` porte ses tailles dans ``choix`` |
| O9 | un doute à candidats sans article dit + « oui » : rien d'ajouté, le fait est rendu, la question gardée |

Les questions de O1, O2, O5, O7, O8 et O9 naissent par la vraie naissance (``_question_de``) ; seul O3 pose ``choix`` à la main, pour n'avoir qu'un choix.
"""

from __future__ import annotations

import copy
import json

from api.services.actions_communes import conversation as CONV
from api.services.actions_communes.resultat import Resultat
from api.services.commande import porte
from api.services.commande import registre as RQ
from api.services.workflow import cases_selon_l_etat as CS

from .aides_briques import brique
from .aides_de_la_commande import a_emporter, question_posee

TAILLES = ["Junior", "Senior"]


async def _taille_en_question(essai_de):
    """« une regina » sans taille : la carte demande la taille (Junior ou Senior) ; la question naît du retour du moteur, comme en production."""
    e = await brique(essai_de, "DEC1")
    await e.tour("une regina", ajouter=[{"article": "regina", "quantite": 1}])
    q = question_posee(e)
    assert q.get("type") == "variante", q
    return e, q


def _la_reponse(retour: dict) -> dict:
    """Le résultat de la case ``reponse`` du retour de la fiche."""
    return next(r for r in retour["resultats"] if r.get("operation") == "reponse")


def _le_fait(retour: dict) -> dict:
    """Le fait brut rendu par la réponse (la raison, la question, ses choix) ; ``question_gardee`` que le registre y ajoute n'est pas ce que ces tests regardent."""
    faits = _la_reponse(retour)["faits"]
    return {cle: faits.get(cle) for cle in ("raison", "question", "choix")}


def _doute_sans_article_dit(e, candidats: list[str]) -> dict:
    """Un doute à candidats SANS article dit, né par ``_question_de`` (comme le retour d'un moteur qui ne garde pas l'article), posé et ouvert au registre."""
    tour = int(e.fiche_de_l_appel.get(CS.CLE_DU_TOUR) or 0)
    q = porte._question_de(Resultat("AMBIGU", {"candidats": candidats}, ""), 9, tour)
    assert q is not None and q["type"] == "ambiguite" and CONV.question_de(e.p) is None and "article_dit" not in q, q
    CONV.poser_question(e.p, q)
    RQ.ouvrir(e.p, q)
    return q


async def test_oui_entre_deux_rien_ajoute(essai_de):
    """O1 : « En junior ou en senior ? » / « Oui. » : le panier ne bouge pas, le code rend le fait brut avec les deux choix."""
    e, q = await _taille_en_question(essai_de)
    avant = copy.deepcopy(e.p["lignes"])
    r = await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    reponse = _la_reponse(r)
    assert reponse["statut_du_module"] == "HORS_CARTE", reponse
    assert _le_fait(r) == {"raison": "choix_manquant", "question": q["id"], "choix": TAILLES}, reponse
    assert e.p["lignes"] == avant, e.p["lignes"]


async def test_oui_entre_deux_question_gardee(essai_de):
    """O2 : la question de taille reste LA MÊME au registre (ni fermée ni reposée sous un autre tour) ; ``_ferme`` la garde, comme celle de l'étape."""
    e, q = await _taille_en_question(essai_de)
    await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    apres = question_posee(e)
    assert apres.get("id") == q["id"] and apres.get("nee_au_tour") == q["nee_au_tour"], (q, apres)
    pas_de_choix = Resultat("HORS_CARTE", {"raison": "choix_manquant", "question": q["id"], "choix": TAILLES}, "")
    assert RQ._ferme(q, "accepte", pas_de_choix, None) is False
    doute = {"id": "Q-9", "type": "ambiguite", "choix": ["Margherita", "Regina"]}
    assert RQ._ferme(doute, "accepte", Resultat("HORS_CARTE", {"raison": "choix_manquant", "question": "Q-9", "choix": doute["choix"]}, ""), None) is False
    assert RQ._ferme(q, "autre", Resultat("OK", {"choix_pris": "Senior"}, ""), ["Senior"]) is True


async def test_oui_un_seul_choix_vaut(essai_de):
    """O3 (voisin, vert d'avance) : une seule taille proposée, « oui » vaut cette taille."""
    e, q = await _taille_en_question(essai_de)
    q["choix"] = ["Senior"]
    CONV.poser_question(e.p, q)
    RQ.ouvrir(e.p, q)
    await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    assert [l["nom"] for l in e.p["lignes"]] == ["Regina Senior"], e.p["lignes"]
    assert question_posee(e).get("type") != "variante", question_posee(e)


async def test_valeur_nommee_inchangee(essai_de):
    """O4 (voisin, vert d'avance) : « oui, la grande » : la valeur nommée est prise, la question se ferme."""
    e, q = await _taille_en_question(essai_de)
    await e.tour("la senior", reponse={"question_id": q["id"], "sens": "accepte", "valeurs": ["Senior"]})
    assert [l["nom"] for l in e.p["lignes"]] == ["Regina Senior"], e.p["lignes"]
    assert question_posee(e).get("type") != "variante", question_posee(e)


async def test_garde_oui_sans_mot_deux_choix(essai_de):
    """O5 : « oui » sans mot à deux candidats ne complète rien : l'article remis dans ``ajouter`` n'est pas refusé comme un doublon, il entre une fois."""
    e = await essai_de()
    await a_emporter(e)
    q = _doute_sans_article_dit(e, ["Margherita", "Regina"])
    r = await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"}, ajouter=[{"article": "margherita", "quantite": 1}])
    assert "article_deja_en_question" not in json.dumps(r, default=str), r
    assert [(l["nom"], l["quantite"]) for l in e.p["lignes"]] == [("Margherita", 1)], e.p["lignes"]


async def test_hesitation_inchangee(essai_de):
    """O6 (voisin, vert d'avance) : un doute sur un article dit avec UN seul candidat : « oui » vaut ce candidat."""
    e = await essai_de()
    await a_emporter(e)
    tour = int(e.fiche_de_l_appel.get(CS.CLE_DU_TOUR) or 0)
    q = porte._question_de(Resultat("AMBIGU", {"candidats": ["Margherita"], RQ.CLE_ARTICLE_DIT: {"article": "margherita", "quantite": 1}}, ""), 9, tour)
    CONV.poser_question(e.p, q)
    RQ.ouvrir(e.p, q)
    await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    assert [(l["nom"], l["quantite"]) for l in e.p["lignes"]] == [("Margherita", 1)], e.p["lignes"]


async def test_deux_oui_de_suite_rien_ne_bouge(essai_de):
    """O7 : deux « oui » sans valeur de suite : deux fois le même fait, aucun compteur, le panier ne bouge pas, la question reste ouverte."""
    e, q = await _taille_en_question(essai_de)
    avant = copy.deepcopy(e.p["lignes"])
    for _ in range(2):
        r = await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
        assert _le_fait(r) == {"raison": "choix_manquant", "question": q["id"], "choix": TAILLES}, r
        assert e.p["lignes"] == avant and question_posee(e).get("id") == q["id"]


async def test_variante_nee_porte_ses_choix(essai_de):
    """O8 : la question de taille naît avec ses tailles dans ``choix`` (les ``options`` de la question du moteur, rien d'autre)."""
    _, q = await _taille_en_question(essai_de)
    assert q["choix"] == TAILLES, q
    faits = {"question": {"type": "declinaison", "nom": "taille", "options": ["Normale", "Grande"]}, "article": "Margherita"}
    ne = porte._question_de(Resultat("CHOIX_OBLIGATOIRE", faits, ""), 1, 1)
    assert ne is not None and ne["type"] == "variante" and ne["choix"] == ["Normale", "Grande"], ne


async def test_oui_entre_deux_candidats(essai_de):
    """O9 : un doute à candidats sans article dit : « oui » n'ajoute rien, le fait est rendu avec les candidats, la question reste posée."""
    e = await essai_de()
    await a_emporter(e)
    q = _doute_sans_article_dit(e, ["Margherita", "Regina"])
    r = await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    assert e.p["lignes"] == [], e.p["lignes"]
    assert _le_fait(r) == {"raison": "choix_manquant", "question": q["id"], "choix": ["Margherita", "Regina"]}, r
    assert (question_posee(e).get("type"), question_posee(e).get("choix")) == ("ambiguite", q["choix"]), question_posee(e)  # le registre la renumérote en la reposant
