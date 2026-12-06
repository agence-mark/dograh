"""[.mark] Moteur de la commande : la proposition d'un article en plus (vente en plus) et sa réponse.

Le moteur est découpé par sujet (``moteur/__init__.py`` garde tous les noms publics) ; les gestes sont ceux de l'ancien ``moteur.py``, inchangés.

L4-6 (fiche de la vente additionnelle, lot 1, geste 7 ; F13, V-1, P15, P2) : l'état de la vente de l'appel a UNE porte, ici. Seules ces fonctions écrivent
``p["ventes"]`` (famille posée → ``{geste, refs, sous_total_avant, reponse}``) et ``p["vente_coupee"]`` (refus sec ou client pressé : plus rien de l'appel) :
``famille_libre``, ``noter_la_famille``, ``couper_la_vente``, ``noter_la_reponse``. Une question par famille (``completer`` juste après un article,
``proposer`` à la fin) et par appel ; une seule commande par appel (P2) : l'état vit dans le panier de l'appel.
"""

from __future__ import annotations

import copy
import logging
from typing import Any

from api.db.bases_clients import recherche_liste
from api.services.commande import etape as ETAPE
from api.services.commande import panier as P
from api.services.commande.resultat import Resultat
from api.services.commande.source import Source
from api.services.actions_communes import journal_du_dit as J
from api.services.commande.moteur.socle import Appelant, Reglages, allergie_de_la_commande, avec_le_panier, _r, cle_de_la_remise
from api.services.commande.moteur.prealables import _servi_le, chiffrer_le_panier
from api.services.commande.moteur.articles import _bloque_l_ajout, chercher_l_article, etat_apres_ajout, _un_article

COMPLETER = "completer"  # la question posée juste après un article pris (décision 8 d'Evan)
PROPOSER = "proposer"  # la question posée à la fin (« c'est tout »)
ARTICLE, FIN = "article", "fin"  # L4-7 : le moment que la source lit pour donner ses trous (juste après un article, ou à la fin)


# --------------------------------------------------------------------------- la porte de l'état de la vente (L4-6, geste 7)


def famille_libre(p: dict[str, Any], regles: Reglages, famille: str) -> bool:
    """Une question de cette famille peut-elle être posée ? La vente allumée, ni coupée ni client pressé (V-1, décision 11), la famille pas encore posée dans
    l'appel (décision 1), aucune allergie connue (P15, C9), ni une commande déjà enregistrée ou reprise d'un autre appel (C8)."""
    return (bool(regles.vente_en_plus) and not p.get("vente_coupee") and not p.get("presse") and famille not in (p.get("ventes") or {})
            and not allergie_de_la_commande(p) and not p.get("enregistree") and not p.get(ETAPE.CLE_DE_LA_REPRISE))


def noter_la_famille(p: dict[str, Any], famille: str, geste: str, refs: list[str], sous_total: int) -> None:
    """La question de cette famille est posée : elle ne le sera plus dans l'appel."""
    p.setdefault("ventes", {})[famille] = {"geste": geste, "refs": list(refs), "sous_total_avant": int(sous_total), "reponse": None}


def couper_la_vente(p: dict[str, Any]) -> None:
    """Refus sec ou client pressé (case ``presse``, décision 11 d'Evan, V-1) : plus aucune proposition de l'appel, ni offre dite de soi-même (``presse``,
    relu par le règlement). Jamais défait dans l'appel."""
    p["vente_coupee"] = True
    p["presse"] = True


def noter_la_reponse(p: dict[str, Any], famille: str | None, reponse: str, montant: int) -> bool:
    """La réponse à la question de cette famille (``oui``, ``non``, ``autre_article``) et le montant ajouté ; une réponse déjà notée reste. ``True`` si elle est notée."""
    vente = (p.get("ventes") or {}).get(famille or "")
    if not isinstance(vente, dict) or vente.get("reponse") is not None:
        return False
    vente["reponse"], vente["montant"] = reponse, max(int(montant), 0)
    return True


