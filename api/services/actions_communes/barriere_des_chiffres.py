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
import unicodedata
from collections.abc import Iterable, Mapping
from typing import Any

from api.services.actions_communes.petits_mots import ARTICLES
from api.services.actions_communes.forme import (
    _PETITS_MOTS_D_UN_DELAI,
    CASE_D_UN_NOMBRE,
    CASE_DE_L_ARGENT,
    DIZAINES,
    FIN_DE_PHRASE,
    SEPARATEUR,
    UNITES,
    _est_un_delai,
    _minutes_apres_l_heure,
    _mots_de_valeur,
    _mots_avec_les_petits_mots,
    heures,
    lecture_a_virgule_decimale,
    norm,
    places_d_une_heure,
    valeur_dite_par_elle,
    valeurs,
    valeurs_et_places,
)

RAPPEL_DU_CHIFFRE = (
    "- Ta réponse précédente portait un chiffre qui n'est dans aucun fait du retour (un total, un montant déjà entendu plus tôt) : elle n'a pas été dite. "
    "Ce que ta fiche a fait reste fait. Redis ta phrase sans ce chiffre. Ne dis que les chiffres des faits, tels quels."
)
CHIFFRE = re.compile(r"\d|€|\beuros?\b|centimes?", re.I)
# L4-1, reprise 4 (coordinateur, 04/12 14 h 59) : un tiret typographique dans un nombre composé (« trente‑cinq ») se lit comme le trait d'union.
# Faibles du lot 4 (04/12 17 h 39) : le tiret long, la barre horizontale et le signe moins aussi (« trente—cinq », « trente−cinq ») ; entourés d'espaces, ils
# séparent toujours (``_signe_lu`` : un trait d'union seul n'est pas collé à deux mots).
_TIRETS_TYPOGRAPHIQUES = str.maketrans({c: "-" for c in "\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d"})
# Faibles du lot 4 : les dizaines de Belgique et de Suisse sont des nombres (« septante minutes » : 70), lues sous la forme que ``forme`` sait lire.
_DIZAINES_DU_NORD_ET_DE_L_EST = {"septante": "soixante-dix", "huitante": "quatre-vingts", "octante": "quatre-vingts", "nonante": "quatre-vingt-dix"}


# Faibles 2 du lot 4 (audit du 05/12 03 h 27) : un caractère invisible (U+200B, U+2060, U+FEFF, U+200D, U+00AD…) ou un accent combinant se lit de deux façons, effacé
# (« heu<U+200B>res » : « heures ») ou comme une espace (« vingt<U+200B>minutes » : « vingt minutes ») ; la barrière juge les deux (``_LECTURES_DES_INVISIBLES``).
_LECTURES_DES_INVISIBLES = ("", " ")


def _espaces_lus(texte: str, invisible: str) -> str:
    """Toute espace (insécable U+00A0, fine U+202F, U+2009, U+2007, U+3000, tabulation…) devient une espace ; un caractère invisible (catégorie Cf)
    ou un accent combinant (Mn) devient ``invisible`` (effacé comme ``norm``, ou une espace : l'ancienne lecture « telle_quelle » des heures les
    séparait). Le lecteur commun (``forme``) efface ces signes sans séparer les mots : « vingt<U+00A0>minutes » s'y lisait « vingtminutes »."""
    def lu(c: str) -> str:
        if c.isspace():
            return " "
        return invisible if unicodedata.category(c) in ("Mn", "Cf") else c

    return "".join(map(lu, texte))


def _lu(texte: Any, invisible: str = "") -> str:
    """Le texte sous la forme que la barrière lit, la même pour la phrase et pour ses sources (une seule norme, au début, utilisée partout) : espaces
    et invisibles lus (``_espaces_lus``), tirets typographiques en trait d'union, « septante », « huitante », « octante », « nonante » en dizaines lues,
    le « h » collé à un nombre détaché (« 11h-14h » : les valeurs 11 et 14, comme « 11 h - 14 h »). Lu mot à mot, sans expression régulière."""
    texte = _espaces_lus(str(texte or ""), invisible).translate(_TIRETS_TYPOGRAPHIQUES)
    sortie: list[str] = []
    mot: list[str] = []
    for k, c in enumerate(texte + " "):
        if c.isalpha():
            mot.append(c)
            continue
        if mot:
            lu = "".join(mot)
            if lu in ("h", "H") and texte[k - 2:k - 1].isdigit():
                lu = " h "  # « 11h-14h », « 19h30 » : le « h » seul collé à un nombre
            sortie.append(_DIZAINES_DU_NORD_ET_DE_L_EST.get(lu.lower(), lu))
            mot = []
        sortie.append(c)
    return "".join(sortie)[:-1]


def a_un_chiffre(texte: Any) -> bool:
    return bool(CHIFFRE.search(str(texte or "")))


