"""[.mark] Module Restauration : la vente additionnelle, lue dans la carte, les remises et les ventes de l'établissement (couche d'accès, lecture seule).

Hors des 17 fonctions du contrat. Deux questions, chacune à réponse fermée :

- ``offres_a_portee`` : parmi les remises « X achetés, Y offerts d'une autre catégorie », lesquelles sont atteintes (le panier a de quoi les déclencher mais
  l'article offert n'y est pas) ou presque atteintes (il manque un exemplaire) ; avec l'article à proposer ;
- ``trous_de_vente`` (L4-7, fiche de la vente additionnelle, lot 2 ; F13, décisions 1, 3, 5, 8, 9 d'Evan) : la liste ORDONNÉE des trous du panier à ce
  moment, chacun ``{famille, geste, quand, idees, cibles, sur_l_une_des}``. Juste après un article (``quand="article"``), dans l'ordre de ``ORDRE_COMPLETER`` :
  l'offre atteinte, la formule moins chère, la boisson, l'accompagnement, le supplément. À la fin (``quand="fin"``), dans l'ordre de ``ORDRE_FIN``.
  Le moteur commun ne connaît que la famille, le geste (un texte opaque), le moment et les idées (C23) : l'ordre et les rôles vivent ici seulement.

Une idée n'est jamais : un alcool, une rupture, un produit ou une déclinaison ``indisponible`` à ce moment, une catégorie ``jamais_propose`` ou sans rôle, un
produit dont un choix obligatoire n'a que des options payantes (C27). Son prix est celui que le chiffrage trouvera : la déclinaison au mode, plus ses frais
(consigne, emballage : PRX7). L'ordre des idées : la meilleure vente calculée de la catégorie, puis le cœur du restaurateur, puis l'ordre de la carte (C4).
Rien à proposer : une liste vide (jamais une phrase générique).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable
from zoneinfo import ZoneInfo

import asyncpg

from api.services.commande.briques.retrait_d_ingredient import options_retirables
from api.services.commande.briques.taille_fixant_le_nombre import appliquer_les_quotas

from api.db.bases_clients import remises_moteur as moteur
from api.db.bases_clients.instantane import stable
from api.db.bases_clients.restauration_carte import accord_du_produit, carte_du_restaurant, disponible_a, ruptures_du_restaurant
from api.db.bases_clients.restauration_commun import fuseau_de, maintenant, json_lu
from api.db.bases_clients.restauration_reglage import reglages_du_module
from api.db.bases_clients.restauration_remise import FAMILLE_DU_MECANISME, remises_actives_a
from api.db.bases_clients.restauration_ventes import gagnants_par_categorie, meilleures_ventes
from api.services.commande.briques import formule as FO
from api.services.commande.briques.consigne_et_emballage import LISTE_DES_FRAIS, brique_prx7_ligne_de_frais
from api.services.mots_dits import montant_en_lettres

# Lot 8 (E17) : le rôle que la fiche de la catégorie donne (``resto_categorie.role``, liste fermée du format commun) décide de la vente en plus ; aucun mot de
# restaurant n'est lu dans un nom. Les rôles que la vente propose ; ``jamais_propose`` n'est jamais proposé (l'alcool, par exemple, selon ce que le restaurateur
# a écrit). Une catégorie sans rôle (carte ancienne) : rien n'est proposé d'elle, jamais deviné. ``principal`` : le plat qui appelle un accompagnement (C14).
ROLES_PROPOSES = ("boisson", "dessert", "accompagnement")
JAMAIS_PROPOSE = "jamais_propose"
PRINCIPAL = "principal"

# Les familles (décision 1 d'Evan) et les moments (décision 8) : les seules valeurs que le moteur commun lit.
COMPLETER, PROPOSER = "completer", "proposer"
ARTICLE, FIN = "article", "fin"
# L'ordre est une donnée du métier (décision 9 d'Evan, fiche C11 et C17) : ce qui profite au client d'abord.
ORDRE_COMPLETER = ("offre", "formule", "boisson", "accompagnement", "supplement")
ORDRE_FIN = ("minimum", "livraison_offerte", "offre", "taille", "fin")
IDEES_DE_LA_FIN = 2  # décision 7 d'Evan : deux idées à la fin (Q4-4 : fixe, jamais le réglage)
A_PLUSIEURS = 3  # C17 : à partir de trois plats principaux, une taille au-dessus se propose
TYPES_DE_TAILLE = ("taille", "contenance")  # C17 : les déclinaisons qui sont des tailles


def _roles_de_la_lignee(categories: dict[str, dict], ref: str | None) -> list[str]:
    """Les rôles (non vides) de la catégorie puis de ses parents, du plus proche au plus lointain."""
    roles, vues = [], set()
    while ref and ref in categories and ref not in vues:
        vues.add(ref)
        if categories[ref].get("role"):
            roles.append(categories[ref]["role"])
        ref = categories[ref].get("parent_id")
    return roles


def _famille(categories: dict[str, dict], ref: str | None) -> str | None:
    """Le rôle proposable de la catégorie (le plus proche de sa lignée) ; ``None`` sous ``jamais_propose`` ou sans rôle."""
    roles = _roles_de_la_lignee(categories, ref)
    if JAMAIS_PROPOSE in roles:
        return None
    return next((r for r in roles if r in ROLES_PROPOSES), None)


def _sous_arbre(categories: dict[str, dict], racine: str) -> set[str]:
    ids = {racine}
    changement = True
    while changement:
        changement = False
        for c in categories.values():
            if c.get("parent_id") in ids and c["id"] not in ids:
                ids.add(c["id"])
                changement = True
    return ids


def _prix(d: dict, mode: str) -> int:
    """Le prix d'une déclinaison (ou d'une option) au mode."""
    return int((d.get("prix_par_mode") or {}).get(mode, d["prix"]))


def _frais(produit: dict) -> int:
    """C27 : la consigne, l'emballage (PRX7), par la même brique que le chiffrage : jamais recalculés à la main."""
    return sum(f["prix"] for f in brique_prx7_ligne_de_frais(produit))