def famille_en_attente(p: dict[str, Any]) -> str | None:
    """La famille de la question de vente qui attend sa réponse (``None`` : aucune)."""
    proposee = p.get("proposition_en_plus")
    return proposee.get("famille") if isinstance(proposee, dict) else None


# --------------------------------------------------------------------------- la trace (INV-55) : jamais un appel cassé


async def tracer_la_proposition(source: Source, appel_id: str | None, famille: str, geste: str, proposee: list[dict[str, Any]], sous_total: int) -> None:
    """F13 « toute proposition enregistrée » : la question posée est notée pour la mesure du portail (``resto_vente_proposee``). Ne casse jamais l'appel."""
    try:
        await source.noter_une_vente_proposee(appel_id, famille, geste, proposee, sous_total)
    except Exception as erreur:  # une trace de mesure ne défait jamais la réponse à l'appelant, mais elle se voit
        logging.error(f"[.mark] Upsell proposal not traced ({type(erreur).__name__})")


async def tracer_la_reponse(source: Source, appel_id: str | None, famille: str | None, reponse: str, montant: int) -> None:
    """La réponse à la question de vente, notée pour la mesure. Ne casse jamais l'appel."""
    if not famille:
        return
    try:
        await source.noter_la_reponse_a_la_vente(appel_id, famille, reponse, montant)
    except Exception as erreur:  # une trace de mesure ne défait jamais la réponse à l'appelant, mais elle se voit
        logging.error(f"[.mark] Upsell answer not traced ({type(erreur).__name__})")


async def repondre_non(source: Source, p: dict[str, Any], famille: str | None, appel_id: str | None) -> None:
    """La question de vente fermée sans rien ajouter (« non », DC3, client pressé) : notée « non », montant 0, dans l'appel et dans la trace."""
    if noter_la_reponse(p, famille, "non", 0):
        await tracer_la_reponse(source, appel_id, famille, "non", 0)


async def repondre_par_l_ajout(source: Source, p: dict[str, Any], regles: Reglages, famille: str | None, avant: int | None, pris: bool,
                               appel_id: str | None) -> None:
    """C21 : la fiche qui ferme la question de vente sans « oui » a pris d'autres articles par ``ajouter`` : la réponse est ``autre_article``, son montant la
    somme des lignes prises dans cette fiche (lue au chiffrage, piège 6) ; rien de pris : « non », comme DC3."""
    if not pris:
        await repondre_non(source, p, famille, appel_id)
        return
    apres = await sous_total_du_panier(source, p, regles)
    montant = max(apres - avant, 0) if apres is not None and avant is not None else 0
    if noter_la_reponse(p, famille, "autre_article", montant):
        await tracer_la_reponse(source, appel_id, famille, "autre_article", montant)


# --------------------------------------------------------------------------- la proposition


def _peut_parler_d_offre(p: dict[str, Any], regles: Reglages, ref: str | None = None) -> bool:
    """T-08 : une offre se dit au plus ``mentions_de_remise`` fois par appel, jamais après un refus ; une offre déjà dite peut être suivie (« laquelle voulez-vous ? »)."""
    if p.get("remise_refusee"):
        return False
    return (ref is not None and J.deja_dit(p, cle_de_la_remise(ref))) or p.get("mentions_de_remise", 0) < regles.mentions_de_remise


def _au_panier(p: dict[str, Any], ref: Any) -> bool:
    return any(l.get("ref") == ref for l in p.get("lignes") or [])


def _refuses_au_conseil(p: dict[str, Any]) -> set[str]:
    """C26 : les plats conseillés dans l'appel (leur clé au journal) qui ne sont pas au panier : jamais une idée (la source les écarte avant de compter les idées)."""
    return {ref for ref in J.refs_du_conseil(p) if not _au_panier(p, ref)}


def _refuses_a_la_vente(p: dict[str, Any]) -> set[str]:
    """Q-N24 (99-a-valider) : les articles d'une question de vente à laquelle le client a répondu « non » (et qu'il n'a pas pris par ailleurs) ne sont plus jamais
    reproposés de l'appel, quelle que soit la famille (boisson, offre, fin) ; une autre boisson reste possible."""
    refs = {r for v in (p.get("ventes") or {}).values() if isinstance(v, dict) and v.get("reponse") == "non" for r in v.get("refs") or []}
    return {r for r in refs if not _au_panier(p, r)}


