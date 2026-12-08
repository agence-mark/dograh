"""[.mark] Lot 7a : la table de la parole. UN seul endroit décide qui parle après une fiche : ``(Du, phrase du modèle) -> mode``.

Avant : une cascade d'une vingtaine de ``if`` (``parole._decision_du_tour``), chacun un cas nommé avec ses drapeaux. Ici : des LIGNES, lues dans l'ordre, la première
dont la condition est vraie décide. Une condition se lit sur le ``Du`` (ce qui est dû, ``du.py``), sur la forme de la phrase (vide, pose une question, porte un chiffre)
et sur l'état du tour : jamais sur les mots de la personne ni sur le nom d'une case (D1). Aucun mot du métier.

Le mode dit QUI PARLE : ``A_DIRE_SEUL`` (la phrase est dite, le tour s'arrête) ou ``SECOND_PASSAGE`` (la phrase est jetée, le modèle repasse avec le retour). Le code ne dit
mot pour mot que ses phrases réglées, après la phrase du modèle (``suffixe`` : le numéro, le total, le rendu, la question M108 ou DC10 ; C6) ; plus aucune porte ne pose ``avant`` (C6 n° 12).
"""

from __future__ import annotations

from api.services.actions_communes import conversation as CONV
import json
from dataclasses import dataclass
from typing import Any, Callable

from api.services.actions_communes.barriere_des_chiffres import chiffre_dans_la_phrase, porte_les_chiffres, remplacer_les_chiffres, sans_balisage
from api.services.actions_communes.du import RETRAIT_D_UNE_LIGNE, RIEN_CHANGE, Du
from api.services.phrases.catalogue import REPONSE_PERDUE
from api.services.actions_communes.repli import refus_qui_attend_le_client
from api.services.actions_communes.parole import (
    A_DIRE_SEUL, FAITS_A_DIRE, FORMULE_AJOUTEE, MANQUE, QUESTION_DEJA_DONNEE, SANS_OUTIL, SECOND_PASSAGE, SUFFIXE, Decision, EtatDuTour,
    apres_un_refus, demande_ce_qui_est_du, exiges_du_moment, la_suite_reglee, pose_une_question, question_due_sans_suite, question_nee_dans_ce_tour, suite_sans_question,
)

FAIT_ACCOMPLI = "fait_accompli_du_modele"  # motif : le modèle dit le fait accompli (C6 n° 5), le code dit la suite après sa phrase


@dataclass
class Entrees:
    """Tout ce que la table lit : le ``Du``, la phrase, ce que le code dit lui-même, et l'état du tour (qui bouge dans une ligne)."""

    du: Du
    phrase: str
    avant: str
    suffixe_du_code: str | None
    exiges: dict | None  # C6 n° 5 : un fait accompli que le modèle dit, avec les valeurs exigées de sa phrase (``None`` : aucun)
    question_nee: bool  # elle est née dans CE tour
    question_id: Any
    suffixe_avant: str | None  # la phrase réglée que le code dit après la phrase (le total de la relecture), posée au passage précédent
    ancre_avant: str | None  # C7 (a) : l'identité de la question qui la portait, posée par la table avec elle
    chiffre: bool
    objet_en_cours: bool
    en_attente: bool  # une question attend dans le dossier
    etat: EtatDuTour
    retour: dict
    p: dict | None
    confirmation: str | None = None  # PE-2 (Q4) : la phrase réglée « C'est enregistré. » de la commande qui vient d'être enregistrée (``textes["confirmation_reglee"]``)
    fiche_vide: bool = False  # PE-2 (Q3) : la fiche jouée ne porte aucune case (seulement la phrase du modèle) : lue sur ses arguments (``parole.fiche_vide``)

    @property
    def question_deja_donnee(self) -> bool:
        return bool(self.question_nee and self.question_id == self.etat.question_donnee and self.etat.question_donnee and self.phrase and not self.chiffre)

    @property
    def question_donnee_dite(self) -> bool:
        """La question du dossier (née ou non dans ce tour) a déjà été donnée au modèle, et sa phrase peut être dite."""
        return bool(self.question_id and self.question_id == self.etat.question_donnee and self.phrase and not self.chiffre)


def _texte(e: Entrees) -> Decision:
    return Decision(A_DIRE_SEUL, a_dire=e.avant, motif="texte_du_code")


def _second(motif: str, avant: Callable[[Entrees], None] | None = None) -> Callable[[Entrees], Decision]:
    def decider(e: Entrees) -> Decision:
        if avant:
            avant(e)
        return Decision(SECOND_PASSAGE, motif=motif)

    return decider


