"""[.mark] Chantier Partie 1, lot 6 : la barrière des chiffres sur toute phrase libre du modèle (B10 point 3, B11 point 4, B12 décision 1).

Le modèle ne dit que les chiffres des faits que le code lui donne (les prix D33, C6 n° 11) ; le code ne dit lui-même que ses phrases réglées (le total, le numéro, le rendu, C6).
Une phrase du modèle (``a_dire`` comprise) qui porte un autre chiffre n'est jamais dite : elle est retenue et le modèle repasse, avec dans l'état ``RAPPEL_DU_CHIFFRE`` (C6 n° 12 :
« ne dis que les chiffres des faits »). Règle de VALEUR, jamais de sens. Trois exemptions, chacune une règle nommée :

- les mots du code de remise de la même fiche (B10 point 3) : « le code VINGT » n'est pas un prix ;
- les valeurs que portent les faits du retour de CE tour (``valeurs_des_faits`` : montants, heures, quantités) : le code les donne au modèle, il peut les dire ;
- une valeur qu'elle a dite pendant l'appel (B12, ``valeur_dite_par_elle``, la SEULE fonction « elle l'a dit », D57) : de l'argent seulement si elle
  l'a dit en argent (« un billet de cinquante » couvre « cinquante euros » ; « deux reines » ne couvre jamais « deux euros ») ; un nombre, sous
  n'importe quel genre (« vers vingt heures » couvre « 20 heures »).

``sans_balisage`` (B10 point 4) : une phrase dite n'a ni balise, ni astérisque, ni retour à la ligne.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from api.services.actions_communes.forme import (
    CASE_D_UN_NOMBRE,
    CASE_DE_L_ARGENT,
    DIZAINES,
    SEPARATEUR,
    UNITES,
    lecture_a_virgule_decimale,
    norm,
    valeur_dite_par_elle,
    valeurs,
    valeurs_et_places,
)

RAPPEL_DU_CHIFFRE = (
    "- Ta réponse précédente portait un chiffre qui n'est dans aucun fait du retour : elle n'a pas été dite, et rien n'est changé. Ne dis que les chiffres des faits, tels quels."
)
CHIFFRE = re.compile(r"\d|€|\beuros?\b|centimes?", re.I)


def a_un_chiffre(texte: Any) -> bool:
    return bool(CHIFFRE.search(str(texte or "")))


# P1 : les valeurs que le CODE dit (une heure, une durée, un prix, un pourcentage) : dites en lettres elles sont retenues comme en chiffres. Un compte d'articles en lettres
# (« vos deux articles ») reste dit : le banc l'a prouvé tel quel (égalité banc et fork, L06-41) et le code répète les quantités à la relecture.
UNITES_QUE_LE_CODE_DIT = frozenset({"heure", "heures", "h", "minute", "minutes", "seconde", "secondes"})
_DUREE_EN_MOTS = re.compile(r"(?<![a-z0-9])(?:(?:un|le|trois)\s+quarts?\s+d\s*heure|demi\s*heure|une?\s+(?:heure|minute|seconde)s?)(?![a-z0-9])")
_POURCENTAGE = re.compile(r"(?<!\w)pour\s*cent(?!\w)|%", re.I)

# TA-10 (fiche du temps d'attente, 01/12) : les durées dites en mots et leurs minutes, la SEULE table (piège 9), écrite sous la forme de ``forme.norm``.
# Une durée passe quand ses minutes sont une valeur des faits du tour (règle de VALEUR, comme les autres) : « trois quarts d'heure » avec 45.
DUREES_EN_MOTS = {"un quart d heure": 15, "une demi heure": 30, "demi heure": 30, "trois quarts d heure": 45,
                  "une heure": 60, "une heure et quart": 75, "une heure et demie": 90}
# Lue mot à mot (apostrophes droite et typographique, traits d'union : des séparateurs ; chaque mot sous ``norm``), la plus longue d'abord :
# « une heure et demie » non couverte n'est jamais avalée par « une heure » couverte.
_DUREES_PAR_LONGUEUR = sorted(((cle.split(), minutes) for cle, minutes in DUREES_EN_MOTS.items()), key=lambda d: -len(d[0]))
_SEPARATEURS_DE_MOTS = str.maketrans({c: " " for c in "'’-"})


# Deuxième audit de L4-1, décision du coordinateur (04/12 14 h, « liste blanche ») : une durée en mots n'est couverte que dans une FORME SÛRE :
# (1) elle ouvre la phrase, ou suit un mot de durée de ``_AVANT_UNE_DUREE`` ; (2) elle finit la phrase, porte une ponctuation, ou est suivie d'un mot
# de ``_APRES_UNE_DUREE`` ; d'un tenant (une ponctuation la coupe). Ex. fait 60 : « Nous fermons à une heure du matin. » reste retenue.
# Troisième audit, « règle stricte » (04/12 14 h 3x) : une fois les durées couvertes retirées, il ne reste dans TOUTE la réponse aucun autre mot de
# nombre (``_MOTS_DE_NOMBRE``, « un » et « une » compris) ni aucun mot qui change une durée (« le double », « voire plus ») ; seule exception, une heure
# dite (« vers dix-neuf heures quarante-cinq »), que la barrière juge elle-même. Sinon rien n'est retiré : la réponse est jugée comme avant (retenue).
# Ex. fait 60 : « Comptez environ une heure. » passe ; « Comptez une heure, peut-être deux. » et « Comptez une heure pour une personne. » : retenues.
_AVANT_UNE_DUREE = frozenset({"dans", "environ", "comptez", "compter", "ici", "en", "attendre", "faut", "patienter", "patientez"})
_APRES_UNE_DUREE = frozenset({"environ", "maximum", "minimum"})
_FIN_DE_PHRASE = frozenset(".!?:;…")
_PONCTUATION = _FIN_DE_PHRASE | frozenset(",()«»\"")
_SIGNES_DE_PONCTUATION = "".join(_PONCTUATION)
_MOTS_DE_NOMBRE = frozenset({*UNITES, *DIZAINES, "cent", "cents", "mille", "demi", "demie", "quart", "quarts"})
_MOTS_QUI_CHANGENT_UNE_DUREE = frozenset({"plus", "moins", "double", "triple", "moitie", "premiere", "deuxieme", "troisieme", "second", "seconde",
                                          "poussieres"})
_SIGNES_DE_NOMBRE = frozenset("0123456789½¼¾⅓⅔/")
_UNITES_DE_L_HEURE = frozenset({"heure", "heures", "h"})


def _morceaux(texte: str) -> list[tuple[int, str]]:
    """Les mots du texte et leur ponctuation de tête et de queue, chacun à part : ``(rang du mot dans le texte, morceau)``. « heure, » donne « heure »
    puis « , » ; « 12,50 » reste un seul morceau. Le rang sert à recoller le texte tel qu'il était."""
    morceaux = []
    for rang, mot in enumerate(str(texte or "").translate(_SEPARATEURS_DE_MOTS).split()):
        tete, queue = len(mot) - len(mot.lstrip(_SIGNES_DE_PONCTUATION)), len(mot.rstrip(_SIGNES_DE_PONCTUATION))
        coeur = mot[tete:queue] if queue > tete else ""
        morceaux += [(rang, c) for c in mot[:tete]] + ([(rang, coeur)] if coeur else []) + [(rang, c) for c in mot[max(tete, queue):]]
    return morceaux