def _obligatoire_tout_payant(produit: dict, groupes: dict[str, dict]) -> bool:
    """C27 : un choix obligatoire dont toutes les options sont payantes : le prix dépend d'un choix inconnu, le produit n'est jamais une idée."""
    for ref in produit["groupes"]:
        g = groupes.get(ref)
        if g is None or g["parent_option_id"] is not None or g["min"] < 1:
            continue
        options = [o for o in g.get("options") or [] if not o.get("indisponible")]
        if options and all(int(o.get("prix") or 0) > 0 for o in options):
            return True
    return False


def _declinaisons_servies(produit: dict, ruptures: set[str]) -> list[dict]:
    """E17 : les déclinaisons vendables, ni en rupture ni ``indisponible`` à ce moment."""
    return [d for d in produit["declinaisons"] if d["vendable"] and d["code_caisse"] not in ruptures and not d.get("indisponible")]


def _candidats(carte: dict, ruptures: set[str], mode: str, dans: set[str], gagnants: set | frozenset = frozenset()) -> list[dict[str, Any]]:
    """Les produits de ces catégories qu'on peut ajouter tout de suite, dans l'ordre de C4 : la meilleure vente calculée, puis le cœur, puis l'ordre de la carte ;
    un article qui exige un choix obligatoire passe après ceux qui n'en exigent pas."""
    groupes = {g["id"]: g for g in carte["groupes"]}
    noms_des_categories = {c["id"]: c["nom"] for c in carte["categories"]}
    sortie = []
    for rang, p in enumerate(carte["produits"]):
        if p["categorie_id"] not in dans or p.get("alcool") or p.get("indisponible") or _obligatoire_tout_payant(p, groupes):
            continue
        decl = _declinaisons_servies(p, ruptures)
        if not decl:
            continue
        d = min(decl, key=lambda d: _prix(d, mode))
        choix_obligatoire = any(groupes[g]["min"] >= 1 for g in p["groupes"] if g in groupes and groupes[g]["parent_option_id"] is None)
        sortie.append(
            {
                "ref": p["id"], "nom": p["nom"], "code": d["code_caisse"], "declinaison": d["nom"], "etoile": bool(p.get("etoile")),
                "prix": _prix(d, mode) + _frais(p), "categorie_id": p["categorie_id"], "categorie": noms_des_categories.get(p["categorie_id"]),
                "phrase": p.get("phrase"), "du_moment": bool(p.get("du_moment")), "genre": accord_du_produit(p)[0], "commun": accord_du_produit(p)[1],
                "choix_obligatoire": choix_obligatoire, "rang": rang, "plusieurs_tailles": len(p["declinaisons"]) > 1,
            }
        )
    return sorted(sortie, key=lambda c: (c["choix_obligatoire"], c["ref"] not in gagnants, not c["etoile"], c["rang"]))