def _rendre_la_fiche(e: Entrees) -> None:
    e.etat.fiches -= 1  # une fiche vide n'est pas une fiche


def _suite_du_code_sans_question(e: Entrees) -> str | None:
    """PE-2 (Q5) : la suite que le code dit après la confirmation ou le changement du modèle (un fait accompli : ses valeurs exigées sont posées, par cette fiche ou par un passage d'avant du tour)
    quand elle ne pose pas de question (le rendu de monnaie). Les autres suites ne sont pas touchées."""
    suite = e.suffixe_du_code or e.suffixe_avant
    fait_accompli = e.exiges is not None or e.etat.exiges is not None
    return suite if fait_accompli and suite_sans_question(suite) else None


def _du_a_reposer(e: Entrees) -> bool:
    """Une question attend, ou un manque est dû, et la phrase du modèle n'en pose aucune (une question à la fois) : ce que le modèle a oublié. Lu sur la forme (le « ? », le dossier), jamais sur les mots.
    PE-2 (Q5, choix A) : quand le code dit une suite sans question après la phrase (le rendu), la question qui attend n'est pas due avant elle : elle reste au registre pour le tour suivant ;
    un manque reste dû."""
    question_qui_attend = e.en_attente and _suite_du_code_sans_question(e) is None
    return not demande_ce_qui_est_du(e.phrase, e.p) and (question_qui_attend or bool(e.du.manque))


def _dite_seule(e: Entrees, motif: str) -> Decision:
    """La phrase du modèle est dite seule ; PE-2 (Q5) : suivie de la suite du code sans question (le rendu) quand une question attend, la suite n'est pas perdue."""
    suite = _suite_du_code_sans_question(e) if e.en_attente else None
    return Decision(A_DIRE_SEUL, a_dire=" ".join(x for x in (e.phrase, suite) if x), motif=motif)


def _relancer_le_fait(e: Entrees, motif: str) -> Decision | None:
    """C5 (décision d'Evan 25/11 8 h 45) : le code ne complète plus la phrase du modèle par la question ou le manque ; il le laisse repasser avec le retour, UNE fois par tour
    (``EtatDuTour.relance_du_fait``, la même que la relance du repli) ; ensuite sa phrase est dite seule. ``None`` : rien n'est dû, ou la relance est déjà faite."""
    if not _du_a_reposer(e) or e.etat.relance_du_fait:
        return None
    e.etat.relance_du_fait = True
    _poser_la_phrase_reglee(e, e.suffixe_avant)  # le prix que le code doit dire après la phrase n'est pas perdu : il suit la phrase du second passage
    return Decision(SECOND_PASSAGE, motif=motif)


def _la_relance_ratee(e: Entrees) -> Decision:
    """T12 (coordinateur 26/11 10 h 45 ; reprise R1 de C6) : la relance du tour est faite et la fiche ne change toujours rien : relance ratée. Le code dit la suite réglée
    (la phrase réglée de cette fiche ou d'une fiche d'avant du tour, ``la_suite_reglee``), sinon la phrase réglée « pas compris » de l'agent (P3 : ``a_dire`` vide, motif
    ``REPONSE_PERDUE``, dite par la voix) ; jamais une seconde relance. PE-2 (Q3, point d'étape du 26/11) : sans suite réglée, la fiche rejouée est VIDE (aucune case) et rien n'est dû
    (``_du_a_reposer``) : la phrase du modèle, sans chiffre, est dite seule (« Ah merci. » / « Avec plaisir. »). Lu sur la forme, jamais sur les mots : une fiche vide qui n'a rien
    changé laisse passer aussi un « C'est noté. » sans rien de dû ; c'est le prix de la décision."""
    _poser_la_phrase_reglee(e, e.suffixe_du_code or e.suffixe_avant)
    suite = la_suite_reglee(e.etat)
    if not suite and e.fiche_vide and e.phrase and not e.chiffre and not _du_a_reposer(e):
        return Decision(A_DIRE_SEUL, a_dire=e.phrase, motif="fait")
    return Decision(A_DIRE_SEUL, a_dire=suite, motif=SUFFIXE if suite else REPONSE_PERDUE)