# P1 : les valeurs que le CODE dit (une heure, une durée, un prix, un pourcentage) : dites en lettres elles sont retenues comme en chiffres. Un compte d'articles en lettres
# (« vos deux articles ») reste dit : le banc l'a prouvé tel quel (égalité banc et fork, L06-41) et le code répète les quantités à la relecture.
# Faibles 2 du lot 4 (05/12) : « min », « mins », « mn » sont des minutes (« Comptez trente min. » passait, même avec une espace normale).
_ABREVIATIONS_DES_MINUTES = frozenset({"min", "mins", "mn"})
UNITES_QUE_LE_CODE_DIT = frozenset({"heure", "heures", "h", "minute", "minutes", "seconde", "secondes"}) | _ABREVIATIONS_DES_MINUTES
_DUREE_EN_MOTS = re.compile(r"(?<![a-z0-9])(?:quarts?\s+d\s*heure|demie?\s*heure|une?\s+(?:heure|minute|seconde)s?|(?:bonne|petite)\s+heure|plusieurs\s+(?:heure|minute)s)(?![a-z0-9])")
# R-G (2) appliquée en attendant Pierre (coordinateur, 05/12 03 h ; simplification L4-1) : « une bonne heure », « plusieurs heures » sont des durées sans nombre, retenues.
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
    heures_du_texte = places_d_une_heure(places, mots)
    for r, (i, k, valeur, genre) in enumerate(places):
        case = CASE_DE_L_ARGENT if genre == "argent" else CASE_D_UN_NOMBRE
        if valeur_dite_par_elle(valeur, case, paroles, heure=r in heures_du_texte):  # Q-N23 : une heure dite ne couvre qu'une heure de la phrase, jamais « vingt minutes »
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
        # Faibles 2 du lot 4 : un fait se juge avec la même norme que la phrase (``_lu`` : « vingt<U+00A0>minutes » porte 20)
        return [faits] if any(c.isdigit() for c in faits) or any(valeurs_et_places(_lu(faits, i))[0] for i in _LECTURES_DES_INVISIBLES) else []
    if isinstance(faits, dict):
        # Clôture du lot 4 (audit n° 17) : le délai d'un outil est une DURÉE (« N minutes »), jamais un montant ni un nombre nu ; ``_delai_des_faits`` le lit toujours en entier.
        # Final c : « 20.0 » et « "20" » sont le même délai que 20 (``_delai_entier``) ; une valeur non convertible n'est admise sous aucune forme.
        return [v for k, x in faits.items() for v in ((lambda d: [f"{d} minutes"] if d is not None and d >= 0 else [])(_delai_entier(x)) if k == "delai_minutes" else valeurs_des_faits(x))]
    if isinstance(faits, (list, tuple)):
        return [v for x in faits for v in valeurs_des_faits(x)]
    return []


def chiffre_dans_la_phrase(texte: Any, fiches: Iterable[dict] = (), paroles: Iterable[str] = (), faits: Any = ()) -> bool:
    """Vrai si la phrase du modèle porte un chiffre que le code doit dire : retenue (B11 point 4, B12 décision 1). ``faits`` : les faits du retour de ce tour, dont les valeurs
    sont dites sans être retenues (constat 0.1 du lot 7b). Une valeur dite avec ou sans virgule est la même (``_sans_virgule``) : la phrase n'est retenue que si ses deux lectures
    le sont (reprise R3 : « vingt-quatre, cinquante euros » face au total de vingt-quatre euros cinquante, le numéro dit sans ses virgules)."""
    fiches = list(fiches or ())
    brutes = (*(paroles or ()), *valeurs_des_faits(faits))
    sources = list(dict.fromkeys(_lu(x, invisible) for x in brutes for invisible in _LECTURES_DES_INVISIBLES))
    sources += [x for x in map(_sans_virgule, sources) if x not in sources]
    # Faibles 2 du lot 4 : retenue si l'une des lectures des invisibles l'est (jamais plus permissif) ; dans chacune, les deux lectures de la virgule.
    delai = _delai_des_faits(faits)
    lus = dict.fromkeys(_lu(texte, invisible) for invisible in _LECTURES_DES_INVISIBLES)
    return any(all(_retenue(t, fiches, sources, delai) for t in dict.fromkeys((lu, _sans_virgule(lu)))) for lu in lus)


_PONCTUATION_DE_FIN = ",;.!?:)»\"'…"


def _morceaux(texte: str) -> list[tuple[int, int, list[str]]] | None:
    """Les morceaux du texte coupés aux espaces, avec leur place (début, fin) et leurs mots de valeur (``_mots_de_valeur``) ; ``None`` si leur somme ne redonne pas la lecture du texte entier."""
    morceaux, curseur = [], 0
    for morceau in texte.split():  # coupe aux blancs, sans lire de mots : la place de chaque morceau est suivie au fil du texte
        debut = texte.index(morceau, curseur)
        curseur = debut + len(morceau)
        morceaux.append((debut, curseur, _mots_de_valeur(morceau)))
    return morceaux if [w for _, _, ws in morceaux for w in ws] == _mots_de_valeur(texte) else None


def _empreinte(morceaux: list[tuple[int, int, list[str]]], i: int, k: int, texte: str) -> tuple[int, int] | None:
    """Les caractères du texte que couvrent les mots i à k, sans la ponctuation collée devant ni derrière ; ``None`` si un autre mot de valeur est collé au même morceau."""
    rang, debut, fin = 0, None, None
    for a, b, mots in morceaux:
        if debut is None and i < rang + len(mots):
            if any(w not in (SEPARATEUR, FIN_DE_PHRASE) for w in mots[:i - rang]):
                return None
            a2 = a
            while a2 < b and not (texte[a2].isalnum() or texte[a2] == "€"):
                a2 += 1
            debut = a2
        if k < rang + len(mots):
            if any(w not in (SEPARATEUR, FIN_DE_PHRASE) for w in mots[k - rang + 1:]):
                return None
            b2 = b
            while b2 > a and texte[b2 - 1] in _PONCTUATION_DE_FIN:
                b2 -= 1
            fin = b2
            break
        rang += len(mots)
    return (debut, fin) if debut is not None and fin is not None and debut < fin else None