def _unites(lignes: list[dict]) -> list[moteur.Unite]:
    return [
        moteur.Unite(rang, l["code_caisse"], int(l["prix_unitaire"]), l.get("produit_id"), l.get("categorie_id"))
        for rang, l in enumerate(lignes, start=1) for _ in range(int(l.get("quantite", 1)))
    ]


async def _remises_actives(connexion: asyncpg.Connection, etablissement_id: int, moment: datetime) -> list[asyncpg.Record]:
    local = moment.astimezone(ZoneInfo(await fuseau_de(connexion, etablissement_id)))
    lignes = await remises_actives_a(connexion, etablissement_id, moment)
    # OFF3 (lot 14) : une remise à code n'est jamais proposée
    return [r for r in lignes if not r["code"] and r["mecanisme"] in FAMILLE_DU_MECANISME and disponible_a(json_lu(r["moment"]), local)]


def _cible(perimetre: dict, carte: dict) -> set[str]:
    """Les catégories (avec leurs sous-catégories) que désigne un périmètre ``{categories: [...]}`` ; vide quand il n'en désigne pas."""
    categories = {c["id"]: c for c in carte["categories"]}
    ids: set[str] = set()
    for ref in perimetre.get("categories") or []:
        if ref in categories:
            ids |= _sous_arbre(categories, ref)
    return ids


async def offres_a_portee(
    connexion: asyncpg.Connection, etablissement_id: int, mode: str, lignes: list[dict], moment: datetime | None = None, gagnants: set | frozenset | None = None
) -> list[dict[str, Any]]:
    """Les offres « X achetés, Y offerts d'une autre catégorie » atteintes ou presque atteintes par ce panier (``lignes`` : les lignes chiffrées).

    ``[{ref, nom, phrase, etat: "atteinte"|"presque", manque, offerts_a_prendre, proposition, choix}]`` ; ``manque`` : combien d'exemplaires achetés il reste
    à prendre (zéro quand elle est atteinte) ; ``offerts_a_prendre`` : combien d'articles offerts le panier ne contient pas encore ; ``proposition`` : l'article
    offert à proposer (``None`` si la catégorie n'a rien de servi à ce moment). Une offre déjà appliquée en entier n'y figure pas."""
    if not lignes:
        return []
    moment = moment or await maintenant(connexion)
    combien = (await reglages_du_module(connexion, etablissement_id))["nombre_de_propositions"]  # RE-9 : réglage du restaurant (la ligne de l'appel, aucune requête de plus)
    carte = await carte_du_restaurant(connexion, etablissement_id, moment)
    ruptures = {r["code_caisse"] for r in await ruptures_du_restaurant(connexion, etablissement_id, moment)}
    if gagnants is None:  # L4-7 (C4) : la meilleure vente d'abord aussi pour une offre, lue une fois par appel (``ventes_de_l_appel``)
        gagnants = gagnants_par_categorie(carte, await ventes_de_l_appel(connexion, etablissement_id))
    unites = _unites(lignes)
    sortie = []
    for r in await _remises_actives(connexion, etablissement_id, moment):
        if r["mecanisme"] != "x_achetes_y_offert":
            continue
        declencheur, effet, perimetre = json_lu(r["declencheur"]) or {}, json_lu(r["effet"]) or {}, json_lu(r["perimetre"]) or {}
        x, y = declencheur.get("achetes"), effet.get("offerts")
        offert = effet.get("perimetre_offert") or {}
        if not (isinstance(x, int) and isinstance(y, int) and x > 0 and y > 0) or not offert:
            continue
        if perimetre.get("modes") and mode not in perimetre["modes"]:
            continue
        achetees = [u for u in unites if moteur.dans_le_perimetre(u, perimetre)]
        presentes = [u for u in unites if moteur.dans_le_perimetre(u, offert)]
        lots = len(achetees) // x
        plafond = ((json_lu(r["limite"]) or {}).get("max_par_achat")) or lots
        a_prendre = max(0, min(lots, plafond) * y - len(presentes))
        if lots >= 1 and a_prendre > 0:
            etat, manque = "atteinte", 0
        elif lots == 0 and len(achetees) == x - 1 and achetees:
            etat, manque = "presque", 1
        else:
            continue
        dans = _cible(offert, carte)
        propositions = _candidats(carte, ruptures, mode, dans, gagnants) if dans else []
        achats = _cible(perimetre, carte) if etat == "presque" else set()
        sortie.append(
            {
                "ref": r["ref"] or str(r["id"]), "nom": r["nom"], "phrase": r["phrase"], "etat": etat, "manque": manque,
                "offerts_a_prendre": a_prendre if etat == "atteinte" else y,
                "proposition": propositions[0] if propositions else None, "choix": [p["nom"] for p in propositions[:combien]],
                "propositions": propositions,  # Q-N24 : la porte écarte ceux que le client a refusés (``exclues``) et prend le suivant
                # Q-N14 (R-G 3 de L4-7) : presque atteinte, ce qui la débloque (les articles achetés qui manquent), dans l'ordre de C4
                "pour_l_atteindre": _candidats(carte, ruptures, mode, achats, gagnants)[:combien] if achats else [],
            }
        )
    return sortie