def _rien_change(e: Entrees) -> Decision:
    """Une fiche qui ne change rien est une phrase sans outil : retenue une fois par tour (la relance du tour) ; rejouée sans rien changer, c'est une relance ratée
    (``_la_relance_ratee``). Sans rien en cours : sa phrase est jetée si elle est vide, porte un chiffre ou oublie ce qui est dû (le modèle repasse une fois), sinon dite seule."""
    etat, phrase = e.etat, e.phrase
    etat.fiches -= 1
    if etat.rattrapage_a_joue or etat.relance_du_fait:
        return _la_relance_ratee(e)
    if e.objet_en_cours or e.en_attente:
        etat.rattrapage_a_joue = etat.relance_du_fait = True
        etat.retenues.append(SANS_OUTIL)
        return Decision(SECOND_PASSAGE, motif=RIEN_CHANGE)
    if not phrase or e.chiffre:
        return Decision(SECOND_PASSAGE, motif="sans_phrase" if not phrase else "chiffre")
    e.etat.jetee = None
    if (relance := _relancer_le_fait(e, MANQUE)) is not None:
        return relance
    return _dite_seule(e, "fait")


def _question(e: Entrees) -> Decision:
    """Une question née dans ce tour. Déjà donnée au modèle : sa phrase est dite (puis la phrase réglée du code, le total de la relecture) ; si elle oublie la question, le modèle
    repasse une fois (C5) ; sinon le modèle repasse avec elle."""
    etat, phrase = e.etat, e.phrase
    if e.question_donnee_dite:
        e.etat.jetee = None
        if (relance := _relancer_le_fait(e, MANQUE)) is not None:
            return relance
        if e.du.rien_change and not pose_une_question(phrase):
            return _la_relance_ratee(e)  # 7c (T12) : la fiche ne change rien et la relance du tour est faite : jamais « C'est noté. » seul quand rien n'est noté
        return Decision(A_DIRE_SEUL, a_dire=" ".join(x for x in (phrase, e.suffixe_avant) if x), motif=QUESTION_DEJA_DONNEE)
    etat.question_donnee = e.question_id
    _poser_la_phrase_reglee(e, e.suffixe_du_code)
    return Decision(SECOND_PASSAGE, motif="question_nouvelle")


def _fait_accompli(e: Entrees) -> Decision:
    """C6 n° 5 (décision d'Evan 25/11 9 h 30) : un fait accompli que le MODÈLE dit (la commande enregistrée), suivi de ce que le code dit après lui (le rendu, la question M108). Sa phrase
    part avec la suite si elle dit les valeurs exigées (l'heure), sans chiffre de plus, sans question en double, et, quand le code ne dit rien après elle et qu'une question attend (DC4,
    la proposition, la relecture de la réservation), si elle pose cette question (reprise R2) ; sinon le modèle repasse avec le retour, la suite gardée pour sa phrase."""
    etat, phrase, suite = e.etat, e.phrase, e.suffixe_du_code
    exiges = e.exiges or {}
    en_double = bool(suite) and pose_une_question(phrase)  # PE-2 (Q5) : une question du modèle viendrait avant la suite du code (le rendu) ou en ferait deux : elle attend le tour suivant
    due = question_due_sans_suite(phrase, suite, e.en_attente, e.p)
    # T43 : annulée dans la fiche, la commande continue (un mode, une adresse) : ce qui manque est dû comme ailleurs ; le modèle repasse une fois par tour (C5)
    manque_du = bool(e.du.manque) and not demande_ce_qui_est_du(phrase, e.p) and not etat.relance_du_fait
    dite = bool(phrase) and not apres_un_refus(etat) and not e.chiffre and not en_double and not due and porte_les_chiffres(phrase, exiges, etat.faits_du_refus)
    if dite and not manque_du:
        etat.jetee = None
        return Decision(A_DIRE_SEUL, a_dire=" ".join(x for x in (phrase, suite) if x), motif=FAIT_ACCOMPLI)
    if dite:
        etat.relance_du_fait = True  # M3 : la relance du tour n'est prise que si elle a lieu pour le manque ; une phrase vide ou avec un chiffre repasse de toute façon
    _poser_la_phrase_reglee(e, suite)
    etat.exiges = exiges
    if exiges and not etat.ancre:
        etat.ancre = ancre_de_la_question(e.p)  # le code ne dit rien : ce sont les valeurs exigées que la question en attente porte (S1)
    etat.confirmation_reglee = e.confirmation or etat.confirmation_reglee
    return Decision(SECOND_PASSAGE, motif=FAIT_ACCOMPLI)


def _formule(e: Entrees) -> Decision:
    e.etat.jetee_apres_une_formule = True
    return Decision(SECOND_PASSAGE, motif=FORMULE_AJOUTEE)


