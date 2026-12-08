"""[.mark] Module Restauration, lot 7 (E-14, E-15) : les quatorze allergènes, dits en français, pour le geste ``voir_produit``.

Le moteur de commande ne connaît pas le mot « allergène » : il lit des ``signalements`` (liste de ``{code, libelle, mots}``) que la source lui
donne. ``None`` = INCONNU (la fiche du produit ne le dit pas : jamais dit « sans »), ``[]`` = connu, aucun.
"""

from __future__ import annotations

import re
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
    "gluten": ("cœliaque", "coeliaque"),
    "crustaces": ("fruits de mer", "fruit de mer"),
    "mollusques": ("fruits de mer", "fruit de mer"),
}
_MOTS_PARLES: dict[str, tuple[str, ...]] = {c: mots + _MOTS_DE_L_APPELANT.get(c, ()) for c, (_, mots) in LES_QUATORZE.items()}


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
    "je suis ai allergique allergiques allergie allergies intolérant intolérante intolérance intolerance a au aux à de du des d la le les l un une en très "
    "sévère severe forte fort grave pour moi mon ma mes sinon aussi même meme".split()
)


def _mot_present(mot: str, bas: str) -> bool:
    return re.search(rf"(?<!\w){re.escape(mot.casefold())}s?(?!\w)", bas) is not None


def codes_dits(texte: str) -> tuple[list[str], bool]:
    """A1 : TOUS les codes des quatorze que l'appelant nomme (« gluten et arachides », « le lactose et les cacahuètes »), au mot entier (« laitue » n'est pas du lait),
    dans l'ordre de la carte des quatorze ; et si une partie de ce qu'il dit n'est PAS reconnue (« gluten et kiwi ») : alors le fait est « à confirmer par l'équipe »
    (jamais une allergie passée sous silence). Une phrase sans aucun code est ``([], True)`` seulement quand elle porte un mot autre que de liaison."""
    bas = _sans_faux_amis(texte.casefold())
    trouves = [code for code, mots in _MOTS_PARLES.items() if any(_mot_present(m, bas) for m in mots)]
    inconnu = False
    for morceau in _COUPURES.split(bas):
        if not morceau.strip():
            continue
        if any(_mot_present(m, morceau) for mots in _MOTS_PARLES.values() for m in mots):
            continue
        # un morceau sans code reconnu : il compte seulement s'il porte autre chose que des mots de liaison (« allergique à » seul ne dit rien)
        if [m for m in re.findall(r"[\w'’-]+", morceau) if m.replace("'", "").replace("’", "") not in _MOTS_VIDES and m not in _MOTS_VIDES]:
            inconnu = True
    return trouves, inconnu


