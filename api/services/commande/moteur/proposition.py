"""[.mark] Moteur de la commande : la proposition d'un article en plus (vente en plus) et sa réponse.

Le moteur est découpé par sujet (``moteur/__init__.py`` garde tous les noms publics) ; les gestes sont ceux de l'ancien ``moteur.py``, inchangés.

L4-6 (fiche de la vente additionnelle, lot 1, geste 7 ; F13, V-1, P15, P2) : l'état de la vente de l'appel a UNE porte, ici. Seules ces fonctions écrivent
``p["ventes"]`` (famille posée → ``{geste, refs, sous_total_avant, reponse}``) et ``p["vente_coupee"]`` (refus sec ou client pressé : plus rien de l'appel) :
``famille_libre``, ``noter_la_famille``, ``couper_la_vente``, ``noter_la_reponse``. Une question par famille (``completer`` juste après un article,
``proposer`` à la fin) et par appel ; une seule commande par appel (P2) : l'état vit dans le panier de l'appel.
"""

from __future__ import annotations

import logging
from typing import Any

from api.db.bases_clients import recherche_liste
from api.services.commande import etape as ETAPE
from api.services.commande import panier as P
from api.services.commande.resultat import Resultat
from api.services.commande.source import Source
from api.services.actions_communes import journal_du_dit as J
from api.services.commande.moteur.socle import Appelant, Reglages, allergie_de_la_commande, avec_le_panier, _r, cle_de_la_remise
from api.services.commande.moteur.prealables import chiffrer_le_panier
from api.services.commande.moteur.articles import _bloque_l_ajout, chercher_l_article, etat_apres_ajout, _un_article

COMPLETER = "completer"  # la question posée juste après un article pris (décision 8 d'Evan)
PROPOSER = "proposer"  # la question posée à la fin (« c'est tout »)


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
    except Exception:  # une trace de mesure ne défait jamais la réponse à l'appelant, mais elle se voit
        logging.exception("[.mark] Upsell proposal not traced")


async def tracer_la_reponse(source: Source, appel_id: str | None, famille: str | None, reponse: str, montant: int) -> None:
    """La réponse à la question de vente, notée pour la mesure. Ne casse jamais l'appel."""
    if not famille:
        return
    try:
        await source.noter_la_reponse_a_la_vente(appel_id, famille, reponse, montant)
    except Exception:  # une trace de mesure ne défait jamais la réponse à l'appelant, mais elle se voit
        logging.exception("[.mark] Upsell answer not traced")


async def repondre_non(source: Source, p: dict[str, Any], famille: str | None, appel_id: str | None) -> None:
    """La question de vente fermée sans rien ajouter (« non », DC3, client pressé) : notée « non », montant 0, dans l'appel et dans la trace."""
    if noter_la_reponse(p, famille, "non", 0):
        await tracer_la_reponse(source, appel_id, famille, "non", 0)


# --------------------------------------------------------------------------- la proposition


def _peut_parler_d_offre(p: dict[str, Any], regles: Reglages, ref: str | None = None) -> bool:
    """T-08 : une offre se dit au plus ``mentions_de_remise`` fois par appel, jamais après un refus ; une offre déjà dite peut être suivie (« laquelle voulez-vous ? »)."""
    if p.get("remise_refusee"):
        return False
    return (ref is not None and J.deja_dit(p, cle_de_la_remise(ref))) or p.get("mentions_de_remise", 0) < regles.mentions_de_remise


def _deja_proposee(p: dict[str, Any], ref: Any) -> bool:
    """Un article déjà proposé dans l'appel (une autre famille) n'est pas reproposé."""
    return ref is not None and any(ref in (v.get("refs") or []) for v in (p.get("ventes") or {}).values() if isinstance(v, dict))