def _dite_ou_due(e: Entrees) -> Decision:
    """La phrase du modèle n'est dite seule que si rien n'est dû : ce qui manque, quand elle ne pose aucune question, est dû (elle est jetée, le modèle repasse). 7c (C5, décision
    d'Evan 25/11 8 h 45) : la question qui attend est due comme le manque (``_du_a_reposer``) ; le modèle repasse une fois par tour, ensuite sa phrase est dite seule."""
    if e.du.manque and not demande_ce_qui_est_du(e.phrase, e.p) and not e.etat.relance_du_fait:
        return Decision(SECOND_PASSAGE, motif=MANQUE)
    e.etat.jetee = None
    if (relance := _relancer_le_fait(e, MANQUE)) is not None:
        return relance
    return _dite_seule(e, "fait")


# Les lignes, dans l'ordre : la première dont la condition est vraie décide.
LIGNES: tuple[tuple[str, Callable[[Entrees], bool], Callable[[Entrees], Decision]], ...] = (
    ("texte du code (exception § 2)", lambda e: bool(e.avant), _texte),
    ("fait accompli dit par le modèle", lambda e: e.exiges is not None, _fait_accompli),
    ("refus", lambda e: apres_un_refus(e.etat), _second("refus")),
    ("faits à dire sur une fiche vide", lambda e: e.du.rien_change and "faits_a_dire" in e.du.faits_au_modele, _second(FAITS_A_DIRE, avant=_rendre_la_fiche)),
    ("rien n'a changé", lambda e: e.du.rien_change and not e.question_deja_donnee, _rien_change),
    ("fait bloquant", lambda e: "fait_bloquant" in e.du.faits_au_modele, _second("fait_bloquant")),
    ("faits à dire", lambda e: "faits_a_dire" in e.du.faits_au_modele, _second(FAITS_A_DIRE)),
    ("question née", lambda e: e.question_nee, _question),
    ("ligne retirée", lambda e: RETRAIT_D_UNE_LIGNE in e.du.faits_qui_engagent, _second("retrait")),
    ("formule ajoutée", lambda e: "formule_ajoutee" in e.du.faits_qui_engagent, _formule),
    ("phrase vide", lambda e: not e.phrase, _second("sans_phrase")),
    ("phrase qui porte un chiffre", lambda e: e.chiffre, _second("chiffre")),
    ("phrase dite", lambda e: True, _dite_ou_due),
)


def ligne_qui_decide(e: Entrees) -> str:
    """Le nom de la première ligne dont la condition est vraie (la dernière répond toujours)."""
    return next(nom for nom, condition, _ in LIGNES if condition(e))


def decider(e: Entrees) -> Decision:
    """La décision de la parole pour ce retour : la première ligne dont la condition est vraie. Reprise R3 de C6 : la phrase réglée que le code doit dire (posée par cette fiche ou par
    une fiche d'avant du tour) tient jusqu'à ce qu'elle soit dite ; une ligne qui fait repasser le modèle sans la garder la remet (``_garder_la_phrase_reglee``). Reprise S1 : celle
    d'une fiche d'avant n'est plus vraie quand cette fiche a changé quelque chose et que la question qui la portait n'attend plus ; elle est jetée (``_jeter_la_phrase_perimee``)."""
    _jeter_la_phrase_perimee(e)
    nom = ligne_qui_decide(e)
    decision = _garder_la_phrase_reglee(e, next(decider_ for n, _, decider_ in LIGNES if n == nom)(e))
    if decision.mode == A_DIRE_SEUL:
        e.etat.confirmation_reglee = None  # une phrase dite seule la porte déjà (le modèle, ou la suite réglée avec elle) : la confirmation de secours n'est jamais redite
    return decision


def _garder_la_phrase_reglee(e: Entrees, decision: Decision) -> Decision:
    """Le modèle repasse et aucune phrase réglée n'attend sa phrase : celle de cette fiche, sinon celle d'une fiche d'avant du tour (``suffixe_avant``), est remise, comme
    ``_relancer_le_fait``. Une phrase dite seule (``A_DIRE_SEUL``) garde ce que sa ligne a décidé. Exception : la fiche est refusée parce que le client doit répondre d'abord
    (``refus_qui_attend_le_client``) : la question du modèle finit la réplique, la phrase réglée d'un passage d'avant n'est pas remise ; la relecture qui la portait reste posée et le code la redonne au tour suivant (``porte._relecture_a_reposer``)."""
    if decision.mode == SECOND_PASSAGE and not e.etat.suffixe:
        _poser_la_phrase_reglee(e, e.suffixe_du_code or (None if refus_qui_attend_le_client(e.retour) else e.suffixe_avant))
    return decision


def ancre_de_la_question(p: dict | None) -> str | None:
    """C7 (a) : l'identité de la question qui attend dans le dossier (``CONV.identite_de_la_question`` : son numéro, son type, son objet, jamais son texte dit par le modèle), en
    texte pour survivre à l'état du tour ; ``None`` sans question."""
    q = CONV.question_de(p)
    return json.dumps(CONV.identite_de_la_question(q), default=str) if isinstance(q, dict) else None


