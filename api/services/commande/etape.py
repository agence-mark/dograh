"""[.mark] L'étape de la commande (plan final Partie 1, lot 2, mécanisme É) : une valeur de la table fermée ``ETAPES``, stockée dans le panier, changée par des évènements ;
``transition`` est la seule à l'écrire, avec les faits qu'elle résume (la relecture posée, la commande enregistrée ou annulée). L'accord de la relecture est l'étape « accordée » :
il n'a pas de clé à lui."""

from __future__ import annotations

from typing import Any

EN_COURS, A_CLORE, A_RELIRE, ACCORDEE, ENREGISTREE, ANNULEE = "en_cours", "a_clore", "a_relire", "accordee", "enregistree", "annulee"
ETAPES = (EN_COURS, A_CLORE, A_RELIRE, ACCORDEE, ENREGISTREE, ANNULEE)
FINIES = (ENREGISTREE, ANNULEE)

C_EST_TOUT_DIT = "c_est_tout_dit"  # n° 45 : « c'est tout » est dit mais la relecture attend un fait (l'heure proposée) : la commande est à clore, plus à prendre
PANIER_TOUCHE = "panier_touche"  # un article, une quantité, le mode… a changé : la relecture et l'accord ne valent plus
RELECTURE_POSEE = "relecture_posee"  # la relecture se dit : l'accord d'avant ne vaut que pour la même relecture (``l_accord_vaut``)
ACCORD_DONNE = "accord_donne"  # « oui » à la relecture entendue
ACCORD_RETIRE = "accord_retire"  # l'accord ne vaut plus (« non », la commande a changé sous un doute…)
ALLERGIE_A_DONNER = "allergie_a_donner"  # les faits d'une allergie passent avant la relecture : elle repart de zéro
ENREGISTREE_EN_BASE = "enregistree"  # E9 (§ 17) : la commande est écrite EN BASE au « oui » ; la caisse la reçoit à la fin de l'appel. La valeur stockée ne change pas : les paniers existants restent lisibles
CLE_DE_LA_LIGNE_ANNULEE = "numero_de_la_ligne_annulee"  # le numéro (identifiant) de la ligne de la base que cet appel a annulée ; une donnée, jamais un drapeau
# 10B-c (audit de Pierre, point 1) : la commande d'un autre appel que celle de cet appel remplace (``remplace``, ``ou_en_est``, ``numero_court``, ``total``, ``remises``), gardée quand une allergie
# retire l'accord ; le nouveau « oui » écrit la commande changée à sa place (``enregistrement.enregistrer``), « annulez-la » la vise (R1), la relecture dit une remise qui tombe (point 6). Une donnée, jamais un drapeau
CLE_ALLERGIE_DE_LA_REPRISE = "allergie_de_la_reprise"  # l'allergie que portait la commande d'un autre appel reprise ici, séparée de sa note (second audit de Pierre, points 3 et 8)
CLE_DE_LA_REPRISE = "commande_reprise"
# 10B-c (second audit de Pierre, point 12) : la commande d'un autre appel telle qu'elle a été reprise (``numero``, ``enregistree``, ``empreinte``, ``commande``) : un changement qui
# redevient identique y revient, sans rien écrire ni rechiffrer. Une donnée ; elle n'est lue que pour la commande qu'elle nomme (``numero`` = ``remplace`` de l'étape).
CLE_ORIGINE_DE_LA_REPRISE = "origine_de_la_reprise"
# 10B-c (audit de Pierre, point 12) : la commande d'un autre appel dont cet appel a demandé l'annulation au « oui » (``numero`` long, ``ou_en_est`` lu à sa recherche) ;
# tant qu'elle est là, « finalement, gardez-la » retire la demande et la recharge (case ``garder_la_commande``, R2). Une donnée, jamais un drapeau
CLE_ANNULATION_DEMANDEE = "annulation_demandee"
# 10B-c (audit de Pierre, point 13) : une commande retrouvée d'un AUTRE téléphone par deux données : ce qu'elle portait de personnel (téléphone, rue, consigne, note),
# tel que rechargé. Ces valeurs restent au code (la commande changée les garde) et ne sont jamais écrites dans l'état donné au modèle. Une donnée, jamais un drapeau
CLE_DONNEES_GARDEES_AU_CODE = "donnees_gardees_au_code"
ANNULEE_EN_COURS = "annulee"
ANNULEE_APRES_ENREGISTREMENT = "annulee_apres_enregistrement"
EVENEMENTS = (C_EST_TOUT_DIT, PANIER_TOUCHE, RELECTURE_POSEE, ACCORD_DONNE, ACCORD_RETIRE, ALLERGIE_A_DONNER, ENREGISTREE_EN_BASE, ANNULEE_EN_COURS,
              ANNULEE_APRES_ENREGISTREMENT)

