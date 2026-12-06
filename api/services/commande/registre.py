"""[.mark] Clôture de la Partie 1, lot B1 (audit du code M1, M4, M7) : la vie des questions et la phase de la commande, à UN seul endroit.

Forme (audit du code § 2, M1) :
* chaque question a un OBJET (la ligne qui attend, l'article dit en doute, l'article proposé, la relecture, le numéro qui s'affiche, l'heure proposée)
  et un numéro attaché à cet objet : reposée, elle garde son numéro (RC9) ;
* chaque type a une CONDITION lue dans l'état : la question n'existe que tant qu'elle est vraie (elle tombe avec son objet) ;
* à la fin de chaque fiche, ``choisir`` pose UNE question : la première, dans un ordre fixe, dont la condition est vraie (RC1) ; les autres ne sont
  pas perdues, l'état les redonne au tour suivant ;
* une fiche sans ``reponse`` quand une question est posée vaut « autre » pour elle, pour TOUS les types (``reponse_implicite``).

``phase`` (M7) : où en est la commande, à valeurs fermées, calculée ici seulement.
"""

from __future__ import annotations

import uuid
from typing import Any

from api.services.actions_communes import journal_du_dit as J
from api.services.actions_communes import conversation as CONV
from api.services.actions_communes import registre_des_questions as RC
from api.services.commande import contrat
from api.services.commande import etape as ETAPE
from api.services.commande.briques import formule_a_etapes
from api.services.commande import panier as P

# --------------------------------------------------------------------------- la phase (M7)

EN_COURS, A_RELIRE, ACCORDEE, ENREGISTREE, ANNULEE = ETAPE.EN_COURS, ETAPE.A_RELIRE, ETAPE.ACCORDEE, ETAPE.ENREGISTREE, ETAPE.ANNULEE


def finie(p: dict[str, Any]) -> bool:
    return ETAPE.finie(p)


# --------------------------------------------------------------------------- le registre (M1)

TYPE_DU_NUMERO = "numero_affiche"
TYPE_DU_NUMERO_DICTE = "numero_dicte"  # DC10 : le numéro dicté relu avant l'enregistrement
TYPE_DE_L_ETAPE = formule_a_etapes.TYPE_DE_LA_QUESTION  # le type de la question née d'une étape (jamais réécrit ici)
CLE_ARTICLE_DIT = "article_dit"  # D24 : l'article de la fiche gardé avec une question d'hésitation
# DC4 (Evan, 22/11) : annuler une commande enregistrée se fait en deux temps ; la première question, avec le montant, est posée par le modèle (C6 n° 7, montant exigé de sa phrase)
TYPE_ANNULATION = "annulation_enregistree"
# CMD-11 (décision du coordinateur, 03/12) : la commande enregistrée vient d'être changée (écrite tout de suite) ; « c'est bon ? » : un « non » remet la version d'avant, un « oui » ou rien la laisse
TYPE_CHANGEMENT_A_RELIRE = "changement_a_relire"
# Q-N4 (Pierre, 03/12 14 h 56 ; coordinateur 15 h 08) : un « oui » ne vaut que s'il répond à une question ENTENDUE après le dernier changement (le jeton de la question, au journal du
# dit : ``parole.total_dit``) ; sinon ce fait est rendu, la question reste et elle est reposée. Vaut pour la question du changement et pour celle de l'annulation (DC4).
QUESTION_PAS_ENTENDUE = "question_pas_entendue"
QUESTIONS_A_ENTENDRE = (TYPE_ANNULATION, TYPE_CHANGEMENT_A_RELIRE)


def montant_enregistre_dit(p: dict[str, Any]) -> str | None:
    """Le total de la commande enregistrée (en centimes), en lettres ; ``None`` s'il n'est pas connu."""
    from api.services.mots_dits import montant_en_lettres

    total = (p.get("enregistree") or ETAPE.reprise_gardee(p) or {}).get("total")  # R1 : la commande gardée après une allergie a aussi son total
    try:
        return montant_en_lettres(int(total)) if total not in (None, "") else None
    except (TypeError, ValueError):
        return None


