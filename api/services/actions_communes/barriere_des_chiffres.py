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
    _PETITS_MOTS_D_UN_DELAI,
    CASE_D_UN_NOMBRE,
    CASE_DE_L_ARGENT,
    DIZAINES,
    SEPARATEUR,
    UNITES,
    _est_un_delai,
    _minutes_apres_l_heure,
    _mots_avec_les_petits_mots,
    heures,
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
# L4-1, reprise 4 (coordinateur, 04/12 14 h 59) : un tiret typographique dans un nombre composé (« trente‑cinq ») se lit comme le trait d'union.
_TIRETS_TYPOGRAPHIQUES = str.maketrans({c: "-" for c in "\u2010\u2011\u2012\u2013"})


def a_un_chiffre(texte: Any) -> bool:
    return bool(CHIFFRE.search(str(texte or "")))


# P1 : les valeurs que le CODE dit (une heure, une durée, un prix, un pourcentage) : dites en lettres elles sont retenues comme en chiffres. Un compte d'articles en lettres
# (« vos deux articles ») reste dit : le banc l'a prouvé tel quel (égalité banc et fork, L06-41) et le code répète les quantités à la relecture.
UNITES_QUE_LE_CODE_DIT = frozenset({"heure", "heures", "h", "minute", "minutes", "seconde", "secondes"})
_DUREE_EN_MOTS = re.compile(r"(?<![a-z0-9])(?:(?:un|le|trois)\s+quarts?\s+d\s*heure|demi\s*heure|une?\s+(?:heure|minute|seconde)s?)(?![a-z0-9])")
_POURCENTAGE = re.compile(r"(?<!\w)pour\s*cent(?!\w)|%", re.I)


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
    sources = [str(x).translate(_TIRETS_TYPOGRAPHIQUES) for x in (*(paroles or ()), *valeurs_des_faits(faits))]
    sources += [x for x in map(_sans_virgule, sources) if x not in sources]
    texte = str(texte or "").translate(_TIRETS_TYPOGRAPHIQUES)
    return all(_retenue(t, fiches, sources) for t in dict.fromkeys((texte, _sans_virgule(texte))))


_VIRGULE_EN_ESPACE = str.maketrans({",": " ", ";": " "})


def _sans_virgule(texte: Any) -> str:
    """Le texte sans ses virgules : la lecture où deux nombres qu'elle sépare se suivent (« vingt-quatre, cinquante euros » se lit « vingt-quatre cinquante euros »). Les espaces
    sont repliés (les lectures des valeurs coupent aux espaces)."""
    return lecture_a_virgule_decimale(texte) or " ".join(str(texte or "").translate(_VIRGULE_EN_ESPACE).split())


def _sans_midi_ni_minuit(mots: list[str]) -> list[str]:
    """Décision du coordinateur (04/12 16 h 2x) : « midi » et « minuit » ne sont pas contrôlés (« votre menu midi », « nous fermons à minuit ») ; ils
    deviennent un mot neutre. « après-midi » reste : il dit qu'une heure en nombres est du soir (« huit heures de l'après-midi »)."""
    return ["~" if m in ("midi", "minuit") and not (m == "midi" and mots[i - 1:i] == ["apres"]) else m for i, m in enumerate(mots)]


# L4-1b (coordinateur, 04/12 16 h 34 et 16 h 46) : la mise en forme collée à un mot d'heure (« **vingt heures quinze** », « *dix-neuf* heures », « `…` »,
# « ~…~ ») ne cache pas l'heure. Reprise 1 (04/12 17 h 3x) : aucun signe ne colle deux nombres ; parenthèse, crochet, barre oblique, tiret seul,
# guillemet, points de suspension SÉPARENT (« dix-neuf heures (45 minutes) » : 19 h, pas 19 h 45). « _ » reste une espace (lecteur commun, comme avant).
_SIGNES_LUS = frozenset("'’,;.!?:_")
_MISE_EN_FORME = frozenset("*`~")
_SEPARATION = " ; "


