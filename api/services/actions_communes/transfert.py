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
        return transfert_de_l_appel(ctx)
    except Exception as erreur:  # ⛔ ne lève jamais : sans réponse sûre, le transfert est dit impossible (jamais promis)
        logger.warning(f"[.mark] Transfer state not read, taken as impossible: {erreur!r}")
        return "impossible"
