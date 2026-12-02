"""[.mark] Chantier Partie 1, lot 17 : les trous d'un gabarit (D11) et la façon de les remplir.

Deux sortes de ``{{nom}}`` dans les textes d'un gabarit, jamais confondues :

* les **trous** : remplis UNE fois, à l'installation, depuis le formulaire (``donnee``) ou par un calcul nommé (``calcul``) ;
* les **variables d'appel** : laissées telles quelles ; le code les pose à chaque appel (date, ouverture, adresse, zones…).

Un calcul est une fonction nommée et testée de ce module ; ses libellés sont des phrases du lieu, jamais un texte écrit pour l'occasion.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from api.services.gabarits.formulaire import DONNEES as DONNEES_DU_FORMULAIRE

MOTIF = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")

# Le lieu où l'on mange (liste fermée du formulaire, niveau C) ; la valeur par défaut est la salle.
LIEUX_DES_TABLES = ("salle", "terrasse", "salle_et_terrasse", "aucun")
LIEU_PAR_DEFAUT = "salle"


# 10B-f2 (Evan, 30/11 : « un trou vide ne bloque jamais ») : ce que dit le prompt d'une donnée que le formulaire n'a pas. Un FAIT donné au modèle, jamais une phrase
# composée par le code pour la voix ; « à compléter » reste un état du portail et n'entre jamais dans un prompt.
NON_RENSEIGNE = "non renseigné, tu ne peux pas le confirmer"


class TrouManquant(Exception):
    """Un trou du gabarit sans valeur après le remplissage (jamais un texte envoyé avec un trou)."""


def noms_cites(texte: str) -> list[str]:
    """Les noms cités par ``{{…}}`` dans un texte, dans l'ordre, sans doublon."""
    vus: list[str] = []
    for m in MOTIF.finditer(texte or ""):
        if m.group(1) not in vus:
            vus.append(m.group(1))
    return vus


def remplir(texte: str, valeurs: Mapping[str, str], *, trous: set[str]) -> str:
    """Remplace chaque trou de ``trous`` par sa valeur ; une variable d'appel reste telle quelle. Un trou sans valeur : ``TrouManquant``."""

    # D2-31 : une ligne qui n'est QUE un trou dont la valeur est vide disparaît (la ligne d'une étape qui n'est pas installée), sans laisser de ligne vide.
    lignes = []
    for ligne in texte.split("\n"):
        seul = MOTIF.fullmatch(ligne.strip())
        if seul and seul.group(1) in trous and valeurs.get(seul.group(1)) == "":
            continue
        lignes.append(ligne)
    texte = "\n".join(lignes)

    def un(m: re.Match) -> str:
        nom = m.group(1)
        if nom not in trous:
            return m.group(0)
        if nom not in valeurs or valeurs[nom] is None:
            raise TrouManquant(nom)
        return str(valeurs[nom])

    return MOTIF.sub(un, texte)


# --------------------------------------------------------------------------- les calculs nommés


def _lieu(formulaire: Mapping[str, Any]) -> str:
    lieu = formulaire.get("lieu_des_tables") or LIEU_PAR_DEFAUT
    return lieu if lieu in LIEUX_DES_TABLES else LIEU_PAR_DEFAUT


def phrase_du_lieu(formulaire: Mapping[str, Any]) -> str:
    """Où l'on mange et ce qu'on commande, d'après les services ouverts (A), les missions et le lieu des tables (C). La partie « ce qu'on
    commande » reste la variable d'appel ``{{commande_types_ouverts}}`` : le code la dit d'après les types ouverts du moment."""
    services = set(formulaire.get("services") or ())
    if not services:
        return f"({NON_RENSEIGNE})"  # 10B-f2 : aucun service dit, le prompt n'affirme rien (jamais « On ne mange pas sur place » pour un restaurant qui n'a rien déclaré)
    sur_reservation = "prise_de_reservation" in set(formulaire.get("missions") or ())
    commande = bool(services & {"emporter", "livraison"})
    lieu = _lieu(formulaire)
    if "sur_place" not in services or lieu == "aucun":
        debut = "On ne mange pas sur place"
        return f"{debut} : on commande {{{{commande_types_ouverts}}}}." if commande else f"{debut}."
    debut = {
        "terrasse": "Pas de salle : on mange sur la terrasse",
        "salle": "On mange en salle",
        "salle_et_terrasse": "On mange en salle ou sur la terrasse",
    }[lieu]
    if sur_reservation:
        debut += ", sur réservation"
    return f"{debut}, ou on commande {{{{commande_types_ouverts}}}}." if commande else f"{debut}."


