"""[.mark] Correctifs D2 (02/12), petits points P2 et P3 de l'audit rejoué : les lignes de l'accueil qui suivent les étapes installées (suite du point 31).

- P2 : la ligne « commencée sans être finie » de la reprise commence par une majuscule même quand la réservation est seule (« Une réservation de cet appel… »).
- P3 : la ligne « Jamais… » ne cite que ce que le restaurant prend (« commandé » si la commande est installée, « réservé » si la réservation l'est, les deux, ou « demandé »
  quand aucune ne l'est) ; un restaurant en « réservation seule » n'a ni la ligne du minimum de commande ni celle des paiements.
Toutes les missions : les lignes d'avant, mot pour mot.
"""

from __future__ import annotations

import pytest

from api.services.gabarits import formulaire as F
from api.services.gabarits import gabarit as G
from api.services.gabarits import styles as ST
from api.services.gabarits import trous as T

JAMAIS_DEBUT = "- Jamais un numéro de téléphone, jamais le nom d'un outil, d'une étape ou d'une case, jamais ce qu'a "


def _rendu(missions: list[str], texte: str) -> str:
    g = G.charger()
    f = F.completer({"nom_etablissement": "Chez Neuf", "missions": missions, "style": "chaleureux", "prenom_assistante": "Léa", "type_d_etablissement": "pizzeria",
                     "adresse": {"commune": "Senlis"}, "services": ["sur_place"]})
    valeurs = T.valeurs_des_trous(g.trous, f, ST.textes())
    return T.remplir(g.textes[texte].strip(), valeurs, trous=set(g.trous))


def _ligne_jamais(missions: list[str], texte: str) -> str:
    return next(ligne for ligne in _rendu(missions, texte).splitlines() if ligne.startswith(JAMAIS_DEBUT))


def test_p2_reprise_reservation_seule_la_ligne_commence_par_une_majuscule():
    dit = _rendu(["prise_de_reservation"], "accueil_repris")
    assert "\n- Une réservation de cet appel commencée sans être finie" in dit, dit
    assert "\n- une réservation" not in dit


def test_p2_temoin_commande_et_reservation_la_ligne_d_avant():
    assert "\n- Une commande ou une réservation de cet appel commencée sans être finie" in _rendu(["prise_de_commande", "prise_de_reservation"], "accueil_repris")


@pytest.mark.parametrize("texte", ["accueil", "accueil_repris", "reservation"])
def test_p3_reservation_seule_la_ligne_jamais_ne_cite_pas_la_commande(texte):
    ligne = _ligne_jamais(["prise_de_reservation"], texte)
    assert ligne.startswith(JAMAIS_DEBUT + "réservé quelqu'un d'autre"), ligne
    assert "commandé" not in ligne


@pytest.mark.parametrize("texte", ["accueil", "accueil_repris", "commande"])
def test_p3_commande_seule_la_ligne_jamais_ne_cite_pas_la_reservation(texte):
    ligne = _ligne_jamais(["prise_de_commande"], texte)
    assert ligne.startswith(JAMAIS_DEBUT + "commandé quelqu'un d'autre"), ligne
    assert "réservé" not in ligne


@pytest.mark.parametrize("texte", ["accueil", "accueil_repris", "service"])
def test_p3_aucune_des_deux_la_ligne_jamais_dit_demande(texte):
    ligne = _ligne_jamais(["suivi_reclamation_message"], texte)
    assert ligne.startswith(JAMAIS_DEBUT + "demandé quelqu'un d'autre"), ligne


@pytest.mark.parametrize("texte", ["accueil", "accueil_repris", "commande", "reservation", "service"])
def test_p3_temoin_les_deux_la_ligne_est_celle_d_avant(texte):
    assert _ligne_jamais(["prise_de_commande", "prise_de_reservation"], texte).startswith(JAMAIS_DEBUT + "commandé ou réservé quelqu'un d'autre")


@pytest.mark.parametrize("texte", ["accueil", "accueil_repris"])
def test_p3_reservation_seule_ni_minimum_de_commande_ni_paiements(texte):
    dit = _rendu(["prise_de_reservation"], texte)
    assert "Minimum de commande" not in dit and "On règle" not in dit, dit


@pytest.mark.parametrize("texte", ["accueil", "accueil_repris"])
def test_p3_temoin_avec_la_commande_minimum_et_paiements_sont_la(texte):
    dit = _rendu(["prise_de_commande"], texte)
    assert "Minimum de commande : {{commande_minimum}}." in dit
    if texte == "accueil":
        assert "- On règle {{commande_paiements_acceptes}}, au retrait ou à la livraison ; aucun paiement ne se prend au téléphone." in dit
