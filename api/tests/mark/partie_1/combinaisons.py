"""[.mark] Clôture de la Partie 1, lot A4 : le moteur du test des combinaisons (audit du code § 4, audit des tests § 6), sans modèle, sur la vraie porte.

Un geste humain = une petite fonction qui lit l'état (question posée, lignes) et rend la fiche que le modèle aurait remplie, plus ce qu'elle doit
faire au panier (« chaque geste dit son effet ») ; une suite de gestes part d'un état atteint par une RECETTE de gestes sûrs (jamais écrit à la main
dans le panier). Après CHAQUE geste, les règles RC1 à RC15 (audit du code § 3) jugent l'observation : état d'avant, état d'après, retour de la porte,
textes que le code dit lui-même (copiés AVANT la décision de parole, qui les retire), décision de parole. Aucun résultat attendu écrit cas par cas :
ce sont les règles qui jugent, plus le panier attendu tenu par le test.

⛔ L'oracle ne tient que des règles simples et un panier attendu par geste d'article ; jamais une copie de la logique du moteur (revue d'ingénierie,
point 2). Le tirage est maison (``random.Random(graine)``, R5 : aucune dépendance neuve) ; une suite rouge est réduite à la plus courte qui reste rouge.
"""

from __future__ import annotations

from api.services.actions_communes.du import CLE_DU
from api.services.actions_communes import conversation as CONV

import copy
import itertools
import json
import random
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

from api.db.bases_clients import horloge
from api.db.bases_clients.restauration_commande import commande_complete
from api.services.actions_communes import journal_du_dit as J
from api.services.actions_communes import parole as PAROLE
from api.services.actions_communes import repli as R
from api.services.commande import contrat as CONTRAT
from api.services.commande import panier as P
from api.services.groupe import passations as PASSATIONS
from api.services.workflow import parole_de_la_fiche as PF
from api.tests.mark.partie_1.porte_essai import Essai

GABARIT = Path(__file__).resolve().parents[3] / "services" / "gabarits" / "restauration" / "gabarit.json"

# Les articles de Casa Italia (carte de démo, ``banc_a/cartes/casa-italia.json``).
MARGHERITA, REGINA = "P-PIZZAS-TOMATE-MARGHE", "P-PIZZAS-TOMATE-REGINA"
DIT_DU_NUMERO = "zéro six douze trente-quatre cinquante-six soixante-dix-huit"
ANNONCE = "C'est noté."  # la phrase que le modèle écrit AVANT l'exécution (808 fiches sur 809 au jeu 3) : elle affirme


# --------------------------------------------------------------------------- l'observation d'un geste


@dataclass
class Observation:
    geste: str
    avant: dict[str, Any]
    apres: dict[str, Any]
    retour: dict[str, Any] | None
    textes: dict[str, str]
    decision: Any
    attendu: Counter | None
    fiche: dict[str, Any] | None
    duree_ms: float = 0.0
    consigne: str | None = None  # lot 7b-C5 : ce que le code donne au modèle muet après « pardon ? » (la consigne de relance, ses faits en JSON) ; sans elle, la phrase réglée « pas compris » (P3, reprise R1 de C6 : jamais le fait accompli) ; jamais une phrase composée
    base: dict[str, Any] | None = None  # la commande de ``resto_commande`` (et ses lignes) quand le panier en porte une enregistrée
    prise: dict[str, Any] | None = None  # ce que la prise (la caisse d'essai) a reçu pour ce numéro, la dernière fois ; pendant l'appel : rien (§ 17)
    finaliser_appels: int = 0  # combien de fois la fiche de ce geste a mené la commande à sa fin (invariant : jamais plus d'une)
    relance_du_fait: bool = False  # lot 7b-C5 : le modèle a déjà été relancé avec le fait dans ce tour (le plafond d'une relance par tour)
    identique: bool = False  # PE-1 : la fiche est celle du tour d'avant ; le juge attend le panier inchangé ET le refus qui fait demander « un de plus ou le même ? »
    base_avant: dict[str, Any] | None = None  # T15 (b) : la commande de ``resto_commande`` telle que l'observation d'avant (ou la fin de la recette) l'a lue
    version_accordee: Counter | None = None  # CMD-11 : la version accordée que le JUGE tenait avant ce geste (``Partie.version_accordee``) ; inconnue = ``None``
    version_accordee_entiere: dict[str, Any] | None = None  # juge E18 (coordinateur 03/12 21 h 58) : la même, ENTIÈRE (``version_de``) ; inconnue = ``None`` (P8)
    base_accordee: dict[str, Any] | None = None  # coordinateur 04/12 00 h 41 : la commande de ``resto_commande`` lue quand la version accordée a été tenue ; inconnue = ``None`` (P8)

    @property
    def dit_par_le_code(self) -> str:
        # C6 n° 5 (décision d'Evan 25/11 9 h 30) : ce qui part à la voix par le code : ``avant`` et ``suffixe`` ; le reste des textes (valeurs exigées, fait gardé au journal) n'est pas dit
        return " ".join(str(v) for k, v in (self.textes or {}).items() if k in ("avant", "suffixe") and v)


def lignes_de(p: dict[str, Any]) -> Counter:
    c: Counter = Counter()
    for ligne in p.get("lignes") or []:
        c[ligne.get("ref")] += int(ligne.get("quantite") or 0)
    return c


def version_de(p: dict[str, Any]) -> dict[str, Any] | None:
    """Juge E18 (coordinateur 03/12 21 h 58) : la version ENTIÈRE d'une commande enregistrée, telle que la base la porte : les articles écrits (lignes prêtes : article, taille,
    choix, retraits, note, quantité), le mode, l'heure, l'adresse et sa zone, le client, le règlement, la note, la consigne au livreur, le total et le numéro (long et court).
    Écrite ici à la main, d'après ce qu'une commande porte (jamais lue du moteur). P8 : vide = inconnu ; sans commande enregistrée, ou sans mode, total ou numéro, la version
    est inconnue (``None``) et un « non » n'est jamais jugé seul. L'heure absente est une valeur connue (« au plus tôt », aucune heure voulue), pas un inconnu."""
    e = p.get("enregistree") or {}
    if not e or p.get("annulee") or e.get("annulee") or not p.get("mode") or any(e.get(k) in (None, "") for k in ("total", "numero", "numero_court")):
        return None

    def texte(v: Any) -> str:
        return json.dumps(v, sort_keys=True, ensure_ascii=False, default=str)

    articles: Counter = Counter()
    for l in p.get("lignes") or []:
        if l.get("attente") or not l.get("code"):
            continue  # une ligne qui attend sa taille n'est pas écrite : elle n'est pas dans la version (elle y entre à sa réponse)
        articles[(l.get("ref"), l.get("code"), texte(l.get("choix")), tuple(sorted(l.get("retires") or [])), l.get("note"), l.get("poids_g"))] += int(l.get("quantite") or 0)
    client = p.get("client") if isinstance(p.get("client"), dict) else {}
    zone = p.get("zone")
    return {
        "articles": articles, "mode": p.get("mode"), "heure": p.get("heure_voulue"), "adresse": texte(p.get("adresse")),
        "zone": zone.get("id") if isinstance(zone, dict) else zone,
        "client": (client.get("telephone"), client.get("prenom"), client.get("second_numero")), "paiement": texte(p.get("paiement")),
        "note": p.get("note"), "consigne_livreur": p.get("consigne_livreur"), "total": e.get("total"), "numero": e.get("numero"), "numero_court": e.get("numero_court"),
    }


def en_attente(p: dict[str, Any]) -> int:
    """Les articles dits avant le préalable (mode, adresse) : gardés de côté par le code (``dits_en_attente``), jamais perdus."""
    return sum(int(x.get("quantite") or 1) for x in p.get("dits_en_attente") or [] if isinstance(x, dict))


def question(p: dict[str, Any]) -> dict[str, Any]:
    q = CONV.question_de(p)
    return q if isinstance(q, dict) else {}


def finie(p: dict[str, Any]) -> bool:
    return bool(p.get("enregistree") or p.get("annulee"))


# --------------------------------------------------------------------------- les gestes (G1 à G37)


@dataclass(frozen=True)
class Geste:
    code: str
    nom: str
    dit: str | None  # ce que la personne dit ; None : la même fiche dans le même tour (G31)
    fiche: Callable[[dict[str, Any]], dict[str, Any] | None]  # None : pas de fiche (G35)
    effet: Callable[[Counter, dict[str, Any]], Counter | None]  # OBLIGATOIRE (Pierre 15) : le panier attendu ; ``None`` rendu = effet inconnu = le cas ÉCHOUE
    fusionnable: bool = True


def _ligne_1(p):
    lignes = p.get("lignes") or []
    return lignes[0] if lignes else None


def _n1(p):
    """Le numéro de la première ligne tel que le retour le montre au modèle (``n`` reste attaché à sa ligne : après un remplacement, la première ligne est la 2)."""
    l1 = _ligne_1(p)
    return int(l1["n"]) if l1 and l1.get("n") is not None else 1


def _plus(ref: str, n: int = 1):
    def effet(avant: Counter, p) -> Counter | None:
        c = Counter(avant)
        c[ref] += n  # § 17 l.407 : annuler = vider, un article dit après entre dans le panier vidé (DC5 est tombé)
        return c

    return effet


def _inchange(avant: Counter, p) -> Counter:
    return Counter(avant)


def _sans_ligne_1(avant: Counter, p) -> Counter | None:
    l1 = _ligne_1(p)
    if l1 is None:
        return Counter(avant)
    c = Counter(avant)
    c[l1["ref"]] -= int(l1.get("quantite") or 0)
    if p.get("enregistree") and not +c:
        return Counter(avant)  # DC4 + M2 : tout retirer d'une commande enregistrée, c'est l'annuler (la confirmation d'abord) : rien ne change
    return +c


def _ligne_1_a(q: int):
    def effet(avant: Counter, p) -> Counter | None:
        l1 = _ligne_1(p)
        if l1 is None:
            return Counter(avant)
        c = Counter(avant)
        c[l1["ref"]] += q - int(l1.get("quantite") or 0)
        return +c

    return effet


_GESTES_QUI_VISENT_UNE_LIGNE = frozenset({"G7", "G8", "G11", "G29"})  # Q-N8 (c) : leur effet lit la première ligne du panier (``_sans_ligne_1``, ``_ligne_1_a``) ; G9 est sans effet sur le compte


def _vide(avant: Counter, p) -> Counter:
    return Counter(avant) if p.get("enregistree") else Counter()  # DC4 + M2 (enregistrée : la confirmation d'abord)


REFS_DE_LA_CARTE: dict[str, str] = {}  # nom (sans casse) -> ref, pour les articles que le CODE ajoute (une proposition acceptée) ; posé par ``Partie``


def _ref_du_nom(nom: Any) -> str | None:
    return REFS_DE_LA_CARTE.get(str(nom or "").casefold()) or None


# Les questions dont « oui » ne touche pas au panier ; « oui » à une proposition ajoute l'article proposé.
# CMD-11 (99-a-valider ; coordinateur 03/12 12 h 18 et 13 h 12) et Q-N4 (Pierre 03/12 14 h 56) : « oui » à « c'est bon ? » après le changement d'une commande enregistrée garde la
# version écrite ; un « oui » à une question pas entendue ne vaut pas, la question est reposée : dans les deux cas, le panier ne bouge pas.
TYPE_CHANGEMENT_A_RELIRE = "changement_a_relire"  # écrit ici à la main (le type de la question du changement, ``registre.TYPE_CHANGEMENT_A_RELIRE``)
OUI_SANS_EFFET = {"relecture", "numero_affiche", "numero_dicte", "variante", "ambiguite", "etape", "heure_proposee", TYPE_CHANGEMENT_A_RELIRE}
CLE_VERSION_ACCORDEE_DU_JUGE = "__version_accordee_du_juge"  # posée par ``Partie`` dans l'état donné aux effets : le panier que le JUGE a vu accordé en dernier (jamais lu du moteur)


def _non(avant: Counter, p) -> Counter | None:
    """« non » : sans effet sur le panier, sauf à « c'est bon ? » après le changement d'une commande enregistrée. CMD-11 (décision du coordinateur 03/12 12 h 18, appliquant CMD-11 et
    P8 ; second audit 13 h 12) : au « non », la dernière version accordée revient (en base et dans le panier). La version accordée est celle que le juge a lui-même tenue
    (``Partie.version_accordee``) ; inconnue = effet inconnu = le cas échoue."""
    if question(p).get("type") != TYPE_CHANGEMENT_A_RELIRE:
        return Counter(avant)
    accordee = p.get(CLE_VERSION_ACCORDEE_DU_JUGE)
    return Counter(accordee) if accordee is not None else None


CLE_LIGNES_ACCORDEES_DU_JUGE = "__lignes_accordees_du_juge"  # Q-N9 (Pierre, 04/12) : posée par ``Partie`` : les lignes (numéro, article, quantité) de la version accordée tenue par le JUGE


def _compte_des_lignes(lignes: list[dict[str, Any]]) -> Counter:
    c: Counter = Counter()
    for l in lignes:
        c[l.get("ref")] += int(l.get("quantite") or 0)
    return +c


def _lignes_numerotees(p: dict[str, Any]) -> list[dict[str, Any]] | None:
    """Q-N9 : les lignes prêtes du panier avec leur numéro (``n``) ; une ligne sans numéro : inconnues (``None``, P8)."""
    lignes = [l for l in p.get("lignes") or [] if not l.get("attente")]
    if any(l.get("n") is None for l in lignes):
        return None
    return [{"n": int(l["n"]), "ref": l.get("ref"), "quantite": int(l.get("quantite") or 0)} for l in lignes]


def _par_numero_apres_le_non(ef, fragment: dict[str, Any]):
    """Q-N9 (Pierre, 04/12) : après un « non » qui a remis la version accordée, la suite de la fiche vise les lignes PAR LEUR NUMÉRO (lu avant le « non ») dans cette version ;
    un numéro absent est refusé, le reste passe (« Non, enlevez la première. » : la ligne 2 n'existe plus, la version accordée reste). Les lignes de la version, avec leurs numéros, ne
    sont connues que si le juge les a tenues (``CLE_LIGNES_ACCORDEES_DU_JUGE``) ; sinon l'effet du geste reste le sien (Q-N8 c)."""

    def effet(avant: Counter, vu: dict[str, Any]) -> Counter | None:
        if vu.get("lignes") != vu.get(CLE_LIGNES_ACCORDEES_DU_JUGE):
            return ef(avant, vu)
        return _effet_par_numero(fragment, avant, vu)

    return effet


def _panier_revenu(p: dict[str, Any], version: Counter, lignes_visees: bool = True) -> dict[str, Any] | None:
    """Juge E18 (coordinateur 03/12 21 h 58) : le panier vu par la suite d'une fiche dont le « non » vient de remettre la version accordée (``version``, en articles) : chaque ligne
    porte la quantité de la version. Un article sur plusieurs lignes, ou absent du panier : la ligne revenue n'est pas sûre, effet inconnu (``None``, le cas échoue).
    Q-N8 (c) (Pierre, 04/12 14 h 14) : quand la suite de la fiche ne vise aucune ligne (``lignes_visees`` faux : des ajouts seuls), ses ajouts se comptent sur la version accordée sans
    chercher de numéro de ligne (« Non, une margherita et une regina. » : la margherita accordée, plus une margherita et une regina)."""
    accordees = p.get(CLE_LIGNES_ACCORDEES_DU_JUGE)
    if accordees is not None and _compte_des_lignes(accordees) == +version:
        return {**p, "lignes": [dict(l) for l in accordees]}  # Q-N9 (Pierre, 04/12) : les lignes de la version accordée, avec LEURS numéros, tenues par le juge
    lignes = p.get("lignes") or []
    refs = [l.get("ref") for l in lignes]
    if len(refs) != len(set(refs)) or set(+version) - set(refs):
        return None if lignes_visees else {**p, "lignes": []}
    return {**p, "lignes": [{**l, "quantite": version[l.get("ref")]} for l in lignes if version[l.get("ref")] > 0]}


CLE_REPONSE_RECUE_AU_PREMIER_PASSAGE = "__reponse_recue_au_premier_passage"  # F61 : posée par le juge (jamais par le moteur) sur le retour qu'il réunit


def _avec_la_reponse_recue_avant(premier: dict[str, Any] | None, confirme: dict[str, Any] | None) -> dict[str, Any] | None:
    """Coordinateur 03/12 22 h 20 : « Non, enlevez tout. » : la réponse à « c'est bon ? » est reçue AVANT « vider » (qui attend ensuite sa confirmation, T80) ; le geste se juge sur
    les deux retours : la réponse reçue au premier (son fait, sa consigne), puis la fiche confirmée. Sans réponse reçue au premier, le retour confirmé seul (comme avant)."""
    recues = [x for x in (premier or {}).get("resultats") or [] if x.get("operation") == "reponse"]
    if not recues or confirme is None:
        return confirme
    # F61 (faibles du lot 3, lot 7) : la réponse est reçue au premier passage quand il ne la refuse pas ; rc5 juge alors le refus de la fiche repassée
    refusee_au_premier = any(isinstance(x, dict) and "reponse" in (x.get("cases") or []) for x in (premier or {}).get("refus") or [])
    return {**confirme, "resultats": [*recues, *(confirme.get("resultats") or [])], CLE_REPONSE_RECUE_AU_PREMIER_PASSAGE: not refusee_au_premier,
            "a_faire": " ; ".join(str(x) for x in ((premier or {}).get("a_faire"), confirme.get("a_faire")) if x)}


def _changement_a_relire_ouvert(p: dict[str, Any]) -> bool:
    """La question « c'est bon ? » d'un changement attend au registre (sans « oui » ni « non ») : la version accordée ne bouge pas (CMD-11, second audit du 03/12 13 h 12)."""
    return any(isinstance(q, dict) and q.get("type") == TYPE_CHANGEMENT_A_RELIRE for q in (CONV.de(p).get("questions_ouvertes") or {}).values())