# Lot R2 : « cœliaque », « réaction aux X », « plus le droit de manger » et « ne peux plus manger » signalent une allergie actuelle (« je ne suis PLUS
# allergique » reste une négation : ``_NIE_UNE_ALLERGIE``, plus bas, la lit avant).
_VOCABULAIRE_FORT = (
    r"allergiques?|intol[ée]rant(?:e|es|s)?|c(?:œ|oe)liaques?|ne supporte pas|supporte pas|peu[xt] pas manger|peu[xt] plus manger|pas le droit de manger|"
    r"plus le droit de manger|r[ée]actions?\s+(?:allergiques?\s+)?(?:aux?|à)"
)
_SIGNALE_UNE_ALLERGIE = re.compile(r"(?<!\w)(?:allergies?|intol[ée]rances?|" + _VOCABULAIRE_FORT + r")(?!\w)")
# Lot E (E5) : un signalement FORT (la personne parle d'elle ou d'un proche), qui compte même dans une question (« vous avez quoi sans gluten je suis allergique »).
# « allergie(s) » seul, dans une question, est une demande d'information (« vous avez la liste des allergies ? ») : pas un signalement.
_SIGNALE_FORT = re.compile(r"(?<!\w)(?:" + _VOCABULAIRE_FORT + r")(?!\w)")
# E4 : « plus » (« je ne suis plus allergique ») et « jamais été » s'ajoutent à la négation.
_NIE_UNE_ALLERGIE = re.compile(
    r"(?<!\w)(?:pas|plus|aucune?|sans|jamais)\s+(?:(?:été|ete)\s+)?(?:d['e]\s*|de\s+|d\s+)?(?:allergies?|allergiques?|intol[ée]rant(?:e|es|s)?|intol[ée]rances?)(?!\w)"
    # Lot R2 : « allergique à rien », « intolérant à aucun aliment » nient aussi.
    r"|(?<!\w)(?:allergiques?|intol[ée]rant(?:e|es|s)?)\s+(?:[àa]|de)\s+(?:rien|aucune?)(?!\w)"
)
# Une proposition qui nie ce qu'elle nomme sans mot de signalement (« mais pas au lait », « ni aux noix », « au lait non plus »).
# « sans » n'en est pas : la personne allergique nomme justement ce qu'elle veut sans (« vous avez quoi sans gluten ? je suis allergique »).
_NIE_SIMPLEMENT = re.compile(r"(?<!\w)(?:pas|plus|jamais|ni|aucune?|non plus)(?!\w)")
# Les coupures d'une phrase (ConText) ; celles de CONTRASTE rouvrent ce qu'une négation avait fermé (« pas au gluten MAIS au lait »).
# Lot R2 : « à part » agit comme « sauf » (« pas d'allergie, à part le gluten »).
_CONTRASTE = r"(?<!\w)(?:mais|par contre|en revanche|alors que|sauf|[àa] part(?!\s+(?:ça|ca|cela|ceci|ce|tout)(?!\w)))(?!\w)"
# Lot R2 : « c'est mon fils qui l'est » ouvre une proposition même sans virgule (le renvoi à un proche).
_RENVOI_COUPE = r"(?<!\w)c'est\s+(?:mon|ma|mes|son|sa|ses)\s+\w+\s+qui\s+(?:l'est|l'a|en\s+(?:a|souffre))(?!\w)"
_COUPE_PROPOSITIONS = re.compile(r"([,;.!?])|(" + _CONTRASTE + r")|(" + _RENVOI_COUPE + r")")
_FINIT_PAR_UN_OUI = re.compile(r"(?<!\w)(?:si|oui)\s*[.!]?\s*$")
# Lot R2 : un « si » (« si », « ah si », « enfin si ») qui OUVRE une proposition après une négation de l'allergie la rouvre, elle et la suite (« pas d'allergie, enfin si,
# les crevettes »). Pas un « si » de condition (« si vous pouvez », « si j'ai le choix »).
_ROUVRE_PAR_UN_SI = re.compile(
    r"^\s*(?:(?:ah|enfin|bah|ben|euh|oh)\s+)*si(?!\w)(?!\s+(?:(?:vous|tu|on|je|il|elle|ils|elles|nous|ça|ca|cela|y)(?!\w)|j'|c'|l'))"
)
# Lot R2 : le renvoi à soi ou à un proche (« c'est mon fils qui l'est », « ma femme oui », « moi c'est le gluten ») : l'allergène nommé juste avant, dans une
# proposition niée ou une question, compte. « mon fils aussi », « ma femme non plus » CONFIRMENT la négation : pas un renvoi.
# « moi c'est ... » après une négation ne compte que s'il nomme un des quatorze (« pas d'allergie, moi c'est la margherita » : rien ; Evan, 08/12 : un mot
# inconnu juste après « pas d'allergie » n'est pas soufflé, Gemma entend la phrase).
_MOI_C_EST = re.compile(r"^\s*moi\s+c'est(?!\w)")
_RENVOI = re.compile(
    r"^\s*(?:c'est\s+(?:mon|ma|mes|son|sa|ses)\s+\w+\s+qui\s+(?:l'est|l'a|en\s+(?:a|souffre))|moi\s+c'est|(?:mon|ma|mes|son|sa|ses)\s+\w+(?:\s+\w+)?\s+(?:oui|l'est))(?!\w)"
)
# Lot R2 : « pas sans allergie » est une double négation, pas une négation (« je ne suis pas sans allergie, j'ai le gluten »).
_PAS_SANS = re.compile(r"(?<!\w)pas\s+sans\s+(?=allergi|intol[ée]ran)")
_QUESTION_EN_TETE = re.compile(
    r"^\s*(?:est[- ]ce qu(?:e|')|qu'est[- ]ce|c'est quoi|c'est combien|combien|vous avez|vous faites|avez[- ]vous|y a[- ]t[- ]il|vous g[ée]rez|quel(?:le)?s?|comment)(?!\w)"
)


