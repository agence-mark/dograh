"""[.mark] Chantier Partie 1, lot 5 (n° 143, 144) : les rendus du banc, RÉFÉRENCE DES TESTS, jamais lus au fonctionnement.

Le banc final (``verser_textes.py`` du Labo) joue la version finale sans requête dans les états types, sur cinq cartes de test, et note pour
chaque état les outils tels qu'envoyés au modèle (``<version>/banc/rendus.json``). Ce sont des rendus par carte : l'instantané d'un banc, pas un
contrat. Le contrat que lit le fonctionnement est ``<modèle>/contrats/<n>.json`` (``textes.contrat``), SANS carte, DÉRIVÉ de ces rendus par
``derivation_du_contrat`` (un contrat par version du gabarit, ``contrats/<n>.json`` ; un test vérifie qu'ils en sont la dérivation). Les prompts des cartes ne sont plus versés : ``prompt`` les rend depuis
les textes à trous du gabarit (une seule source), les variables d'appel restant des trous.

Une règle de test (``test_p1f_lot5_contrat``) vérifie qu'aucun module du fonctionnement n'importe ce module.
"""

from __future__ import annotations

import copy
import json
from functools import lru_cache
from typing import Any

from api.services.gabarits.restauration.textes import DOSSIER, TEMOIN

CARTE_TEMOIN = "300"  # Casa Italia, la carte du témoin
FIN_DU_PROMPT = "\n\n{{etat}}"  # l'état de l'appel remplace ce trou à chaque tour


def _textes_ecartes(variantes, ecarts):
    """Les textes d'état (``variantes``) : un écart de la v7 vaut aussi pour eux, c'est le même texte donné au modèle."""
    return {k: ecarts.get(v, v) if isinstance(v, str) else v for k, v in variantes.items()}


def _ecarts_de_la_v7(valeur):
    """Les rendus du banc avec les écarts de la version 7 (``ecarts_v7.json``), jamais écrits dans ``rendus.json``."""
    ecarts = {e["de"]: e["vers"] for e in json.loads((DOSSIER / TEMOIN / "banc" / "ecarts_v7.json").read_text(encoding="utf-8"))["ecarts"]}
    if isinstance(valeur, dict):
        return {k: (ecarts.get(v, v) if k == "description" and isinstance(v, str) else _textes_ecartes(v, ecarts) if k == "variantes" else _ecarts_de_la_v7(v)) for k, v in valeur.items()}
    if isinstance(valeur, list):
        return [_ecarts_de_la_v7(v) for v in valeur]
    return valeur


def _sur_chaque_liste_de_cases(valeur, geste):
    """``geste(proprietes)`` appliqué à toute liste de cases (``properties``) des rendus, à toute profondeur ; les rendus du banc ne sont jamais réécrits (R6)."""
    if isinstance(valeur, list):
        return [_sur_chaque_liste_de_cases(v, geste) for v in valeur]
    if not isinstance(valeur, dict):
        return valeur
    sortie = {k: (_sur_chaque_liste_de_cases(v, geste) if k != "properties" else v) for k, v in valeur.items()}
    proprietes = valeur.get("properties")
    if isinstance(proprietes, dict):
        sortie["properties"] = geste({k: _sur_chaque_liste_de_cases(v, geste) for k, v in proprietes.items()})
    return sortie


def _avec_les_cases_ajoutees(valeur, ajouts: list[dict]):
    """Les cases que la version 7 ajoute à une fiche (``cases_ajoutees`` d'``ecarts_v7.json``) : chacune se place après la case ``apres``, dans toute liste de cases qui porte aussi
    les cases de ``quand`` et aucune de ``sans`` (la fiche de la commande, jamais un autre outil qui a un « prenom » ; ``sans`` : un état qui se reconnaît à ce qu'il n'a pas, la commande
    encore vide qui n'a ni ``annuler_la_commande`` ni ``vider_le_panier``)."""
    def ajouter(proprietes: dict) -> dict:
        for a in ajouts:
            if a["case"] not in proprietes and a["apres"] in proprietes and all(c in proprietes for c in a["quand"]) and not any(c in proprietes for c in a.get("sans", ())):
                proprietes = {nom: s for cle, v in proprietes.items() for nom, s in ((cle, v), *(((a["case"], a["schema"]),) if cle == a["apres"] else ()))}
        return proprietes

    return _sur_chaque_liste_de_cases(valeur, ajouter)