def _oui_a_la_vente(avant: Counter, p, q: dict[str, Any]) -> Counter | None:
    """« oui » à une question de vente, selon ce que la QUESTION porte (L4-7, fiche de la vente additionnelle, lot 2 ; plan du lot 4 validé par Pierre le 03/12 : le juge
    change avec la règle) : plusieurs idées sans idée nommée : rien n'est pris (C13, la question reste) ; un supplément : il s'ajoute à sa ligne, les articles du panier ne
    changent pas (C15) ; une formule : elle prend la place de sa ligne (C12) ; sinon l'article proposé entre. Une idée inconnue de la carte : effet inconnu, le cas échoue."""
    idees = [str(i) for i in q.get("idees") or [] if i] or ([str(q["article_propose"])] if q.get("article_propose") else [])
    if len(idees) != 1 or q.get("geste") == "supplement":
        return Counter(avant)
    ref = _ref_du_nom(idees[0])
    if not ref:
        return None
    c = _plus(ref)(avant, p)
    if q.get("geste") == "formule":
        cibles = (p.get("proposition_en_plus") or {}).get("cibles") or []
        remplacee = next((l for l in p.get("lignes") or [] if cibles and l.get("n") == cibles[0]), None)
        if remplacee is None:
            return None
        c[remplacee.get("ref")] -= 1
        c = +c
    return c


def _oui(avant: Counter, p) -> Counter | None:
    """« oui » : ce qu'il fait au panier dépend de la question posée. Un type de question qui n'est pas dans la table = effet inconnu = le cas échoue."""
    q = question(p)
    t = q.get("type")
    if t == "annulation_enregistree":
        return Counter()  # § 17 l.407 : « oui » à l'annulation vide le panier (annuler = vider), plus de panier gardé derrière une commande annulée
    if t == "proposition":
        return _oui_a_la_vente(avant, p, q)
    if t in OUI_SANS_EFFET:
        return Counter(avant)
    return None


ARTICLES_DITS = {"margherita": MARGHERITA, "regina": REGINA}
ARTICLES_SANS_EFFET = {"bubble tea", "salmone"}  # 7c : les articles de G3 (inconnu) et G4 (ambigu, la question d'abord) : rejoués, ils ne changent pas le panier (leur effet, ``_inchange``)
QUESTIONS_SUR_UN_ARTICLE = ("variante", "ambiguite", "etape")


def _ajouts_deja_repondus(fiche: dict[str, Any], p: dict[str, Any]) -> Counter:
    """D01 et B4 (M6, appel 530), écrites : une fiche qui RÉPOND à une question sur un article (par un « oui » ou des mots) ET remet dans ``ajouter`` l'article de la ligne qui
    attend sa taille : la réponse le complète déjà, la case ``ajouter`` est refusée pour cet article (« un second exemplaire se dit après, avec sa quantité »)."""
    reponse = fiche.get("reponse")
    if not isinstance(reponse, dict) or question(p).get("type") not in QUESTIONS_SUR_UN_ARTICLE or not (reponse.get("valeurs") or reponse.get("sens") == "accepte"):
        return Counter()
    if reponse.get("question_id") != question(p).get("id"):
        return Counter()  # B1 : une réponse au mauvais numéro est écartée seule : ce n'est pas une réponse, l'article remis n'est pas refusé
    en_attente = {l.get("ref") for l in P.a_completer(p)}
    refuses: Counter = Counter()
    for a in fiche.get("ajouter") or []:
        ref = ARTICLES_DITS.get(str(a.get("article")).casefold())
        if ref in en_attente:
            refuses[ref] += int(a.get("quantite") or 1)
    return refuses


def _effet_par_numero(fiche: dict[str, Any], avant: Counter, p: dict[str, Any]) -> Counter | None:
    """Une fiche rejouée au tour suivant : retirer et changer visent des lignes PAR LEUR NUMÉRO ; un numéro qui n'existe plus n'est rien (refusé, le reste passe) ; ajouter ajoute."""
    lignes = {l.get("n"): l for l in p.get("lignes") or []}
    visees = [n for n in fiche.get("retirer_article") or [] if isinstance(n, int)] + [c.get("ligne") for c in fiche.get("changer_quantite") or [] if isinstance(c, dict)]
    conflit = len(visees) != len(set(visees))  # B4 (M6, RC5) : deux cases sur la même ligne sont refusées toutes les deux ; le reste de la fiche passe (7c : l'ajout aussi, comme ``fusion``)
    c = Counter(avant)
    for n in [] if conflit else fiche.get("retirer_article") or []:
        if n in lignes:
            c[lignes[n]["ref"]] -= int(lignes[n].get("quantite") or 0)
    for ch in [] if conflit else fiche.get("changer_quantite") or []:
        l = lignes.get(ch.get("ligne"))
        if l and ch.get("quantite"):
            c[l["ref"]] += int(ch["quantite"]) - int(l.get("quantite") or 0)
    for a in fiche.get("ajouter") or []:
        if str(a.get("article")).casefold() in ARTICLES_SANS_EFFET:
            continue
        ref = ARTICLES_DITS.get(str(a.get("article")).casefold())
        if ref is None:
            return None
        c[ref] += int(a.get("quantite") or 1)
    if p.get("enregistree") and not +c:
        return Counter(avant)
    return +c


def _rep(p, sens: str, **plus) -> dict | None:
    q = question(p)
    return {"reponse": {"question_id": q["id"], "sens": sens, **plus}} if q.get("id") else None


_CASES_QUI_CHANGENT_LE_PANIER = ("vider_le_panier", "annuler_la_commande", "annuler_une_commande_enregistree", "retirer_article", "changer_quantite")  # T34, écrites ici à la main
_CASES_QUI_SUIVENT_UNE_ANNULATION = ("ajouter", "retirer_article", "changer_quantite", "mode_de_retrait", "adresse", "commune", "consigne_livreur", "heure", "moyen_de_paiement", "rendu_sur", "part",
                                     "moyen_reste", "telephone", "second_numero", "prenom", "note_generale", "code_de_remise", "reduction_annoncee")  # T32, écrites ici à la main (jamais ``vider_le_panier``, ``reponse``, ``c_est_tout``)


_CASES_DE_FIN = ("moyen_de_paiement", "rendu_sur", "part", "moyen_reste", "telephone", "second_numero", "prenom")  # T32, écrites ici à la main : ouvertes seulement à la relecture


def _annulation_ambigue(fiche: dict[str, Any] | None, p: dict[str, Any]) -> bool:
    """T32 (Evan, 29/11 20 h 53 ; 10B-c C4 : l'annulation d'une commande enregistrée aussi) : la fiche annule ET dit un article, une valeur, une ligne changée ou un règlement : le code n'exécute rien (``annulation_ou_suite``), avant tout le reste.
    Les cases de la fin (règlement, numéro, prénom) n'ont d'objet qu'à partir de la relecture : avant, le code les écarte seules (B4) et elles ne rendent pas l'annulation ambiguë."""
    f = fiche or {}
    fin_ouverte = bool(p.get("relecture")) or p.get("etape") in ("accordee", "enregistree")
    return (f.get("annuler_la_commande") is True or f.get("annuler_une_commande_enregistree") is True) and any(f.get(c) not in (None, "", [], False) for c in _CASES_QUI_SUIVENT_UNE_ANNULATION if fin_ouverte or c not in _CASES_DE_FIN)


def _reponse_vivante(fiche: dict[str, Any], avant: dict[str, Any]) -> bool:
    """La réponse de la fiche vise la question posée dans cet état (sinon le code l'écarte seule, B1)."""
    reponse, q = fiche.get("reponse"), question(avant)
    return isinstance(reponse, dict) and bool(q.get("id")) and reponse.get("question_id") == q.get("id")


class FicheRefuseeEntiere(Counter):
    """Le panier attendu d'une fiche que le code refuse EN ENTIER avant toute case (B4, M9 : ``porte._lire``, refus « entier ») : rien n'y est pris, pas même un article de la carte."""


def _un_article_pris(fiche: dict[str, Any] | None, avant: dict[str, Any]) -> bool:
    """T45 (Pierre, 28/11 3 h 59, et reprise de l'audit) : comme ``porte._ranger_la_fiche_ajoutee``, la fiche compte pour « celle du tour d'avant » dès qu'un article de sa case
    ``ajouter`` est pris (une ligne posée, sa taille encore à demander comprise), même si le panier ne grossit pas : vidé avant dans la même fiche (« on vide et on annule, une
    margherita »), ou la même ligne retirée et remise (« remplacez-la par une regina »). Pas pris : un article inconnu ou ambigu (``ARTICLES_SANS_EFFET``, deux articles du même nom),
    ou celui que la réponse de la fiche complète déjà (D01, ``_ajouts_deja_repondus``)."""
    if not fiche:
        return False
    refuses = _ajouts_deja_repondus(fiche, avant)
    for a in fiche.get("ajouter") or []:
        nom = str(a.get("article")).casefold()
        ref = None if nom in ARTICLES_SANS_EFFET else ARTICLES_DITS.get(nom) or _ref_du_nom(nom)
        if ref and not refuses.get(ref):
            return True
    return False


def _avec_ligne(f):
    return lambda p: f(p) if _ligne_1(p) else None


GESTES: dict[str, Geste] = {g.code: g for g in (
    Geste("G1", "un article complet", "une regina normale", lambda p: {"ajouter": [{"article": "regina", "quantite": 1, "variante": "Normale"}]}, _plus(REGINA)),
    Geste("G2", "un article sans sa taille", "une regina", lambda p: {"ajouter": [{"article": "regina", "quantite": 1}]}, _plus(REGINA)),
    Geste("G3", "un article inconnu", "un bubble tea", lambda p: {"ajouter": [{"article": "bubble tea", "quantite": 1}]}, _inchange),
    Geste("G4", "un article ambigu", "une salmone", lambda p: {"ajouter": [{"article": "salmone", "quantite": 1}]}, _inchange),  # deux « Salmone » sur la carte de Casa : la question d'abord
    Geste("G5", "deux articles d'un coup", "une margherita normale et une regina normale",
          lambda p: {"ajouter": [{"article": "margherita", "quantite": 1, "variante": "Normale"}, {"article": "regina", "quantite": 1, "variante": "Normale"}]},
          lambda a, p: _plus(REGINA)(_plus(MARGHERITA)(a, p), p)),
    Geste("G6", "le même article redit", "encore une margherita normale",
          lambda p: {"ajouter": [{"article": "margherita", "quantite": 1, "variante": "Normale"}]}, _plus(MARGHERITA)),
    Geste("G7", "retirer une ligne", "enlevez la première", _avec_ligne(lambda p: {"retirer_article": [_n1(p)]}), _sans_ligne_1),
    Geste("G8", "changer une quantité", "en fait mettez-en deux", _avec_ligne(lambda p: {"changer_quantite": [{"ligne": _n1(p), "quantite": 2}]}), _ligne_1_a(2)),
    Geste("G9", "changer une taille", "en fait la mega", _avec_ligne(lambda p: {"changer_quantite": [{"ligne": _n1(p), "variante": "Mega"}]}), _inchange),
    Geste("G10", "retirer et changer la même ligne", "enlevez-la, non mettez-en deux",
          _avec_ligne(lambda p: {"retirer_article": [_n1(p)], "changer_quantite": [{"ligne": _n1(p), "quantite": 2}]}), _inchange, fusionnable=False),  # B4 : les deux cases refusées
    Geste("G11", "remplacer", "remplacez-la par une regina normale",
          _avec_ligne(lambda p: {"retirer_article": [_n1(p)], "ajouter": [{"article": "regina", "quantite": 1, "variante": "Normale"}]}),
          lambda a, p: _plus(REGINA)(_sans_ligne_1(a, {**p, "enregistree": None}), p)),  # remplacer n'est jamais tout retirer
    Geste("G12", "vider", "on recommence tout", lambda p: {"vider_le_panier": True}, _vide),
    Geste("G13", "annuler", "annulez tout", lambda p: None if finie(p) else {"annuler_la_commande": True}, _vide),
    Geste("G14", "vider et annuler ensemble", "on vide et on annule", lambda p: None if finie(p) else {"vider_le_panier": True, "annuler_la_commande": True}, _vide),
    Geste("G15", "changer de mode", "finalement en livraison", lambda p: {"mode_de_retrait": "emporter" if p.get("mode") == "livraison" else "livraison"}, _inchange),
    Geste("G16", "adresse dans la zone", "au 12 rue de la République à Senlis", lambda p: {"adresse": "12 rue de la République", "commune": "Senlis"}, _inchange),
    Geste("G17", "adresse hors zone", "au 8 rue Solférino à Compiègne", lambda p: {"adresse": "8 rue Solférino", "commune": "Compiègne"}, _inchange),
    Geste("G18", "heure", "pour dix-neuf heures", lambda p: {"heure": "dix-neuf heures"}, _inchange),
    Geste("G19", "règlement, numéro, prénom ensemble", f"par carte, {DIT_DU_NUMERO}, c'est Léa",
          lambda p: {"moyen_de_paiement": "carte_bancaire", "telephone": "0612345678", "prenom": "Léa"}, _inchange),
    Geste("G20", "c'est tout", "c'est tout", lambda p: {"c_est_tout": True}, _inchange),
    Geste("G21", "c'est tout redit", "c'est tout je vous dis", lambda p: {"c_est_tout": True}, _inchange),
    Geste("G22", "annuler la commande enregistrée", "annulez ma commande", lambda p: {"annuler_une_commande_enregistree": True} if p.get("enregistree") else None, _inchange),  # DC4 : premier temps, la question
    Geste("G23", "oui", "oui", lambda p: _rep(p, "accepte"), _oui),
    Geste("G24", "non", "non", lambda p: _rep(p, "refuse"), _non),  # CMD-11 : « non » à « c'est bon ? » d'un changement : la version accordée revient
    Geste("G25", "autre sans rien", "euh", lambda p: _rep(p, "autre"), _inchange),
    Geste("G26", "autre avec des mots", "la grande", lambda p: _rep(p, "autre", valeurs=["la grande"]), _inchange),
    Geste("G27", "réponse au mauvais numéro", "oui", lambda p: {"reponse": {"question_id": "Q-99", "sens": "accepte"}} if question(p) else None, _inchange),
    Geste("G28", "réponse sans question", "oui", lambda p: None if question(p) else {"reponse": {"question_id": "Q-1", "sens": "accepte"}}, _inchange),
    Geste("G29", "un changement seul pendant une question", "en fait mettez-en deux",
          lambda p: {"changer_quantite": [{"ligne": _n1(p), "quantite": 2}]} if question(p) and _ligne_1(p) else None, _ligne_1_a(2)),
    Geste("G30", "fiche vide", "d'accord", lambda p: {}, _inchange, fusionnable=False),
    Geste("G31", "la même fiche rejouée dans le tour", None, lambda p: "rejouer", _inchange, fusionnable=False),
    Geste("G32", "la même fiche au tour suivant", "je répète", lambda p: "rejouer", _inchange, fusionnable=False),  # l'effet du rejeu est calculé par ``Partie`` (celui du geste rejoué)
    Geste("G33", "fiche corrigée après un refus partiel", None, lambda p: "corriger", _inchange, fusionnable=False),
    Geste("G34", "fiche mal formée", "non", lambda p: {"reponse": {"question_id": question(p).get("id", "Q-1"), "sens": "refuse}"}}, _non, fusionnable=False),  # B5 : « refuse} » se lit « refuse » ; CMD-11 : comme G24
    Geste("G35", "phrase sans outil (pas compris)", "pardon ?", lambda p: None, _inchange, fusionnable=False),
    Geste("G36", "détour (rendre la main, retour)", "et pour réserver ?", lambda p: None, _inchange, fusionnable=False),
    # L4-6 (fiche de la vente, geste 16 ; décision 11 d'Evan, V-1) : refus sec ou client pressé : la réponse « non » (s'il y a une question) et la case ``presse`` ;
    # le panier ne bouge pas (sauf le « non » à « c'est bon ? », comme G24). La case n'est montrée qu'avec des lignes, tant que la vente est ouverte, hors commande enregistrée
    Geste("G37", "non non juste ça (pressé)", "non non, juste ça",
          lambda p: {**(_rep(p, "refuse") or {}), "presse": True} if p.get("lignes") and not (p.get("vente_coupee") or p.get("presse") or p.get("enregistree")) else None, _non),
)}

# Les gestes qui écrivent une fiche de ce qu'a dit la personne (ceux qui se fusionnent : « oui » + article, changement + « c'est tout »…)
FUSIONNABLES = [g for g in GESTES.values() if g.fusionnable]


# --------------------------------------------------------------------------- les états (E0 à E18), atteints par recette