def _forme_sure(mots: list[str], nets: list[str], i: int, fin: int) -> bool:
    """(1) et (2) : la durée des mots ``i`` à ``fin`` (d'un tenant : une ponctuation la coupe) ouvre la phrase ou suit un mot de durée, et finit sa
    phrase, porte une ponctuation ou est suivie d'un mot sûr."""
    avant = i == 0 or mots[i - 1] in _FIN_DE_PHRASE or nets[i - 1] in _AVANT_UNE_DUREE
    apres = fin == len(mots) or mots[fin] in _PONCTUATION or nets[fin] in _APRES_UNE_DUREE
    return avant and apres


def _est_un_nombre(mots: list[str], nets: list[str], k: int) -> bool:
    return nets[k] in _MOTS_DE_NOMBRE or any(c in _SIGNES_DE_NOMBRE for c in mots[k])


def _groupe(mots: list[str], nets: list[str], reste: list[int], p: int, pas: int) -> list[int]:
    """Les rangs (dans ``reste``) des mots de nombre qui touchent ``reste[p]`` du côté ``pas`` (-1 avant, +1 après), « et » compris."""
    q, groupe = p + pas, []
    while 0 <= q < len(reste) and (nets[reste[q]] == "et" or _est_un_nombre(mots, nets, reste[q])):
        groupe.append(q)
        q += pas
    return groupe


