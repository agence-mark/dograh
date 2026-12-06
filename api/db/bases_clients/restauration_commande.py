"""[.mark] Module Restauration, lot 2 : les commandes dans le classeur (contrat § 3, § 4).

``enregistrer_commande`` (recalcule TOUT depuis la carte ; un manque à la fois ; verrou anti-doublon),
``changer_statut`` (chemin fermé, ``DEJA_FAIT``), ``statut_commande``, ``commandes_planifiees``.

Montants en centimes, entiers. Le total du modèle n'est jamais pris : un prix donné qui diffère de la carte est refusé
(``prix_different``). L'heure vient de la source d'heure de l'organisation (D6). L'envoi à la caisse n'est PAS fait ici :
l'agent écrit la commande au statut ``retenue`` (§ 17 : elle part à la fin de l'appel, ``caisse/envoi_a_la_fin``) ; un appelant qui donne
``declencher_envoi`` (le portail, l'essai de la prise) l'écrit ``nouvelle`` et l'envoi est appelé APRÈS l'enregistrement validé, avec le numéro.
"""

from __future__ import annotations

import copy
import hashlib
import json
import logging
import re
import uuid
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import asyncpg

from api.db.bases_clients.annonce_heure import heure_dite
from api.services.actions_communes.moyens_de_paiement import ABREGES
from api.services.mots_dits import montant_en_lettres
from api.db.bases_clients.dates_futures import jour_dit
from api.services.commande.briques.article_simple import brique_art1_chiffrer
from api.services.commande.briques import conditions_de_vente, supplement_de_formule, menu_a_taille_liee, lot_a_prix_fixe, choix_entre_deux_contenus, inclus_par_rubrique, a_volonte, livraison_offerte, quota_inclus_puis_payant, option_conditionnelle, prix_par_mode, consigne_et_emballage, produit_au_poids, supplement_selon_la_taille, changer_d_accompagnement, retrait_d_ingredient
from api.services.commande.briques import formule as FO
from api.services.commande.briques.inconnue import regle_inconnue_en_note
from api.services.commande.moteur.reglement import refus_des_titres
from api.services.commande.briques.taille_fixant_le_nombre import appliquer_les_quotas
from api.db.bases_clients.restauration_carte import (
    accord_du_produit,
    carte_du_restaurant,
    etat_combine,
    ruptures_du_restaurant,
)
from api.db.bases_clients.restauration_commun import (
    MODES,
    MORTS_EN_SQL,
    SOURCES,
    Resultat,
    cle_du_client,
    debut_du_jour_de_service_de,
    fuseau_de,
    maintenant,
    poser_session,
    prendre_le_numero_du_jour,
)
from api.db.bases_clients.instantane import oublier
from api.db.bases_clients.restauration_reglage import reglages_de_l_enregistrement, reglages_du_module
from api.db.bases_clients.restauration_remise import au_mieux, remises_applicables, retenir
from api.db.bases_clients.restauration_remise_offre import noter_l_acceptation
from api.db.bases_clients.restauration_vente_proposee import lier_a_la_commande
from api.db.bases_clients.restauration_temps import annonce_pour, creneau_complet
from api.db.bases_clients.restauration_zone import zone_de_l_etablissement

E164 = re.compile(r"^\+[1-9][0-9]{6,14}$")
STATUTS_FINAUX = frozenset({"terminee", "refusee", "annulee", "echec"})

# § 3 : nouvelle → envoyee → recue → acceptee → en_preparation → prete → terminee ; sorties refusee, annulee, echec.
# Une prise remplit ce qu'elle sait : on peut sauter des étapes vers l'avant, jamais revenir en arrière.
CHAINE = ("nouvelle", "envoyee", "recue", "acceptee", "en_preparation", "prete", "terminee")
TRANSITIONS: dict[str, frozenset[str]] = {
    **{etape: frozenset(CHAINE[i + 1 :]) for i, etape in enumerate(CHAINE)},
}
TRANSITIONS["nouvelle"] |= {"refusee", "annulee", "echec"}
TRANSITIONS["envoyee"] |= {"refusee", "annulee", "echec"}
TRANSITIONS["recue"] |= {"refusee", "annulee"}
TRANSITIONS["acceptee"] |= {"annulee"}
TRANSITIONS["en_preparation"] |= {"annulee"}
TRANSITIONS["prete"] |= {"annulee"}
TRANSITIONS["echec"] = frozenset({"envoyee"})  # le renvoi, par la tâche de rattrapage
for _final in ("refusee", "annulee"):
    TRANSITIONS[_final] = frozenset()
# § 17 (Evan, 24/11) : écrite au « oui » par l'agent, la commande attend la fin de l'appel : elle part (``nouvelle``) ou, jamais réaccordée, elle est annulée.
TRANSITIONS["retenue"] = frozenset({"nouvelle", "annulee"})
# Tranche 10B-b : où en est une commande, en quatre mots FERMÉS que le modèle reçoit (jamais l'étape brute de la préparation). Une seule table : la relecture de la caisse
# (``caisse/prises/capacites.py``) en importe les quatre mots. Chaque statut de la base en a un (test : ``TRANSITIONS`` et le CHECK de la migration 054).
MOTS_OU_EN_EST = ("pas_encore_partie", "en_caisse", "prete", "finie")
OU_EN_EST: dict[str, str] = {
    "retenue": "pas_encore_partie", "nouvelle": "pas_encore_partie",
    "envoyee": "en_caisse", "recue": "en_caisse", "acceptee": "en_caisse", "en_preparation": "en_caisse",
    "prete": "prete",
    "terminee": "finie", "annulee": "finie", "refusee": "finie", "echec": "finie",
}
# 10B-c (X11) : pourquoi une commande « finie » ne se change plus, en trois mots fermés (remise, annulée, jamais passée)
RAISON_FINIE: dict[str, str] = {"terminee": "remise", "annulee": "annulee", "refusee": "pas_passee", "echec": "pas_passee"}
LIMITE_DES_COMMANDES_DU_JOUR = 500  # la recherche par concordance lit au plus ces commandes (les plus récentes), jamais toute la table
# Décision d'Evan, 30/11 : le portail ne connaît pas ``retenue`` (la commande n'existe pour lui qu'à la fin de l'appel) ; la route du statut ne publie que ces statuts.
STATUTS_DU_PORTAIL = tuple(sorted(statut for statut in TRANSITIONS if statut != "retenue"))


# T-06 : un groupe « moitiés » (deux choix exactement) ; la règle de prix est un réglage de l'ÉTABLISSEMENT (``resto_reglage.moities_prix``, lot 10), la plus chère par défaut.
REGLES_MOITIES = ("plus_chere", "moyenne", "somme")