# L4-7 (fiche de la vente, lot 2 ; F13 « fin de commande ») : « c'est tout » pose la question de fin (deux idées de dessert) ; le pas « fin » de la recette la refuse
# (« non merci », G24), comme la recette refuse déjà la question après l'article : les états de la relecture et après (E11 à E18) restent ceux d'avant
RECETTES: dict[str, list[str]] = {
    "E0": [],
    "E1": ["mode:emporter"],
    "E2": ["mode:livraison"],
    "E3": ["mode:livraison", "G17"],
    "E4": ["mode:emporter", "margherita", "G24"],
    "E5": ["mode:emporter", "margherita_sans_taille"],
    "E6": ["mode:emporter", "G4"],
    "E7": ["mode:emporter", "margherita"],
    "E8": ["mode:emporter", "formule"],  # « un menu entreprise » : Casa Italia a la formule à étapes « Menu Entreprise » (pizza, boisson), servie de 11 h à 14 h
    "E9": ["mode:emporter"],  # le même geste que E1, mais l'horloge est celle d'un jeudi à 15 h (``FERMETURE``) : Casa est fermé de 14 h à 18 h, la commande est planifiable
    "E10": ["mode:livraison", "adresse:Chantilly", "margherita"],
    "E11": ["mode:emporter", "margherita", "G24", "fin"],
    "E12": ["mode:emporter", "margherita", "G24", "fin", "G25"],
    "E13": ["mode:emporter", "margherita", "G24", "fin", "G23"],
    "E14": ["mode:emporter", "margherita", "G24", "fin", "relu_par_carte"],
    "E15": ["mode:emporter", "margherita", "G24", "fin", "relu_par_carte", "G23"],
    "E16": ["mode:emporter", "margherita", "G24", "fin", "relu_par_carte", "G23", "prenom"],
    "E17": ["mode:emporter", "margherita", "G24", "fin", "relu_par_carte", "G23", "prenom", "G22", "G23"],  # DC4 : « annulez », puis « oui »
    "E18": ["mode:emporter", "margherita", "G24", "fin", "relu_par_carte", "G23", "prenom", "G8"],
}
ETATS = tuple(RECETTES)
FERMETURE = datetime(2026, 11, 12, 15, 0, tzinfo=ZoneInfo("Europe/Paris"))  # jeudi 15 h : Casa Italia est fermé (11 h à 14 h, 18 h à 22 h 30) ; E9 se joue sous cette horloge
# T47 (Pierre, 28/11) : les suites tirées se jouent à heure fixe, leur résultat ne dépend plus de l'heure du lancement. Vendredi midi : Casa Italia est ouvert, « pour dix-neuf
# heures » (G18) est acceptée (à 20 h elle serait refusée). E9 garde sa propre horloge (``FERMETURE``, posée par ``jouer`` par-dessus celle-ci)
OUVERTURE = datetime(2026, 11, 13, 12, 0, tzinfo=ZoneInfo("Europe/Paris"))
# Ce que l'état doit montrer une fois la recette jouée ; sinon l'état n'est PAS atteint (dit au rapport, jamais compté comme vert).
ATTEINT: dict[str, Callable[[dict], bool]] = {
    "E0": lambda p: not p.get("mode") and not p.get("lignes"),
    "E1": lambda p: p.get("mode") == "emporter" and not p.get("lignes"),
    "E2": lambda p: p.get("mode") == "livraison" and not p.get("lignes"),
    "E3": lambda p: p.get("mode") == "livraison",
    "E4": lambda p: bool(p.get("lignes")) and not question(p) and not P.a_completer(p),
    "E5": lambda p: question(p).get("type") == "variante",
    "E6": lambda p: question(p).get("type") == "ambiguite",
    "E7": lambda p: question(p).get("type") == "proposition",
    "E8": lambda p: question(p).get("type") == "etape" and any(l.get("formule_id") for l in p.get("lignes") or []),  # une formule dont une étape attend son choix
    "E9": lambda p: question(p).get("type") == "heure_proposee" and not p.get("lignes"),  # fermé, planifiable : l'heure de la réouverture est proposée
    "E10": lambda p: p.get("mode") == "livraison" and bool(p.get("lignes")),
    "E11": lambda p: question(p).get("type") == "relecture",
    "E12": lambda p: bool(p.get("lignes")) and p.get("etape") != "accordee",
    "E13": lambda p: p.get("etape") == "accordee" and not P.moyen_du_paiement(p),
    "E14": lambda p: question(p).get("type") == "numero_affiche",
    "E15": lambda p: not p.get("enregistree") and p.get("etape") == "accordee",
    "E16": lambda p: bool(p.get("enregistree")) and not p.get("annulee"),
    "E17": lambda p: bool(p.get("annulee")) or (p.get("enregistree") or {}).get("annulee") is True,
    "E18": lambda p: bool(p.get("enregistree")) and lignes_de(p).get(MARGHERITA) == 2,
}


