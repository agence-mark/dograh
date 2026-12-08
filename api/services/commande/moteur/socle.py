"""[.mark] Moteur de la commande : les réglages, le résultat et les petits outils communs aux autres modules du moteur.

Le moteur est découpé par sujet (``moteur/__init__.py`` garde tous les noms publics) ; les gestes sont ceux de l'ancien ``moteur.py``, inchangés.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Iterable

from api.services.actions_communes import phrases_d_information as INFO
from api.schemas.workflow_configurations import DEFAULT_COMMANDE_FOIS_AVANT_LA_SORTIE
from api.services.actions_communes.petits_mots import ARTICLES
from api.services.actions_communes.plafonds import PROPOSITIONS_MAX, QTE_MAX
from api.services.commande import panier as P
from api.services.commande.etape import CLE_ALLERGIE_DE_LA_REPRISE, CLE_DONNEES_GARDEES_AU_CODE
from api.services.commande.resultat import Resultat
from api.services.commande.source import Source
from api.services.phrases.catalogue import APRES_ENREGISTREMENT, MOTIFS as MOTIFS_DES_PHRASES, NUMERO_DICTE_RELU



LONGUEUR_NOTE = 200


@dataclass(frozen=True)
class Reglages:
    """Les réglages de construction du module (registre des modules), lus dans la configuration de l'agent."""

    ordre_impose: bool = True  # la zone avant les articles quand le mode en exige une (W6)
    relecture_en_deux_temps: bool = True
    vente_en_plus: bool = True
    notes_libres: bool = True  # E-35 : « bien cuite », « sauce à part » : une note de ligne, sans prix
    fois_avant_la_sortie: int = DEFAULT_COMMANDE_FOIS_AVANT_LA_SORTIE  # M6 : combien de fois la même chose se redit avant la sortie (message à l'équipe) ; réglage du restaurant, défaut du schéma
    mentions_de_remise: int = 1  # T-08 : combien de fois par appel l'agent parle d'une remise de lui-même (0 : seulement sur demande)
    # M108 : la question qui finit la confirmation d'une commande enregistrée (phrase du code réglable, lue par l'action à l'endroit de l'appel) ;
    # ``None`` ou vide : la confirmation est dite seule.
    question_apres_enregistrement: str | None = MOTIFS_DES_PHRASES[APRES_ENREGISTREMENT].variantes_defaut[0]
    question_numero_dicte: str | None = MOTIFS_DES_PHRASES[NUMERO_DICTE_RELU].variantes_defaut[0]  # DC10 ; None : éteinte
    # M118 : la surcouche de l'agent sur la table standard des mots de taille (``tailles.py``) : ``{mot: rang}``, ``None`` retire un mot.
    mots_de_taille: dict[str, Any] | None = None
    # DC-2, RE-9 (clôture lot 3, écart 9) : deux chiffres du métier, RÉGLAGES DU SITE (``resto_reglage``), posés par ``porte.regles_avec_le_site`` ; le défaut est la valeur d'avant
    quantite_max: int = QTE_MAX  # la quantité maximale d'un article sur une ligne
    nombre_de_propositions: int = PROPOSITIONS_MAX  # les plus proches d'un mot pas trouvé, les choix d'une vente en plus


def _r(statut: str, faits: dict | None = None, suggestion: str = "", manque: str | None = None) -> Resultat:
    return Resultat(statut, faits or {}, suggestion, manque)


def avec_le_panier(resultat: Resultat, p: dict[str, Any], **plus: Any) -> Resultat:
    """Le résultat, avec le résumé du panier : le modèle sait toujours où en est la commande."""
    return Resultat(resultat.statut, {**resultat.faits, "panier": {**P.resume(p), **plus}}, resultat.suggestion, resultat.manque)


# --------------------------------------------------------------------------- #
# finaliser : relire, puis enregistrer
# --------------------------------------------------------------------------- #


@dataclass(frozen=True)
class Appelant:
    """Ce que le code sait de l'appelant, jamais le modèle : le numéro qui s'affiche (E.164, ``None`` s'il est masqué) et l'identifiant de l'appel."""

    telephone_affiche: str | None = None
    appel_id: str | None = None


