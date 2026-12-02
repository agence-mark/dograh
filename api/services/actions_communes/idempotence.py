"""[.mark] L'idempotence d'une fiche (chantier Partie 1, lot 3 ; E11, M17, M37).

Une fiche rejouée à l'identique dans le même tour ne change rien (``deja_fait``). Au tour suivant, la fiche de la COMMANDE qui ajoute et que le tour d'avant a déjà lue
n'est pas ajoutée tout de suite : le code la refuse avec ses articles en faits (``fiche_identique_au_tour_d_avant``, ``commande.porte``) et le modèle demande « un de plus ou le même ? » ;
la même redite ensuite (« un autre ») compte (règle légitime « deux lignes identiques s'additionnent », ``moteur._fusionner``). La clé porte le tour, l'opération et les arguments, jamais la
phrase du modèle (``a_dire`` change d'une passe à l'autre sans changer la fiche).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from api.services.actions_communes import conversation as CONV

CLES_SANS_EFFET = ("a_dire",)


def cle_d_idempotence(tour: Any, operation: str, arguments: dict[str, Any]) -> str:
    utiles = {k: v for k, v in (arguments or {}).items() if k not in CLES_SANS_EFFET}
    contenu = json.dumps([tour, operation, utiles], sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(contenu.encode()).hexdigest()[:24]


def deja_executee(memoire: dict[str, Any], cle: str) -> bool:
    """Vrai si cette clé a déjà été exécutée ; sinon la retient (une seule mémoire par appel, dans le panier)."""
    vues = CONV.de(memoire).setdefault("fiches_executees", [])
    if cle in vues:
        return True
    vues.append(cle)
    del vues[:-60]
    return False


def oublier_la_cle(memoire: dict[str, Any], cle: str, cases: dict[str, Any] | None = None, tour: Any = None) -> None:
    """D1-16 (audit complet de Pierre, point 16) : la fiche qui LÈVE n'a rien fait : sa clé (et celles de ses cases, si ``cases`` est donné) sort de la mémoire, la même fiche rejouée
    dans le même tour s'exécute au lieu d'être dite « déjà faite »."""
    vues = CONV.de(memoire).setdefault("fiches_executees", [])
    retirees = {cle, *(cle_de_la_case(tour, c, v) for c, v in (cases or {}).items())}
    vues[:] = [v for v in vues if v not in retirees]


def cle_de_la_case(tour: Any, case: str, valeur: Any) -> str:
    return cle_d_idempotence(tour, f"case:{case}", {case: valeur})


def case_deja_faite(memoire: dict[str, Any], tour: Any, case: str, valeur: Any) -> bool:
    """Clôture, lot B4 (M6, point 3) : la mémoire « déjà exécutée » tenue PAR CASE dans le tour. Après un refus partiel, la fiche refaite est
    différente (la case refusée en moins) : ses cases déjà faites ne sont pas refaites (avant : l'article ajouté deux fois, RC2 G33)."""
    return cle_de_la_case(tour, case, valeur) in (CONV.de(memoire).get("fiches_executees") or [])


def noter_les_cases(memoire: dict[str, Any], tour: Any, cases: dict[str, Any]) -> None:
    """Les cases exécutées de la fiche entrent à la mémoire du tour."""
    vues = CONV.de(memoire).setdefault("fiches_executees", [])
    for case, valeur in cases.items():
        cle = cle_de_la_case(tour, case, valeur)
        if cle not in vues:
            vues.append(cle)
    del vues[:-60]
