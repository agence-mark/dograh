"""[.mark] Lot E (lecture sûre de la parole) : ce que la personne dit d'une mention, à la manière de ConText (Chapman, 2009), sans modèle.

Une mention (un plat, une ville, un numéro, un jour, une heure) lue dans une phrase reçoit UNE étiquette :
- ``DIT``      : affirmée (« une chemise ») ;
- ``ANNULE``   : niée ou retirée (« pas de chemise », « sauf samedi »), ou remplacée par une correction (« Senlis, non pardon Chantilly » : Senlis) ;
- ``HESITE``   : supposée (« peut-être une chemise », « je crois samedi ») ;
- ``QUESTION`` : demandée (« vous avez des chemise ? », « c'est ouvert samedi ? »).
Les mots déclencheurs portent sur la mention qui les SUIT, jusqu'à une coupure (« mais », « par contre », « , », « . ») ; les faux amis
(« pas de problème », « pas avant », « pas mal ») ne déclenchent rien. ⛔ Zéro faux sûr : dans le doute, la mention n'est pas ``DIT``.
Pur, sans mot du métier, sans horloge, sans base : quelques expressions régulières, moins d'une milliseconde.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

DIT = "dit"
ANNULE = "annule"
HESITE = "hesite"
QUESTION = "question"


@lru_cache(maxsize=512)
def _plat(texte: str) -> str:
    """Minuscules, sans accents, apostrophes droites ; mêmes longueurs que le texte (les positions restent justes)."""
    sortie = []
    for c in texte:
        d = unicodedata.normalize("NFD", c.lower())
        base = "".join(x for x in d if unicodedata.category(x) != "Mn") or c
        sortie.append("'" if base in "’`" else base[0])
    return "".join(sortie)


# Une coupure arrête la portée d'un déclencheur (ConText : « termination terms »).
# « plutôt que » est une coupure : ce qui PRÉCÈDE est gardé, ce qui suit est écarté (« samedi plutôt que dimanche » : samedi), l'inverse d'une correction.
_PLUTOT_QUE = r"plutot qu(?:e\b|')"
_COUPURE = re.compile(r",|;|\.|!|\?|\b(?:mais|par contre|en revanche|alors que|sauf que)\b|\b" + _PLUTOT_QUE)

# Faux amis : une négation qui ne nie pas la mention qui suit.
_FAUX_AMIS = re.compile(
    r"\b(?:pas de (?:probleme|souci)|pas mal|pas grave|pas avant|pas apres|pas plus tard|pas trop|pas plus de \d|pas moins de|n'importe|sans probleme|sans faute|aucun (?:probleme|souci)|sauf erreur|jamais (?:avant|apres|plus tard))\b"
)

_NEGATION = re.compile(
    r"\b(?:pas|(?:veux|veut|voulez|prends|prend|prenez|mets|mettez|ne|n'en|suis|est) plus|jamais|aucune?|sauf|surtout pas|non pas|ni|enlevez|enleve|enlever|retirez|retire|retirer|annulez|annule|annuler|oubliez|oublie|laissez tomber|laisse tomber|" + _PLUTOT_QUE + r")\b"
)
_HESITATION = re.compile(
    r"\b(?:peut[- ]etre|je crois|je pense|j'hesite|hesite|je sais pas|je ne sais pas|sais pas trop|eventuellement|pourquoi pas|ou bien|on verra|si possible|il me semble)\b"
)
# Une question : un « ? » dans la proposition, ou une tournure interrogative en tête.
_QUESTION = re.compile(
    r"^\s*(?:est[- ]ce qu(?:e|')|qu'est[- ]ce|c'est quoi|c'est combien|combien|vous avez|vous faites|avez[- ]vous|il y a|y a[- ]t[- ]il|y a|c'est ouvert|vous etes ouverts?|ca coute|quel(?:le)?s?|quand|ou est|comment)\b"
)

# Une correction (ConText n'en a pas : c'est la réparation de la parole, « reparandum + interregnum + repair »).
_CORRECTION = re.compile(
    r"\b(?:non pardon|non non|non attendez|non attends|enfin non|euh non|ah non|pardon|je veux dire|je voulais dire|ou plutot|plutot(?! qu(?:e\b|'))|finalement|en fait non|en fait|je me suis trompee?|je rectifie|correction|non)\b"
)


@lru_cache(maxsize=512)
def _bornes(texte: str) -> tuple[tuple[int, int], ...]:
    """Les bornes (début, fin) de chaque proposition, coupée aux coupures ; la coupure reste dans la proposition qu'elle FERME."""
    t = _plat(texte)
    bornes, debut = [], 0
    for m in _COUPURE.finditer(t):
        if m.group(0) in ",;.!?":
            fin = m.end()
        else:
            fin = m.start()
        if fin > debut:
            bornes.append((debut, fin))
        debut = fin
    if debut < len(t):
        bornes.append((debut, len(t)))
    return tuple(bornes) or ((0, len(t)),)


def propositions(texte: str) -> list[tuple[int, int]]:
    """Les bornes (début, fin) de chaque proposition, coupée aux coupures ; la coupure reste dans la proposition qu'elle FERME. Gardées en cache
    (le souffle étiquette chaque morceau d'une même phrase : sans cache, la phrase est relue des dizaines de fois)."""
    return list(_bornes(texte))


