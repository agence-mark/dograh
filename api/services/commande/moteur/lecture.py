"""[.mark] Moteur de la commande : la lecture : voir la carte et la commande, remises, composition et signalements d'un article, retrouver une commande.

Le moteur est découpé par sujet (``moteur/__init__.py`` garde tous les noms publics) ; les gestes sont ceux de l'ancien ``moteur.py``, inchangés.
"""

from __future__ import annotations

import copy
from typing import Any
from loguru import logger

from api.services.commande import panier as P
from api.services.commande.resultat import Resultat
from api.services.commande.source import Source
from api.services.actions_communes import journal_du_dit as J
from api.services.actions_communes import phrases_d_information as INFO
from api.services.commande.moteur.socle import Reglages, avec_le_panier, _r, cle_de_la_remise, remise_dite
from api.services.mots_dits import montant_en_lettres
from api.services.commande.moteur.prealables import _servi_le, chiffrer_le_panier
from api.services.commande.moteur.articles import _minimum_non_atteint
from api.services.commande.moteur.socle import CLE_STATUT_LU, Appelant, etat_dit, rubriques_retenues


async def voir_la_carte(source: Source, p: dict[str, Any], regles: Reglages, rubrique: str | None = None) -> Resultat:
    """``lire`` avec ``sujet: carte`` sans article (E16, ART3) : les rubriques de la carte et le texte du jour de chaque produit du moment, tel que saisi ; un texte absent est dit
    non renseigné (``renseigne`` faux, jamais inventé). C7 B5 (Evan 25/11 8 h 45) : aucun texte au retour, le modèle dit le texte du jour ou qu'il ne peut pas le confirmer.
    Lot 9b (E9b-3) : la case ``rubrique`` garde ses seules rubriques ; une valeur inconnue rend toute la carte et ``rubrique_inconnue``."""
    carte = await source.carte_a_lire(p.get("mode") or "emporter")
    retenues, inconnue = rubriques_retenues(rubrique, (r.get("nom") for r in carte.get("rubriques") or []))
    if retenues:
        rubriques = [r for r in carte.get("rubriques") or [] if r.get("nom") in retenues]
        dedans = {n for r in rubriques for n in r.get("articles") or []}
        carte = {**carte, "rubriques": rubriques, **({"du_moment": [d for d in carte["du_moment"] if d.get("article") in dedans]} if carte.get("du_moment") else {})}
        if not any(r.get("coeurs") or r.get("meilleures_ventes") for r in rubriques):  # CO-10 : sans plat mis en avant dans la rubrique lue, la consigne tombe
            carte = {k: v for k, v in carte.items() if k != "a_faire"}
    if inconnue:
        carte = {**carte, "rubrique_inconnue": True}
    noms = [n for r in carte.get("rubriques") or [] for n in r.get("articles") or []]
    # Q8 : la liste complète reste dans les faits, le modèle en dit quelques-uns ; CO-10 : la consigne « mettre en avant » de la source est jointe à celle-ci, jamais écrasée (piège 25)
    consignes = [c for c in (carte.get("a_faire"), INFO.consigne_si_liste(noms).get("a_faire")) if c]
    carte = {**{k: v for k, v in carte.items() if k != "a_faire"}, **({"a_faire": " ; ".join(consignes)} if consignes else {})}
    return avec_le_panier(_r("OK", carte, ""), p)