def demander_l_annulation(p: dict[str, Any]) -> None:
    """DC4 : « annulez ma commande » sur une commande enregistrée ouvre la question de confirmation ; rien n'est annulé avant le « oui »."""
    # C6 n° 7 (décision d'Evan 25/11 9 h 30) : le modèle la pose avec ses mots, le montant exigé de sa phrase. Q-N4 (famille) : son jeton dit quelle question a été entendue
    ouvrir(p, {"type": TYPE_ANNULATION, "texte": "", "jeton": uuid.uuid4().hex})


def ouvrir_le_changement(p: dict[str, Any], tour: int) -> None:
    """CMD-11, Q-N4 (coordinateur 03/12 15 h 08) : chaque changement ouvre une question « c'est bon ? » NEUVE : un jeton neuf, donc un objet et un numéro neufs ; celle d'un changement
    d'avant, sans réponse, est périmée : elle quitte le registre (un « oui » qui la cite est refusé, ``question_inconnue``). Elle naît dans ce tour : le modèle (ou le code) la pose."""
    ouvertes = CONV.de(p).get(CLE_DES_QUESTIONS) or {}
    for cle in [c for c, q in ouvertes.items() if isinstance(q, dict) and q.get("type") == TYPE_CHANGEMENT_A_RELIRE]:
        ouvertes.pop(cle)
    question = {"type": TYPE_CHANGEMENT_A_RELIRE, "texte": "", "jeton": uuid.uuid4().hex}
    ouvrir(p, question)
    redonner(p, question, tour)
# L'ordre fixe : on finit ce qui est commencé (le doute sur un article, sa taille, l'étape de sa formule) avant de proposer, de relire, puis d'identifier.
# L'heure proposée vient en tête : fermé, la commande pour plus tard est la première question (décision d'Evan, 21/11 : « dès le début de l'appel,
# le magasin est fermé, voulez-vous planifier pour l'ouverture à 18 h »).
ORDRE = (TYPE_ANNULATION, contrat.TYPE_QUELLE_COMMANDE, "heure_proposee", "ambiguite", "variante", TYPE_DE_L_ETAPE, "proposition", TYPE_CHANGEMENT_A_RELIRE, "relecture", TYPE_DU_NUMERO,
         TYPE_DU_NUMERO_DICTE)
CLE_DES_NUMEROS = RC.CLE_DES_NUMEROS
CLE_DES_QUESTIONS = RC.CLE_DES_QUESTIONS  # objet → question (texte, choix…) ; une seule est posée (``conversation.question_de``)


def _norme(x: Any) -> str:
    return " ".join(str(x or "").casefold().split())


def objet(q: dict[str, Any], p: dict[str, Any]) -> str:
    """L'objet d'une question (mécanisme commun : ``registre_des_questions.objet``)."""
    return RC.objet(TABLE, q, p)


def nommer(q: dict[str, Any], p: dict[str, Any]) -> str:
    """La naissance d'une question (mécanisme commun : ``registre_des_questions.nommer``) ; un doute prend son numéro d'hésitation ici, une seule fois."""
    return RC.nommer(TABLE, q, p)


def _objet_de_naissance(q: dict[str, Any], p: dict[str, Any], naitre: bool) -> str:
    t = q.get("type")
    if t in ("variante", TYPE_DE_L_ETAPE):
        attente = P.a_completer(p)
        # RC9 (tirées du contrôle long) : l'objet est la ligne DONT PARLE la question (l'article en question), pas toujours la première qui attend : « une regina » dite
        # pendant la taille de la margherita pose la question de la regina sous l'objet de la regina, jamais sous celui de la margherita
        voulue = next((l for l in attente if q.get("article_en_question") and _norme(l.get("nom")) == _norme(q["article_en_question"])), None) or (attente[0] if attente else None)
        return f"{t}:{(voulue.get('ref') or voulue.get('n')) if voulue else _norme(q.get('groupe_id') or q.get('groupe'))}"  # C7 B3 : sans ligne qui attend, le groupe à choisir (son identifiant de la base, sinon son nom ; plus le texte)  # par article : deux lignes du même article attendent la MÊME question (une réponse les complète toutes)
    if t == "ambiguite":
        if naitre:
            CONV.de(p)["hesitations_nees"] = int(CONV.de(p).get("hesitations_nees") or 0) + 1
        return f"ambiguite:{int(CONV.de(p).get('hesitations_nees') or 0) + (0 if naitre else 1)}"
    if t == "proposition":
        return f"proposition:{_norme(q.get('geste') or q.get('article_propose'))}"  # L4-7 (geste 10) : une question par famille, nommée par son geste
    if t == TYPE_CHANGEMENT_A_RELIRE and q.get("jeton"):
        return f"{t}:{q['jeton']}"  # Q-N4 : chaque changement, sa question, son numéro
    return str(t)