def _heures_dites(mots: list[str], nets: list[str], reste: list[int]) -> set[int]:
    """Les mots d'une heure dite : le nombre avant « heures », et les minutes après quand elles finissent la phrase ou la proposition
    (« vers dix-neuf heures quarante-cinq. ») ; « vingt heures deux de plus » n'exempte pas « deux »."""
    exemptes: set[int] = set()
    for p, k in enumerate(reste):
        if nets[k] not in _UNITES_DE_L_HEURE:
            continue
        exemptes.update(reste[q] for q in _groupe(mots, nets, reste, p, -1))
        minutes = _groupe(mots, nets, reste, p, +1)
        suite = p + len(minutes) + 1
        if suite == len(reste) or mots[reste[suite]] in _PONCTUATION:
            exemptes.update(reste[q] for q in minutes)
    return exemptes


def _un_autre_nombre_reste(mots: list[str], nets: list[str], garder: list[bool]) -> bool:
    """Règle stricte : reste-t-il dans la réponse un mot de nombre (hors heure dite) ou un mot qui change une durée ?"""
    reste = [k for k, g in enumerate(garder) if g]
    exemptes = _heures_dites(mots, nets, reste)
    return any((_est_un_nombre(mots, nets, k) and k not in exemptes) or nets[k] in _MOTS_QUI_CHANGENT_UNE_DUREE for k in reste)


def _duree_au_mot(mots: list[str], nets: list[str], i: int) -> tuple[int, int | None] | None:
    """La durée de la table qui commence au mot ``i`` (la plus longue) : ``(nombre de mots, minutes)``, minutes ``None`` hors d'une forme sûre
    (elle reste alors entière dans le texte, et la barrière la retient)."""
    for cle, minutes in _DUREES_PAR_LONGUEUR:
        if nets[i:i + len(cle)] == cle:
            return len(cle), minutes if _forme_sure(mots, nets, i, i + len(cle)) else None
    return None


def sans_durees_couvertes(texte: str, sources: list[str]) -> str:
    """Le texte sans les durées en mots, de forme sûre, dont les minutes sont une valeur des ``sources`` (faits du tour, paroles), quand aucun autre
    nombre ne reste (règle stricte) ; sinon le texte tel quel, et la barrière retient toute durée (``_DUREE_EN_MOTS``). Le reste garde tout
    (ponctuation, « € »)."""
    morceaux = _morceaux(texte)
    mots = [m for _, m in morceaux]
    nets = [norm(m) for m in mots]
    garder, i = [True] * len(mots), 0
    while i < len(mots):
        trouvee = _duree_au_mot(mots, nets, i)
        if trouvee is None:
            i += 1
            continue
        longueur, minutes = trouvee
        if minutes is not None and str(minutes) in sources:
            garder[i:i + longueur] = [False] * longueur
        i += longueur
    if all(garder) or _un_autre_nombre_reste(mots, nets, garder):
        return str(texte or "")
    recolles: dict[int, str] = {}
    for (rang, morceau), garde in zip(morceaux, garder, strict=True):
        if garde:
            recolles[rang] = recolles.get(rang, "") + morceau
    return " ".join(recolles.values())


