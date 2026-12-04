"""[.mark] Mécanisme commun : le transfert vers une personne, tel que la porte d'un métier le dit au modèle (10B-d, X10 ; V-7).

Une seule règle, celle de la liste des outils (``CustomToolManager._transfert_expose`` : numéro réglé, ouverture, un seul renvoi), jamais une seconde écrite ici : l'agent ne dit
« je vous passe le restaurant » que devant un outil de transfert que le modèle voit vraiment (refus n° 16). Le réglage « un seul renvoi » se lit sur les réglages de l'agent de l'étape.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from loguru import logger

from api.services.equipe.transferts_humains import un_renvoi_a_echoue
from api.services.etablissements.appel import CLE_NUMERO_TRANSFERT


def transfert_de_l_appel(ctx: Any) -> str:
    """10B-d : le fait ``transfert`` (``possible`` / ``impossible``) que le modèle reçoit. ``possible`` SEULEMENT si l'outil de transfert du gabarit est vraiment montré dans cet appel."""
    from api.services.workflow.pipecat_engine_custom_tools import POSE_PAR_LE_GABARIT, CustomToolManager

    moteur = SimpleNamespace(_call_context_vars=ctx.appel or {}, _gathered_context=ctx.fiche, reglages_appel=getattr(ctx, "configurations", None))
    outil = SimpleNamespace(category="transfer_call", definition={"type": "transfer_call", "config": {
        "destination_source": "static", "destination": "{{" + CLE_NUMERO_TRANSFERT + "}}", "pose_par": POSE_PAR_LE_GABARIT}})
    return "possible" if CustomToolManager(moteur, agent=SimpleNamespace())._transfert_expose(outil) else "impossible"


def etat_du_transfert(ctx: Any) -> str:
    """V-7 : où en est le transfert dans CET appel, en trois mots fermés. ``echoue`` : un renvoi vers une personne a déjà échoué (personne n'a décroché, répondeur, occupé) : l'agent a repris
    l'appel et ne transfère pas une seconde fois, même quand le réglage « un seul renvoi » est éteint. Sinon ``possible`` ou ``impossible`` (``transfert_de_l_appel``)."""
    try:
        if un_renvoi_a_echoue(ctx.fiche if isinstance(ctx.fiche, dict) else None):
            return "echoue"
        etat = transfert_de_l_appel(ctx)
        if etat == "possible":
            laisser_le_transfert_a_un_autre_sujet(ctx)
        return etat
    except Exception as erreur:  # ⛔ ne lève jamais : sans réponse sûre, le transfert est dit impossible (jamais promis)
        logger.warning(f"[.mark] Transfer state not read, taken as impossible: {type(erreur).__name__}")
        return "impossible"


# V-7 (audit, 03/12 (a)) : ce que le modèle entend quand le transfert d'un grand groupe (réglage « passer d'abord par une personne ») n'a pas abouti : UNE consigne, jamais « prends la demande pour un rappel ».
# Suites V-7 (deuxième reprise, coordinateur 03/12 13 h 02) : la reprise n'est donnée que si la réservation peut se prendre ; ici on ne le sait pas encore (vingt-cinq sans durée réglée, l'heure
# prise…) : la consigne envoie à l'outil de réservation sans rien promettre ; c'est son retour qui dit la suite (relecture, heure libre, précision, rappel), comme pour toute demande
# (troisième audit des suites V-7, 03/12 14 h 37 : plus de reprise annoncée à l'avance).
CONSIGNE_ECHEC_TRANSFERT_GRAND_GROUPE = (
    "Le transfert n'a pas abouti : personne n'est disponible au restaurant. Dis-le à l'appelant, puis reprends sa demande avec l'outil de réservation, avec ce qu'il t'a déjà dit, "
    "et suis sa consigne ; ne lui promets aucune réservation avant sa réponse."
)

# Second audit V-7 (3) : la phrase réglable « le transfert échoue » (allumée) a déjà dit l'échec à l'appelant : le modèle ne reçoit pas « dis-le » en plus, il reprend la demande.
CONSIGNE_ECHEC_TRANSFERT_GRAND_GROUPE_DEJA_DIT = (
    "Le transfert n'a pas abouti : personne n'est disponible au restaurant, et l'appelant en a déjà été informé. Ne le redis pas ; reprends sa demande avec l'outil de réservation, "
    "avec ce qu'il t'a déjà dit, et suis sa consigne ; ne lui promets aucune réservation avant sa réponse."
)


