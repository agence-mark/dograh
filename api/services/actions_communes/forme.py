"""[.mark] La mise sous même forme et la seule fonction « elle l'a dit » (chantier Partie 1, lot 3 ; D57 ; complément de Pierre, point 10).

Règle de VALEUR, jamais de sens. Portée de ``banc-b6/forme_b6.py`` (``forme``, ``heures``, ``dans_ses_mots``) et de ``banc-b13/valeurs_b13.py``
(``valeurs``), réunies sous UN nom, celui du glossaire : ``valeur_dite_par_elle(valeur, case, paroles, dit_par_le_code)``. Le nom
``dans_ses_mots`` n'existe pas dans le fork (doublon supprimé).

- une valeur libre (prénom, adresse, commune, consigne, heure) se retrouve dans ce qu'elle a dit, les deux textes sous la même forme : casse,
  accents, ponctuation, abréviations de voirie, nombres en lettres et en chiffres, heures (« sept heures » couvre « 19:00 ») ; ou dans ce que le
  code a dit dans l'appel (parade B6 au refus à tort « Martin ») ;
- un téléphone : ses chiffres, dictés un par un ou par paires, se retrouvent dans l'ordre ;
- un billet (``rendu_sur``) : la même valeur dite EN ARGENT (« un billet de cinquante » couvre 50 ; « deux reines » ne couvre jamais deux euros) ;
- un nombre (``CASE_D_UN_NOMBRE``, lot 6, barrière des chiffres de la parole) : la même valeur dite sous n'importe quel genre (« vers vingt heures »
  couvre « 20 heures »).
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable

from api.services.actions_communes.petits_mots import ARTICLES

ABREV = {"st": "saint", "ste": "sainte", "av": "avenue", "bd": "boulevard", "bld": "boulevard", "pl": "place", "r": "rue", "che": "chemin", "imp": "impasse", "fbg": "faubourg"}
VIDES = ARTICLES | {"au", "aux", "a", "d", "et", "c", "est", "pour", "en"}
UNITES = {"zero": 0, "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8, "neuf": 9, "dix": 10, "onze": 11,
          "douze": 12, "treize": 13, "quatorze": 14, "quinze": 15, "seize": 16}
DIZAINES = {"vingt": 20, "vingts": 20, "trente": 30, "quarante": 40, "cinquante": 50, "soixante": 60}
MOYENS_DITS = {"titre", "titres", "espece", "especes", "carte", "cb", "cheque", "cheques", "cash", "liquide"}
ARGENT = {"euro", "euros", "€", "centime", "centimes"}
CASES_DE_TEXTE = ("prenom", "adresse", "commune", "consigne_livreur", "heure")
CASE_DU_TELEPHONE = "telephone"
CASES_DU_TELEPHONE = (CASE_DU_TELEPHONE, "second_numero")  # PE-1 R1 : le second numéro de la commande se retrouve dans ses mots comme le téléphone
CASE_DE_L_ARGENT = "rendu_sur"
CASES_DE_L_ARGENT = (CASE_DE_L_ARGENT, "part")  # C2 bis : la part d'un règlement partagé se dit en argent comme le billet
FIN_DE_PHRASE = "||"  # T17 : un point, « ! » ou « ? » sépare deux nombres comme ``SEPARATEUR`` mais n'est jamais la virgule des centimes (``lecture_a_virgule_decimale``)
SEPARATEUR = "|"  # C6 : la ponctuation qui sépare deux nombres dans les mots d'une valeur (``_mots_de_valeur``)
CASE_DE_L_HEURE = "heure"  # la seule case où se lisent les heures dites (réservation, heure de retrait de la commande ; décision du coordinateur, 02/12 23 h 38)
CASE_D_UN_NOMBRE = "nombre"  # lot 6 : une valeur de la phrase du modèle qui n'est pas de l'argent (heure, nombre de personnes)

_PONCTUATION_EN_ESPACE = str.maketrans({c: " " for c in "-_'’,.!?"})  # la même ponctuation que l'ancienne expression régulière, sans lire de mots


def norm(texte: object) -> str:
    s = unicodedata.normalize("NFD", str(texte or "")).encode("ascii", "ignore").decode().lower()
    s = s.translate(_PONCTUATION_EN_ESPACE)
    return re.sub(r"\s+", " ", s).strip()


def _nombres(mots: list[str]) -> list[str]:
    """Les nombres dits en lettres deviennent des chiffres : « vingt et un » = 21, « soixante-dix-huit » = 78, « quatre-vingt-douze » = 92."""
    out, i = [], 0
    while i < len(mots):
        m = mots[i]
        if m == "quatre" and i + 1 < len(mots) and mots[i + 1] in ("vingt", "vingts"):
            v, j = 80, i + 2
            if j < len(mots) and mots[j] in UNITES and UNITES[mots[j]] <= 16:
                v += UNITES[mots[j]]
                j += 1
                if mots[j - 1] == "dix" and j < len(mots) and mots[j] in ("sept", "huit", "neuf"):
                    v += UNITES[mots[j]]
                    j += 1
            out.append(str(v))
            i = j
            continue
        if m == "dix" and i + 1 < len(mots) and mots[i + 1] in ("sept", "huit", "neuf"):
            out.append(str(10 + UNITES[mots[i + 1]]))
            i += 2
            continue
        if m in DIZAINES:
            v, j = DIZAINES[m], i + 1
            if j < len(mots) and mots[j] == "et" and j + 1 < len(mots) and mots[j + 1] in ("un", "une", "onze"):
                v += UNITES[mots[j + 1]]
                j += 2
            elif m == "soixante" and j < len(mots) and mots[j] in UNITES and 10 <= UNITES[mots[j]] <= 16:
                v += UNITES[mots[j]]
                j += 1
                if mots[j - 1] == "dix" and j < len(mots) and mots[j] in ("sept", "huit", "neuf"):
                    v += UNITES[mots[j]]
                    j += 1
            elif j < len(mots) and mots[j] in UNITES and UNITES[mots[j]] < 10:
                v += UNITES[mots[j]]
                j += 1
            out.append(str(v))
            i = j
            continue
        out.append(str(UNITES[m]) if m in UNITES else m)
        i += 1
    return out


def _mots_avec_les_petits_mots(texte: object, ponctuation: bool = False) -> list[str]:
    """Les mots sous la même forme, petits mots (« pour », « à », « et ») gardés : ils séparent l'heure du nombre qui suit (``heures``).
    ``ponctuation`` garde la virgule, le point-virgule et la fin de phrase comme le mot ``SEPARATEUR`` : « vingt heures, trente personnes » n'est pas 20 h 30."""
    t = re.sub(r"[,;.!?]", f" {SEPARATEUR} ", str(texte or "")) if ponctuation else texte
    t = norm(t)
    t = re.sub(r"(\d{1,2})\s*[:h]\s*(\d{2})", r"\1 h \2", t)
    t = re.sub(r"(\d{1,2})\s*h\b", r"\1 h", t)
    mots = [ABREV.get(m, m) for m in t.split()]
    return [("h" if m in ("heure", "heures") else m) for m in _nombres(mots)]


