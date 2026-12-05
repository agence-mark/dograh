"""[.mark] Plan final Partie 1, lot 9a (E9a-1, E9a-2) : le contrat de l'outil ``lire`` de la commande porte les cases de la lecture.

Décision d'Evan du 29/11 (fiche du lot 9, § 2) : ``contient``, ``rubrique``, ``regime`` et ``la_liste`` s'ajoutent après ``a_eviter`` (qui garde le sens « sans »), aucune
n'est requise, aucune case ``sans``. Elles se déclarent dans ``ecarts_v7.json`` (``cases_ajoutees``) ; ``7.json`` en est la dérivation. Le ``lire`` de la réservation et le contrat 6 ne bougent pas.
"""

from __future__ import annotations

import json

from api.services.commande import contrat as K
from api.services.gabarits.restauration import textes as TX

CASES_AJOUTEES = ("contient", "rubrique", "regime", "la_liste")


def _lire(etape: str, **kw) -> dict:
    return TX.outil(etape, "lire", **kw)


def test_lire_de_la_commande_porte_les_quatre_cases_apres_a_eviter():
    """E9a-1 : l'ordre est celui de la fiche, ``sujet`` seul est requis, aucune case ``sans``."""
    schema = _lire("commande")["parameters"]
    assert list(schema["properties"]) == ["sujet", "article", "a_eviter", *CASES_AJOUTEES, "conseil"]  # écart v7 M2-conseil (L4-9, CO-2, fiche temps d'attente et conseil) : la case ``conseil`` s'ajoute après la_liste
    assert schema["required"] == ["sujet"]
    assert "sans" not in schema["properties"]
    assert schema["properties"]["la_liste"]["type"] == "boolean"
    for nom in ("contient", "rubrique", "regime"):
        assert schema["properties"][nom]["type"] == "string"
    for nom in CASES_AJOUTEES:
        assert schema["properties"][nom]["description"].strip(), nom


def test_les_cases_ajoutees_sont_declarees_dans_les_ecarts_de_la_v7():
    """Les quatre cases ne se déclarent qu'à un endroit : ``cases_ajoutees`` ; aucun « ecart » de texte n'est ajouté (``test_p1f_lot5_gabarit`` l'exige)."""
    ecarts = json.loads((TX.DOSSIER / TX.TEMOIN / "banc" / "ecarts_v7.json").read_text(encoding="utf-8"))
    ajoutees = {a["case"]: a for a in ecarts["cases_ajoutees"]}
    assert set(CASES_AJOUTEES) <= set(ajoutees)
    assert all(ajoutees[c]["quand"] == ["sujet", "article", "a_eviter"] and ajoutees[c]["apres"] == "a_eviter" for c in CASES_AJOUTEES)


def test_le_connecteur_declare_les_memes_cases_toutes_facultatives():
    parametres = K.parametres_de_la_lecture()
    assert [p.nom for p in parametres] == ["sujet", "article", "a_eviter", *CASES_AJOUTEES, "conseil"]  # écart v7 M2-conseil (L4-9, CO-2, fiche temps d'attente et conseil) : la case ``conseil`` s'ajoute après la_liste
    assert [p.nom for p in parametres if p.obligatoire] == ["sujet"]


def test_le_lire_de_la_reservation_est_inchange():
    """E9a-2 : ni ``article``, ni ``a_eviter``, ni les quatre cases dans la réservation."""
    assert list(_lire("reservation")["parameters"]["properties"]) == ["sujet", "jour", "personnes"]


def test_le_contrat_6_ne_porte_aucune_des_cases():
    """Une version figée n'est jamais réécrite (I-12)."""
    assert list(_lire("commande", gabarit_version=6)["parameters"]["properties"]) == ["sujet", "article", "a_eviter"]