def _dit_de_l_hesitation(q: dict[str, Any]) -> str | None:
    """La signature d'un doute : l'article tel que dit qui l'a ouvert (le mot, la quantité, ses précisions) ; ``None`` pour les autres types et sans lui."""
    if q.get("type") != "ambiguite":
        return None
    dit = q.get("article_dit")
    if not isinstance(dit, dict):
        return None
    return _norme(repr(sorted((k, v) for k, v in dit.items() if v not in (None, "", [], {}))))


def numero(p: dict[str, Any], cle: str) -> str:
    """Le numéro attaché à l'objet : donné une fois, gardé ensuite (RC9)."""
    return RC.numero(p, cle)


def condition(p: dict[str, Any], q: dict[str, Any]) -> bool:
    """La question existe tant que ceci est vrai DANS L'ÉTAT (audit du code M1, tableau des quatre propriétés)."""
    if q.get("type") == TYPE_ANNULATION:
        return ETAPE.courante(p) == ENREGISTREE or ETAPE.reprise_gardee(p) is not None  # R1 : la commande gardée après une allergie se confirme aussi
    t = q.get("type")
    if t == TYPE_CHANGEMENT_A_RELIRE:
        return ETAPE.courante(p) == ENREGISTREE and isinstance(p.get(contrat.CLE_VERSION_A_RELIRE), dict)  # CMD-11 : elle tombe avec la version d'avant gardée (réponse, annulation)
    if ETAPE.courante(p) == ANNULEE or (ETAPE.courante(p) == ENREGISTREE and t not in ("variante", "ambiguite", TYPE_DE_L_ETAPE)):
        # enregistrée, la commande se change encore (E10) : la question d'une ligne changée se pose ; les autres sont closes
        return False
    if t == contrat.TYPE_QUELLE_COMMANDE:
        return not p.get("lignes") and not p.get("mode")  # Pierre 1 : elle tombe dès que le client commence autre chose ; retrouvée ou introuvable, la case de recherche la ferme
    if t in ("variante", TYPE_DE_L_ETAPE):
        # RC9 : la question tombe avec SA ligne (sa taille donnée par un changement), pas seulement quand plus aucune ligne n'attend
        cle = str(q.get("objet") or "").split(":", 1)[-1]
        return any(str(l.get("ref") or l.get("n")) == cle for l in P.a_completer(p)) if cle and cle != str(q.get("objet")) else bool(P.a_completer(p))
    if t == "proposition":
        return _proposition_tient(p)
    if t == "heure_proposee":
        return not p.get("heure_voulue")
    if t == "relecture":
        return bool(P.lignes_pretes(p)) and not ETAPE.accord(p) and isinstance(p.get("relecture"), dict) and bool(p["relecture"])
    if t == TYPE_DU_NUMERO:
        # n° 44 : lue dans la commande et au journal du dit : le numéro n'est pas encore noté, et la dernière proposition n'a pas été refusée
        return (ETAPE.accord(p) and not (p.get("client") or {}).get("telephone")
                and J.fois(p, "numero_propose") > J.fois(p, "numero_refuse"))
    if t == TYPE_DU_NUMERO_DICTE:
        tel = (p.get("client") or {}).get("telephone")
        return ETAPE.accord(p) and bool(tel) and p.get("numero_dicte_accepte") != tel
    return True  # l'ambiguïté : posée tant qu'elle n'est pas résolue par sa réponse ou par un de ses candidats nommé (``porte``, case ajouter : elle quitte alors le registre)