def forme(texte: object) -> list[str]:
    """Les mots d'un texte sous la même forme (forme_b6.forme)."""
    return [m for m in _mots_avec_les_petits_mots(texte) if m not in VIDES]


# Ce qu'un nombre dit juste après une heure compte quand il est suivi de l'un d'eux : « vingt heures trente personnes » n'est pas 20 h 30
_QUI_COMPTE_DES_GENS = {"personne", "personnes", "pers", "couvert", "couverts", "convive", "convives", "adulte", "adultes", "enfant", "enfants", "gens", "bebe", "bebes", "place", "places", "table", "tables"}


def _minutes_apres_l_heure(mots: list[str], i: int) -> int:
    """Les minutes que les mots disent juste après l'heure, à partir de ``i`` : « trente », « et demie », « et quart », « et cinq » ; négatives pour « moins le quart », « moins vingt » ; 0 sinon.
    Un nombre suivi d'un mot de personnes (« trente personnes ») ou séparé par la ponctuation n'est jamais des minutes."""
    def minutes_en_chiffres(j: int) -> int:
        if j < len(mots) and mots[j].isdigit() and int(mots[j]) < 60 and not (j + 1 < len(mots) and mots[j + 1] in _QUI_COMPTE_DES_GENS):
            return int(mots[j])
        return 0

    suite = mots[i + 1:i + 3]
    if i >= len(mots):
        return 0
    if mots[i] == "et":
        if suite[:1] in (["demi"], ["demie"]):
            return 30
        if suite[:1] == ["quart"] or suite[:2] in (["un", "quart"], ["1", "quart"]):
            return 15
        return minutes_en_chiffres(i + 1)
    if mots[i] == "moins":
        j = i + 2 if suite[:1] in (["le"], ["un"], ["1"], ["la"]) else i + 1
        return -15 if mots[j:j + 1] == ["quart"] else -minutes_en_chiffres(j)
    return minutes_en_chiffres(i)