def _genres_exiges(exiges: Mapping[str, Any] | None) -> dict[str, list[tuple[int, str]]]:
    """Les valeurs exigées (dites en lettres, K2), rangées par genre : « argent », « heure » et « numero » (une suite de nombres) ; chaque entrée est
    (valeur numérique pour la proximité, texte à mettre à la place)."""
    sortie: dict[str, list[tuple[int, str]]] = {"argent": [], "heure": [], "numero": []}
    for v in (exiges or {}).values():
        if not isinstance(v, str) or not v.strip():
            continue
        places, mots = valeurs_et_places(v)
        morceaux = _morceaux(v)
        if not places or morceaux is None:
            continue
        heures_du_texte = places_d_une_heure(places, mots)
        argent = [r for r, (_, _, _, g) in enumerate(places) if g == "argent"]
        if argent:
            genre, premier, dernier = "argent", argent[0], argent[-1]
        elif heures_du_texte:
            genre, premier, dernier = "heure", min(heures_du_texte), max(heures_du_texte)
        elif len(places) >= 3:
            genre, premier, dernier = "numero", 0, len(places) - 1
        else:
            continue
        fin = places[dernier][1]
        if genre == "heure" and mots[fin + 1:fin + 2] and mots[fin + 1] in ("h", "heure", "heures"):
            fin += 1  # « vingt heures » : l'unité fait partie de l'heure
        emp = _empreinte(morceaux, places[premier][0], fin, v)
        if emp:
            sortie[genre].append((int(places[premier][2]) if places[premier][2].isdigit() else 0, v[emp[0]:emp[1]]))
    return sortie


def remplacer_les_chiffres(texte: str, fiches: Iterable[dict] = (), paroles: Iterable[str] = (), faits: Any = (), exiges: Mapping[str, Any] | None = None) -> str:
    """R1 (une seule voix, K11, D-12 d'Evan du 08/12) : « je préfère un tour de 1,5 seconde qui dit la vérité qu'un tour de 800 ms qui dit quelque chose de faux ». Un chiffre faux de la
    phrase de Gemma n'est remplacé, à sa place exacte, que s'il tient SANS AMBIGUÏTÉ la place d'une valeur EXIGÉE du même genre (le total, l'heure) : il y a au plus autant de chiffres
    faux de ce genre que de valeurs exigées de ce genre (la plus proche si plusieurs). Tout autre chiffre inconnu (un genre sans valeur exigée, plus de chiffres inconnus que de valeurs
    exigées, un nombre hors de tout groupe) : AUCUN remplacement, plus de repli « la valeur du moteur la plus proche » (D-11, retirée) ; la phrase reste telle quelle, la barrière la retient
    (``chiffre_dans_la_phrase``), et le second passage (``RAPPEL_DU_CHIFFRE``, puis la phrase de repli K11) tranche. Rien d'autre de la phrase ne bouge, et une valeur admise (``paroles``,
    ``faits``, les valeurs exigées elles-mêmes) reste telle quelle. La même lecture que ``sans_valeurs_dites`` et ``_retenue`` (``valeurs_et_places``). Le journal ne garde que le genre."""
    if not texte:
        return texte
    exiges = exiges or {}
    attendues = _genres_exiges(exiges)
    if not any(attendues.values()):
        return texte
    brutes = (*(paroles or ()), *valeurs_des_faits(faits), *valeurs_des_faits(dict(exiges)))
    sources = [x for x in dict.fromkeys(_lu(x) for x in brutes) if x]
    places, mots = valeurs_et_places(texte)
    morceaux = _morceaux(texte)
    if not places or morceaux is None:
        return texte
    heures_du_texte = places_d_une_heure(places, mots)
    fausses = {r for r, (_, _, valeur, genre) in enumerate(places)
               if not valeur_dite_par_elle(valeur, CASE_DE_L_ARGENT if genre == "argent" else CASE_D_UN_NOMBRE, sources, heure=r in heures_du_texte)}
    if not fausses:
        return texte
    # des groupes : une valeur d'argent seule ; une heure (le nombre, l'unité, les minutes collées) ; une suite de nombres séparés d'une virgule (un numéro)
    groupes: list[tuple[str, int, int, set[int]]] = []
    r = 0
    while r < len(places):
        i, k, _, genre = places[r]
        if genre == "argent":
            groupes.append(("argent", i, k, {r}))
        elif r in heures_du_texte:
            fin_r = r
            while fin_r + 1 in heures_du_texte and places[fin_r + 1][0] <= places[fin_r][1] + 3:
                fin_r += 1
            fin = places[fin_r][1]
            if mots[fin + 1:fin + 2] and mots[fin + 1] in ("h", "heure", "heures"):
                fin += 1
            groupes.append(("heure", i, fin, set(range(r, fin_r + 1))))
            r = fin_r
        else:
            fin_r = r
            while (fin_r + 1 < len(places) and places[fin_r + 1][3] == "nombre" and fin_r + 1 not in heures_du_texte
                   and places[fin_r + 1][0] - places[fin_r][1] <= 2 and _genre_lu(mots, places[fin_r][1], "nombre") == "nombre"):
                fin_r += 1
            if fin_r > r:
                groupes.append(("numero", i, places[fin_r][1], set(range(r, fin_r + 1))))
                r = fin_r
        r += 1
    # D-12 : un chiffre inconnu hors de tout groupe, ou plus de chiffres inconnus d'un genre que de valeurs exigées de ce genre : rien n'est remplacé, la phrase est retenue entière
    inconnus = [g for g, _, _, rangs in groupes if rangs & fausses]
    if fausses - set().union(*(rangs for _, _, _, rangs in groupes)) or any(inconnus.count(g) > len(attendues[g]) for g in set(inconnus)):
        return texte
    remplacements: list[tuple[int, int, str, str]] = []
    for genre, i, k, rangs in groupes:
        if not rangs & fausses:
            continue
        valeur = next((int(places[x][2]) for x in sorted(rangs) if places[x][2].isdigit()), 0)
        _, par = min(attendues[genre], key=lambda c: abs(c[0] - valeur))
        emp = _empreinte(morceaux, i, k, texte)
        if emp:
            remplacements.append((emp[0], emp[1], par, genre))
    for debut, fin, par, genre in sorted(remplacements, reverse=True):
        texte = texte[:debut] + par + texte[fin:]
        _journaliser_un_chiffre_corrige(genre)
    return texte