def _poser_la_phrase_reglee(e: Entrees, texte: str | None) -> None:
    """La table pose la phrase réglée avec son ancre : celle de cette fiche est portée par la question qui attend maintenant ; celle d'un passage précédent garde la sienne."""
    e.etat.suffixe = texte
    e.etat.ancre = None if not texte else (ancre_de_la_question(e.p) if texte == e.suffixe_du_code else e.ancre_avant)


def _la_question_qui_la_portait_attend(e: Entrees) -> bool:
    """C7 (a) : la question qui attend est celle qui portait la phrase réglée d'avant : même identité que l'ancre posée par la table avec elle. Une seule ancre, lue sur le dossier."""
    a_dire = e.suffixe_avant or e.etat.exiges is not None or isinstance(e.etat.total_a_dire, dict)  # le code ne dit plus rien : ce qui est dû, ce sont les valeurs exigées
    return bool(a_dire and e.ancre_avant and ancre_de_la_question(e.p) == e.ancre_avant)


def _jeter_la_phrase_perimee(e: Entrees) -> None:
    """Reprise S1 de C6 : la phrase réglée d'un passage précédent (``suffixe_avant`` : le total d'une relecture, la question DC10) ne tient que si cette fiche n'a rien changé, ou si la
    question qui la portait attend toujours (``_la_question_qui_la_portait_attend``). Sinon elle est jetée, avec ce qui prouvait qu'elle était entendue (``etat.total_a_dire``, sauf s'il
    est celui de la question qui attend) et les valeurs exigées d'un passage précédent (``etat.exiges``, sauf si cette fiche en pose)."""
    due = e.suffixe_avant or e.etat.exiges is not None or isinstance(e.etat.total_a_dire, dict)
    if not due or e.du.rien_change or _la_question_qui_la_portait_attend(e):
        return
    e.suffixe_avant = None
    if e.exiges is None:
        e.etat.exiges = None
    attendu = e.etat.total_a_dire
    if isinstance(attendu, dict) and attendu.get("jeton") != (CONV.question_de(e.p) or {}).get("jeton"):
        e.etat.total_a_dire = None


def entrees_du_retour(retour: dict, phrase: str, etat: EtatDuTour, paroles: list[str], p: dict | None, textes: dict, objet_en_cours: bool | None,
                      suffixe_avant: str | None, ancre_avant: str | None = None, fiche_vide: bool = False) -> Entrees:
    """Ce que la table lit, rassemblé depuis le retour de la fiche et l'état du tour."""
    from api.services.actions_communes.du import du_du_retour

    du = du_du_retour(retour)
    dossier_q = CONV.question_de(p)
    exiges = textes.get("chiffres_exiges") if isinstance(textes.get("chiffres_exiges"), dict) else None
    if exiges:
        etat.exiges_du_passage = {**(etat.exiges_du_passage or {}), **exiges}
        etat.faits_du_refus.append(exiges)  # les valeurs exigées sont données au modèle : elles passent la barrière des chiffres, dans ce passage et le suivant
    # R1 (K11) : un chiffre faux de la phrase est remplacé par la valeur exigée du même genre ; ``chiffre`` ne reste vrai que s'il n'y a pas de valeur du genre (second passage)
    phrase = remplacer_les_chiffres(phrase, etat.executees, paroles, etat.faits_du_refus, {**exiges_du_moment(etat), **(exiges or {})}) if phrase else phrase
    if objet_en_cours is None:
        objet_en_cours = bool(isinstance(p, dict) and (p.get("lignes") or p.get("mode") or p.get("enregistree")))
    return Entrees(
        du=du, phrase=phrase, confirmation=sans_balisage(str(textes.get("confirmation_reglee") or "")) or None, avant=sans_balisage(str(textes.get("avant") or "")), suffixe_du_code=sans_balisage(str(textes.get("suffixe") or "")) or None, exiges=exiges,
        question_nee=question_nee_dans_ce_tour(p, etat.tour),
        question_id=dossier_q.get("id") if isinstance(dossier_q, dict) else None, suffixe_avant=suffixe_avant, ancre_avant=ancre_avant,
        chiffre=bool(phrase) and chiffre_dans_la_phrase(phrase, etat.executees, paroles, etat.faits_du_refus), objet_en_cours=objet_en_cours, en_attente=isinstance(dossier_q, dict),
        etat=etat, retour=retour, p=p, fiche_vide=fiche_vide)