class Partie:
    """Une partie : un Essai neuf (un appelant neuf, la règle E30 d'une commande active par appel), sa recette, puis les gestes, chacun observé."""

    compteur = itertools.count(1)

    def __init__(self, monde, monkeypatch):
        self.e = Essai(monde, monkeypatch, appelant=f"+3361{next(Partie.compteur):07d}")
        self.monkeypatch = monkeypatch
        self.observations: list[Observation] = []
        self.journal: list[str] = []  # ce que le code a dit, tour après tour (RC3)
        self.derniere_fiche: dict[str, Any] | None = None
        self.dernier_effet: Callable | None = None  # l'effet de la dernière fiche jouée (G32 la rejoue au tour suivant : même effet)
        # (tour, fiche, sa réponse visait la question posée) de la dernière fiche qui ajoute et que le juge a attendue APPLIQUÉE (PE-1), et des fiches refaites dans ce même tour avec la
        # même case ``ajouter`` (R2 : la case déjà faite n'est pas rejouée, la fiche refaite compte aussi pour « la même au tour d'après »)
        self.ajoutees: list[tuple[int, dict[str, Any], bool]] = []
        self.fiche_du_tour: dict[str, Any] | None = None  # la fiche déjà jouée dans le tour en cours (G31 la rejoue dans CE tour ; un nouveau tour la rend au suivant, G32)
        self.attendu: Counter | None = Counter()
        self.base_d_avant: dict[str, Any] | None = None  # T15 (b) : la base lue à l'observation d'avant
        self.version_accordee: Counter | None = None  # CMD-11 : le panier de la commande enregistrée quand aucun changement n'attendait son « c'est bon ? » (tenu par le juge)
        self.version_accordee_entiere: dict[str, Any] | None = None  # juge E18 (coordinateur 03/12 21 h 58) : la même version, entière (``version_de``)
        self.base_accordee: dict[str, Any] | None = None  # coordinateur 04/12 00 h 41 : la même version telle que ``resto_commande`` la portait (la base ENTIÈRE)
        self.lignes_accordees: list[dict[str, Any]] | None = None  # Q-N9 (Pierre, 04/12) : la même version, ligne par ligne avec son numéro (``_lignes_numerotees``)
        for x in [*monde.carte.get("produits", []), *(monde.carte.get("formules") or [])]:
            cle = str(x["nom"]).casefold()
            REFS_DE_LA_CARTE[cle] = x["id"] if REFS_DE_LA_CARTE.get(cle, x["id"]) == x["id"] else ""  # deux articles du même nom : pas de ref sûre

    @property
    def p(self) -> dict[str, Any]:
        return self.e.p

    def fiche_de_l_appel_tour(self) -> int:
        return int(self.e.fiche_de_l_appel.get(CONTRAT.CLE_DU_TOUR) or 0)

    def _identique_au_tour_d_avant(self, fiche: dict[str, Any] | None, avant: dict[str, Any]) -> bool:
        """PE-1 (Q1/Q2 c, Pierre 26/11 ; ``bilan-point-d-etape-7b-c.md:274``) : la fiche qui ajoute, mot pour mot celle que le juge a attendue appliquée au tour d'avant (tour d'avant exactement), ou la fiche refaite dans ce tour-là (R2),
        n'est pas appliquée : le modèle demande « un de plus ou le même ? » (rien ne change, ni l'ajout ni les retraits de la même fiche). Un refus jugé n'est jamais « appliquée » : à la fiche
        suivante la même s'applique (« un autre »), le juge ne regarde que ce qu'il a lui-même attendu. « Mot pour mot » compte la réponse : une réponse qui visait la question posée au tour
        d'avant et ne vise plus rien au rejeu est écartée SEULE (B1), la fiche qui reste n'est plus celle d'avant : elle s'applique.
        T34 (Pierre, 27/11 10 h 49, ``decisions-du-coordinateur.md``) : « mot pour mot » devient « les articles seuls » : la même case ``ajouter``, avec ou sans les autres cases
        (paiement, prénom, mode, réponse), est la même fiche ; sauf la fiche qui change aussi le panier (vider, annuler, retirer, changer une ligne), comparée mot pour mot.
        T34 R1 (audit du 27/11, aligné sur ``porte._articles_completes_par_la_reponse``) : seule la fiche dont la réponse complète TOUS ses articles est dispensée (D01 les refuse,
        ``_ajouts_deja_repondus`` : des valeurs ou ``accepte``) ; une réponse ``autre`` sans valeur ne dispense rien, un autre article redit à côté reste jugé sur les articles."""
        if not fiche or not fiche.get("ajouter") or _annulation_ambigue(fiche, avant):  # T32 : la garde de l'annulation ambiguë passe avant « article déjà noté »
            return False
        if sum(_ajouts_deja_repondus(fiche, avant).values()) == sum(int(a.get("quantite") or 1) for a in fiche["ajouter"]):
            return False  # la regina redite avec sa taille : la réponse la complète, rien n'entre deux fois
        precedent = self.fiche_de_l_appel_tour() - 1
        articles_seuls = not any(fiche.get(c) not in (None, "", [], False) for c in _CASES_QUI_CHANGENT_LE_PANIER)
        return any(tour == precedent and ((dite == fiche and vivante == _reponse_vivante(fiche, avant)) or (articles_seuls and dite.get("ajouter") == fiche["ajouter"]))
                   for tour, dite, vivante in self.ajoutees)

    def _ranger_la_fiche_ajoutee(self, fiche: dict[str, Any] | None, avant: dict[str, Any], appliquee: bool, vue: bool = False) -> None:
        """La fiche qui ajoute et que le juge attend appliquée devient « celle du tour d'avant » pour le tour suivant ; la fiche refaite dans le même tour avec la même case ``ajouter``
        (G33, reprise R2 de l'audit PE-1) s'y ajoute : redite au tour d'après, elle n'est pas appliquée non plus. T36 (Evan, 29/11 20 h 55) : ``vue`` : la fiche redite avec une information
        neuve n'ajoute rien mais est « vue au tour N » (``porte._ranger_l_article_redit``) : recopiée encore au tour d'après, elle est la même fiche."""
        if not fiche or not fiche.get("ajouter"):
            return
        tour, entree = self.fiche_de_l_appel_tour(), (self.fiche_de_l_appel_tour(), copy.deepcopy(fiche), _reponse_vivante(fiche, avant))
        if vue:
            self.ajoutees.append(entree)
        elif appliquee:
            self.ajoutees = [x for x in self.ajoutees if x[0] == tour] + [entree]  # T28 (a) : comme le code, plusieurs fiches ; la liste ne se vide qu'au changement de tour
        elif any(t == tour and dite.get("ajouter") == fiche["ajouter"] for t, dite, _ in self.ajoutees):
            self.ajoutees.append(entree)

    def _compter_la_fin(self) -> list[int]:
        """L'espion de l'invariant « un seul finaliser par fiche » : chaque passage de la commande à sa fin, dans la fiche jouée, y est compté."""
        from api.services.commande import moteur

        appels: list[int] = []
        original = getattr(moteur.finaliser, "__wrapped_original__", moteur.finaliser)

        async def espion(*a, **k):
            appels.append(1)
            return await original(*a, **k)

        espion.__wrapped_original__ = original  # type: ignore[attr-defined]
        self.monkeypatch.setattr(moteur, "finaliser", espion)
        return appels

    async def _executer(self, nom: str, dit: str | None, fiche: dict[str, Any] | None, effet, rejeu: bool = False) -> Observation:
        e = self.e
        avant = copy.deepcopy(self.p)
        if dit is not None:
            e.dit(dit)
            self.fiche_du_tour = None
        retour, textes, decision, consigne, duree, nombre_de_fins = None, {}, None, None, 0.0, 0
        identique = self._identique_au_tour_d_avant(fiche, avant)
        effet_juge = _inchange if identique else effet
        attendu = effet_juge(lignes_de(avant), {**avant, CLE_VERSION_ACCORDEE_DU_JUGE: self.version_accordee, CLE_LIGNES_ACCORDEES_DU_JUGE: self.lignes_accordees}) if effet_juge is not None else None
        # « appliquée » : le juge attend qu'un article de la case ``ajouter`` soit PRIS (T45 : le drapeau du code, ``porte._ranger_la_fiche_ajoutee``, jamais l'écart net du panier) ;
        # une fiche identique, refusée en entier ou à l'effet inconnu ne prend rien ; un retrait seul, ou un article inconnu, n'en fait pas une
        pris = attendu is not None and not identique and not isinstance(attendu, FicheRefuseeEntiere) and _un_article_pris(fiche, avant)
        avant_le_rangement = list(self.ajoutees)
        self._ranger_la_fiche_ajoutee(fiche, avant, pris, vue=identique and _info_neuve(fiche))
        rangees_ici = [x for x in self.ajoutees if not any(x is y for y in avant_le_rangement)]
        if fiche is not None:
            arguments = {"a_dire": ANNONCE, **fiche}
            debut = time.perf_counter()
            appels_de_la_fin = self._compter_la_fin()
            retour = await e.fiche(**fiche) if fiche else await e.fiche()
            if (fiche.get("annuler_la_commande") or fiche.get("vider_le_panier")) and "confirmation_necessaire" in {x.get("raison") for x in (retour or {}).get("refus") or []}:
                e.dit("oui, celle-là")
                tour_apres = self.fiche_de_l_appel_tour()  # le « oui » a ouvert un tour : la fiche confirmée est appliquée à CE tour, d'où se lit « le tour d'avant » (T45)
                self.ajoutees = [(tour_apres, x[1], x[2]) if any(x is r for r in rangees_ici) else x for x in self.ajoutees]
                premier = retour
                retour = await e.fiche(**fiche, confirme=True)  # T80 : « annulez » ou « videz » devant un panier qui a des lignes : le client confirme, la même fiche est redite avec ``confirme`` (comme ``annuler_en_confirmant``)
                retour = _avec_la_reponse_recue_avant(premier, retour)
            nombre_de_fins = len(appels_de_la_fin)
            duree = (time.perf_counter() - debut) * 1000
            textes = dict(e.fiche_de_l_appel.get(PAROLE.CLE_TEXTES_DU_CODE) or {})
            decision = PF.decider_apres_la_fiche(e.fiche_de_l_appel, retour, arguments)
            self.derniere_fiche = self.fiche_du_tour = dict(fiche)
            if not rejeu and dit is not None:
                self.dernier_effet = effet  # G31 (dans le même tour) ne change pas ce que « je répète » rejouerait
        else:
            consigne = R.consigne_de_relance(self.p, e.fiche_de_l_appel, PAROLE.etat_du_tour(e.fiche_de_l_appel))
        base, prise = await self._lire_la_base()
        o = Observation(nom, avant, copy.deepcopy(self.p), retour, textes, decision, attendu, fiche, duree, consigne, base, prise, nombre_de_fins if fiche is not None else 0,
                        relance_du_fait=PAROLE.etat_du_tour(e.fiche_de_l_appel).relance_du_fait, identique=identique, base_avant=self.base_d_avant,
                        version_accordee=None if self.version_accordee is None else Counter(self.version_accordee),
                        version_accordee_entiere=copy.deepcopy(self.version_accordee_entiere), base_accordee=copy.deepcopy(self.base_accordee))
        self.base_d_avant = base
        self.observations.append(o)
        # CMD-11 (second audit, coordinateur 03/12 13 h 12) : la version de référence ne bouge qu'à un « oui » (ou quand la question du changement tombe) : tant que « c'est bon ? » attend,
        # la version accordée gardée reste ; enregistrée sans question de changement ouverte, le panier est la version accordée
        if not self.p.get("enregistree") or self.p.get("annulee"):
            self.version_accordee = self.version_accordee_entiere = self.base_accordee = self.lignes_accordees = None
        elif not _changement_a_relire_ouvert(self.p):
            self.version_accordee, self.version_accordee_entiere, self.base_accordee = lignes_de(self.p), version_de(self.p), copy.deepcopy(base)
            self.lignes_accordees = _lignes_numerotees(self.p)
        # C6 n° 5 (décision d'Evan 25/11 9 h 30) : un fait accompli neuf est dit par le modèle, suivi de la question M108 du code ; ce que la personne entend de neuf est ce fait (gardé au journal)
        fait = (o.textes or {}).get("fait_accompli")  # B9 : les faits du fait accompli (plus une phrase) ; deux fois les mêmes faits = redit
        self.journal.append(" ".join(x for x in ((json.dumps(fait, sort_keys=True, ensure_ascii=False) if fait else None), o.dit_par_le_code) if x))
        return o

    async def _lire_la_base(self) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """Ce que ``resto_commande`` (et ses lignes) et la prise ont de la commande du panier : la vérité en base, jamais le seul panier en mémoire (Pierre 15)."""
        numero = (self.p.get("enregistree") or {}).get("numero")
        if not numero:
            return None, None
        e = self.e
        base = await commande_complete(e.monde.c, e.monde.a, numero)
        recues = [c for c in getattr(e.source.prise, "recues", []) if str(c.get("numero")) == str(numero)]
        return base, (copy.deepcopy(recues[-1]) if recues else None)

    async def finir_l_appel(self) -> list[Faute]:
        """§ 17 : la fin de l'appel jouée par le vrai crochet des modules (``Essai.finir_l_appel``), puis jugée (``rc_base_fin``)."""
        await self.e.finir_l_appel()
        return await self.juger_la_fin()

    async def juger_la_fin(self) -> list[Faute]:
        numero = (self.p.get("enregistree") or {}).get("numero")
        base = await commande_complete(self.e.monde.c, self.e.monde.a, numero) if numero else None
        lignes = await self.e.monde.c.fetch("SELECT numero::text AS numero, statut FROM mark.resto_commande WHERE appel_id = $1", str(self.e.ctx.run_id))
        return rc_base_fin(self.p, base, list(getattr(self.e.source.prise, "recues", [])), [(r["numero"], r["statut"]) for r in lignes], self.base_d_avant)

    def _effet_du_rejeu(self):
        """G32 : « je répète » rejoue la fiche d'avant au tour suivant : l'effet est celui de ce geste. 7c : une réponse au numéro d'une question qui n'est plus posée est écartée SEULE
        (B1 : le reste de la fiche passe, ses articles entrent) ; une réponse qui vise maintenant la proposition posée est un « oui » à elle (``_oui`` : l'article proposé entre)."""
        fiche = self.derniere_fiche or {}
        if _annulation_ambigue(fiche, self.p):
            return lambda avant, p: FicheRefuseeEntiere(avant)  # Q-N8 (b) (Pierre, 04/12 14 h 14) : T32, la fiche ambiguë redite est refusée en entier, le panier ne bouge pas
        reponse = fiche.get("reponse")
        q = question(self.p)
        vivante = _reponse_vivante(fiche, self.p)
        if isinstance(reponse, dict) and not vivante:
            return (lambda avant, p: _effet_par_numero(fiche, avant, p)) if fiche.get("retirer_article") or fiche.get("changer_quantite") or fiche.get("ajouter") else _inchange
        if vivante and reponse.get("sens") == "accepte" and q.get("type") == "proposition":
            return lambda avant, p: (lambda c: None if c is None else _oui(c, p))(_effet_par_numero(fiche, avant, p))
        if fiche.get("retirer_article") or fiche.get("changer_quantite"):
            # Les numéros de ligne restent attachés à LEUR ligne : rejoués, ils visent la ligne d'avant, qui n'existe plus si elle a été retirée ou remplacée
            return lambda avant, p: _effet_par_numero(fiche, avant, p)
        return self.dernier_effet

    async def geste(self, code: str) -> Observation | None:
        """Joue un geste ; None : sans objet dans cet état (rien n'est joué)."""
        g = GESTES[code]
        f = g.fiche(self.p)
        if f == "rejouer":
            deja = self.fiche_du_tour if g.dit is None else self.derniere_fiche
            if deja is None:
                return None
            return await self._executer(g.code, g.dit, dict(deja), _inchange if g.dit is None else self._effet_du_rejeu(), rejeu=True)
        if f == "corriger":
            # Une fiche refusée en partie (un téléphone que la personne n'a pas dit), puis la même, corrigée : l'article n'entre qu'une fois.
            await self._executer("G33a", "une regina normale", {"ajouter": [{"article": "regina", "quantite": 1, "variante": "Normale"}], "telephone": "0699999999"},
                                 _plus(REGINA))
            return await self._executer("G33", None, {"ajouter": [{"article": "regina", "quantite": 1, "variante": "Normale"}]}, _inchange)
        if f is None and code not in ("G35", "G36"):
            return None
        if code == "G36":
            self._verifier_le_detour()  # G36 : le détour est routé par le code, pas par le modèle (lot 5, R4)
        return await self._executer(g.code, g.dit, f, g.effet)

    def _verifier_le_detour(self) -> None:
        """G36 (lot 5, R4) : « et pour réserver ? » pendant une commande. L'accueil passe la main à la réservation (permis), la réservation rend la main (``rendre_la_main``) : le code
        ramène l'appel à l'agent qui TIENT la commande ouverte (``porteur_de_l_action_ouverte``), sinon à l'accueil ; et l'accueil a le droit de repasser par la commande. Le panier ne bouge pas."""
        accueil, commande, reservation = 299, 300, 301
        fiche = self.e.fiche_de_l_appel
        en_cours = bool((self.p.get("lignes") or self.p.get("mode")) and not self.p.get("enregistree") and not self.p.get("annulee"))
        PASSATIONS.noter_le_porteur(fiche, "commande", commande)  # l'agent de la commande a écrit la fiche
        for de, vers, raison in ((accueil, commande, "passer_a_l_agent_commande"), (commande, accueil, "retour"), (accueil, reservation, "passer_a_l_agent_reservation")):
            assert PASSATIONS.refus_de_passation(fiche, {}, de=de, vers=vers, raison=raison) is None, f"G36 : la passation {de} vers {vers} est refusée"
            PASSATIONS.tracer_passation(fiche, de=de, vers=vers, raison=raison, refusee=False, issue="completed")
        porteur = PASSATIONS.porteur_de_l_action_ouverte(fiche, sauf=reservation)  # la réservation rend la main : à qui le code ramène-t-il l'appel ?
        assert porteur == (commande if en_cours else None), f"G36 : l'appel doit revenir à l'agent de la commande ouverte ({en_cours}), le code a dit {porteur}"
        if en_cours:
            assert PASSATIONS.refus_de_passation(fiche, {}, de=accueil, vers=commande, raison="passer_a_l_agent_commande") is None, "G36 : repasser par la commande est permis"

    async def fusion(self, codes: tuple[str, ...]) -> Observation | None:
        """Plusieurs choses dites à la fois : les fiches de 2 ou 3 gestes réunies dans UNE fiche (là où sont nés C2, C3, C8, C9 et l'appel 450)."""
        fiche: dict[str, Any] = {}
        dits, effets = [], []
        fragments: dict[str, dict[str, Any]] = {}  # Q-N9 : la part de la fiche de chaque geste (ses numéros de ligne, lus AVANT le « non »)
        for code in codes:
            g = GESTES[code]
            f = g.fiche(self.p)
            if not isinstance(f, dict) or not f:
                return None
            fragments[code] = f
            for cle, valeur in f.items():
                if cle in fiche and isinstance(valeur, list):
                    fiche[cle] = fiche[cle] + valeur
                elif cle in fiche:
                    return None  # deux valeurs pour la même case : pas une fusion, un conflit (G10 le joue)
                else:
                    fiche[cle] = valeur
            dits.append(g.dit or "")
            effets.append(g.effet)
        # Juge E18 (coordinateur 03/12 21 h 58) : l'ordre du CODE (``porte.ORDRE_DES_CASES``) fait la réponse avant les articles et les informations ; « non » à « c'est bon ? »
        # remet d'abord la version accordée, ce que la même fiche dit ensuite s'y applique (« Non, et une regina. » : la margherita accordée ET la regina)
        repond = {code for code in codes if isinstance(GESTES[code].fiche(self.p), dict) and "reponse" in GESTES[code].fiche(self.p)}

        visees = [n for n in fiche.get("retirer_article") or [] if isinstance(n, int)] + [c.get("ligne") for c in fiche.get("changer_quantite") or [] if isinstance(c, dict)]
        conflit = len(visees) != len(set(visees))  # B4 (M6, RC5) : deux cases sur la même ligne sont refusées toutes les deux ; le reste de la fiche passe
        sans_conflit = {"G7": _inchange, "G8": _inchange, "G9": _inchange, "G29": _inchange, "G11": lambda a, p: _plus(REGINA)(a, p)}
        lignes_visees = bool(_GESTES_QUI_VISENT_UNE_LIGNE & set(codes))  # Q-N8 (c) (Pierre, 04/12 14 h 14) : des ajouts seuls après un « non » se comptent sur la version accordée

        def effet(avant: Counter, p) -> Counter | None:
            # L'ordre du CODE (``porte.ORDRE_DES_CASES``, jamais celui de la personne) : vider et annuler d'abord, puis le reste. § 17 l.407 (DC5 est tombé) : annuler = vider le panier,
            # ce que la même fiche dit ensuite entre dans le panier vidé.
            if _annulation_ambigue(fiche, p):
                return FicheRefuseeEntiere(avant)  # T32 : « une regina, et annulez tout » : rien n'est exécuté, ni l'annulation ni le reste ; le panier d'avant revient
            annule_ici = bool({"G13", "G14"} & set(codes)) or ("G23" in codes and question(p).get("type") == "annulation_enregistree")  # DC4 : le « oui » de la fiche confirme l'annulation
            if isinstance(fiche.get("reponse"), dict) and "sens" in fiche["reponse"] and question(p).get("type") == "etape":
                return FicheRefuseeEntiere(avant)  # B4 (M9) : à une étape de formule la réponse se dit dans ``valeurs`` ; ``reponse.sens`` n'est pas montré : une sous-case sans objet refuse la fiche entière
            if p.get("enregistree") and "G15" in codes and p.get("mode") != "livraison" and not ({"G16", "G17"} & set(codes)):
                # E10 : changer une commande enregistrée en livraison sans adresse : « changement_incomplet », le panier d'avant revient (le retour le dit : « ta fiche n'a rien changé ») ;
                # juge E18 : un « non » à « c'est bon ? » dans la même fiche est fait avant (ordre du code) : le panier d'avant le changement est alors la version accordée
                c = Counter(avant)
                for code, ef in zip(codes, effets):
                    if code in repond and c is not None:
                        c = ef(c, p)
                return c
            c, vu = Counter(avant), p
            revenu = False  # Q-N9 : un « non » a remis la version accordée dans cette fiche
            formule_prise = False  # Q-N15 : un « oui » à la formule a pris la place de sa ligne dans cette fiche
            reponse = fiche.get("reponse") if isinstance(fiche.get("reponse"), dict) else {}
            accord = reponse.get("sens") == "accepte" and question(p).get("type") == "relecture" and reponse.get("question_id") == question(p).get("id")
            # D8 (``cases_liees.DEPEND_DE_TOUT``, dit au retour) : une case de la fin (règlement, numéro, prénom) avant l'accord à la relecture est refusée, et « vider » (qui agit
            # sur toute la commande) n'est alors pas exécuté ; « annuler » l'est (le refus d'une autre case n'annule pas l'annulation voulue, RC4)
            fin_montree = bool(p.get("relecture")) and p.get("etape") != "accordee" and not accord  # sinon la fin n'est pas montrée : ses cases sont écartées seules (B4), le reste est fait
            vider = "G12" in codes and not ("G19" in codes and fin_montree)
            paires = list(zip(codes, effets))
            faites: set[str] = set()
            if question(p).get("type") == TYPE_CHANGEMENT_A_RELIRE:
                # Coordinateur 03/12 22 h 20 (attendu changé par décision) : la réponse à « c'est bon ? » d'un changement passe AVANT tout, « vider » compris (« Non, enlevez tout. » :
                # le « non » est reçu, la version accordée revient, puis « vider » s'applique à elle comme sur une commande accordée)
                for code, ef in paires:
                    if code in repond:
                        c = ef(c, vu)
                        if c is None:
                            return None
                        if ef is _non and c != lignes_de(vu):
                            vu, revenu = _panier_revenu(vu, c, lignes_visees), True
                            if vu is None:
                                return None
                        faites.add(code)
            avant_le_vidage = Counter(c)
            if vider or annule_ici:
                c, vu = Counter(), {**vu, "lignes": [], **({"enregistree": None} if annule_ici else {})}
            for code, ef in [x for x in paires if x[0] in repond] + [x for x in paires if x[0] not in repond]:  # juge E18 : la réponse d'abord (ordre du code)
                if code in ("G12", "G13", "G14") or code in faites:
                    continue
                if code in repond and (vider or annule_ici):
                    # la question en attente portait sur le panier que cette même fiche vient de vider : la réponse n'a plus d'objet (``porte``, refus « question_inconnue ») ;
                    # juge E18 : le « oui » comme le « non » (avant : le « oui » seul ; les autres réponses étaient sans effet)
                    continue
                ef = sans_conflit.get(code, ef) if conflit else ef
                ef = _par_numero_apres_le_non(ef, fragments[code]) if revenu and not conflit and code in _GESTES_QUI_VISENT_UNE_LIGNE else ef  # Q-N9
                if formule_prise and not conflit and code in _GESTES_QUI_VISENT_UNE_LIGNE:
                    ef = (lambda fr: lambda a, v: _effet_par_numero(fr, a, v))(fragments[code])  # Q-N15 : la suite vise ses lignes par numéro, dans le panier d'après la formule
                c = ef(c, vu)
                if c is None:
                    return None
                # L4-7 (coordinateur 05/12 06 h 45) : seul un « non » REÇU (le geste répond à la question) remet la version accordée ; G37 sans question ne répond à rien
                # (sa case ``presse`` coupe la vente, jamais le panier) : l'effet de l'autre geste reste le seul, jamais lu comme une version revenue
                if ef is _oui and code in repond and c != lignes_de(vu) and question(p).get("type") == "proposition" and question(p).get("geste") == "formule":
                    # Q-N15 (99-a-valider, appliquée en attendant Pierre ; suit Q-N9 et les numéros attachés à leur ligne) : la ligne que la formule remplace n'existe plus pour la
                    # suite de la même fiche (« Oui, et mettez-en deux. » : la ligne 1 est devenue le menu, le changement qui la vise est refusé)
                    cibles = (p.get("proposition_en_plus") or {}).get("cibles") or []
                    vu, formule_prise = {**vu, "lignes": [l for l in vu.get("lignes") or [] if not cibles or l.get("n") != cibles[0]]}, True
                if ef is _non and code in repond and c != lignes_de(vu):
                    vu, revenu = _panier_revenu(vu, c, lignes_visees), True  # juge E18 : « Non, et mettez-en deux. » : la ligne visée ensuite est celle de la version revenue (une margherita), plus celle d'avant le « non »
                    if vu is None:
                        return None
            if vider and not annule_ici and p.get("enregistree") and not +c:
                return avant_le_vidage  # DC4 + M2 : tout retirer d'une commande enregistrée, c'est l'annuler (la confirmation d'abord) : rien ne change (après le « non » reçu d'abord)
            return c - _ajouts_deja_repondus(fiche, p)

        return await self._executer("+".join(codes), ", ".join(dits), fiche, effet)

    async def recette(self, etat: str) -> bool:
        for pas in RECETTES[etat]:
            if pas.startswith("mode:"):
                await self._executer("recette", f"{pas[5:]}", {"mode_de_retrait": pas[5:]}, _inchange)
            elif pas == "adresse:Chantilly":
                await self._executer("recette", "4 rue de Beauvais à Chantilly", {"adresse": "4 rue de Beauvais", "commune": "Chantilly"}, _inchange)
            elif pas == "margherita":
                await self._executer("recette", "une margherita normale", {"ajouter": [{"article": "margherita", "quantite": 1, "variante": "Normale"}]}, _plus(MARGHERITA))
            elif pas == "margherita_sans_taille":
                await self._executer("recette", "une margherita", {"ajouter": [{"article": "margherita", "quantite": 1}]}, _plus(MARGHERITA))
            elif pas == "relu_par_carte":
                q = question(self.p)
                if not q.get("id"):
                    return False
                await self._executer("recette", "oui par carte", {"reponse": {"question_id": q["id"], "sens": "accepte"}, "moyen_de_paiement": "carte_bancaire"}, _inchange)
            elif pas == "prenom":
                await self._executer("recette", "Léa", {"prenom": "Léa"}, _inchange)
            elif pas == "regina":
                await self._executer("recette", "une regina normale", {"ajouter": [{"article": "regina", "quantite": 1, "variante": "Normale"}]}, _plus(REGINA))
            elif pas == "fin":
                if await self.geste("G20") is None:
                    return False
                if question(self.p).get("type") == "proposition" and await self.geste("G24") is None:
                    return False
            elif pas == "formule":
                await self._executer("recette", "un menu entreprise", {"ajouter": [{"article": "menu entreprise", "quantite": 1}]}, _plus("F-MENU-ENTREPRISE"))
            else:
                if await self.geste(pas) is None:
                    return False
        self.observations.clear()
        self.attendu = lignes_de(self.p)
        self.base_d_avant, _ = await self._lire_la_base()
        return ATTEINT[etat](self.p)


# --------------------------------------------------------------------------- les règles (RC1 à RC15, audit du code § 3)

Faute = tuple[str, str]  # (règle, ce qui la casse)


def _refusee(r: dict | None) -> bool:
    return bool(r) and (r.get("statut") == "REJETEE" or not r.get("fiche_appliquee", True))


def _code_a_parle(o: Observation) -> bool:
    return bool(o.dit_par_le_code) or (o.decision is not None and getattr(o.decision, "motif", "") == "texte_du_code")


def _relance_deja_faite(o: Observation) -> bool:
    """La relance du modèle de ce tour a déjà eu lieu : sa phrase part seule, même sans la question (le plafond d'une relance par tour)."""
    return o.relance_du_fait


def rc1(o: Observation) -> list[Faute]:
    """Une seule question, et toujours une quand il manque quelque chose."""
    f: list[Faute] = []
    p, r = o.apres, o.retour or {}
    if o.fiche is not None and not finie(p) and p.get("lignes") is not None:
        a_dire = (r.get(CLE_DU) or {}).get("manque") or ""
        if not question(p) and not a_dire and not _code_a_parle(o) and not (r.get("faits") or {}).get("fait_bloquant") and p.get("mode"):
            f.append(("RC1", "commande ni enregistrée ni annulée : aucune question, aucune phrase de manque, rien dit par le code"))
    manque = (r.get(CLE_DU) or {}).get("manque")
    d = o.decision
    # le modèle formule la question de ce qui manque avec ses mots (Evan, 17/11) : la faute est une phrase dite seule qui n'en pose AUCUNE
    # lot 7b-C5 : ``manque`` est une valeur fermée, plus une phrase ; la table fait repasser le modèle une fois (``relance_du_fait``), ensuite sa phrase part seule
    if manque and d is not None and d.mode == PAROLE.A_DIRE_SEUL and not o.dit_par_le_code and "?" not in (d.a_dire or "") and not _relance_deja_faite(o):
        f.append(("RC1", f"ce qui manque (« {manque} ») n'est pas demandé : seule part « {d.a_dire} »"))
    dits = o.dit_par_le_code
    if dits.count("?") > 1:
        f.append(("RC1", f"le code pose plus d'une question : « {dits} »"))
    q = question(p)
    if q and q.get("texte") and q["texte"] not in dits and "?" in dits and q.get("type") not in ("proposition",):
        f.append(("RC1", f"deux questions dans le tour : la question posée « {q['texte']} » et celle du code « {dits} »"))
    return f


