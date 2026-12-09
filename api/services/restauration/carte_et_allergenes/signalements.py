"""[.mark] Module Restauration, lot 7 (E-14, E-15) : les quatorze allergènes, dits en français, pour le geste ``voir_produit``.

Le moteur de commande ne connaît pas le mot « allergène » : il lit des ``signalements`` (liste de ``{code, libelle, mots}``) que la source lui
donne. ``None`` = INCONNU (la fiche du produit ne le dit pas : jamais dit « sans »), ``[]`` = connu, aucun.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

# code (les 14 de la fiche produit, migration 025) -> (libellé dit, mots que l'appelant peut employer)
LES_QUATORZE: dict[str, tuple[str, tuple[str, ...]]] = {
    "gluten": ("le gluten", ("gluten", "blé", "ble", "farine", "céréale", "cereale")),
    "crustaces": ("les crustacés", ("crustacé", "crustace", "crevette", "homard", "langoustine", "crabe")),
    "oeufs": ("les œufs", ("oeuf", "œuf", "oeufs", "œufs")),
    "poissons": ("le poisson", ("poisson", "anchois", "thon", "saumon")),
    "arachides": ("les arachides", ("arachide", "cacahuète", "cacahuete", "cacahouète")),
    "soja": ("le soja", ("soja",)),
    "lait": ("le lait", ("lait", "lactose", "laitage", "produit laitier", "fromage", "crème", "creme", "beurre")),
    "fruits_a_coque": ("les fruits à coque", ("fruit à coque", "fruits à coque", "noix", "noisette", "amande", "pistache", "cajou", "pécan", "pecan")),
    "celeri": ("le céleri", ("céleri", "celeri")),
    "moutarde": ("la moutarde", ("moutarde",)),
    "sesame": ("le sésame", ("sésame", "sesame")),
    "sulfites": ("les sulfites", ("sulfite", "sulfites")),
    "lupin": ("le lupin", ("lupin",)),
    "mollusques": ("les mollusques", ("mollusque", "moule", "huître", "huitre", "escargot", "calamar", "poulpe", "saint-jacques", "saint jacques")),
}


# Ce que l'APPELANT dit en plus des mots de la fiche produit : « cœliaque » dit le gluten, « fruits de mer » dit crustacés et mollusques. Seulement pour
# LIRE sa parole (``codes_dits``) : un nom d'option « cœliaque » n'affirme pas du gluten (``codes_nommes`` reste sur les mots de la fiche).
_MOTS_DE_L_APPELANT: dict[str, tuple[str, ...]] = {
    "gluten": ("céliaque", "celiaque", "cœliaque", "coeliaque"),
    "crustaces": ("fruits de mer", "fruit de mer"),
    "mollusques": ("fruits de mer", "fruit de mer"),
}
_MOTS_PARLES: dict[str, tuple[str, ...]] = {c: mots + _MOTS_DE_L_APPELANT.get(c, ()) for c, (_, mots) in LES_QUATORZE.items()}


def nom_de_l_allergene(code: str) -> str:
    """Le nom d'un des quatorze, sans article, avec ses accents (« fruits_a_coque » -> « fruits à coque ») ; un code inconnu garde ses mots."""
    libelle = LES_QUATORZE[code][0] if code in LES_QUATORZE else code.replace("_", " ")
    return re.sub(r"^(?:le|la|les)\s+|^l['’]\s*", "", libelle)


def signalements_de(allergenes: list[str] | None) -> list[dict[str, Any]] | None:
    """``None`` : la fiche ne dit rien (inconnu). Sinon la liste, vide quand le produit n'en porte aucun."""
    if allergenes is None:
        return None
    return [{"code": c, "libelle": LES_QUATORZE[c][0], "mots": list(LES_QUATORZE[c][1])} for c in allergenes if c in LES_QUATORZE]


def codes_des_signalements(signalements: list[dict[str, Any]] | None) -> list[str] | None:
    """Les codes d'une liste de signalements ; ``None`` reste ``None`` (inconnu : jamais dit « sans »)."""
    return None if signalements is None else [s["code"] for s in signalements]