def _signe_lu(texte: str, k: int) -> str:
    """Le signe ``texte[k]`` tel que la barrière le lit pour les heures : tel quel (lettre, chiffre, espace, apostrophe, ponctuation, « : », trait
    d'union entre deux lettres ou chiffres) ; effacé (« * », « ` », « ~ » collés à la fin d'un mot : « *dix-neuf* heures ») ; une séparation sinon
    (« ( », « / », « — », « … », et la mise en forme qui ouvre après une espace : « dix-neuf heures *15 minutes* » n'est pas 19 h 15)."""
    c = texte[k]
    if c.isalnum() or c.isspace() or c in _SIGNES_LUS or (c == "-" and texte[k - 1:k].isalnum() and texte[k + 1:k + 2].isalnum()):
        return c
    debut = k
    while debut > 0 and texte[debut - 1] in _MISE_EN_FORME:
        debut -= 1
    if c in _MISE_EN_FORME and debut > 0 and not texte[debut - 1].isspace():
        return ""
    return _SEPARATION


def _sans_mise_en_forme(texte: str) -> str:
    texte = str(texte or "")
    return "".join(_signe_lu(texte, k) for k in range(len(texte)))


def _ici_ou_en_devant_une_heure(mots: list[str]) -> set[int]:
    """L4-1b (coordinateur, 04/12 16 h 34) : une heure de 13 à 23, ou suivie de minutes, après « d'ici » ou « en » (« d'ici dix-neuf heures quinze »,
    « en vingt heures ») n'est pas un délai : c'est une heure dite. ``forme.heures`` la lit comme un délai (« d'ici deux heures ») ; la barrière seule
    retire ce « ici » ou ce « en » (``forme`` n'est pas touché : d'autres le lisent). « dans deux heures », « d'ici deux heures », « il y a » restent des délais."""
    places = set()
    for i, m in enumerate(mots):
        if not (m.isdigit() and mots[i + 1:i + 2] == ["h"] and _est_un_delai(mots, i)):
            continue  # « il y a dix-neuf heures » : le mot avant l'heure est « a », jamais « ici » ni « en » ; reste un délai
        j = i - 1
        while j >= 0 and mots[j] in _PETITS_MOTS_D_UN_DELAI:
            j -= 1
        if mots[j] in ("ici", "en") and (13 <= int(m) <= 23 or _minutes_apres_l_heure(mots, i + 2)):
            places.add(j)
    return places


def _mots_d_heure(texte: str) -> list[str]:
    """La lecture des heures, la même pour la phrase du modèle et pour ses sources (une seule norme) : les mots du lecteur commun, la mise en forme
    collée ôtée (``_sans_mise_en_forme``), et l'heure dite après « d'ici » ou « en » gardée comme une heure (``_ici_ou_en_devant_une_heure``)."""
    mots = _mots_avec_les_petits_mots(_sans_mise_en_forme(texte), ponctuation=True)
    places = _ici_ou_en_devant_une_heure(mots)
    return [("~" if k in places else m) for k, m in enumerate(mots)]


def _heures_dites_une_par_une(texte: str) -> list[set[tuple[int, int]]]:
    """Chaque heure dite EN NOMBRES, à part (« vingt heures, ou vingt heures dix » : deux heures), avec le lecteur commun (``forme.heures``, ses sens
    compris). Un mot d'heure sans nombre (« ce soir », « tout à l'heure », « midi ») n'est pas une heure dite."""
    mots = _sans_midi_ni_minuit(_mots_d_heure(texte))
    reperes = [i for i, m in enumerate(mots) if m.isdigit() and mots[i + 1:i + 2] == ["h"]]
    bornes = [0, *(i + 2 for i in reperes[:-1])], [*reperes[1:], len(mots)]
    return [heures(mots[debut:fin]) for debut, fin in zip(*bornes, strict=True)]


def heure_hors_des_sources(texte: str, sources: list[str]) -> bool:
    """P8 (coordinateur, 04/12 14 h 59) : une heure dite par le modèle est une heure des faits ou des paroles, heures ET minutes ; sinon la phrase est
    retenue. Ex. ``quand_dit`` « dix-neuf heures quarante-cinq » : « vers dix-neuf heures quinze » est retenue (avant, seul le 19 était jugé)."""
    connues = set().union(*(heures(_mots_d_heure(s)) for s in sources))
    return any(dite and not dite & connues for dite in _heures_dites_une_par_une(texte))


def _retenue(texte: str, fiches: list, sources: list[str]) -> bool:
    if heure_hors_des_sources(texte, sources):
        return True
    reste = sans_valeurs_dites(texte, sources)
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
    phrase = str(phrase or "").translate(_TIRETS_TYPOGRAPHIQUES)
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
