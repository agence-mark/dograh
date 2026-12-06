"""[.mark] Correctifs D2 (02/12), point 31 de l'audit complet de Pierre : « l'accueil renvoie vers des collègues absents ». Missions « prise de commande » seule : l'accueil
(``accueil.txt``) et sa reprise (``accueil_repris.txt``) citaient quand même les messages, la réclamation et la réservation.

Décision : le texte de l'accueil se compose d'après les ÉTAPES INSTALLÉES (une étape par mission cochée, ``gabarit.json`` / ``missions``) : une ligne du gabarit est
choisie par le code selon ce qui est installé, jamais une phrase inventée ; une ligne dont l'étape manque disparaît. Toutes les missions : texte identique à celui d'avant.

Lecteurs inventoriés (``git grep valeurs_des_trous``) : ``installation._preparer`` (installation), ``diffusion.valeurs_des_trous_de_l_application`` (diffusion et actualisation),
``textes/banc.py`` (le banc) ; tous passent par ``trous.valeurs_des_trous`` et ``trous.remplir``, seuls endroits changés.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from api.services.gabarits import formulaire as F
from api.services.gabarits import gabarit as G
from api.services.gabarits import styles as ST
from api.services.gabarits import trous as T

TOUTES = ["prise_de_commande", "prise_de_reservation", "suivi_reclamation_message", "renseignements"]
CITES_DES_ABSENTS = {
    "reservation": ("réservation", "reste de la place"),
    "service": ("message", "réclamation", "d'un appel précédent"),
}


def _rendu(missions: list[str], texte: str) -> str:
    g = G.charger()
    f = F.completer({"nom_etablissement": "Chez Neuf", "missions": missions, "style": "chaleureux", "prenom_assistante": "Léa", "type_d_etablissement": "pizzeria",
                     "adresse": {"commune": "Senlis"}, "services": ["emporter"]})
    valeurs = T.valeurs_des_trous(g.trous, f, ST.textes())
    return T.remplir(g.textes[texte].strip(), valeurs, trous=set(g.trous))


@pytest.mark.parametrize("texte", ["accueil", "accueil_repris"])
def test_missions_prise_de_commande_seule_le_prompt_ne_cite_ni_messages_ni_reservation(texte):
    dit = _rendu(["prise_de_commande"], texte)
    for mot in (*CITES_DES_ABSENTS["reservation"], *CITES_DES_ABSENTS["service"]):
        assert mot not in dit, (texte, mot)
    assert "outil de passage" in dit and "commande" in dit


@pytest.mark.parametrize("texte", ["accueil", "accueil_repris"])
def test_missions_reservation_seule_le_prompt_ne_cite_ni_commande_a_confier_ni_messages(texte):
    dit = _rendu(["prise_de_reservation"], texte)
    for mot in CITES_DES_ABSENTS["service"]:
        assert mot not in dit, (texte, mot)
    assert "réservation" in dit


@pytest.mark.parametrize("texte", ["accueil", "accueil_repris"])
def test_renseignements_seuls_aucun_passage_n_est_cite(texte):
    dit = _rendu(["renseignements"], texte)
    assert "outil de passage" not in dit and "réservation" not in dit and "message" not in dit.replace("jamais de collègue", ""), dit


@pytest.mark.parametrize("texte", ["accueil", "accueil_repris"])
def test_temoin_toutes_les_missions_le_prompt_cite_tout_comme_avant(texte):
    dit = _rendu(TOUTES, texte)
    if texte == "accueil":
        assert ("Une commande, une réservation, changer ou annuler une commande d'un appel précédent, où en est une commande d'un appel précédent, une réclamation ou un message, "
                "même au milieu d'une phrase : ta réponse est uniquement l'appel de l'outil de passage de ce collègue, avec sa demande en une phrase et ce qu'elle a déjà dit. "
                "Tu ne prends jamais toi-même une commande ni une réservation.") in dit
        assert "tu la confies au collègue des messages." in dit and "c'est un message." in dit and "c'est une réservation, sans rien dire de la place toi-même." in dit
        assert "L'outil de passage ne répond pas" in dit and "Plusieurs demandes : tu confies la première" in dit
    else:
        assert "(commande, réservation, changer ou annuler une commande d'un appel précédent, où en est une commande d'un appel précédent, réclamation, message)" in dit
        assert "le service, pour laisser un message à l'équipe" in dit and "Une commande ou une réservation de cet appel commencée sans être finie" in dit


@pytest.mark.parametrize("missions", [["prise_de_commande"], ["prise_de_reservation"], ["renseignements"], TOUTES])
@pytest.mark.parametrize("texte", ["accueil", "accueil_repris"])
def test_aucun_trou_ni_ligne_vide_en_trop_dans_le_prompt_compose(missions, texte):
    dit = _rendu(missions, texte)
    assert "\n\n\n" not in dit and "- \n" not in dit and "{{trou" not in dit
    assert not set(T.noms_cites(dit)) & set(G.charger().trous), "un trou du gabarit est resté ouvert"


def test_les_etapes_des_missions_du_texte_sont_celles_du_gabarit():
    g = json.loads((Path(G.__file__).parent / "restauration" / "gabarit.json").read_text(encoding="utf-8"))["missions"]
    assert {m: v["etape"] for m, v in g.items() if v["etape"] not in (None, "accueil")} == T.ETAPE_DE_LA_MISSION  # « accueil » est l'étape principale, toujours installée