def _journaliser_un_chiffre_corrige(genre: str) -> None:
    from loguru import logger

    logger.info("[.mark] chiffre_corrige genre={}", genre)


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
# Faibles du lot 4 (04/12 17 h 39) : une phrase se lit de plusieurs façons, et la barrière juge chacune (une heure fausse dans l'une la retient) :
# « telle_quelle » (la lecture d'avant), « signes_espaces » (un signe collé entre deux lettres est une espace : « heures:quinze », « dix-neuf+heures »).
# Une heure des sources, lue de l'une de ces façons, est connue. Faibles 2 du lot 4 (05/12) : les espaces spéciales, les invisibles et les accents
# combinants sont lus une seule fois, au début, pour toute la barrière (``_lu``, ``_espaces_lus``) ; ils ne sont plus relus ici.
_LECTURES = ("telle_quelle", "signes_espaces")


def _signe_lu(texte: str, k: int, lecture: str = "telle_quelle") -> str:
    """Le signe ``texte[k]`` tel que la barrière le lit pour les heures : tel quel (lettre, chiffre, espace, apostrophe, ponctuation, « : », trait
    d'union entre deux lettres ou entre deux chiffres) ; effacé (« * », « ` », « ~ » collés à la fin d'un mot : « *dix-neuf* heures ») ; une séparation
    sinon (« ( », « / », « — », « … », un trait d'union entre une lettre et un chiffre : « 11h-14h » est 11 h puis 14 h, jamais 11 h 14, et la mise en
    forme qui ouvre après une espace : « dix-neuf heures *15 minutes* » n'est pas 19 h 15). Hors de la lecture « telle_quelle », voir ``_LECTURES``."""
    c = texte[k]
    avant, apres = texte[k - 1:k], texte[k + 1:k + 2]
    if lecture != "telle_quelle" and avant.isalpha() and apres.isalpha() and (c == ":" or not (c.isalnum() or c in _SIGNES_LUS or c == "-")):
        return " "
    if c == "-" and avant.isalnum() and apres.isalnum():
        return c if avant.isdigit() == apres.isdigit() else _SEPARATION
    if c.isalnum() or c.isspace() or c in _SIGNES_LUS:
        return c
    debut = k
    while debut > 0 and texte[debut - 1] in _MISE_EN_FORME:
        debut -= 1
    if c in _MISE_EN_FORME and debut > 0 and not texte[debut - 1].isspace():
        return ""
    return _SEPARATION


def _sans_mise_en_forme(texte: str, lecture: str = "telle_quelle") -> str:
    texte = str(texte or "")
    return "".join(_signe_lu(texte, k, lecture) for k in range(len(texte)))


def _lectures(texte: str) -> list[str]:
    """Les lectures distinctes du texte (``_LECTURES``), mise en forme ôtée."""
    return list(dict.fromkeys(_sans_mise_en_forme(texte, lecture) for lecture in _LECTURES))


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


def _mots_d_heure(lu: str) -> list[str]:
    """La lecture des heures, la même pour la phrase du modèle et pour ses sources (une seule norme) : les mots du lecteur commun d'une lecture du texte
    (``_lectures`` : mise en forme collée ôtée), et l'heure dite après « d'ici » ou « en » gardée comme une heure (``_ici_ou_en_devant_une_heure``)."""
    mots = _mots_avec_les_petits_mots(lu, ponctuation=True)
    places = _ici_ou_en_devant_une_heure(mots)
    return [("~" if k in places else m) for k, m in enumerate(mots)]


def _heures_dites_une_par_une(lu: str) -> list[set[tuple[int, int]]]:
    """Chaque heure dite EN NOMBRES dans une lecture du texte, à part (« vingt heures, ou vingt heures dix » : deux heures), avec le lecteur commun
    (``forme.heures``, ses sens compris). Un mot d'heure sans nombre (« ce soir », « tout à l'heure », « midi ») n'est pas une heure dite."""
    mots = _sans_midi_ni_minuit(_mots_d_heure(lu))
    reperes = [i for i, m in enumerate(mots) if m.isdigit() and mots[i + 1:i + 2] == ["h"]]
    bornes = [0, *(i + 2 for i in reperes[:-1])], [*reperes[1:], len(mots)]
    return [heures(mots[debut:fin]) for debut, fin in zip(*bornes, strict=True)]


def heure_hors_des_sources(texte: str, sources: list[str]) -> bool:
    """P8 (coordinateur, 04/12 14 h 59) : une heure dite par le modèle est une heure des faits ou des paroles, heures ET minutes ; sinon la phrase est
    retenue. Ex. ``quand_dit`` « dix-neuf heures quarante-cinq » : « vers dix-neuf heures quinze » est retenue (avant, seul le 19 était jugé)."""
    connues = set().union(*(heures(_mots_d_heure(lu)) for s in sources for lu in _lectures(s)))
    return any(dite and not dite & connues for lu in _lectures(texte) for dite in _heures_dites_une_par_une(lu))


