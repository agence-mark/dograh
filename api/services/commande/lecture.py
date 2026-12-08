"""[.mark] Mécanisme commun : ce que dit l'appelant, découpé en quantités et en morceaux (lot 5, W16 : aucun article perdu).

« deux filtres et un joint 33 mm, trois vis » -> ``[(2, "filtres"), (1, "joint 33 mm"), (3, "vis")]``. Les nombres dits en
lettres sont lus par ``text_to_num`` (déjà utilisé par le fork). Un nombre suivi d'une unité (« 33 cl ») n'est jamais une quantité.
Le découpage ne décide de rien : le moteur essaie aussi le texte entier quand un morceau est introuvable (un nom qui contient « et »).
"""

from __future__ import annotations

import re
from typing import NamedTuple

# Lot E (E10) : « plus » après un verbe de commande ou une négation (« je veux plus de veste », « je n'en prends plus ») est une
# négation, pas un « et » : il ne coupe pas, et la lecture du contexte l'étiquette ``ANNULE``. « une chemise plus une cravate » coupe toujours.
_PLUS_QUI_AJOUTE = r"(?<!veux )(?<!veut )(?<!voulez )(?<!prends )(?<!prend )(?<!prenez )(?<!mets )(?<!mettez )(?<!ne )(?<!pas )\bplus\b"
_SEPARATEURS = re.compile(r"\s*(?:,|;|\bet\b|\bpuis\b|" + _PLUS_QUI_AJOUTE + r"|\bainsi que\b)\s*", re.IGNORECASE)
_UNITES = r"(?:cl|centilitres?|ml|l|litres?|g|grammes?|kg|cm|euros?|€)(?![a-zà-ÿ])"
# Les petits nombres dits en lettres en tête de morceau : ``text_to_num`` laisse « deux » seul en lettres, on les lit ici.
_MOTS = {
    "un": 1, "une": 1, "deux": 2, "trois": 3, "quatre": 4, "cinq": 5, "six": 6, "sept": 7, "huit": 8, "neuf": 9, "dix": 10,
    "onze": 11, "douze": 12, "treize": 13, "quatorze": 14, "quinze": 15, "seize": 16, "vingt": 20,
}
# Lot R2 : la quantité se lit aussi après un verbe de commande (« donnez-moi 3 chemises », « je voudrais deux vestes ») et après une hésitation sur le nombre
# (« euh deux… trois chemises » : le dernier nombre dit remplace le premier). Liste fermée : un mot inconnu devant le nombre n'en fait pas une quantité.
_AMORCE = r"(?:(?:euh+|hum+|bah|ben|donnez|donne|mettez|mets|ajoutez|ajoute|je\s+voudrais|je\s+veux|je\s+prends|je\s+prendrai|je\s+vais\s+prendre|il\s+me\s+faut)(?:[\s-]+moi)?[\s,]+)*"
_NOMBRE_REPRIS = rf"(?:(?:\d{{1,2}}|{'|'.join(_MOTS)})\s*(?:\.{{2,}}|…)\s*)*"
_QUANTITE = re.compile(
    rf"^{_AMORCE}{_NOMBRE_REPRIS}(?:(?P<n>\d{{1,2}})(?!\s*{_UNITES})\s*(?:x|fois)?\s+|(?P<mot>{'|'.join(_MOTS)})\s+)(?P<reste>.+)$", re.IGNORECASE
)


def en_chiffres(texte: str) -> str:
    """Les nombres dits en lettres passent en chiffres (« deux » -> 2, « trente-trois » -> 33) ; « un » et « une » restent."""
    try:
        from text_to_num import alpha2digit

        return alpha2digit(texte, "fr")
    except Exception:  # noqa: BLE001 -- sans la bibliothèque : le texte tel quel, jamais une panne
        return texte


class Morceau(NamedTuple):
    """Un morceau dit : sa quantité, son texte sans la quantité, et le texte tel que dit (« 4 saisons » est peut-être un NOM)."""

    quantite: int
    texte: str
    brut: str