def a_un_nombre_en_lettres_que_le_code_dit(texte: Any) -> bool:
    """P1 (lot 19 bis) : un nombre dit EN LETTRES que le code doit dire : un prix (suivi d'une unité d'argent, ou deux nombres collés qui ne font pas un nombre : « douze cinquante »),
    une heure ou une durée (« vingt heures quinze », « trente minutes »), un pourcentage (« dix pour cent »). Même lecteur de nombres que « elle l'a dit »
    (``forme.valeurs_et_places``, une seule norme, méthode § 12.2) : le prompt impose les heures en lettres, et la garde ne voyait que les chiffres."""
    texte = str(texte or "")
    if _DUREE_EN_MOTS.search(norm(texte)):
        return True  # Pierre 12 (P1) : « dans un quart d'heure », « une demi-heure », « dans une heure » : une durée que le code dit ; « une » seul n'est pas un nombre pour la lecture des valeurs
    if _POURCENTAGE.search(norm(texte).replace("pour cent", " pour cent ")) and valeurs_et_places(texte)[0]:
        return True
    places, mots = valeurs_et_places(texte)
    for n, (debut, fin, _valeur, genre) in enumerate(places):
        if genre == "argent":
            return True
        if fin + 1 < len(mots) and mots[fin + 1] in UNITES_QUE_LE_CODE_DIT:
            return True
        groupe = mots[debut:fin + 1]
        if any(_colles(a, b) for a, b in zip(groupe, groupe[1:])):
            return True  # « douze cinquante » : ce n'est pas un nombre, c'est un prix ou une heure dite à la française
        suivante = places[n + 1] if n + 1 < len(places) else None
        if suivante and suivante[0] == fin + 2 and mots[fin + 1] == SEPARATEUR and _colles(mots[fin], mots[suivante[0]]):
            return True  # reprise R3 : « douze, cinquante » aussi ; seule la virgule les sépare, elle ne fait pas deux valeurs (« pour quatre, vingt heures » reste deux)
    return False


def _colles(a: str, b: str) -> bool:
    """Deux mots de nombre qui, dits l'un après l'autre, ne font pas un nombre : une unité d'au moins deux, puis une dizaine (« douze cinquante »), hors « quatre-vingts »."""
    return a in UNITES and UNITES[a] >= 2 and b in DIZAINES and not (a == "quatre" and b in ("vingt", "vingts"))


def code_lu(texte: Any) -> str:
    """Un code dit ou écrit, sous une seule forme (``briques_b12.lire_code``) : majuscules, nombres en chiffres, sans séparateur."""
    s = norm(texte).upper()
    for mot, n in UNITES.items():
        s = re.sub(r"\b" + mot.upper() + r"\b", str(n), s)
    return re.sub(r"[^A-Z0-9]", "", s)


def sans_le_code(texte: str, code: str) -> str:
    """Le texte sans les mots qui forment ``code`` (au plus huit mots de suite)."""
    mots = (texte or "").split()
    i = 0
    while i < len(mots):
        for j in range(min(len(mots), i + 8), i, -1):
            if code_lu(" ".join(mots[i:j])) == code:
                del mots[i:j]
                break
        else:
            i += 1
    return " ".join(mots)


def sans_valeurs_dites(texte: str, paroles: Iterable[str]) -> str:
    """Le texte sans les valeurs qu'elle a dites (``valeur_dite_par_elle``) : ce qui reste passe la barrière."""
    paroles = [str(p) for p in paroles or () if p]
    places, mots = valeurs_et_places(texte)
    if not places:
        return texte
    garder = [True] * len(mots)
    for i, k, valeur, genre in places:
        case = CASE_DE_L_ARGENT if genre == "argent" else CASE_D_UN_NOMBRE
        if valeur_dite_par_elle(valeur, case, paroles):
            for x in range(i, k + 1):
                garder[x] = False
    if all(garder):
        return texte
    return " ".join(m for m, g in zip(mots, garder) if g)


def valeurs_des_faits(faits: Any) -> list[str]:
    """Les valeurs que portent des faits, écrites comme une parole que ``valeurs_et_places`` sait lire : un entier est une quantité ET un montant en centimes (``montant_en_lettres``),
    un texte se lit tel quel. Le même lecteur que pour « elle l'a dit » (une seule norme) : ce que les faits portent peut être dit par le modèle, rien d'autre."""
    from api.services.mots_dits import montant_en_lettres

    if isinstance(faits, bool) or faits is None:
        return []
    if isinstance(faits, int):
        return [str(faits), montant_en_lettres(faits)] if faits >= 0 else []
    if isinstance(faits, float):
        return valeurs_des_faits(round(faits))
    if isinstance(faits, str):
        return [faits] if any(c.isdigit() for c in faits) or valeurs_et_places(faits)[0] else []
    if isinstance(faits, dict):
        return [v for x in faits.values() for v in valeurs_des_faits(x)]
    if isinstance(faits, (list, tuple)):
        return [v for x in faits for v in valeurs_des_faits(x)]
    return []


