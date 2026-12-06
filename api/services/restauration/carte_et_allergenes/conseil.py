"""[.mark] Restauration : le conseil au client qui hésite (lot 4, L4-9 ; fiche « temps d'attente et conseil », lot C-2, CO-2 à CO-9, D1 à D8 d'Evan).

Le client demande ce qu'on lui conseille (``lire {sujet: "carte", conseil: true}``). Le code rend des FAITS, jamais une phrase (piège 5) : les deux premiers plats de
l'échelle cœur, meilleure vente, plat du moment, parmi ceux que le client peut avoir (ni alcool, ni rupture, ni hors de sa plage, ni son allergie, ni déjà proposé) ;
le modèle les dit avec les mots de leur description. Une donnée absente n'est jamais « sûr » (INV-14) : sans donnée, un plat n'est pas conseillé à qui évite un allergène.

Le moteur commun n'a que la case ``conseil`` et le crochet ``METIER.conseiller`` (branché par ``restauration/crochets.inscrire``) : tout le vocabulaire est ici (piège 11).
"""

from __future__ import annotations

from typing import Any

from api.services.actions_communes import journal_du_dit as J
from api.services.actions_communes import phrases_d_information as INFO
from api.services.commande.moteur.socle import allergie_de_la_commande, articles_de_la_rubrique
from api.services.commande.resultat import Resultat
from api.services.commande.source import Source
from api.services.restauration.carte_et_allergenes.allergie_de_la_commande import _regles_d_information, _signalements_dits
from api.services.restauration.carte_et_allergenes.voir_un_article import _etat_sans_pour_tous, _renvoi_au_restaurant

PLATS_AU_PLUS = 2  # D2 : deux plats au plus
DEMANDES_AVANT_TOUT_LIRE = 3  # D8 : à la troisième demande (le deuxième refus), proposer de lire toute la rubrique


def _a_eviter(source: Source, texte: str | None, allergie: str | None) -> tuple[list[str], bool]:
    """Les codes d'allergène à éviter (la case ``a_eviter`` et l'allergie de l'appel, réunis, par la liste unique de la source) et si un mot n'est pas reconnu."""
    codes: list[str] = []
    inconnu = False
    for mot in dict.fromkeys(t for t in (texte, allergie) if t):
        trouves, pas_reconnu = _signalements_dits(source, mot)
        codes += [c for c in trouves if c not in codes]
        inconnu = inconnu or pas_reconnu
    return codes, inconnu


def _permis(p: dict[str, Any], articles: list[dict[str, Any]], codes: list[str], mot_inconnu: bool) -> list[dict[str, Any]]:
    """CO-4 : ce qu'on peut conseiller ici et maintenant, dans l'ordre de la carte (les clés du catalogue se lisent par ``.get``, piège 26)."""
    mode = p.get("mode")
    permis = []
    for a in articles:
        if a.get("alcool") or a.get("indisponible"):  # on ne pousse jamais l'alcool ; hors de sa plage n'est pas une rupture (piège 39)
            continue
        if mode and a.get("modes") is not None and mode not in a["modes"]:
            continue
        if (codes or mot_inconnu) and _etat_sans_pour_tous(a, codes, mot_inconnu) != "sur":  # une donnée absente n'est jamais « sûr »
            continue
        if J.deja_dit(p, J.cle_du_conseil(a["id"])):  # D8 : jamais la redite (ni ce que la vente a proposé avec cette clé)
            continue
        permis.append(a)
    return permis