async def voir_commande(source: Source, p: dict[str, Any], regles: Reglages) -> Resultat:
    """Le panier tel que le code le tient : lignes numérotées, prix, frais, total. Rien d'autre n'est jamais « le total »."""
    if not p["lignes"]:
        faits = {"lignes": [], "total": 0, "vide": True}
        return avec_le_panier(_r("OK", faits, ""), p)
    chiffre = await chiffrer_le_panier(source, p, regles)
    minimum = _minimum_non_atteint(chiffre)  # M27 : sous le minimum de la zone, le panier se lit quand même ; on dit ce qui manque
    if minimum is not None:
        sans_zone = copy.deepcopy(p)
        sans_zone["zone"] = None
        chiffre = await chiffrer_le_panier(source, sans_zone, regles)
    if chiffre.statut != "OK":
        return avec_le_panier(chiffre, p)
    calculees = {l["n"]: c for l, c in zip(P.lignes_pretes(p), chiffre.faits.get("lignes", []))}
    lignes = []
    for l in p["lignes"]:
        calculee = calculees.get(l["n"])
        lignes.append(
            {
                "n": l["n"], "nom": l["nom"], "quantite": P.pieces(l), "prix_unitaire": calculee["prix_unitaire"] if calculee else None,
                "choix": [c["nom"] for c in l["choix"] if c.get("nom")], "retires": list(l["retires"]), "note": l.get("note"),
                "a_completer": l["attente"]["nom"] if l.get("attente") else None,
            }
        )
    en_attente = P.a_completer(p)
    total = None if en_attente or minimum is not None else chiffre.faits["total"]
    remises = chiffre.faits.get("remises") or []
    offerte = bool(chiffre.faits.get("livraison_offerte")) and total is not None  # lot 14 (OFF4) : un fait (la livraison est offerte), que le modèle dit (C6 n° 11)
    faits = {
        "lignes": lignes, "sous_total": chiffre.faits["sous_total"], "frais": chiffre.faits["frais"], "total": total,
        "remises": [{"nom": r["nom"], "montant": r["montant"]} for r in remises], "total_remises": chiffre.faits.get("total_remises", 0),
        "offerts": chiffre.faits.get("offerts") or [], **({"livraison_offerte": True} if offerte else {}),
        **({"minimum_non_atteint": minimum} if minimum is not None else {}),
        **({"frais_inconnus": True} if chiffre.faits.get("frais_inconnus") else {}),  # DC-1 : des frais non saisis sont inconnus, le total est hors frais (jamais « gratuits »)
    }
    return avec_le_panier(_r("OK", faits, ""), p, total=total)


async def _noter_dite(source: Source, ref: str, appel_id: str | None) -> None:
    """M38 : une offre rendue à dire est comptée « dite » (une fois par appel). Ne casse jamais l'appel."""
    try:
        await source.noter_une_offre_dite(ref, appel_id)
    except Exception as erreur:  # noqa: BLE001 -- un compteur d'écran ne défait jamais la réponse à l'appelant
        logger.warning(f"[.mark] Offer said not counted: {type(erreur).__name__}")


