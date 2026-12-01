"""[.mark] Chantier Partie 1, lot 6 (E22, A27, S02 ; D61 point 7) : la note de la commande, composée sans rien écraser.

Recopie de la règle prouvée au banc (``banc-b12/commande_b12.py`` ``composer_la_note_de_commande``) : les notes de la fiche (la note de toute la
commande, la consigne pour le livreur), puis l'allergie et la consigne notées par le greffier quand elles n'y sont pas déjà. Une allergie notée
n'est jamais perdue (n8). Propre à la commande : la réservation n'a pas de note de commande.
"""

from __future__ import annotations

from typing import Any

from api.services.actions_communes.forme import norm

AUCUNE = "aucune"
FORMES_AUCUNE = frozenset({AUCUNE, "aucun", "aucune allergie", "aucunes allergies", "pas d allergie", "pas d allergies", "sans allergie"})  # D5 : la seule liste (après ``norm`` : sans accent, sans ponctuation)
TAILLE = 300  # la taille de la note envoyée avec la commande
ENTETES = {"allergie": "Allergie : ", "consigne_livreur": "Pour le livreur : "}


def est_aucune(texte: Any) -> bool:
    """T78, D5 : « aucune », « aucune allergie », « pas d'allergie »… (allergie ou consigne) n'est rien à noter ; la seule règle, pour la note, la réunion des allergies, la brique de l'allergie
    et la consigne du livreur. Une vraie allergie, même dite avec « aucune » (« aucune, sauf noix »), n'est pas dans la liste."""
    return norm(str(texte or "").replace("’", "'")) in FORMES_AUCUNE  # « d’allergie » (apostrophe courbe) : norm retire le caractère non ASCII


def composer_la_note_de_commande(notes_fiche: list[dict[str, Any]], notes_greffier: dict[str, Any] | None) -> str | None:
    """E22 : l'allergie notée par le greffier OUVRE la note, toujours avec son en-tête, même si son mot figure déjà dans une autre note (« sans noix »
    est une préférence, pas une allergie) ; puis les notes de la fiche, puis la consigne du greffier si elle n'y est pas déjà. La coupe à la taille de
    la note (``TAILLE``) porte sur ce qui suit l'allergie, jamais sur elle (lot 19, D23, note de Pierre du 20/11). Rien n'est écrasé."""
    greffier = notes_greffier or {}
    allergie = str(greffier.get("allergie") or "").strip()
    tete = ENTETES["allergie"] + allergie if allergie and not est_aucune(allergie) else None
    parts = [str(n["texte"]) for n in notes_fiche if str(n.get("texte") or "").strip()]
    consigne = str(greffier.get("consigne_livreur") or "").strip()
    if consigne and not est_aucune(consigne) and not any(norm(consigne) in norm(p) for p in parts):
        parts.append(ENTETES["consigne_livreur"] + consigne)
    reste = " ; ".join(parts)
    if tete is None:
        return reste[:TAILLE] or None
    return (tete + (" ; " + reste if reste else ""))[: max(TAILLE, len(tete))]


def separer_l_allergie(note: str | None) -> tuple[str | None, str | None]:
    """10B-c (second audit de Pierre, points 3 et 8) : la note d'une commande déjà écrite, séparée en ``(l'allergie, le reste)`` : l'allergie ouvre la note (``ENTETES``) et va
    jusqu'au premier « ; ». Rien d'une allergie : ``(None, la note)``."""
    texte = str(note or "").strip()
    avant, entete, suite = texte.partition(ENTETES["allergie"])
    if avant or not entete:  # l'en-tête écrit par le code ouvre la note, ou il n'y a pas d'allergie
        return None, texte or None
    allergie, _, reste = suite.partition(" ; ")
    return allergie.strip() or None, reste.strip() or None


def reunir_les_allergies(dite: str | None, reprise: str | None) -> str | None:
    """L'allergie notée dans cet appel et celle que la commande reprise portait : jamais l'une à la place de l'autre ; une allergie qui contient déjà l'autre est seule gardée."""
    nouvelle, ancienne = str(dite or "").strip(), str(reprise or "").strip()
    if est_aucune(nouvelle):
        nouvelle = ""
    if est_aucune(ancienne):  # 10B-d (G1) : « aucune » n'est une allergie d'où qu'elle vienne (le greffier l'écrit aussi dans la fiche de l'appel, lue ici comme « reprise »)
        ancienne = ""
    if not nouvelle or (ancienne and norm(nouvelle) in norm(ancienne)):
        return ancienne or None
    if not ancienne or norm(ancienne) in norm(nouvelle):
        return nouvelle
    return f"{ancienne}, {nouvelle}"