CLE_NOTES_DU_GREFFIER = "notes_du_greffier"  # dans le panier : ce que le greffier a noté (allergie, consigne), posé par la porte à chaque fiche


def cle_de_la_remise(ref: Any) -> str:
    """La clé d'une remise au journal de ce qui est dit (B3, M5)."""
    return f"remise:{ref}"


def texte_de_l_offre(remise: dict[str, Any]) -> dict[str, str]:
    """Le texte du restaurant pour une remise (la source l'appelle ``phrase``), sous la seule clé que le modèle reçoit (``texte_de_l_offre``) ; vide s'il n'en a pas."""
    return {"texte_de_l_offre": remise["phrase"]} if remise.get("phrase") else {}


def remise_dite(remise: dict[str, Any]) -> dict[str, Any]:
    """Une remise appliquée telle que le modèle la dit (C7 B5, C6 n° 11) : son nom, son montant en centimes et en lettres (``montant_dit``), le texte du restaurant s'il en a un.
    La même forme pour la remise lue et la remise d'un code qui s'applique."""
    from api.services.mots_dits import montant_en_lettres

    return {"nom": remise["nom"], "montant": remise["montant"], "montant_dit": montant_en_lettres(remise["montant"]), **texte_de_l_offre(remise)}


def remises_tombees(avant: list[dict[str, Any]] | None, chiffre: Resultat) -> list[str]:
    """10B-c (audit de Pierre, point 6) : les noms des remises de la commande d'avant (``{ref, nom}``) que le panier chiffré n'a plus ; le modèle le dit avec ses mots."""
    gardees = {x["ref"] for x in chiffre.faits.get("remises") or []}
    return [x["nom"] for x in avant or [] if x.get("ref") not in gardees]


def _le(nom: str, genre: str | None) -> str:
    """« Le filtre », « La vis », « L'écrou » : l'article défini du nom proposé, d'après son genre (sans mot de métier)."""
    if _sans_accent(nom[:1]) in "aeiouyh":
        return f"L'{nom}"
    return f"{'La' if genre == 'f' else 'Le'} {nom}"


# --------------------------------------------------------------------------- #
# La commande enregistrée reste adressable (lot 4, E10, S8 ; A31, M34) : une commande par appel (E30), changée ou annulée selon la prise
# --------------------------------------------------------------------------- #


def commande_de_l_appel(p: dict[str, Any]) -> dict[str, Any] | None:
    """La commande enregistrée dans CET appel (numéro, numéro court, heure annoncée, total), tant qu'elle n'est pas annulée ; ``None`` sinon."""
    commande = p.get("enregistree")
    return commande if isinstance(commande, dict) and commande.get("numero") and not p.get("annulee") else None


# --------------------------------------------------------------------------- #
# voir_produit : la composition et les signalements d'un article (lot 7, E-14, E-15)
# --------------------------------------------------------------------------- #

# Des mots de la langue qui ne nomment rien du catalogue (aucun mot de métier) : ce qui reste nomme une catégorie, un article ou rien.
_MOTS_DE_LA_QUESTION = ARTICLES | {
    "d", "vous", "avez", "auriez", "est", "ce", "que", "qu", "quoi", "qui", "il", "y", "a",
    "en", "pour", "moi", "nous", "quelque", "chose", "choses", "truc", "trucs", "rien", "autre", "aussi", "chez", "votre", "vos",
}
_PAS_SUR = INFO.PAS_SUR


def _mots_significatifs(texte: str) -> list[str]:
    """Les mots qui nomment quelque chose, tels qu'ils sont dits (« des tartes » → ``["tartes"]``)."""
    return [m for m in re.findall(r"[\w-]+", texte) if _sans_accent(m) not in _MOTS_DE_LA_QUESTION]