def _est_apres_midi(mots: list[str], k: int) -> bool:
    return mots[k] == "midi" and k > 0 and mots[k - 1] == "apres"


def _moitie_du_jour(mots: list[str], i: int, debut: int) -> str | None:
    """« matin » (aussi « matinée », « nuit »), « soir » (aussi « soirée ») ou « apm » (« après-midi », une heure du soir) dit pour l'heure à la place ``i`` (``debut`` : le premier mot après elle) :
    le plus proche après elle, sinon avant elle, dans sa proposition (jamais au-delà d'une ponctuation ni d'une autre heure) ; à défaut, si la parole ne dit qu'une seule précision, elle vaut
    pour toutes les heures qui n'en portent pas une propre, lue dans toute la parole, virgule comprise (« Ce soir, vers huit heures ») ; ``None`` si rien ne le précise (décisions du coordinateur, 02/12 23 h 38 et 23 h 51)."""
    def moitie(k: int) -> str | None:
        if mots[k] in ("matin", "matinee", "nuit"):
            return "matin"
        if _est_apres_midi(mots, k):
            return "apm"
        return "soir" if mots[k] in ("soir", "soiree") else None

    for pas, k in ((1, debut), (-1, i - 1)):  # après l'heure (son « h » passé), puis avant elle
        while 0 <= k < len(mots) and mots[k] != SEPARATEUR and not (pas < 0 and mots[k] == "h"):
            if moitie(k):
                return moitie(k)
            if pas > 0 and (mots[k] == "h" or (mots[k] in ("midi", "minuit") and not _est_apres_midi(mots, k))):
                break
            k += pas
    precisions = {moitie(k) for k in range(len(mots)) if moitie(k)}
    return precisions.pop() if len(precisions) == 1 else None  # 03/12 01 h 50 (a) : une seule précision dans la parole vaut pour toutes ses heures qui n'en portent pas une propre


_JOURS_DITS = {"demain", "lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"}
_PETITS_MOTS_D_UN_DELAI = {"les", "environ", "a", "peu", "pres", "moins", "plus"}


def _est_un_delai(mots: list[str], i: int) -> bool:
    """« dans (les, environ) deux heures », « d'ici (à) deux heures », « en deux heures », « il y a deux heures » : un délai, pas une heure (03/12 01 h 50 (d))."""
    if mots[max(0, i - 3):i] == ["il", "y", "a"]:
        return True
    j = i - 1
    while j >= 0 and mots[j] in _PETITS_MOTS_D_UN_DELAI:
        j -= 1
    if j >= 0 and mots[j] == "en" and mots[j + 1:j + 2] == ["plus"]:
        return False  # « Et en plus à vingt heures » : « en plus » veut dire « de plus », pas un délai (03/12 02 h 11 (g))
    return j >= 0 and mots[j] in ("dans", "ici", "en")


def _un_autre_jour_est_dit(mots: list[str], i: int) -> bool:
    """Un jour (« demain », « samedi ») dit dans la proposition de l'heure à la place ``i`` (jamais au-delà d'une ponctuation)."""
    for pas in (1, -1):
        k = i + pas
        while 0 <= k < len(mots) and mots[k] != SEPARATEUR:
            if mots[k] in _JOURS_DITS:
                return True
            k += pas
    return False