# --------------------------------------------------------------------------- les trous de vente (L4-7)


async def ventes_de_l_appel(connexion: asyncpg.Connection, etablissement_id: int) -> dict[str, int]:
    """Les quantités vendues (``restauration_ventes.meilleures_ventes``, la seule source, C4), lues UNE fois par appel, au moment du chargement : la fenêtre de
    N semaines ne bouge pas pendant un appel (faible de L4-2 : un appelant au moment changeant relirait la base à chaque tour)."""

    async def lire() -> dict[str, int]:
        return await meilleures_ventes(connexion, etablissement_id, await maintenant(connexion))

    return await stable(connexion, ("ventes_de_la_vente_en_plus", etablissement_id), lire)


class _Panier:
    """Ce que les trous lisent d'un panier chiffré : la carte du moment, ses index, les ruptures, le mode, les gagnants, le nombre d'idées réglé."""

    def __init__(self, carte: dict, ruptures: set[str], mode: str, lignes: list[dict], gagnants: set, combien: int, exclues: set | frozenset = frozenset(),
                 faits: dict | None = None, seuil: int = 0):
        self.carte, self.ruptures, self.mode, self.lignes, self.gagnants, self.combien = carte, ruptures, mode, lignes, gagnants, combien
        self.faits, self.seuil = faits or {}, seuil  # L4-8 : les faits du chiffrage (minimum, manque de gratuité) et le réglage « il manque peu » (C1)
        self.exclues = set(exclues)
        self.categories = {c["id"]: c for c in carte["categories"]}
        self.groupes = {g["id"]: g for g in carte["groupes"]}
        self.decl = {d["code_caisse"]: (p, d) for p in carte["produits"] for d in p["declinaisons"]}
        self.familles, self.principal = self._familles_presentes()

    def _categories_des_lignes(self) -> list[str | None]:
        """La catégorie de chaque ligne et de chaque choix d'une formule (point de contrôle du lot 7, f307 : la boisson du menu compte comme sa famille)."""
        sortie = [l.get("categorie_id") for l in self.lignes]
        for l in self.lignes:
            for c in l.get("choix") or []:
                if isinstance(c, dict) and c.get("option_code") in self.decl:
                    sortie.append(self.decl[c["option_code"]][0]["categorie_id"])
        return sortie

    def _familles_presentes(self) -> tuple[set, bool]:
        categories = self._categories_des_lignes()
        principal = any(PRINCIPAL in _roles_de_la_lignee(self.categories, c) for c in categories)
        return {_famille(self.categories, c) for c in categories}, principal

    def candidats(self, role: str) -> list[dict[str, Any]]:
        dans = {c["id"] for c in self.carte["categories"] if _famille(self.categories, c["id"]) == role}
        return [c for c in _candidats(self.carte, self.ruptures, self.mode, dans, self.gagnants) if c["ref"] not in self.exclues]


def _idee(c: dict[str, Any]) -> dict[str, Any]:
    """Une idée : ce que le moteur garde (ref, code, prix) et ce que le modèle voit (nom, phrase, du moment : C5)."""
    return {"ref": c["ref"], "nom": c["nom"], "code": c.get("code"), "prix": c.get("prix"), "phrase": c.get("phrase"), "du_moment": bool(c.get("du_moment"))}


def _trou(famille: str, geste: str, quand: str, idees: list[dict], cibles: list[int] | None = None) -> dict[str, Any] | None:
    """Un trou, ou ``None`` sans idée (jamais un trou vide, piège 8)."""
    if not idees:
        return None
    cibles = list(cibles or [])
    return {"famille": famille, "geste": geste, "quand": quand, "idees": idees, "cibles": cibles, "sur_l_une_des": len(cibles) > 1}


def _trou_de_role(pan: _Panier, role: str, combien: int, quand: str = ARTICLE) -> dict[str, Any] | None:
    """Boisson, accompagnement, dessert de la fin : le rôle absent du panier, ``combien`` idées dans l'ordre de C4."""
    if role in pan.familles:
        return None
    famille = COMPLETER if quand == ARTICLE else PROPOSER
    return _trou(famille, role if quand == ARTICLE else "fin", quand, [_idee(c) for c in pan.candidats(role)[:combien]])