def _sans_accent(mot: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", mot.casefold()) if unicodedata.category(c) != "Mn")


def racines(texte: str) -> set[str]:
    """Les mots significatifs, sans accent ni marque du pluriel : « Tartes salées » → ``{tarte, salee}``."""
    trouvees: set[str] = set()
    for mot in re.findall(r"[\w-]+", texte):
        m = _sans_accent(mot)
        if m in _MOTS_DE_LA_QUESTION:
            continue
        trouvees.add(m[:-1] if len(m) > 3 and m[-1] in "sx" else m)
    return trouvees


def _meme_mot(nom: str) -> str:
    """La forme comparée d'un nom de rubrique : sans espace, casse ni accent, chaque mot sans son « s » ou « x » final (« Burgers » et « burger », « Tartes salées » et « tarte salee », « Pâtes » et « pate »)."""
    return "".join(m[:-1] if len(m) > 3 and m[-1] in "sx" else m for m in _sans_accent(nom).split())


def rubriques_retenues(rubrique: str | None, noms: Iterable[Any]) -> tuple[list[str], bool]:
    """Lot 9b (E9b-3) : les rubriques que nomme la case ``rubrique`` (une valeur de la liste fermée de l'appel), parmi ``noms`` : toutes celles de ce nom (deux catégories du
    même nom sont une rubrique), comparé sans espace ni casse et au singulier comme au pluriel (coordinateur 05/12 20 h 44 : « burger » est « Burgers », même mot, ce n'est
    pas deviner) ; jamais un autre mot (« pâtes » n'est aucune rubrique d'une carte Burgers + Desserts). ``[]`` : toute la carte. Vrai en second : la valeur n'est pas une
    rubrique de la carte (``autre``, exactement, ou un texte que la liste n'offre pas) : toute la carte, et le fait le dit ; jamais une devinette."""
    from api.services.commande.contrat import AUTRE  # la valeur fermée du contrat ; import local : le contrat lit les textes du gabarit

    if not rubrique:
        return [], False
    if rubrique == AUTRE:
        return [], True  # une catégorie nommée « Autre » se lit par son nom ; la valeur fermée, elle, est « hors de la liste »
    voulu = _meme_mot(rubrique)
    retenues = list(dict.fromkeys(n for n in noms if isinstance(n, str) and _meme_mot(n) == voulu))
    return retenues, not retenues


def articles_de_la_rubrique(articles: list[dict[str, Any]], rubrique: str | None) -> tuple[list[dict[str, Any]], list[str], bool]:
    """Les articles d'un catalogue (``categorie`` : le nom de sa rubrique) que retient la case ``rubrique`` : les articles, les rubriques retenues, et si la valeur est inconnue."""
    retenues, inconnue = rubriques_retenues(rubrique, (a.get("categorie") for a in articles))
    return ([a for a in articles if a.get("categorie") in retenues] if retenues else articles), retenues, inconnue


# --------------------------------------------------------------------------- #
# L'allergie : les faits donnés au modèle par le code (lot 15, D22 ; proposition de Pierre du 19/11, tranchée par Evan le 20/11)
# --------------------------------------------------------------------------- #



# --------------------------------------------------------------------------- #
# retrouver_commande : où en est une commande déjà passée (lot 7, E-15, E-36)
# --------------------------------------------------------------------------- #

STATUTS_PERDUS = frozenset({"refusee", "echec"})  # la commande n'est jamais passée à la préparation : lue par le suivi (``lecture``) et par la porte
# E-36 : à l'appelant on ne dit que « enregistrée » et l'heure. Le modèle reçoit une valeur fermée (``etat``), jamais l'étape brute de la préparation ;
# le statut lu reste au code seul (``statut_lu`` : message urgent, commande perdue), jamais vu par le modèle.
CLE_STATUT_LU = "statut_lu"


def etat_dit(statut: str) -> str:
    """La valeur fermée d'une commande retrouvée, dite au modèle : ``annulee``, ``pas_passee`` (refusée ou en échec) ou ``enregistree`` (toute autre étape)."""
    if statut == "annulee":
        return "annulee"
    return "pas_passee" if statut in STATUTS_PERDUS else "enregistree"


# --------------------------------------------------------------------------- #
# Ce que le module du métier branche sur le mécanisme commun
# --------------------------------------------------------------------------- #


class _Metier:
    """Le moteur commun ne connaît aucun vocabulaire de métier (règle « le vocabulaire du métier vit hors du moteur commun »). Il ne garde que le mécanisme
    générique : « un fait bloquant connu de l'appel », que le module du métier branche par ``enregistrer_metier`` au démarrage (la restauration y branche l'allergie) :

    - ``prealable(source, p, regles)`` : un préalable avant l'enregistrement (``Resultat`` INCOMPLETE) ou ``None`` ;
    - ``faits_a_donner(ctx, source, p, regles, retour)`` : les faits connus de l'appel que le code donne au modèle dans le retour de la fiche ;
    - ``noter_les_faits_donnes(p)`` : les faits que ``faits_a_donner`` a rendus sont notés « donnés », une fois que la parole a choisi un mode où le modèle les reçoit ;
    - ``voir_un_article(source, p, regles, article, a_eviter, *, contient, rubrique, regime, la_liste)`` : ``lire`` d'un article ou d'une recherche dans la carte, selon les
      cases que le modèle a remplies (lot 9b) ; les cases arrivent telles quelles, aucun mot n'en est lu pour choisir ;
    - ``conseiller(source, p, regles, *, rubrique, a_eviter, autres)`` : ``lire`` avec la case ``conseil`` (L4-9, le client qui hésite) : des faits, jamais une phrase."""

    prealable: Any = None
    faits_a_donner: Any = None
    noter_les_faits_donnes: Any = None
    voir_un_article: Any = None
    conseiller: Any = None


METIER = _Metier()


def enregistrer_metier(*, prealable: Any = None, faits_a_donner: Any = None, noter_les_faits_donnes: Any = None, voir_un_article: Any = None,
                       conseiller: Any = None) -> None:
    """La SEULE écriture de ``METIER`` : le module du métier s'inscrit ici au démarrage de chaque processus qui joue des appels (``modules/crochets.au_demarrage``), jamais par un
    effet d'import. Sans argument : plus aucun métier branché (un essai du moteur commun seul)."""
    METIER.prealable, METIER.faits_a_donner = prealable, faits_a_donner
    METIER.noter_les_faits_donnes, METIER.voir_un_article = noter_les_faits_donnes, voir_un_article
    METIER.conseiller = conseiller


async def prealable_du_metier(source: Source, p: dict[str, Any], regles: Reglages) -> Resultat | None:
    return await METIER.prealable(source, p, regles) if METIER.prealable else None


async def faits_du_metier_a_donner(ctx: Any, source: Source, p: dict[str, Any], regles: Reglages, retour: dict[str, Any]) -> Any:
    """Les faits que le métier donne au modèle : rend l'élément de ``Du`` qu'ils posent (``None`` : aucun). La porte l'assemble dans le constat du retour."""
    return await METIER.faits_a_donner(ctx, source, p, regles, retour) if METIER.faits_a_donner else None


def noter_les_faits_donnes(p: dict[str, Any]) -> None:
    if METIER.noter_les_faits_donnes:
        METIER.noter_les_faits_donnes(p)


def allergie_de_la_commande(p: dict[str, Any], pour_le_modele: bool = False) -> str | None:
    """L'allergie de la commande : celle que le greffier a notée dans cet appel, avec celle de la commande d'un autre appel reprise ici (``None`` : aucune). ``pour_le_modele`` (C1, point 7 de Pierre) :
    celle d'une commande retrouvée par deux données (un autre téléphone, peut-être un inconnu) reste au code et sur le ticket ; le modèle ne reçoit que ce que la personne dit dans cet appel."""
    from api.services.commande.note import reunir_les_allergies

    reprise = None if pour_le_modele and p.get(CLE_DONNEES_GARDEES_AU_CODE) else p.get(CLE_ALLERGIE_DE_LA_REPRISE)
    # V10 (1t.3) : la case ``allergie`` de la fiche d'abord (une seule voix), puis l'ancienne note du greffier (agents hors gabarit)
    dite = reunir_les_allergies(p.get("allergie"), (p.get(CLE_NOTES_DU_GREFFIER) or {}).get("allergie"))
    return reunir_les_allergies(dite, reprise)