async def remises_disponibles(
    source: Source, p: dict[str, Any], regles: Reglages, *, demande: bool = False, presse: bool = False, refus: bool = False, appel_id: str | None = None
) -> Resultat:
    """Ce que l'agent peut dire des remises, et QUAND. Le code compte, le modèle dit.

    - ``demande`` (l'appelant demande « qu'est-ce que vous avez ») : on répond toujours, par les remises valables maintenant ;
    - sinon c'est l'initiative de l'agent, au plus ``regles.mentions_de_remise`` fois par appel, jamais à un appelant ``presse`` ni à celui
      qui a dit non (``refus``, retenu pour tout l'appel) ; une remise déjà dite n'est pas redite ;
    - ce qui vaut la peine d'être dit : une remise qui s'APPLIQUE au panier, ou un seuil de panier presque atteint (à moins de 30 %).
    ``faits.a_dire`` est faux quand il n'y a rien à dire (avec ``raison``) : l'agent se tait, il n'invente rien."""
    p.setdefault("mentions_de_remise", 0)
    if refus:
        p["remise_refusee"] = True
    servi_le = _servi_le(p)  # I1 (audit C2) : les offres dites sont celles de l'heure voulue
    en_cours = await (source.remises_en_cours(servi_le=servi_le) if servi_le else source.remises_en_cours())
    chiffre = await chiffrer_le_panier(source, p, regles) if p["lignes"] and p["mode"] and not P.a_completer(p) else None
    appliquees = (chiffre.faits.get("remises") or []) if chiffre is not None and chiffre.statut == "OK" else []
    if demande:
        if not en_cours:
            faits = {"a_dire": False, "raison": "aucune", "remises": []}
            return avec_le_panier(_r("OK", faits, ""), p)
        dites = [{"nom": r["nom"], "phrase": r["phrase"]} for r in en_cours]
        for r in en_cours:
            await _noter_dite(source, r["ref"], appel_id)
        faits = {"a_dire": True, "remises": dites, "appliquees": [r["nom"] for r in appliquees]}
        return avec_le_panier(_r("OK", faits, ""), p)
    if p.get("remise_refusee"):
        return avec_le_panier(_r("OK", {"a_dire": False, "raison": "refusee"}), p)
    if presse:
        p["presse"] = True  # retenu pour tout l'appel : la relecture non plus ne cite aucune offre
        return avec_le_panier(_r("OK", {"a_dire": False, "raison": "presse"}), p)
    if p["mentions_de_remise"] >= regles.mentions_de_remise:
        return avec_le_panier(_r("OK", {"a_dire": False, "raison": "deja_dite"}), p)
    for r in appliquees:
        if J.une_fois(p, cle_de_la_remise(r["ref"])):
            p["mentions_de_remise"] += 1
            await _noter_dite(source, r["ref"], appel_id)
            # C7 B5 : la remise est un fait (son montant aussi en lettres, le texte du restaurant s'il en a un), le modèle la dit
            return avec_le_panier(_r("OK", {"a_dire": True, "moment": "appliquee", "remise": remise_dite(r)}, ""), p)
    # M25 : une offre « X achetés, Y offerts d'une autre sorte » ATTEINTE ou presque, même sans l'article offert au panier.
    offres = []
    if chiffre is not None and chiffre.statut == "OK":
        offres = await source.offres_a_portee(p["mode"], chiffre.faits.get("lignes") or [])
    for o in offres:
        if J.deja_dit(p, cle_de_la_remise(o["ref"])):
            continue
        if o["etat"] == "atteinte" and o.get("proposition"):
            p["mentions_de_remise"] += 1
            J.noter(p, cle_de_la_remise(o["ref"]))
            await _noter_dite(source, o["ref"], appel_id)
            faits = {"a_dire": True, "moment": "offre_atteinte", "remise": {"nom": o["nom"], "phrase": o.get("phrase"), "choix": o["choix"], "prix": o["proposition"]["prix"]}}
            return avec_le_panier(_r("OK", faits, ""), p)
        if o["etat"] == "presque":
            p["mentions_de_remise"] += 1
            J.noter(p, cle_de_la_remise(o["ref"]))
            await _noter_dite(source, o["ref"], appel_id)
            faits = {"a_dire": True, "moment": "offre_presque_atteinte", "remise": {"nom": o["nom"], "manque_articles": o["manque"]}}
            return avec_le_panier(_r("OK", faits, ""), p)
    sous_total = chiffre.faits["sous_total"] if chiffre is not None and chiffre.statut == "OK" else 0
    for r in en_cours:
        minimum = r.get("minimum")
        if minimum and not J.deja_dit(p, cle_de_la_remise(r["ref"])) and sous_total and minimum * 7 // 10 <= sous_total < minimum:
            p["mentions_de_remise"] += 1
            J.noter(p, cle_de_la_remise(r["ref"]))
            await _noter_dite(source, r["ref"], appel_id)
            reste = minimum - sous_total
            faits = {"a_dire": True, "moment": "seuil_presque_atteint", "remise": {"nom": r["nom"], "manque": reste, "manque_dit": montant_en_lettres(reste)}}  # C7 B5 : aussi en lettres
            return avec_le_panier(_r("OK", faits, ""), p)
    return avec_le_panier(_r("OK", {"a_dire": False, "raison": "rien_a_dire"}), p)