def _trou_boisson(pan: _Panier) -> dict[str, Any] | None:
    """C13 : jusqu'au nombre d'idées réglé (Q4-4), question ouverte."""
    return _trou_de_role(pan, "boisson", pan.combien)


def _trou_accompagnement(pan: _Panier) -> dict[str, Any] | None:
    """C14 : seulement si un plat de rôle ``principal`` est au panier sans accompagnement ; une idée."""
    return _trou_de_role(pan, "accompagnement", 1) if pan.principal else None


def _trou_fin(pan: _Panier) -> dict[str, Any] | None:
    """C16, C3 : deux idées de dessert si aucune ligne dessert ; dessert déjà là, ou carte sans dessert : silence."""
    return _trou_de_role(pan, "dessert", IDEES_DE_LA_FIN, FIN)


def _roles_absents(pan: _Panier, roles: tuple[str, ...]) -> list[str]:
    return [r for r in roles if r not in pan.familles]


def _idees_des_roles(pan: _Panier, roles: list[str]) -> list[dict[str, Any]]:
    """Au plus ``IDEES_DE_LA_FIN`` idées : la première de chaque rôle absent, dans l'ordre des rôles ; un seul rôle absent : ses deux premières."""
    par_role = [liste for liste in ([_idee(c) for c in pan.candidats(r)] for r in roles) if liste]  # Q-N17 (1) : un rôle sans article à la carte (pas de boisson) ne compte pas
    if len(par_role) == 1:
        return par_role[0][:IDEES_DE_LA_FIN]
    return [liste[0] for liste in par_role][:IDEES_DE_LA_FIN]


def _trou_minimum(pan: _Panier) -> dict[str, Any] | None:
    """C20 (L4-8) : sous le minimum de la zone (faits du chiffrage : ``minimum`` et ``sous_total``), deux idées au plus pour le combler, une boisson puis un dessert
    absents du panier. Famille *proposer*, geste ``minimum`` ; la suite du minimum reste celle de la porte."""
    minimum, sous_total = pan.faits.get("minimum"), pan.faits.get("sous_total")
    if not isinstance(minimum, int) or not isinstance(sous_total, int) or sous_total >= minimum:
        return None
    return _trou(PROPOSER, "minimum", FIN, _idees_des_roles(pan, _roles_absents(pan, ("boisson", "dessert"))))


def _trou_gratuite(pan: _Panier) -> dict[str, Any] | None:
    """C1, C18 (L4-8) : il manque peu pour la livraison offerte (``0 < manque <= le réglage``) : deux idées de dessert (de boisson si le dessert est déjà là) et le
    manque en lettres, fait que le modèle dit. Le manque vient du chiffrage (la brique), jamais recalculé ici."""
    manque = pan.faits.get("manque_livraison_offerte")
    if not isinstance(manque, int) or not 0 < manque <= pan.seuil:
        return None
    roles = _roles_absents(pan, ("dessert",)) or _roles_absents(pan, ("boisson",))
    trou = _trou(PROPOSER, "livraison_offerte", FIN, _idees_des_roles(pan, roles))
    return {**trou, "faits": {"manque_pour_la_livraison_offerte_dit": montant_en_lettres(manque)}} if trou else None


def _la_ligne_tient_a_la_taille(pan: _Panier, produit: dict, haute: dict, ligne: dict) -> bool:
    """Coordinateur 05/12 : les suppléments et les retraits de la ligne existent à la taille du dessus (options vendables, quotas de cette taille, ingrédients
    retirables) ; sinon la taille ne se propose pas (un « oui » qui ne change rien n'existe pas)."""
    groupes = appliquer_les_quotas([pan.groupes[g] for g in produit["groupes"] if g in pan.groupes and pan.groupes[g]["parent_option_id"] is None], haute)
    pris: dict[str, int] = {}
    for c in ligne.get("choix") or []:
        if not isinstance(c, dict) or c.get("groupe") == LISTE_DES_FRAIS:
            continue
        code = c.get("option_code")
        g = next((g for g in groupes if any(code in (o.get("code_caisse"), o.get("code")) and o.get("vendable", True) and not o.get("indisponible") for o in g["options"])), None)
        if g is None:
            return False
        pris[g["id"]] = pris.get(g["id"], 0) + int(c.get("quantite") or 1)
        if pris[g["id"]] > int(g["max"]) or int(c.get("quantite") or 1) > int(g.get("max_par_option") or g["max"]):
            return False
    retirables = {x["nom"] for x in produit.get("ingredients") or [] if x.get("retirable")} | set(options_retirables(groupes))
    return all(r in retirables for r in ligne.get("retires") or [])