def _delai_entier(x: Any) -> int | None:
    """Un délai lu en entier s'il l'est en valeur (20, 20.0, « 20 ») ; sinon rien : une valeur non convertible n'est admise sous aucune forme."""
    if isinstance(x, bool):
        return None
    if isinstance(x, int):
        return x
    if isinstance(x, float):
        return int(x) if x.is_integer() else None
    if isinstance(x, str) and x.strip().isascii() and x.strip().isdigit():
        return int(x.strip())
    return None


def _delai_des_faits(faits: Any) -> int | None:
    """Le délai que les faits donnent (clé ``delai_minutes``, à n'importe quel niveau), seul : jamais un autre fait de même valeur (un total de 30 n'est pas un délai de 30)."""
    if isinstance(faits, dict):
        d = _delai_entier(faits.get("delai_minutes"))
        if d is not None:
            return d
        return next((x for v in faits.values() if (x := _delai_des_faits(v)) is not None), None)
    if isinstance(faits, (list, tuple)):
        return next((x for v in faits if (x := _delai_des_faits(v)) is not None), None)
    return None


def _sans_la_demi_heure_redite(texte: str, delai: int | None) -> str:
    """P1 (l'agent 11, 06/12) : « une demi-heure, trente minutes » (ou « trente minutes, une demi-heure », agent 12) avec un DÉLAI de trente : deux façons de dire la même durée,
    toutes deux égales au délai (jamais à un autre fait de valeur 30)."""
    mots = norm(texte).split()
    if delai != 30:
        return texte
    for i in range(len(mots) - 3):
        if mots[i:i + 2] == ["demi", "heure"] and mots[i + 2] in ("30", "trente") and mots[i + 3] in _UNITES_D_UNE_DUREE:
            debut = i - 1 if mots[i - 1:i] == ["une"] else i
            return " ".join(mots[:debut] + mots[i + 2:])
        if mots[i] in ("30", "trente") and mots[i + 1] in _UNITES_D_UNE_DUREE:
            suite = mots[i + 2:]
            if suite[:3] == ["une", "demi", "heure"]:
                return " ".join(mots[:i + 2] + suite[3:])
            if suite[:2] == ["demi", "heure"]:
                return " ".join(mots[:i + 2] + suite[2:])
    return texte


def _retenue(texte: str, fiches: list, sources: list[str], delai: int | None = None) -> bool:
    texte = _sans_la_demi_heure_redite(texte, delai)
    if heure_hors_des_sources(texte, sources):
        return True
    reste = sans_valeurs_dites(texte, sources)
    for fiche in fiches:
        code = fiche.get("code_de_remise") if isinstance(fiche, dict) else None
        if isinstance(code, str) and code_lu(code):
            reste = sans_le_code(reste, code_lu(code))
    return a_un_chiffre(reste) or a_un_nombre_en_lettres_que_le_code_dit(reste) or nombre_nu_apres_une_duree(texte, sources) or borne_de_fourchette_hors_des_faits(texte, sources)


_UNITES_D_UNE_DUREE = frozenset({"minute", "minutes", "heure", "heures", "h"}) | _ABREVIATIONS_DES_MINUTES


_BORNES_HAUTES = (["au", "plus"], ["maximum"], ["max"], ["maxi"])


def _nu(mots: list[str], fin: int, debut: int | None = None) -> bool:
    """Rien ne suit le nombre dans sa proposition, hors une borne haute (« trente-cinq au plus », « quarante maximum ») : elle ne le fait pas une quantité,
    seulement si le nombre suit directement une durée dite (« trente minutes, trente-cinq au plus ») ; « je vous en mets deux au plus » : deux est une quantité."""
    suite = mots[fin + 1:]
    if suite[:1] in ([], [SEPARATEUR]):
        return True
    avant = mots[:debut] if debut is not None else []
    if avant[-1:] == [SEPARATEUR]:
        avant = avant[:-1]
    apres_une_duree = debut is None or avant[-1:] and avant[-1] in _UNITES_D_UNE_DUREE
    return bool(apres_une_duree) and any(suite[:len(b)] == b and suite[len(b):len(b) + 1] in ([], [SEPARATEUR]) for b in _BORNES_HAUTES)


_VERBES_D_UNE_DUREE = frozenset({"comptez", "compter", "prevoyez", "prevoir", "attendez", "attendre", "patientez", "patienter", "delai"})


_NOUVEAUX_SUJETS = frozenset({"je", "j", "vous", "on", "il", "elle", "nous", "ils", "elles"})


def _une_duree_precede(mots: list[str], fins: list[str], debut: int) -> bool:
    """Vrai si une durée est dite plus tôt dans la même phrase : un verbe qui annonce une durée (« Comptez vingt si ») ou un mot d'unité (« trente minutes, voire quarante si »),
    quels que soient les petits mots et virgules entre elle et le nombre. Un nouveau sujet (je, vous, on, il…) entre les deux la coupe : « Comptez trente minutes, je vous
    en mets deux si vous voulez » n'annonce aucune durée avant « deux ». Au doute, la durée compte (une fausse durée qui passe est pire qu'une phrase juste retenue)."""
    k = debut - 1
    while k >= 0 and fins[k] != FIN_DE_PHRASE:
        if mots[k] in _UNITES_D_UNE_DUREE or mots[k] in _VERBES_D_UNE_DUREE:
            return True
        if _est_un_nouveau_sujet(mots, k):
            return False
        k -= 1
    return False