async def retrouver_commande(source: Source, p: dict[str, Any], regles: Reglages, appelant: "Appelant", numero: str | None = None, *,
                             demande: dict[str, Any] | None = None, essais: int = 0, transfert_regle: bool = False, departages: int = 0) -> Resultat:
    """Retrouve une commande du jour : par son numéro (``numero``, court ou long), sinon par le numéro qui s'affiche. Le statut est LU dans le classeur,
    jamais deviné. À l'appelant on ne dit que « enregistrée » et l'heure (E-36) : les étapes de la préparation servent le suivi, pas l'appel. Une commande
    annulée ou qui n'est pas passée est dite telle quelle ; plusieurs commandes : on demande laquelle. Aucune plainte ici : le passage de main est celui de l'équipe.
    C7 B4 : le modèle dit tout cela d'après les faits (``etat`` fermé, son heure, les candidats), aucun texte de secours ; E-36 : le statut lu (``statut_lu``) reste au code.
    ``demande`` (la fiche à cases, version 7) : la recherche d'un appel à l'autre, ``retrouver_une_commande_enregistree`` ; voir ``_retrouver_d_un_appel_a_l_autre``."""
    if demande is not None:
        return await _retrouver_d_un_appel_a_l_autre(source, p, appelant, demande, essais, transfert_regle, departages)
    if numero and numero.strip():
        trouve = await source.retrouver(numero=numero.strip())
    elif appelant.telephone_affiche:
        trouve = await source.retrouver(telephone=appelant.telephone_affiche)
    else:
        return avec_le_panier(_r("INCOMPLETE", {}, "", "reference"), p)
    if trouve.statut != "OK":
        faits = {"cherche_par": "numero" if numero and numero.strip() else "telephone_affiche"}
        return avec_le_panier(_r("INTROUVABLE", faits, ""), p)
    commandes = trouve.faits.get("commandes") or []
    if len(commandes) > 1:
        faits = {"candidats": [{"numero_court": c["numero_court"], "quand_dit": c.get("quand_dit")} for c in commandes]}
        return avec_le_panier(_r("AMBIGU", faits, "", "reference"), p)
    c = commandes[0]
    faits = {"numero_court": c["numero_court"], "etat": etat_dit(c["statut"]), CLE_STATUT_LU: c["statut"], "mode": c["mode"], "quand_dit": c.get("quand_dit")}
    return avec_le_panier(_r("OK", faits, ""), p)


CLE_NUMERO_RETROUVE = "numero_retrouve"  # 10B-c (E3) : le numéro long de la commande retrouvée, pour le code seul (la porte le cache au modèle)


def _commande_retrouvee(c: dict[str, Any], trouvee_par: str, transfert: str) -> dict[str, Any]:
    """Les faits d'une commande retrouvée : où elle en est (quatre mots fermés), ce qu'elle contient, quand. L'étape brute et le numéro long restent au code (``statut_lu``,
    ``numero_retrouve``). 10B-c (X11) : une commande finie porte ``raison_finie`` (dit par la source), le modèle dit pourquoi elle ne se change plus.
    10B-d (X10) : une commande prête ne se change plus non plus ; le fait ``transfert`` (``possible`` / ``impossible``) dit si le restaurant peut être passé au client."""
    return {
        "trouvee_par": trouvee_par, "ou_en_est": c["ou_en_est"], "mode": c["mode"], CLE_STATUT_LU: c["statut"], CLE_NUMERO_RETROUVE: c["numero"],
        **({"raison_finie": c["raison_finie"]} if c.get("raison_finie") else {}), **({"transfert": transfert} if c["ou_en_est"] == "prete" else {}),
        "commande": {"numero_court": c["numero_court"], "quand_dit": c.get("quand_dit"), "contenu": c["contenu"], "total": c["total"]},
    }


