"""[.mark] Module Restauration, lot 3 : les traducteurs HubRise <-> format commun (fonctions PURES, aucun appel réseau).

Écrits d'après les réponses enregistrées le 15/11 (``hubrise-reponses/``, numéro cité) et le format commun du contrat
(carte ``mark-carte-commune/1``, commande du contrat § 2). Ce que HubRise ne représente pas (allergènes, TVA par mode,
ingrédients, étoile, rang, imbrication des choix, disponibilités) voyage dans une étiquette ``mark:`` portée par chaque objet,
pour que la carte fasse l'aller et retour SANS PERTE ; ce que la caisse change à la main (nom, prix, description, rattachements)
prime sur l'étiquette : la caisse est maître de ce qu'elle porte.

Un produit ou une option SANS code de caisse n'est jamais écrit (il est rendu dans ``signales``) : il ne serait pas vendable.
Les imbriqués sont aplatis à l'envoi d'une commande par ``adaptation.adapter_commande`` (HubRise n'a pas d'imbrication) ; ici
la carte garde le lien dans l'étiquette.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_DOWN, Decimal, InvalidOperation
from typing import Any

from api.services.actions_communes.moyens_de_paiement import LIBELLES_DE_LA_CAISSE
from api.services.restauration.carte_et_allergenes.allergenes_suggeres import (
    allergene_vers_hubrise,
    allergenes_de_hubrise,
)

PREFIXE_ETIQUETTE = "mark:"
FORMAT_CARTE = "mark-carte-commune/1"
MONNAIE = "EUR"

SERVICE_VERS_HUBRISE = {"emporter": "collection", "livraison": "delivery", "sur_place": "eat_in"}
SERVICE_DE_HUBRISE = {v: k for k, v in SERVICE_VERS_HUBRISE.items()}
# Statuts HubRise (réponses 21, 22 et documentation) -> étapes de la liste fermée de la fiche. Ce qui n'est pas connu devient
# ``inconnu`` (valeur permise du contrat § 3), jamais un vide silencieux.
ETAPE_DE_STATUT = {
    "received": "recue", "accepted": "acceptee", "in_preparation": "en_preparation",
    "awaiting_shipment": "prete", "awaiting_collection": "prete", "in_delivery": "prete",
    "completed": "terminee", "rejected": "refusee", "cancelled": "annulee",
}
# Lot 10B-a : le statut brut de HubRise (documentation « Order Status » et essais 313b, 313d, 315b) rangé en l'un des quatre mots communs de « relire une commande ».
# ``new`` = chez HubRise, pas encore reçue par la caisse ; ce qui n'est pas connu n'a PAS de mot (lecture impossible, jamais deviné). Table propre à la relecture : ``ETAPE_DE_STATUT`` sert l'envoi et ne bouge pas.
OU_EN_EST_DE_STATUT = {
    "new": "en_caisse", "received": "en_caisse", "accepted": "en_caisse", "in_preparation": "en_caisse",
    "awaiting_shipment": "prete", "awaiting_collection": "prete", "in_delivery": "prete",
    "completed": "finie", "cancelled": "finie", "rejected": "finie", "delivery_failed": "finie",
}
# Lot 11 : ``prix_fixe`` (la ligne a un prix fixe) part en ``fixed_price`` (documentation HubRise catalog-management, lue le 19/11), jamais en ``unchanged``.
EFFET_VERS_HUBRISE = {"inchange": "unchanged", "pourcentage": "percentage_off", "remise": "price_off", "prix_fixe": "fixed_price"}
EFFET_DE_HUBRISE = {v: k for k, v in EFFET_VERS_HUBRISE.items()}
LISTE_DES_RETRAITS = "Retraits"
LIBELLE_MOYEN = LIBELLES_DE_LA_CAISSE

_MONTANT = re.compile(r"^(-?\d+(?:\.\d{1,2})?) ([A-Z]{3})$")


class TraductionImpossible(ValueError):
    """Une valeur que le format commun ne peut pas porter (montant mal écrit, quantité décimale…)."""


def euros(centimes: int) -> str:
    """``1250`` -> ``"12.50 EUR"`` (la seule écriture que HubRise accepte : 16)."""
    if isinstance(centimes, bool) or not isinstance(centimes, int):
        raise TraductionImpossible(f"Un montant s'écrit en centimes entiers : {centimes!r}")
    signe = "-" if centimes < 0 else ""
    centimes = abs(centimes)
    return f"{signe}{centimes // 100}.{centimes % 100:02d} {MONNAIE}"


def centimes(montant: str | None) -> int:
    """``"12.50 EUR"`` -> ``1250``. Une autre monnaie ou une écriture à virgule est refusée."""
    trouve = _MONTANT.match(montant or "")
    if not trouve or trouve.group(2) != MONNAIE:
        raise TraductionImpossible(f"Montant mal écrit : {montant!r}")
    return int((Decimal(trouve.group(1)) * 100).to_integral_value())


def _quantite(valeur: Any) -> Decimal:
    """Une quantité lue chez HubRise : un décimal écrit en chaîne (``"0.25"``, ``"1.0"``, jusqu'à six décimales : 01b, 03, 206c). Jamais négative."""
    try:
        d = Decimal(str(valeur))
    except InvalidOperation:
        raise TraductionImpossible(f"Quantité illisible : {valeur!r}") from None
    if not d.is_finite() or d < 0:
        raise TraductionImpossible(f"Quantité illisible : {valeur!r}")
    return d


def _entier(quantite: Decimal) -> int:
    """Une quantité qui doit rester entière (celle d'une option) : un décimal n'y est jamais deviné."""
    if quantite != quantite.to_integral_value():
        raise TraductionImpossible(f"Quantité non entière : {quantite}")
    return int(quantite)


def _tronque_au_centime(centimes_decimaux: Decimal) -> int:
    """Des centimes entiers, TRONQUÉS : c'est ainsi que HubRise arrondit un prix multiplié par une quantité (412,5 centimes deviennent 412 ; 399,9996 deviennent 399 : 01, 02)."""
    return int(centimes_decimaux.to_integral_value(rounding=ROUND_DOWN))


# --------------------------------------------------------------------------- étiquettes ``mark:``


def _etiquette(objet: dict) -> str:
    return PREFIXE_ETIQUETTE + json.dumps(objet, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _lire_etiquette(tags: list | None) -> dict:
    for t in tags or []:
        if isinstance(t, str) and t.startswith(PREFIXE_ETIQUETTE):
            try:
                valeur = json.loads(t[len(PREFIXE_ETIQUETTE):])
            except ValueError:
                return {}
            return valeur if isinstance(valeur, dict) else {}
    return {}


# --------------------------------------------------------------------------- conditions de vente (lot 12) : ce que HubRise exprime, ce qui voyage en étiquette
# Documentation HubRise catalog-management, lue le 19/11 : ``restrictions`` d'un sku ou d'une option (``dow`` « 1---5-- », ``start_time``, ``end_time``, ``start_date``,
# ``end_date``, ``max_per_order``), ``price_overrides`` (règles à ``price`` et ``service_types``), ``nutrition.alcohol_percentage`` d'un produit. Une plage que HubRise ne sait pas
# dire (deux plages d'heures dans un jour, la clé ``hors_feries``) reste dans l'étiquette.


def disponibilite_vers_restrictions(dispo: dict | None) -> dict:
    """``{"jours": [1..5], "heures": [["11:30", "14:30"]], "dates": {"du", "au"}}`` en restrictions HubRise ; vide quand la plage n'est pas exprimable (étiquette)."""
    if not dispo:
        return {}
    heures = dispo.get("heures") or []
    if len(heures) > 1:
        return {}
    restrictions: dict[str, Any] = {}
    if dispo.get("jours"):
        restrictions["dow"] = "".join(str(j) if j in dispo["jours"] else "-" for j in range(1, 8))
    if heures:
        restrictions["start_time"], restrictions["end_time"] = heures[0]
    dates = dispo.get("dates") or {}
    if dates.get("du"):
        restrictions["start_date"] = dates["du"]
    if dates.get("au"):
        restrictions["end_date"] = dates["au"]
    return restrictions


def restrictions_vers_disponibilite(restrictions: dict | None) -> dict | None:
    """Le contraire : les restrictions HubRise d'un sku ou d'une option en plage du format commun, ``None`` quand elles n'en disent aucune."""
    r = restrictions or {}
    dispo: dict[str, Any] = {}
    if r.get("dow"):
        dispo["jours"] = [i + 1 for i, c in enumerate(r["dow"]) if c != "-"]
    if r.get("start_time") or r.get("end_time"):
        dispo["heures"] = [[r.get("start_time") or "00:00", r.get("end_time") or "24:00"]]
    dates = {k: r[cle] for k, cle in (("du", "start_date"), ("au", "end_date")) if r.get(cle)}
    if dates:
        dispo["dates"] = dates
    return dispo or None


def prix_par_mode_vers_overrides(par_mode: dict | None) -> list[dict]:
    """Le prix par mode en règles ``price_overrides`` (une règle par mode, ``service_types``)."""
    return [{"service_types": [SERVICE_VERS_HUBRISE[m]], "price": euros(int(v))} for m, v in (par_mode or {}).items() if m in SERVICE_VERS_HUBRISE]


def overrides_vers_prix_par_mode(regles: list | None) -> dict | None:
    """Les règles ``price_overrides`` qui ne portent qu'un type de service en prix par mode ; les autres (jours, heures, variantes) ne sont pas un prix par mode."""
    sortie: dict[str, int] = {}
    for r in regles or []:
        types = [SERVICE_DE_HUBRISE[t] for t in r.get("service_types") or [] if t in SERVICE_DE_HUBRISE]
        autres = [k for k in r if k not in ("price", "service_types")]
        if len(types) == 1 and not autres:
            sortie[types[0]] = centimes(r["price"])  # « la dernière règle qui correspond s'applique » (documentation)
    return sortie or None


# --------------------------------------------------------------------------- correspondance des codes


@dataclass
class Correspondance:
    """La table de correspondance des codes de la prise : notre ``code_caisse`` <-> l'identifiant propre à HubRise.
    Un code de caisse est le ``ref`` HubRise d'un sku ou d'une option ; la table dit aussi lequel des deux."""

    genre_de_code: dict[str, str] = field(default_factory=dict)  # code -> "declinaison" | "option"
    id_de_code: dict[str, str] = field(default_factory=dict)  # code -> identifiant HubRise (carte relue)
    code_de_id: dict[str, str] = field(default_factory=dict)

    def genre(self, code: str) -> str:
        if code not in self.genre_de_code:
            raise KeyError(f"Code de caisse inconnu de la carte de la prise : {code!r}")
        return self.genre_de_code[code]


def correspondance_de_la_carte(catalogue: dict) -> Correspondance:
    """Depuis la carte lue (réponse 04)."""
    t = Correspondance()
    donnees = catalogue.get("data", catalogue)
    for p in donnees.get("products", []):
        for s in p.get("skus", []):
            t.genre_de_code[s["ref"]] = "declinaison"
            if s.get("id"):
                t.id_de_code[s["ref"]], t.code_de_id[s["id"]] = s["id"], s["ref"]
    for liste in donnees.get("option_lists", []):
        for o in liste.get("options", []):
            t.genre_de_code[o["ref"]] = "option"
            if o.get("id"):
                t.id_de_code[o["ref"]], t.code_de_id[o["id"]] = o["id"], o["ref"]
    return t


# --------------------------------------------------------------------------- carte : commun -> HubRise (écriture par refs)


@dataclass
class CarteEcrite:
    donnees: dict
    signales: list[str]  # ce qui n'a pas de code de caisse : jamais envoyé


def _codes_de_la_categorie(carte: dict, categorie: str) -> list[str]:
    enfants = {categorie} | {c["id"] for c in carte.get("categories", []) if c.get("parent_id") == categorie}
    return [d["code_caisse"] for p in carte.get("produits", []) if p.get("categorie_id") in enfants for d in p.get("declinaisons", []) if d.get("code_caisse")]


def carte_vers_hubrise(carte: dict) -> CarteEcrite:
    """La carte du format commun, au format d'ÉCRITURE de HubRise (``PUT /catalogs/:id``, réponse 03 : tout par ``ref``)."""
    if carte.get("format") != FORMAT_CARTE:
        raise TraductionImpossible(f"Format attendu : {FORMAT_CARTE}")
    signales: list[str] = []
    # Documentation HubRise (catalogs, lue le 15/11) : à l'écriture le parent se dit ``parent_ref`` (le ``ref`` du parent) ; à la lecture, ``parent_id``.
    categories = [
        {"ref": c["id"], "name": c["nom"], **({"parent_ref": c["parent_id"]} if c.get("parent_id") else {}),
         "tags": [_etiquette({k: c.get(k) for k in ("parent_id", "ordre", "portee", "disponibilite")})]}
        for c in carte.get("categories", [])
    ]
    produits = []
    for p in carte.get("produits", []):
        skus = []
        for d in p.get("declinaisons", []):
            if not d.get("code_caisse"):
                signales.append(d["id"])
                continue
            restrictions = disponibilite_vers_restrictions(d.get("disponibilite")) | ({"max_per_order": p["max_par_commande"]} if p.get("max_par_commande") else {})
            overrides = prix_par_mode_vers_overrides(d.get("prix_par_mode"))
            skus.append(
                {"ref": d["code_caisse"], "name": d["nom"], "price": euros(d["prix"]), "option_list_refs": list(p.get("groupes") or []),
                 **({"restrictions": restrictions} if restrictions else {}), **({"price_overrides": overrides} if overrides else {}),
                 "tags": [_etiquette({k: v for k, v in d.items() if k not in ("nom", "prix", "code_caisse")} | {"id": d["id"]})]}
            )
        if not skus:
            continue
        reste = {k: v for k, v in p.items() if k not in ("nom", "description", "declinaisons", "categorie_id")}
        produit = {"ref": p["id"], "category_ref": p.get("categorie_id"), "name": p["nom"], "skus": skus, "tags": [_etiquette(reste)]}
        # Lot 16 (D22) : la composition part à la caisse dans ``nutrition`` (allergens, ingredients, per_100_values, alcohol_percentage) ; ``null`` (inconnu) n'est jamais écrit, ``[]`` oui
        nutrition: dict[str, Any] = {}
        if p.get("allergenes") is not None:
            nutrition["allergens"] = allergene_vers_hubrise(p["allergenes"])
        if p.get("ingredients"):
            nutrition["ingredients"] = [str(i.get("nom") if isinstance(i, dict) else i) for i in p["ingredients"]]
        if (p.get("nutrition") or {}).get("per_100_values"):
            nutrition["per_100_values"] = p["nutrition"]["per_100_values"]
        if p.get("alcool") and p.get("degre"):
            nutrition["alcohol_percentage"] = str(p["degre"])
        if nutrition:
            produit["nutrition"] = nutrition
        if p.get("description"):
            produit["description"] = p["description"]
        produits.append(produit)
    listes = []
    for g in carte.get("groupes", []):
        options = []
        for o in g.get("options", []):
            if not o.get("code_caisse"):
                signales.append(o["id"])
                continue
            restrictions = disponibilite_vers_restrictions(o.get("disponibilite"))
            overrides = prix_par_mode_vers_overrides(o.get("prix_par_mode"))
            options.append(
                {"ref": o["code_caisse"], "name": o["nom"], "price": euros(o.get("prix", 0)),
                 **({"nutrition": {"allergens": allergene_vers_hubrise(o["allergenes"])}} if o.get("allergenes") is not None else {}),
                 **({"restrictions": restrictions} if restrictions else {}), **({"price_overrides": overrides} if overrides else {}),
                 "tags": [_etiquette({k: v for k, v in o.items() if k not in ("nom", "prix", "code_caisse")})]}
            )
        reste = {k: v for k, v in g.items() if k not in ("nom", "options", "min", "max")}
        listes.append({"ref": g["id"], "name": g["nom"], "min_selections": g.get("min", 0), "max_selections": g.get("max"), "options": options, "tags": [_etiquette(reste)]})
    deals = []
    for f in carte.get("formules", []):
        lignes = []
        for ligne in f.get("lignes", []):
            codes = list(ligne.get("codes") or [])
            for categorie in ligne.get("categories") or []:
                codes += _codes_de_la_categorie(carte, categorie)
            # Lot 11 (FOR4) : le supplément d'un produit sur la ligne est l'``extra_charge`` de son sku (documentation HubRise catalog-management)
            supplements = ligne.get("supplements") or {}
            effet = EFFET_VERS_HUBRISE.get(ligne.get("effet"), "unchanged")
            lignes.append({"label": ligne["nom"], "skus": [{"ref": c} | ({"extra_charge": euros(supplements[c])} if supplements.get(c) else {}) for c in dict.fromkeys(codes)],
                           "pricing_effect": effet} | ({"pricing_value": euros(int(ligne.get("prix") or 0))} if effet in ("fixed_price", "price_off") else {}))
        deals.append({"ref": f["id"], "name": f["nom"], "lines": lignes, "tags": [_etiquette({k: v for k, v in f.items() if k != "nom"})]})
    return CarteEcrite(
        {"categories": categories, "products": produits, "option_lists": listes, "deals": deals}, signales
    )


# --------------------------------------------------------------------------- carte : HubRise (relue, par identifiants) -> commun


@dataclass
class CarteLue:
    carte: dict
    signales: list[str]  # ce que la caisse ne dit pas (prix de formule inconnu…)


def _categories_lues(donnees: dict, ref_de_categorie: dict) -> list[dict]:
    categories = []
    for i, c in enumerate(donnees.get("categories", [])):
        e = _lire_etiquette(c.get("tags"))
        parent = ref_de_categorie.get(c.get("parent_id")) if c.get("parent_id") else e.get("parent_id")
        categories.append({"id": c["ref"], "nom": c["name"], "parent_id": parent, "ordre": e.get("ordre", i), "portee": e.get("portee") or "etablissement",
                           **({"disponibilite": e["disponibilite"]} if e.get("disponibilite") else {})})  # lot 12 (PRX1) : la plage de la rubrique, quand elle en a une
    return categories


def _produit_lu(p: dict, ref_de_categorie: dict, ref_de_liste: dict) -> dict:
    e = _lire_etiquette(p.get("tags"))
    natifs: list[str] = []
    declinaisons = []
    maxima: list[int] = []
    for s in p.get("skus", []):
        es = _lire_etiquette(s.get("tags"))
        for liste_id in s.get("option_list_ids") or s.get("option_list_refs") or []:
            if ref_de_liste.get(liste_id) and ref_de_liste[liste_id] not in natifs:
                natifs.append(ref_de_liste[liste_id])
        # Lot 12 : ce que la caisse dit (restrictions, règles de prix) prime sur l'étiquette ; ce qu'elle ne dit pas reste dans l'étiquette
        d = {"id": es.get("id") or s["ref"], "nom": s["name"], "code_caisse": s["ref"], "prix": centimes(s["price"]),
             "disponibilite": restrictions_vers_disponibilite(s.get("restrictions")) or es.get("disponibilite")}
        surcharge = overrides_vers_prix_par_mode(s.get("price_overrides"))
        if surcharge:
            d["prix_par_mode"] = surcharge
        maximum = (s.get("restrictions") or {}).get("max_per_order")
        if maximum:
            maxima.append(int(maximum))
        declinaisons.append(d | {k: v for k, v in es.items() if k not in d})
    groupes = list(e["groupes"]) if set(e.get("groupes") or []) == set(natifs) and "groupes" in e else natifs
    produit = {k: v for k, v in e.items() if k not in ("groupes",)}
    produit.update(
        {
            "id": e.get("id") or p["ref"], "nom": p["name"], "description": p.get("description"),
            "categorie_id": ref_de_categorie.get(p.get("category_id") or p.get("category_ref")), "declinaisons": declinaisons, "groupes": groupes,
        }
    )
    # Lot 16 (D22) : ce que la caisse dit de la composition prime sur l'étiquette ; ``None`` (omis) reste inconnu, ``[]`` reste « aucun » (la caisse le dit)
    nutrition = p.get("nutrition") or {}
    if (lus := allergenes_de_hubrise(nutrition.get("allergens"))) is not None:
        produit["allergenes"] = lus
    if nutrition.get("ingredients") and not produit.get("ingredients"):
        produit["ingredients"] = [{"nom": str(i), "retirable": False} for i in nutrition["ingredients"]]
    if nutrition.get("per_100_values"):
        produit["nutrition"] = {"per_100_values": nutrition["per_100_values"]}
    degre = (p.get("nutrition") or {}).get("alcohol_percentage")
    if degre not in (None, ""):
        produit["degre"] = float(degre)
        produit["alcool"] = float(degre) > 0
    if maxima:
        produit["max_par_commande"] = max(maxima)
    produit.setdefault("ingredients", [])
    produit.setdefault("allergenes", None)  # inconnu, jamais « aucun »
    produit.setdefault("tva_par_mode", {})
    produit.setdefault("etoile", False)
    return produit


def _groupe_lu(liste: dict) -> dict:
    e = _lire_etiquette(liste.get("tags"))
    options = []
    for o in liste.get("options", []):
        eo = _lire_etiquette(o.get("tags"))
        option = {
            "id": eo.get("id") or f"{liste['ref']}-{o['ref']}", "groupe_id": liste["ref"], "nom": o["name"], "code_caisse": o["ref"],
            "prix": centimes(o["price"]), "par_defaut": bool(eo["par_defaut"] if "par_defaut" in eo else o.get("default", False)), "retirable": bool(eo.get("retirable", False)),
        }
        native = {"disponibilite": restrictions_vers_disponibilite(o.get("restrictions")), "prix_par_mode": overrides_vers_prix_par_mode(o.get("price_overrides"))}
        if (lus_o := allergenes_de_hubrise((o.get("nutrition") or {}).get("allergens"))) is not None:
            option["allergenes"] = lus_o  # lot 16 : les allergènes de l'option, comme ceux du produit (``null`` inconnu, ``[]`` aucun)
        option |= {k: v for k, v in native.items() if v}  # lot 12 : ce que la caisse dit prime sur l'étiquette
        options.append(option | {k: v for k, v in eo.items() if k not in option})
    maximum = liste.get("max_selections")
    groupe = {k: v for k, v in e.items()}
    groupe.update(
        {"id": liste["ref"], "nom": liste["name"], "min": liste.get("min_selections") or 0, "max": maximum if maximum is not None else max(len(options), 1), "options": options}
    )
    groupe.setdefault("max_par_option", 1)
    groupe.setdefault("defaut", [])
    groupe.setdefault("parent_option_id", None)
    groupe.setdefault("role", "choix")
    return groupe


def _formule_lue(d: dict, ref_de_categorie: dict, signales: list[str]) -> dict:
    e = _lire_etiquette(d.get("tags"))
    if "prix" not in e:
        signales.append(f"formule {d['ref']} : prix inconnu de la caisse")
    lignes = e.get("lignes")
    if lignes is None:
        lignes = [
            {"nom": ligne.get("label") or "", "codes": [s["ref"] for s in ligne.get("skus", [])], "effet": EFFET_DE_HUBRISE.get(ligne.get("pricing_effect"), "inchange"),
             **({"supplements": supp} if (supp := {s["ref"]: centimes(s["extra_charge"]) for s in ligne.get("skus", []) if s.get("extra_charge")}) else {})}
            for ligne in d.get("lines", [])
        ]
    formule = {k: v for k, v in e.items()}
    formule.update({"id": e.get("id") or d["ref"], "nom": d["name"], "code_caisse": e.get("code_caisse") or d["ref"], "prix": e.get("prix", 0), "lignes": lignes})
    formule.setdefault("categorie_id", ref_de_categorie.get(d.get("category_id")))
    return formule


def carte_de_hubrise(catalogue: dict) -> CarteLue:
    """La carte relue (réponse 04 : ``GET /catalogs/:id``) au format commun. L'étiquette ``mark:`` rend ce que HubRise ne
    porte pas ; le nom, le prix, la description et les rattachements de la caisse prévalent."""
    donnees = catalogue.get("data", catalogue)
    signales: list[str] = []
    # Relue, la carte relie par identifiants HubRise ; écrite (ou en essai), par ``ref`` : les deux se lisent.
    ref_de_categorie = {c.get("id", c["ref"]): c["ref"] for c in donnees.get("categories", [])} | {c["ref"]: c["ref"] for c in donnees.get("categories", [])}
    ref_de_liste = {x.get("id", x["ref"]): x["ref"] for x in donnees.get("option_lists", [])} | {x["ref"]: x["ref"] for x in donnees.get("option_lists", [])}
    return CarteLue(
        {
            "format": FORMAT_CARTE, "categories": _categories_lues(donnees, ref_de_categorie),
            "produits": [_produit_lu(p, ref_de_categorie, ref_de_liste) for p in donnees.get("products", [])],
            "groupes": [_groupe_lu(liste) for liste in donnees.get("option_lists", [])],
            "formules": [_formule_lue(d, ref_de_categorie, signales) for d in donnees.get("deals", [])],
        },
        signales,
    )


# --------------------------------------------------------------------------- commande : commun -> HubRise


def _quantite_au_poids(ligne: dict) -> dict[str, Any]:
    """Lot 13 (QTE1, D55) : une ligne au poids part avec une quantité décimale (``poids_g`` / 1000, par portion) et le prix au kilo QUAND ce prix est un nombre entier de
    centimes (HubRise multiplie : sa somme est alors la nôtre) ; sinon, une quantité entière au prix de la ligne et le poids dans le nom (la somme envoyée est toujours la nôtre).
    Lot 19 bis (K4, prouvé en 02) : HubRise multiplie AUSSI les options de l'article par sa quantité (une barquette à 0,50 € sur 0,250 kg vaut 0,125 €, le total tombe à 4,12 € au
    lieu de 4,50 €) : une ligne au poids qui porte un choix PAYANT part donc toujours en quantité entière, le poids dans le nom."""
    portions, grammes = int(ligne.get("quantite", 1)), int(ligne["poids_g"])
    au_produit = int(ligne["prix_unitaire"]) - prix_des_choix(ligne.get("choix"))
    if not _un_choix_a_un_prix(ligne.get("choix")) and (au_produit * 1000) % grammes == 0:  # Pierre 13 : « aucun choix à prix non nul », jamais « la somme est nulle » (un supplément et un retrait remboursé se compensent)
        return {"price": euros(au_produit * 1000 // grammes), "quantity": f"{portions * grammes // 1000}.{portions * grammes % 1000:03d}"}
    return {"product_name": f"{ligne['nom']} {grammes} g", "quantity": str(portions)}


def _un_choix_a_un_prix(choix: list[dict] | None) -> bool:
    return any(int(c.get("prix") or 0) != 0 or _un_choix_a_un_prix(c.get("choix")) for c in choix or [])


def prix_des_choix(choix: list[dict] | None) -> int:
    """Ce que les choix d'une ligne ajoutent à UNE unité (centimes), sous-choix compris ; un choix sans prix (ligne ancienne) ne compte pour rien."""
    return sum((int(c.get("prix") or 0) + prix_des_choix(c.get("choix"))) * int(c.get("quantite", 1)) for c in choix or [])


def _option_de_la_commande(c: dict) -> dict[str, Any]:
    """Une option, UNE unité (une option prise deux fois part en deux objets : lot 19 bis, N2, le guide d'intégration le préfère à ``quantity``)."""
    try:
        # un frais sans code de caisse (PRX7) n'a pas de ``ref`` : HubRise le dit facultatif
        option = {"option_list_name": c["groupe"], **({"ref": c["option_code"]} if c["option_code"] else {}), "name": c["nom"], "price": euros(c["prix"])}
    except KeyError as erreur:
        raise TraductionImpossible(f"Choix enregistré sans {erreur.args[0]} : le nom, le prix et la liste sont ceux de la commande") from erreur
    if c.get("retire"):  # un retrait à prix (RET5) : une option retirée qui porte son prix
        # Lot 19 bis (N5, 204) : HubRise REFUSE (422) un prix négatif sur une option : un retrait qui rembourse reste ici à 0 € (la cuisine lit « sans jambon »), son montant part en remise.
        return option | {"removed": True, "price": euros(max(int(c["prix"]), 0))}
    return option


def _options_de_la_commande(c: dict, fois: int = 1) -> list[dict[str, Any]]:
    """Un choix et ses sous-choix, à plat (HubRise porte une liste d'options : un choix dans un choix est une option de plus, à son prix), un objet par unité.
    ``fois`` : combien de fois le choix parent est pris (ses sous-choix le sont autant)."""
    unites = fois * int(c.get("quantite", 1))
    propres = [_option_de_la_commande(c)] * (1 if c.get("retire") else unites)
    return [*(dict(o) for o in propres), *(o for sous in c.get("choix") or [] for o in _options_de_la_commande(sous, unites))]


def _retraits_rembourses(choix: list[dict] | None, fois: int) -> list[dict[str, Any]]:
    """Les retraits à prix NÉGATIF d'une ligne (sous-choix compris), en remises HubRise : le nom du retrait, le montant positif, autant de fois que la ligne et le choix sont pris (lot 19 bis, N5)."""
    remises: list[dict[str, Any]] = []
    for c in choix or []:
        unites = fois * int(c.get("quantite", 1))
        if c.get("retire") and int(c.get("prix") or 0) < 0:
            remises.append({"name": c["nom"], "price_off": euros(-int(c["prix"]) * unites)})
        remises += _retraits_rembourses(c.get("choix"), unites)
    return remises


def articles_de_la_formule(ligne: dict, cle: str) -> list[dict[str, Any]]:
    """Lot 11 (documentation HubRise order-management, lue le 19/11) : une formule part en UN ARTICLE PAR CHOIX (le produit choisi, ses options à leur prix, ses
    retraits), chacun avec ``deal_line`` (``fixed_price`` et son ``pricing_value``). Le prix de la formule est porté par le premier article, les autres à leur seul
    supplément de ligne (FOR4) : HubRise ne calcule rien sur un deal, la somme des articles et de leurs options est notre prix (``prix_unitaire``). Un choix à plusieurs
    unités part en un article qui porte son prix et un autre, à 0, pour le reste (jamais un prix divisé)."""
    choix = ligne.get("choix") or []
    if not choix:
        raise TraductionImpossible(f"Formule {ligne.get('nom')!r} sans choix : rien à envoyer en deal")
    quantite = str(ligne.get("quantite", 1))
    base = int(ligne["prix_unitaire"]) - prix_des_choix(choix)  # le prix de la formule à sa déclinaison, sans les suppléments
    articles: list[dict[str, Any]] = []
    for rang, c in enumerate(choix):
        options = [o for sous in c.get("choix") or [] for o in _options_de_la_commande(sous)]
        options += [{"option_list_name": LISTE_DES_RETRAITS, "name": r, "price": euros(0), "removed": True} for r in c.get("retires") or []]
        unites = int(c.get("quantite", 1))
        parts = [(1, int(c.get("prix") or 0) * unites + (base if rang == 0 else 0))] + ([(unites - 1, 0)] if unites > 1 else [])
        for n, prix in parts:
            article: dict[str, Any] = {
                "product_name": c.get("produit_nom") or c["nom"], "sku_ref": c["option_code"], "price": euros(prix),
                "quantity": str(int(quantite) * n) if n != 1 else quantite,
                "deal_line": {"deal_key": cle, "label": c.get("groupe") or ligne["nom"], "pricing_effect": "fixed_price", "pricing_value": euros(prix)},
            }
            if options:
                article["options"] = options
            if ligne.get("note") and not articles:
                article["customer_notes"] = ligne["note"]
            articles.append(article)
    return articles


def _noms_des_choix(choix: list[dict] | None) -> list[str]:
    """Les choix d'une ligne par leur nom, sous-choix compris (les étapes d'une formule aussi) ; un retrait à prix n'en est pas un (il est un retrait)."""
    return [n for c in choix or [] if not c.get("retire") for n in (str(c.get("nom") or c.get("option_code")), *_noms_des_choix(c.get("choix")))]


def _details_de_la_ligne(ligne: dict, mot_du_retrait: str) -> str:
    """Ce qu'une ligne porte en plus de son article : ses choix, puis ses retraits précédés du mot réglé (« <mot> a, b »)."""
    retires = sorted({*(ligne.get("retires") or []), *(str(c.get("nom")) for c in ligne.get("choix") or [] if c.get("retire"))})
    return ", ".join([*_noms_des_choix(ligne.get("choix")), *([f"{mot_du_retrait} {', '.join(retires)}"] if retires else [])])


def difference_des_lignes(avant: list[dict], apres: list[dict], textes: dict) -> str:
    """10B-c (X9 ; audit B3) : ce qui change d'une version à l'autre, par code de caisse, choix et retraits (« + 1 <nom>, - 1 <nom> (<détails>) ») ; une ligne dont
    seuls les choix ou les retraits changent s'écrit « <nom> : <ses détails> » ; le texte réglé ``aucun_article_change`` de ``textes`` (la modification, audit M4)
    quand seules d'autres données changent (prénom, heure, note)."""
    quantites: dict[tuple[str, str], int] = {}
    noms: dict[str, str] = {}
    for signe, lignes in ((-1, avant), (1, apres)):
        for ligne in lignes:
            cle = (str(ligne.get("code_caisse")), _details_de_la_ligne(ligne, textes["mot_du_retrait"]))
            quantites[cle] = quantites.get(cle, 0) + signe * int(ligne.get("quantite") or 1)
            noms.setdefault(cle[0], str(ligne.get("nom") or cle[0]))
    changees = {cle: n for cle, n in quantites.items() if n}
    morceaux: list[str] = []
    for code in dict.fromkeys(c for c, _ in changees):
        moins = [(d, n) for (c, d), n in changees.items() if c == code and n < 0]
        plus = [(d, n) for (c, d), n in changees.items() if c == code and n > 0]
        if len(moins) == len(plus) == 1 and moins[0][1] == -plus[0][1] and plus[0][0]:
            n = plus[0][1]
            morceaux.append(f"{'' if n == 1 else f'{n} '}{noms[code]} : {plus[0][0]}")
        else:
            morceaux += [f"{'+' if n > 0 else '-'} {abs(n)} {noms[code]}" + (f" ({d})" if d else "") for d, n in [*moins, *plus]]
    return ", ".join(morceaux) or textes["aucun_article_change"]


def _notes_du_remplacement(commande: dict, note: str | None) -> str:
    """10B-c (X9) : la neuve remplace une commande déjà partie. Rend la note du client : la marque du réglage, le numéro court remplacé et la différence, en tête, puis la
    note entière de la neuve. La neuve est une commande CRÉÉE : sa note, qui ouvre par l'allergie (E22), reste dans la note imprimée ; jamais en ``seller_notes``, dont ce
    qu'une caisse fait n'est pas vu (audit 10B-c, B1)."""
    modification = commande["modification"]
    tete = f"{modification['marque']} : remplace {modification['remplace']} : {difference_des_lignes(modification.get('lignes_avant') or [], commande.get('lignes') or [], modification)}"
    return " ; ".join(m for m in (tete, note) if m)


def ou_en_est_de_statut(statut: Any) -> str | None:
    """Le mot commun d'un statut HubRise ; ``None`` quand le statut n'est pas dans la table."""
    return OU_EN_EST_DE_STATUT.get(statut) if isinstance(statut, str) else None


def commande_vers_hubrise(commande: dict, *, formules: dict[str, dict] | None = None) -> dict:
    """La commande du format commun (déjà ``adapter_commande`` pour HubRise : sans imbrication) au corps de
    ``POST /location/orders`` (réponses 12 à 14). ``private_ref`` = NOTRE numéro : c'est lui qui sert l'anti-doublon (20).
    Les montants sont écrits ``12.50 EUR`` (16). HubRise recalcule le total (13) : on n'envoie pas le nôtre."""
    mode = commande["mode"]
    if mode not in SERVICE_VERS_HUBRISE:
        raise TraductionImpossible(f"Mode inconnu : {mode!r}")
    client = commande.get("client") or {}
    corps: dict[str, Any] = {"status": "new", "private_ref": str(commande["numero"]), "service_type": SERVICE_VERS_HUBRISE[mode]}
    contact = {"phone": client.get("telephone"), "first_name": client.get("prenom")}
    adresse = commande.get("adresse") or {}
    if not isinstance(adresse, dict):
        # Lot 1 (S03) : l'adresse est toujours une ``Adresse`` structurée (voie, code postal, commune) ; un texte n'est jamais deviné.
        raise TraductionImpossible("Adresse non structurée : voie, code postal et commune attendus")
    if adresse:
        contact |= {"address_1": adresse.get("voie") or adresse.get("ligne"), "postal_code": adresse.get("code_postal"), "city": adresse.get("commune")}
    corps["customer"] = {k: v for k, v in contact.items() if v}
    if commande.get("numero_court"):
        corps["collection_code"] = commande["numero_court"]  # lot 10B-a (310) : le ticket de la caisse porte le numéro que le client a entendu
    # Lot 16 : la consigne pour le livreur et ce qui est écrit pour le règlement (le moyen dit, le billet à rendre) vont dans ``customer.delivery_notes`` (champ de la documentation
    # HubRise « Create an order ») ; la note de la commande, sans la consigne déjà dite, dans ``customer_notes``.
    consigne = commande.get("consigne_livreur")
    if livraison := _notes_de_livraison(commande, consigne):
        corps["customer"]["delivery_notes"] = livraison
    note = _note_sans_la_consigne(commande.get("note"), consigne)
    if commande.get("modification"):
        note = _notes_du_remplacement(commande, note)
    if note:
        corps["customer_notes"] = note
    heure = commande.get("heure_voulue")
    if isinstance(heure, datetime):
        corps["expected_time"] = heure.isoformat()
    deals: dict[str, dict] = {}
    cles_de_formule: dict[str, str] = {}
    articles = []
    for ligne in commande.get("lignes", []):
        # D50 : ``prix_unitaire`` est tout compris (produit plus suppléments) ; la caisse reçoit le produit seul et chaque option à son prix, et recalcule le même total.
        article: dict[str, Any] = {
            "product_name": ligne["nom"], "sku_ref": ligne["code_caisse"], "price": euros(ligne["prix_unitaire"] - prix_des_choix(ligne.get("choix"))),
            "quantity": str(ligne.get("quantite", 1)),
        }
        if ligne.get("note"):
            article["customer_notes"] = ligne["note"]
        if ligne.get("poids_g"):
            article |= _quantite_au_poids(ligne)
        # Documentation HubRise (orders) : ``option_list_name`` et ``name`` sont obligatoires ; ``ref`` est facultatif, un retrait n'en a donc pas besoin.
        # Le nom, le prix et la liste sont ceux que la commande a enregistrés (une ligne qui ne les porte pas est une erreur, jamais un code à 0 €).
        options = [o for c in ligne.get("choix") or [] for o in _options_de_la_commande(c)]
        deja_a_prix = {c["nom"] for c in ligne.get("choix") or [] if c.get("retire")}  # un retrait à prix est déjà dans ``choix``, une seule fois
        options += [{"option_list_name": LISTE_DES_RETRAITS, "name": r, "price": euros(0), "removed": True} for r in ligne.get("retires") or [] if r not in deja_a_prix]
        if options:
            article["options"] = options
        if ligne.get("formule_id"):
            fid = ligne["formule_id"]
            cle = cles_de_formule.setdefault(f"{fid}#{len(articles)}", str(len(cles_de_formule)))  # une formule de la commande = un deal
            deals[cle] = {"name": (formules or {}).get(fid, {}).get("nom", ligne["nom"]), "ref": fid}
            articles += articles_de_la_formule(ligne, cle)
            continue
        articles.append(article)
    corps["items"] = articles
    if deals:
        corps["deals"] = deals
    remises = [
        {"name": r["nom"], "price_off": euros(r["montant"])} | ({"ref": r["ref_caisse"]} if r.get("ref_caisse") else {}) for r in commande.get("remises") or []
    ]
    for ligne in commande.get("lignes", []):
        remises += _retraits_rembourses(ligne.get("choix"), int(ligne.get("quantite", 1)))
    if remises:
        corps["discounts"] = remises
    if commande.get("frais"):
        corps["charges"] = [{"name": "Livraison", "price": euros(commande["frais"])}]
    # Lot 16 (note de Pierre du 19/11, tranchée par Evan le 20/11) : le moyen dit au téléphone est une INFORMATION pour la caisse (``delivery_notes``), jamais un paiement reçu. Documentation
    # HubRise (orders) : « If payments are omitted, the order should be considered as unpaid. » ; avec des paiements, leur somme doit valoir le total, sinon l'écart va dans
    # ``payment_discrepancy``. Un règlement n'est donc envoyé que s'il est marqué REÇU (``recu`` : jamais posé aujourd'hui, l'agent n'encaisse rien) ; sinon la commande part sans paiement.
    recus = [m for m in (commande.get("paiement") or {}).get("moyens") or [] if m.get("recu")]
    if recus:
        corps["payments"] = [{"name": LIBELLE_MOYEN.get(m["moyen"], m["moyen"]), "ref": m["moyen"], "amount": euros(m["montant"])} for m in recus]
    return corps


def _notes_de_livraison(commande: dict, consigne: str | None) -> str | None:
    """``customer.delivery_notes`` : la consigne pour le livreur, puis le règlement prévu (« Règlement à la remise : Espèces 12.50 EUR, rendre la monnaie sur 20.00 EUR »). La documentation
    HubRise n'a pas de champ pour le rendu de monnaie : il part ici (dit au journal du lot 16)."""
    paiement = commande.get("paiement") or {}
    morceaux = [str(consigne).strip()] if consigne else []
    moyens = [m for m in paiement.get("moyens") or [] if not m.get("recu")]
    if moyens:
        reglement = "Règlement à la remise : " + ", ".join(f"{LIBELLE_MOYEN.get(m['moyen'], m['moyen'])} {euros(m['montant'])}" for m in moyens)
        if paiement.get("rendu_sur"):
            reglement += f", rendre la monnaie sur {euros(paiement['rendu_sur'])}"
        morceaux.append(reglement)
    return " ; ".join(morceaux) or None


def _note_sans_la_consigne(note: str | None, consigne: str | None) -> str | None:
    """La note de la commande sans ses morceaux « livreur : X » / « Pour le livreur : X » quand la consigne X part à part dans ``delivery_notes`` (jamais dite deux fois)."""
    if not note:
        return None
    if not consigne:
        return note
    deux = {f"livreur : {consigne}".casefold(), f"Pour le livreur : {consigne}".casefold()}
    gardes = [m for m in note.split(" ; ") if m.strip().casefold() not in deux]
    return " ; ".join(gardes) or None


# --------------------------------------------------------------------------- commande, état, inventaire : HubRise -> commun


def etape_de_statut(statut: str | None) -> str:
    return ETAPE_DE_STATUT.get(statut or "", "inconnu")


def commande_de_hubrise(ordre: dict) -> dict:
    """Une commande lue chez HubRise (réponses 12, 21, 22, 23) au format commun, pour ce que la prise dit : étape, heure, total,
    lignes. Sans ``private_ref`` la commande vient de la caisse (``cree_par = caisse``)."""
    lignes = []
    for a in ordre.get("items", []):
        if a.get("deleted"):
            continue
        options = a.get("options") or []
        quantite = _quantite(a.get("quantity", 1))
        prix = centimes(a["price"])
        ligne = {"code_caisse": a.get("sku_ref"), "nom": a.get("product_name"), "note": a.get("customer_notes")}
        if quantite == quantite.to_integral_value():
            ligne |= {"prix_unitaire": prix, "quantite": int(quantite)}
        else:
            # Un article au poids (``"0.25"``) : le format commun ne porte que des quantités entières ; la ligne vaut ce que la caisse en fait (prix multiplié, tronqué au centime).
            ligne |= {"prix_unitaire": _tronque_au_centime(Decimal(prix) * quantite), "quantite": 1, "quantite_lue": str(quantite)}
        lignes.append(
            ligne
            | {
                # Lot 26 (M10) : ce que les options payantes ajoutent à UNE unité (centimes), pour chiffrer une commande créée dans la caisse.
                "supplements": sum(_tronque_au_centime(Decimal(centimes(o["price"])) * _quantite(o.get("quantity", 1))) for o in options if not o.get("removed") and o.get("price")),
                "choix": [{"option_code": o.get("ref"), "quantite": _entier(_quantite(o.get("quantity", 1))), "nom": o.get("name")} for o in options if not o.get("removed")],
                "retires": [o["name"] for o in options if o.get("removed")],
            }
        )
    heure = ordre.get("confirmed_time") or ordre.get("expected_time")
    return {
        "numero": ordre.get("private_ref"), "ref_fournisseur": ordre.get("id"), "etape": etape_de_statut(ordre.get("status")),
        "mode": SERVICE_DE_HUBRISE.get(ordre.get("service_type"), None),
        "heure_annoncee": datetime.fromisoformat(heure) if heure else None,
        "cree_le": datetime.fromisoformat(ordre["created_at"]) if ordre.get("created_at") else None,
        # L'heure que la CAISSE a confirmée (temps de préparation allongé…) : la seule qui dit « la caisse a changé l'heure » ; ``expected_time`` est la nôtre.
        "heure_confirmee": datetime.fromisoformat(ordre["confirmed_time"]) if ordre.get("confirmed_time") else None,
        "total": centimes(ordre["total"]) if ordre.get("total") else None,
        # Lot 19 bis (N6, prouvé en 208 et 210) : le message que la caisse écrit en refusant (« Plus de pâte ce soir ») arrive dans ``seller_notes`` de la commande lue.
        "motif_de_la_caisse": (str(ordre["seller_notes"]).strip() or None) if ordre.get("seller_notes") else None,
        "lignes": lignes, "cree_par": "agent" if ordre.get("private_ref") else "caisse",
    }


def etat_de_hubrise(point_de_vente: dict) -> dict:
    """``order_acceptance`` du point de vente (réponses 01, 07, 08) -> ``EtatCaisse``. ``busy`` = débordé (+ minutes) ;
    tout autre mode que ``normal`` et ``busy`` est lu comme une PAUSE (le plus prudent) ; ``resume_at`` = la reprise."""
    reception = point_de_vente.get("order_acceptance") or {}
    mode = reception.get("mode", "normal")
    etat = {"mode": "normal" if mode == "normal" else "deborde" if mode == "busy" else "pause", "minutes_en_plus": 0, "reprise": None}
    if etat["mode"] == "deborde":
        etat["minutes_en_plus"] = int(reception.get("extra_preparation_time") or 0)
    if reception.get("resume_at"):
        etat["reprise"] = datetime.fromisoformat(reception["resume_at"])
    etat["temps_preparation"] = point_de_vente.get("preparation_time")
    etat["horaires"] = point_de_vente.get("opening_hours")  # ``None`` : la caisse n'en a pas posé (ne signale rien)
    etat["cutoff"] = point_de_vente.get("cutoff_time")  # K6 : « HH:MM », l'heure où la journée de service change ; ``None`` : non dit (le code garde 06:00)
    return etat


def etat_vers_hubrise(etat: dict) -> dict:
    """``EtatCaisse`` -> corps de ``PATCH /location`` (réponses 07 et 08)."""
    mode = etat["mode"]
    if mode == "normal":
        return {"order_acceptance": {"mode": "normal"}}
    if mode == "deborde":
        corps = {"mode": "busy", "extra_preparation_time": int(etat.get("minutes_en_plus") or 0)}
    elif mode == "pause":
        corps = {"mode": "paused"}
    else:
        raise TraductionImpossible(f"Mode inconnu : {mode!r}")
    if etat.get("reprise"):
        corps["resume_at"] = etat["reprise"].isoformat()
    return {"order_acceptance": corps}


def ruptures_de_hubrise(inventaire: list[dict]) -> list[dict]:
    """L'inventaire lu (réponses 05, 06) -> ruptures : un stock à zéro est une rupture ; ``expires_at`` en est la fin."""
    sorties = []
    for ligne in inventaire:
        code = ligne.get("sku_ref") or ligne.get("option_ref")
        if not code:
            continue
        stock = ligne.get("stock")
        sorties.append(
            {
                "code_caisse": code, "genre": "declinaison" if ligne.get("sku_ref") else "option",
                "disponible": stock is None or Decimal(str(stock)) > 0, "stock": None if stock is None else int(Decimal(str(stock))),
                "fin": datetime.fromisoformat(ligne["expires_at"]) if ligne.get("expires_at") else None,
            }
        )
    return sorties


def rupture_vers_hubrise(code_caisse: str, genre: str, disponible: bool, fin: datetime | None = None) -> dict:
    """Une rupture posée par nous -> une ligne de ``PATCH /location/inventory`` (réponse 05). ``genre`` : ``declinaison`` ou ``option``.
    Une reprise (``disponible``) met ``stock`` à ``null``, ce qui retire la limite : seul ``PATCH`` le comprend (documentation inventories, lue le
    15/11 : ``PUT`` ignore les entrées à ``null`` et remet à zéro celles qu'il ne cite pas, JAMAIS ``PUT`` pour une rupture isolée)."""
    cle = {"declinaison": "sku_ref", "option": "option_ref"}[genre]
    ligne: dict[str, Any] = {cle: code_caisse, "stock": None if disponible else "0"}
    if fin is not None and not disponible:
        ligne["expires_at"] = fin.isoformat()
    return ligne