def _soir_nie(mots: list[str], k: int) -> bool:
    """« pas ce soir », « pas le soir », « pas du soir » : un « soir » écarté par le client n'est pas une précision de l'heure."""
    return mots[k] in ("soir", "soiree") and ("pas" in mots[max(0, k - 2):k])


def _midi_contredit_par_le_soir(mots: list[str], i: int) -> bool:
    """« midi » à la place ``i`` et un « soir » qui visent le même jour (03/12 02 h 11 (j), applique (1) du 02/12 23 h 51 et (e) du 03/12 01 h 50) : « midi ce soir », « vers midi et demi ce soir »,
    « samedi soir vers midi » se contredisent ; « pas ce soir, plutôt ce midi » (soir nié), « ce soir c'est complet ? alors demain midi » (un jour dit entre le soir et midi, ou dans la proposition
    de midi quand le soir est dit ailleurs) ne se contredisent pas."""
    mots = [("_" if _soir_nie(mots, k) else m) for k, m in enumerate(mots)]
    if _moitie_du_jour(mots, i, i + 1) != "soir":
        return False
    debut, fin = i, i
    while debut > 0 and mots[debut - 1] != SEPARATEUR:
        debut -= 1
    while fin < len(mots) - 1 and mots[fin + 1] != SEPARATEUR:
        fin += 1
    soirs = [k for k in range(debut, fin + 1) if mots[k] in ("soir", "soiree")]
    if not soirs:
        return not _un_autre_jour_est_dit(mots, i)  # le soir est dit dans une autre proposition : un jour dit avec midi en fait un autre jour
    k = min(soirs, key=lambda x: abs(x - i))
    return not any(mots[j] in _JOURS_DITS for j in range(min(k, i) + 1, max(k, i)))


def heures(mots: list[str], large: bool = True) -> set[tuple[int, int]]:
    """Les heures que ces mots disent (avec ``_mots_avec_les_petits_mots(texte, ponctuation=True)``) : « 20 h », « 20 h 30 », « vingt heures et demie », « et quart », « moins le quart »,
    « moins vingt », « midi », « midi et demi », « minuit ». Le sens (décision du coordinateur, 02/12 23 h 38) : « matin » fixe une heure avant midi, « soir » et « après-midi » une heure du
    soir ; une heure dite de 13 à 23 (ou 0, 24) reste exacte ; de 1 à 12 sans précision, elle vaut aussi son autre moitié de journée (« sept heures » couvre 19 h) si ``large`` ;
    « midi » et « minuit » sont exacts ; « dans une heure », « dans deux heures » ne disent aucune heure. Le nombre qui suit n'est des minutes que collé à l'heure (« vingt heures trente »),
    jamais après un petit mot ou une ponctuation (« vingt heures pour deux » : 20 h, pas 20 h 02) ni devant un mot de personnes (« vingt heures, trente personnes »)."""
    out: set[tuple[int, int]] = set()
    for i, m in enumerate(mots):
        if m.isdigit() and i + 1 < len(mots) and mots[i + 1] == "h" and int(m) <= 24:
            if _est_un_delai(mots, i):
                continue  # « dans une heure », « d'ici une heure » : un délai, pas une heure
            dite, suite = int(m), i + 2
            if not 1 <= dite <= 12:
                base = {dite % 24}
            else:
                moitie = _moitie_du_jour(mots, i, i + 2)
                if dite == 12:
                    if moitie in ("matin", "soir"):
                        continue  # « douze heures du matin / du soir » est ambigu : aucune heure (02/12 23 h 51)
                    base = {12, 0} if large else {12}
                elif moitie == "matin":
                    base = {dite}
                elif moitie in ("soir", "apm"):
                    base = {dite + 12}
                else:
                    base = {dite, dite + 12} if large else {dite}
        elif m in ("midi", "minuit") and not _est_apres_midi(mots, i):
            if m == "midi" and _midi_contredit_par_le_soir(mots, i):
                continue  # « midi ce soir » se contredit : aucune heure (02/12 23 h 51) ; seulement s'ils visent le même jour (03/12 02 h 11 (j))
            base, suite = {12 if m == "midi" else 0}, i + 1
        else:
            continue
        mn = _minutes_apres_l_heure(mots, suite)
        out |= {((h - 1) % 24, 60 + mn) if mn < 0 else (h, mn) for h in base}
    return out