def rc2(o: Observation) -> list[Faute]:
    """Rien de perdu ni en double : le panier attendu (tenu par le geste) est le panier réel ; une fiche refusée en entier ne change rien. Pas d'effet déclaré = faute."""
    f: list[Faute] = []
    reel = lignes_de(o.apres)
    if o.attendu is None:
        f.append(("RC2", f"effet du geste sur le panier non déclaré ({o.geste}) : l'effet d'un geste est toujours connu, sinon le cas échoue"))
    else:
        manque, surplus = +(o.attendu - reel), +(reel - o.attendu)
        vidage = bool({"vider_le_panier", "annuler_la_commande"} & set((o.retour or {}).get("cases_executees") or []))  # § 17 l.407 : le vidage emporte les articles gardés d'avant ; ceux d'après sont tous neufs
        ajoutes_gardes = sum(int((x.get("faits") or {}).get("quantite") or 1) for x in (o.retour or {}).get("resultats") or [] if x.get("operation") == "ajouter" and "garde" in (x.get("faits") or {}))
        if vidage and en_attente(o.apres) > ajoutes_gardes:  # R1 (audit 8b-2) : après le vidage, seuls restent gardés les articles que la fiche a ajoutés ; un article d'avant qui survit est une faute
            f.append(("RC2", f"le vidage a laissé {en_attente(o.apres) - ajoutes_gardes} article(s) d'avant gardé(s) de côté ({en_attente(o.apres)} gardés, {ajoutes_gardes} ajoutés par la fiche)"))
        gardes = en_attente(o.apres) - (0 if vidage else en_attente(o.avant))
        liberes = en_attente(o.avant) - en_attente(o.apres)
        # ce qui manque au panier et qui est gardé de côté n'est pas perdu ; les gardés peuvent compter plus que ce qui manque : un article inconnu, dit
        # avec un connu avant le mode, est gardé lui aussi (dit introuvable quand le mode le prend) sans être dans le panier attendu (RC13, famille 1) ;
        # ce qui sort des gardés entre au panier : le surplus n'est jamais plus grand que ce qui a été libéré
        if sum(surplus.values()) > max(liberes, 0) or sum(manque.values()) > max(gardes, 0):
            f.append(("RC2", f"panier attendu {dict(+o.attendu)} / réel {dict(+reel)}"))
    if _refusee(o.retour) and lignes_de(o.avant) != reel:
        f.append(("RC2", "fiche refusée en entier, mais le panier a changé"))
    if o.identique and RAISON_DE_LA_FICHE_IDENTIQUE not in _raisons(o.retour) and not (_info_neuve(o.fiche) and CLE_ARTICLE_DEJA_NOTE in ((o.retour or {}).get("faits") or {})):
        # PE-1 (Q1/Q2 c, Pierre 26/11) : la fiche identique n'est pas appliquée ET le modèle demande « un de plus ou le même ? » ; sans ce refus, l'article est perdu en silence.
        # T36 (Evan, 29/11 20 h 55) : la fiche identique qui porte une information neuve la prend, n'ajoute rien et rend le fait ``article_deja_note`` : aucune question, rien de perdu
        f.append(("RC2", f"fiche identique au tour d'avant sans le refus {RAISON_DE_LA_FICHE_IDENTIQUE} : l'article est perdu sans rien demander"))
    return f


RAISON_DE_LA_FICHE_IDENTIQUE = "fiche_identique_au_tour_d_avant"
CLE_ARTICLE_DEJA_NOTE = "article_deja_note"


def _info_neuve(fiche: dict[str, Any] | None) -> bool:
    """T36 : la fiche dit autre chose que l'article et une réponse (paiement, prénom, numéro, mode, « c'est tout »…) ; comme ``porte._info_neuve``, la réponse n'en est pas une.
    Q-N8 (a) (Pierre, 04/12 14 h 14) : une ligne changée (vider, annuler, retirer, changer une ligne) n'est pas une information neuve non plus, comme dans la porte."""
    return any(v not in (None, "", [], False) for k, v in (fiche or {}).items() if k not in ("ajouter", "reponse", "a_dire", *_CASES_QUI_CHANGENT_LE_PANIER))


def _raisons(r: dict | None) -> set[str]:
    """Les raisons de refus que le retour de la fiche porte (la sienne et celles de ses refus)."""
    r = r or {}
    return {str(x) for x in [r.get("raison"), *((x or {}).get("raison") for x in r.get("refus") or [] if isinstance(x, dict))] if x}


def rc3(partie: Partie, o: Observation) -> list[Faute]:
    """Rien dit deux fois : la même phrase du code deux tours de suite (sauf la question en attente reprise après une incompréhension)."""
    j = partie.journal
    if len(j) >= 2 and j[-1] and j[-1] == j[-2] and o.geste not in ("G35",):
        q = question(o.apres)
        if not (q.get("texte") and q["texte"] == j[-1]) and not _annule_la_commande_rouverte(o):
            return [("RC3", f"le code redit « {j[-1]} »")]
    return []


FAITS_DE_L_ANNULATION = ("annulee", "annulee_en_cours")  # les faits accomplis de l'annulation (``porte.textes_du_code``), écrits ici à la main


def _annule_la_commande_rouverte(o: Observation) -> bool:
    """T47 (Pierre, 28/11 : option A) : « On vide et on annule, pour 19 h. » puis « On vide et on annule. » : l'heure a rouvert la commande annulée (8b-2), la fiche l'annule de
    nouveau. Le fait de l'annulation redit répond à cette nouvelle demande, ce n'est pas une redite : la fiche annule (case exécutée), la commande n'était pas annulée avant elle
    (rouverte depuis la dernière annulation) et l'est après. Rien de rouvert, l'annulation redite reste une faute."""
    fait = ((o.textes or {}).get("fait_accompli") or {}).get("fait")
    return (fait in FAITS_DE_L_ANNULATION and "annuler_la_commande" in ((o.retour or {}).get("cases_executees") or [])
            and phase_deduite_des_drapeaux(o.avant) != "annulee" and phase_deduite_des_drapeaux(o.apres) == "annulee")


# CMD-11 : la consigne du fait ``version_d_avant_reste`` (``porte.A_FAIRE_DES_FAITS``), écrite ici à la main
A_FAIRE_DE_LA_VERSION_D_AVANT = "dis-lui avec tes mots que sa commande reste comme avant"
A_FAIRE_DE_LA_CHANGEE = "sa commande est changée"  # le fait accompli « changée » (``porte.A_FAIRE_DU_CHANGEMENT`` et ses variantes), écrit ici à la main
# Coordinateur 04/12 03 h 26 (audit du lot 7, F62 ; suit 23 h 05 bis : le fait se dit seul) : le morceau de consigne d'un fait sans question est ÉGAL au texte du fait, écrit
# ici à la main (jamais lu de ``porte.A_FAIRE_DES_FAITS``) ; tout autre texte (une question avec n'importe quels mots, une phrase en plus) est une faute. Avant : « demande-lui »,
# puis une liste de mots, qui laissait passer des questions et en inventait
TEXTES_DES_FAITS_SANS_QUESTION = {
    # Q-N10 (a), Pierre 04/12 22 h 58 (attendu changé par décision, accord de Pierre) : la consigne fait citer les plats gardés ; celle d'avant (sans eux) est une faute RC4
    # (vérification de remplacement : ``test_cloture_l4_5_reprise1_porte.test_q_n10_a_le_juge_voit_la_consigne_d_avant_fautive``)
    "version_d_avant_reste": "dis-lui avec tes mots que sa commande reste comme avant (la version d'avant est gardée), en citant les plats gardés (faits.articles_gardes), sans prix",
    "version_d_avant_non_remise": "dis-lui avec tes mots que la commande d'avant n'a pas pu être remise : la version changée reste",
    "heure_annoncee_passee": "dis-lui avec tes mots que l'heure annoncée pour sa commande est déjà passée",
}


def _faits_sans_question_rendus(r: dict[str, Any]) -> list[str]:
    """Les faits sans question que le retour rend (dans un résultat ou dans ses faits)."""
    faits = [r.get("faits") or {}, *((x.get("faits") or {}) for x in r.get("resultats") or [] if isinstance(x, dict))]
    return [k for k in TEXTES_DES_FAITS_SANS_QUESTION if any(isinstance(f, dict) and f.get(k) is True for f in faits)]


def _fautes_des_faits_sans_question(r: dict[str, Any]) -> list[Faute]:
    """RC4 « jamais fait sans être dit » et coordinateur 04/12 03 h 26 : chaque fait sans question rendu a sa consigne, et elle est son texte, seul."""
    morceaux = str(r.get("a_faire") or "").split(" ; ")
    return [("RC4", f"le fait « {k} » est rendu et sa consigne n'est pas son texte seul (a_faire : « {r.get('a_faire')} »)")
            for k in _faits_sans_question_rendus(r) if TEXTES_DES_FAITS_SANS_QUESTION[k] not in morceaux]


def _consigne_de_la_version_d_avant(a_faire: str) -> list[Faute]:
    """Coordinateur 03/12 23 h 05 bis (4e refus du juge E18 : on simplifie ; attendu changé par décision) : au « non » à « c'est bon ? », seul ou suivi d'un changement, le fait
    « reste comme avant » est DIT (sa consigne est là), il ne porte AUCUNE question (la seule du tour est celle de l'outil, sinon le modèle enchaîne, Q-N4), et il vient AVANT
    « changée » (coordinateur 03/12 22 h 58)."""
    if A_FAIRE_DE_LA_VERSION_D_AVANT not in a_faire:
        return [("RC4", f"la version d'avant est remise et le modèle n'a pas la consigne de le dire (a_faire : « {a_faire} »)")]
    f: list[Faute] = []
    morceau = next(m for m in a_faire.split(" ; ") if A_FAIRE_DE_LA_VERSION_D_AVANT in m)
    if morceau != TEXTES_DES_FAITS_SANS_QUESTION["version_d_avant_reste"]:  # coordinateur 04/12 03 h 26 : le texte du fait, seul (avant : une liste de mots)
        f.append(("RC4", f"« reste comme avant » n'est pas le texte du fait seul (« {morceau} ») : le fait se dit seul, la question est celle de l'outil"))
    if A_FAIRE_DE_LA_CHANGEE in a_faire and a_faire.index(A_FAIRE_DE_LA_VERSION_D_AVANT) > a_faire.index(A_FAIRE_DE_LA_CHANGEE):
        f.append(("RC4", f"« non » puis un changement : « changée » est donné avant « reste comme avant » (a_faire : « {a_faire} »)"))
    return f


CONSIGNE_DES_PLATS_GARDES = "faits.articles_gardes"  # Q-N10 (a) : le fait que la consigne du « non » fait citer, écrit ici à la main (``changement.CLE_ARTICLES_GARDES``)


def _plats_gardes_cites(o: Observation, a_faire: str, seul: bool) -> list[Faute]:
    """Q-N10 (a), Pierre 04/12 22 h 58 et 23 h (attendu changé par décision) : au « non » à « c'est bon ? », les plats gardés sont CITÉS, jamais par une phrase exacte :
    la consigne du fait fait citer ``faits.articles_gardes`` (le modèle les dit avec ses mots) et, le « non » seul, chaque article écrit de la version revenue (le panier
    d'après, sans les lignes qui attendent leur taille) est présent dans ``articles_gardes`` du retour. Ex. Client « Non, finalement non. » / Agent « D'accord, je garde
    votre margherita. »"""
    f: list[Faute] = []
    morceau = next((m for m in a_faire.split(" ; ") if A_FAIRE_DE_LA_VERSION_D_AVANT in m), "")
    if morceau and CONSIGNE_DES_PLATS_GARDES not in morceau:
        f.append(("RC4", f"« non » : la consigne ne fait pas citer les plats gardés ({CONSIGNE_DES_PLATS_GARDES}) (« {morceau} »)"))
    if not seul:
        return f
    reponses = [x.get("faits") or {} for x in (o.retour or {}).get("resultats") or [] if x.get("operation") == "reponse" and (x.get("faits") or {}).get("version_d_avant_reste") is True]
    gardes = {str(a.get("nom")) for r in reponses for a in r.get("articles_gardes") or [] if isinstance(a, dict)}
    attendus = sorted({str(l["nom"]) for l in o.apres.get("lignes") or [] if l.get("nom") and l.get("code") and not l.get("attente")})
    if manquants := [n for n in attendus if n not in gardes]:
        f.append(("RC4", f"« non » : des plats gardés ne sont pas dans faits.articles_gardes : {manquants}"))
    return f


def _est_un_non(o: Observation) -> bool:
    """La réponse de la fiche est un « non » (``refuse``, ou ``refuse}`` que B5 lit « refuse »)."""
    sens = ((o.fiche or {}).get("reponse") or {}).get("sens") if isinstance((o.fiche or {}).get("reponse"), dict) else None
    return str(sens or "").strip().strip("}").strip() == "refuse"


def _non_a_c_est_bon(o: Observation) -> bool:
    """CMD-11 : la fiche répond « non » à la question « c'est bon ? » d'un changement. Le « non » doit viser CETTE question (``_reponse_vivante``) : B1 et coordinateur 03/12 15 h 08
    (chaque changement ouvre une question neuve, une réponse à une question périmée est refusée) ; « non » à l'annulation rejoué dans le tour (E16 → G19 · G22 · G24 · G31) porte
    l'identifiant de l'annulation close, le code l'écarte (``question_inconnue``), rien ne revient : ce n'est pas un « non » à « c'est bon ? »."""
    return question(o.avant).get("type") == TYPE_CHANGEMENT_A_RELIRE and _est_un_non(o) and _reponse_vivante(o.fiche or {}, o.avant)


def _version_d_avant_remise(o: Observation) -> bool:
    """CMD-11 : la fiche répond « non » à la question « c'est bon ? » d'un changement, et le retour de cette réponse porte le fait ``version_d_avant_reste``."""
    if not _non_a_c_est_bon(o):
        return False
    return any(x.get("operation") == "reponse" and (x.get("faits") or {}).get("version_d_avant_reste") is True for x in (o.retour or {}).get("resultats") or [])


def _non_seul(o: Observation) -> bool:
    """CMD-11, R-G du juge E18 (coordinateur 03/12) : le « non » est seul quand le panier d'après EST la version accordée (rien d'ajouté ni de changé après lui). Second audit du juge
    E18 (coordinateur 03/12 21 h 58) : la version ENTIÈRE (``version_de`` : articles et tailles, mode, heure, adresse, client, règlement, total, numéro…), jamais les articles
    seuls (« Non, et en mega. », « Non, et en livraison. » changent le total, le mode, le numéro). P8 : version accordée ou version d'après inconnue = pas seul (« changée » reste exigé).
    Coordinateur 04/12 01 h 12 : et la BASE est la version accordée entière (``_base_est_la_version_accordee``, la seule comparaison)."""
    accordee, apres = o.version_accordee_entiere, version_de(o.apres)
    return _version_d_avant_remise(o) and accordee is not None and apres is not None and apres == accordee and _base_est_la_version_accordee(o)


def _base_entiere(b: dict[str, Any]) -> str:
    """Coordinateur 04/12 00 h 41 : la commande de ``resto_commande`` ENTIÈRE (``commande_complete`` : lignes et tout ce qu'elle porte, heure, client, règlement, zone, remises,
    frais, note, consigne, total, numéros…), mise en texte pour la comparer d'un bloc ; jamais une liste de champs choisis."""
    return json.dumps(b, sort_keys=True, ensure_ascii=False, default=str)


def _cles_qui_different(a: dict[str, Any], b: dict[str, Any]) -> list[str]:
    return sorted(k for k in set(a) | set(b) if _base_entiere({"v": a.get(k)}) != _base_entiere({"v": b.get(k)}))


def _rien_n_est_ecrit(o: Observation) -> bool:
    """T15 (b) : une ligne attend sa taille et la commande de ``resto_commande`` est celle de l'observation d'avant, ENTIÈRE (coordinateur 04/12 00 h 41) : rien n'est écrit,
    le changement part à la réponse. P8 : une base inconnue (avant ou après) n'est jamais « rien d'écrit »."""
    a, b = o.base_avant, o.base
    return _une_ligne_attend(o.apres) and a is not None and b is not None and _base_entiere(a) == _base_entiere(b)


def _une_ligne_attend(p: dict[str, Any]) -> bool:
    """Une ligne du panier attend sa réponse (sa taille) : ``panier.a_completer``, lu sans exiger la clé ``lignes``."""
    return any(isinstance(l, dict) and l.get("attente") for l in p.get("lignes") or [])


def _base_est_la_version_accordee(o: Observation) -> bool:
    """LA comparaison d'après un « non » (coordinateur 04/12 00 h 41 et 01 h 12) : la commande de ``resto_commande`` est la version accordée ENTIÈRE, telle que la base la portait
    à l'accord (``base_accordee`` : tous les champs de ``commande_complete``, frais et remises compris). Utilisée par rc4 (``_non_seul``, ``_rien_d_ecrit_apres_le_non``), rc8 et
    rc_base (``_fautes_face_a_la_version_accordee``). P8 : version accordée (en articles ou entière), base accordée ou base d'après inconnue = faux (« changée » exigé)."""
    return (o.version_accordee is not None and o.version_accordee_entiere is not None and o.base is not None and o.base_accordee is not None
            and _base_entiere(o.base) == _base_entiere(o.base_accordee))


def _fautes_face_a_la_version_accordee(o: Observation) -> list[Faute]:
    """La faute de base de ``_base_est_la_version_accordee`` (la même comparaison, dite) : après un « non » qui ne laisse rien d'autre à écrire, la base est la version accordée."""
    if _base_est_la_version_accordee(o):
        return []
    if o.base is None or o.base_accordee is None or o.version_accordee is None or o.version_accordee_entiere is None:
        return [("BASE", "après le « non », la version accordée ou la base est inconnue (P8) : rien ne dit que resto_commande est revenue à la version accordée")]
    return [("BASE", f"après le « non », resto_commande n'est pas la version accordée entière (diffère : {_cles_qui_different(o.base_accordee, o.base)})")]