def _est_un_nouveau_sujet(mots: list[str], k: int) -> bool:
    """« s'il », « s'ils » valent « si » (aucun sujet) ; « il faut », « il en faut », « il y a » n'ouvrent pas un nouveau sujet : la durée se poursuit."""
    if mots[k] not in _NOUVEAUX_SUJETS:
        return False
    if mots[k] in ("il", "ils") and mots[k - 1:k] == ["s"]:
        return False
    return not (mots[k] in ("il", "ils") and (mots[k + 1:k + 2] == ["faut"] or mots[k + 1:k + 3] in (["en", "faut"], ["y", "a"])))


def _une_duree_suit(mots: list[str], fins: list[str], fin: int) -> bool:
    """Vrai si une durée (un mot d'unité) est dite plus loin dans la même phrase, sans nouveau sujet entre : « Quarante si ça bouchonne, sinon trente minutes. »"""
    k = fin + 1
    while k < len(mots) and fins[k - 1] != FIN_DE_PHRASE:
        if mots[k] in _UNITES_D_UNE_DUREE:
            return True
        if _est_un_nouveau_sujet(mots, k):
            return False
        k += 1
    return False


def _condition_suit(mots: list[str], i: int) -> bool:
    return mots[i:i + 1] in (["si"], ["quand"]) or mots[i:i + 2] == ["en", "cas"] or (mots[i:i + 1] == ["s"] and mots[i + 1:i + 2] in (["il"], ["ils"]))


def nombre_nu_apres_une_duree(texte: str, sources: Iterable[str] = ()) -> bool:
    """R-G (1) appliquée en attendant Pierre (coordinateur, 05/12 03 h) : un nombre NU (rien ne le suit dans sa proposition : ni unité, ni nom) dit après
    une durée de la même phrase se lit comme une durée : « Comptez soixante minutes, peut-être deux. » Un nombre des ``sources`` (faits, paroles :
    ``valeur_dite_par_elle``) n'est jamais retenu ; une quantité nommée (« vos deux chemises ») ou une autre phrase (« Vous êtes deux ? ») non plus."""
    sources = list(sources)
    places, mots = valeurs_et_places(texte)
    fins = _mots_de_valeur(texte, fins_de_phrase=True)
    heures_du_texte = places_d_une_heure(places, mots)
    for r, (debut, fin, valeur, genre) in enumerate(places):
        if genre != "nombre" or not _nu(mots, fin, debut) or valeur_dite_par_elle(valeur, CASE_D_UN_NOMBRE, sources, heure=r in heures_du_texte):
            continue
        k = debut - 1
        while k >= 0 and fins[k] != FIN_DE_PHRASE:
            if mots[k] in _UNITES_D_UNE_DUREE:
                return True
            k -= 1
    return False


_APPROXIMATIONS = frozenset({"dizaine", "quinzaine", "vingtaine", "trentaine", "quarantaine", "cinquantaine", "soixantaine", "centaine"})
_LIENS_D_UNE_FOURCHETTE = (["a"], ["ou"], ["voire"], ["jusqu", "a"])


_MOTS_AVANT_UN_COMPTE = frozenset({"vos", "les", "des", "mes", "ces", "pour", "de", "d"})
_MOTS_QUI_NE_NOMMENT_PAS = (ARTICLES - {"de"}) | frozenset({  # les articles viennent de leur module (``petits_mots``), jamais récrits ici
    "au", "aux", "en", "et", "ou", "voire", "sinon", "mais", "donc", "puis", "a", "ca", "c", "je", "vous", "on", "il", "ils",
    "elle", "elles", "nous", "si", "quand", "s", "environ", "peut", "etre", "mettons", "meme", "jusqu", "dans", "vers", "avec", "sans", "par", "sur", "chez", "apres", "avant", "grand", "maximum", "max", "maxi", "minimum", "pire", "parfois", "souvent", "plutot", "bien", "plus", "moins", "tout", "pile", "tres", "presque", "seulement", "aussi", "maintenant", "alors", "enfin", "peutetre",
})


def _compte_nomme(mots: list[str], debut: int, fin: int, apres_la_virgule: bool, apres: int) -> bool:
    """Faibles agent 15 : la règle (3) ne vise que le nombre NU. Un compte d'articles (« vos deux chemises », « pour deux chemises », « deux chemises ») est précédé d'un déterminant
    ou d'une préposition, ou suivi d'un nom (un mot qui n'est ni une unité, ni une condition, ni un mot de liaison, et sans virgule entre les deux)."""
    if debut > 0 and mots[debut - 1] in _MOTS_AVANT_UN_COMPTE:
        return True
    return not apres_la_virgule and mots[apres].isalpha() and mots[apres] not in _MOTS_QUI_NE_NOMMENT_PAS and mots[apres] not in _UNITES_D_UNE_DUREE