def places_du_lieu(formulaire: Mapping[str, Any]) -> str:
    return {
        "terrasse": "les places de la terrasse",
        "salle": "les places de la salle",
        "salle_et_terrasse": "les places de la salle et de la terrasse",
        "aucun": "les places",
    }[_lieu(formulaire)]


def une_table_du_lieu(formulaire: Mapping[str, Any]) -> str:
    return {
        "terrasse": "une table sur la terrasse",
        "salle": "une table",
        "salle_et_terrasse": "une table, en salle ou sur la terrasse",
        "aucun": "une table",
    }[_lieu(formulaire)]


# D2-31 : l'étape que chaque mission installe (les mêmes que ``gabarit.json`` / ``missions`` : un test les compare). ``transfert_d_appel`` et ``renseignements``
# n'installent aucun collègue (le transfert est un outil de l'étape commande, les renseignements sont ceux de l'accueil).
ETAPE_DE_LA_MISSION = {"prise_de_commande": "commande", "prise_de_reservation": "reservation", "suivi_reclamation_message": "service"}
_DEMANDES_DU_SERVICE = "changer ou annuler une commande d'un appel précédent, où en est une commande d'un appel précédent"


def _etapes_installees(formulaire: Mapping[str, Any]) -> set[str]:
    return {ETAPE_DE_LA_MISSION[m] for m in formulaire.get("missions") or () if m in ETAPE_DE_LA_MISSION}


def accueil_ligne_passage(formulaire: Mapping[str, Any]) -> str:
    """D2-31 : ce que l'accueil confie, d'après les étapes installées ; rien d'installé : la ligne disparaît."""
    e = _etapes_installees(formulaire)
    demandes = [*(["une commande"] if "commande" in e else []), *(["une réservation"] if "reservation" in e else []),
                *([f"{_DEMANDES_DU_SERVICE}, une réclamation ou un message"] if "service" in e else [])]
    if not demandes:
        return ""
    liste = ", ".join(demandes)
    ligne = (f"- {liste[0].upper()}{liste[1:]}, même au milieu d'une phrase : ta réponse est uniquement l'appel de l'outil de passage de ce collègue, "
             "avec sa demande en une phrase et ce qu'elle a déjà dit.")
    prises = [x for x, etape in (("une commande", "commande"), ("une réservation", "reservation")) if etape in e]
    return f"{ligne} Tu ne prends jamais toi-même {' ni '.join(prises)}." if prises else ligne


def accueil_ligne_plusieurs(formulaire: Mapping[str, Any]) -> str:
    return "- Plusieurs demandes : tu confies la première ; la suivante se confie quand on te rend la main." if _etapes_installees(formulaire) else ""


def accueil_ligne_motif(formulaire: Mapping[str, Any]) -> str:
    debut = "- Le motif n'est pas clair : une seule question ouverte ; toujours pas clair après deux questions, "
    return debut + ("tu la confies au collègue des messages." if "service" in _etapes_installees(formulaire) else "tu lui dis que tu ne peux pas l'aider davantage.")


def accueil_ligne_parler(formulaire: Mapping[str, Any]) -> str:
    ligne = "- Elle veut parler à quelqu'un sans dire pourquoi : tu lui demandes l'objet de son appel."
    return f"{ligne} Une personne extérieure qui veut joindre le restaurant : c'est un message." if "service" in _etapes_installees(formulaire) else ligne


def ce_que_prend_le_restaurant(formulaire: Mapping[str, Any]) -> str:
    """D2-P3 : le verbe de la ligne « jamais ce qu'a … quelqu'un d'autre » : ce que ce restaurant prend (``commandé``, ``réservé``, les deux) ; ni l'un ni l'autre : ``demandé``."""
    e = _etapes_installees(formulaire)
    if {"commande", "reservation"} <= e:
        return "commandé ou réservé"
    return "commandé" if "commande" in e else "réservé" if "reservation" in e else "demandé"


def accueil_minimum(formulaire: Mapping[str, Any]) -> str:
    """D2-P3 : le minimum de commande se dit seulement si la commande est installée (une réservation seule n'en a pas)."""
    return " Minimum de commande : {{commande_minimum}}." if "commande" in _etapes_installees(formulaire) else ""


def accueil_ligne_paiement(formulaire: Mapping[str, Any]) -> str:
    if "commande" not in _etapes_installees(formulaire):
        return ""
    return "- On règle {{commande_paiements_acceptes}}, au retrait ou à la livraison ; aucun paiement ne se prend au téléphone."


def accueil_ligne_place(formulaire: Mapping[str, Any]) -> str:
    if "reservation" not in _etapes_installees(formulaire):
        return ""
    return "- Elle demande s'il reste de la place ou si elle peut venir sans réserver : c'est une réservation, sans rien dire de la place toi-même."