def _designees_du_numero_qui_appelle(du_numero: list[dict[str, Any]], demande: dict[str, Any]) -> list[dict[str, Any]]:
    """Parmi les commandes du numéro qui appelle, celles que la personne désigne. Un numéro de commande dit décide seul : la commande qui le porte, ou AUCUNE (« la L14 » quand le
    téléphone n'a que la L12 : la L12 n'est pas rendue, la concordance ordinaire prend la suite). Sinon, les commandes qui concordent avec le PLUS de champs dits ; rien de dit
    = toutes. Un téléphone dit ne départage personne (le sien porte toutes ses commandes, un autre n'en désigne aucune de celles-ci)."""
    dits = {c for c, v in demande.items() if c != "telephone" and v not in (None, "", [])}
    if "numero_de_commande" in dits:
        return [c for c in du_numero if "numero_de_commande" in c["concordants"]]
    if not dits:
        return du_numero
    comptes = [(len(set(c["concordants"]) & dits), c) for c in du_numero]
    plus = max((n for n, _ in comptes), default=0)
    return [c for n, c in comptes if n == plus] if plus else []


def _les_plus_concordantes(par_concordance: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """DS-9 (décision du coordinateur, 03/12) : après la donnée de plus, la commande qui concorde sur le plus de champs l'emporte ; à égalité, toutes restent."""
    plus = max((len(c["concordants"]) for c in par_concordance), default=0)
    return [c for c in par_concordance if len(c["concordants"]) == plus]


async def _retrouver_d_un_appel_a_l_autre(source: Source, p: dict[str, Any], appelant: "Appelant", demande: dict[str, Any], essais: int, transfert_regle: bool, departages: int = 0) -> Resultat:
    """Retrouver une commande du jour d'un appel à l'autre (tranche 10B-b). Le numéro qui appelle suffit (``numero_qui_appelle`` ; plusieurs commandes : ``candidats``) ;
    d'un autre téléphone il faut deux champs dont un propre à la personne, et UNE seule commande (``deux_donnees``). Contre la pêche : tant que rien n'est retrouvé, aucun fait
    sur aucune commande ; la première absence demande UNE donnée de plus (``il_manque = une_donnee``, quel que soit le nombre de champs qui concordaient), la seconde
    ``rien`` avec le transfert que la règle de l'appel permet ; jamais de candidats d'un autre téléphone. La base qui tombe : ``lecture_impossible``, jamais ``INTROUVABLE``."""
    from api.services.commande.contrat import DEPARTAGES_MAX  # import local : le contrat lit les textes du gabarit

    transfert = "possible" if transfert_regle else "impossible"
    lu = await source.retrouver_par_concordance(demande, telephone_affiche=appelant.telephone_affiche, exclure_appel=appelant.appel_id)
    if lu.statut != "OK":
        return avec_le_panier(_r("INDISPONIBLE", {**lu.faits, "transfert": transfert}, ""), p)
    du_numero = _designees_du_numero_qui_appelle(lu.faits["du_numero_qui_appelle"], demande)
    if len(du_numero) > 1:
        candidats = [{"numero_court": c["numero_court"], "quand_dit": c.get("quand_dit"), "contenu": c["contenu"]} for c in du_numero]
        return avec_le_panier(_r("AMBIGU", {"trouvee_par": "numero_qui_appelle", "candidats": candidats}, "", "reference"), p)
    if du_numero:
        return avec_le_panier(_r("OK", _commande_retrouvee(du_numero[0], "numero_qui_appelle", transfert), ""), p)
    par_concordance = _les_plus_concordantes(lu.faits["par_concordance"])
    if len(par_concordance) > 1 and departages < DEPARTAGES_MAX:
        # DS-9 : plusieurs commandes concordent par deux données : la donnée qui les départage est demandée, sans compter d'essai (compteur à part, borné) ; jamais de candidats d'un autre téléphone
        return avec_le_panier(_r("AMBIGU", {"trouvee_par": "deux_donnees", "il_manque": "une_donnee_qui_departage"}, "", "reference"), p)
    if len(par_concordance) == 1:
        return avec_le_panier(_r("OK", _commande_retrouvee(par_concordance[0], "deux_donnees", transfert), ""), p)
    faits = {"il_manque": "une_donnee"} if essais < 1 else {"il_manque": "rien", "transfert": transfert}
    return avec_le_panier(_r("INTROUVABLE", faits, ""), p)