QUESTIONS_A_CHOIX = (formule_a_etapes.TYPE_DE_LA_QUESTION, "variante", "ambiguite")  # les types qui gardent leur question sur ``choix_manquant`` (l'ambiguïté à article dit est tranchée avant, par son propre cas)


def _une_idee_est_prise(p: dict[str, Any], proposee: dict[str, Any]) -> bool:
    """Une idée de la question est déjà au panier : pour un supplément, l'option dans les choix d'une ligne visée ; sinon une ligne qui porte son nom."""
    noms = [_norme(i.get("nom")) for i in proposee.get("idees") or [] if isinstance(i, dict) and i.get("nom")]
    if proposee.get("geste") == "supplement":
        cibles = set(proposee.get("cibles") or [])
        return any(_norme(c.get("nom")) in noms for l in p.get("lignes") or [] if l.get("n") in cibles for c in l.get("choix") or [] if isinstance(c, dict))
    # Q-N14 (R-G 3) et audit 1 : une offre presque atteinte propose un article déjà au panier ; seule une ligne où un article est entré après la question compte (neuve ou plus nombreuse)
    prises = P.lignes_prises_depuis(p, proposee.get("lignes_avant") or {})
    return any(_norme(l.get("nom")).startswith(n) for l in prises for n in noms)


def _proposition_tient(p: dict[str, Any]) -> bool:
    """L4-6 (geste 10) : la réponse retire ``proposition_en_plus`` (oui, non, DC3, client pressé) : sa présence suffit, plus de marqueur de refus. L4-7 (geste 10) :
    la question tient tant qu'aucune de ses idées n'est au panier (« oui » seul à plusieurs idées la remet)."""
    proposee = p.get("proposition_en_plus")
    return isinstance(proposee, dict) and not _une_idee_est_prise(p, proposee)


def _ferme(q: dict[str, Any], sens: str | None, r: Any, valeurs: list[str] | None) -> bool:
    """Lot 7a (n° 7) : cette réponse ferme-t-elle la question ? Lu sur le type, le sens et le statut du résultat, jamais sur un drapeau posé par la réponse.
    La relecture ne se ferme que sur un « oui » ; la question qui demande un « oui » ou un « non » (annulation, numéro) ne se ferme que sur l'un
    des deux ; l'heure proposée, le doute, la taille et l'étape restent posés quand la réponse n'a rien posé."""
    t = q.get("type")
    if t == "relecture":
        return sens == "accepte" and not (r.faits or {}).get("relecture_pas_entendue")  # C6 : un « oui » sans la phrase du total dite ne ferme rien
    if t == contrat.TYPE_QUELLE_COMMANDE:
        return False  # Pierre 1 : seule la case de recherche la ferme (``porte._case_retrouver``) ; une réponse implicite « autre » ne la ferme pas
    if t in QUESTIONS_A_ENTENDRE and (r.faits or {}).get(QUESTION_PAS_ENTENDUE):
        return False  # Q-N4 : un « oui » à une question jamais entendue ne ferme rien
    if t in (TYPE_ANNULATION, TYPE_DU_NUMERO, TYPE_DU_NUMERO_DICTE, TYPE_CHANGEMENT_A_RELIRE):  # CMD-11 (second audit) : « c'est bon ? » attend un « oui » ou un « non »
        return sens in ("accepte", "refuse")
    if t == "proposition":
        faits = r.faits or {}
        return not (faits.get("rien_ajoute") and ("a_preciser" in faits or "lignes_possibles" in faits))  # L4-7 (C13, C15) : rien de nommé parmi plusieurs : elle reste
    if t == "heure_proposee":
        return not (sens == "autre" and not any(str(v).strip() for v in valeurs or []))  # le texte nettoyé, comme la réponse à l'heure (R5)
    if t == "ambiguite" and isinstance(q.get(CLE_ARTICLE_DIT), dict):
        rien_pose = r.statut == "OK" and bool((r.faits or {}).get("rien_ajoute"))
        return not (rien_pose and not (sens == "refuse" and not any(str(v).strip() for v in valeurs or [])))  # le texte nettoyé, comme pour l'heure
    if t in QUESTIONS_A_CHOIX:
        # la réponse à un choix garde sa question quand elle ne choisit pas (T41 : étape, taille, doute à candidats ; un « oui » ne choisit pas entre deux) : son refus porte l'identifiant de la question (R3) ; le même mot rendu par le choix entre deux contenus la ferme
        return not (r.statut == "HORS_CARTE" and (r.faits or {}).get("raison") in ("choix_manquant", "plusieurs_choix") and (r.faits or {}).get("question") == q.get("id"))
    return True