def borne_de_fourchette_hors_des_faits(texte: str, sources: Iterable[str] = ()) -> bool:
    """L4-1 (faibles, audits 5 et 6) : « Comptez vingt à trente minutes. » avec un fait à trente : la borne basse, dans aucun fait, est lue comme une quantité et passait.
    Un nombre hors des faits et des paroles, suivi de « à », « ou », « voire » ou « jusqu'à » puis d'un nombre avec une unité de durée, est une durée que le code ne dit pas : retenu.
    Une quantité nommée (« deux chemises, trente minutes ») n'a pas de lien devant le second nombre : jamais retenue. Q-N25 : un nombre hors des faits suivi de « si » est retenu aussi."""
    sources = list(sources)
    places, mots = valeurs_et_places(texte)
    if any(m in _APPROXIMATIONS and mots[i + 1:i + 2] in (["de"], ["d"]) and mots[i + 2:i + 3] and mots[i + 2] in _UNITES_D_UNE_DUREE for i, m in enumerate(mots)):
        return True  # Q-N25 : « une vingtaine de minutes » n'est jamais un fait du code
    fins = _mots_de_valeur(texte, fins_de_phrase=True)
    heures_du_texte = places_d_une_heure(places, mots)
    for r, (debut, fin, valeur, genre) in enumerate(places):
        if genre != "nombre" or valeur_dite_par_elle(valeur, CASE_D_UN_NOMBRE, sources, heure=r in heures_du_texte):
            continue
        apres_la_virgule = mots[fin + 1:fin + 2] == [SEPARATEUR]  # la virgule est une respiration : « vingt, si ça va vite » comme « vingt si ça va vite »
        apres = fin + 1 + apres_la_virgule
        if mots[apres:apres + 1] and mots[apres] not in _UNITES_D_UNE_DUREE and not _compte_nomme(mots, debut, fin, apres_la_virgule, apres) and _une_duree_precede(mots, fins, debut):
            return True  # Faibles agent 14 (3) : après une durée dite (sans nouveau sujet entre), un nombre hors des faits est suspect quel que soit le mot suivant (« quarante quand ça bouchonne »)
        if _condition_suit(mots, apres) and _une_duree_suit(mots, fins, fin):
            return True  # Faibles agent 14 (4) : « Quarante si ça bouchonne, sinon trente minutes. »
        if mots[apres:apres + 1] == ["si"] and _une_duree_precede(mots, fins, debut):
            return True  # Q-N25 : « Comptez vingt si ça va vite » : un nombre hors des faits suivi de « si » est une durée, si une durée précède (« Je vous en mets deux si vous voulez » : non)
        suivant = places[r + 1] if r + 1 < len(places) else None
        if suivant is None:
            continue
        lien = [m for m in mots[fin + 1:suivant[0]] if m != SEPARATEUR]
        avec_unite = suivant[3] == "nombre" and mots[suivant[1] + 1:suivant[1] + 2] and mots[suivant[1] + 1] in _UNITES_D_UNE_DUREE
        if avec_unite and (lien in _LIENS_D_UNE_FOURCHETTE or (not lien and apres_la_virgule and _une_duree_precede(mots, fins, debut))):
            return True  # fourchette nue : « Comptez vingt, trente minutes » ; « Deux chemises, trente minutes » (un nom entre les deux) n'en est pas une
    return False


def porte_les_chiffres(phrase: Any, attendus: Mapping[str, Any], faits: Any = ()) -> bool:
    """C6 (P2, décision d'Evan 25/11) : la phrase du modèle porte-t-elle chacune des valeurs que le code vérifie (la réservation : ``personnes`` et ``heure``) ? Une valeur
    attendue est dite comme les faits la donnent (« quatre personnes », « vingt heures ») ; ses nombres se lisent avec le même lecteur que « elle l'a dit » (``forme.valeurs``),
    une valeur sans nombre (« midi ») se cherche telle quelle. Une valeur attendue vide n'est pas exigée. Règle de VALEUR, jamais de sens. Avec ou sans virgule, une valeur est la
    même (reprise R3 : le numéro dit sans les virgules du fait). Faibles 2 du lot 4 (05/12) : la même norme que la barrière (``_lu``) pour la phrase et
    pour les valeurs attendues ; avec un caractère invisible, la phrase ne porte une valeur que si ses deux lectures la portent (jamais plus permissif).
    Faibles 3 (Q-N13, coordinateur 05/12 07 h) : ``faits``, les faits du tour (``valeurs_des_faits``) : une heure ou un compte qu'ils portent ne contredit pas la valeur exigée."""
    return all(_porte_lu(_lu(phrase, invisible), attendus, invisible, faits) for invisible in _LECTURES_DES_INVISIBLES)


def _porte_lu(phrase: str, attendus: Mapping[str, Any], invisible: str, faits: Any = ()) -> bool:
    attendus = {k: _lu(v, invisible) if isinstance(v, str) else v for k, v in attendus.items()}
    if _contredit(phrase, attendus, [_lu(x, invisible) for x in valeurs_des_faits(faits)]):
        return False
    return _porte(phrase, attendus) or _porte(_sans_virgule(phrase), {k: _sans_virgule(v) if isinstance(v, str) else v for k, v in attendus.items()})


# Faibles 3 du lot 4 (coordinateur, 05/12 04 h 03) : la relecture exigée porte la valeur du CODE, jamais une autre du même genre. Une heure exigée
# se porte par une heure dite (heures et minutes) ; toute autre heure de la phrase la contredit (Client « vers 19h45 », code à dix-neuf heures :
# « à 19h45 » est retenue, la valeur dite par le client ne l'excuse pas). Un montant se porte par de l'argent ; un compte, par un nombre qui n'est
# ni une heure ni une durée ; un autre compte de personnes le contredit. La lecture des heures est celle de la barrière (``_heures_dites_une_par_une``).
_MOTS_D_UN_COMPTE_DE_GENS = frozenset({"personne", "personnes", "pers", "couvert", "couverts", "convive", "convives"})


def _heures_de(texte: str, midi: bool = True) -> set[tuple[int, int]]:
    """Les heures exactes (``large=False``) qu'une valeur exigée dit, dans toutes ses lectures ; sans « midi » ni « minuit » si ``midi`` est faux."""
    def mots(lu: str) -> list[str]:
        return _mots_d_heure(lu) if midi else _sans_midi_ni_minuit(_mots_d_heure(lu))

    return set().union(*(heures(mots(lu), large=False) for lu in _lectures(texte)))