def _echelle(permis: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """CO-5 : les cœurs, puis les meilleures ventes, puis les plats du moment dont le texte du jour est renseigné ; sans doublon ; les deux premiers."""
    rangs = (lambda a: a.get("coeur"), lambda a: a.get("meilleure_vente"), lambda a: (a.get("du_moment") or {}).get("renseigne"))
    choisis: list[dict[str, Any]] = []
    for garde in rangs:
        choisis += [a for a in permis if garde(a) and a not in choisis]
    return choisis[:PLATS_AU_PLUS]


def _fait_du_plat(a: dict[str, Any]) -> dict[str, Any]:
    """CO-8 : ce que le modèle reçoit d'un plat. ``description`` : le texte saisi tel quel, ``None`` sinon (jamais ``""``) ; ``texte_du_moment`` : le texte du jour s'il est renseigné, sinon ``False`` (``du_moment`` garde son sens côté vente)."""
    du_moment = a.get("du_moment") or {}
    return {"nom": a["nom"], "description": a.get("description") or None, "coeur": bool(a.get("coeur")), "meilleure_vente": bool(a.get("meilleure_vente")),
            "texte_du_moment": du_moment.get("texte_du_jour") if du_moment.get("renseigne") and du_moment.get("texte_du_jour") else False}


def _a_proposer(permis: list[dict[str, Any]], retenues: list[str]) -> tuple[list[dict[str, Any]], list[str]]:
    """Les plats à rendre et, quand il faut demander la rubrique, ses noms (CO-5) : l'échelle d'abord ; sinon, sans rubrique retenue et plusieurs rubriques qui ont un
    plat permis, la question ; sinon les deux premiers plats permis."""
    plats = _echelle(permis)
    if plats:
        # coordinateur 05/12 (R-G 1) : une échelle d'un seul plat se complète du premier plat permis de sa rubrique, pour en donner deux quand la rubrique le permet
        reste = [a for a in permis if a not in plats and a.get("categorie") == plats[0].get("categorie")]
        return plats + reste[: PLATS_AU_PLUS - len(plats)], []
    rubriques = list(dict.fromkeys(a.get("categorie") for a in permis if a.get("categorie")))
    if not retenues and len(rubriques) > 1:  # la rubrique RETENUE, jamais le texte dit : une valeur hors liste ne vise aucune rubrique
        return [], rubriques
    return permis[:PLATS_AU_PLUS], []


def _rubriques_de(articles: list[dict[str, Any]]) -> list[str]:
    """Les rubriques de la carte quand il y en a plusieurs (``[]`` sinon : il n'y a rien à demander)."""
    rubriques = list(dict.fromkeys(a.get("categorie") for a in articles if a.get("categorie")))
    return rubriques if len(rubriques) > 1 else []


def _rubriques_visees(articles: list[dict[str, Any]], retenues: list[str]) -> list[str]:
    """La ou les rubriques que vise la demande : celles que la case a retenues ; sinon, la seule rubrique de la carte ; sinon aucune (il faut la demander)."""
    if retenues:
        return list(retenues)
    seule = list(dict.fromkeys(a.get("categorie") for a in articles if a.get("categorie")))
    return seule if len(seule) == 1 else []


def _tout_lire(cible: list[str], faits_de_la_rubrique: dict[str, Any]) -> Resultat:
    """D8 : proposer de lire toute la rubrique visée (son nom retenu, jamais le texte dit)."""
    rubrique = cible[0] if len(cible) == 1 else (cible or None)
    return Resultat("OK", {"tout_lire_possible": True, "rubrique": rubrique, **faits_de_la_rubrique, "a_faire": INFO.CONSIGNE_TOUT_LIRE}, "")


async def conseiller(source: Source, p: dict[str, Any], regles: Any, *, rubrique: str | None = None, a_eviter: str | None = None, autres: Any = ()) -> Resultat:
    """La case ``conseil`` de ``lire`` (CO-2) : voir le module. ``autres`` : les cases remplies qui posent une autre question (CO-3)."""
    if autres:
        return Resultat("ARGUMENT_INVALIDE", {"cases_incompatibles": ["conseil", *autres]}, "")
    allergie = allergie_de_la_commande(p)
    if a_eviter or allergie:
        info = await _regles_d_information(source)
        if info.get("allergies_renvoyees_au_restaurant"):
            return _renvoi_au_restaurant(info)  # D22 : le restaurant répond lui-même aux questions d'allergène
    catalogue = await source.catalogue(p.get("mode") or source.modes[0])
    articles, retenues, inconnue = articles_de_la_rubrique(catalogue.get("articles") or [], rubrique)
    codes, mot_inconnu = _a_eviter(source, a_eviter, allergie)
    permis = _permis(p, articles, codes, mot_inconnu)
    faits_de_la_rubrique = {"rubrique_inconnue": True} if inconnue else {}
    if inconnue and (rubriques := _rubriques_de(permis)):  # coordinateur 05/12 20 h 44 : un mot qui n'est aucune rubrique, plusieurs à proposer : la question, cœurs compris
        return Resultat("OK", {"rubriques": rubriques, **faits_de_la_rubrique, "a_faire": INFO.CONSIGNE_CHOISIR_UNE_RUBRIQUE}, "")
    cible = _rubriques_visees(articles, retenues)
    allergie_en_jeu = bool(a_eviter or allergie or codes or mot_inconnu)
    if cible and J.noter(p, "conseil_demande:" + "|".join(sorted(cible))) >= DEMANDES_AVANT_TOUT_LIRE:  # D8 : au second refus, proposer de lire toute la rubrique (la demande se compte sur la rubrique RETENUE, jamais sur le texte dit)
        if not allergie_en_jeu:
            return _tout_lire(cible, faits_de_la_rubrique)
        # Q-N16 (2), clôture du lot 4 : lire la rubrique est réservé à « sans allergie en jeu ». Avec une allergie, les plats sûrs jamais proposés restent proposés (audit n° 17) ;
        # « non garanti » seulement quand il n'en reste plus.
        if not permis:
            return Resultat("OK", {"conseils": [], "aucun_plat_permis": True, **faits_de_la_rubrique, "a_faire": INFO.CONSIGNE_NON_GARANTI}, "")
    if not permis and not (codes or mot_inconnu):  # coordinateur 05/12 (R-G 2) : tout a été proposé : lire la rubrique, jamais « je ne peux pas le garantir »
        if not cible and (rubriques := _rubriques_de(articles)):  # aucune rubrique visée et plusieurs à la carte : la question, jamais ``rubrique: None``
            return Resultat("OK", {"rubriques": rubriques, **faits_de_la_rubrique, "a_faire": INFO.CONSIGNE_CHOISIR_UNE_RUBRIQUE}, "")
        return _tout_lire(cible, faits_de_la_rubrique)
    if not permis:  # une allergie en jeu et rien de sûr : la consigne du « non garanti » lui est réservée
        return Resultat("OK", {"conseils": [], "aucun_plat_permis": True, **faits_de_la_rubrique, "a_faire": INFO.CONSIGNE_NON_GARANTI}, "")
    plats, rubriques = _a_proposer(permis, retenues)
    if rubriques:
        return Resultat("OK", {"rubriques": rubriques, **faits_de_la_rubrique, "a_faire": INFO.CONSIGNE_CHOISIR_UNE_RUBRIQUE}, "")
    for a in plats:
        J.poser(p, J.cle_du_conseil(a["id"]), None, groupe="conseil")  # CO-13 : la vente lit la même clé
    return Resultat("OK", {"conseils": [_fait_du_plat(a) for a in plats], **faits_de_la_rubrique, "a_faire": INFO.CONSIGNE_CONSEIL}, "")