def _mots_de_valeur(texte: object, fins_de_phrase: bool = False) -> list[str]:
    # Pierre 12 (C2) : le signe « € » est gardé AVANT la mise sous forme ASCII, qui le supprimait (« 25 € » se lisait « 25 » sans unité d'argent, refusé)
    s = unicodedata.normalize("NFD", str(texte or "").replace("€", " euros ")).encode("ascii", "ignore").decode().lower().replace("€", " € ")
    # T17 : ce seul ``re.sub`` couvre aussi le cas général (un chiffre, la virgule, un chiffre : « 24,05 ») ; « 24,5 € » est 24,50 € (un seul chiffre après la virgule, devant une unité d'argent : les dixièmes), pas 24,05 ; hors argent la lecture ne change pas (« 1,5 kg »)
    s = re.sub(r"(\d)[,.](\d)((?!\d)(?=\s*(?:euros?|centimes?)\b))?", lambda m: f"{m[1]} virgule {m[2]}" + ("" if m[3] is None else "0"), s)
    # C6 : une ponctuation entre deux nombres les sépare (« pour quatre, vingt heures » : 4 puis 20, jamais 80) ; elle reste un mot (``SEPARATEUR``), qui n'est pas un nombre
    return re.sub(r"[^a-z0-9€| ]", " ", s.translate(_PONCTUATION_EN_SEPARATEUR_ET_FINS if fins_de_phrase else _PONCTUATION_EN_SEPARATEUR)).split()


_PONCTUATION_EN_SEPARATEUR = str.maketrans({c: f" {SEPARATEUR} " for c in ",;.!?"})  # chaque signe devient le mot ``SEPARATEUR`` (``_mots_de_valeur``)
_PONCTUATION_EN_SEPARATEUR_ET_FINS = str.maketrans({**{c: f" {SEPARATEUR} " for c in ",;"}, **{c: f" {FIN_DE_PHRASE} " for c in ".!?"}})  # idem, mais « . ! ? » deviennent ``FIN_DE_PHRASE``


def _est_nombre(w: str) -> bool:
    return w.isdigit() or w in UNITES or w in DIZAINES or w in ("cent", "cents", "mille", "virgule")


def _valeur(mots: list[str]) -> str:
    if all(w.isdigit() for w in mots):
        return "".join(mots) if len(mots) > 1 else str(int(mots[0]))
    total, courant = 0, 0
    for i, w in enumerate(mots):
        if i and w in ("vingt", "vingts") and mots[i - 1] == "quatre":
            courant += 76  # « quatre vingts » : le 4 déjà compté et les 20 de « vingts » font 80 (sinon 24)
        elif w.isdigit():
            courant += int(w)
        elif w in UNITES:
            courant += UNITES[w]
        elif w in DIZAINES:
            courant += DIZAINES[w]
        elif w in ("cent", "cents"):
            courant = (courant or 1) * 100
        elif w == "mille":
            total += (courant or 1) * 1000
            courant = 0
        elif w == "virgule":
            total, courant = (total + courant) * 100, 0
    return str(total + courant)


def lire_un_nombre(mots: list[str]) -> int | None:
    """C5 : le nombre entier que ces mots disent (« mille deux cents », « quatre vingt dix », chiffres compris) ; ``None`` s'il y a autre chose qu'un nombre. La seule norme de lecture des
    nombres dits (méthode § 12.2) : la même que celle de « elle l'a dit » et de la garde des chiffres."""
    if not mots or not all(w.isdigit() or (_est_nombre(w) and w != "virgule") for w in mots):
        return None
    return int(_valeur(list(mots)))


def _avec_les_centimes(mots: list[str]) -> list[str]:
    """T17 : un nombre dit juste après l'unité d'argent est les centimes (« vingt-quatre euros cinquante » = 24,50 € = « 24 virgule 50 »), jamais une somme de plus aux euros
    (avant : 74). Le mot ``virgule`` s'insère entre les euros et les centimes ; l'unité, « et » et une virgule déjà dite ne changent rien."""
    out, vu_l_unite, virgule = [], False, "virgule" in mots
    for x in mots:
        if x in ARGENT:
            vu_l_unite = bool(out)
        elif x != "et":
            if vu_l_unite and not virgule:
                out.append("virgule")
                virgule = True
            out.append(x)
    return out