def codes_nommes(nom: str) -> list[str]:
    """M88 : les codes que le NOM d'une option affirme (« Pistache » → fruits à coque), au mot entier. Sert seulement à dire une PRÉSENCE,
    jamais une absence ; un nom qui dit « sans » n'affirme rien (« pâte sans gluten »)."""
    bas = _sans_faux_amis(nom.casefold())
    if re.search(r"(?<!\w)sans(?!\w)", bas):
        return []
    return [
        code for code, (_, mots) in LES_QUATORZE.items()
        if any(re.search(rf"(?<!\w){re.escape(m.casefold())}s?(?!\w)", bas) for m in mots)
    ]


_COUPURES = re.compile(r"\s*(?:,|;|/|\+|(?<!\w)et(?!\w)|(?<!\w)ainsi que(?!\w)|(?<!\w)puis(?!\w))\s*", re.IGNORECASE)
# Lot E (E8) : ce qu'un mot des quatorze nomme sans être cet allergène ; remplacé AVANT la lecture par ce qu'il est vraiment
# (« noix de coco » : rien ; « noix de Saint-Jacques » : un mollusque, pas un fruit à coque ; « beurre de cacahuète » : l'arachide, pas le lait).
_PAS_UN_ALLERGENE = re.compile(r"(?<!\w)(?:noix de coco|noix de saint[- ]jacques|beurre de cacahu[eè]te|beurre de cacahou[eè]te)(?!\w)", re.IGNORECASE)


def _ce_que_c_est(m: re.Match) -> str:
    dit = m.group(0).casefold()
    if dit.startswith("noix de coco"):
        return "coco"
    if "jacques" in dit:
        return "saint-jacques"
    return "cacahuète"


def _sans_faux_amis(texte: str) -> str:
    return _PAS_UN_ALLERGENE.sub(_ce_que_c_est, texte)
_MOTS_VIDES = frozenset(
    ["je", "suis", "ai", "allergique", "allergiques", "allergie", "allergies", "intolérant", "intolérante", "intolérance", "intolerance", "a", "au", "aux", "à", "de", "du", "des", "d", "la", "le", "les", "l", "un", "une", "en", "très", "sévère", "severe", "forte", "fort", "grave", "pour", "moi", "mon", "ma", "mes", "sinon", "aussi", "même", "meme"]
)


