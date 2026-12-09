"""[.mark] Une seule voix, lot R3 (C) : le souffle ne dit une quantité que si elle est CERTAINE, sinon il se tait pour ce morceau.

Contrat : Labo-agent-vocal/plans/une-seule-voix/lot-e/2026-12-08-contrat-lot-r3.md, partie C. Source : relecture Fable du lot R2, 08/12.
La recherche est la source généreuse du lot E (``RETENU`` dès qu'un seul nom figure dans le texte) : la règle se prouve sans compter sur une recherche
stricte qui se tairait par chance.
"""

from __future__ import annotations

import pytest

from api.tests.mark.une_seule_voix.test_lot_e_souffle import (  # noqa: F401 -- la fixture est utilisée par son nom
    FauxClient,
    recherche_fausse,
)

CAS = [
    # C.1 : le nom entier d'abord (« 4 Fromages » porte son nombre)
    ("je voudrais quatre fromages", ["1 × 4 Fromages"]),
    ("quatre fromages", ["1 × 4 Fromages"]),
    ("deux quatre fromages", ["2 × 4 Fromages"]),
    ("une calzone, finalement quatre fromages", ["1 × 4 Fromages"]),
    # C.2 : chiffre non lu devant le plat (aucune amorce connue)
    ("oui deux regina", []),
    # lot R4 (D-17, Evan 09/12) : ces formules de commande sont lues, la quantité aussi
    ("alors deux regina", ["2 × Regina"]),
    ("on va prendre deux regina", ["2 × Regina"]),
    ("ce sera deux regina", ["2 × Regina"]),
    ("on prend 2 regina", ["2 × Regina"]),
    # relecture R4 : un nombre répété devant un plat qui porte ce nombre est une quantité, jamais « 1 × »
    ("quatre quatre fromages", ["4 × 4 Fromages"]),
    ("4 4 fromages", ["4 × 4 Fromages"]),
    # « un », « une » ne contredisent pas la quantité 1 par défaut
    ("je prendrais bien une calzone", ["1 × Calzone"]),
    # C.3 : deux quantités dans un morceau
    ("je prends deux minutes pour choisir une regina", []),
    ("2 regina pour 4 personnes", []),
    # C.4 : deux nombres qui se suivent, sans points de suspension ni correction
    ("euh deux trois regina", []),
    ("deux ou trois regina", []),
    ("deux… trois regina", ["3 × Regina"]),
    # ce qui reste lu
    ("deux regina", ["2 × Regina"]),
    ("deux regina en livraison au 12 rue de la République", ["2 × Regina"]),
]


@pytest.mark.parametrize("phrase,attendu", CAS)
async def test_c_quantite_sure_ou_rien(recherche_fausse, phrase, attendu):  # noqa: F811 -- fixture
    from api.services.commande import souffle

    assert await souffle._plats(FauxClient(), None, phrase, "livraison") == attendu


def test_c_aides_de_lecture():
    from api.services.commande.lecture import nombre_en_tete, nombre_en_trop, nombres_de

    assert nombre_en_tete("je voudrais 4 fromages") == (4, "4 fromages")
    assert nombre_en_tete("euh 2… 3 chemises") == (3, "3 chemises")
    assert nombre_en_tete("chemise") is None
    assert nombres_de("Coca 33 cl") == set()
    assert nombre_en_trop("oui 2 chemise", "Chemise", quantite_lue=False)
    assert not nombre_en_trop("bien une chemise", "Chemise", quantite_lue=False)
    assert nombre_en_trop("minutes pour choisir une chemise", "Chemise")
    assert not nombre_en_trop("4 fromages", "4 Fromages")


def test_c_decouper_reste_intact():
    from api.services.commande.lecture import decouper

    assert [(m.quantite, m.texte) for m in decouper("je voudrais quatre fromages")] == [(4, "fromages")]