def _idees_permises(p: dict[str, Any], idees: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """C26, par prudence (une source qui ne les écarterait pas) : un plat refusé au conseil n'est jamais une idée."""
    refuses = _refuses_au_conseil(p)
    return [i for i in idees if i.get("ref") not in refuses]


def _premier_trou(p: dict[str, Any], regles: Reglages, trous: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Le premier trou (dans l'ordre que donne la source) dont la famille est libre (une question par famille et par appel) et qui garde une idée ; une offre
    dont on ne peut plus parler (T-08) est passée."""
    for trou in trous:
        if not famille_libre(p, regles, trou.get("famille")):
            continue
        if trou.get("offre") and not _peut_parler_d_offre(p, regles, trou["offre"].get("ref")):
            continue
        idees = _idees_permises(p, trou.get("idees") or [])
        if idees:
            return {**trou, "idees": idees}
    return None


def _cibles(p: dict[str, Any], rangs: list[int]) -> list[int]:
    """Les numéros de ligne du panier (``n``) des lignes visées, données par leur rang dans les lignes chiffrées (celles qui sont prêtes, dans l'ordre)."""
    pretes = P.lignes_pretes(p)
    return [pretes[r - 1]["n"] for r in rangs if isinstance(r, int) and 0 < r <= len(pretes)]


def _faits_de_la_vente(trou: dict[str, Any]) -> dict[str, Any]:
    """Ce que le modèle voit de la question (§ 4.2) : la famille, le geste, les idées (nom, phrase, du moment ; jamais leur prix, C18), sur l'une des lignes."""
    vente = {"famille": trou["famille"], "geste": trou["geste"], "sur_l_une_des": bool(trou.get("sur_l_une_des")),
             "idees": [{"nom": i["nom"], "phrase": i.get("phrase"), "du_moment": bool(i.get("du_moment"))} for i in trou["idees"]]}
    if trou.get("offre"):
        vente["offre"] = trou["offre"].get("nom")  # l'offre qui rend l'idée offerte : le modèle le dit (offert), sans prix
    vente.update(trou.get("faits") or {})  # L4-8 (C18) : le manque pour la livraison offerte, en lettres, le seul montant poussé sans demande
    return vente


async def proposer_un_article_en_plus(source: Source, p: dict[str, Any], regles: Reglages, chiffre: Resultat | None = None, *, tot: bool = False,
                                      appel_id: str | None = None) -> Resultat | None:
    """L4-7 (fiche de la vente additionnelle, lot 2 ; F13) : la question de vente du moment. ``tot`` : juste après un article (``quand="article"``) ; sinon la
    fin. La source donne les trous du panier dans l'ordre du métier (``trous_de_vente``, la seule source des trous) ; le premier dont la famille est libre
    (une question par famille et par appel, jamais après un refus sec, une allergie, une commande enregistrée ou reprise : ``famille_libre``) est posé :
    la famille est consommée, la question tracée. Le code décide quoi et quand ; le modèle pose la question avec ses mots, d'après ``faits.vente`` ; le prix
    d'une idée unique est un fait de la question, dit seulement si la personne le demande ; plusieurs idées : aucun prix (C18). ``None`` : rien à proposer."""
    if not (famille_libre(p, regles, COMPLETER) or famille_libre(p, regles, PROPOSER)) or not P.lignes_pretes(p) or P.a_completer(p):
        return None
    if chiffre is None:
        chiffre = await chiffrer_le_panier(source, p, regles)
    if _bloque_l_ajout(chiffre):
        return None  # sous le minimum de la zone, on propose quand même (le minimum se juge à la fin, lot 17)
    lignes = chiffre.faits.get("lignes") or []
    trous = await source.trous_de_vente(p["mode"], lignes, ARTICLE if tot else FIN, servi_le=_servi_le(p), avec_offre=_peut_parler_d_offre(p, regles),
                                       exclues=_refuses_au_conseil(p) | _refuses_a_la_vente(p), faits_du_chiffre=chiffre.faits)  # L4-8 : le minimum, le manque de gratuité, la taille se lisent au chiffrage
    trou = _premier_trou(p, regles, trous)
    if trou is None:
        return None
    offerte = trou["geste"] == "offre" and all(i.get("offerte") for i in trou["idees"])  # Q-N14 : une offre presque atteinte propose des articles payants
    if trou["geste"] == "offre" and J.une_fois(p, cle_de_la_remise(trou["offre"]["ref"])):
        p["mentions_de_remise"] = p.get("mentions_de_remise", 0) + 1
    idees = [{"ref": i.get("ref"), "nom": i["nom"], "code": i.get("code"), "prix": None if offerte else i.get("prix"), "offerte": offerte,
              **({"composition": i["composition"]} if i.get("composition") else {}),
              **({"article": i["article"], "variante": i["variante"], "quantite": i.get("quantite", 1)} if i.get("variante") else {})} for i in trou["idees"]]  # la taille : de quoi remplacer la ligne
    p["proposition_en_plus"] = {"famille": trou["famille"], "geste": trou["geste"], "quand": trou.get("quand"), "idees": idees,
                                "cibles": _cibles(p, trou.get("cibles") or []), "sur_l_une_des": bool(trou.get("sur_l_une_des")), "offre": trou.get("offre"),
                                "lignes_avant": P.quantites(p)}
    sous_total = int(chiffre.faits.get("sous_total") or 0)
    noter_la_famille(p, trou["famille"], trou["geste"], [i["ref"] for i in idees if i.get("ref") is not None], sous_total)
    await tracer_la_proposition(source, appel_id, trou["famille"], trou["geste"], [{"ref": i["ref"], "nom": i["nom"]} for i in idees], sous_total)
    return _r("INCOMPLETE", {"vente": _faits_de_la_vente(trou)}, "", "vente_en_plus")  # C7 B5 : la proposition est un fait ; le modèle la pose


async def idees_pour_combler(source: Source, p: dict[str, Any], regles: Reglages, chiffre: Resultat, *, appel_id: str | None = None) -> list[dict[str, Any]] | None:
    """L4-8 (E22, C20) : sous le minimum de la zone, deux idées au plus pour le combler (une boisson puis un dessert, Q-N17), rendues comme un fait de la réponse
    du minimum (``idees_pour_combler``, jamais une phrase). La famille *proposer* est consommée et la proposition tracée ; AUCUNE question n'est ouverte : la suite
    du minimum (emporter, ajouter, renoncer) reste celle de la porte. ``None`` : rien à proposer (vente éteinte, famille déjà posée, allergie, carte sans idée)."""
    if not famille_libre(p, regles, PROPOSER) or not P.lignes_pretes(p):
        return None
    trous = await source.trous_de_vente(p["mode"], chiffre.faits.get("lignes") or [], FIN, servi_le=_servi_le(p), avec_offre=False, exclues=_refuses_au_conseil(p) | _refuses_a_la_vente(p),
                                       faits_du_chiffre=chiffre.faits)
    trou = _premier_trou(p, regles, [t for t in trous if t["geste"] == "minimum"])
    if trou is None:
        return None
    sous_total = int(chiffre.faits.get("sous_total") or 0)
    noter_la_famille(p, trou["famille"], trou["geste"], [i["ref"] for i in trou["idees"] if i.get("ref") is not None], sous_total)
    await tracer_la_proposition(source, appel_id, trou["famille"], trou["geste"], [{"ref": i["ref"], "nom": i["nom"]} for i in trou["idees"]], sous_total)
    return [{"nom": i["nom"], "phrase": i.get("phrase"), "du_moment": bool(i.get("du_moment"))} for i in trou["idees"]]


async def noter_l_idee_du_minimum_prise(source: Source, p: dict[str, Any], regles: Reglages, chiffre: Resultat, appel_id: str | None) -> None:
    """INV-55 (L4-8) : ``idees_pour_combler`` n'ouvre aucune question, donc aucune réponse ne la ferme : quand un article cité par ces idées est au panier depuis, la
    vente du minimum est notée « oui » (état et trace), le montant lu au chiffrage (sous-total d'après moins celui d'avant). Sans cela, rien : le refus ou la fin sans
    l'idée se notent à l'enregistrement (``lier_a_la_commande``)."""
    vente = (p.get("ventes") or {}).get(PROPOSER)
    if not isinstance(vente, dict) or vente.get("geste") != "minimum" or vente.get("reponse") is not None or not vente.get("refs"):
        return
    if not any(l.get("ref") in vente["refs"] for l in p.get("lignes") or []):
        return
    montant = max(int(chiffre.faits.get("sous_total") or 0) - int(vente.get("sous_total_avant") or 0), 0)
    if noter_la_reponse(p, PROPOSER, "oui", montant):
        await tracer_la_reponse(source, appel_id, PROPOSER, "oui", montant)


async def avec_les_idees_du_minimum(source: Source, p: dict[str, Any], regles: Reglages, chiffre: Resultat, appel_id: str | None) -> Resultat:
    """L4-8 : sous le minimum, le chiffrage gagne ``idees_pour_combler`` (un fait de plus, aucune question ouverte) ; sinon il reste tel quel."""
    if chiffre.statut != "MINIMUM_NON_ATTEINT":
        return chiffre
    idees = await idees_pour_combler(source, p, regles, chiffre, appel_id=appel_id)
    return Resultat(chiffre.statut, {**chiffre.faits, "idees_pour_combler": idees}, chiffre.suggestion, chiffre.manque) if idees else chiffre


async def sous_total_du_panier(source: Source, p: dict[str, Any], regles: Reglages) -> int | None:
    """Le sous-total chiffré du panier (``None`` : le chiffrage ne le dit pas)."""
    valeur = (await chiffrer_le_panier(source, p, regles)).faits.get("sous_total")
    return int(valeur) if isinstance(valeur, int) else None


async def _montant_ajoute(source: Source, p: dict[str, Any], regles: Reglages, avant: int | None, idee: dict[str, Any] | None) -> int:
    """C22 : ce que la réponse a ajouté, lu au chiffrage (piège 6) : la différence des sous-totaux ; une idée offerte : 0. Une formule dont une étape reste à
    choisir n'est pas encore chiffrée : la ligne qu'elle remplace est déjà sortie du sous-total, son prix (celui de la carte, gardé dans l'idée) s'y ajoute."""
    if idee is not None and idee.get("offerte"):
        return 0
    apres = await sous_total_du_panier(source, p, regles)
    if avant is None or apres is None:
        return int((idee or {}).get("prix") or 0)
    en_attente = idee is not None and idee.get("composition") and any(l.get("ref") == idee.get("ref") for l in P.a_completer(p))
    return max(apres - avant + (int(idee.get("prix") or 0) if en_attente else 0), 0)


def _idee_dite(idees: list[dict[str, Any]], mots: list[str]) -> dict[str, Any] | None:
    """L'idée que la réponse nomme (``recherche_liste.normaliser``) : le nom exact d'abord, sinon une seule idée qui contient le mot dit ; deux possibles :
    aucune (jamais deviné)."""
    normes = [n for n in (recherche_liste.normaliser(m) for m in mots) if n]
    for egal in (True, False):
        trouvees = [i for i in idees if any(n == recherche_liste.normaliser(i["nom"]) if egal else (n in recherche_liste.normaliser(i["nom"])) for n in normes)]
        if len(trouvees) == 1:
            return trouvees[0]
    return None


def _ligne_dite(p: dict[str, Any], cibles: list[int], mots: list[str]) -> int | None:
    """La ligne visée qu'une réponse nomme (« sur la regina »), parmi les cibles d'un supplément ; une seule cible : elle ; sinon ``None``."""
    if len(cibles) == 1:
        return cibles[0]
    normes = [n for n in (recherche_liste.normaliser(m) for m in mots) if n]
    dites = [l["n"] for l in p["lignes"] if l.get("n") in cibles and any(n in recherche_liste.normaliser(str(l.get("nom") or "")) for n in normes)]
    return dites[0] if len(dites) == 1 else None


async def _prendre_la_formule(source: Source, p: dict[str, Any], regles: Reglages, idee: dict[str, Any], cible: int | None) -> Resultat:
    """C12 : la formule est prise avec le produit déjà placé (sa composition), PUIS la ligne qu'elle remplace est retirée ; si la formule n'est pas prise,
    rien n'est retiré (une commande jamais faussée). Ses autres étapes se posent par la question d'étape existante."""
    from api.services.commande.moteur.articles import CLE_REF_CHOISIE, ajouter_un_article, retirer

    deja = P.quantites(p)
    r = await ajouter_un_article(source, p, regles, {"article": idee["nom"], "quantite": 1, "composition": [idee["composition"]], CLE_REF_CHOISIE: idee.get("ref")})
    if not P.lignes_prises_depuis(p, deja):  # audit 1 de L4-7 : la formule identique à un menu déjà là s'y ajoute (une ligne plus nombreuse) : elle est prise aussi
        return r
    if cible is not None:
        await retirer(source, p, regles, ligne=str(cible))
    return r


async def _prendre_la_taille(source: Source, p: dict[str, Any], regles: Reglages, idee: dict[str, Any], cible: int | None) -> Resultat:
    """C17 (L4-8, Q-N17) : la taille acceptée REMPLACE la ligne, avec sa quantité, ses suppléments (choix), ses retraits et sa note (coordinateur, 05/12), jamais un
    article de plus ; si la nouvelle ligne n'est pas prise, ou ne peut pas garder ce que la personne avait demandé, rien n'est retiré (une commande jamais faussée)."""
    from api.services.commande.moteur.articles import _un_article, modifier, retirer

    ligne = next((l for l in p["lignes"] if l.get("n") == cible), None)
    deja = P.quantites(p)
    r = await _un_article(source, p, regles, int((ligne or {}).get("quantite") or 1), idee["article"], variante=idee["variante"], ref=idee.get("ref"))
    prises = P.lignes_prises_depuis(p, deja)
    if ligne is None or not prises:
        return r
    neuve = _ligne_nee_de_la_taille(p, deja, prises[0])
    if neuve is None:
        return r
    deja_la = {c.get("option_code") for c in neuve.get("choix") or []}
    a_garder = [c for c in ligne.get("choix") or [] if c.get("option_code") not in deja_la and c.get("nom")]
    if a_garder:
        texte = ", ".join(f"{c['quantite']} {c['nom']}" if int(c.get("quantite") or 1) > 1 else str(c["nom"]) for c in a_garder)
        r = await modifier(source, p, regles, ligne=str(neuve["n"]), choix=texte)
        tenue = next((l for l in p["lignes"] if l.get("n") == neuve["n"]), {})
        if not {c.get("option_code") for c in a_garder} <= {c.get("option_code") for c in tenue.get("choix") or []}:
            await retirer(source, p, regles, ligne=str(neuve["n"]))  # la taille ne garde pas le supplément : la ligne d'avant reste, rien n'est faussé
            return r
    neuve = next((l for l in p["lignes"] if l.get("n") == neuve["n"]), neuve)
    neuve["retires"] = list(dict.fromkeys([*(neuve.get("retires") or []), *(ligne.get("retires") or [])]))
    if ligne.get("note") and not neuve.get("note"):
        neuve["note"] = ligne["note"]
    if ligne.get("offerte_dite"):
        neuve["offerte_dite"] = True  # le cadeau dit au client reste dit ; la remise se recalcule par le panier
    _refondre_la_ligne_identique(p, neuve)
    await retirer(source, p, regles, ligne=str(cible))
    return r


def _ligne_nee_de_la_taille(p: dict[str, Any], avant: dict[str, int], prise: dict[str, Any]) -> dict[str, Any] | None:
    """La ligne que la taille vient de poser, jamais « la dernière du panier » : une ligne neuve est elle-même ; une ligne identique déjà là (``_fusionner`` : la Mega
    nature d'avant) a grossi de la quantité posée : cette part en est DÉTACHÉE en une ligne à elle, que la suite complète (suppléments, retraits, note) sans toucher
    la ligne d'avant. ``None`` : rien de reconnu."""
    if str(prise.get("n")) not in avant:
        return prise
    posee = int(prise.get("quantite") or 0) - int(avant[str(prise["n"])])
    if posee <= 0:
        return None
    neuve = copy.deepcopy(prise)
    neuve["n"], neuve["quantite"] = 0, posee
    neuve.pop("offerte_dite", None)  # la part née de la taille n'est pas offerte : seule la ligne d'avant l'était
    prise["quantite"] = int(avant[str(prise["n"])])
    p["lignes"].append(neuve)
    P.numeroter_les_lignes(p)
    return neuve


def _refondre_la_ligne_identique(p: dict[str, Any], neuve: dict[str, Any]) -> None:
    """La ligne née de la taille, une fois complétée, redevient identique à une ligne prête du panier (la Mega jambon déjà là) : elle s'y ajoute, comme à tout ajout."""
    from api.services.commande.moteur.articles import _fusionner

    rang = next((i for i, l in enumerate(p["lignes"]) if l is neuve), None)
    if rang is None:
        return
    p["lignes"].pop(rang)
    if not _fusionner(p, neuve):
        p["lignes"].insert(rang, neuve)


async def _faire(source: Source, p: dict[str, Any], regles: Reglages, proposee: dict[str, Any], idee: dict[str, Any], mots: list[str]) -> Resultat:
    """Le geste de l'idée acceptée : la formule remplace la ligne, le supplément s'ajoute à sa ligne, les autres sont un article de plus."""
    from api.services.commande.moteur.articles import modifier

    cibles = list(proposee.get("cibles") or [])
    if proposee.get("geste") == "formule":
        return await _prendre_la_formule(source, p, regles, idee, cibles[0] if cibles else None)
    if proposee.get("geste") == "taille":
        return await _prendre_la_taille(source, p, regles, idee, cibles[0] if cibles else None)
    if proposee.get("geste") == "supplement":
        ligne = _ligne_dite(p, cibles, [m for m in mots if recherche_liste.normaliser(m) != recherche_liste.normaliser(idee["nom"])])
        if ligne is None:
            noms = [str(l.get("nom")) for l in p["lignes"] if l.get("n") in cibles]
            return _r("OK", {"rien_ajoute": True, "lignes_possibles": noms})  # C15 : plusieurs lignes, aucune nommée : la question reste, le modèle demande laquelle
        return await modifier(source, p, regles, ligne=str(ligne), choix=idee["nom"])
    return await _un_article(source, p, regles, 1, idee["nom"], ref=idee.get("ref"))


def _question_a_garder(r: Resultat) -> bool:
    """La réponse n'a rien pris et demande de préciser (une idée parmi plusieurs, une ligne parmi plusieurs) : la question reste posée."""
    faits = r.faits or {}
    return r.statut == "OK" and bool(faits.get("rien_ajoute")) and ("a_preciser" in faits or "lignes_possibles" in faits)


async def _accepter(source: Source, p: dict[str, Any], regles: Reglages, proposee: dict[str, Any], mots: list[str], appel_id: str | None) -> Resultat:
    """« Oui » : l'idée nommée (ou l'unique idée) est prise ; « oui, mais plutôt X » (X un article du catalogue hors des idées) prend X à sa place (C21 :
    ``autre_article``). Plusieurs idées et aucune nommée : rien n'est pris, la question reste (C13). La réponse est notée avec le montant ajouté (C22)."""
    idees = list(proposee.get("idees") or [])
    idee, reponse = _idee_dite(idees, mots), "oui"
    avant = await sous_total_du_panier(source, p, regles)
    if idee is None and mots and proposee.get("geste") != "supplement":
        autre = await chercher_l_article(source, ", ".join(mots), regles)
        if autre.statut == "RETENU" and not any(i.get("ref") == (autre.faits or {}).get("retenu") for i in idees):
            r = await _un_article(source, p, regles, 1, ", ".join(mots))
            return await _noter_et_rendre(source, p, regles, proposee, r, "autre_article", avant, None, appel_id)
    if idee is None and len(idees) == 1:
        idee = idees[0]
    if idee is None:
        return _r("OK", {"rien_ajoute": True, "a_preciser": True})  # Q-N22 (les idées restent dans la question posée, jamais dans les faits) ; C13 : « oui » seul à plusieurs idées : la question reste, le modèle demande laquelle
    deja = {l.get("n") for l in p["lignes"]}
    r = await _faire(source, p, regles, proposee, idee, mots)
    if _question_a_garder(r):
        return r
    if idee.get("offerte") and r.statut == "OK":
        # L06-41 (``banc-b2/guichet_candidat.py`` ``libelle``) : la ligne née de l'offre acceptée se relit « offerte » (le chiffrage, lui, reste celui de la remise) ;
        # une ligne qui existait déjà et qui gagne un de plus n'est pas marquée
        for l in p["lignes"]:
            if l.get("n") not in deja:
                l["offerte_dite"] = True
    return await _noter_et_rendre(source, p, regles, proposee, r, reponse, avant, idee, appel_id)


async def _noter_et_rendre(source: Source, p: dict[str, Any], regles: Reglages, proposee: dict[str, Any], r: Resultat, reponse: str, avant: int | None,
                           idee: dict[str, Any] | None, appel_id: str | None) -> Resultat:
    """La réponse notée (état de la vente et trace) avec le montant lu au chiffrage, puis l'état du panier (une étape de formule à choisir est sa question)."""
    if r.statut not in ("OK", "CHOIX_OBLIGATOIRE"):
        return r
    montant = await _montant_ajoute(source, p, regles, avant, idee)
    if noter_la_reponse(p, proposee.get("famille"), reponse, montant):
        await tracer_la_reponse(source, appel_id, proposee.get("famille"), reponse, montant)
    return await etat_apres_ajout(source, p, regles, dict(r.faits or {}))


async def repondre_a_la_proposition(source: Source, p: dict[str, Any], regles: Reglages, appelant: Appelant, sens: str | None,
                                    variante: str | None = None, valeurs: list[str] | None = None) -> Resultat:
    """La réponse à la question de vente. ``accepte`` prend l'idée nommée (``valeurs``, ou ``variante``) ou l'unique idée : la formule remplace sa ligne,
    le supplément s'ajoute à la sienne, le reste est un article de plus ; un mot qui n'est ni une idée ni un article du catalogue (« oui ») n'est jamais lu
    comme un article. Plusieurs idées (ou plusieurs lignes) et rien de nommé : rien n'est pris et la question reste posée (``proposition_en_plus`` remis).
    ``refuse`` : rien n'est ajouté, noté « non » (un refus neutre ne coupe que sa famille, V-1). La question posée juste après un article laisse la commande
    continuer ; celle de la fin mène à la suite de la fin."""
    from api.services.commande.moteur.enregistrement import finaliser  # cycle voulu : enregistrement appelle proposition aussi, l'import se fait à l'appel

    proposee = p.pop("proposition_en_plus", None) or {}
    tot = bool(proposee.get("tot"))  # n° 46 bis : le moment de la proposition est dans la proposition
    mots = [str(v).strip() for v in (valeurs if valeurs is not None else ([variante] if variante else [])) if str(v).strip()]
    r = _r("OK", {"rien_ajoute": True})
    if sens == "accepte" and proposee:
        r = await _accepter(source, p, regles, proposee, mots, appelant.appel_id)
        if _question_a_garder(r):
            p["proposition_en_plus"] = proposee  # la question reste posée avec ses idées (registre : sa condition tient)
            return avec_le_panier(r, p)
    elif sens == "refuse":
        await repondre_non(source, p, proposee.get("famille"), appelant.appel_id)
    if tot or r.statut not in ("OK",) or r.manque:
        return avec_le_panier(r, p)
    return await finaliser(source, p, regles, appelant)