def _proposition_de(texte: str, debut: int) -> tuple[int, int]:
    for a, b in propositions(texte):
        if a <= debut < b:
            return a, b
    return 0, len(texte)


def _proposition_suivante(t: str, b: int) -> str:
    for x, y in propositions(t):
        if x == b:
            return t[x:y]
    return t[b:]


def est_une_question(proposition: str) -> bool:
    t = _plat(proposition)
    return "?" in t or _QUESTION.search(t) is not None


# Une suite qui AJOUTE (« finalement une veste aussi ») ne remplace rien.
_AJOUT = re.compile(r"\b(?:aussi|en plus|egalement|avec ca|en supplement)\b")


def etiquette(texte: str, debut: int, fin: int, morceau: bool = False) -> str:
    """L'étiquette de la mention ``texte[debut:fin]`` : regarde sa proposition, et les déclencheurs placés AVANT elle dans cette proposition.
    ``morceau`` : la mention est un morceau de commande entier (« pas de veste ») ; ses propres mots de tête comptent aussi."""
    t = _plat(texte)
    a, b = _proposition_de(texte, debut)
    avant = _FAUX_AMIS.sub(" ", t[a:fin] if morceau else t[a:debut])
    if est_une_question(t[a:b]):
        return QUESTION
    # une correction placée APRÈS la mention, dans la même proposition (« Senlis non pardon Chantilly ») : la mention est le reparandum
    apres = t[fin:b]
    m = _CORRECTION.search(apres)
    if m and apres[m.end():].strip(" ,"):
        return ANNULE
    # une correction qui ouvre la proposition SUIVANTE (« deux chemise, non pardon trois ») : idem
    suivante = t[b:]
    m = re.match(r"\s*(?:" + _CORRECTION.pattern + r")", suivante)
    if m and suivante[m.end():].strip(" ,.") and not re.match(r"\s*non\s*[,.]?\s*$", suivante) and not _AJOUT.search(_proposition_suivante(t, b)):
        # « non » seul à la suite ne corrige rien ; « non » suivi d'un « pas » est une négation de la suite, pas une correction de celle-ci
        return ANNULE
    if _NEGATION.search(avant) and not re.search(r"\b(?:non pas|ni)\b", avant[-3:]):
        return ANNULE
    if _HESITATION.search(avant) or _HESITATION.search(t[fin:b]):
        return HESITE
    return DIT


def apres_la_correction(texte: str) -> tuple[str, str]:
    """Une proposition corrigée en elle-même (« une 4 fromages non pardon une reine ») : (le reparandum, la réparation). Sans correction : ("", texte).
    La réparation est le texte après la DERNIÈRE marque ; « non » en tête de phrase (« non, deux chemise ») n'a pas de reparandum."""
    t = _plat(texte)
    dernier = None
    for m in _CORRECTION.finditer(t):
        if t[: m.start()].strip(" ,") and t[m.end():].strip(" ,."):
            dernier = m
    if dernier is None:
        return "", texte
    return texte[: dernier.start()].strip(" ,"), texte[dernier.end():].strip(" ,.")


# Relecture R4 : le retour sur une correction (« une chemise, enfin non, une veste, enfin si, la chemise ») : deux retournements, ce qui reste n'est pas sûr.
_RETOUR = re.compile(r"\b(?:enfin|ah|oh|en fait|finalement|non|mais)\s+si\b|\bsi si\b")


def revient_sur_une_correction(texte: str) -> bool:
    """Une correction suivie d'un retour (« enfin non … enfin si … ») : le souffle se tait sur les articles de la phrase."""
    t = _plat(texte)
    correction = _CORRECTION.search(t)
    return bool(correction and _RETOUR.search(t, correction.end()))


def ouvre_par_une_correction(texte: str) -> str | None:
    """« finalement une chemise », « non pardon trois » : le texte après la marque, sinon ``None``. « non » seul en tête n'est pas une correction
    (c'est une réponse) ; « non pas » est une négation."""
    t = _plat(texte)
    m = re.match(r"\s*(?:" + _CORRECTION.pattern + r")\b", t)
    if not m or re.match(r"\s*non\s+pas\b", t):
        return None
    if re.match(r"\s*non\b", t) and not re.match(r"\s*non (?:pardon|non|attendez|attends)\b", t):
        return None
    reste = texte[m.end():].strip(" ,.")
    return reste or None


def alternatives(texte: str) -> list[str]:
    """« une chemise ou une veste » : les deux branches ; « ou plutôt » est une correction, jamais une alternative. Sans « ou » : [texte]."""
    t = _plat(texte)
    if re.search(r"\bou plutot\b", t):
        return [texte]
    coupes = [m.start() for m in re.finditer(r"\bou(?: bien)?\b", t)]
    if not coupes:
        return [texte]
    morceaux, debut = [], 0
    for c in coupes:
        morceaux.append(texte[debut:c])
        debut = c + (len("ou bien") if t[c:].startswith("ou bien") else 2)
    morceaux.append(texte[debut:])
    return [m.strip(" ,") for m in morceaux if m.strip(" ,")]