def chiffre_dans_la_phrase(texte: Any, fiches: Iterable[dict] = (), paroles: Iterable[str] = (), faits: Any = ()) -> bool:
    """Vrai si la phrase du modèle porte un chiffre que le code doit dire : retenue (B11 point 4, B12 décision 1). ``faits`` : les faits du retour de ce tour, dont les valeurs
    sont dites sans être retenues (constat 0.1 du lot 7b). Une valeur dite avec ou sans virgule est la même (``_sans_virgule``) : la phrase n'est retenue que si ses deux lectures
    le sont (reprise R3 : « vingt-quatre, cinquante euros » face au total de vingt-quatre euros cinquante, le numéro dit sans ses virgules)."""
    fiches = list(fiches or ())
    sources = [*(paroles or ()), *valeurs_des_faits(faits)]
    sources += [x for x in map(_sans_virgule, sources) if x not in sources]
    texte = str(texte or "")
    return all(_retenue(t, fiches, sources) for t in dict.fromkeys((texte, _sans_virgule(texte))))


_VIRGULE_EN_ESPACE = str.maketrans({",": " ", ";": " "})


def _sans_virgule(texte: Any) -> str:
    """Le texte sans ses virgules : la lecture où deux nombres qu'elle sépare se suivent (« vingt-quatre, cinquante euros » se lit « vingt-quatre cinquante euros »). Les espaces
    sont repliés (les lectures des valeurs coupent aux espaces)."""
    return lecture_a_virgule_decimale(texte) or " ".join(str(texte or "").translate(_VIRGULE_EN_ESPACE).split())


def _retenue(texte: str, fiches: list, sources: list[str]) -> bool:
    reste = sans_valeurs_dites(sans_durees_couvertes(texte, sources), sources)
    for fiche in fiches:
        code = fiche.get("code_de_remise") if isinstance(fiche, dict) else None
        if isinstance(code, str) and code_lu(code):
            reste = sans_le_code(reste, code_lu(code))
    return (a_un_chiffre(reste) or a_un_nombre_en_lettres_que_le_code_dit(reste))


def porte_les_chiffres(phrase: Any, attendus: Mapping[str, Any]) -> bool:
    """C6 (P2, décision d'Evan 25/11) : la phrase du modèle porte-t-elle chacune des valeurs que le code vérifie (la réservation : ``personnes`` et ``heure``) ? Une valeur
    attendue est dite comme les faits la donnent (« quatre personnes », « vingt heures ») ; ses nombres se lisent avec le même lecteur que « elle l'a dit » (``forme.valeurs``),
    une valeur sans nombre (« midi ») se cherche telle quelle. Une valeur attendue vide n'est pas exigée. Règle de VALEUR, jamais de sens. Avec ou sans virgule, une valeur est la
    même (reprise R3 : le numéro dit sans les virgules du fait)."""
    return _porte(phrase, attendus) or _porte(_sans_virgule(phrase), {k: _sans_virgule(v) if isinstance(v, str) else v for k, v in attendus.items()})


def _porte(phrase: Any, attendus: Mapping[str, Any]) -> bool:
    dites = valeurs(phrase)
    net = norm(phrase)
    for attendu in attendus.values():
        if attendu is None or not str(attendu).strip():
            continue
        voulues = valeurs(attendu)
        if voulues and not all(v in {valeur for valeur, _ in dites} for v, _ in voulues):
            return False
        if not voulues and norm(attendu) not in net:
            return False
    return True


def sans_balisage(texte: str) -> str:
    """B10 point 4 : ni balise, ni astérisque, ni retour à la ligne dans une phrase dite."""
    t = re.sub(r"<[^>]{0,40}>", " ", str(texte or ""))
    t = re.sub(r"[*_#`]+", "", t)
    return re.sub(r"\s+", " ", t).strip()