# La table : (étape d'avant, évènement) -> étape d'arrivée. ``None`` : l'étape se choisit d'après la relecture posée (``_selon_la_relecture``).
_ARRIVEE: dict[tuple[str, str], str | None] = {}
for _avant in (EN_COURS, A_CLORE, A_RELIRE, ACCORDEE):
    _ARRIVEE[(_avant, PANIER_TOUCHE)] = A_CLORE if _avant == A_CLORE else EN_COURS  # à clore, un article de plus ne rouvre pas la prise : « c'est tout » reste dit
    _ARRIVEE[(_avant, RELECTURE_POSEE)] = None
    _ARRIVEE[(_avant, ACCORD_RETIRE)] = None
    _ARRIVEE[(_avant, ALLERGIE_A_DONNER)] = None
    _ARRIVEE[(_avant, ANNULEE_EN_COURS)] = ANNULEE
    _ARRIVEE[(_avant, ANNULEE_APRES_ENREGISTREMENT)] = ANNULEE
for _avant in (EN_COURS, A_CLORE):
    _ARRIVEE[(_avant, C_EST_TOUT_DIT)] = A_CLORE
for _avant in (A_RELIRE, ACCORDEE):  # CMD-7 : un « oui » ne vient qu'après une relecture posée ; en cours ou à clore il est impossible (absent de la table, ``transition`` lève), comme la porte
    _ARRIVEE[(_avant, ACCORD_DONNE)] = ACCORDEE
for _avant in (EN_COURS, A_RELIRE, ACCORDEE):
    _ARRIVEE[(_avant, ENREGISTREE_EN_BASE)] = ENREGISTREE  # CMD-7 (03/12 11 h 06) : permis de en_cours (reprise d'une commande d'un autre appel, ``changement.reprendre_la_commande_visee``), impossible de a_clore
for _ev in (PANIER_TOUCHE, RELECTURE_POSEE, ACCORD_DONNE, ACCORD_RETIRE, ENREGISTREE_EN_BASE):
    _ARRIVEE[(ENREGISTREE, _ev)] = ENREGISTREE  # enregistrée : ses faits peuvent encore se poser (l'accord, la relecture d'un changement), l'étape reste
_ARRIVEE[(ENREGISTREE, ALLERGIE_A_DONNER)] = None  # 8b-3 (Evan 24/11 17 h 45) : une allergie dite après le « oui » retire l'accord : la relecture repart, la ligne gardée (même numéro)
_ARRIVEE[(ENREGISTREE, ANNULEE_EN_COURS)] = ANNULEE
_ARRIVEE[(ENREGISTREE, ANNULEE_APRES_ENREGISTREMENT)] = ANNULEE
for _ev in EVENEMENTS:
    _ARRIVEE[(ANNULEE, _ev)] = ANNULEE
_ARRIVEE[(ANNULEE, PANIER_TOUCHE)] = EN_COURS  # § 17 l.407 : annuler = vider le panier ; un article dit après repart d'un panier vide, dans le même appel (plus de refus ni de « nouvelle commande »)


def monter(p: dict[str, Any], empreinte: Any = None) -> dict[str, Any]:
    """LA fonction de montée : un panier stocké avant le lot 2 (une fiche d'appel déjà enregistrée) n'a pas d'étape ; elle se lit de ses faits, UNE fois, ici,
    quand le panier est lu du dossier (``panier.du_dossier``), et se range dans le panier. Un panier qui a une étape n'est pas touché. L'accord d'un ancien panier n'est pas repris : la relecture se redit."""
    if not p.get("etape"):
        if p.get("annulee"):
            p["etape"] = ANNULEE
        elif p.get("enregistree"):
            p["etape"] = ENREGISTREE
        else:
            p["etape"] = _selon_la_relecture(p)
    if p.get("enregistree") and not p.get("empreinte_enregistree") and empreinte is not None:
        p["empreinte_enregistree"] = empreinte(p)  # une commande enregistrée avant ce mécanisme : son empreinte est celle du panier tel qu'il est à la première lecture
    return p