def _rien_d_autre_apres_le_non(o: Observation) -> bool:
    """Après le « non », la fiche ne laisse rien d'autre à écrire : le panier d'après est la version accordée (« Non. » seul), ou une ligne attend sa taille (T15 (b) : rien n'est
    écrit avant sa réponse). La base doit alors être la version accordée entière. Audit b8 (faible) et coordinateur 04/12 01 h 12 (P8) : la version accordée entière ou la
    version d'après inconnue, rien ne dit que le « non » laisse autre chose à écrire : la base est jugée face à la version accordée (et l'inconnu est une faute, jamais un silence)."""
    if not _version_d_avant_remise(o):
        return False
    apres = version_de(o.apres)
    return _une_ligne_attend(o.apres) or o.version_accordee_entiere is None or apres is None or apres == o.version_accordee_entiere


def _rien_d_ecrit_apres_le_non(o: Observation) -> bool:
    """Coordinateur 03/12 22 h 20 (« Non, enlevez tout. » : le « non » est reçu, la version accordée revient en base, puis « vider » s'applique comme sur une commande accordée) et
    T15 (b) (une ligne attend sa taille : rien n'est écrit, le changement part à la réponse) : « Non, videz, et une regina. » : la base est EXACTEMENT la version accordée, et une
    ligne attend sa taille ; ce que la fiche change après le « non » n'est pas encore fait. P8 : version accordée ou base inconnue = faux."""
    return _une_ligne_attend(o.apres) and _version_d_avant_remise(o) and _base_est_la_version_accordee(o)


def rc4(o: Observation) -> list[Faute]:
    """Jamais annoncé sans être fait, jamais fait sans être dit : le fait accompli (enregistrée, changée, annulée) a SES faits, ceux que le code garde comme dernier fait
    (``journal_du_dit.fait_accompli``) et dont le modèle dit la phrase (C6 n° 5 ; B9 : plus une phrase du code) ; un autre fait, même présent, ne le dit pas (Pierre 15)."""
    f: list[Faute] = []
    d = o.decision
    seule = d is not None and d.mode == PAROLE.A_DIRE_SEUL and d.motif != "texte_du_code"
    rien = lignes_de(o.avant) == lignes_de(o.apres) and question(o.avant) == question(o.apres) and o.avant.get("enregistree") == o.apres.get("enregistree")         and o.avant.get("mode") == o.apres.get("mode") and en_attente(o.avant) == en_attente(o.apres) \
        and bool(o.avant.get("annulee")) == bool(o.apres.get("annulee"))  # C6 n° 7 : une annulation est un changement, que le modèle dit
    r = o.retour or {}
    # PE-2 Q3 (décision de Pierre 26/11 22 h 05) : la phrase du modèle dite seule est permise quand la fiche rejouée est vide et que rien n'est dû (ni question, ni manque, ni fait bloquant)
    rien_de_du = o.fiche == {} and not question(o.apres) and not (r.get(CLE_DU) or {}).get("manque") and not (r.get("faits") or {}).get("fait_bloquant")
    if o.fiche is not None and seule and rien and not rien_de_du and (d.a_dire or "") == ANNONCE:
        f.append(("RC4", "rien n'a changé et la phrase du modèle (« C'est noté. », écrite avant l'exécution) est dite seule"))
    avant_e, apres_e = o.avant.get("enregistree") or {}, o.apres.get("enregistree") or {}
    fait = None
    meme_total_et_numero = bool(avant_e) and apres_e.get("total") == avant_e.get("total") and apres_e.get("numero") == avant_e.get("numero")
    # T15 (b) et RC8 (« la ligne attend sa taille : la caisse après ») : une ligne attend sa taille et la base n'a pas bougé : le changement n'est PAS fait (il part à la réponse) ;
    # le panier n'est alors pas la version que la base porte, ``version_de`` ne s'y lit pas (« Videz tout, et une regina. » : la regina attend sa taille, rien n'est écrit)
    pas_ecrit = _rien_n_est_ecrit(o)
    # juge E18 (coordinateur 03/12 21 h 58) : « changée » se juge sur la version ENTIÈRE (``version_de``), plus sur le total et le numéro seuls (une heure, un mode, une taille, une adresse)
    if o.fiche is not None and apres_e and (not meme_total_et_numero or (version_de(o.avant) != version_de(o.apres) and not pas_ecrit)):
        fait = (("enregistree",) if not avant_e else ("changee", "enregistree"), "enregistrée" if not avant_e else "changée")  # changée : le changement ou la nouvelle confirmation (l'heure)
    if o.fiche is not None and pas_ecrit and meme_total_et_numero and not _non_a_c_est_bon(o) and ((o.textes or {}).get("fait_accompli") or {}).get("fait") == "changee":
        # vérification qui remplace (règle 2, même commit) : RC4 « jamais annoncé sans être fait » : rien n'est écrit tant que la ligne attend sa taille, « changée » n'est pas dit
        f.append(("RC4", "une ligne attend sa taille et la base n'a pas bougé : « changée » est annoncé sans être fait (il part à la réponse)"))
    if o.fiche is not None and not o.avant.get("annulee") and o.apres.get("annulee"):
        fait = (("annulee", "annulee_en_cours"), "annulée")  # les deux faits d'une annulation (enregistrée puis annulée ; en cours, ``annuler``)
    # « Non, videz, et une regina. » : la base est la version accordée et la regina attend sa taille : rien n'est écrit après le « non », il se juge comme un « non » seul
    # (le fait « reste comme avant », aucun « changée » ; « changée » est exigé à la réponse qui écrit le changement) : T15 (b), coordinateur 03/12 22 h 20
    non_sans_rien_apres = _non_seul(o) or _rien_d_ecrit_apres_le_non(o)
    if o.fiche is not None and apres_e and _non_a_c_est_bon(o) and not non_sans_rien_apres:
        # CMD-11, R-G du juge E18 (coordinateur 03/12) : « non » suivi d'un ajout ou d'un autre changement dans la même fiche = DEUX faits : ``version_d_avant_reste`` puis le fait
        # accompli « changée » du nouveau changement ; l'exigence « changée » ne tombe QUE si le panier d'après est la version accordée (le « non » est seul)
        fait = (("changee", "enregistree"), "changée")
        if not _version_d_avant_remise(o):
            f.append(("RC4", "un « non » à « c'est bon ? » : le retour ne porte pas le fait « version_d_avant_reste » (la version revenue n'est pas dite)"))
        f += _consigne_de_la_version_d_avant(str(r.get("a_faire") or ""))  # le fait dit, sans question, avant « changée » (coordinateur 03/12 22 h 58 et 23 h 05 bis)
        f += _plats_gardes_cites(o, str(r.get("a_faire") or ""), seul=False)  # Q-N10 (a) : la consigne fait citer les plats gardés
    elif o.fiche is not None and apres_e and non_sans_rien_apres:
        # CMD-11 (coordinateur 03/12 12 h 18 et 13 h 12, grave : « un seul fait juste ») : au « non » SEUL à « c'est bon ? », la commande revient à la version accordée ; ce retour se dit par
        # UN seul fait au modèle, ``version_d_avant_reste``, avec sa consigne (« Je garde votre margherita. »), jamais par un fait accompli « changée » en plus.
        # Juge E18 (21 h 58) : jugé dès que le « non » est seul, même quand le total et le numéro d'avant sont ceux d'après (avant : seulement quand « changée » était attendu)
        if dit_fait := (o.textes or {}).get("fait_accompli"):
            f.append(("RC4", f"la version d'avant est remise : un fait accompli « {dit_fait} » est donné en plus de « version_d_avant_reste » (un seul fait)"))
        f += _consigne_de_la_version_d_avant(str(r.get("a_faire") or ""))  # le fait dit, sans question (coordinateur 03/12 23 h 05 bis : « Très bien, je garde votre margherita. »)
        f += _plats_gardes_cites(o, str(r.get("a_faire") or ""), seul=True)  # Q-N10 (a) : chaque plat gardé est dans articles_gardes, la consigne les fait citer
        fait = None
    if o.fiche is not None:
        f += _fautes_des_faits_sans_question(r)  # coordinateur 04/12 03 h 26 : tout fait sans question rendu se dit par son texte seul
    if fait:
        dit = (o.textes or {}).get("fait_accompli") or {}  # C6 n° 5 : le modèle dit le fait accompli ; le code en garde les faits au journal (B9)
        if not dit:
            f.append(("RC4", f"la commande est {fait[1]} et le code ne la fait pas dire (aucun fait accompli ; dit : « {o.dit_par_le_code} »)"))
        elif dit.get("fait") not in fait[0]:
            f.append(("RC4", f"la commande est {fait[1]} : le fait donné « {dit} » n'est pas celui du fait accompli"))
        elif J.fait_accompli(o.apres) != dit:
            f.append(("RC4", f"la commande est {fait[1]} : le fait donné « {dit} » n'est pas celui que le code garde comme dernier fait (« {J.fait_accompli(o.apres)} »)"))
    return f


def rc5(o: Observation) -> list[Faute]:
    """Fiche invalide refusée, avec exactement quoi refaire (chaque refus porte sa consigne)."""
    r = o.retour or {}
    sans = [x.get("raison") for x in r.get("refus") or [] if not x.get("a_faire")]
    f = [("RC5", f"refus sans consigne : {sans}")] if sans else []
    if r.get("statut") == "REJETEE" and not r.get("a_faire"):
        f.append(("RC5", "fiche refusée sans consigne"))
    fi = o.fiche or {}
    visees = [n for n in fi.get("retirer_article") or [] if isinstance(n, int)] + [c.get("ligne") for c in fi.get("changer_quantite") or [] if isinstance(c, dict)]
    faites = set(r.get("cases_executees") or [])
    if len(visees) != len(set(visees)) and not _refusee(r) and faites & {"retirer_article", "changer_quantite"}:  # refusées, le reste de la fiche passe
        f.append(("RC5", f"deux cases visent la même ligne dans la fiche et s'exécutent l'une après l'autre (lignes {visees}) : à refuser avec la question à poser"))
    # F61 (faibles du lot 3, lot 7) : la réponse reçue au PREMIER passage (quand « vider » ou « annuler » attendait sa confirmation ; réunie par ``_avec_la_reponse_recue_avant``,
    # qui le marque) et refusée par la fiche repassée avec ``confirme`` : deux consignes contraires au modèle ; l'aide de l'oracle ne le cache plus. Dans un seul passage, le
    # résultat « reponse » d'une réponse refusée (G27, au mauvais numéro : « question_gardee ») va avec son refus : ce n'est pas une réponse reçue
    refus_de_la_reponse = [x.get("a_faire") for x in r.get("refus") or [] if isinstance(x, dict) and "reponse" in (x.get("cases") or [])]
    if r.get(CLE_REPONSE_RECUE_AU_PREMIER_PASSAGE) and refus_de_la_reponse:
        f.append(("RC5", f"la réponse est reçue au premier passage et la fiche repassée avec confirme la refuse (« {refus_de_la_reponse[0]} ») : deux consignes contraires"))
    return f


def rc6(partie: Partie) -> list[Faute]:
    """Sortie de boucle : la même question, le même fait bloquant ou le même refus rendu 3 fois de suite sans que l'état change."""
    obs = [o for o in partie.observations if o.fiche is not None][-3:]
    if len(obs) < 3:
        return []

    def signe(o: Observation):
        r = o.retour or {}
        bloquant = (r.get("faits") or {}).get("fait_bloquant")
        return (CONV.identite_de_la_question(question(o.apres)), json.dumps(bloquant, sort_keys=True) if bloquant else None, r.get("raison"))  # B3 : jamais « 'None' » ; lot 7b-C5 : la question par sa structure, plus par son texte

    sortie = J.A_FAIRE_SORTIE in str((obs[-1].retour or {}).get("a_faire") or "")  # B3 : la sortie du journal (un message à l'équipe)
    if len({signe(o) for o in obs}) == 1 and all(lignes_de(o.avant) == lignes_de(o.apres) for o in obs) and any(signe(obs[0])) and not sortie:
        return [("RC6", f"trois fois la même chose sans sortie : {signe(obs[0])}")]
    return []


def rc7(o: Observation) -> list[Faute]:
    """Incompréhension : le dire, puis reprendre la question en attente (ou le manque). Lot 7b-C5 : le code ne reprend rien de sa voix, il relance le modèle ; la consigne de relance doit porter la
    question en attente (son identifiant), ou ce qui manque. Après une action faite (enregistrée ou annulée), rien n'est dû : la phrase réglée « pas compris » part (P3 ; reprise R1 de C6,
    décisions d'Evan 25/11 8 h 45 et 9 h 30, le code ne redit plus le fait accompli)."""
    if o.geste != "G35":
        return []
    q = question(o.apres)
    if q.get("id") and f'"id": "{q["id"]}"' not in (o.consigne or ""):
        return [("RC7", f"après « pardon ? », la consigne de relance ne porte pas la question en attente : « {o.consigne} »")]
    if not finie(o.apres) and not q and not o.consigne:
        return [("RC7", "après « pardon ? », rien à redire alors que la commande n'est pas finie")]
    return []


def _annulee_dans_la_fiche(o: Observation) -> bool:
    """L'annulation a eu lieu dans la fiche de ce geste (l'ajout qui suit efface la marque « annulée » : le panier vidé reste voulu)."""
    r = o.retour or {}
    return "annuler_la_commande" in set(r.get("cases_executees") or []) or any("commande_annulee" in (x.get("faits") or {}) for x in r.get("resultats") or [])  # le « oui » à la question d'annulation


def rc8(o: Observation) -> list[Faute]:
    """Une commande enregistrée ne change pas sans passer par la base ; § 17 l.407 : annulée, elle est vidée et un article dit ensuite entre (DC5 est tombé : la règle « aucune ligne
    ajoutée à une commande annulée » est retirée)."""
    r = o.retour or {}
    change = lignes_de(o.avant) != lignes_de(o.apres) or version_de(o.avant) != version_de(o.apres)  # juge E18 (coordinateur 03/12 21 h 58) : la version entière, pas les articles seuls
    if o.avant.get("enregistree") and change and not P.a_completer(o.apres) and not o.apres.get("annulee") and not _annulee_dans_la_fiche(o):  # la ligne attend sa taille : la caisse après ; annulée (ou annulée dans cette fiche, puis un article dit : R2 de l'audit 8b-2), le panier est vidé (§ 17 l.407)
        ops = {x.get("operation") for x in r.get("resultats") or []}
        # CMD-11 (coordinateur 03/12 12 h 18) : le « non » à « c'est bon ? » remet la version accordée EN BASE et dans le panier ; il passe par la base quand la commande de
        # ``resto_commande`` est, après lui, la version accordée ENTIÈRE (coordinateur 04/12 01 h 12 : la seule comparaison ; avant, le panier face à la base, en partie) ; sinon, la faute reste
        remise_en_base = _version_d_avant_remise(o) and _base_est_la_version_accordee(o)
        if "changer_la_commande_enregistree" not in ops and not remise_en_base:
            return [("RC8", "le panier d'une commande enregistrée change sans passer par la caisse")]
    return []


def rc9(o: Observation) -> list[Faute]:
    """Une question a un numéro stable et tombe avec son objet."""
    f: list[Faute] = []
    qa, qp = question(o.avant), question(o.apres)
    if qa and qp and CONV.identite_de_la_question(qa)[1:] == CONV.identite_de_la_question(qp)[1:] and qa.get("id") != qp.get("id"):  # lot 7b-C5 : la même question par sa structure (type, objet), plus par son texte
        f.append(("RC9", f"la même question change de numéro : {qa.get('id')} → {qp.get('id')}"))
    if qp.get("type") == "proposition" and qp.get("article_propose"):
        noms = {str(l.get("nom") or "") for l in o.apres.get("lignes") or []}
        if any(n.startswith(str(qp["article_propose"])) for n in noms):
            f.append(("RC9", f"la proposition « {qp['article_propose']} » reste posée, l'article est déjà dans le panier"))
    if qp.get("type") == "variante" and not P.a_completer(o.apres):
        f.append(("RC9", "une question de taille reste posée, aucune ligne n'attend"))
    if qp.get("type") == "relecture" and o.apres.get("etape") == "accordee":
        f.append(("RC9", "la relecture reste posée, l'accord est donné"))
    if qp.get("type") == "proposition" and qa.get("type") == "proposition" and qa.get("id") == qp.get("id") and o.fiche is not None \
            and (o.fiche.get("reponse") or {}).get("sens") != "accepte" and (o.retour or {}).get("statut") != "REJETEE" \
            and qa.get("nee_au_tour") != CONV.de(o.apres).get("tour_de_l_appel"):
        # refusée en entier, rien ne change (RC2) ; née dans ce tour, la personne ne l'a pas encore entendue
        f.append(("RC9", "la proposition reste posée après un tour sans « oui » (DC3)"))
    return f


def rc10(partie: Partie, o: Observation) -> list[Faute]:
    """« Dit » veut dire « parti » : une relecture marquée faite dans CE tour a son texte dans ce que le code a dit dans CE tour (pas dans un tour d'avant)."""
    rel = o.apres.get("relecture")
    avant_rel = o.avant.get("relecture") if isinstance(o.avant.get("relecture"), dict) else {}
    # une relecture « nouvelle » dit autre chose à la personne (le total, ou le texte de la question posée) : un nouveau jeton ou une empreinte qui change pour une
    # donnée qu'elle n'entend pas (une adresse sur une commande à emporter) ne change rien à ce qu'elle a entendu
    q_avant = question(o.avant) if question(o.avant).get("type") == "relecture" else {}
    if not (isinstance(rel, dict) and rel):
        return []
    nouvelle = (not avant_rel) or rel.get("total") != avant_rel.get("total") or (question(o.apres).get("type") == "relecture" and question(o.apres).get("texte") != q_avant.get("texte"))
    if nouvelle:
        q = question(o.apres)
        dit = o.dit_par_le_code
        voulu = q["texte"] if q.get("type") == "relecture" and q.get("texte") else None
        if voulu is not None and voulu not in dit:
            return [("RC10", f"relecture marquée faite dans ce tour, son texte n'a pas été dit dans ce tour (dit : « {dit} »)")]
        # C6 (décision d'Evan 25/11 9 h 30) : le modèle relit, le code dit la phrase réglée du total (ses variantes tournent) ; « dite » = notée partie à la voix, au jeton de la relecture
        if voulu is None and not PAROLE.total_dit(o.apres, rel.get("jeton")):
            return [("RC10", f"relecture marquée faite dans ce tour, sa phrase du total n'est pas partie dans ce tour (dit : « {dit} »)")]
    return []