def lecture_a_virgule_decimale(texte: object) -> str | None:
    """T17 (reprise R1) : la lecture où chaque virgule qui sépare deux nombres, le second suivi d'une unité d'argent, est la virgule des centimes (« vingt-quatre, cinquante euros » = 24,50 €,
    jamais 74 ; « vingt, cinquante-quatre euros » = 20,54 €, donc pas 24,50 €). Le texte en mots, ``virgule`` à la place de chaque ponctuation retenue, les autres ponctuations restent
    ``SEPARATEUR`` (un point ne colle pas deux nombres, et n'est jamais la virgule des centimes : seules « , » et « ; » le sont) ; ``None`` s'il n'y a pas de tel cas."""
    w = _mots_de_valeur(texte, fins_de_phrase=True)
    centimes = set()
    for s in range(1, len(w) - 1):
        if w[s] != SEPARATEUR or not _est_nombre(w[s - 1]) or w[s - 1] == "virgule":
            continue
        e = s + 1
        while e < len(w) and _est_nombre(w[e]) and w[e] != "virgule":
            e += 1
        if e > s + 1 and e < len(w) and w[e] in ARGENT:
            centimes.add(s)
    return " ".join("virgule" if i in centimes else (SEPARATEUR if m == FIN_DE_PHRASE else m) for i, m in enumerate(w)) if centimes else None


def valeurs_et_places(texte: object) -> tuple[list[tuple[int, int, str, str]], list[str]]:
    """Les valeurs d'un texte avec leur place (``valeurs_b12.valeurs``) : ``([(début, fin, valeur, genre)], mots)``, ``fin`` comprenant l'unité
    d'argent qui suit ; genre « argent » (suivie d'une unité d'argent, ou après « billet de ») ou « nombre »."""
    w = _mots_de_valeur(texte)
    out, i = [], 0
    while i < len(w):
        if _est_nombre(w[i]) and w[i] != "virgule":
            j = i
            while j + 1 < len(w) and (_est_nombre(w[j + 1]) or (w[j + 1] == "et" and j + 2 < len(w) and w[j] in DIZAINES and w[j + 2] in ("un", "une", "onze"))):  # P2 (audit 22) : « et » ne colle que « vingt et un » ; « 8 et 10 » = deux valeurs
                j += 1
            k, argent = j, False
            while k + 1 < len(w) and w[k + 1] in ARGENT:
                argent = True
                k += 1
                if k + 1 < len(w) and _est_nombre(w[k + 1]):
                    k += 1
                    while k + 1 < len(w) and _est_nombre(w[k + 1]):
                        k += 1
            if not argent and k + 2 < len(w) and w[k + 1] == "en" and w[k + 2] in MOYENS_DITS:
                argent = True  # Pierre 12 (C2) : « 25 en titres », « 50 en espèces » : un montant en argent, sans le mot « euros »
            if i >= 2 and w[i - 2] == "billet" and w[i - 1] == "de":
                argent = True
            num = _avec_les_centimes(w[i:k + 1])
            if num and not (len(num) == 1 and num[0] in ("un", "une") and not argent):
                out.append((i, k, _valeur(num), "argent" if argent else "nombre"))
            i = k + 1
        else:
            i += 1
    return out, w


_UNITES_D_UNE_HEURE = frozenset({"h", "heure", "heures"})


def places_d_une_heure(places: list[tuple[int, int, str, str]], mots: list[str]) -> set[int]:
    """Q-N23 (06/12 02 h 00) : les rangs, dans ``places``, des valeurs qui sont une HEURE dite en nombres : le nombre suivi de « h » ou « heure(s) » (« 20 h », « 20 heures »), et
    le nombre collé derrière cette unité (« 20 h 30 » : le 30). Une heure n'est jamais une quantité."""
    rangs: set[int] = set()
    for r, (debut, fin, _, genre) in enumerate(places):
        if genre != "nombre":
            continue
        if mots[fin + 1:fin + 2] and mots[fin + 1] in _UNITES_D_UNE_HEURE or (r - 1 in rangs and debut >= 1 and mots[debut - 1] in _UNITES_D_UNE_HEURE and places[r - 1][1] + 1 == debut - 1):
            rangs.add(r)
    return rangs