def _propositions(bas: str) -> list[tuple[str, bool]]:
    """(texte, ouverte par un contraste) pour chaque proposition ; le « ? » reste dans la proposition qu'il ferme, un renvoi (« c'est mon fils qui ») ouvre la sienne."""
    sortie, debut, contraste = [], 0, False
    for m in _COUPE_PROPOSITIONS.finditer(bas):
        fin = m.end() if m.group(1) else m.start()
        if bas[debut:fin].strip(" ,;."):
            sortie.append((bas[debut:fin], contraste))
        contraste = bool(m.group(2))
        debut = m.start() if m.group(3) else m.end()
    if bas[debut:].strip(" ,;."):
        sortie.append((bas[debut:], contraste))
    return sortie


# « pas de noix », « aucune trace de moutarde » : après un « je suis allergique » sans allergène, c'est l'allergène lui-même (« pas au lait » nie l'allergie : non).
_EVITE = re.compile(r"(?<!\w)(?:pas|jamais|aucune?(?:\s+trace)?)\s+(?:de|d'|du|des)\s*(?!\s)")


def _signale(proposition: str) -> bool:
    """La proposition SIGNALE une allergie : un mot de signalement, et si c'est une question, un signalement fort OU un allergène nommé (« vous avez noté mon allergie
    au gluten ? » ; « vous avez la liste des allergies ? » est une demande d'information, pas un signalement)."""
    return bool(_SIGNALE_UNE_ALLERGIE.search(proposition)) and (
        not _est_une_question(proposition) or bool(_SIGNALE_FORT.search(proposition)) or bool(codes_dits(proposition)[0])
    )


def _est_une_question(proposition: str) -> bool:
    return "?" in proposition or _QUESTION_EN_TETE.search(proposition) is not None


def signalement_d_allergie(texte: str) -> list[str] | None:
    """1t.4 (une seule voix), réécrit au lot E (lecture sûre) : un client SIGNALE-t-il une allergie ? ``None`` : aucun signalement (aucun mot, ou tous
    niés : « pas d'allergie »), Gemma juge, le code ne souffle rien. Sinon les codes de ``codes_dits`` (liste vide : « je suis allergique » seul).
    Lu proposition par proposition (ConText) : une proposition NIÉE ne compte pas ; une proposition-QUESTION ne compte que si elle porte un signalement fort ;
    après un signalement affirmé, toute proposition non niée compte (en rater une est dangereux, une fausse alerte coûte une question) ; après un
    signalement seulement nié, seule une proposition ouverte par un contraste (« mais », « par contre ») ou finie par « si » compte."""
    bas = _PAS_SANS.sub("avec ", (texte or "").casefold().replace("’", "'"))
    propositions = _propositions(bas)
    affirme = any(_signale(p) and not _NIE_UNE_ALLERGIE.search(p) for p, _ in propositions)
    retenues: list[str] = []
    nie_vu = rouvert = False
    avant: str | None = None  # la proposition d'avant, si elle parlait d'allergie (niée, question ou affirmée) : un renvoi lui rend son allergène
    for p, contraste in propositions:
        porte = _SIGNALE_UNE_ALLERGIE.search(p)
        precedente, avant = avant, (p if porte else None)
        if precedente and _RENVOI.search(p):
            if _MOI_C_EST.search(p) and _NIE_UNE_ALLERGIE.search(precedente) and not codes_dits(p)[0]:
                continue
            retenues += [precedente, p]
            continue
        if _NIE_UNE_ALLERGIE.search(p):
            nie_vu, rouvert = True, False
            continue
        if _est_une_question(p) and not affirme:
            continue
        if porte:
            retenues.append(p)
        elif _NIE_SIMPLEMENT.search(p):
            # « je suis allergique, pas de noix surtout » : tant qu'aucun allergène n'est nommé, « pas de X » le nomme (jamais après un contraste : « mais pas au lait »)
            if affirme and not contraste and _EVITE.search(p) and not codes_dits(" , ".join(retenues))[0]:
                retenues.append(p)
            continue
        elif affirme or rouvert or (nie_vu and (contraste or _FINIT_PAR_UN_OUI.search(p) or _ROUVRE_PAR_UN_SI.search(p))):
            retenues.append(p)
            if nie_vu and (_FINIT_PAR_UN_OUI.search(p) or _ROUVRE_PAR_UN_SI.search(p)):
                rouvert = True
    if not affirme and not retenues:
        return None
    return codes_dits(" , ".join(retenues))[0]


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