def rc11(o: Observation) -> list[Faute]:
    """L'accord vaut pour ce qui a été lu : enregistrée, le total est celui de la dernière relecture."""
    e, rel = o.apres.get("enregistree") or {}, o.avant.get("relecture") or {}
    if e and not o.avant.get("enregistree") and rel.get("total") is not None and e.get("total") != rel.get("total"):
        return [("RC11", f"enregistrée à {e.get('total')}, relue à {rel.get('total')}")]
    return []


def manque_du_moteur(texte: str | None):
    """Le membre et les modes d'un « manque » que le moteur écrit en texte : lu ICI seulement, par l'oracle (plus aucune lecture de texte dans ``services/``)."""
    from api.services.commande.phrases_du_manque import Manque

    if not texte:
        return None, ()
    if texte.startswith(Manque.MODE):
        return Manque.MODE, tuple(m.strip() for m in texte[len(Manque.MODE):].strip(" ()").replace(" ou ", ", ").split(",") if m.strip())
    try:
        return Manque(texte), ()
    except ValueError:
        return None, ()


def rc12(o: Observation) -> list[Faute]:
    """« Ce qui manque » a une seule réponse : la valeur de manque rendue est celle du manque que le moteur bloque."""
    from api.services.commande import phrases_du_manque as M

    r = o.retour or {}
    fb = (r.get("faits") or {}).get("fait_bloquant") or {}
    if (r.get(CLE_DU) or {}).get("manque") and fb.get("manque"):
        manque, modes = manque_du_moteur(fb["manque"])
        portee = manque is None or manque in M.PORTEES_PAR_UNE_QUESTION or (manque is M.Manque.MODE and not modes)  # la question la porte, ou aucun mode ouvert
        attendu = None if portee else manque.value  # lot 7b-C5 : la valeur fermée de ce qui manque, plus sa phrase (C7 B9 : le catalogue des phrases est supprimé)
        if attendu and attendu != r[CLE_DU]["manque"]:
            return [("RC12", f"valeur de manque « {r[CLE_DU]['manque']} », le moteur bloque sur « {fb['manque']} »")]
    return []


def rc15_valeurs_nulles(o: Observation) -> list[Faute]:
    """Défaut muet (M9) : aucune valeur ``null`` là où le retour donne une heure ou un prix à dire."""
    texte = json.dumps(o.retour or {}, ensure_ascii=False)
    for cle in ('"heure_dite": null', '"quand_dit": null', '"total": null'):
        if cle in texte:
            return [("M9", f"valeur nulle dans le retour : {cle}")]
    return []


def _lignes_de_la_base(commande: dict[str, Any]) -> Counter:
    c: Counter = Counter()
    for l in commande.get("lignes") or []:
        c[(l.get("code_caisse"), tuple(sorted(l.get("retires") or [])))] += int(l.get("quantite") or 0)
    return c


def rc_base(o: Observation) -> list[Faute]:
    """Pendant l'appel : la commande enregistrée est la même dans le panier et dans ``resto_commande`` (et ses lignes) : lignes (code, retraits, quantité), total, mode, adresse, note
    et consigne au livreur (T15 (c)) ; elle y est « retenue » et la caisse n'en a RIEN reçu (§ 17 : elle part à la fin de l'appel, jugée par ``rc_base_fin``). Une commande fausse en
    base ne reste jamais verte parce que le panier en mémoire est juste (Pierre 15). T15 (b) : tant qu'une ligne attend sa taille, la base ne bouge pas ; (a) : après un refus de
    changement, le panier est la base, sauf une ligne en attente qu'aucune fiche refusée n'a complétée. (d) « caisse qui ne sait pas annuler » : sans objet (§ 17 l.404)."""
    e = o.apres.get("enregistree")
    if not e:
        return []
    f: list[Faute] = [("BASE", "la caisse a reçu la commande pendant l'appel (§ 17 : à la fin de l'appel seulement)")] if o.prise is not None else []
    b = o.base
    if b is None:
        return [*f, ("BASE", f"enregistrée dans le panier (numéro {e.get('numero')}), absente de resto_commande")]
    annulee = bool(o.apres.get("annulee") or e.get("annulee"))
    if annulee != (b.get("statut") == "annulee"):
        f.append(("BASE", f"panier {'annulé' if annulee else 'actif'}, resto_commande au statut « {b.get('statut')} »"))
    if annulee:
        return f
    if b.get("statut") != "retenue":
        f.append(("BASE", f"pendant l'appel, resto_commande au statut « {b.get('statut')} » (attendu : retenue)"))
    if P.a_completer(o.apres):
        # RC8 : un changement dont une ligne attend sa taille part en base après sa réponse ; en attendant, la base est celle d'avant, et elle ne bouge pas (T15 (b))
        return f + _la_base_n_a_pas_bouge(o) + _apres_un_refus(o)
    if _rien_d_autre_apres_le_non(o):
        # coordinateur 04/12 01 h 12 : « Non. » seul : la base est la version accordée ENTIÈRE (la seule comparaison), en plus du panier face à elle
        # audit b8 (faible, P8) : la version d'après inconnue (sans mode, total ou numéro) : rien ne dit que le panier porte la version revenue en base
        inconnue = [("BASE", "après le « non », la version d'après est inconnue (P8) : rien ne dit que le panier est la version accordée remise en base")] if version_de(o.apres) is None else []
        return f + inconnue + _fautes_face_a_la_version_accordee(o) + _panier_face_a_la_base(o.apres, b) + _apres_un_refus(o)
    return f + _panier_face_a_la_base(o.apres, b) + _apres_un_refus(o)


STATUTS_DU_CHANGEMENT_PASSE = ("ENREGISTREE", "DEJA_FAIT", "OK", "CHOIX_OBLIGATOIRE", "RETENU", "FAIT")


def _la_base_n_a_pas_bouge(o: Observation) -> list[Faute]:
    """T15 (b) : une ligne attend sa taille, rien n'est réécrit : la commande de ``resto_commande`` est celle de l'observation d'avant (même numéro)."""
    if _version_d_avant_remise(o):
        # CMD-11, juge E18 (coordinateur 03/12 21 h 58) : « Non, et une regina. » (sa taille à demander) : le « non » remet la version accordée EN BASE ; la base bouge vers elle, et elle
        # seule. Coordinateur 03/12 22 h 20 + T15 (b) : la base est la VERSION ACCORDÉE (« Non, videz, et une regina. » : le vidage attend la réponse comme la regina).
        # Coordinateur 04/12 00 h 41 et 01 h 12 : la version accordée ENTIÈRE, par la seule comparaison ; P8 (inconnue) = faute
        return _fautes_face_a_la_version_accordee(o)
    a, b = o.base_avant, o.base
    if a is None or b is None or str(a.get("numero")) != str(b.get("numero")):
        return []
    # coordinateur 04/12 00 h 41 : la base ENTIÈRE (avant : lignes, total, mode, adresse, note et consigne seuls ; l'heure, le client, le règlement, la zone, les remises échappaient)
    if _base_entiere(a) != _base_entiere(b):
        return [("BASE", f"une ligne attend sa taille et la base a bougé ({', '.join(_cles_qui_different(a, b))} : elle ne change qu'à la réponse)")]
    return []


def _changement_refuse(o: Observation) -> bool:
    ops = [x for x in (o.retour or {}).get("resultats") or [] if x.get("operation") == "changer_la_commande_enregistree"]
    return bool(o.avant.get("enregistree")) and any(x.get("statut_du_module") not in STATUTS_DU_CHANGEMENT_PASSE for x in ops)


def _la_fiche_completait_la_ligne(o: Observation) -> bool:
    """La fiche répond à la question d'une ligne en attente (sa taille) : sa réponse la complète (option C : « qu'aucune fiche refusée n'a complétée »)."""
    fiche = o.fiche or {}
    reponse = fiche.get("reponse")
    return (isinstance(reponse, dict) and _reponse_vivante(fiche, o.avant) and question(o.avant).get("type") in QUESTIONS_SUR_UN_ARTICLE
            and bool(reponse.get("valeurs") or reponse.get("sens") == "accepte"))


def _apres_un_refus(o: Observation) -> list[Faute]:
    """T15 (a) : un changement de la commande enregistrée est refusé : la ligne en attente que la fiche refusée complétait n'est pas revenue (option C), et le mode, l'adresse, la note
    et la consigne sont ceux d'avant la fiche (le panier sans la fiche refusée ; sans ligne en attente, ``_panier_face_a_la_base`` juge aussi le panier face à la base)."""
    if not _changement_refuse(o):
        return []
    f: list[Faute] = []
    attendaient = {l.get("n") for l in P.a_completer(o.avant)}
    if _la_fiche_completait_la_ligne(o) and any(l.get("n") in attendaient for l in P.a_completer(o.apres)):
        f.append(("BASE", "changement refusé (refus) : la ligne en attente que la fiche refusée complétait est revenue en attente (option C : elle sort avec le refus)"))
    # coordinateur 04/12 00 h 41 (la famille : aucune comparaison partielle) : aussi l'heure voulue, le client, le règlement et la zone
    for cle in ("mode", "adresse", "note", "consigne_livreur", "heure_voulue", "client", "paiement", "zone"):
        if o.avant.get(cle) != o.apres.get(cle):
            f.append(("BASE", f"changement refusé (refus) : {cle} n'est plus celui d'avant la fiche"))
    return f


def _panier_face_a_la_base(p: dict[str, Any], b: dict[str, Any]) -> list[Faute]:
    f: list[Faute] = []
    e = p.get("enregistree") or {}
    attendu = Counter()
    for l in P.lignes_pretes(p):
        attendu[(l.get("code"), tuple(sorted(l.get("retires") or [])))] += int(l.get("quantite") or 0)
    if attendu != _lignes_de_la_base(b):
        f.append(("BASE", f"lignes du panier {dict(attendu)} / lignes de resto_commande {dict(_lignes_de_la_base(b))}"))
    if e.get("total") is not None and e.get("total") != b.get("total"):
        f.append(("BASE", f"total du panier {e.get('total')} / total de resto_commande {b.get('total')}"))
    if p.get("mode") and p.get("mode") != b.get("mode"):
        f.append(("BASE", f"mode du panier {p.get('mode')} / mode de resto_commande {b.get('mode')}"))
    if p.get("adresse") and p.get("adresse") != b.get("adresse"):
        f.append(("BASE", f"adresse du panier {p.get('adresse')} / adresse de resto_commande {b.get('adresse')}"))  # T15 (c) : T13
    if p.get("note") and str(p["note"]) not in str(b.get("note") or ""):
        f.append(("BASE", f"note du panier « {p.get('note')} » / note de resto_commande « {b.get('note')} »"))
    consigne = str(p.get("consigne_livreur") or "").strip()
    if consigne and consigne.casefold() != "aucune" and consigne != str(b.get("consigne_livreur") or ""):
        f.append(("BASE", f"consigne au livreur du panier « {consigne} » / consigne de resto_commande « {b.get('consigne_livreur')} »"))
    # coordinateur 04/12 00 h 41 (la famille : aucune comparaison partielle de la commande) : l'heure voulue, le client, la zone et le règlement du panier sont aussi ceux de la base
    if _instant(p.get("heure_voulue")) != _instant(b.get("heure_voulue")):
        f.append(("BASE", f"heure voulue du panier {p.get('heure_voulue')} / heure voulue de resto_commande {b.get('heure_voulue')}"))  # absente des deux : « au plus tôt »
    client, client_b = p.get("client") if isinstance(p.get("client"), dict) else {}, b.get("client") if isinstance(b.get("client"), dict) else {}
    for cle in ("telephone", "prenom", "second_numero"):
        if client.get(cle) and client.get(cle) != client_b.get(cle):
            f.append(("BASE", f"{cle} du client du panier {client.get(cle)} / de resto_commande {client_b.get(cle)}"))
    zone = p.get("zone").get("id") if isinstance(p.get("zone"), dict) else p.get("zone")
    if p.get("mode") == "livraison" and zone not in (None, "") and str(zone) != str(b.get("zone_id")):  # la zone ne sert qu'à la livraison (à emporter, aucune zone écrite)
        f.append(("BASE", f"zone du panier {zone} / zone de resto_commande {b.get('zone_id')}"))
    moyen = (p.get("paiement") or {}).get("moyen") if isinstance(p.get("paiement"), dict) else None
    moyens_b = {m.get("moyen") for m in ((b.get("paiement") or {}).get("moyens") or []) if isinstance(m, dict)}
    if moyen and moyen not in moyens_b:
        f.append(("BASE", f"règlement du panier {moyen} / règlement de resto_commande {sorted(moyens_b)}"))
    return f


def _instant(v: Any) -> datetime | None:
    """Une heure du panier (ISO) ou de la base (texte ``AAAA-MM-JJ HH:MM:SS+00:00``) lue comme un instant ; vide = aucune heure voulue (« au plus tôt »)."""
    if v in (None, ""):
        return None
    if isinstance(v, datetime):
        return v
    return datetime.fromisoformat(str(v).replace(" ", "T", 1))


def rc_base_fin(p: dict[str, Any], b: dict[str, Any] | None, recues: list[dict[str, Any]], lignes_de_l_appel: list[tuple[str, str]],
                base_d_avant: dict[str, Any] | None = None) -> list[Faute]:
    """§ 17, après la fin de l'appel : une commande accordée (enregistrée, pas annulée) est partie, et la caisse l'a reçue UNE fois, telle que la base la porte (lignes, total,
    mode) ; une commande annulée ou jamais accordée n'a rien envoyé (sa ligne, s'il y en a une, est « annulee »). Toute autre ligne de l'appel (``lignes_de_l_appel`` :
    ``(numero, statut)`` de ``resto_commande``, une ancienne version) est « annulee » : aucune ne reste « retenue » (audit 8b-1a, R3).
    Faibles du lot 3, lot 7 (audit b8) : ce que la prise a reçu est la base ENTIÈRE (hors ce que l'envoi écrit, ``CHAMPS_DE_L_ENVOI``) ; une ligne attend sa taille à la fin :
    la base finale est celle de la dernière observation (``base_d_avant``, T15 (b) : elle ne bouge pas tant que la ligne attend ; inconnue = faute, P8)."""
    return _autres_lignes_de_l_appel(b, lignes_de_l_appel) + _la_commande_a_la_fin(p, b, recues, base_d_avant)


def _autres_lignes_de_l_appel(b: dict[str, Any] | None, lignes_de_l_appel: list[tuple[str, str]]) -> list[Faute]:
    jugee = str(b.get("numero")) if b is not None else None  # la commande du panier : jugée par ``_la_commande_a_la_fin``
    return [("BASE", f"après la fin de l'appel, une autre ligne de l'appel ({numero}) au statut « {statut} » (attendu : annulee)")
            for numero, statut in lignes_de_l_appel if numero != jugee and statut != "annulee"]


# Ce que l'envoi à la caisse écrit dans ``resto_commande`` (et que la commande reçue par la prise ne porte pas encore) : écrits ici à la main, d'après ``commande_complete``
CHAMPS_DE_L_ENVOI = ("statut", "ref_fournisseur", "tentatives", "envoyee_le", "acceptee_le", "cause_echec")


def _sans_l_envoi(c: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in c.items() if k not in CHAMPS_DE_L_ENVOI}


def _la_base_finale_est_la_derniere(b: dict[str, Any], base_d_avant: dict[str, Any] | None) -> list[Faute]:
    """T15 (b) et RC8 : une ligne attend sa taille à la fin de l'appel ; rien n'a été réécrit depuis la dernière observation, c'est cette base qui part (hors ce que l'envoi écrit)."""
    if base_d_avant is None or str(base_d_avant.get("numero")) != str(b.get("numero")):
        return [("BASE", "une ligne attend sa taille à la fin de l'appel et la base d'avant la fin est inconnue (P8) : rien ne dit que la base qui part est la version accordée")]
    a, fin = _sans_l_envoi(base_d_avant), _sans_l_envoi(b)
    if _base_entiere(a) != _base_entiere(fin):
        return [("BASE", f"une ligne attend sa taille à la fin de l'appel et la base a bougé ({', '.join(_cles_qui_different(a, fin))}) : elle ne change qu'à la réponse")]
    return []