def une_quantite(morceau: str) -> tuple[int, str]:
    """``"2 veste"`` -> ``(2, "veste")`` ; sans quantité : ``(1, morceau)``."""
    m = _QUANTITE.match(morceau.strip())
    if not m:
        return 1, morceau.strip()
    return (int(m["n"]) if m["n"] else _MOTS[m["mot"].casefold()]), m["reste"].strip()


def decouper(texte: str) -> list[Morceau]:
    """Les morceaux d'une phrase de commande, chacun avec sa quantité. Vide : liste vide."""
    texte = en_chiffres((texte or "").strip())
    sortie: list[Morceau] = []
    for morceau in _SEPARATEURS.split(texte):
        if morceau.strip():
            quantite, reste = une_quantite(morceau)
            if reste:
                sortie.append(Morceau(quantite, reste, morceau.strip()))
    return sortie


def morceaux_d_options(texte: str) -> list[Morceau]:
    """Les choix dits d'un article (« sauce barbecue et double fromage ») : mêmes séparateurs, « avec » et « en supplément » en plus."""
    brut = re.sub(r"\b(?:avec|en supplément|supplément|en plus)\b", ",", en_chiffres((texte or "").strip()), flags=re.IGNORECASE)
    sortie = []
    for m in _SEPARATEURS.split(brut):
        if m.strip():
            quantite, reste = une_quantite(m)
            sortie.append(Morceau(quantite, reste, m.strip()))
    return sortie


# Lot R3 (C) : aides propres au souffle, qui ne dit une quantité que si elle est CERTAINE. ``une_quantite`` et ``decouper`` restent tels quels (le moteur
# de commande les lit) ; ces deux aides servent au souffle à se taire dès qu'un nombre n'est pas expliqué.
_NOMBRE = re.compile(rf"(?<![\w-])(?:\d{{1,2}}(?!\d)(?!\s*{_UNITES})|{'|'.join(_MOTS)})(?![\w-])", re.IGNORECASE)
_NOMBRE_EN_TETE = re.compile(rf"^{_AMORCE}{_NOMBRE_REPRIS}(?P<avec>(?P<nb>\d{{1,2}}(?!\d)(?!\s*{_UNITES})|{'|'.join(_MOTS)})\s+.+)$", re.IGNORECASE)


def _valeur(nombre: str) -> int:
    return int(nombre) if nombre.isdecimal() else _MOTS[nombre.casefold()]


def nombres_de(texte: str) -> set[int]:
    """Les nombres dits dans un texte (« 4 Fromages » -> {4}), hors des mesures (« 33 cl »)."""
    return {_valeur(n) for n in _NOMBRE.findall(en_chiffres(texte or ""))}


def nombre_en_tete(morceau: str) -> tuple[int, str] | None:
    """C.1 : un morceau qui commence (après l'amorce) par un nombre rend ce nombre et le texte À PARTIR de lui (« je voudrais 4 fromages » ->
    ``(4, "4 fromages")``), pour chercher d'abord le nom entier ; sans nombre en tête : ``None``."""
    m = _NOMBRE_EN_TETE.match(morceau.strip())
    return (_valeur(m["nb"]), m["avec"].strip()) if m else None


def nombre_en_trop(reste: str, nom: str, *, quantite_lue: bool = True) -> bool:
    """C.2 à C.4 : le texte cherché porte-t-il un nombre que le nom de l'article n'explique pas ? (« oui 2 chemise », « minutes pour choisir une chemise »,
    « 3 chemise » après « euh 2 » : oui ; « 4 fromages » pour « 4 Fromages » : non). Le souffle se tait alors pour ce morceau.
    Quantité non lue (1 par défaut) : « un », « une » ne la contredisent pas (« je prendrais bien une veste » : 1)."""
    en_trop = nombres_de(reste) - nombres_de(nom)
    return bool(en_trop if quantite_lue else en_trop - {1})