def _avec_les_cases_decrites(valeur, decrites: list[dict]):
    """Lot 9b : la description que la version 7 donne à une case du banc qui n'en avait aucune (``cases_decrites`` d'``ecarts_v7.json``), dans toute liste de cases qui porte
    aussi les cases de ``quand`` ; une case déjà décrite ne change que par un écart (``ecarts``)."""
    def decrire(proprietes: dict) -> dict:
        for d in decrites:
            s = proprietes.get(d["case"])
            if isinstance(s, dict) and "description" not in s and all(c in proprietes for c in d["quand"]):
                proprietes = {**proprietes, d["case"]: {**s, "description": d["description"]}}
        return proprietes

    return _sur_chaque_liste_de_cases(valeur, decrire)


def _avec_les_etats_ajoutes(valeur: dict, ajouts: list[dict]) -> dict:
    """10B-c (audit de Pierre, point 12) : les états que la version 7 ajoute (``etats_ajoutes`` d'``ecarts_v7.json``), pour une case qui n'existe que dans un état que le banc
    n'a pas joué : sur chaque carte, une copie de l'état ``de`` de l'étape, nommée ``etat``, sa vue complétée de ``vue``, la case ``case`` placée après ``apres`` dans sa fiche ;
    elle vient juste avant l'état ``de`` (l'ordre des cases du contrat reste celui des rendus)."""
    cartes: dict[str, list] = {}
    for carte, etats in valeur["cartes"].items():
        sortie: list[dict] = []
        for e in etats:
            for a in ajouts:
                if e["etape"] == a["etape"] and e["etat"] == a["de"]:
                    copie = json.loads(json.dumps(e))
                    copie["etat"], copie["vue"] = a["etat"], {**copie["vue"], **a["vue"]}
                    for o in copie["outils"]:
                        parametres = o["function"]["parameters"]
                        if o["function"]["name"] == "fiche" and a["apres"] in parametres["properties"]:
                            parametres["properties"] = {nom: s for cle, v in parametres["properties"].items()
                                                        for nom, s in ((cle, v), *(((a["case"], a["schema"]),) if cle == a["apres"] else ()))}
                    sortie.append(copie)
            sortie.append(e)
        cartes[carte] = sortie
    return {**valeur, "cartes": cartes}


def _avec_les_outils_ajoutes(valeur: dict, ajouts: list[dict]) -> dict:
    """10B-d0 (T-d1 = A) : les outils que la version 7 ajoute à une étape (``outils_ajoutes`` d'``ecarts_v7.json``) : dans chaque état de l'étape, sur chaque carte, l'outil placé juste
    après l'outil ``apres`` (jamais deux fois). Le code décide de le montrer ou non à l'appel, jamais l'état ; le banc ne l'a pas joué (``rendus.json`` jamais réécrit)."""
    cartes: dict[str, list] = {}
    for carte, etats in valeur["cartes"].items():
        sortie: list[dict] = []
        for e in etats:
            e = json.loads(json.dumps(e))
            for a in ajouts:
                noms = [o["function"]["name"] for o in e["outils"]]
                if e["etape"] == a["etape"] and a["apres"] in noms and a["outil"]["function"]["name"] not in noms:
                    e["outils"].insert(noms.index(a["apres"]) + 1, json.loads(json.dumps(a["outil"])))
            sortie.append(e)
        cartes[carte] = sortie
    return {**valeur, "cartes": cartes}


