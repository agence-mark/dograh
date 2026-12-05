"""[.mark] La lecture de la commande (chantier Partie 1, lot 2, étape 3 ; E16) : un seul outil pour tout ce qui se lit, qui n'écrit JAMAIS rien.

Règle nommée ``lecture_sur_une_copie`` : chaque lecture s'exécute sur une copie profonde du panier ; le panier de l'appel est rendu identique
(une fonction de lecture du moteur qui tiendrait un compteur, comme ``remises_disponibles``, ne change donc rien). ``vider_le_panier`` n'est plus
caché dans la lecture (A26, S7) : c'est une case de la fiche.

Chaque sujet de la liste fermée de la version finale a sa fonction ; « autre » (E27) rend ce qui se lit, sans rien deviner.
"""

from __future__ import annotations

import copy
from typing import Any

from api.services.actions_communes.enveloppe import Enveloppe
from api.services.commande import moteur
from api.services.commande.resultat import Resultat

SUJETS_DU_PANIER = ("panier", "frais")
SUJETS_DE_LA_CARTE = ("carte", "article", "allergenes")
SUJETS_PRATIQUES = ("horaires", "paiement", "acces")


def lecture_sur_une_copie(p: dict[str, Any]) -> dict[str, Any]:
    """La copie sur laquelle une lecture s'exécute : jamais le panier de l'appel (E16)."""
    return copy.deepcopy(p)


CASES_DE_RECHERCHE = ("a_eviter", "contient", "regime", "la_liste")  # lot 9b : une case remplie dit la question ; sans elles (ni article), la carte se lit


def cases_de_la_lecture(arguments: dict[str, Any]) -> dict[str, Any]:
    """Lot 9b : les cases de la lecture telles que le modèle les a remplies (texte nettoyé de ses blancs, ``la_liste`` vraie seulement si elle l'est) ; aucun mot n'en est lu."""
    def texte(cle: str) -> str | None:
        return str(arguments.get(cle) or "").strip() or None

    return {"article": texte("article"), "a_eviter": texte("a_eviter"), "contient": texte("contient"), "rubrique": texte("rubrique"), "regime": texte("regime"),
            "la_liste": arguments.get("la_liste") is True, "conseil": arguments.get("conseil") is True}


async def _resultat_de_la_lecture(source: Any, copie: dict[str, Any], regles: Any, sujet: str, cases: dict[str, Any], appel_id: str | None):
    if sujet in SUJETS_DU_PANIER:
        return await moteur.voir_commande(source, copie, regles)
    if sujet in SUJETS_DE_LA_CARTE:
        if cases["conseil"]:  # CO-2 : la case ``conseil`` (L4-9) ; le métier répond, le moteur n'a que le crochet
            conseiller = moteur.METIER.conseiller
            if conseiller is None:
                return Resultat("INDISPONIBLE", {}, "")
            return await conseiller(source, copie, regles, rubrique=cases["rubrique"], a_eviter=cases["a_eviter"],
                                    autres=[c for c in ("article", "contient", "regime", "la_liste") if cases[c]])
        if not cases["article"] and not any(cases[c] for c in CASES_DE_RECHERCHE) and (sujet == "carte" or cases["rubrique"]):
            return await moteur.voir_la_carte(source, copie, regles, rubrique=cases["rubrique"])  # « carte » ou une rubrique seule : ses rubriques, jamais une erreur
        voir = moteur.METIER.voir_un_article
        if voir is None:
            return Resultat("INDISPONIBLE", {}, "")  # aucun module de métier n'a branché la lecture d'un article
        return await voir(source, copie, regles, cases["article"], cases["a_eviter"], contient=cases["contient"], rubrique=cases["rubrique"], regime=cases["regime"],
                          la_liste=cases["la_liste"])
    if sujet == "delai":
        return await moteur.heure_annoncee(source, copie, regles, None)
    if sujet == "offres":
        r = await moteur.remises_disponibles(source, copie, regles, demande=True, presse=False, refus=False, appel_id=appel_id)
        # lot 11 (conversation FOR2-B) : les formules sont des offres de la carte ; rendues avec les remises, jamais « rien » quand la carte en a
        formules = await source.formules_de_la_carte()
        return Resultat(r.statut, {**r.faits, "formules": formules}, r.suggestion, r.manque) if formules else r
    if sujet in SUJETS_PRATIQUES:
        return await moteur.etat_ouverture(source, copie, regles, None) if sujet == "horaires" else None
    return None


async def lire(source: Any, p: dict[str, Any], regles: Any, arguments: dict[str, Any], appel_id: str | None = None) -> dict[str, Any]:
    """Lit ``sujet`` (et les cases de la carte : l'article, ce qu'elle doit éviter, ce qu'elle veut dedans, la rubrique, le régime, la liste) sans rien changer ; rend
    l'enveloppe, statut ``LU`` (ou ``INTROUVABLE``)."""
    sujet = str(arguments.get("sujet") or "").strip()
    copie = lecture_sur_une_copie(p)
    from api.services.actions_communes import journal_du_dit as J

    avant = copy.deepcopy(J._lu(p))  # le journal à la copie : une fiche peut y écrire pendant que la lecture dure
    r = await _resultat_de_la_lecture(source, copie, regles, sujet, cases_de_la_lecture(arguments), appel_id)
    # B5 (D11) : seul le journal de ce qui est dit revient au panier de l'appel (de la tenue, pas une donnée de la commande) : ce que la lecture a
    # rendu au modèle (ce qui est servi avec) n'est pas redit par le code à l'ajout
    J.reprendre(p, copie, avant)
    if r is None:
        return Enveloppe("INTROUVABLE", resultats=[{"operation": "lire", "sujet": sujet}], faits={"sujet": sujet}, raison="rien_a_faire").vers_json()
    faits = {k: v for k, v in (r.faits or {}).items() if k != "panier"}
    consigne = faits.pop("a_faire", None)  # ce que le module propose au modèle (une information que la fiche ne donne pas) : une consigne, pas un fait
    statut = "INTROUVABLE" if r.statut == "INTROUVABLE" else "LU"  # tout autre statut se lit ; ses faits (``manque``, ``cases_incompatibles``) restent dans ``faits``
    retour = Enveloppe(statut, resultats=[{"operation": "lire", "sujet": sujet, "statut_du_module": r.statut}], faits=faits, a_faire=consigne).vers_json()
    # PRX5, C6 n° 11 (décision d'Evan 25/11 9 h 30) : le prix lu est un fait (``prix``) que le modèle dit avec ses mots ; la barrière des chiffres le laisse passer, un autre est retenu
    return retour