async def proposer_un_article_en_plus(source: Source, p: dict[str, Any], regles: Reglages, chiffre: Resultat | None = None, *, tot: bool = False,
                                      appel_id: str | None = None) -> Resultat | None:
    """Lot 4 (A18, M47, D23, D33) : UN article précis proposé en plus (une offre atteinte, sinon ce qui manque au panier, la meilleure vente d'abord).
    L4-6 : une question par famille et par appel (``tot`` : juste après un article, famille ``completer`` ; sinon la fin, famille ``proposer``), jamais
    après un refus sec, une allergie, une commande enregistrée ou reprise (``famille_libre``) ; la famille est consommée quand la question est posée, et la
    question est tracée (``tracer_la_proposition``). Le code décide quoi et quand ; le modèle pose la question avec ses mots ; son prix (``prix``, en
    centimes, gardé dans la question) est un fait que le modèle ne dit que si la personne le demande (décision d'Evan 30/11) ; une proposition offerte
    n'a pas de prix. Le code ne compose aucune phrase (C6 n° 12). ``None`` : rien à proposer, la commande continue."""
    famille = COMPLETER if tot else PROPOSER
    if not famille_libre(p, regles, famille) or not P.lignes_pretes(p) or P.a_completer(p):
        return None
    if chiffre is None:
        chiffre = await chiffrer_le_panier(source, p, regles)
    if _bloque_l_ajout(chiffre):
        return None  # sous le minimum de la zone, on propose quand même (le minimum se juge à la fin, lot 17)
    lignes = chiffre.faits.get("lignes") or []
    proposition = await source.proposer_en_plus(p["mode"], lignes, _peut_parler_d_offre(p, regles))
    if proposition is not None and proposition.get("raison") == "offre" and not _peut_parler_d_offre(p, regles, proposition["offre"]["ref"]):
        proposition = await source.proposer_en_plus(p["mode"], lignes, False)
    if proposition is None or _deja_proposee(p, proposition.get("ref")):
        return None
    offerte = proposition["raison"] == "offre"
    faits = {"proposition": {k: proposition.get(k) for k in ("ref", "nom", "declinaison", "raison", "etoile", "plusieurs_tailles")}}
    if offerte:
        offre = proposition["offre"]
        if J.une_fois(p, cle_de_la_remise(offre["ref"])):
            p["mentions_de_remise"] = p.get("mentions_de_remise", 0) + 1
        faits["proposition"]["offre"] = offre["nom"]
        prix = None
    else:
        prix = proposition["prix"]
    # C6 n° 12 (décision d'Evan 25/11 9 h 30) : aucune phrase composée (l'ancien repli de B8, jamais dit depuis C5) ; le modèle pose la proposition, son prix est un fait qu'il dit sur demande
    p["proposition_en_plus"] = {
        "ref": proposition.get("ref"), "nom": proposition["nom"], "choix": [c for c in (proposition.get("choix") or []) if isinstance(c, str)],
        "offerte": offerte, "prix": prix, "famille": famille,
    }
    # L4-6 : le geste reste un texte opaque pour le moteur commun (C23) : celui que la source donne (l'offre, ou la catégorie qui manque)
    geste = "offre" if offerte else str(proposition.get("famille") or proposition.get("raison") or "article")
    sous_total = int(chiffre.faits.get("sous_total") or 0)
    noter_la_famille(p, famille, geste, [proposition.get("ref")] if proposition.get("ref") is not None else [], sous_total)
    await tracer_la_proposition(source, appel_id, famille, geste, [{"ref": proposition.get("ref"), "nom": proposition["nom"]}], sous_total)
    return _r("INCOMPLETE", faits, "", "vente_en_plus")  # C7 B5 : la proposition (nom, raison) est un fait ; le modèle la pose


async def _sous_total(source: Source, p: dict[str, Any], regles: Reglages) -> int | None:
    """Le sous-total chiffré du panier (``None`` : le chiffrage ne le dit pas)."""
    valeur = (await chiffrer_le_panier(source, p, regles)).faits.get("sous_total")
    return int(valeur) if isinstance(valeur, int) else None