def l_echec_est_celui_d_un_grand_groupe(fiche: Any) -> bool:
    """Le renvoi qui vient d'échouer est-il celui d'un grand groupe que la réservation a demandé (``transfert_d_abord_demande``) ? Si oui, la marque est consommée et ``grand_groupe_sans_reponse`` posée
    (la reprise la lit) ; sinon rien ne change : un renvoi raté pour un autre sujet ne déclenche pas la reprise. ⛔ Ne lève jamais."""
    try:
        from api.services.reservation.moteur import CLE, GRAND_GROUPE_SANS_REPONSE, TRANSFERT_D_ABORD_DEMANDE

        etat = fiche.get(CLE) if isinstance(fiche, dict) else None
        if not isinstance(etat, dict) or not etat.pop(TRANSFERT_D_ABORD_DEMANDE, None):
            return False
        etat[GRAND_GROUPE_SANS_REPONSE] = True
        return True
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[.mark] Large-group transfer failure not read: {type(erreur).__name__}")
        return False


# DS-4 (P7, comme R-3) : le renvoi qui n'a pas abouti pour une demande NON RÉGLÉE déjà notée dans la fiche (commande introuvable, commande prête, base en panne) : le restaurant est alerté
# à la fin de l'appel ; ni demande à rappeler en plus (une seule alerte pour la même chose), ni promesse de rappel faite à l'appelant.
CONSIGNE_ECHEC_TRANSFERT_DEMANDE_NOTEE = (
    "Le transfert n'a pas abouti : personne n'est disponible au restaurant. Dis-le à l'appelant ; sa demande est notée et le restaurant en sera prévenu ; ne promets rien de plus (ni heure, ni suite précise)."
)
CONSIGNE_ECHEC_TRANSFERT_DEMANDE_NOTEE_DEJA_DIT = (
    "Le transfert n'a pas abouti : personne n'est disponible au restaurant, et l'appelant en a déjà été informé. Ne le redis pas ; sa demande est notée et le restaurant en sera prévenu ; ne promets rien de plus (ni heure, ni suite précise)."
)


def l_echec_laisse_une_demande_non_reglee(fiche: Any) -> bool:
    """DS-4 (reprise, P7 ; même mécanisme que V-7) : le renvoi qui vient d'échouer est-il celui de la demande non réglée déjà notée dans la fiche (commande introuvable, prête, base en panne) ?
    Oui SEULEMENT si la note porte sa marque (``transfert_propose`` : la porte a donné « transfert possible » pour elle) ET qu'elle est encore à alerter (aucun transfert décroché après elle, DS-5) :
    le renvoi raté n'écrit alors pas de demande à rappeler en plus (l'alerte de la fin de l'appel est le repli). La marque est CONSOMMÉE par tout renvoi raté ; tout autre renvoi raté garde son
    rappel et sa consigne. ⛔ Ne lève jamais."""
    try:
        from api.services.commande.contrat import CLE_DEMANDE_NON_REGLEE, CLE_TRANSFERT_PROPOSE
        from api.services.restauration.caisse.demande_non_reglee import la_demande_a_alerter  # la même règle « à alerter » que la fin de l'appel, jamais une seconde écrite ici

        demande = fiche.get(CLE_DEMANDE_NON_REGLEE) if isinstance(fiche, dict) else None
        if not isinstance(demande, dict) or not demande.pop(CLE_TRANSFERT_PROPOSE, None):
            return False
        return la_demande_a_alerter(fiche) is not None
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[.mark] Unsettled request not read at a transfer failure: {type(erreur).__name__}")
        return False


def laisser_le_transfert_a_un_autre_sujet(ctx: Any) -> None:
    """DS-4 (reprise) : un autre sujet (la réservation) lit le fait « transfert possible » : le renvoi qui suit peut être le sien ; la marque de la demande non réglée tombe (le renvoi raté garde alors
    son rappel : une demande à rappeler de trop vaut mieux qu'une demande perdue). ⛔ Ne lève jamais."""
    try:
        from api.services.commande.contrat import CLE_DEMANDE_NON_REGLEE, CLE_TRANSFERT_PROPOSE

        demande = ctx.fiche.get(CLE_DEMANDE_NON_REGLEE) if isinstance(ctx.fiche, dict) else None
        if isinstance(demande, dict):
            demande.pop(CLE_TRANSFERT_PROPOSE, None)
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[.mark] Transfer mark of the unsettled request not released: {type(erreur).__name__}")


def sujet_du_renvoi_rate(fiche: Any) -> tuple[bool, bool]:
    """``(grand_groupe, demande_notee)`` pour le renvoi qui vient d'échouer : chaque marque est consommée par tout renvoi raté ; la reprise du grand groupe (V-7) passe avant la demande notée (DS-4)."""
    demande_notee = l_echec_laisse_une_demande_non_reglee(fiche)
    grand_groupe = l_echec_est_celui_d_un_grand_groupe(fiche)
    return grand_groupe, demande_notee and not grand_groupe