def _taille_au_dessus(pan: _Panier, ligne: dict) -> dict[str, Any] | None:
    """La déclinaison de même type (taille, contenance) au rang suivant de la ligne, vendable, servie et plus chère ; ``None`` sinon."""
    trouve = pan.decl.get(ligne.get("code_caisse"))
    if trouve is None:
        return None
    produit, d = trouve
    if d.get("type") not in TYPES_DE_TAILLE:
        return None
    rangs = produit["declinaisons"]
    suivantes = [x for x in rangs[rangs.index(d) + 1:rangs.index(d) + 2] if x.get("type") == d["type"] and x in _declinaisons_servies(produit, pan.ruptures)]
    if not suivantes or _prix(suivantes[0], pan.mode) <= _prix(d, pan.mode):
        return None
    haute = suivantes[0]
    if not _la_ligne_tient_a_la_taille(pan, produit, haute, ligne):
        return None
    # Q-N17 (2) : l'idée porte l'ÉCART de prix (la taille du dessus moins la taille de la ligne), jamais le prix entier ; ``article`` et ``variante`` : de quoi
    # REMPLACER la ligne (la taille acceptée prend la place de la ligne, jamais un article de plus)
    return {"ref": produit["id"], "nom": f"{produit['nom']} {haute['nom']}", "code": haute["code_caisse"], "prix": _prix(haute, pan.mode) - _prix(d, pan.mode),
            "phrase": None, "du_moment": False, "article": produit["nom"], "variante": haute["nom"], "quantite": int(ligne.get("quantite") or 1)}


def _trou_taille(pan: _Panier) -> dict[str, Any] | None:
    """C17 (L4-8) : à plusieurs (la somme des quantités des lignes de rôle ``principal`` atteint ``A_PLUSIEURS``), la première ligne qui a une taille au-dessus :
    une idée, la ligne en cible. À deux, ou à la plus grande taille : silence."""
    principales = [(rang, l) for rang, l in enumerate(pan.lignes, start=1) if l.get("code_caisse") in pan.decl
                   and PRINCIPAL in _roles_de_la_lignee(pan.categories, pan.decl[l["code_caisse"]][0]["categorie_id"])]
    if sum(int(l.get("quantite") or 1) for _, l in principales) < A_PLUSIEURS:
        return None
    for rang, l in principales:
        idee = _taille_au_dessus(pan, l)
        if idee is not None:
            trou = _trou(PROPOSER, "taille", FIN, [idee], [rang])
            return {**trou, "faits": {"ecart_de_prix_dit": montant_en_lettres(idee["prix"]), "quantite": idee["quantite"]}}  # Q-N17 : le modèle dit l'écart, jamais le prix entier ; Q-N19 : par article, la quantité est dans le fait
    return None


def _ligne_sans_changement(l: dict) -> bool:
    """C28 : ni retrait, ni choix payant (les frais PRX7 ne sont pas un choix) ; une seule unité (la formule remplace la ligne entière)."""
    payants = [c for c in l.get("choix") or [] if isinstance(c, dict) and c.get("groupe") != LISTE_DES_FRAIS and int(c.get("prix") or 0) > 0]
    return not l.get("formule_id") and not l.get("retires") and not payants and int(l.get("quantite") or 1) == 1


def _moins_cher_de_la_ligne(pan: _Panier, ligne_f: dict) -> int | None:
    """Le prix à la carte le moins cher de ce qu'une ligne de formule accepte (C12), frais compris (C27) ; ``None`` : rien de servi."""
    prix = [_prix(d, pan.mode) + _frais(p) for p in pan.carte["produits"] if not p.get("indisponible")
            for d in _declinaisons_servies(p, pan.ruptures) if FO.accepte(ligne_f, p, d, _prix(d, pan.mode))[0]]
    return min(prix) * ligne_f["quantite"] if prix else None


def _formule_servie(f: dict, pan: _Panier) -> bool:
    """Une formule vendable, servie à ce moment et à ce mode, sans taille ni nombre de personnes (son prix est alors connu d'avance)."""
    return (f["vendable"] and not f.get("indisponible") and (f.get("modes") is None or pan.mode in f["modes"]) and f["code_caisse"] not in pan.ruptures
            and FO.declinaisons_de_la_formule(f)[0]["type"] is None)