@lru_cache(maxsize=8)
def rendus_du_banc(version: str = TEMOIN) -> dict:
    """``banc/rendus.json`` tel que le banc l'a produit : gelé (son empreinte est celle de la version 6, commit ``609437c5``)."""
    return json.loads((DOSSIER / version / "banc" / "rendus.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=8)
def rendus(version: str = TEMOIN) -> dict:
    """Les rendus du banc de la version 7 : ceux du banc, plus les écarts déclarés (``ecarts_v7.json``), les cases que la v7 ajoute (``cases_ajoutees``, ex. ``second_numero``) et
    celles qu'elle décrit (``cases_decrites``, ex. ``a_eviter``), puis les états qu'elle ajoute (``etats_ajoutes``, ex. l'annulation demandée et sa case ``garder_la_commande``), puis les outils qu'elle ajoute (``outils_ajoutes``, ex. le transfert)."""
    ecarts = json.loads((DOSSIER / TEMOIN / "banc" / "ecarts_v7.json").read_text(encoding="utf-8"))
    ajoutees = _avec_les_cases_ajoutees(_ecarts_de_la_v7(rendus_du_banc(version)), ecarts.get("cases_ajoutees") or [])
    avec_etats = _avec_les_etats_ajoutes(_avec_les_cases_decrites(ajoutees, ecarts.get("cases_decrites") or []), ecarts.get("etats_ajoutes") or [])
    return _avec_les_outils_ajoutes(avec_etats, ecarts.get("outils_ajoutes") or [])


def rendu(etape: str, etat: str, carte: str = CARTE_TEMOIN, version: str = TEMOIN) -> list[dict]:
    """Les outils envoyés au modèle par la version finale dans cet état (format OpenAI), sur cette carte."""
    for e in rendus(version)["cartes"][carte]:
        if e["etape"] == etape and e["etat"] == etat:
            return e["outils"]
    raise KeyError(f"aucun rendu {etape}/{etat} sur la carte {carte}")


# --------------------------------------------------------------------------- les prompts, rendus depuis les textes à trous

@lru_cache(maxsize=8)
def identites(version: str = TEMOIN) -> dict[str, dict[str, Any]]:
    return json.loads((DOSSIER / version / "banc" / "cartes.json").read_text(encoding="utf-8"))


def prompt(etape: str, carte: str = CARTE_TEMOIN, version: str = TEMOIN) -> str:
    """Le prompt système de l'étape sur cette carte : le texte à trous du gabarit rempli de l'identité de la carte, l'état remplacé par le trou
    ``{{etat}}`` ; les variables d'appel (date, horaires du jour…) restent des trous."""
    from api.services.gabarits import formulaire as F
    from api.services.gabarits import gabarit as G
    from api.services.gabarits import styles as ST
    from api.services.gabarits import trous as T

    g = G.charger()
    valeurs = T.valeurs_des_trous(g.trous, F.completer(identites(version)[carte]), ST.textes())
    return G.texte_rempli(g, etape, valeurs).rstrip("\n") + FIN_DU_PROMPT


def etats_de_reference() -> dict[str, tuple[str, str]]:
    """Par étape du gabarit : le texte de son premier nœud et l'état dans lequel le contrat montre ses outils (``etat_de_reference`` du gabarit)."""
    from api.services.gabarits import gabarit as G

    return {e: (d["noeuds"][0]["texte"], d["etat_de_reference"]) for e, d in G.charger().definition["etapes"].items()}


def _descriptions_du_contrat(rendu_: Any, contrat_: Any) -> None:
    """Pose sur un rendu du banc les descriptions du contrat de la version courante (outil, cases, sous-cases) : le banc garde la forme, le contrat
    dit les textes que le modèle lit vraiment à cette version."""
    if not (isinstance(rendu_, dict) and isinstance(contrat_, dict)):
        return
    if "description" in rendu_ and "description" in contrat_:
        rendu_["description"] = contrat_["description"]
    for cle in ("parameters", "items"):
        _descriptions_du_contrat(rendu_.get(cle), contrat_.get(cle))
    proprietes, du_contrat = rendu_.get("properties"), contrat_.get("properties")
    if isinstance(proprietes, dict) and isinstance(du_contrat, dict):
        for nom, case in proprietes.items():
            _descriptions_du_contrat(case, du_contrat.get(nom))


def requetes_types(version: str = TEMOIN):
    """(étape, prompt système, outils en JSON) des requêtes types de la carte du témoin, pour le budget de caractères (L00-08). Version 12 du gabarit :
    les outils portent les descriptions du contrat de la version courante (sinon le budget mesurerait les textes de la version 7)."""
    from api.services.gabarits import gabarit as G

    g = G.charger()
    for etape, (fichier, etat) in etats_de_reference().items():
        outils = copy.deepcopy(rendu(etape, etat, version=version))  # le rendu vient d'un cache partagé : jamais modifié en place
        du_contrat = {o["function"]["name"]: o["function"] for o in g.outils_de(etape)}
        for o in outils:
            _descriptions_du_contrat(o["function"], du_contrat.get(o["function"]["name"]))
        yield etape, prompt(fichier, version=version), json.dumps(outils, ensure_ascii=False)


# --------------------------------------------------------------------------- la dérivation du contrat


def _union(a: dict, b: dict) -> dict:
    """Deux rendus d'une même case : les sous-cases des deux (un rendu d'état n'en montre qu'une partie)."""
    sortie = dict(a)
    if isinstance(b.get("properties"), dict):
        sortie["properties"] = {
            **{k: _union(v, b["properties"].get(k, {})) if k in b["properties"] else v for k, v in (a.get("properties") or {}).items()},
            **{k: v for k, v in b["properties"].items() if k not in (a.get("properties") or {})},
        }
    if isinstance(a.get("items"), dict) and isinstance(b.get("items"), dict):
        sortie["items"] = _union(a["items"], b["items"])
    return sortie


def _fiche_complete(rendus_: dict, etape: str, variantes_: set[str]) -> dict[str, Any]:
    """Toutes les cases de la fiche d'une étape avec leur texte de base : l'union des rendus sur toutes les cartes et tous les états. Le texte de
    base n'est jamais l'un des textes d'état (``variantes``) quand un autre existe."""
    proprietes: dict[str, Any] = {}
    for etats in rendus_["cartes"].values():
        for e in etats:
            if e["etape"] != etape:
                continue
            fiche = next((o["function"] for o in e["outils"] if o["function"]["name"] == "fiche"), None)
            if fiche is None:
                continue
            for nom, s in fiche["parameters"]["properties"].items():
                if nom not in proprietes:
                    proprietes[nom] = s
                elif proprietes[nom].get("description") in variantes_ and s.get("description") not in variantes_:
                    proprietes[nom] = _union(s, proprietes[nom])
                else:
                    proprietes[nom] = _union(proprietes[nom], s)
    return proprietes


def _sans_valeurs_de_carte(cases: dict[str, Any], listes: set[str]) -> dict[str, Any]:
    """Les listes fermées construites au décroché (``listes`` : chemins de case) perdent les valeurs d'une carte de test : le contrat n'en garde aucune."""
    def nettoyer(s: dict, chemin: str) -> dict:
        s = dict(s)
        if chemin in listes:
            s.pop("enum", None)
        if isinstance(s.get("properties"), dict):
            s["properties"] = {k: nettoyer(v, f"{chemin}.{k}") for k, v in s["properties"].items()}
        if isinstance(s.get("items"), dict):
            s["items"] = nettoyer(s["items"], chemin + "[]")
        return s

    return {nom: nettoyer(s, nom) for nom, s in cases.items()}


def derivation_du_contrat(rendus_: dict, listes: dict[str, set[str]]) -> dict:
    """Le contrat sans carte des rendus du banc : par étape, ses outils dans l'état de référence de la carte du témoin ;
    la fiche porte l'union des cases de tous les rendus, sans valeur de carte ; les textes qui changent avec l'état (``variantes``) ; rien d'autre."""
    variantes_ = dict(rendus_["variantes"])
    textes_d_etat = set(variantes_.values())
    etapes: dict[str, Any] = {}
    for etape, (_, etat) in etats_de_reference().items():
        outils = next(e["outils"] for e in rendus_["cartes"][CARTE_TEMOIN] if e["etape"] == etape and e["etat"] == etat)
        fiche = _fiche_complete(rendus_, etape, textes_d_etat)
        sortie = json.loads(json.dumps(outils))
        if fiche:
            laquelle = next(o["function"] for o in sortie if o["function"]["name"] == "fiche")
            laquelle["parameters"]["properties"] = _sans_valeurs_de_carte(fiche, listes.get(etape, set()))
        etapes[etape] = {"outils": sortie}
    # Le texte de chaque cible du passage est dans ``gabarit.json`` (une seule fois) : le contrat ne garde que l'en-tête de l'outil de passage.
    for o in etapes["accueil"]["outils"]:
        if o["function"]["name"] == "passer_a":
            o["function"]["description"] = o["function"]["description"].split(" cible ")[0]
    variantes_["passer_a"] = variantes_["passer_a"].split(" cible ")[0]
    return {"variantes": variantes_, "etapes": etapes}