def _un_des(mots: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile(r"(?<!\w)(?:" + "|".join(re.escape(m.casefold()) for m in mots) + r")s?(?!\w)")


# Lot R3 : les mots de chaque code compilés une fois (au mot entier, pluriel en « s » compris ; plus de motif recompilé mot par mot à chaque tour).
_PAR_CODE: dict[str, re.Pattern[str]] = {code: _un_des(mots) for code, mots in _MOTS_PARLES.items()}
_UN_CODE = _un_des(tuple(m for mots in _MOTS_PARLES.values() for m in mots))


def codes_dits(texte: str) -> tuple[list[str], bool]:
    """A1 : TOUS les codes des quatorze que l'appelant nomme (« gluten et arachides », « le lactose et les cacahuètes »), au mot entier (« laitue » n'est pas du lait),
    dans l'ordre de la carte des quatorze ; et si une partie de ce qu'il dit n'est PAS reconnue (« gluten et kiwi ») : alors le fait est « à confirmer par l'équipe »
    (jamais une allergie passée sous silence). Une phrase sans aucun code est ``([], True)`` seulement quand elle porte un mot autre que de liaison."""
    bas = _sans_faux_amis(texte.casefold())
    trouves = [code for code, motif in _PAR_CODE.items() if motif.search(bas)]
    inconnu = False
    for morceau in _COUPURES.split(bas):
        if not morceau.strip():
            continue
        if _UN_CODE.search(morceau):
            continue
        # un morceau sans code reconnu : il compte seulement s'il porte autre chose que des mots de liaison (« allergique à » seul ne dit rien)
        if [m for m in re.findall(r"[\w'’-]+", morceau) if m.replace("'", "").replace("’", "") not in _MOTS_VIDES and m not in _MOTS_VIDES]:
            inconnu = True
    return trouves, inconnu


# Lot R3 (D-15, D-16) : la RÈGLE SIMPLE. Un mot de la famille dit l'allergie ; une négation de la famille couvre seulement son complément immédiat ; tout
# allergène nommé hors de ce complément compte dès qu'un mot de la famille est dit (une fausse alerte coûte une question, une allergie tue se paie cher).
# Gemma entend toujours la phrase entière : le code souffle, il ne décide pas.
_FORTE = (
    r"r[ée]actions?(?:\s+allergiques?)?(?=\s+(?:aux?|[àa])(?!\w))|allergies?|allergiques?|intol[ée]rant(?:e|es|s)?|intol[ée]rances?|"
    r"c(?:œ|oe)liaques?|c[ée]liaques?"
)
_FAIBLE = (
    r"supporte\s+pas|dig[èe]re\s+pas|peu[xt]\s+(?:pas|plus)\s+manger|(?:pas|plus)\s+le\s+droit\s+de\s+manger|(?:me|lui|la)\s+rend\s+malade|"
    r"dangereux\s+pour|attention(?=\s+(?:aux?|[àa])(?!\w))|"
    # Lot R4 (Evan, 09/12) : les mots du corps et du régime, comptés seulement avec un des quatorze ; jamais « sans » seul (« une regina sans fromage »)
    r"anaphylacti\w*|(?:œ|oe)d[èe]mes?|sensibles?(?=\s+(?:aux?|[àa])(?!\w))|r[ée]gime\s+sans|[ée]vit(?:e|es|ent|er|ons|ez)|dig[èe]re\s+mal|"
    r"surtout\s+pas|"
    # Lot R5 (Evan, 09/12) : le vocabulaire large du corps, des soins et de la prudence, toujours compté seulement avec un des quatorze
    r"urticaires?|plaques?|boutons?|rougeurs?|d[ée]mange\w*|gratte\w*|ecz[ée]ma|asthme|crises?|chocs?|"
    r"gonfl\w*|enfl\w*|[ée]touff\w*|respire\s+mal|vomi\w*|malades?|mal\s+au\s+ventre|"
    r"[ée]pi\s*pens?|stylo\s+d'adr[ée]naline|adr[ée]naline|antihistaminiques?|m[ée]decins?|urgences|h[ôo]pital|"
    r"r[ée]agi\w*|r[ée]actions?|(?:tol[èe]re|supporte)\s+(?:pas|mal|plus)|interdi\w*|proscrit\w*|contre[- ]indiqu\w*|"
    r"pas\s+le\s+droit|traces?|dangereu\w*|danger|attention"
)
_FAMILLE = re.compile(rf"(?<!\w)(?:(?P<forte>{_FORTE})|(?P<faible>{_FAIBLE}))(?!\w)")
# La négation qui précède un mot de la famille forte (« pas d'allergie », « jamais été allergique », « personne n'est allergique ») ; « plus d'une allergie »
# n'en est pas une (« une » s'intercale). « pas sans allergie » est une double négation : réécrite en « avec » avant la lecture.
_NIE_AVANT = re.compile(
    r"(?<!\w)(?:pas|plus|aucune?|jamais|sans|ni|z[ée]ro|non|personne\s+(?:n'(?:est|a)|d')|aucune?\s+de\s+(?:nous|vous|eux|elles)\s+n'(?:est|a))"
    r"(?:\s+du\s+tout)?\s*(?:(?:été|ete|eu|être|etre)\s+)?(?:d'\s*|de\s+|d\s+)?$"
)
_A_RIEN = re.compile(r"\s+(?:[àa]|de)\s+(?:rien|aucune?)(?!\w)")  # « allergique à rien », « intolérant à aucun aliment »
# La négation sans mot de la famille, devant le complément d'une allergie (« … mais pas au lait », « ni aux noix ») : « pas de noix » n'en est pas une
# (après « je suis allergique », c'est l'allergène lui-même).
_NIE_ELLIPSE = re.compile(r"(?<!\w)(?:pas|plus|ni|jamais)\s+(?=(?:aux?|[àa])\s)")
_PAS_SANS = re.compile(r"(?<!\w)pas\s+sans\s+(?=allergi|intol[ée]ran)")
# Le complément immédiat : « à / au / aux / de / d' / du / des » (jamais « à part »), puis les mots jusqu'à la première coupure.
_PREPOSITION = re.compile(r"\s*(?:(?:[àa])\s+(?!part(?!\w))(?:la\s+|l')?|aux?\s+|d'|de\s+(?:la\s+|l')?|du\s+|des\s+)")
_POSSESSIF = r"(?:mon|ma|mes|son|sa|ses|notre|nos)"
_COUPE = re.compile(
    r"[,.;:!?]|(?<!\w)j'|(?<!\w)(?:mais|par\s+contre|sauf|[àa]\s+part|si|juste|seulement|moi|c'est\s+(?:plut[ôo]t\s+|surtout\s+)?" + _POSSESSIF + r"|"
    r"pour\s+" + _POSSESSIF + r"|je|on|vous|il|elle|ils|elles|nous|tu|donc|alors|car|parce|quand|comme)(?!\w)"
)
# Les coupures qui ROUVRENT après une négation (D-16) : ce qui suit est lu ; « à part ça / tout » n'en est pas une (« à part ça, une regina »).
_ROUVRE = re.compile(
    r"(?<!\w)(?:mais|par\s+contre|sauf|[àa]\s+part(?!\s+(?:ça|ca|cela|ceci|ce|tout)(?!\w))|si|juste|seulement|moi\s+c'est)(?!\w)"
)
# Une énumération du complément affirmé reprend après une virgule (« allergique aux crevettes, aux moules et au kiwi »).
_REPREND = re.compile(r",\s*(?:et\s+)?(?:aux?\s|[àa]\s+(?:la\s|l'))")
# Le renvoi à un proche (« c'est ma fille », « pour mon mari », « mon fils oui », « mon petit garçon l'est », « ma fille elle si » : pronom de reprise) : liste fermée des proches.
_PROCHES = (
    r"fils|filles?|femme|mari|copine|copain|compagne|compagnon|conjointe?|enfants?|gamine?s?|gar[çc]ons?|b[ée]b[ée]s?|m[èe]re|p[èe]re|maman|papa|"
    r"fr[èe]res?|s(?:œ|oe)urs?|belle[- ]m[èe]re|beau[- ]p[èe]re|neveux?|ni[èe]ces?|cousine?s?|amie?s?|potes?|coll[èe]gues?|voisine?s?|grand[- ]m[èe]re|"
    r"grand[- ]p[èe]re|mamie|papi|papy|fiston|ch[ée]rie?|[ée]pouse|[ée]poux|invit[ée]e?s?|tante|oncle|famille"
)
_UN_PROCHE = rf"{_POSSESSIF}\s+(?:\w+\s+)?(?:{_PROCHES})(?!\w)"
_RENVOI = re.compile(
    rf"(?<!\w)(?:c'est\s+(?:plut[ôo]t\s+|surtout\s+)?{_UN_PROCHE}(?!\s+qui\s+(?!l'est|l'a|en\s+a))|pour\s+{_UN_PROCHE}|"
    rf"{_UN_PROCHE}(?=\s*,?\s*(?:(?:elle|il|lui|eux|elles)\s+)?(?:oui|si|l'est|l'a|en\s+a|qui\s+l'est|qui\s+l'a|qui\s+en\s+a)(?!\w)))"
)
_UN_PROCHE_SEUL = re.compile(rf"(?:{_PROCHES})")  # un proche nommé n'est pas un aliment hors des quatorze
_CONFIRME = re.compile(r"\s*,?\s*(?:\w+\s+)?(?:aussi|non\s+plus|pareil|[ée]galement)(?!\w)")  # « mon fils aussi » : la négation vaut pour lui
# Une question qui ne porte que « allergie(s) » est une demande d'information (« vous avez la liste des allergies ? »), sauf à la 1re personne.
_QUESTION_EN_TETE = re.compile(
    r"^\s*(?:est[- ]ce qu(?:e|')|qu'est[- ]ce|c'est quoi|c'est combien|combien|vous avez|vous faites|avez[- ]vous|y a[- ]t[- ]il|vous g[ée]rez|quel(?:le)?s?|comment)(?!\w)"
)
_PREMIERE_PERSONNE = re.compile(r"(?<!\w)(?:j'|(?:je|mon|ma|mes|moi)(?!\w))")
_ALLERGENE = re.compile(
    r"(?<!\w)(?:" + "|".join(re.escape(m.casefold()) for m in sorted({m for ms in _MOTS_PARLES.values() for m in ms}, key=len, reverse=True)) + r")s?(?!\w)"
)
_NOMBRES = ["un", "une", "deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf", "dix", "douze", "quinze", "vingt"]
# Ce qui, après une coupure qui rouvre, ne nomme rien (« si possible », « moi c'est », « juste deux regina, merci »).
_LIAISON = _MOTS_VIDES | frozenset(
    ["c'est", "c", "est", "ce", "ça", "ca", "cela", "ceci", "tout", "rien", "possible", "merci", "svp", "oui", "non", "si", "bien", "bon", "ben", "bah", "euh", "alors", "donc", "enfin", "voilà", "voila", "plutôt", "plutot", "surtout", "peut-être", "part", "juste", "seulement", "qui", "que", "y", "est", "l'est", "l'a", "lui", "elle", "eux", "pareil", "également", "egalement", "ok", "d'accord", "accord"] + _NOMBRES
)


def _mots(texte: str) -> list[str]:
    return re.findall(r"[\w'’-]+", texte)


def _hors_des_quatorze(texte: str, vides: frozenset[str], est_un_plat: Callable[[str], bool] | None = None) -> list[str]:
    """Les mots d'un morceau d'énumération qui ne nomme aucun des quatorze et ne porte pas que des mots vides (« gluten et kiwi » : ``["kiwi"]``) ; un morceau
    qui est un plat de la carte n'en a pas (D-16 : un plat n'est pas une allergie)."""
    sortie: list[str] = []
    for morceau in _COUPURES.split(texte):
        if not morceau.strip() or _ALLERGENE.search(morceau):
            continue
        reste = [m for m in _mots(morceau) if m not in vides and not m.isdigit() and not _UN_PROCHE_SEUL.fullmatch(m)]
        if reste and not (est_un_plat and est_un_plat(" ".join(reste))):
            sortie += reste
    return sortie


def _fin_du_complement(bas: str, debut: int, affirme: bool) -> int:
    """La fin du complément commencé en ``debut`` : la première coupure ou le mot de la famille suivant ; une énumération affirmée reprend après une virgule."""
    while True:
        coupe, famille = _COUPE.search(bas, debut), _FAMILLE.search(bas, debut)
        fin = min(m.start() for m in (coupe, famille, None) if m is not None) if (coupe or famille) else len(bas)
        if affirme and fin < len(bas) and _REPREND.match(bas, fin):
            debut = fin + 1
            continue
        return fin


def _complement(bas: str, apres: int, affirme: bool) -> tuple[int, int]:
    prep = _PREPOSITION.match(bas, apres)
    if not prep:
        return apres, apres
    return prep.end(), _fin_du_complement(bas, prep.end(), affirme)


def _questions(bas: str) -> list[tuple[int, int]]:
    """Les propositions-questions (finies par « ? » ou ouvertes par un mot de question)."""
    sortie, debut = [], 0
    for m in re.finditer(r"[,.;!?]", bas + "."):
        p = bas[debut:m.end()]
        if p.rstrip().endswith("?") or _QUESTION_EN_TETE.search(p):
            sortie.append((debut, m.end()))
        debut = m.end()
    return sortie


def _dans_un_plat(bas: str, debut: int, fin: int, est_un_plat: Callable[[str], bool]) -> bool:
    """D-16 : l'allergène fait partie d'un nom de plat de la carte (« la quatre fromages ») ; le plat se dit avec au moins un autre mot que lui."""
    jetons = [(m.start(), m.end()) for m in re.finditer(r"[\w'’-]+", bas)]
    dedans = [i for i, (a, b) in enumerate(jetons) if a < fin and b > debut]
    if not dedans:
        return False
    i0, i1 = dedans[0], dedans[-1]
    for taille in range(i1 - i0 + 2, i1 - i0 + 5):
        for a in range(max(0, i1 - taille + 1), min(i0, len(jetons) - taille) + 1):
            b = a + taille - 1
            if re.search(r"[,.;!?]", bas[jetons[a][0]:jetons[b][1]]):
                continue
            autres = [bas[x:y] for x, y in jetons[a:i0] + jetons[i1 + 1:b + 1]]
            if any(m not in _MOTS_VIDES for m in autres) and est_un_plat(bas[jetons[a][0]:jetons[b][1]]):
                return True
    return False


def _lire(texte: str, est_un_plat: Callable[[str], bool] | None) -> tuple[bool, list[str], list[str]]:
    """(signalé, codes, mots hors des quatorze) selon D-15 et D-16."""
    bas = _sans_faux_amis(_PAS_SANS.sub("avec ", (texte or "").casefold().replace("’", "'")))
    questions = _questions(bas)
    familles = []
    for m in _FAMILLE.finditer(bas):
        if m.group("forte") and m.group("forte").startswith("allergie"):
            q = next(((a, b) for a, b in questions if a <= m.start() < b), None)
            if q and not _ALLERGENE.search(bas) and not _PREMIERE_PERSONNE.search(bas, q[0], q[1]):
                continue  # 8 : une demande d'information
        familles.append(m)
    if not familles:
        return False, [], []
    nies: list[tuple[int, int, int]] = []  # (début de la négation, début du complément, fin du complément)
    affirmes: list[tuple[int, int]] = []
    signale = False
    for m in familles:
        if not m.group("forte"):
            continue
        nie = _NIE_AVANT.search(bas, 0, m.start())
        rien = _A_RIEN.match(bas, m.end())
        if nie or rien:
            debut, fin = _complement(bas, rien.end() if rien else m.end(), False)
            nies.append((nie.start() if nie else m.start(), debut, fin))
        else:
            signale = True
            affirmes.append(_complement(bas, m.end(), True))
    for m in _NIE_ELLIPSE.finditer(bas):
        debut, fin = _complement(bas, m.end(), False)
        if fin > debut and not any(a <= m.start() < f for a, _, f in nies):
            nies.append((m.start(), debut, fin))
    hors: list[str] = []
    for debut, fin in affirmes:
        hors += _hors_des_quatorze(bas[debut:fin], _MOTS_VIDES)
    # 4 : les allergènes hors négation (hors des plats de la carte, jamais dans le complément d'une allergie affirmée)
    masques = [(a, f) for a, _, f in nies]
    if est_un_plat:
        for m in _ALLERGENE.finditer(bas):
            if any(a <= m.start() < f for a, f in masques) or any(a <= m.start() < f for a, f in affirmes):
                continue
            if _dans_un_plat(bas, m.start(), m.end(), est_un_plat):
                masques.append((m.start(), m.end()))
    reste, curseur = [], 0
    for a, f in sorted(masques):
        reste.append(bas[curseur:max(a, curseur)])
        curseur = max(curseur, f)
    reste.append(bas[curseur:])
    codes = codes_dits(" , ".join(reste))[0]
    if nies:
        premiere = min(a for a, _, _ in nies)
        # 5 : un renvoi à un proche après une négation rend au complément nié ses allergènes ; « mon fils aussi » confirme la négation
        for r in _RENVOI.finditer(bas, premiere):
            if _CONFIRME.match(bas, r.end()) or re.search(r"(?<!\w)ni\s+$", bas[:r.start()]):
                continue
            signale = True
            codes += [c for _, d, f in nies if f <= r.start() for c in codes_dits(bas[d:f])[0]]
            hors += _hors_des_quatorze(bas[r.end():_fin_du_complement(bas, r.end(), False)], _LIAISON, est_un_plat)
        # 6 : une coupure qui rouvre après une négation, suivie d'un mot hors des quatorze qui n'est pas un plat
        for o in _ROUVRE.finditer(bas, premiere):
            hors += _hors_des_quatorze(bas[o.end():_fin_du_complement(bas, o.end(), False)], _LIAISON, est_un_plat)
    codes = [c for c in _MOTS_PARLES if c in codes]
    return signale or bool(codes) or bool(hors), codes, list(dict.fromkeys(hors))


# Lot R3 (D-16) : le pseudo-code d'un mot d'allergie hors des quatorze (« kiwi ») ; la ligne soufflée le dit « non précisée ».
NON_PRECISEE = "non_precisee"


def signalement_d_allergie(texte: str, est_un_plat: Callable[[str], bool] | None = None) -> list[str] | None:
    """1t.4 (une seule voix), réécrit au lot R3 (D-15, D-16) : ``None`` = aucun signalement (aucun mot de la famille, une famille faible sans allergène,
    une négation simple et seule) ; sinon les codes des quatorze, plus ``"non_precisee"`` quand un mot hors des quatorze est nommé (liste vide : « je suis
    allergique » seul). ``est_un_plat`` (synchrone, carte déjà en mémoire) écarte un allergène qui fait partie d'un nom de plat (« moi c'est la 4 fromages »)."""
    signale, codes, hors = _lire(texte, est_un_plat)
    if not signale:
        return None
    return codes + ([NON_PRECISEE] if hors else [])


def mots_hors_des_quatorze(texte: str, est_un_plat: Callable[[str], bool] | None = None) -> list[str]:
    """Lot R3 (B) : les mots qui ont fait dire « non précisée » (« allergique au kiwi » : ``["kiwi"]``), pour savoir s'ils sont déjà dans la note."""
    return _lire(texte, est_un_plat)[2]


def code_dit(texte: str) -> str | None:
    """Le code de l'allergène que l'appelant nomme (« cacahuètes », « le blé »), ou ``None`` ; le premier quand il en nomme plusieurs (``codes_dits`` les rend tous)."""
    trouves, _ = codes_dits(texte)
    return trouves[0] if trouves else None


# M104 : les régimes que l'appelant peut demander (« végétarien », « halal »). Le format de la carte n'en porte AUCUNE donnée (C26) et aucun ne
# se déduit des quatorze allergènes : ils ne servent qu'à répondre honnêtement « je ne peux pas le garantir », jamais à trier la carte.
# (expression dite à l'appelant, motif reconnu) ; « sans viande », « sans porc » seulement avec « sans » (« une pizza au porc » n'est pas un régime).
LES_REGIMES: tuple[tuple[str, str], ...] = (
    ("végétalien", r"v[ée]g[ée]talien|v[ée]gan"),
    ("végétarien", r"v[ée]g[ée]tarien"),
    ("halal", r"halal"),
    ("casher", r"casher|kasher|cacher"),
    ("sans viande", r"sans\s+(?:de\s+)?(?:la\s+)?viande"),
    ("sans porc", r"sans\s+(?:de\s+)?(?:du\s+)?porc"),
)


# Lot 15 (INF3, INF4) : le code de l'ÉTIQUETTE que la carte peut porter pour un régime dit ; un régime sans étiquette possible (casher, sans viande) n'a pas de code.
CODE_DU_REGIME: dict[str, str] = {"végétalien": "vegetalien", "végétarien": "vegetarien", "halal": "halal"}


def regime_code(texte: str) -> str | None:
    """Le code de l'étiquette du régime que l'appelant nomme, ou ``None`` (aucun régime, ou un régime que la carte n'étiquette pas)."""
    dit = regime_dit(texte)
    return CODE_DU_REGIME.get(dit) if dit else None


def regime_dit(texte: str) -> str | None:
    """Le régime que l'appelant nomme (l'expression à lui redire), ou ``None``."""
    bas = texte.casefold()
    for dit, motif in LES_REGIMES:
        if re.search(rf"(?<!\w)(?:{motif})", bas):
            return dit
    return None
