"""[.mark] Plan final Partie 1, lot 9b, points (a), (b), (c) de l'audit de 9a (décisions du coordinateur, 29/11 : « textes au modèle jamais ambigus ») : chaque case de
la lecture de la commande dit au modèle ce qui y va, et ce qui n'y va pas.

- ``a_eviter`` reçoit une description (elle n'en avait aucune) : un ingrédient ou un allergène à éviter ; un régime de la liste n'y va jamais ;
- ``regime`` : une valeur de sa liste va dans ``regime``, jamais dans ``a_eviter`` ;
- ``contient`` : jamais avec ``article`` (les deux remplis : le fait ``cases_incompatibles``).

Client « Une pizza sans porc ? » / le modèle remplit ``regime`` = sans porc, pas ``a_eviter`` = porc. La version 6 (figée) ne change pas.
"""

from __future__ import annotations

from api.services.gabarits.restauration import textes as TX


def _cases(gabarit_version: int | None = None) -> dict:
    return TX.outil("commande", "lire", gabarit_version=gabarit_version)["parameters"]["properties"]


def test_a_eviter_dit_ce_qui_y_va_et_renvoie_le_regime_a_sa_case():
    description = _cases()["a_eviter"].get("description") or ""
    assert "ingrédient" in description and "allergène" in description, description
    assert "regime" in description, description


def test_regime_dit_qu_une_valeur_de_sa_liste_ne_va_jamais_dans_a_eviter():
    assert "a_eviter" in _cases()["regime"]["description"]


def test_contient_dit_qu_il_ne_va_jamais_avec_article():
    assert "article" in _cases()["contient"]["description"]


def test_la_version_6_est_figee():
    assert "description" not in _cases(gabarit_version=6)["a_eviter"]