def courante(p: dict[str, Any]) -> str:
    """L'étape stockée, rien d'autre : elle ne se déduit plus des drapeaux (``monter`` s'en charge pour un vieux panier, à la lecture du dossier)."""
    return p["etape"]


def accord(p: dict[str, Any]) -> bool:
    """« Oui » à la relecture entendue : l'étape est « accordée », ou plus loin (une commande enregistrée a eu son accord : ses cases de fin restent montrées, et refusées)."""
    return courante(p) in (ACCORDEE, ENREGISTREE)


def c_est_tout_dit(p: dict[str, Any]) -> bool:
    """n° 45 : « c'est tout » a été dit et la relecture attend encore un fait (l'heure) : lu dans l'étape, plus un drapeau posé sur la question."""
    return courante(p) == A_CLORE


def enregistree(p: dict[str, Any]) -> bool:
    """La commande de cet appel est enregistrée (vrai jusqu'à ce qu'elle soit annulée)."""
    return courante(p) == ENREGISTREE


def annulee(p: dict[str, Any]) -> bool:
    return courante(p) == ANNULEE


def ecrite_par_cet_appel(enregistree: dict[str, Any] | None) -> bool:
    """10B-c (audit de Pierre, point 14) : cet appel a écrit une commande. Une commande d'un autre appel seulement reprise (``numero == remplace``) n'est pas écrite :
    tant que rien ne change, la commande est celle de l'autre appel."""
    return bool(enregistree) and (not enregistree.get("remplace") or enregistree.get("numero") != enregistree.get("remplace"))  # sans ``remplace`` : jamais une reprise


def reprise_gardee(p: dict[str, Any]) -> dict[str, Any] | None:
    """Audit de Pierre (R1) : la commande d'un autre appel reprise ici dont une allergie a retiré l'accord, tant que rien n'est réécrit ni annulé : elle reste en caisse,
    c'est elle que « annulez-la » vise (la ligne que cet appel avait déjà écrite, ``CLE_DE_LA_LIGNE_ANNULEE``, ou sinon celle de l'autre appel). ``None`` sinon."""
    reprise = p.get(CLE_DE_LA_REPRISE)
    if not reprise or p.get("enregistree") or p.get("annulee") or courante(p) == ANNULEE:
        return None
    return {**reprise, "numero": p.get(CLE_DE_LA_LIGNE_ANNULEE) or reprise["remplace"]}


def finie(p: dict[str, Any]) -> bool:
    return courante(p) in FINIES


def _relecture_posee(p: dict[str, Any]) -> bool:
    return isinstance(p.get("relecture"), dict) and bool(p["relecture"])


def _selon_la_relecture(p: dict[str, Any]) -> str:
    return A_RELIRE if _relecture_posee(p) else EN_COURS


def _panier_touche(p: dict[str, Any], d: dict[str, Any]) -> None:
    p["relecture"] = None
    p.pop("annulee", None)  # un panier touché après une annulation est de nouveau une commande à prendre (l'étape repart en cours, ``_ARRIVEE``)


def _relecture_posee_effet(p: dict[str, Any], d: dict[str, Any]) -> None:
    p["relecture"] = d["relecture"]


def _allergie(p: dict[str, Any], d: dict[str, Any]) -> None:
    p["relecture"], p["derniere_lecture"] = None, None
    if p.get("enregistree"):
        enregistree = p["enregistree"] or {}
        # 10B-c (audit de Pierre, point 1) : une commande reprise d'un autre appel garde son lien ; tant que rien n'est écrit (``numero == remplace``), aucune ligne de cet appel
        if enregistree.get("remplace"):
            p[CLE_DE_LA_REPRISE] = {k: enregistree[k] for k in ("remplace", "ou_en_est", "numero_court", "total", "remises") if enregistree.get(k)}
        if ecrite_par_cet_appel(enregistree):
            # accordée puis une allergie : la ligne ``retenue`` de cet appel est gardée sous son numéro pour le nouvel accord (``CLE_DE_LA_LIGNE_ANNULEE``, réécrite à sa place) ;
            # sans lui, la fin de l'appel l'annule (E3)
            p[CLE_DE_LA_LIGNE_ANNULEE] = enregistree.get("numero")
        p["enregistree"] = p["empreinte_enregistree"] = p["commande_enregistree"] = None