def _cout_a_la_carte(pan: _Panier, lignes_f: list[dict], l: dict, produit: dict, d: dict) -> int | None:
    """C12 : le prix de la ligne plus le moins cher de chaque AUTRE ligne obligatoire de la formule, si la ligne entre dans l'une d'elles ; ``None`` sinon."""
    obligatoires = [x for x in lignes_f if x["obligatoire"] and not x["a_volonte"]]
    for i, x in enumerate(obligatoires):
        if not FO.accepte(x, produit, d, _prix(d, pan.mode))[0]:
            continue
        autres = [_moins_cher_de_la_ligne(pan, y) for j, y in enumerate(obligatoires) if j != i]
        return None if None in autres else int(l["prix_unitaire"]) + sum(autres)
    return None


def _trou_formule(pan: _Panier) -> dict[str, Any] | None:
    """C12, C28 : la première ligne (un plat, sans retrait ni choix payant) qu'une formule servie accepte sur une de ses lignes obligatoires, quand la formule est
    STRICTEMENT moins chère que la ligne plus le moins cher de chaque autre ligne obligatoire ; une idée, la ligne en cible."""
    for rang, l in enumerate(pan.lignes, start=1):
        if not _ligne_sans_changement(l) or l.get("code_caisse") not in pan.decl:
            continue
        produit, d = pan.decl[l["code_caisse"]]
        if _famille(pan.categories, produit["categorie_id"]) in ROLES_PROPOSES:
            continue  # Q-N14 (R-G 2 de L4-7, C12 précisé) : la formule ne vise qu'un plat, jamais une boisson, un dessert ou un accompagnement
        for f in pan.carte["formules"]:
            cout = _cout_a_la_carte(pan, [FO.ligne_normale(x) for x in f["lignes"]], l, produit, d) if _formule_servie(f, pan) else None
            if cout is not None and int(f["prix"]) < cout:
                idee = {"ref": f["id"], "nom": f["nom"], "code": f["code_caisse"], "prix": int(f["prix"]), "phrase": None, "du_moment": False,
                        "composition": l.get("nom") or produit["nom"]}
                return _trou(COMPLETER, "formule", ARTICLE, [idee], [rang])
    return None


def _options_de_supplement(pan: _Panier, g: dict, d: dict) -> list[dict[str, Any]]:
    """Les options d'un groupe de suppléments qu'on peut ajouter : vendables, servies à ce moment et à ce mode, pas en rupture ; leur prix à la déclinaison."""
    sortie = []
    for o in g.get("options") or []:
        if not o.get("vendable", True) or o.get("indisponible") or o.get("code_caisse") in pan.ruptures or (o.get("modes") is not None and pan.mode not in o["modes"]):
            continue
        prix = (o.get("prix_par_declinaison") or {}).get(d["nom"], _prix(o, pan.mode))
        sortie.append({"ref": o["id"], "nom": o["nom"], "code": o.get("code_caisse"), "prix": int(prix), "phrase": None, "du_moment": False})
    return sortie


def _groupe_de_supplement_libre(pan: _Panier, l: dict) -> tuple[dict, dict] | None:
    """Le premier groupe de suppléments facultatif (``min`` 0) du produit de la ligne où rien n'est encore choisi (C15) ; avec la déclinaison de la ligne."""
    if l.get("formule_id") or l.get("code_caisse") not in pan.decl:
        return None
    produit, d = pan.decl[l["code_caisse"]]
    choisis = {c.get("option_code") for c in l.get("choix") or [] if isinstance(c, dict)}
    for ref in produit["groupes"]:
        g = pan.groupes.get(ref)
        if g is None or g.get("role") != "supplement" or g["min"] != 0 or g["parent_option_id"] is not None:
            continue
        if not choisis & {o.get("code_caisse") for o in g.get("options") or []}:
            return g, d
    return None


def _trou_supplement(pan: _Panier) -> dict[str, Any] | None:
    """C15 (décision 5) : les options du premier groupe de suppléments libre, au nombre d'idées réglé (Q4-4) ; les cibles : chaque ligne qui a ce même groupe
    libre (« sur l'une des pizzas ? » quand il y en a plusieurs)."""
    trouve = None
    cibles: list[int] = []
    for rang, l in enumerate(pan.lignes, start=1):
        libre = _groupe_de_supplement_libre(pan, l)
        if libre is None or (trouve is not None and libre[0]["id"] != trouve[0]["id"]):
            continue
        trouve = trouve or libre
        cibles.append(rang)
    if trouve is None:
        return None
    return _trou(COMPLETER, "supplement", ARTICLE, _options_de_supplement(pan, *trouve)[:pan.combien], cibles)