async def _montant_ajoute(source: Source, p: dict[str, Any], regles: Reglages, proposee: dict[str, Any], avant: int | None) -> int:
    """C22 : ce que la réponse a ajouté, lu au chiffrage (la ligne née, sa quantité) ; une ligne offerte : 0."""
    if proposee.get("offerte"):
        return 0
    apres = await _sous_total(source, p, regles)
    if avant is not None and apres is not None:
        return max(apres - avant, 0)
    return int(proposee.get("prix") or 0)


async def _accepter(source: Source, p: dict[str, Any], regles: Reglages, proposee: dict[str, Any], variante: str | None, appel_id: str | None) -> Resultat:
    """« Oui » : l'article proposé est ajouté ; « oui, mais plutôt X » (``variante`` : un article du catalogue) ajoute X à sa place (C21 : ``autre_article``).
    La réponse est notée avec le montant ajouté, lu au chiffrage (C22)."""
    nom, reponse = proposee["nom"], "oui"
    if variante and recherche_liste.normaliser(variante) != recherche_liste.normaliser(nom):
        autre = await chercher_l_article(source, variante, regles)
        if autre.statut == "RETENU":
            nom, reponse = variante, "autre_article"
    avant = await _sous_total(source, p, regles)
    deja = {l.get("n") for l in p["lignes"]}
    r = await _un_article(source, p, regles, 1, nom)
    if r.statut != "OK":
        return r
    if proposee.get("offerte") and reponse == "oui":
        # L06-41 (``banc-b2/guichet_candidat.py`` ``libelle``) : la ligne née de l'offre acceptée se relit « offerte » (le chiffrage, lui,
        # reste celui de la remise) ; une ligne qui existait déjà et qui gagne un de plus n'est pas marquée.
        for l in p["lignes"]:
            if l.get("n") not in deja:
                l["offerte_dite"] = True
    montant = await _montant_ajoute(source, p, regles, proposee if reponse == "oui" else {}, avant)
    if noter_la_reponse(p, proposee.get("famille"), reponse, montant):
        await tracer_la_reponse(source, appel_id, proposee.get("famille"), reponse, montant)
    return await etat_apres_ajout(source, p, regles, dict(r.faits))


async def repondre_a_la_proposition(source: Source, p: dict[str, Any], regles: Reglages, appelant: Appelant, sens: str | None,
                                    variante: str | None = None) -> Resultat:
    """Lot 4 (M44, appels 2560, 2568) : la réponse à la proposition en plus. ``accepte`` ajoute l'article proposé ; « oui, mais plutôt X »
    (``variante`` : X, un article du catalogue) ajoute X à sa place ; un mot qui n'est pas un article du catalogue (« oui ») n'est jamais lu comme
    un article. ``refuse`` : rien n'est ajouté. La proposition faite juste après le premier article laisse la commande continuer ; celle de la fin
    mène à la suite de la fin. L4-6 : la réponse est notée dans l'état de la vente et dans la trace (``oui``, ``autre_article`` avec le montant
    ajouté, ``non`` à 0) ; un refus neutre ne coupe que sa famille (V-1)."""
    from api.services.commande.moteur.enregistrement import finaliser  # cycle voulu : enregistrement appelle proposition aussi, l'import se fait à l'appel

    proposee = p.pop("proposition_en_plus", None) or {}
    tot = bool(proposee.get("tot"))  # n° 46 bis : le moment de la proposition est dans la proposition
    r = _r("OK", {"rien_ajoute": True})
    if sens == "accepte" and proposee:
        r = await _accepter(source, p, regles, proposee, variante, appelant.appel_id)
    elif sens == "refuse":
        await repondre_non(source, p, proposee.get("famille"), appelant.appel_id)
    if tot or r.statut not in ("OK",) or r.manque:
        return avec_le_panier(r, p)
    return await finaliser(source, p, regles, appelant)