# Ce que la commande dit de ses questions : l'ordre, la condition, l'objet de naissance, la signature du doute, ce qui ferme. C6 n° 7 : plus de texte du jour (l'annulation n'a plus
# de texte : le modèle la pose, le montant d'aujourd'hui exigé de sa phrase par la porte).
TABLE = RC.Table(ordre=ORDRE, condition=lambda p, q: condition(p, q), objet_de_naissance=_objet_de_naissance, signature=_dit_de_l_hesitation, ferme=_ferme)

CLE_DERNIERE_FERMEE = RC.CLE_DERNIERE_FERMEE


def ouvrir(p: dict[str, Any], q: dict[str, Any] | None) -> None:
    """Une question née d'un résultat du moteur entre au registre (mécanisme commun)."""
    RC.ouvrir(TABLE, p, q)


def redonner(p: dict[str, Any], q: dict[str, Any] | None, tour: int) -> None:
    """La même question redonnée exprès dans ce tour (mécanisme commun : ``registre_des_questions.redonner``)."""
    RC.redonner(TABLE, p, q, tour)


def est_deja_ouverte(p: dict[str, Any], q: dict[str, Any] | None) -> bool:
    return RC.est_deja_ouverte(TABLE, p, q)


def fermee_sans_reponse_au_tour_d_avant(p: dict[str, Any], type_de_la_question: str) -> bool:
    return RC.fermee_sans_reponse_au_tour_d_avant(p, type_de_la_question)


def fermer(p: dict[str, Any], q: dict[str, Any] | None, sens: str | None = None) -> None:
    RC.fermer(TABLE, p, q, sens)


def tout_fermer(p: dict[str, Any]) -> None:
    """La commande repart de zéro (vidée) ou est annulée : toutes ses questions tombent, ses articles en doute et sa proposition avec elles."""
    CONV.de(p).pop(CLE_DES_QUESTIONS, None)
    p.pop("proposition_en_plus", None)
    CONV.poser_question(p, None)


def choisir(p: dict[str, Any], tour: int, de_l_etat: list[dict[str, Any]] | None = None) -> dict[str, Any] | None:
    """La question posée après la fiche (mécanisme commun, table de la commande)."""
    return RC.choisir(TABLE, p, tour, de_l_etat)


QUESTIONS_AVANT_LA_RELECTURE = ("ambiguite", "variante", TYPE_DE_L_ETAPE)  # ce qui se finit avant de relire : un article en doute, sa taille, l'étape de sa formule


def question_en_doute(p: dict[str, Any]) -> dict[str, Any] | None:
    """La première question ouverte au registre sur un article encore en doute (RC10) : tant qu'elle vit, la commande ne se relit pas."""
    for q in (CONV.de(p).get(CLE_DES_QUESTIONS) or {}).values():
        if isinstance(q, dict) and q.get("type") in QUESTIONS_AVANT_LA_RELECTURE and condition(p, q):
            return q
    return None


def reponse_implicite(fiche: dict[str, Any], question: dict[str, Any] | None, posee: bool) -> dict[str, Any]:
    return RC.reponse_implicite(fiche, question, posee)
