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


def _morceaux(texte: Any) -> list[tuple[str, tuple[str, ...]]]:
    """C1-c (point 1 de Pierre, piège 33) : un texte libre en éléments ``(texte tel que dit, ses mots entiers)``, coupé à « , », « ; », au retour à la ligne et au mot « et ». Jamais
    d'inclusion de texte : « lait » est dans « lait de soja », mais ce n'est pas le même élément."""
    sortie = []
    for bloc in str(texte or "").lower().replace(",", ";").replace("\n", ";").split(";"):
        groupe: list[str] = []
        for mot in [*bloc.split(), "et"]:  # le « et » final ferme le dernier groupe
            if mot != "et":
                groupe.append(mot)
                continue
            dit = " ".join(groupe)
            mots = tuple(norm(dit.replace("œ", "oe")).split())
            if mots:
                sortie.append((dit, mots))
            groupe = []
    return sortie


def deja_dit(candidat: Any, *textes: Any) -> bool:
    """LA seule comparaison des textes libres d'une allergie, d'un retrait ou d'une consigne : vrai quand chaque élément du ``candidat`` est, mot pour mot, un élément de l'un des
    ``textes``. Dans le doute (un mot commun seulement), faux : les deux sont gardés."""
    connus = {mots for texte in textes for _, mots in _morceaux(texte)}
    voulus = [mots for _, mots in _morceaux(candidat)]
    return bool(voulus) and all(mots in connus for mots in voulus)


def elements_nouveaux(candidat: Any, *textes: Any) -> str:
    """DS-3 (INV-11) : les éléments du ``candidat`` que AUCUN des ``textes`` ne dit déjà (mots entiers, comme ``deja_dit`` : « noix » ne dit pas « fruits à coque »), mis en
    minuscules, et pour le reste tels que dits (accents et mots gardés), sans doublon, réunis par « , » ; jamais coupés (aucune borne de longueur : la marque d'alerte en garde
    le texte entier). Vide quand tout est déjà dit, et aussi quand le candidat est vide ou « aucune ». Pour un candidat qui a au moins un élément et n'est pas « aucune »,
    ceci est vide exactement quand ``deja_dit(candidat, *textes)`` est vrai ; un candidat vide ou « aucune » donne vide alors que ``deja_dit`` est faux (F28, faibles du lot 3)."""
    if est_aucune(candidat):
        return ""
    connus = {mots for texte in textes for _, mots in _morceaux(texte)}
    vus: set[tuple[str, ...]] = set()
    neufs = []
    for dit, mots in _morceaux(candidat):
        if mots not in connus and mots not in vus:
            vus.add(mots)
            neufs.append(dit)
    return ", ".join(neufs)


def ajouter_une_fois(ligne: dict[str, Any], note: str, taille: int) -> None:
    """La note d'une ligne reçoit ``note`` une fois (``deja_dit``), à la suite de ce qu'elle porte, bornée à ``taille``."""
    if note and not deja_dit(note, ligne.get("note")):
        ligne["note"] = (f"{ligne['note']} ; {note}" if ligne.get("note") else note)[:taille]


def composer_la_note_de_commande(notes_fiche: list[dict[str, Any]], notes_greffier: dict[str, Any] | None) -> str | None:
    """E22 : l'allergie notée par le greffier OUVRE la note, toujours avec son en-tête, même si son mot figure déjà dans une autre note (« sans noix »
    est une préférence, pas une allergie) ; puis les notes de la fiche, puis la consigne du greffier si elle n'y est pas déjà. La coupe à la taille de
    la note (``TAILLE``) porte sur ce qui suit l'allergie, jamais sur elle (lot 19, D23, note de Pierre du 20/11). Rien n'est écrasé."""
    greffier = notes_greffier or {}
    allergie = str(greffier.get("allergie") or "").strip()
    tete = ENTETES["allergie"] + allergie if allergie and not est_aucune(allergie) else None
    parts = [str(n["texte"]) for n in notes_fiche if str(n.get("texte") or "").strip()]
    consigne = str(greffier.get("consigne_livreur") or "").strip()
    if consigne and not est_aucune(consigne) and not deja_dit(consigne, *parts):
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


def note_avec_l_allergie(note: str | None, allergie: str) -> str:
    """C1 (point 2 de Pierre) : la note d'une commande écrite, dont l'allergie (celle qui l'ouvre) devient ``allergie`` ; le reste de la note ne bouge pas. Même coupe que ``composer_la_note_de_commande``."""
    _, reste = separer_l_allergie(note)
    tete = ENTETES["allergie"] + allergie
    return (tete + (" ; " + reste if reste else ""))[: max(TAILLE, len(tete))]


def reunir_les_allergies(dite: str | None, reprise: str | None) -> str | None:
    """L'allergie notée dans cet appel et celle que la commande reprise portait : jamais l'une à la place de l'autre. Comparées élément par élément, mots entiers (``deja_dit``) :
    « lait » et « lait de soja » restent tous les deux ; un texte dont tous les éléments sont déjà dits n'est pas redit."""
    nouvelle, ancienne = str(dite or "").strip(), str(reprise or "").strip()
    if est_aucune(nouvelle):
        nouvelle = ""
    if est_aucune(ancienne):  # 10B-d (G1) : « aucune » n'est une allergie d'où qu'elle vienne (le greffier l'écrit aussi dans la fiche de l'appel, lue ici comme « reprise »)
        ancienne = ""
    if not nouvelle or deja_dit(nouvelle, ancienne):
        return ancienne or None
    if not ancienne or deja_dit(ancienne, nouvelle):
        return nouvelle
    connus = {mots for _, mots in _morceaux(ancienne)}
    neufs = [texte for texte, mots in _morceaux(nouvelle) if mots not in connus]
    return ", ".join([ancienne, *neufs])