def _annulee_apres_enregistrement(p: dict[str, Any], d: dict[str, Any]) -> None:
    p["enregistree"], p["annulee"] = None, True
    p["numero_de_la_commande_annulee"] = d.get("numero_court")
    p[CLE_DE_LA_LIGNE_ANNULEE] = d.get("numero")  # la ligne annulée de la base (jamais rouverte, INV-4 : si le client recommande dans cet appel, la nouvelle ligne la ``remplace``, CMD-17) ; la copie de ce que la base avait reçu n'a plus d'objet
    p["empreinte_enregistree"] = p["commande_enregistree"] = None
    p.pop(CLE_ALLERGIE_DE_LA_REPRISE, None)  # une commande dite ensuite est une commande neuve : l'allergie de l'autre ne la suit pas (« gardez-la » la recharge)
    p.pop(CLE_DE_LA_REPRISE, None)  # second audit de Pierre (point 11) : ni son lien : la neuve ne part jamais « remplace L12 » (allergie, puis annulation)
    if d.get("demandee"):
        p[CLE_ANNULATION_DEMANDEE] = d["demandee"]  # l'annulation d'une commande d'un autre appel : elle se retire tant que l'appel dure (point 12)


def _annulee_en_cours(p: dict[str, Any], d: dict[str, Any]) -> None:
    p["annulee"] = True
    p.pop(CLE_DE_LA_REPRISE, None)  # le panier est vidé : une commande dite ensuite est une commande neuve, jamais celle de l'autre appel
    p.pop(CLE_ALLERGIE_DE_LA_REPRISE, None)


def _enregistree_en_base(p: dict[str, Any], d: dict[str, Any]) -> None:
    p["enregistree"] = d["faits"]
    p["empreinte_enregistree"] = d["empreinte"]  # le panier tel que la base l'a reçu : un changement se compare à lui, jamais au panier du début du tour
    p.pop(CLE_DE_LA_LIGNE_ANNULEE, None)  # la nouvelle est écrite (elle remplace l'annulée) : plus de ligne annulée à reprendre
    p.pop(CLE_DE_LA_REPRISE, None)  # la commande changée est écrite : son lien est dans ses faits (``remplace``)
    p["commande_enregistree"] = d.get("commande")  # 7c R1, T13 : sa copie (``panier.commande_recue``) ; ce que l'empreinte ne lit pas se compare à elle


_EFFETS = {
    PANIER_TOUCHE: _panier_touche,
    RELECTURE_POSEE: _relecture_posee_effet,
    C_EST_TOUT_DIT: lambda p, d: None,
    ACCORD_DONNE: lambda p, d: None,
    ACCORD_RETIRE: lambda p, d: None,
    ALLERGIE_A_DONNER: _allergie,
    ENREGISTREE_EN_BASE: _enregistree_en_base,
    ANNULEE_EN_COURS: _annulee_en_cours,
    ANNULEE_APRES_ENREGISTREMENT: _annulee_apres_enregistrement,
}


def transition(p: dict[str, Any], evenement: str, **donnees: Any) -> str:
    """Un évènement arrive : les faits qu'il résume s'écrivent ICI, l'étape d'arrivée est celle de la table. Rend la nouvelle étape.

    ``RELECTURE_POSEE`` : ``relecture`` (le dictionnaire posé) et ``l_accord_vaut`` (la relecture est celle que la personne a entendue : l'étape reste « accordée »).
    ``ENREGISTREE_EN_BASE`` : ``faits``, ``empreinte`` et ``commande`` (sa copie, ``panier.commande_recue``) du panier écrit. ``ANNULEE_APRES_ENREGISTREMENT`` : ``numero_court`` et ``numero``."""
    avant = courante(p)
    if (avant, evenement) not in _ARRIVEE:
        raise ValueError(f"évènement inconnu de la commande : {evenement!r} depuis {avant!r}")
    _EFFETS[evenement](p, donnees)
    arrivee = _ARRIVEE[(avant, evenement)]
    if (avant, evenement) == (A_CLORE, PANIER_TOUCHE) and not p.get("lignes") and not p.get("dits_en_attente"):
        # R-G F1 tranchée (coordinateur 04/12 02 h 00 ; 01-commande A.3, CMD-7) : un panier vidé en « à clore » repart « en cours » : « c'est tout » ne vaut plus pour un panier vide
        # (la reprise d'une commande d'un autre appel part de « en cours »)
        arrivee = EN_COURS
    if arrivee is None:
        garde_l_accord = evenement == RELECTURE_POSEE and avant == ACCORDEE and bool(donnees.get("l_accord_vaut"))
        arrivee = ACCORDEE if garde_l_accord else _selon_la_relecture(p)
    p["etape"] = arrivee
    return p["etape"]