def accueil_ligne_passage_en_panne(formulaire: Mapping[str, Any]) -> str:
    if not _etapes_installees(formulaire):
        return ""
    return "- L'outil de passage ne répond pas : tu lui dis que tu n'arrives pas à transmettre sa demande pour le moment et tu lui proposes de rappeler dans quelques minutes."


def accueil_ligne_commande_question(formulaire: Mapping[str, Any]) -> str:
    if "commande" not in _etapes_installees(formulaire):
        return ""
    return "- Une commande dite avec une question (une allergie, un plat) : le passage d'abord, avec sa question dans la demande ; le collègue lit et répond."


def reprise_ligne_demande(formulaire: Mapping[str, Any]) -> str:
    e = _etapes_installees(formulaire)
    demandes = [*(["commande"] if "commande" in e else []), *(["réservation"] if "reservation" in e else []),
                *([f"{_DEMANDES_DU_SERVICE}, réclamation, message"] if "service" in e else [])]
    if not demandes:
        return ""
    return f"- Sa dernière phrase porte une demande ({', '.join(demandes)}) : uniquement l'appel de l'outil de passage de ce collègue, tout de suite, sans un mot."


def reprise_ligne_service(formulaire: Mapping[str, Any]) -> str:
    e = _etapes_installees(formulaire)
    if not {"commande", "service"} <= e:
        return ""
    return ("- Une commande d'un appel précédent que la commande vient de te rendre (elle n'a pas pu la retrouver dans cet appel) : le service, pour laisser un message à l'équipe, "
            "jamais à la commande une seconde fois.")


def reprise_ligne_commencee(formulaire: Mapping[str, Any]) -> str:
    e = _etapes_installees(formulaire)
    commencees = [x for x, etape in (("une commande", "commande"), ("une réservation", "reservation")) if etape in e]
    if not commencees:
        return ""
    debut = " ou ".join(commencees)
    return (f"- {debut[0].upper()}{debut[1:]} de cet appel commencée sans être finie (l'état le dit) : quand la demande en cours est traitée, tu proposes de la finir ; "
            "à son accord, l'outil de passage de ce collègue.")


def reprise_ligne_finie(formulaire: Mapping[str, Any]) -> str:
    return "- Une demande finie dans cet appel ne se confie pas une seconde fois, sauf si elle veut la changer." if _etapes_installees(formulaire) else ""


CALCULS = {
    "phrase_du_lieu": phrase_du_lieu, "places_du_lieu": places_du_lieu, "une_table_du_lieu": une_table_du_lieu,
    **{f.__name__: f for f in (accueil_ligne_passage, accueil_ligne_plusieurs, accueil_ligne_motif, accueil_ligne_parler, accueil_ligne_place, ce_que_prend_le_restaurant, accueil_minimum, accueil_ligne_paiement, accueil_ligne_passage_en_panne,
                               accueil_ligne_commande_question, reprise_ligne_demande, reprise_ligne_service, reprise_ligne_commencee, reprise_ligne_finie)},
}


def _donnee(formulaire: Mapping[str, Any], chemin: str) -> Any:
    valeur: Any = formulaire
    for morceau in chemin.split("."):
        valeur = valeur.get(morceau) if isinstance(valeur, Mapping) else None
    return valeur


def valeurs_des_trous(definitions: Mapping[str, Mapping[str, str]], formulaire: Mapping[str, Any], textes_des_styles: Mapping[str, str]) -> dict[str, str]:
    """La valeur de chaque trou du gabarit pour ce formulaire (déjà complété de ses valeurs par défaut). Le style est le PARAGRAPHE de la
    bibliothèque, jamais le nom du style ni une prose libre (D23)."""
    sortie: dict[str, str] = {}
    for nom, d in definitions.items():
        if "constante" in d:
            sortie[nom] = d["constante"]  # un texte écrit UNE fois dans le gabarit, cité par plusieurs textes
        elif "calcul" in d:
            sortie[nom] = CALCULS[d["calcul"]](formulaire)
        elif d.get("liste_fermee") == "styles-agent":
            from api.services.gabarits import styles

            sortie[nom] = textes_des_styles[styles.valider(_donnee(formulaire, d["donnee"]))]
        else:
            valeur = _donnee(formulaire, d["donnee"])
            if valeur is not None and str(valeur).strip():
                sortie[nom] = str(valeur)
            elif d["donnee"].split(".")[0] in DONNEES_DU_FORMULAIRE:
                sortie[nom] = f"({NON_RENSEIGNE})"  # une donnée du formulaire laissée vide : visible, jamais un trou ouvert ni une phrase tronquée
            # une donnée que le formulaire ne connaît pas reste sans valeur : ``TrouManquant`` (la diffusion la refuse, lot 19 bis S5)
    return sortie