def repartir_les_moities(prix: list[int], regle: str) -> list[int]:
    """Le supplément des moitiés (la règle choisit, les prix ne s'additionnent pas) réparti entre elles, pour que la somme des parts soit exactement
    ce supplément : ``plus_chere`` le met sur la moitié la plus chère (0 sur les autres), ``somme`` laisse chaque prix, ``moyenne`` le répartit au centime
    près (le reste sur les premières). Ce que chaque choix porte : la caisse recalcule le même total que nous (D50)."""
    if not prix:
        return []
    if regle == "somme":
        return list(prix)
    if regle == "moyenne":
        total = -(-sum(prix) // len(prix))  # arrondi vers le haut, au centime
        base, reste = divmod(total, len(prix))
        return [base + (1 if i < reste else 0) for i in range(len(prix))]
    plus_chere = prix.index(max(prix))
    return [max(prix) if i == plus_chere else 0 for i in range(len(prix))]


def _prix_des_moities(prix: list[int], regle: str) -> int:
    return sum(repartir_les_moities(prix, regle))


def _taux_de_la_carte(produit: dict | None, mode: str) -> int | None:
    """Le taux de TVA (millièmes de %, 10 % = 10000) que la carte donne à ce produit pour ce mode ; ``None`` quand elle ne le dit pas
    (produit sans taux, formule : la carte ne porte pas de taux sur une formule)."""
    taux = ((produit or {}).get("tva_par_mode") or {}).get(mode)
    return taux if isinstance(taux, int) and not isinstance(taux, bool) and 0 <= taux <= 100000 else None


def taux_majoritaire(lignes: list[dict]) -> int | None:
    """Le taux porté par la plus grande part du panier (à égalité, le plus haut) : celui des frais et des remises, qui n'ont pas de taux propre.
    ``None`` quand aucune ligne n'a de taux."""
    parts: dict[int, int] = {}
    for l in lignes:
        if l.get("taux_tva") is not None:
            parts[l["taux_tva"]] = parts.get(l["taux_tva"], 0) + l["prix_unitaire"] * l["quantite"]
    return max(parts, key=lambda t: (parts[t], t)) if parts else None


def statut_de_fermeture(raison: str | None) -> str:
    """Le statut fermé (§ 5 du contrat) que rend une raison de fermeture de ``etat_combine``."""
    if raison == "livraison_terminee":
        return "LIVRAISON_TERMINEE"
    return "PAUSE_TYPE" if raison in ("pause_type", "pause_force", "caisse_pause", "fin_du_jour", "type_ferme") else "FERME"


def _refus(statut: str, manque: str | None = None, **faits: Any) -> Resultat:
    """Un refus de la base : son statut, ce qui manque et ses faits bruts, sans texte : le modèle le formule d'après eux (lot 7b-C7, ``test_p1f_lot7c7_signal_des_refus``)."""
    return Resultat(statut, faits, "", manque)


# --------------------------------------------------------------------------- #
# Le calcul d'un panier depuis la carte
# --------------------------------------------------------------------------- #


class _Panier:
    """Les index de la carte au moment de la commande (le même calcul pour toute commande)."""

    def __init__(self, carte: dict, mode: str, ruptures: set[str], regle_moities: str = "plus_chere", maintenant: datetime | None = None, servi_le: datetime | None = None):
        self.mode = mode
        self.maintenant, self.servi_le = maintenant, servi_le  # lot 12 (PRX9) : l'instant de l'appel et l'heure voulue, pour le délai minimal d'un article
        self.ruptures = ruptures
        self.regle_moities = regle_moities if regle_moities in REGLES_MOITIES else "plus_chere"
        self.groupes = {g["id"]: g for g in carte["groupes"]}
        self.produits = {p["id"]: p for p in carte["produits"]}
        self.decl: dict[str, tuple[dict, dict]] = {}
        for p in carte["produits"]:
            for d in p["declinaisons"]:
                if d["vendable"]:
                    self.decl[d["code_caisse"]] = (p, d)
        self.formules = {f["code_caisse"]: f for f in carte["formules"] if f["vendable"]}
        # Lot 11 (FOR6, FOR10) : une formule à tailles ou par personnes se vend sous le code de chaque déclinaison
        for f in list(self.formules.values()):
            for d in FO.declinaisons_de_la_formule(f):
                self.formules.setdefault(d["code"], f)
        self.categories = {c["id"]: c for c in carte.get("categories") or []}
        self.enfants: dict[str, list[dict]] = {}
        for g in carte["groupes"]:
            if g["parent_option_id"]:
                self.enfants.setdefault(g["parent_option_id"], []).append(g)

    def prix(self, d: dict) -> int:
        par_mode = d.get("prix_par_mode") or {}
        return par_mode.get(self.mode, d["prix"])


def _prix_de_l_option(g: dict, o: dict, declinaison: dict | None, mode: str | None = None) -> int:
    """Ce qu'une unité de cette option ajoute à la ligne : son prix au mode (PRX4), à la déclinaison de la ligne (RET2, qui passe d'abord), puis la différence avec
    l'option incluse du groupe (RET4)."""
    au_mode = {**o, "prix": prix_par_mode.brique_prx4_prix_au_mode(o, mode, o["prix"])}
    return changer_d_accompagnement.brique_ret4_difference_de_prix(g, au_mode, supplement_selon_la_taille.brique_ret2_prix_a_la_declinaison(au_mode, declinaison))


def _choix(panier: _Panier, groupes: list[dict], choisis: list[dict], quantite_ligne: int, rendu: list[dict], declinaison: dict | None = None):
    """Vérifie et chiffre les choix d'un niveau. Rend ``(supplement_unitaire, None)`` ou ``(0, Resultat)``."""
    groupes = option_conditionnelle.groupes_ouverts(groupes, choisis)  # OPT6 : un groupe conditionnel n'existe que si l'option qui l'ouvre est choisie
    options: dict[str, tuple[dict, dict]] = {}
    for g in groupes:
        for o in g["options"]:
            if o["vendable"]:
                options.setdefault(o["code_caisse"], (g, o))
    par_groupe: dict[str, int] = {}
    par_option: dict[str, int] = {}
    supplement = 0
    moities: list[tuple[dict, int]] = []  # les choix d'un groupe « moitiés » et leur prix : la règle choisit, ils ne s'additionnent pas
    for c in choisis:
        code = c.get("option_code")
        trouve = options.get(code)
        if trouve is None:
            return 0, _refus("HORS_CARTE", code=code)
        g, o = trouve
        n = c.get("quantite", 1)
        if not isinstance(n, int) or n < 1:
            return 0, _refus("ARGUMENT_INVALIDE", "quantite", code=code)
        if code in panier.ruptures:
            return 0, _refus("RUPTURE", code=code, nom=o["nom"])
        par_groupe[g["id"]] = par_groupe.get(g["id"], 0) + n
        par_option[code] = par_option.get(code, 0) + n
        if par_option[code] > g["max_par_option"]:
            return 0, _refus("MAXIMUM_ATTEINT", groupe=g["id"], code=code, nom=o["nom"], maximum=g["max_par_option"])
        refus = conditions_de_vente.refus_de_l_option(o, panier.mode)  # PRX1 et PRX3 : l'option hors de sa plage ou d'un autre mode
        if refus is not None:
            return 0, _refus("INTERDIT", **refus)
        prix_o = _prix_de_l_option(g, o, declinaison, panier.mode)
        entree = {"option_code": code, "quantite": n, "choix": [], "nom": o["nom"], "prix": 0 if g["role"] == "moities" else prix_o, "groupe": g["nom"]}
        entrees = [entree]
        if g["role"] == "moities":
            moities.append((entree, prix_o * n))
        else:
            # OPT3 : le quota compris dans le prix du groupe, puis chaque élément au prix du groupe ou de l'option ; les unités comprises et les payantes sont deux
            # entrées (la caisse porte un prix par entrée), les sous-choix sont reportés sur chacune (leur coût par unité ne change pas).
            gratuites, payantes, prix_paye = quota_inclus_puis_payant.brique_opt3_facturer_au_dela(g, {**o, "prix": prix_o}, par_groupe[g["id"]] - n, n)
            supplement += payantes * prix_paye
            if g.get("inclus") is not None:
                entrees = [{**entree, "quantite": q, "prix": p} for q, p in ((gratuites, 0), (payantes, prix_paye)) if q]
        enfants = panier.enfants.get(o["id"], [])
        sous: list[dict] = []
        gain, erreur = _choix(panier, enfants, c.get("choix") or [], quantite_ligne, sous, declinaison)
        if erreur:
            return 0, erreur
        supplement += gain * n
        for e in entrees:
            e["choix"] = copy.deepcopy(sous)
        rendu.extend(entrees)
    # Les parts des moitiés : leur somme est le supplément que la règle donne (``repartir_les_moities``), jamais la somme des deux prix.
    parts = repartir_les_moities([prix for _, prix in moities], panier.regle_moities)
    for (entree, _), part in zip(moities, parts):
        entree["prix"] = part // entree["quantite"]
    supplement += sum(parts)
    for g in groupes:
        n = par_groupe.get(g["id"], 0)
        if n < g["min"]:
            return 0, _refus("CHOIX_OBLIGATOIRE", groupe=g["id"], nom=g["nom"], minimum=g["min"])
        if n > g["max"]:
            return 0, _refus("MAXIMUM_ATTEINT", groupe=g["id"], nom=g["nom"], maximum=g["max"])
    return supplement, None


def _nom_de_la_declinaison(panier: _Panier, code: str) -> str:
    """Le nom d'un produit de la carte tel que la commande le dit (« Pizza Normale » quand il a plusieurs déclinaisons) ; à défaut, son code."""
    trouve = panier.decl.get(code)
    if trouve is None:
        return code
    produit, d = trouve
    return produit["nom"] + (f" {d['nom']}" if len(produit["declinaisons"]) > 1 else "")


def _ligne_du_choix(panier: _Panier, lignes: list[dict], restantes: list[int], code: str, taille: dict | None, etape: str | None = None) -> tuple[int | None, str | None]:
    """La ligne de la formule où ce choix se range (la première qui l'accepte et a encore de la place), à la taille de la formule (FOR6) ; ``(None, raison)`` sinon."""
    trouve = panier.decl.get(code)
    if trouve is None:
        return None, None
    produit, d = trouve
    raison = None
    for i, ligne in enumerate(lignes):
        if etape is not None and ligne["nom"] != etape:
            continue  # un choix qui porte son étape se range sur elle seule
        voulue = menu_a_taille_liee.declinaison_voulue(taille, ligne["nom"])
        if voulue is not None:
            # la ligne change de déclinaison avec la taille : ce produit à cette déclinaison, s'il est accepté à l'une de ses déclinaisons
            oui = d["nom"] == voulue and any(FO.accepte(ligne, produit, x, panier.prix(x))[0] for x in produit["declinaisons"] if x["vendable"])
            r = None
        else:
            oui, r = FO.accepte(ligne, produit, d, panier.prix(d))
        if oui and restantes[i] > 0:
            return i, None
        raison = raison or r
    return None, raison


def _formule(panier: _Panier, f: dict, code: str, choisis: list[dict]) -> tuple[list[dict], int, bool, int | None, Resultat | None]:
    """Lot 11 (FOR1 à FOR15) : les choix d'une formule rangés sur ses lignes et chiffrés. Rend ``(rendu, supplement, alcool, taux, refus)`` : chaque choix est le
    produit choisi (son nom, sa déclinaison), son supplément de ligne (FOR4, le SEUL prix de ce choix dans la formule), les choix et retraits du plat (leurs suppléments
    à leur prix), son alcool et son taux ; le prix de la formule est celui de sa déclinaison (FOR1, FOR6, FOR10), jamais la somme des produits."""
    declinaison = FO.declinaison_de_la_formule(f, code) or {}
    taille = declinaison.get("taille")
    lignes = [FO.ligne_normale(l) for l in f["lignes"]]
    restantes = [l["quantite"] if not l["alternatives"] else max(int(a.get("quantite") or 1) for a in l["alternatives"]) for l in lignes]
    par_ligne: dict[int, list[dict]] = {}
    for c in choisis:
        code_c = c.get("option_code")
        n = c.get("quantite", 1)
        if not isinstance(n, int) or n < 1:
            return [], 0, False, None, _refus("ARGUMENT_INVALIDE", "quantite", code=code_c)
        i, raison = _ligne_du_choix(panier, lignes, restantes, code_c, taille, c.get("etape"))
        if i is None:
            return [], 0, False, None, _refus("HORS_CARTE", code=code_c, raison=raison or "choix_hors_liste")
        if code_c in panier.ruptures:
            return [], 0, False, None, _refus("RUPTURE", code=code_c)
        prises = 1 if lignes[i]["a_volonte"] else n
        if prises > restantes[i]:
            return [], 0, False, None, _refus("MAXIMUM_ATTEINT", groupe=lignes[i]["nom"],
                                                        nom=lignes[i]["nom"], maximum=lignes[i]["quantite"])
        restantes[i] -= prises
        par_ligne.setdefault(i, []).append({**c, "quantite": prises})
    rendu: list[dict] = []
    supplement, alcool, parts_de_taux = 0, False, []
    for i, ligne in enumerate(lignes):
        pris = par_ligne.get(i, [])
        voulu = ligne["quantite"]
        if ligne["alternatives"]:
            options = [{"code": x, "nom": x, "alternative": k} for k, a in enumerate(ligne["alternatives"]) for x in a.get("codes") or []]
            pris, refus = choix_entre_deux_contenus.brique_for12_une_alternative({"nom": ligne["nom"], "alternatives": ligne["alternatives"], "options": options}, pris)
            if refus is not None:
                return [], 0, False, None, _refus("HORS_CARTE", groupe=ligne["nom"], **refus)
            voulu = next((int(a.get("quantite") or 1) for a in ligne["alternatives"] if pris and pris[0]["option_code"] in (a.get("codes") or [])), voulu)
        total = sum(c["quantite"] for c in pris)
        if ligne["obligatoire"] and total < (1 if ligne["a_volonte"] else voulu):
            return [], 0, False, None, _refus("CHOIX_OBLIGATOIRE", groupe=ligne["nom"], nom=ligne["nom"], minimum=voulu)
        for c in pris:
            produit, d = panier.decl[c["option_code"]]
            groupes = appliquer_les_quotas([panier.groupes[g] for g in produit["groupes"] if g in panier.groupes and panier.groupes[g]["parent_option_id"] is None], d)
            sous: list[dict] = []
            gain, erreur = _choix(panier, groupes, c.get("choix") or [], 1, sous, d)
            if erreur:
                return [], 0, False, None, erreur
            retirables = {x["nom"] for x in produit["ingredients"] if x.get("retirable")} | set(retrait_d_ingredient.options_retirables(groupes))
            inconnus = [r for r in (c.get("retires") or []) if r not in retirables]
            if inconnus:
                return [], 0, False, None, _refus("HORS_CARTE", code=c["option_code"], retire=inconnus[0])
            prix_ligne = supplement_de_formule.brique_for4_ajouter_le_supplement_de_ligne(ligne, c["option_code"])
            supplement += (prix_ligne + gain) * c["quantite"]
            alcool = alcool or bool(produit.get("alcool"))
            taux = _taux_de_la_carte(produit, panier.mode)
            if taux is not None:
                parts_de_taux.append({"taux_tva": taux, "prix_unitaire": panier.prix(d), "quantite": c["quantite"]})
            rendu.append({"option_code": c["option_code"], "quantite": c["quantite"], "choix": sous, "nom": _nom_de_la_declinaison(panier, c["option_code"]), "etape": ligne["nom"],
                          "prix": prix_ligne, "groupe": ligne["nom"], "retires": list(c.get("retires") or []), "produit_nom": produit["nom"],
                          "alcool": bool(produit.get("alcool")), "taux_tva": taux, **({"a_volonte": True} if ligne["a_volonte"] else {})})
    return rendu, supplement, alcool, taux_majoritaire(parts_de_taux), None


def _regles_en_note(panier: _Panier, formule: dict | None, produit: dict | None, rendu: list[dict]) -> list[str]:
    """FOR13 (servi avec, sur la rubrique du produit) et FOR15 (à volonté) : les notes de ligne d'une ligne chiffrée."""
    textes = []
    categorie = (formule or produit or {}).get("categorie_id")
    servi = inclus_par_rubrique.faits_de_la_rubrique({"categories": list(panier.categories.values())}, categorie).get("servi_avec")
    if servi:
        textes.append(inclus_par_rubrique.brique_for13_inclus_de_la_rubrique(servi))
    textes += [a_volonte.note_a_volonte(c["groupe"]) for c in rendu if c.get("a_volonte")]
    return textes


def _accepte_en_lot(panier: _Panier, f: dict, code: str | None) -> bool:
    trouve = panier.decl.get(code or "")
    return trouve is not None and FO.accepte(FO.ligne_normale(f["lignes"][0]), trouve[0], trouve[1], panier.prix(trouve[1]))[0]


def _ligne_calculee(l: dict, code: str, n: int, nom: str, unitaire: int, note: str | None, alcool: bool, rendu: list[dict], formule: dict | None, produit: dict | None, taux: Any) -> dict:
    """Une ligne chiffrée de la commande (``produit`` : ``None`` pour une formule)."""
    return {
        "code_caisse": code, "nom": nom, "prix_unitaire": unitaire, "quantite": n, "note": note, "alcool": alcool, "poids_g": l.get("poids_g"),
        "choix": rendu, "retires": list(l.get("retires") or []), "formule_id": formule["id"] if formule else None, "taux_tva": taux,
        # Lot 7 : ce que le moteur de remises lit pour un périmètre (produit, catégorie). Le classeur ne les écrit pas sur la ligne.
        "produit_id": produit["id"] if produit else formule["id"], "categorie_id": produit["categorie_id"] if produit else formule.get("categorie_id"),
    }


async def deja_commandees(connexion: asyncpg.Connection, etablissement_id: int, remplace: str | uuid.UUID | None) -> dict[str, int]:
    """Second audit de Pierre (point 9) : ``{code_caisse: quantité}`` de ce que la commande remplacée de CET établissement porte déjà (hors article offert) ; vide sans
    remplacement. Une requête. INV-4 : la remplacée ANNULÉE ne porte plus rien (la neuve est une commande neuve : un article mis en rupture depuis est refusé)."""
    if not remplace or remplacee_est_annulee(await commande_remplacee(connexion, etablissement_id, remplace)):
        return {}
    lignes = await connexion.fetch(
        "SELECT code_caisse, SUM(quantite)::int AS quantite FROM mark.resto_commande_ligne WHERE site_id = $1 AND numero = $2 AND NOT offerte GROUP BY code_caisse",
        etablissement_id, uuid.UUID(str(remplace)))
    return {l["code_caisse"]: l["quantite"] for l in lignes}


def _lignes(panier: _Panier, brouillon_lignes: list[dict], deja: dict[str, int] | None = None) -> tuple[list[dict], int, Resultat | None]:
    """``deja`` (second audit de Pierre, point 9) : ce que la commande remplacée porte déjà par code ; la rupture et les conditions de vente ne contrôlent que ce qu'on y ajoute
    (une ligne qui ne dépasse pas sa quantité d'avant est gardée telle quelle)."""
    deja = deja or {}
    calculees: list[dict] = []
    sous_total = 0
    pris_du_produit: dict[str, int] = {}
    # FOR11 : les unités qu'une formule par lot accepte forment des lots complets, dans l'ordre du panier ; le reste à l'unité
    brouillon_lignes, _ = lot_a_prix_fixe.brique_for11_compter_les_lots(
        brouillon_lignes, lot_a_prix_fixe.formules_par_lot(panier.formules), lambda f, code: _accepte_en_lot(panier, f, code))
    for rang, l in enumerate(brouillon_lignes, start=1):
        code, n = l.get("code_caisse"), l.get("quantite", 1)
        if not isinstance(n, int) or not 1 <= n <= 99:
            return [], 0, _refus("ARGUMENT_INVALIDE", "quantite", ligne=rang)
        formule = panier.formules.get(code)
        if code in panier.decl:
            produit, d = panier.decl[code]
            nom = produit["nom"] + (f" {d['nom']}" if len(produit["declinaisons"]) > 1 else "")
            base = panier.prix(d)
            if produit_au_poids.est_vendu_au_poids(produit):
                # QTE1 : le prix d'une portion est celui de son poids au prix au kilo ; sans poids, rien ne se chiffre (jamais un prix deviné)
                if not l.get("poids_g"):
                    return [], 0, _refus("INCOMPLETE", "poids", raison=produit_au_poids.RAISON_POIDS_A_DIRE, article=produit["nom"])
                base = produit_au_poids.prix_de_la_portion(produit, int(l["poids_g"]))
            # DEC2 : le minimum et le maximum d'un groupe sont ceux de la déclinaison choisie quand elle les fixe (une seule règle, ``briques/taille_fixant_le_nombre.py``)
            groupes = appliquer_les_quotas([panier.groupes[g] for g in produit["groupes"] if g in panier.groupes and panier.groupes[g]["parent_option_id"] is None], d)
            retirables = {i["nom"] for i in produit["ingredients"] if i.get("retirable")}
            options_retirables = retrait_d_ingredient.options_retirables(groupes)  # RET5 : « sans la sauce » sur une option retirable (``retirable`` de l'option)
            retirables |= set(options_retirables)
            alcool = bool(produit.get("alcool"))
            taux = _taux_de_la_carte(produit, panier.mode)
            erreur_f = None
        elif formule is not None:
            declinaison_f = FO.declinaison_de_la_formule(formule, code) or {"nom": formule["nom"], "prix": formule["prix"], "type": None}
            nom = formule["nom"] + (f" {declinaison_f['nom']}" if declinaison_f.get("type") else "")
            base, groupes, retirables, options_retirables = declinaison_f["prix"], [], set(), {}
            rendu_f, supplement_f, alcool, taux, erreur_f = _formule(panier, formule, code, l.get("choix") or [])
        else:
            return [], 0, _refus("HORS_CARTE", code=code)
        ajoutee = n > deja.get(code, 0)  # la commande remplacée est déjà chez le restaurant : seul ce qu'on y ajoute se contrôle
        if code in panier.ruptures and ajoutee:
            return [], 0, _refus("RUPTURE", code=code, nom=nom)
        # Lot 12 (PRX1, PRX3, PRX8, PRX9) : la plage, le mode, le maximum par commande et le délai minimal ; les quantités du même produit s'additionnent d'une ligne à l'autre
        objet = produit if code in panier.decl else formule
        refus = conditions_de_vente.refus_de_la_ligne(objet, d if code in panier.decl else None, panier.mode, n, pris_du_produit.get(objet["id"], 0), panier.maintenant, panier.servi_le)
        if refus is not None and ajoutee:
            return [], 0, _refus("INTERDIT", **refus)
        pris_du_produit[objet["id"]] = pris_du_produit.get(objet["id"], 0) + n
        if l.get("prix_unitaire") is not None and l["prix_unitaire"] != base:
            return [], 0, _refus("REFUSEE", raison="prix_different", code=code)
        if erreur_f:
            return [], 0, erreur_f
        inconnus = [r for r in (l.get("retires") or []) if r not in retirables]
        if inconnus:
            return [], 0, _refus("HORS_CARTE", code=code, retire=inconnus[0])
        rendu: list[dict] = []
        if formule is not None:
            rendu, supplement = rendu_f, supplement_f  # lot 11 : les choix rangés sur les lignes de la formule (``_formule``)
        else:
            supplement, erreur = _choix(panier, groupes, l.get("choix") or [], n, rendu, d if code in panier.decl else None)
            if erreur:
                return [], 0, erreur
            # RET5 : un retrait à prix (``prix_retrait`` d'une option retirable) est un choix signé, envoyé à la caisse comme une option retirée portant ce prix
            retraits = retrait_d_ingredient.brique_ret5_retirer(list(l.get("retires") or []), options_retirables)
            rendu.extend(retraits)
            supplement += sum(r["prix"] for r in retraits)
            # PRX7 : la consigne, l'emballage, les couverts de l'article s'ajoutent à sa ligne (par unité) et partent à la caisse en option « Frais »
            frais = consigne_et_emballage.brique_prx7_ligne_de_frais(produit)
            rendu.extend(frais)
            supplement += sum(f["prix"] for f in frais)
        unitaire = base + supplement
        sous_total += brique_art1_chiffrer(unitaire, n)
        porteur = {"note": l.get("note")}
        # FOR13, FOR15 : ce qu'aucune caisse n'exprime part en note de ligne (inventaire § 5, ``regle_inconnue_en_note``)
        for texte in _regles_en_note(panier, formule, produit if code in panier.decl else None, rendu):
            regle_inconnue_en_note(porteur, texte)
        calculees.append(_ligne_calculee(l, code, n, nom, unitaire, porteur["note"], alcool, rendu, formule, produit if code in panier.decl else None, taux))
    return calculees, sous_total, None


async def _zone_de_livraison(connexion: asyncpg.Connection, etablissement_id: int, zone_id: int | None, sous_total: int):
    """La zone de CET établissement (jamais celle d'un autre : relue avec l'établissement), son minimum et ses frais pour ce sous-total.
    Rend ``(zone, frais, None)`` ou ``(None, 0, Resultat)`` : ``HORS_ZONE`` ou ``MINIMUM_NON_ATTEINT``."""
    zone = await zone_de_l_etablissement(connexion, etablissement_id, zone_id)
    if zone is None:
        return None, 0, _refus("HORS_ZONE")
    if zone["minimum"] is not None and sous_total < zone["minimum"]:  # DC-1 : un minimum non saisi (``None``) est inconnu, jamais « 0 » ni un refus : la commande s'enregistre
        return None, 0, _refus("MINIMUM_NON_ATTEINT", minimum=zone["minimum"], sous_total=sous_total, minimum_dit=montant_en_lettres(zone["minimum"]))  # F3 (C7) : le montant en lettres
    return zone, livraison_offerte.brique_off4_frais_retires(zone, sous_total)["frais"], None  # lot 14 (OFF4) : la règle nommée


def moment_de_la_commande(heure_voulue: datetime | None, maintenant_: datetime) -> datetime:
    """C2 (point 11, décision d'Evan 01/12) : le SEUL moment où se jugent les remises (et l'ouverture) d'une commande : l'heure voulue si elle est planifiée, sinon celui de l'appel.
    Lu par le chiffrage (le total dit) et par l'écriture (le total écrit) : un happy hour 18 h-19 h, un appel à 18 h 30 pour 20 h 30 : pas de remise, ni dite ni écrite."""
    return heure_voulue or maintenant_


NOTE_DE_L_ARTICLE_OFFERT = "offert"  # second audit de Pierre (point 7) : la marque de la ligne offerte, écrite avec la commande ; une commande reprise ne la reprend pas (la remise la rajoute)


async def _remises_du_panier(
    connexion: asyncpg.Connection, etablissement_id: int, panier: _Panier, mode: str, calculees: list[dict], sous_total: int,
    moment: datetime, client: dict | None, demandees: list[dict] | None, codes: Iterable[str] = (),
) -> tuple[list[dict], list[dict], str | None]:
    """[.mark] Lot 7 : les remises de CE panier, calculées chez nous au centime par le moteur commun. ``demandees`` ``None`` : le code choisit
    l'ensemble le plus avantageux (chiffrage de l'appel) ; une liste de références : celles-là seulement, revérifiées (enregistrement).
    Rend ``(retenues, lignes_offertes, refus)`` : un article offert part à son prix de carte, avec une remise du même montant."""
    prix_par_code = {code: panier.prix(d) for code, (_, d) in panier.decl.items()}
    candidates = await remises_applicables(
        connexion, etablissement_id, {"mode": mode, "sous_total": sous_total, "lignes": calculees, "prix_par_code": prix_par_code}, moment, client, codes=codes
    )
    offertes: dict[str, list[dict]] = {}
    for c in candidates:
        if c["ajout"] and c["montant"]:
            lignes, _, erreur = _lignes(panier, [{"code_caisse": code, "quantite": q, "note": NOTE_DE_L_ARTICLE_OFFERT} for code, q in c["ajout"]])
            if erreur:
                c["montant"] = None  # l'article offert n'est pas vendable à cet instant (rupture, choix obligatoire) : la remise ne s'applique pas
            else:
                offertes[c["ref"]] = lignes
                c["montant"] = sum(l["prix_unitaire"] * l["quantite"] for l in lignes)
    plafond = sous_total + sum(c["montant"] for c in candidates if c["ajout"] and c["montant"])
    if demandees is None:
        retenues, motif = au_mieux(candidates, plafond), None
    else:
        retenues, motif = retenir(demandees, candidates, plafond)
    if motif:
        return [], [], motif
    lignes_offertes = [{**l, "offerte": True} for r in retenues for l in offertes.get(r["ref"], [])]  # reprise 5 : la donnée de la ligne, la note n'est que l'affichage
    return retenues, lignes_offertes, None


async def chiffrer_panier(
    connexion: asyncpg.Connection, etablissement_id: int, mode: str, lignes: list[dict], zone_id: int | None = None,
    moment: datetime | None = None, client: dict | None = None, servi_le: datetime | None = None, codes: Iterable[str] = (), remplace: str | None = None,
) -> Resultat:
    """[.mark] Lot 5 : le panier chiffré DEPUIS LA CARTE, comme le fera ``enregistrer_commande`` (mêmes fonctions), sans rien écrire.
    ``OK`` (``lignes`` avec leur prix de carte et leurs suppléments, ``sous_total``, ``frais``, ``total``, ``delai_zone``) ou le refus
    fermé du premier défaut : ``RUPTURE``, ``HORS_CARTE``, ``CHOIX_OBLIGATOIRE``, ``MAXIMUM_ATTEINT``, ``MINIMUM_NON_ATTEINT``…
    Hors des 17 fonctions du contrat : lecture seule, ce n'est pas un enregistrement."""
    if mode not in MODES:
        return _refus("ARGUMENT_INVALIDE", "mode")
    moment = moment or await maintenant(connexion)
    carte = await carte_du_restaurant(connexion, etablissement_id, servi_le or moment)  # lot 12 (PRX1) : la carte à l'heure voulue d'une précommande
    ruptures = {r["code_caisse"] for r in await ruptures_du_restaurant(connexion, etablissement_id, moment)}
    panier = _Panier(carte, mode, ruptures, (await reglages_du_module(connexion, etablissement_id))["moities_prix"], moment.astimezone(ZoneInfo(await fuseau_de(connexion, etablissement_id))), servi_le)  # RET6 : la règle de l'établissement
    calculees, sous_total, erreur = _lignes(panier, lignes, await deja_commandees(connexion, etablissement_id, remplace))
    if erreur:
        return erreur
    frais, delai_zone, offerte, frais_inconnus, manque_offerte = 0, None, False, False, None  # ``delai_zone`` : ``None`` = « non renseigné » (C2 point 29), jamais 0
    if mode == "livraison" and zone_id:
        zone, frais, erreur = await _zone_de_livraison(connexion, etablissement_id, zone_id, sous_total)
        if erreur:
            if erreur.statut == "MINIMUM_NON_ATTEINT":
                # sous le minimum, le panier se lit quand même (M27) : ses lignes chiffrées, pour la proposition en plus (lot 4)
                return Resultat(erreur.statut, {**erreur.faits, "lignes": calculees}, erreur.suggestion, erreur.manque)
            return erreur
        delai_zone = zone["delai"]
        offerte = livraison_offerte.brique_off4_frais_retires(zone, sous_total)["livraison_offerte"]
        frais_inconnus = livraison_offerte.frais_inconnus(zone, sous_total)
        manque_offerte = livraison_offerte.manque_pour_la_gratuite(zone, sous_total)  # L4-8 (E21, piège 8) : la clé n'existe que si quelque chose manque, jamais 0
    # Lot 7 : les remises, choisies au mieux pour le client, calculées au centime ; ce que l'agent dit vient d'ici.
    retenues, offertes, _ = await _remises_du_panier(connexion, etablissement_id, panier, mode, calculees, sous_total, moment_de_la_commande(servi_le, moment), client, None, codes)
    offerts_total = sum(l["prix_unitaire"] * l["quantite"] for l in offertes)
    remises_total = sum(r["montant"] for r in retenues)
    return Resultat(
        "OK",
        {
            "lignes": calculees, "sous_total": sous_total, "frais": frais, "delai_zone": delai_zone, "livraison_offerte": offerte,
            **({"manque_livraison_offerte": manque_offerte} if manque_offerte is not None else {}),
            **({"frais_inconnus": True} if frais_inconnus else {}),  # DC-1 : des frais non saisis ne sont jamais « gratuits », le modèle dit qu'ils seront confirmés
            "offerts": [{"code_caisse": l["code_caisse"], "nom": l["nom"], "prix_unitaire": l["prix_unitaire"], "quantite": l["quantite"]} for l in offertes],
            "remises": [
                {"ref": r["ref"], "nom": r["nom"], "mecanisme": r["mecanisme"], "montant": r["montant"], "phrase": r["phrase"], "ref_caisse": r["ref_caisse"]}
                for r in retenues
            ],
            "total_remises": remises_total, "total": sous_total + offerts_total + frais - remises_total,
        },
        "",
    )


async def formules_de_la_carte(connexion: asyncpg.Connection, etablissement_id: int, moment: datetime | None = None) -> list[str]:
    """[.mark] Lot 11 (conversation FOR2-B) : les noms des formules à la carte à ce moment ; la lecture des offres les rend avec les remises (« la formule
    midi » cherchée dans les offres n'y était pas, l'agent disait qu'elle n'existait pas)."""
    carte = await carte_du_restaurant(connexion, etablissement_id, moment or await maintenant(connexion))
    return [f["nom"] for f in carte["formules"] if f.get("vendable", True) and not f.get("indisponible")]


def _enfants_par_option(carte: dict) -> dict[str, list[dict]]:
    """Les groupes enfants de chaque option (un groupe qui dépend du choix d'une option)."""
    enfants_de: dict[str, list[dict]] = {}
    for g in carte["groupes"]:
        if g["parent_option_id"]:
            enfants_de.setdefault(g["parent_option_id"], []).append(g)
    return enfants_de


def _synonymes_des_produits(carte: dict) -> dict[str, list[str]]:
    """Chantier Partie 1, lot 4 (C13, appel 2663) : une moitié EST un produit de la carte : elle se trouve aussi par les synonymes de ce produit
    (« reine » pour la moitié « Regina ») ; un synonyme n'est jamais inventé, seulement repris du produit du même nom."""
    synonymes: dict[str, list[str]] = {}
    for p in carte["produits"]:
        synonymes.setdefault(p["nom"].casefold().strip(), []).extend(s for s in p.get("synonymes") or () if s)
    return synonymes


async def article_de_la_carte(
    connexion: asyncpg.Connection, etablissement_id: int, ref: str, moment: datetime | None = None, mode: str | None = None
) -> dict | None:
    """[.mark] Lot 5 : ce que l'agent peut proposer pour UN article de la carte (produit ou formule) à ce moment : ses déclinaisons
    (prix, vendable, en rupture), ses groupes de choix avec leurs options (prix, retirable, en rupture), ses ingrédients retirables.
    ``None`` : pas à la carte à ce moment (ou autre établissement). Une formule rend un groupe par ligne de la formule."""
    moment = moment or await maintenant(connexion)
    carte = await carte_du_restaurant(connexion, etablissement_id, moment)
    ruptures = {r["code_caisse"] for r in await ruptures_du_restaurant(connexion, etablissement_id, moment)}
    panier = _Panier(carte, mode or "emporter", ruptures)
    produit = next((p for p in carte["produits"] if p["id"] == ref), None)

    enfants_de, synonymes_des_produits = _enfants_par_option(carte), _synonymes_des_produits(carte)

    def option(o: dict, profondeur: int = 0, role: str | None = None) -> dict:
        synonymes = list(o.get("synonymes") or ())
        if role == "moities":
            synonymes += [s for s in synonymes_des_produits.get(str(o["nom"]).casefold().strip(), []) if s not in synonymes]
        return {
            "id": o["id"], "code": o["code_caisse"], "nom": o["nom"], "prix": o["prix"], "retirable": o["retirable"],
            # Lot 12 (PRX1, PRX3, PRX4) : hors de sa plage à ce moment, les modes où elle se vend, son prix par mode ; ``None`` = non dit
            "indisponible": o.get("indisponible"), "modes": o.get("modes"), "prix_par_mode": o.get("prix_par_mode"),
            "par_defaut": o["par_defaut"], "vendable": o["vendable"], "rupture": o["code_caisse"] in ruptures, "prix_retrait": o.get("prix_retrait"),
            "synonymes": synonymes,  # SA-52 : une option se trouve aussi par ses synonymes
            "allergenes": o.get("allergenes"),  # M88 : None tant que la carte ne porte pas les allergènes d'une option (inconnu, jamais « sans »)
            "enfants": [groupe(e, profondeur + 1) for e in enfants_de.get(o["id"], [])] if profondeur < 3 else [],
        }

    def groupe(g: dict, profondeur: int = 0) -> dict:
        return {
            "id": g["id"], "nom": g["nom"], "min": g["min"], "max": g["max"], "max_par_option": g["max_par_option"],
            "role": g["role"], "defaut": g["defaut"], "options": [option(o, profondeur, g["role"]) for o in g["options"]],
            "inclus": g.get("inclus"), "prix_au_dela": g.get("prix_au_dela"), "si_option": g.get("si_option"),  # lot 9 : OPT3, OPT6
        }

    def vue_du_produit(produit: dict) -> dict:
        return {
            "id": produit["id"], "nom": produit["nom"], "formule": False,
            "categorie": next((c["nom"] for c in carte["categories"] if c["id"] == produit["categorie_id"]), None),
            "declinaisons": [
                {"code": d["code_caisse"], "nom": d["nom"], "prix": panier.prix(d), "vendable": d["vendable"], "rupture": d["code_caisse"] in ruptures,
                 "indisponible": d.get("indisponible"),  # lot 12 (PRX1)
                 # Lot 8 : ce que la déclinaison distingue, le mot de sa question et les quotas qu'elle fixe ; ``None`` = non dit (jamais deviné)
                 "type": d.get("type"), "libelle_question": d.get("libelle_question"), "quotas": d.get("quotas")}
                for d in produit["declinaisons"]
            ],
            "groupes": [groupe(g) for g in carte["groupes"] if g["id"] in produit["groupes"] and g["parent_option_id"] is None],
            "description": produit.get("description") or "",  # SA-52 : ce que l'article contient déjà n'est pas un choix à refuser
            "retirables": [i["nom"] for i in produit["ingredients"] if i.get("retirable")]
            + [o["nom"] for g in carte["groupes"] if g["id"] in produit["groupes"] and g["parent_option_id"] is None for o in g["options"] if o.get("retirable") and o["vendable"]],
            "ingredients": [i["nom"] for i in produit["ingredients"]],
            "allergenes": produit["allergenes"],  # None : la fiche ne dit rien (jamais « sans »), [] : aucun
            # Lot 15 (INF3, INF5, INF7) : étiquettes de régime, épice (texte), nutrition ; ``None`` = non dit
            "regimes": produit.get("regimes"), "epice": produit.get("epice"), "nutrition": produit.get("nutrition"),
            # Lot 8 : de quoi accorder ce que l'agent dit (surcouche du produit) et le produit « du moment » (ART3)
            "genre": accord_du_produit(produit)[0], "commun": accord_du_produit(produit)[1],
            "du_moment": bool(produit.get("du_moment")), "texte_du_jour": produit.get("texte_du_jour"),
            # Lot 12 (PRX1 à PRX9) : les conditions de vente du produit ; ``None`` = non dit
            "indisponible": produit.get("indisponible"), "disponibilite": produit.get("disponibilite"), "modes": produit.get("modes"), "alcool": bool(produit.get("alcool")), "degre": produit.get("degre"),
            "frais": produit.get("frais"), "max_par_commande": produit.get("max_par_commande"), "delai_minimal_heures": produit.get("delai_minimal_heures"),
            "personnes_min": produit.get("personnes_min"),
            "unite": produit.get("unite") or "piece", "prix_par_unite": produit.get("prix_par_unite"), "arrondi": produit.get("arrondi"),  # lot 13 (QTE1, QTE2)
            "lot_de_vente": produit.get("lot_de_vente"),
            **inclus_par_rubrique.faits_de_la_rubrique(carte, produit["categorie_id"]),  # lot 11 (FOR13) : ce qui est servi avec chaque produit de la rubrique
        }

    if produit is not None:
        return vue_du_produit(produit)
    formule = next((f for f in carte["formules"] if f["id"] == ref), None)
    if formule is None:
        return None
    # Lot 11 (FOR1 à FOR15) : une étape par ligne ; chaque choix d'étape porte l'article du produit choisi (ses groupes, ses retraits, son alcool, sa TVA)
    return FO.article_de_la_formule(carte, formule, ruptures, panier.prix, vue_du_produit)


# --------------------------------------------------------------------------- #
# enregistrer_commande
# --------------------------------------------------------------------------- #


def _cle_doublon(brouillon: dict, calculees: list[dict]) -> str:
    """Même appel + même panier = même clé. Sans appel : le client, le mode, l'heure voulue et le panier."""
    panier = json.dumps(
        [(l["code_caisse"], l["quantite"], l["choix"], sorted(l["retires"]), l["note"]) for l in calculees], sort_keys=True, ensure_ascii=False
    )
    heure = brouillon.get("heure_voulue")
    qui = brouillon.get("appel_id") or f"{brouillon['client']['telephone']}|{brouillon['mode']}|{heure.isoformat() if heure else ''}"
    return hashlib.sha256(f"{qui}|{panier}".encode()).hexdigest()


ABREGE_DU_TYPE = {"livraison": "L", "emporter": "E", "sur_place": "S"}


def _prefixe_du_numero(numero_mode: str, prefixe_mixte: str, mode: str, moyens: list[dict], reste: dict, fixe: str) -> str:
    """Le préfixe du numéro court (Réglages › Commandes) : ``type`` = L, E ou S ; ``moyen`` = CB, ESP, TR… ou le préfixe mixte quand la commande se règle
    avec deux moyens ou plus ; ``aucun`` = le préfixe fixe de l'établissement (vide par défaut)."""
    if numero_mode == "type":
        return ABREGE_DU_TYPE.get(mode, "")
    if numero_mode == "moyen":
        utilises = {m["moyen"] for m in moyens if m.get("montant")} | {m for m, v in reste.items() if v}
        if len(utilises) > 1:
            return prefixe_mixte
        return ABREGES.get(next(iter(utilises), ""), "")
    return fixe


def quand_dit(heure: datetime, maintenant_: datetime, fuseau: ZoneInfo) -> str:
    """« 19 h 30 » le jour même, « samedi 14 novembre à 19 h 30 » un autre jour : une commande pour plus tard dit toujours son jour."""
    local = heure.astimezone(fuseau)
    if local.date() == maintenant_.astimezone(fuseau).date():
        return heure_dite(heure, fuseau)
    return f"{jour_dit(local.date())} à {heure_dite(heure, fuseau)}"


async def creneau_refuse(
    connexion: asyncpg.Connection, etablissement_id: int, mode: str, heure_voulue: datetime | None, maintenant_: datetime, fuseau: ZoneInfo,
    *, remplacee: asyncpg.Record | None = None,
) -> Resultat | None:
    """D15 : ce que l'heure voulue (ou le moment même, sans heure) a de refusable, sinon ``None``. Dans l'ordre : l'attente plus tard permise par le
    réglage du type, les jours à l'avance, le délai minimal, l'ouverture AU MOMENT VOULU (le refus dit alors quand on rouvre), la place du quart
    d'heure (le premier libre est proposé). Lecture seule : sert à l'enregistrement et à l'agent, avant la relecture. 10B-c (audit de Pierre, point 11) : ``remplacee``
    (``commande_remplacee``) : l'heure gardée de la commande qu'on remplace n'est jamais contrôlée (le restaurant l'a déjà acceptée) ; une heure changée l'est comme pour
    une commande neuve, sans que la commande remplacée (ni ses versions) ne prenne sa place dans le quart d'heure."""
    if heure_gardee(remplacee, heure_voulue, mode):
        return None
    # DC-2 (clôture lot 3, écart 9, deuxième tranche) : la tolérance est un réglage du site (``tolerance_heure_voulue_min``, 1 par défaut), lu à chaque contrôle
    tolerance = (await reglages_du_module(connexion, etablissement_id))["tolerance_heure_voulue_min"]
    plus_tard = heure_voulue is not None and heure_voulue > maintenant_ + timedelta(minutes=tolerance)
    reglage = await connexion.fetchrow("SELECT * FROM mark.resto_reglage_type WHERE site_id = $1 AND type = $2", etablissement_id, mode)
    if plus_tard:
        if reglage is None or not reglage["planifiee_permise"]:
            return _refus("ARGUMENT_INVALIDE", "heure_voulue", plus_tard_refuse=True)
        # M91 (appel 2577, 00 h 50) : « J+1 » compte en JOURS du lieu (jusqu'à la fin de demain), comme la réservation (``capacite``), jamais en
        # 24 heures glissantes ; le refus dit jusqu'à quand.
        limite = (maintenant_.astimezone(fuseau) + timedelta(days=reglage["jours_a_l_avance"])).date() if reglage["jours_a_l_avance"] else None
        if limite is not None and heure_voulue.astimezone(fuseau).date() > limite:
            jusqu_a = "aujourd'hui" if limite == maintenant_.astimezone(fuseau).date() else jour_dit(limite)
            return _refus("ARGUMENT_INVALIDE", "heure_voulue", jusqu_a=jusqu_a)
        if heure_voulue < maintenant_ + timedelta(minutes=reglage["delai_minimal"]):
            return _refus("ARGUMENT_INVALIDE", "heure_voulue", trop_tot=True, delai_minimal=reglage["delai_minimal"],
                                      heure_demandee_dite=quand_dit(heure_voulue, maintenant_, fuseau))  # 7b-C4 : l'heure demandée entre dans l'identité du refus (trois heures trop tôt ne sont pas un refus redit)
    etat = await etat_combine(connexion, etablissement_id, mode, heure_voulue or maintenant_)
    if not etat["ouvert"]:
        raison = etat["raison"]
        quand = etat["reprise"] or etat["prochaine_ouverture"]
        faits = {"raison": raison, "reprise": etat["reprise"], "prochaine_ouverture": etat["prochaine_ouverture"]}
        if plus_tard and isinstance(quand, datetime):
            faits["rouvre_dit"] = quand_dit(quand, maintenant_, fuseau)
            faits["heure_demandee_dite"] = quand_dit(heure_voulue, maintenant_, fuseau)  # idem : une autre heure demandée est un autre refus
        return _refus(statut_de_fermeture(raison), "heure_voulue" if plus_tard else None, **faits)
    if plus_tard:
        libre = await creneau_complet(connexion, etablissement_id, mode, heure_voulue, remplacee["racine"] if remplacee else None)
        if libre is not None:
            return _refus(
                "ARGUMENT_INVALIDE", "heure_voulue",
                raison="creneau_plein", proposition=libre, proposition_dite=quand_dit(libre, maintenant_, fuseau), heure_demandee_dite=quand_dit(heure_voulue, maintenant_, fuseau),
            )
    return None


async def commande_remplacee(connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID | None) -> asyncpg.Record | None:
    """10B-c (audit de Pierre, point 11) : la commande ``numero`` de CET établissement qu'une neuve remplace, ``{heure_voulue, heure_annoncee, mode, statut, racine}`` (``racine`` : celle qui est en caisse,
    la première de la chaîne) ; ``None`` sans remplacement ou pour une commande inconnue ici. Une requête."""
    if not numero:
        return None
    return await connexion.fetchrow(
        "SELECT heure_voulue, heure_annoncee, mode, statut, COALESCE(remplace, numero) AS racine FROM mark.resto_commande WHERE site_id = $1 AND numero = $2", etablissement_id, uuid.UUID(str(numero)))


def remplacee_est_annulee(remplacee: Any) -> bool:
    """INV-4, CMD-17 : LA règle « la commande remplacée est annulée » (une ligne ou un état portant ``statut``). Une annulée ne revit jamais et n'est jamais partie en caisse : la
    neuve qui la remplace garde le lien ``remplace`` mais est une commande NEUVE (heure recalculée, ouverture, ruptures, numéro court neuf, « enregistrée »), jamais le changement
    d'une commande acceptée. Tout code qui distingue les deux cas passe par ici."""
    return remplacee is not None and remplacee["statut"] == "annulee"


def heure_gardee(remplacee: asyncpg.Record | None, heure_voulue: datetime | None, mode: str | None) -> bool:
    """L'heure voulue ET le mode sont ceux de la commande remplacée : le client n'a changé ni l'un ni l'autre (audit de Pierre, point 11 ; second audit, point 6 : l'heure
    acceptée pour « à emporter » ne vaut pas pour la livraison, qui a ses horaires et ses règles)."""
    return remplacee is not None and heure_voulue is not None and heure_voulue == remplacee["heure_voulue"] and mode == remplacee["mode"]


async def _ne_prepare_rien_de_plus(
    connexion: asyncpg.Connection, etablissement_id: int, brouillon: dict, remplacee: asyncpg.Record | None, heure_voulue: datetime | None, mode: str | None
) -> bool:
    """Reprise 5 (relecteur 3) : un changement d'une commande SANS heure voulue, au même mode, qui n'ajoute rien à préparer plus tard (une allergie, une note, un retrait) n'est
    jamais refusé pour l'heure (fermé, délai) ; seul l'ajouté passe le contrôle, comme la rupture (second audit de Pierre, point 9)."""
    if remplacee is None or heure_voulue is not None or mode != remplacee["mode"]:
        return False
    deja = await deja_commandees(connexion, etablissement_id, brouillon.get("remplace"))
    voulu: dict[str, int] = {}
    for l in brouillon.get("lignes") or []:
        voulu[l.get("code_caisse")] = voulu.get(l.get("code_caisse"), 0) + int(l.get("quantite", 1) or 1)
    return all(n <= deja.get(code, 0) for code, n in voulu.items())


def _manques_de_la_demande(brouillon: dict, jeton_relecture: str | None, maintenant_: datetime, *, gardee: bool = False) -> Resultat | None:
    """Les manques, un à la fois, dans l'ordre où on les demande : le premier refus, ou ``None`` quand la demande est complète. ``gardee`` (point 11) : l'heure voulue est
    celle de la commande remplacée, jamais « passée »."""
    mode = brouillon.get("mode")
    client = brouillon.get("client") or {}
    heure_voulue = brouillon.get("heure_voulue")
    cree_par = brouillon.get("cree_par", "agent")
    if mode not in MODES:
        return _refus("ARGUMENT_INVALIDE", "mode")
    if not brouillon.get("lignes"):
        return _refus("INCOMPLETE", "lignes")
    if not isinstance(client.get("telephone"), str) or not E164.match(client["telephone"]):
        return _refus("INCOMPLETE", "telephone")
    if mode == "livraison" and not brouillon.get("adresse"):
        return _refus("INCOMPLETE", "adresse")
    if mode == "livraison" and not brouillon.get("zone_id"):
        return _refus("INCOMPLETE", "zone")
    if not jeton_relecture or not str(jeton_relecture).strip():
        return _refus("INCOMPLETE", "relecture")
    if cree_par not in ("agent", "portail", "caisse"):
        return _refus("ARGUMENT_INVALIDE", "cree_par")
    if heure_voulue is not None and (heure_voulue.tzinfo is None or (heure_voulue < maintenant_ and not gardee)):
        return _refus("ARGUMENT_INVALIDE", "heure_voulue")
    if len(str(client.get("prenom") or "")) > 60:
        return _refus("ARGUMENT_INVALIDE", "prenom")
    return None


def _reglement_du_brouillon(brouillon: dict) -> tuple[dict, list, dict]:
    """``(paiement, moyens, reste_par_moyen)`` tels que le brouillon les porte."""
    paiement = brouillon.get("paiement") or {}
    return paiement, list(paiement.get("moyens") or []), dict(paiement.get("reste_par_moyen") or {})


def _reglement_lisible(moyens: list, reste: dict, acceptes: set[str]) -> Resultat | None:
    """Un règlement donné, bien formé, par des moyens que l'établissement accepte."""
    if not moyens and not reste:
        return _refus("INCOMPLETE", "paiement")
    if not all(isinstance(m, dict) and isinstance(m.get("moyen"), str) and "montant" in m for m in moyens):
        return _refus("ARGUMENT_INVALIDE", "paiement")
    for moyen in [m["moyen"] for m in moyens] + list(reste):
        if moyen not in acceptes:
            return _refus("MOYEN_NON_ACCEPTE", moyen=moyen, acceptes=sorted(acceptes))
    return None


def _compte_du_reglement(moyens: list, reste: dict, total: int) -> Resultat | None:
    """Les montants sont des entiers positifs et leur somme est exactement le total."""
    if any(not isinstance(m["montant"], int) or m["montant"] < 0 for m in moyens) or any(not isinstance(v, int) or v < 0 for v in reste.values()):
        return _refus("ARGUMENT_INVALIDE", "paiement")
    if sum(m["montant"] for m in moyens) + sum(reste.values()) != total:
        return _refus("INCOMPLETE", "paiement", total=total)
    return None


def _controler_le_reglement(brouillon: dict, reglages: dict, total: int, calculees: list[dict]) -> Resultat | None:
    """Le règlement : moyens acceptés, plafond du titre-restaurant, alcool et rendu, le compte est bon. Le premier refus, ou ``None`` quand tout passe."""
    paiement, moyens, reste = _reglement_du_brouillon(brouillon)
    return (
        _reglement_lisible(moyens, reste, set(reglages["moyens_paiement"]))
        or refus_des_titres(paiement, moyens, reste, reglages, total, calculees)  # 8c-2 (130) : la règle est celle du moteur (``moteur/reglement.py``), appliquée ici à l'écriture
        or _compte_du_reglement(moyens, reste, total)
    )


async def _zone_et_frais(connexion: asyncpg.Connection, etablissement_id: int, mode: str, zone_id: int | None, sous_total: int) -> tuple[dict | None, int, Resultat | None]:
    """``(zone, frais, refus)`` : une livraison a sa zone (minimum, frais) ; les autres modes n'en ont pas."""
    if mode != "livraison":
        return None, 0, None
    return await _zone_de_livraison(connexion, etablissement_id, zone_id, sous_total)


async def _heure_annoncee(
    connexion: asyncpg.Connection, etablissement_id: int, mode: str, heure_voulue: datetime | None, maintenant_: datetime, zone: dict | None, etat: Any,
    remplacee: asyncpg.Record | None = None,
) -> tuple[dict | None, datetime | None]:
    """``(annonce, heure annoncée)`` : l'heure voulue quand il y en a une, sinon l'annonce du chiffre (``annonce_pour`` : le type ou la zone, rien d'autre, V-5, D6).
    Second audit de Pierre (petits lus) : sans heure voulue, une commande changée garde l'heure annoncée de la remplacée (le client l'a entendue, la cuisine travaille
    dessus) tant que le mode est le même et qu'elle n'est pas passée. V-6 (Evan, 02/12 ; TA-8) : un chiffre vide : la commande s'écrit SANS heure (``None``), jamais
    « dans zéro minute »."""
    if heure_voulue is not None:
        return None, heure_voulue
    if remplacee is not None and remplacee["mode"] == mode and remplacee["heure_annoncee"] is not None and remplacee["heure_annoncee"] > maintenant_:
        return None, remplacee["heure_annoncee"]
    annonce = await annonce_pour(connexion, etablissement_id, mode, maintenant_, zone["id"] if zone else None, etat=etat)
    if remplacee is not None and remplacee["mode"] == mode and remplacee["heure_annoncee"] is not None:
        annonce = {**annonce, "promesse_passee": True}  # reprise 5 : la promesse entendue est passée : le délai repart de maintenant, et le modèle le sait (``_enregistree``)
    return annonce, (annonce["annonce"].prete if annonce["annonce"] is not None else None)


def _frais_inconnus(a: Any) -> bool:
    """DC-1 : une livraison dont la zone n'a pas de frais saisis (et sans seuil de gratuité atteint)."""
    return a.mode == "livraison" and a.zone is not None and livraison_offerte.frais_inconnus(a.zone, a.sous_total)


async def _remises_et_total(
    connexion: asyncpg.Connection, etablissement_id: int, brouillon: dict, panier: _Panier, calculees: list[dict], sous_total: int, frais: int, moment: datetime
) -> tuple[Resultat | None, list[dict], list[dict], int, int]:
    """Les remises retenues (recalculées chez nous), les lignes avec les articles offerts, le sous-total et le total. ``(refus, retenues, lignes, sous_total, total)``."""
    retenues: list[dict] = []
    offertes: list[dict] = []
    if brouillon.get("remises"):
        retenues, offertes, motif = await _remises_du_panier(
            connexion, etablissement_id, panier, brouillon["mode"], calculees, sous_total, moment,
            {**(brouillon.get("client") or {}), "remplace": brouillon.get("remplace") or brouillon.get("reecrite")}, brouillon["remises"], brouillon.get("codes") or (),  # point 6 : le rang de la remplacée ; C2 point 9 : ou de la commande de l'appel réécrite
        )
        if motif:
            return _refus("REFUSEE", raison=motif), [], calculees, sous_total, 0
    sous_total += sum(l["prix_unitaire"] * l["quantite"] for l in offertes)  # un article offert part à son prix de carte, la remise du même montant l'annule
    return None, retenues, calculees + offertes, sous_total, sous_total + frais - sum(r["montant"] for r in retenues)


def _enregistree(faits: dict, annonce: dict | None, mode: str, maintenant_: datetime, fuseau: ZoneInfo) -> Resultat:
    """La réponse d'une commande enregistrée : ses faits, dont ``quand_dit`` (l'heure dite) et le mode. C6 n° 5 (décision d'Evan 25/11 9 h 30) : le modèle dit la
    confirmation d'après ces faits ; aucune phrase. TA-9 (fiche du temps d'attente) : une annonce du chiffre donne ``quand_dit`` (l'heure arrondie, ``heure_dite``),
    ``delai_minutes`` (le chiffre) et ``delai_renseigne`` ; V-6 : sans chiffre, ``delai_renseigne`` faux, ni heure ni durée (la consigne ``CONSIGNE_DELAI_INCONNU``
    est celle de ce fait, ``porte.A_FAIRE_DES_FAITS``)."""
    # M121 : l'heure annoncée d'une livraison compte le délai de la zone en entier (E-42) : c'est son ARRIVÉE, pas l'heure où elle est prête.
    faits["mode"] = mode
    if faits["heure_annoncee"] is not None and faits["heure_annoncee"] < maintenant_:
        faits["heure_annoncee_passee"] = True  # 10B-c (audit de Pierre, point 11) : l'heure gardée d'une commande changée est déjà passée ; le modèle le sait
    if annonce is not None and annonce.get("promesse_passee"):
        faits["heure_annoncee_passee"] = True
    if annonce is None:
        # Chantier Partie 1, lot 6 (L06-41, ``banc-b2/guichet_candidat.py`` ``_enregistrer``) : la même forme que l'annonce d'un délai.
        faits["quand_dit"] = f"pour {quand_dit(faits['heure_annoncee'], maintenant_, fuseau)}"
        return Resultat("ENREGISTREE", faits)
    a = annonce["annonce"]
    if a is None:
        faits["delai_renseigne"] = False  # V-6 : commande prise sans heure ; le portail est prévenu quand elle part (Q4-1, ``qui_prevenir.heure_a_confirmer``)
        return Resultat("ENREGISTREE", faits)
    faits["annonce"] = {"format": a.format, "minutes": a.minutes}  # TA-12, INV-50 : plus de phrase composée (``dite``) dans les faits
    faits["quand_dit"] = heure_dite(a.prete, fuseau)
    faits["delai_minutes"] = a.minutes
    faits["delai_renseigne"] = True
    return Resultat("ENREGISTREE", faits)


@dataclass
class _ACommande:
    """Tout ce que l'écriture d'une commande reçoit, déjà contrôlé et chiffré par ``enregistrer_commande`` : elle n'ajoute aucune règle."""

    etablissement_id: int
    brouillon: dict
    mode: str
    client: dict
    cree_par: str
    heure_voulue: datetime | None
    heure_annoncee: datetime | None  # V-6 : ``None`` = commande prise sans heure (chiffre vide)
    zone: dict | None
    retenues: list[dict]
    calculees: list[dict]
    sous_total: int
    frais: int
    total: int
    paiement: dict
    moyens: list
    reste: dict
    cle: str
    maintenant: datetime
    fuseau: ZoneInfo
    reglages: dict
    statut: str  # ``retenue`` (l'agent, envoi à la fin de l'appel) ou ``nouvelle`` (envoyée tout de suite par l'appelant)


async def _ecrire_la_commande(connexion: asyncpg.Connection, a: _ACommande) -> tuple[Resultat | None, uuid.UUID, str]:
    """Écrit la commande, ses lignes et la fiche du client en UNE transaction. ``(deja_fait, numero, numero_court)`` : ``deja_fait`` non vide quand le même appel
    a déjà enregistré le même panier (rien n'est écrit, le numéro rendu est celui du premier)."""
    etablissement_id, brouillon, client, cree_par, module = a.etablissement_id, a.brouillon, a.client, a.cree_par, a.reglages["module"]
    mode, heure_voulue, heure_annoncee, zone, retenues, calculees = a.mode, a.heure_voulue, a.heure_annoncee, a.zone, a.retenues, a.calculees
    sous_total, frais, total, paiement, moyens, reste = a.sous_total, a.frais, a.total, a.paiement, a.moyens, a.reste
    cle, maintenant_, fuseau, reglages = a.cle, a.maintenant, a.fuseau, a.reglages
    # M14 : les taux sont FIGÉS ici, avec la commande (un changement de la carte ne touche pas une commande déjà prise). Les frais et les remises
    # n'ont pas de taux propre : ils suivent celui de la plus grande part du panier.
    taux_du_panier = taux_majoritaire(calculees)
    numero = uuid.uuid4()
    remplace = _numero_remplace(brouillon)
    async with connexion.transaction():
        await poser_session(connexion, cree_par if cree_par in SOURCES else "agent", f"commande:{cree_par}")
        # Le verrou anti-doublon : deux appels simultanés du même panier s'attendent ; le second rend le numéro du premier.
        await connexion.execute("SELECT pg_advisory_xact_lock(hashtext($1))", f"resto_commande:{etablissement_id}:{cle}")
        # Clôture, lot B4 (M2) : une commande ANNULÉE n'est jamais « déjà faite » : changée après l'enregistrement (l'heure, même panier), l'ancienne est
        # annulée puis la nouvelle enregistrée ; avant, l'anti-doublon rendait l'ancienne annulée comme enregistrée et la commande était perdue
        # 10B-c : la neuve qui remplace une commande n'est jamais « déjà faite » par celle qu'elle remplace
        existante = await connexion.fetchrow(
            "SELECT numero, numero_court, heure_annoncee, total FROM mark.resto_commande WHERE site_id = $1 AND cle_doublon = $2 AND statut <> 'annulee' "
            "AND ($3::uuid IS NULL OR numero <> $3)",
            etablissement_id, cle, remplace)
        if existante is not None:
            deja = {"numero": str(existante["numero"]), "numero_court": existante["numero_court"], "heure_annoncee": existante["heure_annoncee"], "total": existante["total"],
                    "quand_dit": heure_dite(existante["heure_annoncee"], fuseau) if existante["heure_annoncee"] else None}
            return Resultat("DEJA_FAIT", deja), numero, ""
        prefixe = _prefixe_du_numero(
            module["numero_mode"], module["prefixe_mixte"], mode, moyens, reste,
            reglages["prefixe_numero_court"],
        )
        if remplace is not None:
            # 10B-c (C1) : la neuve garde le numéro court que le client a entendu ; l'ancienne est lue dans CET établissement, sinon rien n'est écrit
            visee = await connexion.fetchrow(
                "SELECT numero_court, mode, paiement, statut, remplace, tentatives, ref_fournisseur FROM mark.resto_commande WHERE site_id = $1 AND numero = $2 FOR UPDATE",
                etablissement_id, remplace)
            if visee is None:
                return Resultat("INTROUVABLE", {"numero": str(remplace)}), numero, ""
            if remplacee_est_annulee(visee):
                numero_court = f"{prefixe}{await prendre_le_numero_du_jour(connexion, etablissement_id, a.maintenant)}"  # INV-4 : une annulée ne revit pas : numéro neuf du jour (Pierre, 02/12)
            else:
                numero_court = _numero_court_du_remplacement(a, visee, prefixe)
            entre_au_compte = visee["statut"] in SORTIES_DU_COMPTE  # CMD-17 : la remplacée annulée est déjà sortie du compte du client : la neuve en est une de plus
            remplace = await _racine_du_remplacement(connexion, etablissement_id, remplace, visee, cree_par if cree_par in SOURCES else "agent")
        else:
            entre_au_compte = True
            compteur = await prendre_le_numero_du_jour(connexion, etablissement_id, a.maintenant)
            numero_court = f"{prefixe}{compteur}"
        await connexion.execute(
            "INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, heure_voulue, heure_annoncee, telephone, prenom, "
            "second_numero, adresse, zone_id, remises, sous_total, frais, total, paiement, note, statut, cree_par, appel_id, "
            "cle_doublon, cree_le, maj_le, taux_tva_frais, consigne_livreur, remplace, accord_donne_le, dernier_essai_le, frais_inconnus) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::jsonb, $10::jsonb, $11, $12::jsonb, $13, $14, $15, "
            "$16::jsonb, $17, $24, $18, $19, $20, $21, $21, $22, $23, $25, CASE WHEN $24 = 'retenue' THEN $21::timestamptz END, CASE WHEN $24 IN ('nouvelle', 'envoyee') THEN $21::timestamptz END, $26)",
            numero, numero_court, etablissement_id, mode, heure_voulue, heure_annoncee, client["telephone"], client.get("prenom"),
            json.dumps(client["second_numero"]) if client.get("second_numero") else None,
            json.dumps(brouillon["adresse"]) if brouillon.get("adresse") else None,
            zone["id"] if zone else None,
            _remises_en_json(retenues, taux_du_panier),
            sous_total, frais, total,
            json.dumps({"moyens": moyens, "rendu_sur": paiement.get("rendu_sur"), "reste_par_moyen": reste}),
            brouillon.get("note"), cree_par, brouillon.get("appel_id"), cle, maintenant_, taux_du_panier if frais else None,
            (brouillon.get("consigne_livreur") or None),  # lot 16 : la consigne pour le livreur, envoyée à la caisse dans ``customer.delivery_notes``
            a.statut, remplace, _frais_inconnus(a),  # DC-1 : la commande GARDE que ses frais sont à confirmer (le ticket et la caisse le disent)
        )
        await _ecrire_les_lignes(connexion, numero, etablissement_id, calculees)
        # La fiche du client : créée ou mise à jour (consignes et adresses gardées). 10B-c (X20) : la neuve qui en remplace une n'est pas une commande de plus.
        await connexion.execute(
            "INSERT INTO mark.resto_client (site_id, telephone, prenom, derniere_commande_id, derniere_commande_le, nb_commandes, cree_le, maj_le) "
            "VALUES ($1, $2, $3, $4, $5, $6, $5, $5) ON CONFLICT (site_id, telephone) DO UPDATE SET "
            "prenom = coalesce(EXCLUDED.prenom, mark.resto_client.prenom), derniere_commande_id = EXCLUDED.derniere_commande_id, "
            "derniere_commande_le = EXCLUDED.derniere_commande_le, nb_commandes = mark.resto_client.nb_commandes + $6, maj_le = EXCLUDED.maj_le",
            etablissement_id, client["telephone"], client.get("prenom"), numero, maintenant_, 1 if entre_au_compte else 0,
        )
        # Lot 5 : la fiche du client et son nombre de commandes viennent de changer : relues à leur prochaine lecture dans cet appel
        oublier(connexion, cle_du_client(etablissement_id, client["telephone"]))
        oublier(connexion, ("nb_commandes_du_client", etablissement_id, client["telephone"]))
        await _noter_les_offres_acceptees(connexion, a, numero)
        await _lier_les_ventes(connexion, a, numero)
    return None, numero, numero_court


async def _racine_du_remplacement(connexion: asyncpg.Connection, etablissement_id: int, remplace: uuid.UUID, visee: asyncpg.Record, source: str) -> uuid.UUID:
    """10B-c (audit de Pierre, point 4) : la commande que la neuve remplace est elle-même une neuve jamais partie (``retenue`` ou ``nouvelle``, aucune tentative, aucune
    référence de la caisse) d'un appel planté ou pas fini : elle est annulée dans la transaction de l'écriture et la neuve remplace SA racine (celle qui est en caisse) ;
    sinon L12 resterait en cuisine. Un refus (l'envoi vient de la prendre, sous le verrou c'est impossible) garde la visée : elle est partie, la neuve la remplace."""
    if visee["remplace"] is None or visee["statut"] not in ("retenue", "nouvelle") or visee["tentatives"] or visee["ref_fournisseur"] is not None:
        return remplace
    if (await changer_statut(connexion, etablissement_id, remplace, visee["statut"], "annulee", source, cause="remplacee")).statut != "OK":
        return remplace
    return visee["remplace"]


def _numero_remplace(brouillon: dict) -> uuid.UUID | None:
    """10B-c : le numéro long de la commande que la neuve remplace (``brouillon["remplace"]``), ``None`` sans remplacement. Un numéro mal formé lève (``ValueError``) :
    c'est le code qui le pose, jamais une saisie."""
    remplace = brouillon.get("remplace")
    return uuid.UUID(str(remplace)) if remplace else None


async def _ecrire_les_lignes(connexion: asyncpg.Connection, numero: uuid.UUID, etablissement_id: int, calculees: list[dict]) -> None:
    for rang, l in enumerate(calculees, start=1):
        await connexion.execute(
            "INSERT INTO mark.resto_commande_ligne (numero, site_id, rang, code_caisse, nom, prix_unitaire, quantite, note, choix, retires, formule_ref, taux_tva, poids_g, offerte) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::jsonb, $10, $11, $12, $13, $14)",
            numero, etablissement_id, rang, l["code_caisse"], l["nom"], l["prix_unitaire"], l["quantite"], l["note"],
            json.dumps(l["choix"]), l["retires"], l["formule_id"], l["taux_tva"], l.get("poids_g"), bool(l.get("offerte")),
        )


def _remises_en_json(retenues: list[dict], taux_du_panier: Any) -> str:
    """Les remises écrites avec la commande ; ``ref`` (10B-c, audit de Pierre, point 6) : une commande reprise retrouve ses remises (et le code dit) par leur référence."""
    return json.dumps([{"ref": r["ref"], "nom": r["nom"], "montant": r["montant"], "ref_caisse": r["ref_caisse"], "taux_tva": taux_du_panier} for r in retenues])


async def _noter_les_offres_acceptees(connexion: asyncpg.Connection, a: _ACommande, numero: uuid.UUID) -> None:
    """M38 : les offres dites dans cet appel et portées par la commande passent à « acceptée » (sans appel connu, rien n'est noté). Dans son propre point de reprise :
    un compteur d'écran (table absente d'une base pas encore mise à niveau, par exemple) ne défait jamais une commande, mais il se voit."""
    try:
        async with connexion.transaction():
            await noter_l_acceptation(connexion, a.etablissement_id, a.brouillon.get("appel_id"), [r["id"] for r in a.retenues if r.get("id") is not None], numero)
    except Exception:  # un compteur d'écran ne défait jamais une commande, mais il se voit
        logging.exception("[.mark] Offer acceptance not counted")  # journal standard, repris par celui de l'application (``InterceptHandler``)


async def _lier_les_ventes(connexion: asyncpg.Connection, a: _ACommande, numero: uuid.UUID) -> None:
    """L4-6 (INV-55, F13) : les questions de vente de cet appel sont liées à la commande enregistrée (``resto_vente_proposee``). Dans son propre point de reprise :
    une trace de mesure (table absente d'une base pas encore mise à niveau, par exemple) ne défait jamais une commande, mais elle se voit."""
    try:
        async with connexion.transaction():
            await lier_a_la_commande(connexion, a.etablissement_id, a.brouillon.get("appel_id"), numero, a.sous_total)
    except Exception:  # une trace de mesure ne défait jamais une commande, mais elle se voit
        logging.exception("[.mark] Upsell trace not linked")  # journal standard, repris par celui de l'application (``InterceptHandler``)


async def enregistrer_commande(
    connexion: asyncpg.Connection,
    etablissement_id: int,
    brouillon: dict,
    jeton_relecture: str | None,
    *,
    declencher_envoi: Callable[[uuid.UUID], Awaitable[None]] | None = None,
) -> Resultat:
    """Enregistre une commande. Recalcule les prix, le total, les frais et les remises depuis la carte ; revérifie
    ouverture, ruptures, zone, minimum et paiement ; rend ``ENREGISTREE`` (numéro, numéro court, heure annoncée, total),
    ``INCOMPLETE`` (UN manque à la fois), un refus fermé ou ``DEJA_FAIT`` (même appel + même panier = même numéro).

    ``brouillon`` : ``mode``, ``client {telephone, prenom?, second_numero?}``, ``lignes [{code_caisse, quantite?, note?,
    choix?, retires?}]``, ``heure_voulue?`` (aware ; vide = dès que possible), ``adresse?``, ``zone_id?`` (livraison),
    ``remises? [{ref|nom}]``, ``paiement {moyens, reste_par_moyen, rendu_sur?}``, ``note?``, ``appel_id?``, ``cree_par?``.
    ``jeton_relecture`` : exigé (la relecture en deux temps, lot 24, en définit la preuve ; ici : non vide).
    ``declencher_envoi`` : l'envoi tout de suite (le portail, l'essai de la prise) ; sans lui, une commande de l'agent est écrite ``retenue`` et ne part
    qu'à la fin de l'appel (§ 17, Evan 24/11 : « tant qu'on n'est pas à la fin de l'appel, la commande n'est pas envoyée »)."""
    retenue = brouillon.get("cree_par", "agent") == "agent" and declencher_envoi is None
    refus, a, annonce = await _controler_la_commande(connexion, etablissement_id, brouillon, jeton_relecture, "retenue" if retenue else "nouvelle")
    if refus is not None or a is None:
        return refus or _refus("ARGUMENT_INVALIDE")
    deja_fait, numero, numero_court = await _ecrire_la_commande(connexion, a)
    if deja_fait is not None:
        return deja_fait
    if declencher_envoi is not None:
        await declencher_envoi(numero)  # l'envoi : après l'enregistrement validé, clé de tâche = le numéro
    faits = {"numero": str(numero), "numero_court": numero_court, "heure_annoncee": a.heure_annoncee, "total": a.total}
    if _frais_inconnus(a):
        faits["frais_inconnus"] = True  # DC-1 : la commande est enregistrée, ses frais de livraison seront confirmés (jamais « gratuits »)
    return _enregistree(faits, annonce, a.mode, a.maintenant, a.fuseau)


async def reecrire_la_commande(
    connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID, brouillon: dict, jeton_relecture: str | None
) -> Resultat:
    """Lot 8b-1b (E4 ; § 17 l.404) : la commande ``retenue`` de l'appel, changée après le « oui », est RÉÉCRITE à sa place : même numéro, même numéro court, même clé
    anti-doublon ; ses lignes, ses totaux, ses remises, sa note, son adresse, le prénom et le règlement deviennent ceux du brouillon, contrôlé et chiffré comme à l'enregistrement
    (tout ou rien : un refus ne touche à rien). Rien ne part en caisse : la fin de l'appel enverra cette version. ``ENREGISTREE`` (les mêmes faits que l'enregistrement), le
    refus de l'enregistrement, ``INTERDIT`` (``statut_actuel`` : la ligne n'est plus ``retenue``) ou ``INTROUVABLE``.

    Clôture lot 3 (INV-4, CMD-2, CMD-17) : une ligne ``annulee`` ne revit JAMAIS (``rouvrir`` est supprimé) : elle rend ``INTERDIT`` (``statut_actuel`` ``annulee``) et l'appelant écrit une
    ligne neuve qui la ``remplace`` ; une allergie dite après le « oui » ne l'annule plus, elle pose la marque ``accord_retire_le`` : la ligne reste ``retenue`` et c'est ici que le nouveau « oui » la réécrit."""
    # C2 (points 9 et 13) : la commande réécrite est déjà dans le compte du client et dans son quart d'heure (comptée à son écriture) : elle se lit comme une commande remplacée, sans elle
    # dans le rang de fidélité ni dans la capacité (``reecrite`` : son numéro ; la remplacée d'un autre appel, elle, reste ``remplace``)
    if await connexion.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1 AND site_id = $2", uuid.UUID(str(numero)), etablissement_id) == "retenue":
        brouillon = {**brouillon, "reecrite": str(numero)}
    refus, a, annonce = await _controler_la_commande(connexion, etablissement_id, brouillon, jeton_relecture, "retenue")
    if refus is not None or a is None:
        return refus or _refus("ARGUMENT_INVALIDE")
    numero = uuid.UUID(str(numero))
    numero_court = await _reecrire_la_ligne(connexion, a, numero)
    if numero_court is None:
        actuel = await connexion.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1 AND site_id = $2", numero, etablissement_id)
        return Resultat("INTROUVABLE", {"numero": str(numero)}) if actuel is None else Resultat("INTERDIT", {"numero": str(numero), "statut_actuel": actuel})
    faits = {"numero": str(numero), "numero_court": numero_court, "heure_annoncee": a.heure_annoncee, "total": a.total}
    if _frais_inconnus(a):
        faits["frais_inconnus"] = True  # DC-1 : la commande est enregistrée, ses frais de livraison seront confirmés (jamais « gratuits »)
    return _enregistree(faits, annonce, a.mode, a.maintenant, a.fuseau)


def _numero_court_du_remplacement(a: _ACommande, remplacee: asyncpg.Record, prefixe: str) -> str:
    """Second audit de Pierre (point 16) : la neuve garde le compteur du numéro que le client a entendu, mais prend le préfixe de SON mode (E12 devient L12 quand il passe en
    livraison) ; le préfixe de la remplacée est recalculé comme à la réécriture, et le numéro est gardé tel quel s'il ne le porte pas (réglages changés entre-temps)."""
    ancien_numero = str(remplacee["numero_court"] or "")
    paiement = remplacee["paiement"]
    paiement = (json.loads(paiement) if isinstance(paiement, str) else paiement) or {}
    module = a.reglages["module"]
    ancien = _prefixe_du_numero(module["numero_mode"], module["prefixe_mixte"], remplacee["mode"], paiement.get("moyens") or [], paiement.get("reste_par_moyen") or {},
                                a.reglages["prefixe_numero_court"])
    return prefixe + ancien_numero[len(ancien):] if ancien_numero.startswith(ancien) else ancien_numero


def _numero_court_reecrit(a: _ACommande, ancienne: asyncpg.Record) -> str:
    """Reprise R1 de l'audit de 8b-1b : le préfixe suit le mode de numéro (``type`` : L, E, S ; ``moyen`` : le règlement), le compteur du jour reste celui de la commande.
    Le préfixe d'avant est recalculé sur la ligne d'avant avec les mêmes réglages ; s'il ne la précède pas (réglages changés pendant l'appel), le numéro est gardé tel quel."""
    module, ancien_numero = a.reglages["module"], str(ancienne["numero_court"] or "")
    paiement = ancienne["paiement"]
    paiement = (json.loads(paiement) if isinstance(paiement, str) else paiement) or {}

    def prefixe(mode: str, moyens: list[dict], reste: dict) -> str:
        return _prefixe_du_numero(module["numero_mode"], module["prefixe_mixte"], mode, moyens, reste, a.reglages["prefixe_numero_court"])

    ancien = prefixe(ancienne["mode"], paiement.get("moyens") or [], paiement.get("reste_par_moyen") or {})
    if not ancien_numero.startswith(ancien):
        return ancien_numero
    return prefixe(a.mode, a.moyens, a.reste) + ancien_numero[len(ancien):]


# La seule ligne qu'une réécriture prend : la ``retenue`` (INV-4 : une ``annulee`` ne revit jamais, CMD-17)
_LIRE_LA_LIGNE_A_REECRIRE = "SELECT numero_court, mode, paiement, statut, remplace FROM mark.resto_commande WHERE numero = $1 AND site_id = $2 AND statut = 'retenue' FOR UPDATE"


async def _reecrire_la_ligne(connexion: asyncpg.Connection, a: _ACommande, numero: uuid.UUID) -> str | None:
    """La réécriture en UNE transaction ; la requête vérifie elle-même que la ligne est encore ``retenue`` (une fin d'appel qui l'envoie en même temps attend ce verrou et part
    avec la nouvelle version). Le compte de commandes du client ne bouge pas : c'est la même commande. Le numéro court garde son compteur et prend le préfixe de la nouvelle
    version (``_numero_court_reecrit``). Rend le numéro court, ``None`` si rien n'est réécrit."""
    client, brouillon = a.client, a.brouillon
    taux_du_panier = taux_majoritaire(a.calculees)
    async with connexion.transaction():
        await poser_session(connexion, "agent", "commande:reecriture")
        ancienne = await connexion.fetchrow(_LIRE_LA_LIGNE_A_REECRIRE, numero, a.etablissement_id)
        if ancienne is None:
            return None
        # Le nouveau « oui » efface les marques « accord retiré » (T35, 056, CMD-2) et « annulée par le client » (063) de la commande ; une ligne alertée par le filet puis
        # réaccordée redevient lue par le filet (sans cela, un appel planté après le nouveau « oui » ne serait plus jamais envoyé par le filet), par la marque posée plus bas,
        # jamais en effaçant l'alerte du portail (068). L'âge de l'accord repart du nouveau « oui » (``accord_donne_le``, 063).
        numero_court = await connexion.fetchval(
            "UPDATE mark.resto_commande SET mode = $3, heure_voulue = $4, heure_annoncee = $5, telephone = $6, prenom = $7, second_numero = $8::jsonb, adresse = $9::jsonb, "
            "zone_id = $10, remises = $11::jsonb, sous_total = $12, frais = $13, total = $14, paiement = $15::jsonb, note = $16, maj_le = $17, accord_donne_le = $17, taux_tva_frais = $18, "
            "consigne_livreur = $19, numero_court = $20, accord_retire_le = NULL, annulee_par_le_client_le = NULL, frais_inconnus = $21 WHERE numero = $1 AND site_id = $2 AND statut = 'retenue' RETURNING numero_court",
            numero, a.etablissement_id, a.mode, a.heure_voulue, a.heure_annoncee, client["telephone"], client.get("prenom"),
            json.dumps(client["second_numero"]) if client.get("second_numero") else None, json.dumps(brouillon["adresse"]) if brouillon.get("adresse") else None,
            a.zone["id"] if a.zone else None, _remises_en_json(a.retenues, taux_du_panier), a.sous_total, a.frais, a.total,
            json.dumps({"moyens": a.moyens, "rendu_sur": a.paiement.get("rendu_sur"), "reste_par_moyen": a.reste}), brouillon.get("note"), a.maintenant,
            taux_du_panier if a.frais else None, brouillon.get("consigne_livreur") or None, _numero_court_reecrit(a, ancienne), _frais_inconnus(a),
        )
        if numero_court is None:
            return None
        # Décision du coordinateur (03/12 21 h 33, INV-23, P3) : les alertes du filet et « accord retiré » restent au portail (avec leur « vu ») ; le « oui » note à part, sur
        # la commande, la plus haute d'avant lui : le filet ne compte plus qu'après (``liaison.commandes_retenues_a_reprendre``), sans toucher la ligne du portail
        await connexion.execute(
            "UPDATE mark.resto_commande k SET derniere_alerte_avant_le_oui = a.derniere FROM (SELECT max(id) AS derniere FROM mark.resto_alerte "
            "WHERE site_id = $1 AND numero = $2 AND raison = ANY($3::text[])) a WHERE k.site_id = $1 AND k.numero = $2 AND a.derniere IS NOT NULL",
            a.etablissement_id, numero, list(ALERTES_D_UNE_RETENUE))
        await connexion.execute("DELETE FROM mark.resto_commande_ligne WHERE numero = $1 AND site_id = $2", numero, a.etablissement_id)
        await _ecrire_les_lignes(connexion, numero, a.etablissement_id, a.calculees)
        await connexion.execute(
            "UPDATE mark.resto_client SET prenom = coalesce($3, prenom), maj_le = $4 WHERE site_id = $1 AND telephone = $2",  # le compte ne bouge pas : c'est la même commande
            a.etablissement_id, client["telephone"], client.get("prenom"), a.maintenant,
        )
        oublier(connexion, ("nb_commandes_du_client", a.etablissement_id, client["telephone"]))
        oublier(connexion, cle_du_client(a.etablissement_id, client["telephone"]))
        await _noter_les_offres_acceptees(connexion, a, numero)
        await _lier_les_ventes(connexion, a, numero)
    return numero_court


async def _controler_la_commande(
    connexion: asyncpg.Connection, etablissement_id: int, brouillon: dict, jeton_relecture: str | None, statut: str
) -> tuple[Resultat | None, _ACommande | None, dict | None]:
    """Les contrôles et le chiffrage d'une commande avant toute écriture (ouverture, carte et ruptures relues, zone, remises, règlement, heure annoncée) :
    ``(refus, None, None)`` ou ``(None, commande à écrire, annonce)``. Partagés par l'enregistrement et la réécriture : la même règle pour les deux."""
    maintenant_ = await maintenant(connexion)
    fuseau = ZoneInfo(await fuseau_de(connexion, etablissement_id))
    mode = brouillon.get("mode")
    heure_voulue = brouillon.get("heure_voulue")
    remplacee = await commande_remplacee(connexion, etablissement_id, brouillon.get("remplace") or brouillon.get("reecrite"))  # point 11 : l'heure gardée n'est jamais contrôlée
    if remplacee_est_annulee(remplacee):
        remplacee = None  # INV-4, CMD-17 : la neuve d'une annulée est une commande neuve : ni heure gardée, ni heure figée, ni « rien de plus à préparer » ; seul le lien ``remplace`` reste
    figee = remplacee if brouillon.get("remplace") else None  # I3 (audit C2) : la commande de l'appel réécrite ne compte pas dans sa place, mais son heure annoncée n'est pas figée
    sans_ajout = await _ne_prepare_rien_de_plus(connexion, etablissement_id, brouillon, remplacee, heure_voulue, mode)
    refus = (_manques_de_la_demande(brouillon, jeton_relecture, maintenant_, gardee=heure_gardee(remplacee, heure_voulue, mode))
             or (None if sans_ajout else await creneau_refuse(connexion, etablissement_id, mode, heure_voulue, maintenant_, fuseau, remplacee=remplacee)))
    if refus is not None:
        return refus, None, None
    moment = moment_de_la_commande(heure_voulue, maintenant_)  # l'ouverture au moment de la commande (l'heure voulue si elle est planifiée)
    etat = await etat_combine(connexion, etablissement_id, mode, moment)  # ouvert à ce moment : sert l'annonce de l'heure plus bas
    carte = await carte_du_restaurant(connexion, etablissement_id, moment)  # D61 point 3 : la carte de l'appel, ses prix du début à la fin
    # Lot 5 : une rupture posée pendant l'appel refuse l'enregistrement : les ruptures sont relues à la base ici
    ruptures = {r["code_caisse"] for r in await ruptures_du_restaurant(connexion, etablissement_id, moment, relire=True)}
    reglages = await reglages_de_l_enregistrement(connexion, etablissement_id, relire=True)  # UNE lecture, relue à la base : moyens, plafond, module, préfixe du numéro
    panier = _Panier(carte, mode, ruptures, reglages["module"]["moities_prix"], maintenant_.astimezone(fuseau), heure_voulue)  # RET6 : la règle de l'établissement
    calculees, sous_total, erreur = _lignes(panier, brouillon["lignes"], await deja_commandees(connexion, etablissement_id, brouillon.get("remplace")))
    if erreur:
        return erreur, None, None
    zone, frais, erreur = await _zone_et_frais(connexion, etablissement_id, mode, brouillon.get("zone_id"), sous_total)  # livraison : la zone de CET établissement
    if erreur:
        return erreur, None, None
    # Remises : recalculées chez nous au centime, jamais le montant du modèle ; seules celles que le chiffrage de l'appel a nommées
    erreur, retenues, calculees, sous_total, total = await _remises_et_total(connexion, etablissement_id, brouillon, panier, calculees, sous_total, frais, moment)
    erreur = erreur or _controler_le_reglement(brouillon, reglages, total, calculees)  # moyens acceptés, plafond du titre-restaurant, le compte est bon
    if erreur:
        return erreur, None, None
    paiement, moyens, reste = _reglement_du_brouillon(brouillon)
    annonce, heure_annoncee = await _heure_annoncee(connexion, etablissement_id, mode, heure_voulue, maintenant_, zone, etat, figee)  # écrite ici, sur la demande : la puce ne la touche plus
    a = _ACommande(
        etablissement_id, brouillon, mode, brouillon.get("client") or {}, brouillon.get("cree_par", "agent"), heure_voulue, heure_annoncee, zone, retenues, calculees,
        sous_total, frais, total, paiement, moyens, reste, _cle_doublon(brouillon, calculees), maintenant_, fuseau, reglages, statut,
    )
    return None, a, annonce


# --------------------------------------------------------------------------- #
# Statuts, retrouver, planifiées
# --------------------------------------------------------------------------- #


# A6 : les statuts où le client ne tient plus la commande : elle sort de son compte (le changement d'une commande, l'ancienne annulée, ne compte jamais deux fois). Une commande en « echec » y RESTE
# (décision du coordinateur) : le client l'a passée, le restaurant doit encore la saisir ; son renvoi (echec -> envoyee) ne change donc rien au compte.
SORTIES_DU_COMPTE = frozenset({"annulee", "refusee"})


async def _retirer_du_compte_du_client(connexion: asyncpg.Connection, etablissement_id: int, telephone: str | None, maintenant_: datetime) -> None:
    """Le compte de commandes du client (fidélité) suit les commandes TENUES : une sortie le diminue d'une, dans la transaction du changement de statut."""
    if not telephone:
        return
    await connexion.execute(
        "UPDATE mark.resto_client SET nb_commandes = GREATEST(nb_commandes - 1, 0), maj_le = $3 WHERE site_id = $1 AND telephone = $2", etablissement_id, telephone, maintenant_)
    oublier(connexion, cle_du_client(etablissement_id, telephone))
    oublier(connexion, ("nb_commandes_du_client", etablissement_id, telephone))


# 10B-c (X20) : une commande remplacée et sa neuve comptent pour UNE. La neuve n'entre pas au compte à son écriture : elle n'en sort pas tant que l'ancienne est tenue ;
# l'ancienne n'en sort pas quand une neuve tenue la remplace. Lu par la requête du changement de statut, dans sa transaction.
_HORS_DU_COMPTE = (
    "((mark.resto_commande.remplace IS NOT NULL AND NOT EXISTS (SELECT 1 FROM mark.resto_commande a WHERE a.site_id = $2 AND a.numero = mark.resto_commande.remplace "
    "AND a.statut IN ('annulee', 'refusee'))) "
    "OR EXISTS (SELECT 1 FROM mark.resto_commande n WHERE n.site_id = $2 AND n.remplace = $1 AND n.statut NOT IN ('annulee', 'refusee'))) AS hors_du_compte"
)



# Clôture lot 1 (063, CMD-10, CMD-16 ; glossaire § C) : pourquoi une commande est ``annulee``, liste fermée (la base la tient aussi)
CAUSES_D_ANNULATION = frozenset({"client", "remplacee", "allergie", "caisse", "portail", "changement_non_fait"})
CAUSE_PAR_SOURCE = {"caisse": "caisse", "portail": "portail"}
# Les alertes d'une ligne ``retenue`` (``resto_alerte.raison``) : celle du filet (appel jamais fini) et celle de l'accord retiré ; un nouveau « oui » ne les efface plus
# (décision du 03/12 21 h 33) : il note la dernière sur la commande (``derniere_alerte_avant_le_oui``, 068)
ALERTES_D_UNE_RETENUE = ("filet", "accord_retire")

async def changer_statut(
    connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID, de: str, vers: str, source: str, *, cause: str | None = None
) -> Resultat:
    """Un pas du chemin fermé. Clôture lot 1 (063, CMD-10) : vers ``annulee``, ``cause`` dit pourquoi (``CAUSES_D_ANNULATION``) ; sans cause, la source la donne quand elle
    suffit (``caisse``, ``portail``), sinon la cause reste inconnue (vide, P8). Vers ``nouvelle`` ou ``envoyee``, l'horloge des essais (``dernier_essai_le``) repart. ``OK`` ; ``DEJA_FAIT`` quand la commande est déjà à ``vers`` (le second geste identique,
    jamais d'écrasement) ; ``INTERDIT`` quand ``de`` n'est pas le statut actuel ou que le pas n'est pas permis ;
    ``INTROUVABLE`` : pas une commande de CET établissement."""
    if source not in SOURCES or de not in TRANSITIONS or vers not in TRANSITIONS:
        return Resultat("ARGUMENT_INVALIDE", manque="statut")
    if cause is not None and (vers != "annulee" or cause not in CAUSES_D_ANNULATION):
        return Resultat("ARGUMENT_INVALIDE", manque="cause")
    if vers == "annulee" and cause is None:
        cause = CAUSE_PAR_SOURCE.get(source)
    try:
        numero = uuid.UUID(str(numero))
    except ValueError:
        return Resultat("ARGUMENT_INVALIDE", manque="numero")
    if vers not in TRANSITIONS[de]:
        # Même geste rejoué ? On le dit avant d'interdire.
        actuel = await connexion.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1 AND site_id = $2", numero, etablissement_id)
        if actuel is None:
            return Resultat("INTROUVABLE", {"numero": str(numero)})
        return Resultat("DEJA_FAIT" if actuel == vers else "INTERDIT", {"statut_actuel": actuel, "de": de, "vers": vers})
    maintenant_ = await maintenant(connexion)
    async with connexion.transaction():
        await poser_session(connexion, source, f"statut:{source}")
        # Le statut de départ est vérifié PAR LA REQUÊTE : deux gestes simultanés, un seul passe.
        passee = await connexion.fetchrow(
            # Décision du coordinateur du 04/12 01 h 27 (R-G 2 de CMD-14) : « Renvoyer » (``echec`` -> ``envoyee``) remet le compteur d'essais, comme un premier envoi (1, jamais 0 :
            # « un envoi tenté » reste vrai, l'annulation qui suivrait est dite à la caisse) : cinq essais avant une nouvelle alerte
            "UPDATE mark.resto_commande SET statut = $4, maj_le = $5, "
            "tentatives = CASE WHEN $3 = 'echec' AND $4 = 'envoyee' THEN 1 WHEN $4 = 'envoyee' THEN tentatives + 1 ELSE tentatives END, cause_annulation = $6, "
            "dernier_essai_le = CASE WHEN $4 IN ('nouvelle', 'envoyee') THEN $5 ELSE dernier_essai_le END, "
            # Lot 16 : l'heure de l'envoi (la montre du suivi « restée nouvelle ») et celle de l'acceptation, posées par la couche d'accès, de l'heure de la source d'heure (D6)
            "envoyee_le = CASE WHEN $4 = 'envoyee' THEN $5 ELSE envoyee_le END, acceptee_le = CASE WHEN $4 = 'acceptee' AND acceptee_le IS NULL THEN $5 ELSE acceptee_le END "
            "WHERE numero = $1 AND site_id = $2 AND statut = $3 RETURNING telephone, " + _HORS_DU_COMPTE,
            numero, etablissement_id, de, vers, maintenant_, cause,
        )
        if passee is not None and vers in SORTIES_DU_COMPTE and not passee["hors_du_compte"]:
            await _retirer_du_compte_du_client(connexion, etablissement_id, passee["telephone"], maintenant_)
    if passee is not None:
        return Resultat("OK", {"numero": str(numero), "de": de, "vers": vers})
    actuel = await connexion.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1 AND site_id = $2", numero, etablissement_id)
    if actuel is None:
        return Resultat("INTROUVABLE", {"numero": str(numero)})
    return Resultat("DEJA_FAIT" if actuel == vers else "INTERDIT", {"statut_actuel": actuel, "de": de, "vers": vers})


async def accorder_la_retenue(
    connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID, source: str, *, ancienne: tuple[str, str] | None = None
) -> Resultat:
    """La retenue accordée part (``retenue → nouvelle``). 10B-c (audit de Pierre, point 3) : ``ancienne`` = ``(numéro, statut)`` d'une commande jamais envoyée qu'elle
    remplace ; elle passe ``annulee`` dans la MÊME transaction : une coupure entre les deux ne laisse ni l'ancienne annulée sans la neuve, ni l'inverse. Un refus pour
    l'ancienne (l'envoi vient de la prendre) n'empêche rien : elle est retirée après l'envoi de la neuve. Rend le résultat du pas de la neuve ; tout autre que ``OK``
    défait l'ensemble.
    Reprise 5 (relecteur 2, G2) : une commande ne peut être remplacée qu'UNE fois. La commande remplacée est verrouillée (``FOR UPDATE``) : deux accords concurrents passent l'un après
    l'autre, et le second voit la neuve déjà partie ; il n'accorde rien et rend ``REFUSEE`` (``raison: deja_remplacee``), c'est à l'appelant d'annuler la neuve et d'alerter."""
    transaction = connexion.transaction()
    await transaction.start()
    try:
        if await _deja_remplacee_par_une_autre(connexion, etablissement_id, uuid.UUID(str(numero))):
            await transaction.rollback()
            return Resultat("REFUSEE", {"raison": "deja_remplacee"}, "")
        if ancienne is not None:
            await changer_statut(connexion, etablissement_id, ancienne[0], ancienne[1], "annulee", source, cause="remplacee")
        resultat = await changer_statut(connexion, etablissement_id, numero, "retenue", "nouvelle", source)
    except BaseException:
        await transaction.rollback()
        raise
    if resultat.statut == "OK":
        await transaction.commit()
    else:
        await transaction.rollback()
    return resultat


async def _deja_remplacee_par_une_autre(connexion: asyncpg.Connection, etablissement_id: int, numero: uuid.UUID) -> bool:
    """La commande que ``numero`` remplace l'est-elle déjà par une AUTRE neuve partie (ni retenue ni morte) ? La remplacée est verrouillée avant la lecture."""
    remplace = await connexion.fetchval("SELECT remplace FROM mark.resto_commande WHERE site_id = $1 AND numero = $2", etablissement_id, numero)
    if remplace is None:
        return False
    await connexion.execute("SELECT 1 FROM mark.resto_commande WHERE site_id = $1 AND numero = $2 FOR UPDATE", etablissement_id, remplace)
    return bool(await connexion.fetchval(
        f"SELECT EXISTS (SELECT 1 FROM mark.resto_commande WHERE site_id = $1 AND remplace = $2 AND numero <> $3 AND statut <> 'retenue' AND statut NOT IN {MORTS_EN_SQL})",
        etablissement_id, remplace, numero))


def _commande(r: asyncpg.Record) -> dict:
    return {
        "numero": str(r["numero"]), "numero_court": r["numero_court"], "mode": r["mode"], "statut": r["statut"],
        "heure_voulue": r["heure_voulue"], "heure_annoncee": r["heure_annoncee"], "telephone": r["telephone"],
        "prenom": r["prenom"], "total": r["total"], "cree_par": r["cree_par"], "cree_le": r["cree_le"],
    }


async def commande_complete(connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID) -> dict | None:
    """[.mark] Lot 3 : la commande ENTIÈRE de CET établissement au format commun (lignes, choix, remises, paiement), pour qu'une prise
    l'envoie. ``None`` si ce n'est pas une commande de cet établissement. Lecture seule ; hors des 17 fonctions du contrat."""
    try:
        numero = uuid.UUID(str(numero))
    except ValueError:
        return None
    r = await connexion.fetchrow("SELECT * FROM mark.resto_commande WHERE site_id = $1 AND numero = $2", etablissement_id, numero)
    if r is None:
        return None
    lignes = await connexion.fetch("SELECT * FROM mark.resto_commande_ligne WHERE site_id = $1 AND numero = $2 ORDER BY rang", etablissement_id, numero)

    def json_(v):
        return json.loads(v) if isinstance(v, str) else v

    return {
        "numero": str(r["numero"]), "numero_court": r["numero_court"], "etablissement_id": etablissement_id, "mode": r["mode"],
        "heure_voulue": r["heure_voulue"], "heure_annoncee": r["heure_annoncee"],
        "client": {"telephone": r["telephone"], "prenom": r["prenom"], "second_numero": json_(r["second_numero"])},
        "adresse": json_(r["adresse"]), "zone_id": r["zone_id"], "remises": json_(r["remises"]) or [], "frais": r["frais"], "frais_inconnus": r["frais_inconnus"], "total": r["total"],
        "paiement": json_(r["paiement"]) or {}, "note": r["note"], "statut": r["statut"], "ref_fournisseur": r["ref_fournisseur"],
        "tentatives": r["tentatives"], "cree_par": r["cree_par"], "appel_id": r["appel_id"],
        "consigne_livreur": r["consigne_livreur"], "cause_echec": r["cause_echec"], "envoyee_le": r["envoyee_le"], "acceptee_le": r["acceptee_le"],
        "lignes": [
            {"code_caisse": l["code_caisse"], "nom": l["nom"], "prix_unitaire": l["prix_unitaire"], "quantite": l["quantite"], "note": l["note"],
             "choix": json_(l["choix"]) or [], "retires": list(l["retires"] or []), "formule_id": l["formule_ref"], "poids_g": l["poids_g"], "offerte": l["offerte"]}
            for l in lignes
        ],
        "remplace": str(r["remplace"]) if r["remplace"] else None, "modification": await _modification(connexion, etablissement_id, r["remplace"]),
    }


async def produits_des_codes(connexion: asyncpg.Connection, etablissement_id: int, codes: list[str]) -> dict[str, dict]:
    """10B-c (E3 ; audit B2) : pour chaque code de caisse d'une déclinaison, ce qu'une ligne reprise doit porter comme à l'ajout, lu à la carte de CET établissement en UNE
    requête : la référence du produit (``ref``), son lot de vente, sa vente au poids (``unite``, ``prix_par_unite``, ``arrondi``) et son accord écrit en surcouche
    (``genre``, ``nom_commun``), et le nom de la déclinaison quand le produit en a plusieurs (``declinaison``, audit de Pierre R4 : la déclinaison dite). La ligne propre à
    l'établissement passe avant celle de la carte commune, table par table. Un code inconnu n'est pas rendu."""
    if not codes:
        return {}
    lignes = await connexion.fetch(
        "SELECT d.code_caisse, d.produit_ref, d.nom, p.lot_de_vente, p.unite, p.prix_par_unite, p.arrondi, s.genre, s.nom_commun, "
        "(SELECT count(*) FROM mark.resto_declinaison a WHERE a.produit_ref = d.produit_ref AND (a.site_id IS NULL OR a.site_id = $1)) AS declinaisons "
        "FROM mark.resto_declinaison d "
        "LEFT JOIN mark.resto_produit p ON p.ref = d.produit_ref AND (p.site_id IS NULL OR p.site_id = $1) "
        "LEFT JOIN mark.resto_surcouche s ON s.objet = 'produit' AND s.ref = d.produit_ref AND (s.site_id IS NULL OR s.site_id = $1) "
        "WHERE (d.site_id IS NULL OR d.site_id = $1) AND d.code_caisse = ANY($2::text[]) "
        "ORDER BY d.site_id NULLS FIRST, p.site_id NULLS FIRST, s.site_id NULLS FIRST", etablissement_id, list(codes))
    return {
        r["code_caisse"]: {"ref": str(r["produit_ref"]), "lot_de_vente": r["lot_de_vente"], "unite": r["unite"], "prix_par_unite": r["prix_par_unite"], "arrondi": r["arrondi"],
                           "genre": r["genre"], "nom_commun": r["nom_commun"], "declinaison": r["nom"] if r["declinaisons"] > 1 else None}
        for r in lignes
    }


async def _modification(connexion: asyncpg.Connection, etablissement_id: int, remplace: uuid.UUID | None) -> dict | None:
    """10B-c (X9) : ce que la caisse doit savoir d'une neuve qui remplace une commande DÉJÀ partie (``envoyee_le`` ou ``ref_fournisseur``) : les textes du ticket
    réglés (la marque, ``mot_du_remplacement``, ``aucun_article_change``, ``mot_du_retrait`` ; audit M4, audit de Pierre R4), le numéro court remplacé et les lignes d'avant, leurs choix et retraits compris (la
    différence s'écrit à la traduction). ``None`` sans remplacement, ou quand l'ancienne n'est jamais partie (une seule version
    existe chez la caisse : la neuve, sans marque). L'ancienne et ses lignes en UNE requête, dans CET établissement."""
    if remplace is None:
        return None
    r = await connexion.fetchrow(
        "SELECT c.numero_court, c.envoyee_le, c.ref_fournisseur, c.note, c.mode, c.heure_voulue, c.adresse, "
        "COALESCE(json_agg(json_build_object('code_caisse', l.code_caisse, 'nom', l.nom, 'quantite', l.quantite, 'choix', l.choix, 'retires', l.retires, 'note', l.note) ORDER BY l.rang) "
        "FILTER (WHERE l.numero IS NOT NULL), '[]'::json) AS lignes "
        "FROM mark.resto_commande c LEFT JOIN mark.resto_commande_ligne l ON l.numero = c.numero AND l.site_id = c.site_id "
        "WHERE c.site_id = $1 AND c.numero = $2 GROUP BY c.numero", etablissement_id, remplace)
    if r is None or (r["envoyee_le"] is None and not r["ref_fournisseur"]):
        return None
    lignes = json.loads(r["lignes"]) if isinstance(r["lignes"], str) else r["lignes"]
    reglages = await reglages_du_module(connexion, etablissement_id)
    fuseau = await fuseau_de(connexion, etablissement_id)
    heure = r["heure_voulue"]  # l'heure demandée seulement : l'heure annoncée se recalcule à chaque version, elle n'est pas un changement
    adresse = json.loads(r["adresse"]) if isinstance(r["adresse"], str) else r["adresse"]
    return {"marque": reglages["marque_modification"], "mot_du_remplacement": reglages["mot_du_remplacement"], "aucun_article_change": reglages["aucun_article_change"],
            "mot_du_retrait": reglages["mot_du_retrait"], "remplace": r["numero_court"], "lignes_avant": lignes, "fuseau": fuseau,
            # second audit de Pierre (point 15) : le reste que la neuve peut changer, comparé à elle pour la tête du ticket (``modification.autres_changements``)
            "avant": {"note": r["note"], "mode": r["mode"], "heure": heure.astimezone(ZoneInfo(fuseau)).strftime("%H:%M") if heure else None, "adresse": adresse or None}}


async def statut_commande(
    connexion: asyncpg.Connection,
    etablissement_id: int,
    numero: str | None = None,
    telephone: str | None = None,
    jour: date | None = None,
) -> Resultat:
    """Retrouver une commande : par numéro (l'identifiant ou le numéro court du jour), sinon par téléphone et jour
    (le jour de l'établissement ; aujourd'hui par défaut). ``OK`` avec ``commandes`` (les plus récentes d'abord) ou
    ``INTROUVABLE``. Seulement les commandes de CET établissement."""
    if numero:
        try:
            lignes = await connexion.fetch("SELECT * FROM mark.resto_commande WHERE site_id = $1 AND numero = $2", etablissement_id, uuid.UUID(str(numero)))
        except ValueError:
            debut, fin = await _fenetre(connexion, etablissement_id, jour)
            lignes = await connexion.fetch(
                "SELECT * FROM mark.resto_commande WHERE site_id = $1 AND numero_court = $2 AND cree_le >= $3 AND cree_le < $4 ORDER BY cree_le DESC",
                etablissement_id, str(numero), debut, fin,
            )
    elif telephone:
        debut, fin = await _fenetre(connexion, etablissement_id, jour)
        lignes = await connexion.fetch(
            "SELECT * FROM mark.resto_commande WHERE site_id = $1 AND telephone = $2 AND cree_le >= $3 AND cree_le < $4 ORDER BY cree_le DESC LIMIT 20",
            etablissement_id, telephone, debut, fin,
        )
    else:
        return Resultat("ARGUMENT_INVALIDE", manque="numero")
    if not lignes:
        return Resultat("INTROUVABLE", {})
    return Resultat("OK", {"commandes": [_commande(r) for r in lignes]})


# 10B-c (audit de Fable, D1) : UNE commande par famille (la racine et tout ce qui la remplace, de maillon en maillon), lue sur le jour de service ($1 l'établissement, $2 et $3 ses
# bornes) : la vivante la plus avancée dans la chaîne ($4, l'appel en cours, est écarté avant ce choix) (``pas`` : la distance à la racine, l'heure de création ne départage que deux neuves du même rang) ; si aucune ne vit, la dernière. Une commande remplacée par une neuve vivante, même à plusieurs maillons, n'est jamais rendue : un numéro
# court, une commande. Le cloisonnement par établissement est dans chaque lecture de la requête.
_UNE_PAR_FAMILLE = (
    "WITH RECURSIVE montee AS ("
    "SELECT numero AS depart, numero, remplace, 0 AS pas FROM mark.resto_commande WHERE site_id = $1 AND cree_le >= $2 AND cree_le < $3 "
    "UNION ALL SELECT m.depart, p.numero, p.remplace, m.pas + 1 FROM montee m JOIN mark.resto_commande p ON p.site_id = $1 AND p.numero = m.remplace), "
    "famille AS (SELECT depart AS numero, numero AS racine, pas FROM montee WHERE remplace IS NULL), "
    "retenue_de_la_famille AS (SELECT DISTINCT ON (f.racine) c.numero FROM famille f JOIN mark.resto_commande c ON c.site_id = $1 AND c.numero = f.numero "
    "AND ($4::text IS NULL OR c.appel_id IS DISTINCT FROM $4) "  # second audit de Pierre : la neuve de CET appel est écartée AVANT le choix, sinon elle emporte sa famille et L12 n'est plus lue
    "ORDER BY f.racine, (c.statut IN %s), f.pas DESC, c.cree_le DESC)"
) % MORTS_EN_SQL  # une seule chaîne SQL (un morceau de f-string après la valeur se lirait comme une phrase)


async def commandes_du_jour_de_service(
    connexion: asyncpg.Connection, etablissement_id: int, exclure_appel: str | None = None, jour: date | None = None,
) -> list[dict[str, Any]]:
    """Les commandes de CET établissement dans le jour de service, les plus récentes d'abord, au plus ``LIMITE_DES_COMMANDES_DU_JOUR``, chacune avec ses lignes
    (``lignes`` : ``[{nom, quantite}]``) lues dans la MÊME requête. ``exclure_appel`` : la retenue de l'appel en cours n'est pas une commande « retrouvée » (une commande sans
    appel, du portail ou de la caisse, reste lue). 10B-c (audit de Fable, D1) : une seule commande par famille de remplacements (``_UNE_PAR_FAMILLE``). Appelée avec la lecture du jour seulement : le filtre de l'établissement et du jour est dans la requête."""
    debut, fin = await _fenetre(connexion, etablissement_id, jour)
    rows = await connexion.fetch(
        f"{_UNE_PAR_FAMILLE} "
        "SELECT c.numero, c.numero_court, c.statut, c.mode, c.total, c.telephone, c.prenom, c.adresse, c.heure_voulue, c.heure_annoncee, "
        "COALESCE(json_agg(json_build_object('nom', l.nom, 'quantite', l.quantite) ORDER BY l.rang) FILTER (WHERE l.numero IS NOT NULL), '[]'::json) AS lignes "
        "FROM mark.resto_commande c LEFT JOIN mark.resto_commande_ligne l ON l.numero = c.numero AND l.site_id = c.site_id "
        "WHERE c.site_id = $1 AND c.numero IN (SELECT numero FROM retenue_de_la_famille) AND ($4::text IS NULL OR c.appel_id IS DISTINCT FROM $4) "
        "GROUP BY c.numero ORDER BY c.cree_le DESC LIMIT $5",
        etablissement_id, debut, fin, exclure_appel, LIMITE_DES_COMMANDES_DU_JOUR,
    )
    return [{**dict(r), "lignes": json.loads(r["lignes"]) if isinstance(r["lignes"], str) else r["lignes"],
             "adresse": json.loads(r["adresse"]) if isinstance(r["adresse"], str) else r["adresse"]} for r in rows]


async def _fenetre(connexion: asyncpg.Connection, etablissement_id: int, jour: date | None) -> tuple[datetime, datetime]:
    """Le début et la fin (aware) du JOUR DE SERVICE cherché (A5) : celui de maintenant par défaut, sinon celui qui COMMENCE le ``jour`` dit ; de 06 h à 06 h, ou du ``cutoff_time`` de la caisse."""
    maintenant_ = await maintenant(connexion)
    debut_du_jour = await debut_du_jour_de_service_de(connexion, etablissement_id, maintenant_)
    if jour is not None:
        debut_du_jour = datetime.combine(jour, debut_du_jour.timetz().replace(tzinfo=None), tzinfo=debut_du_jour.tzinfo)
    return debut_du_jour, debut_du_jour + timedelta(days=1)


async def commandes_planifiees(connexion: asyncpg.Connection, etablissement_id: int, du: datetime, au: datetime) -> dict:
    """Les commandes dont l'heure voulue tombe dans ``[du, au[`` (hors annulées, refusées, en échec, et ``retenue`` : pas encore partie en caisse, T29) et le chiffre
    d'affaires à venir (E-17)."""
    if du.tzinfo is None or au.tzinfo is None:
        raise ValueError("Les bornes doivent être aware.")
    lignes = await connexion.fetch(
        "SELECT * FROM mark.resto_commande WHERE site_id = $1 AND heure_voulue >= $2 AND heure_voulue < $3 "
        "AND statut NOT IN ('annulee', 'refusee', 'echec', 'retenue') ORDER BY heure_voulue, numero_court",
        etablissement_id, du, au,
    )
    return {"commandes": [_commande(r) for r in lignes], "nombre": len(lignes), "chiffre_affaires": sum(r["total"] for r in lignes)}