def _heures_de_la_phrase(phrase: str) -> list[set[tuple[int, int]]]:
    """Chaque heure dite en nombres dans la phrase (``_heures_dites_une_par_une``, toutes ses lectures), à part."""
    return [dite for lu in _lectures(phrase) for dite in _heures_dites_une_par_une(lu) if dite]


def _heures_connues(connues: Iterable[str]) -> set[tuple[int, int]]:
    """Les heures que portent les faits du tour, lues comme la barrière lit ses sources (``heure_hors_des_sources``)."""
    return set().union(*(heures(_mots_d_heure(lu)) for s in connues for lu in _lectures(s)))


def _comptes_d_un_fait(fait: str) -> set[str]:
    """Final c (agent 21) : les nombres d'un fait écrit en texte qui ne sont pas une heure (« 20 h », « vingt heures trente ») ; le reste du fait (« 8 personnes ») compte."""
    places, mots = valeurs_et_places(fait)
    heures_dites = {"heure", "heures", "h"}

    def debut_d_une_plage_d_heures(r: int) -> bool:
        """Final d (agent 22) : « de 19 à 22 h », « entre 19 et 22 h », « de dix-neuf à vingt-deux heures » : le premier nombre est une heure quand la fin de la plage en est une."""
        if r + 1 >= len(places):
            return False
        suivant = places[r + 1]
        lien_brut = mots[places[r][1] + 1:suivant[0]]
        lien = [m for m in lien_brut if m != SEPARATEUR]
        # P2 (audit 22) : une ponctuation entre les deux nombres n'est pas une plage (« Maximum 8, à 22 h ») ; « 19 et 21 h » reste une plage d'heures (au doute, on retient).
        # Réaudit P2 : une virgule SEULE est un lien (« 19, 21 h ») ; le nombre suivant est une heure s'il porte « h » ou s'il est lui-même un début de plage (de proche en proche).
        if not ((SEPARATEUR not in lien_brut and lien in (*_LIENS_D_UNE_FOURCHETTE, ["et"])) or (not lien and lien_brut)):
            return False
        return (mots[suivant[1] + 1:suivant[1] + 2] != [] and mots[suivant[1] + 1] in heures_dites) or debut_d_une_plage_d_heures(r + 1)

    return {valeur for r, (deb, fin, valeur, genre) in enumerate(places)
            if _genre_lu(mots, fin, genre) != "duree" and not (deb > 0 and mots[deb - 1] in heures_dites) and not debut_d_une_plage_d_heures(r)}


def _contredit(phrase: str, attendus: Mapping[str, Any], connues: Iterable[str] = ()) -> bool:
    """Vrai si la phrase porte une autre heure que l'heure exigée, ou un autre compte de personnes que celui exigé (``personnes``), qui n'est pas une
    valeur des faits du tour (``connues`` : l'ancienne heure d'un changement, la fermeture ; Q-N13, coordinateur 05/12 07 h)."""
    permises = set().union(*(_heures_de(str(v)) for v in attendus.values() if v is not None))
    if permises and any(not dite & (permises | _heures_connues(connues)) for dite in _heures_de_la_phrase(phrase)):
        return True
    # Final c : une heure des faits (« vingt heures ») n'est jamais un nombre de personnes connu : seules les valeurs des faits qui ne se lisent pas comme une heure comptent.
    comptes = {v for v, _ in valeurs(attendus.get("personnes"))} | {v for s in connues for v in _comptes_d_un_fait(s)} if attendus.get("personnes") is not None else set()
    places, mots = valeurs_et_places(phrase)
    return bool(comptes) and any(mots[fin + 1:fin + 2] and mots[fin + 1] in _MOTS_D_UN_COMPTE_DE_GENS and valeur not in comptes
                                 for _, fin, valeur, genre in places if genre == "nombre")


def _genre_lu(mots: list[str], fin: int, genre: str) -> str:
    """Le genre d'une valeur lue à sa place : « argent », « duree » (suivie d'une unité d'heure ou de durée : « vingt minutes », « vingt heures ») ou « nombre »."""
    if genre == "argent":
        return genre
    return "duree" if mots[fin + 1:fin + 2] and mots[fin + 1] in _UNITES_D_UNE_DUREE else "nombre"


def _porte(phrase: Any, attendus: Mapping[str, Any]) -> bool:
    places, mots = valeurs_et_places(phrase)
    dites = {valeur for _, _, valeur, _ in places}
    lues = {(valeur, _genre_lu(mots, fin, genre)) for _, fin, valeur, genre in places}
    heures_dites = set().union(*_heures_de_la_phrase(str(phrase)))
    net = norm(phrase)
    for attendu in attendus.values():
        if attendu is None or not str(attendu).strip():
            continue
        voulues, mots_voulus = valeurs_et_places(attendu)
        heure = _heures_de(str(attendu), midi=False)
        if heure and not (heure & heures_dites and all(v in dites for _, _, v, _ in voulues)):
            return False  # une heure exigée : dite comme heure, et ses nombres dits (jamais plus permissif qu'avant)
        if not heure and not all((v, _genre_lu(mots_voulus, fin, g)) in lues for _, fin, v, g in voulues):
            return False
        if not voulues and norm(attendu) not in net:
            return False
    return True


def sans_balisage(texte: str) -> str:
    """B10 point 4 : ni balise, ni astérisque, ni retour à la ligne dans une phrase dite."""
    t = re.sub(r"<[^>]{0,40}>", " ", str(texte or ""))
    t = re.sub(r"[*_#`]+", "", t)
    return re.sub(r"\s+", " ", t).strip()