async def _trou_offre(connexion: asyncpg.Connection, etablissement_id: int, pan: _Panier, moment: datetime, quand: str) -> dict[str, Any] | None:
    """C11 : l'offre atteinte (son article offert pas encore au panier), sinon presque atteinte (ce qui la débloque), famille *proposer* : posée dès qu'elle est à portée, elle remplace la question de fin.
    Jugée au moment de la commande (C29 : l'heure voulue si elle est planifiée)."""
    offres = await offres_a_portee(connexion, etablissement_id, pan.mode, pan.lignes, moment, pan.gagnants)
    for offre in offres:
        permises = [c for c in offre.get("propositions") or [] if c["ref"] not in pan.exclues]  # Q-N24 : un article refusé n'est plus proposé offert non plus
        if offre["etat"] == "atteinte" and permises:
            idee = {**_idee(permises[0]), "offerte": True, "prix": None}
            trou = _trou(PROPOSER, "offre", quand, [idee])
            return {**trou, "offre": {"ref": offre["ref"], "nom": offre["nom"], "phrase": offre["phrase"]}, "choix": offre["choix"]}
    for offre in offres:
        # Q-N14 (R-G 3 de L4-7, C11 précisé) : presque atteinte : les idées sont les articles qui la débloquent (payants) ; sans idée nommée, la question reste
        idees = [_idee(c) for c in offre.get("pour_l_atteindre") or [] if c["ref"] not in pan.exclues]
        trou = _trou(PROPOSER, "offre", quand, idees) if offre["etat"] == "presque" else None
        if trou is not None:
            return {**trou, "offre": {"ref": offre["ref"], "nom": offre["nom"], "phrase": offre["phrase"]}}
    return None


# Les trous qui se lisent sur le panier (et, pour ceux de la fin, sur les faits du chiffrage), par geste
_TROUS: dict[str, Callable[[_Panier], dict[str, Any] | None]] = {
    "formule": _trou_formule, "boisson": _trou_boisson, "accompagnement": _trou_accompagnement, "supplement": _trou_supplement, "fin": _trou_fin,
    "minimum": _trou_minimum, "livraison_offerte": _trou_gratuite, "taille": _trou_taille,
}


async def trous_de_vente(
    connexion: asyncpg.Connection, etablissement_id: int, mode: str, lignes: list[dict], moment: datetime | None = None, *, quand: str,
    allergie_connue: bool = False, avec_offre: bool = True, exclues: set | frozenset = frozenset(), faits_du_chiffre: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """La liste ordonnée des trous de ce panier chiffré (``lignes``) au moment ``quand`` (``article`` ou ``fin``). ``moment`` : celui de la commande (C29) ;
    ``allergie_connue`` : aucune (C9, par prudence, la porte le sait déjà) ; ``exclues`` : des références jamais idées (un plat refusé au conseil, C26) ; ``faits_du_chiffre`` (L4-8) : les faits du chiffrage de ce panier, d'où viennent le minimum et le manque de gratuité ; ``avec_offre`` faux : pas d'offre (règle des mentions, T-08). Une lecture de la
    carte par appel (son cache), les ventes une fois par appel (C4)."""
    if allergie_connue or not lignes:
        return []
    moment = moment or await maintenant(connexion)
    carte = await carte_du_restaurant(connexion, etablissement_id, moment)
    ruptures = {r["code_caisse"] for r in await ruptures_du_restaurant(connexion, etablissement_id, moment)}
    gagnants = gagnants_par_categorie(carte, await ventes_de_l_appel(connexion, etablissement_id))
    reglages = await reglages_du_module(connexion, etablissement_id)  # Q4-4 : boisson et supplément lisent le réglage ; C1 : le seuil « il manque peu »
    pan = _Panier(carte, ruptures, mode, lignes, gagnants, reglages["nombre_de_propositions"], exclues, faits_du_chiffre, int(reglages["vente_seuil_gratuite_centimes"]))
    sortie = []
    for geste in ORDRE_COMPLETER if quand == ARTICLE else ORDRE_FIN:
        if geste == "offre":
            trou = await _trou_offre(connexion, etablissement_id, pan, moment, quand) if avec_offre else None
        else:
            lire = _TROUS.get(geste)
            trou = lire(pan) if lire is not None else None
        if trou is not None:
            sortie.append(trou)
    return sortie