def valeurs(texte: object) -> list[tuple[str, str]]:
    """Les valeurs d'un texte (valeurs_b13.valeurs) : [(valeur, genre)], genre « argent » (suivie d'une unité d'argent, ou après « billet de »)
    ou « nombre »."""
    return [(v, g) for _, _, v, g in valeurs_et_places(texte)[0]]


def _chiffres_dits(textes: Iterable[str]) -> str:
    """Les chiffres dits, dans l'ordre (un téléphone dicté un par un ou par paires : « zéro six, douze, trente-quatre »)."""
    flux = []
    for t in textes:
        for m in _nombres(norm(t).split()):
            if m.isdigit():
                flux.append(m)
    return "".join(flux)


def _texte_dit(valeur: str, textes: list[str], lire_l_heure: bool = False) -> bool:
    dit = forme(" ".join(textes))
    v = forme(valeur)
    # INV-31b (Pierre 02/12 21 h 31) : l'heure se lit avant le retrait des petits mots, parole par parole : « vingt heures pour deux » est 20 h, jamais 20 h 02
    # D'autres façons de dire l'heure (« et demie », « et quart », « moins le quart », « midi », « minuit ») : la valeur se lit exacte, ce qu'elle a dit selon son sens (``heures``)
    # Décision du coordinateur (02/12 23 h 38) : seulement pour la case de l'heure ; une adresse ou une consigne qui contient « midi » vérifie tous ses chiffres
    hv = heures(_mots_avec_les_petits_mots(valeur, ponctuation=True), large=False) if lire_l_heure else set()
    if hv:
        if not any(hv & heures(_mots_avec_les_petits_mots(t, ponctuation=True)) for t in textes):
            return False
        v = [m for m in v if not (m.isdigit() or m == "h")]
    ensemble = set(dit)
    return all(m in ensemble for m in v)


def _nombres_dits(parole: str, avec_les_heures: bool) -> list[str]:
    """Les nombres d'une parole ; sans ses heures (``places_d_une_heure``) quand ``avec_les_heures`` est faux."""
    places, mots = valeurs_et_places(parole)
    heures_dites = set() if avec_les_heures else places_d_une_heure(places, mots)
    return [v for r, (_, _, v, _) in enumerate(places) if r not in heures_dites]


def valeur_dite_par_elle(valeur: object, case: str, paroles: Iterable[str], dit_par_le_code: Iterable[str] = (), *, heure: bool = False) -> bool:
    """Vrai si la valeur de cette case se retrouve dans ce qu'elle a dit dans l'appel (ou, pour un texte, dans ce que le code a dit).
    Q-N23 : pour un nombre, une heure qu'elle a dite (« 20 h », « 20 h 30 ») ne vaut jamais une quantité ni une durée : elle ne couvre qu'une valeur dite elle-même comme heure (``heure``)."""
    paroles = [str(p) for p in paroles or () if p]
    if valeur is None or (isinstance(valeur, str) and not valeur.strip()):
        return True
    if case in CASES_DU_TELEPHONE:
        chiffres = re.sub(r"\D", "", str(valeur))
        if len(chiffres) < 4:
            return False
        dits = _chiffres_dits(paroles)
        return chiffres[-9:] in dits
    if case in CASES_DE_L_ARGENT:
        try:
            v = str(round(float(valeur)))
        except (TypeError, ValueError):
            return False
        return any((v, "argent") in valeurs(p) for p in paroles)
    if case == CASE_D_UN_NOMBRE:
        return any(str(valeur) == v for p in paroles for v in _nombres_dits(p, heure))
    textes = paroles + [str(t) for t in dit_par_le_code or () if t]
    return _texte_dit(str(valeur), textes, lire_l_heure=case == CASE_DE_L_HEURE)
