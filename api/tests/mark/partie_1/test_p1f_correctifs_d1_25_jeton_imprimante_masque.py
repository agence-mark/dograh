"""[.mark] Correctifs D1 (02/12), point 25 de l'audit complet de Pierre : le jeton de l'imprimante ne sort jamais en clair d'un journal d'accès.

Le jeton est la seule garde de la route de l'imprimante (``/restauration/imprimante/<jeton>``) : qui lit une ligne d'accès peut interroger la route.
Ex. ligne d'accès « GET /api/v1/restauration/imprimante/<jeton>?token=<numéro> » : avant, le jeton est lisible ; après, ``***``.
"""

from __future__ import annotations

import logging

from api.utils.masque_des_journaux import MasquerLeJetonDuFlux, masquer_jeton_du_flux, masquer_l_exception

JETON = "Zk3v9QmXr2LpA7sTnW5yBcD8eFgHjK1uVoI4aNxMq0E"


def _ligne_d_acces(chemin: str) -> str:
    """Une ligne d'accès d'uvicorn, passée par le filtre posé sur ``uvicorn.access``."""
    enregistrement = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d', ("10.0.0.1:5000", "GET", chemin, "1.1", 200), None)
    assert MasquerLeJetonDuFlux().filter(enregistrement)
    return enregistrement.getMessage()


def test_le_jeton_de_l_imprimante_sort_masque_d_une_ligne_d_acces():
    for verbe in ("GET", "POST", "DELETE"):
        ligne = _ligne_d_acces(f"/api/v1/restauration/imprimante/{JETON}?type=text%2Fplain&token=abc")
        assert JETON not in ligne and "/restauration/imprimante/***" in ligne, (verbe, ligne)
    assert JETON not in masquer_jeton_du_flux(f"POST /api/v1/restauration/imprimante/{JETON} HTTP/1.1")


def test_temoin_les_autres_chemins_restent_lisibles():
    ligne = _ligne_d_acces("/api/v1/restauration/commandes?limit=20")
    assert "/restauration/commandes?limit=20" in ligne


def test_le_jeton_dans_le_texte_d_une_exception_sort_masque():
    """Reprise de l'audit : une exception (client HTTP, base) qui cite l'adresse de l'imprimante ne livre pas le jeton dans la pile du journal."""
    try:
        raise RuntimeError(f"404 Not Found for url: https://exemple.fr/api/v1/restauration/imprimante/{JETON}?type=text%2Fplain")
    except RuntimeError as erreur:
        texte = masquer_l_exception(type(erreur), erreur, erreur.__traceback__)
    # R-EV6 (04/12) : le message de l'erreur ne sort plus du tout (type et pile seuls) ; le jeton n'y est donc jamais.
    assert JETON not in texte and "RuntimeError" in texte and "Not Found" not in texte, texte