def _la_commande_a_la_fin(p: dict[str, Any], b: dict[str, Any] | None, recues: list[dict[str, Any]], base_d_avant: dict[str, Any] | None = None) -> list[Faute]:
    e = p.get("enregistree")
    if not e or p.get("annulee") or e.get("annulee"):
        f: list[Faute] = [("BASE", f"la caisse a reçu {len(recues)} envoi(s) d'une commande que l'appel n'a pas accordée")] if recues else []
        if b is not None and b.get("statut") != "annulee":
            f.append(("BASE", f"commande annulée dans l'appel, resto_commande au statut « {b.get('statut')} »"))
        return f
    if b is None:
        return [("BASE", f"enregistrée dans le panier (numéro {e.get('numero')}), absente de resto_commande")]
    # RC8 : une ligne attend sa taille ; la base est la version accordée, c'est elle qui part, telle que la dernière observation l'a lue (audit b8 : elle est comparée)
    f = _la_base_finale_est_la_derniere(b, base_d_avant) if P.a_completer(p) else _panier_face_a_la_base(p, b)
    if b.get("statut") in ("retenue", "annulee"):
        f.append(("BASE", f"après la fin de l'appel, resto_commande au statut « {b.get('statut')} » (attendu : partie)"))
    siennes = [r for r in recues if str(r.get("numero")) == str(b.get("numero"))]
    if len(recues) != 1 or len(siennes) != 1:
        f.append(("BASE", f"la caisse a reçu {len(recues)} envoi(s), dont {len(siennes)} de cette commande (attendu : 1)"))
    for r in siennes[-1:]:
        if _lignes_de_la_base({"lignes": r.get("lignes")}) != _lignes_de_la_base(b):
            f.append(("BASE", "ce que la prise a reçu n'a pas les lignes de resto_commande"))
        if r.get("total") != b.get("total"):
            f.append(("BASE", f"la prise a reçu le total {r.get('total')}, resto_commande {b.get('total')}"))
        if r.get("mode") != b.get("mode"):
            f.append(("BASE", f"la prise a reçu le mode {r.get('mode')}, resto_commande {b.get('mode')}"))
        # audit b8 (faible) et coordinateur 04/12 00 h 41 (aucune comparaison partielle) : la commande reçue ENTIÈRE est la base, hors ce que l'envoi écrit
        recue, en_base = _sans_l_envoi(r), _sans_l_envoi(b)
        if _base_entiere(recue) != _base_entiere(en_base):
            f.append(("BASE", f"la prise a reçu une commande qui n'est pas celle de resto_commande (diffère : {_cles_qui_different(recue, en_base)})"))
    return f


def juger(partie: Partie, o: Observation) -> list[Faute]:
    f: list[Faute] = []
    for regle in (rc1, rc2, rc4, rc5, rc7, rc8, rc9, rc11, rc12, rc15_valeurs_nulles, rc_base, rc17_un_seul_finaliser):
        f += regle(o)
    f += rc3(partie, o) + rc10(partie, o) + rc6(partie) + rc16_etape(partie, o)
    return f


def phase_deduite_des_drapeaux(p: dict[str, Any]) -> str:
    """L'ancienne ``registre.phase`` (lot 2 : retirée du code, gardée ICI comme oracle) : où en est la commande, redéduit de ses faits."""
    if p.get("annulee"):
        return "annulee"
    if p.get("enregistree"):
        return "enregistree"
    if isinstance(p.get("relecture"), dict) and p["relecture"]:
        return "a_relire"
    return "en_cours"


def rc17_un_seul_finaliser(o: Observation) -> list[Faute]:
    """R2 : une fiche mène la commande à sa fin UNE fois au plus, quelles que soient les cases qu'elle porte."""
    return [("RC17", f"{o.geste} : la fiche a mené la commande à sa fin {o.finaliser_appels} fois")] if o.finaliser_appels > 1 else []


def rc16_etape(partie: Partie, o: Observation) -> list[Faute]:
    """RC16 (lot 2, mécanisme É) : l'étape STOCKÉE est celle que disent les faits de la commande, après chaque geste (le « vide » d'avant n'est plus une étape).
    Deux étapes ne se déduisent pas des faits : « accordée » (l'accord n'a plus de clé) et « à clore » (« c'est tout » dit, la relecture attend l'heure) ; elle n'est admise que si « c'est tout » figure dans
    les gestes joués de la partie (la recette comprise)."""
    if not isinstance(o.apres, dict) or "etape" not in o.apres:
        return [("RC16", "le panier n'a pas d'étape stockée")]
    attendu = phase_deduite_des_drapeaux(o.apres)
    if o.apres["etape"] == "accordee":
        # l'accord n'a plus de clé : il n'existe que dans l'étape ; il suppose une relecture posée (les faits disent « à relire »)
        return [] if attendu == "a_relire" else [("RC16", f"étape « accordée » sans relecture posée (les faits disent « {attendu} »)")]
    if o.apres["etape"] == "a_clore" and attendu == "en_cours":
        dit = any(isinstance(x.fiche, dict) and x.fiche.get("c_est_tout") for x in partie.observations)
        return [] if dit else [("RC16", "étape « à clore » sans qu'aucun geste joué n'ait dit « c'est tout »")]
    return [] if o.apres["etape"] == attendu else [("RC16", f"étape stockée « {o.apres['etape']} », les faits disent « {attendu} »")]


def rc14_gabarit() -> list[Faute]:
    """Une action ouverte reste joignable : dans le gabarit, la sortie ``rendre_la_main`` des étapes qui tiennent une action (commande, réservation)
    est fermée tant que l'action est ouverte, comme ``fin`` (M8)."""
    g = json.loads(GABARIT.read_text(encoding="utf-8"))
    fautes: list[Faute] = []
    for etape, e in (g.get("etapes") or {}).items():
        if not e.get("connecteur"):
            continue  # une étape sans action (accueil, service) n'a rien d'ouvert à garder
        for s in e.get("sorties") or []:
            # Une sortie offerte pendant une action ouverte : fermée (comme « fin »), ou un détour qui garde l'action et y revient seul.
            if not (s.get("fermee_si_action_ouverte") or s.get("garde_l_action_ouverte")):
                fautes.append(("RC14", f"{etape} : la sortie {s.get('sortie')} reste offerte, sans garder l'action, quand une action est ouverte"))
    return fautes


# --------------------------------------------------------------------------- RC13 : une fiche, c'est tout ou rien par case, même en panne

REGINA_NORMALE = {"article": "regina", "quantite": 1, "variante": "Normale"}


@dataclass(frozen=True)
class FicheEnPanne:
    """Une fiche à plusieurs cases, jouée depuis ``etat`` ; ``effets`` dit ce que chaque case fait au panier quand elle s'exécute (RC13 en a besoin : le panier
    après une panne doit être celui d'avant, ou celui que les cases DITES FAITES dans le retour expliquent)."""

    nom: str
    etat: str
    dit: str  # ce que la personne dit : les valeurs de la fiche y sont (sinon la barrière « valeur pas dans ses mots » refuse la case avant la panne)
    fiche: Callable[[dict[str, Any]], dict[str, Any]]
    effets: dict[str, Callable[[Counter], Counter]]


def _moins_la_ligne_1(avant: Counter) -> Counter:
    c = Counter(avant)
    c[MARGHERITA] -= 1  # les fiches de RC13 partent d'une margherita à la ligne 1
    return +c


FICHES_EN_PANNE = (
    FicheEnPanne("remplacer, l'heure, c'est tout", "E4", "enlevez la première, mettez une regina normale, pour dix-neuf heures, c'est tout",
                 lambda p: {"retirer_article": [_n1(p)], "ajouter": [REGINA_NORMALE], "heure": "dix-neuf heures", "c_est_tout": True},
                 {"retirer_article": _moins_la_ligne_1, "ajouter": lambda a: _plus(REGINA)(a, {})}),
    FicheEnPanne("deux quantités, un ajout, l'heure", "E4", "mettez-en deux, et une regina normale, pour dix-neuf heures",
                 lambda p: {"changer_quantite": [{"ligne": _n1(p), "quantite": 2}], "ajouter": [REGINA_NORMALE], "heure": "dix-neuf heures"},
                 {"changer_quantite": lambda a: Counter({**a, MARGHERITA: 2}), "ajouter": lambda a: _plus(REGINA)(a, {})}),
    FicheEnPanne("tout vider, un ajout, l'heure", "E4", "on recommence tout, une regina normale, pour dix-neuf heures",
                 lambda p: {"vider_le_panier": True, "ajouter": [REGINA_NORMALE], "heure": "dix-neuf heures"},
                 {"vider_le_panier": lambda a: Counter(), "ajouter": lambda a: _plus(REGINA)(a, {})}),
)
# Ce que chaque case appelle dans le code ; une panne simulée y lève une exception, comme une base ou une caisse qui lâche.
# (``informations`` : toutes les cases d'information ; ``reponse`` n'y est pas : les fiches de RC13 ne répondent à aucune question.)
APPELS_DES_CASES = {
    "vider_le_panier": ("api.services.commande.moteur", "vider_commande"), "annuler_la_commande": ("api.services.commande.porte", "annuler"),
    "retirer_article": ("api.services.commande.moteur", "retirer"), "changer_quantite": ("api.services.commande.moteur", "modifier"),
    "ajouter": ("api.services.commande.porte", "ajouter_un_article"), "informations": ("api.services.commande.porte", "_poser_les_informations"),
    "c_est_tout": ("api.services.commande.porte", "mener_a_la_fin"), "presse": ("api.services.commande.porte", "_case_presse"),  # L4-6
}


def cases_de_la_fiche(fiche: dict[str, Any]) -> list[str]:
    """Les cases de la fiche dans l'ordre du code, avec ses informations réunies sous ``informations`` (le code les pose en une seule opération)."""
    from api.services.commande import porte as PORTE

    vues, noms = False, []
    for case in PORTE.ordre_des_cases(fiche):
        if case in PORTE.INFORMATIONS:
            if not vues:
                noms.append("informations")
            vues = True
        elif case in APPELS_DES_CASES:
            noms.append(case)
    return noms


async def jouer_en_panne(monde, monkeypatch, modele: FicheEnPanne, case_en_panne: str) -> list[Faute]:
    """RC13 : la même fiche, jouée avec une panne à ``case_en_panne`` ; le panier est celui d'avant, ou celui des cases que le retour dit faites."""
    import importlib

    partie = Partie(monde, monkeypatch)
    if not await partie.recette(modele.etat):
        return [("RC13", f"{modele.etat} non atteint")]
    fiche = modele.fiche(partie.p)
    cases = cases_de_la_fiche(fiche)
    avant = lignes_de(partie.p)
    module, nom = APPELS_DES_CASES[case_en_panne]
    if fiche.get("vider_le_panier") or fiche.get("annuler_la_commande"):  # T80 : la fiche qui défait le panier est d'abord refusée (sans panne) ; la panne frappe la fiche confirmée
        partie.e.dit(modele.dit)
        await partie.e.fiche(**fiche)
        fiche = {**fiche, "confirme": True}

    async def panne(*a, **k):
        raise RuntimeError(f"panne simulée à {case_en_panne}")

    with monkeypatch.context() as m:
        m.setattr(importlib.import_module(module), nom, panne)
        partie.e.dit(modele.dit)
        retour = await partie.e.fiche(**fiche)
    return rc13(modele, cases, case_en_panne, avant, lignes_de(partie.p), retour)


def rc13(modele: FicheEnPanne, cases: list[str], case_en_panne: str, avant: Counter, apres: Counter, retour: dict[str, Any]) -> list[Faute]:
    """Panne à une case : le retour dit que la fiche n'a pas abouti ; le panier est celui d'AVANT, ou celui des cases que le retour DIT faites (jamais un
    panier à moitié changé que personne ne sait décrire)."""
    f: list[Faute] = []
    if not (retour.get("faits") or {}).get("indisponible"):
        f.append(("RC13", f"panne à « {case_en_panne} » : le retour ne dit pas que la fiche n'a pas abouti ({retour.get('statut')}, {retour.get('raison')})"))
    if +avant == +apres:
        return f
    from api.services.commande.porte import INFORMATIONS

    faites = retour.get("cases_executees")
    faites = ["informations" if c in INFORMATIONS else c for c in faites] if isinstance(faites, list) else faites
    if not isinstance(faites, list):
        return f + [("RC13", f"panne à « {case_en_panne} » : le panier a changé ({dict(+avant)} → {dict(+apres)}) et le retour ne dit pas quelles cases sont faites")]
    attendu = Counter(avant)
    for case in faites:
        if case in modele.effets:
            attendu = modele.effets[case](attendu)
    if set(faites) - set(cases[: cases.index(case_en_panne)]):
        f.append(("RC13", f"panne à « {case_en_panne} » : le retour dit faites {faites}, qui ne sont pas celles d'avant la panne ({cases[: cases.index(case_en_panne)]})"))
    if +attendu != +apres:
        f.append(("RC13", f"panne à « {case_en_panne} » : le retour dit faites {faites} (panier attendu {dict(+attendu)}), le panier est {dict(+apres)}"))
    return f


# --------------------------------------------------------------------------- RC15 : même faute, même traitement dans tous les modules


def rc15_meme_traitement(nom: str, commande: dict[str, Any], reservation: dict[str, Any]) -> list[Faute]:
    """Une même fiche mal formée reçoit la MÊME raison de refus sur la commande et sur la réservation (les mots de la consigne peuvent différer ; le statut de
    la fiche aussi, selon le sort de la question : seul compte ce qui est refusé, et pourquoi)."""

    def signe(r: dict[str, Any]):
        return (r.get("raison"), sorted({x.get("raison") for x in r.get("refus") or []}), sorted(r.get("cases_refusees") or []))

    a, b = signe(commande), signe(reservation)
    return [] if a == b else [("RC15", f"{nom} : la commande rend {a}, la réservation rend {b}")]


# --------------------------------------------------------------------------- jouer, tirer, réduire, rapporter


@dataclass
class Resultat:
    etat: str
    suite: tuple[str, ...]
    atteint: bool
    fautes: list[tuple[str, str, str]] = field(default_factory=list)  # (geste, règle, détail)
    durees: list[float] = field(default_factory=list)
    joues: int = 0  # les gestes (ou fusions) réellement joués dans la suite
    non_applicables: int = 0  # ceux qui n'avaient pas d'objet dans l'état (rien n'est joué, aucune règle ne les voit) : comptés à part, jamais « verts »


async def jouer(monde, monkeypatch, etat: str, suite: tuple[str, ...]) -> Resultat:
    """La recette de l'état, puis la suite (un code de geste, ou plusieurs réunis par « + » : une fiche fusionnée). E9 se joue à l'heure de la fermeture."""
    if etat == "E9":
        with horloge.remplacer(monde.base, FERMETURE):
            return await _jouer(monde, monkeypatch, etat, suite)
    return await _jouer(monde, monkeypatch, etat, suite)


async def _jouer(monde, monkeypatch, etat: str, suite: tuple[str, ...]) -> Resultat:
    partie = Partie(monde, monkeypatch)
    res = Resultat(etat, suite, await partie.recette(etat))
    if not res.atteint:
        return res
    for pas in suite:
        o = await (partie.fusion(tuple(pas.split("+"))) if "+" in pas else partie.geste(pas))
        if o is None:
            res.non_applicables += 1
            continue
        res.joues += 1
        res.durees.append(o.duree_ms)
        for regle, detail in juger(partie, o):
            res.fautes.append((pas, regle, detail))
    for regle, detail in await partie.finir_l_appel():  # § 17 : la caisse se juge à la fin de l'appel
        res.fautes.append(("fin", regle, detail))
    return res


async def reduire(monde, monkeypatch, res: Resultat) -> Resultat:
    """Une suite rouge réduite à la plus courte qui reste rouge sur la même règle (retrait des gestes un à un)."""
    regles = {f[1] for f in res.fautes}
    suite = list(res.suite)
    i = 0
    while i < len(suite) and len(suite) > 1:
        essai = tuple(suite[:i] + suite[i + 1:])
        r = await jouer(monde, monkeypatch, res.etat, essai)
        if r.atteint and regles & {f[1] for f in r.fautes}:
            suite = list(essai)
            res = r
        else:
            i += 1
    return res


def tirer(graine: int, n: int, longueur: int) -> list[tuple[str, tuple[str, ...]]]:
    """``n`` suites de ``longueur`` gestes tirées au sort avec ``graine`` (écrite au rapport : une suite rouge se rejoue à l'identique)."""
    hasard = random.Random(graine)
    # L4-6 : G37 (né après les graines écrites aux rapports) n'entre pas au tirage : une graine donne toujours les mêmes suites ; il est joué par les profondeurs 1 et 2
    codes = [g.code for g in GESTES.values() if g.code not in ("G36", "G37")]
    fusionnables = [g.code for g in FUSIONNABLES if g.code != "G37"]
    tirages = []
    for _ in range(n):
        suite = []
        for _ in range(longueur):
            if hasard.random() < 0.2:
                a, b = hasard.sample(fusionnables, 2)
                suite.append(f"{a}+{b}")
            else:
                suite.append(hasard.choice(codes))
        tirages.append((hasard.choice(ETATS), tuple(suite)))
    return tirages


def centile(valeurs: list[float], q: float) -> float:
    if not valeurs:
        return 0.0
    v = sorted(valeurs)
    return v[min(len(v) - 1, int(round(q * (len(v) - 1))))]


def rapport(resultats: list[Resultat], titre: str, graine: int | None = None) -> dict[str, Any]:
    fautes: dict[str, list[str]] = {}
    for r in resultats:
        for geste, regle, detail in r.fautes:
            fautes.setdefault(regle, []).append(f"{r.etat} → {' · '.join(r.suite)} [{geste}] : {detail}")
    durees = [d for r in resultats for d in r.durees]
    return {
        "titre": titre, "graine": graine, "cas": len(resultats), "etats_non_atteints": sorted({r.etat for r in resultats if not r.atteint}),
        # « joués » : au moins un geste réellement exécuté ; « non applicables » : tous sans objet dans l'état (jamais comptés verts)
        "cas_joues": sum(1 for r in resultats if r.atteint and r.joues), "cas_non_applicables": sum(1 for r in resultats if r.atteint and not r.joues),
        "gestes_joues": sum(r.joues for r in resultats), "gestes_non_applicables": sum(r.non_applicables for r in resultats),
        "cas_rouges": sum(1 for r in resultats if r.fautes), "fautes_par_regle": {k: len(v) for k, v in sorted(fautes.items())},
        "temps_par_fiche_ms": {"mediane": round(centile(durees, 0.5), 1), "95e": round(centile(durees, 0.95), 1), "fiches": len(durees)},
        "exemples": {k: sorted(set(v))[:12] for k, v in sorted(fautes.items())},
    }
