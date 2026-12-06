"""[.mark] Le transfert vers un humain : l'issue de chaque tentative, le répondeur, la phrase du salarié.

Chantier agents-specialises, lot 5 (= lot 3 bis du plan fiche-etablissement, décision T d'Evan) :
« une fonctionnalité essentielle de notre produit, utile à plein de secteurs ».

Trois choses, aucune ne connaît un métier :

1. **L'issue** de chaque transfert, vers une personne OU vers le numéro de l'établissement, est
   écrite dans la fiche de l'appel sous la clé unique ``transferts_humains`` : une liste
   d'entrées ``{le, cible, issue}``, ``issue`` parmi ``decroche``, ``repondeur``, ``sans_reponse``,
   ``occupe``, ``echec``. Le lot 6 la lit (un seul renvoi vers un humain par appel). ``cible``
   ne porte jamais un numéro en clair : la clé de la personne, ou « numero:***1234 ».
2. **Le répondeur** : Twilio dit qui a décroché (``AnsweredBy``). Une machine ou un fax = le
   transfert a échoué (« répondeur »), l'appelant n'a jamais quitté l'agent. ``human`` et
   ``unknown`` comptent comme un humain : jamais d'appelant renvoyé à tort vers l'agent.
   Vaut pour TOUS les transferts une fois allumée, par la variable d'environnement
   ``DETECTION_REPONDEUR_TRANSFERT`` (« 1 », « true », « oui » ou « on »). **Éteinte par défaut**
   (revue du 16/10) tant que le banc téléphonique n'a pas mesuré le délai ajouté et la réception
   réelle d'``AnsweredBy`` : éteinte, le transfert est exactement celui d'avant.
3. **La phrase du salarié** : ce que celui qui décroche entend avant d'être mis en relation,
   en français et réglable (variable de phrase ``phrase_salarie_transfert``).

Rien ici ne lève : une fiche illisible ou un numéro absent laissent l'appel continuer.
"""

from __future__ import annotations

import os
import re
from datetime import UTC, datetime
from xml.sax.saxutils import escape

from loguru import logger

from api.utils.masque_des_journaux import masquer_numero

CLE = "transferts_humains"
ISSUES = ("decroche", "repondeur", "sans_reponse", "occupe", "echec")

VARIABLE_PHRASE_SALARIE = "phrase_salarie_transfert"
PHRASE_SALARIE_DEFAUT = "Appel transmis par votre assistant vocal, je vous mets en relation."

# Les valeurs d'``AnsweredBy`` de Twilio qui disent « une machine » (le reste : un humain).
REPONDEURS = ("machine_start", "machine_end_beep", "machine_end_silence", "machine_end_other", "fax")

# Le temps que Twilio se donne pour trancher, en secondes (3 à 59) : passé ce délai, « unknown »,
# donc un humain. Il borne l'attente ajoutée au décroché ; à mesurer au banc réel.
DELAI_DETECTION_S = 8

_ALLUME = {"1", "true", "oui", "on", "yes"}

# L'étape unique que se disputent notre adresse TwiML et la fin de l'attente de l'agent : la
# première qui la prend décide (pont ou abandon), l'autre s'efface.
ETAPE_ISSUE = "issue_du_transfert"

# Ce que l'attente de l'agent ajoute au délai de sonnerie quand la détection est allumée : le temps
# de trancher, plus une marge pour l'aller-retour vers notre adresse.
MARGE_ATTENTE_S = 4


def detection_allumee() -> bool:
    """Éteinte par défaut ; allumée par la variable d'environnement."""
    return os.getenv("DETECTION_REPONDEUR_TRANSFERT", "").strip().lower() in _ALLUME


def delai_d_attente(sonnerie_s: float, detection: bool) -> float:
    """Combien l'agent attend l'issue : la sonnerie, plus le temps de trancher quand la
    détection est allumée (sinon un décroché tardif arriverait après l'abandon)."""
    return float(sonnerie_s) + (DELAI_DETECTION_S + MARGE_ATTENTE_S if detection else 0)


def est_un_repondeur(repondu_par) -> bool:
    return isinstance(repondu_par, str) and repondu_par.strip().lower() in REPONDEURS


def masquer(numero) -> str:
    """« numero:***1234 » : jamais un numéro en clair dans la fiche."""
    chiffres = re.sub(r"\D", "", str(numero or ""))
    return "numero:" + (masquer_numero(chiffres, 4) if len(chiffres) >= 4 else "***")


def issue_du_resultat(resultat: dict | None) -> str:
    """L'issue d'un résultat de transfert (celui que le moteur traite pour tout fournisseur)."""
    resultat = resultat or {}
    if resultat.get("action") == "destination_answered" or resultat.get("status") in ("success", "transfer_success"):
        return "decroche"
    raison = str(resultat.get("reason") or "").strip().lower()
    return {
        "voicemail": "repondeur",
        "no_answer": "sans_reponse",
        "timeout": "sans_reponse",
        "busy": "occupe",
    }.get(raison, "echec")


def noter(fiche, cible: str, issue: str) -> None:
    """Écrit l'issue dans la fiche de l'appel. Ne lève jamais."""
    try:
        if not isinstance(fiche, dict):
            return
        fiche.setdefault(CLE, []).append(
            {"le": datetime.now(UTC).isoformat(), "cible": cible, "issue": issue if issue in ISSUES else "echec"}
        )
    except Exception as erreur:  # noqa: BLE001 -- une trace n'est jamais une raison de couper l'appel
        logger.warning(f"[.mark] Transfer outcome not written to the call's record: {type(erreur).__name__}")


def un_renvoi_a_echoue(fiche: dict | None) -> bool:
    """[.mark] Lot 6 (A7) : un transfert vers un humain a-t-il déjà échoué dans cet appel ?
    Vrai dès qu'une entrée de ``transferts_humains`` a une issue autre que ``decroche``
    (répondeur, sans réponse, occupé, échec). ⛔ Ne lève jamais."""
    try:
        entrees = (fiche or {}).get(CLE) or []
        return any(
            isinstance(e, dict) and e.get("issue") != "decroche" for e in entrees
        )
    except Exception:  # noqa: BLE001
        return False


def phrase_du_salarie(contexte: dict | None) -> str:
    """La phrase du catalogue quand l'organisation en a écrit une, sinon le texte par défaut."""
    brut = (contexte or {}).get(VARIABLE_PHRASE_SALARIE)
    texte = brut if isinstance(brut, str) and brut.strip() else PHRASE_SALARIE_DEFAUT
    return " ".join(texte.split())[:300]


def twiml_conference(nom_conference: str, phrase: str | None = None) -> str:
    """Ce que le salarié entend, puis la mise en conférence. Le texte est protégé (XML)."""
    dit = " ".join((phrase or PHRASE_SALARIE_DEFAUT).split())[:300]
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<Response>\n"
        f'    <Say language="fr-FR">{escape(dit)}</Say>\n'
        "    <Dial>\n"
        f'        <Conference endConferenceOnExit="true">{escape(nom_conference)}</Conference>\n'
        "    </Dial>\n"
        "</Response>"
    )


TWIML_RACCROCHER = '<?xml version="1.0" encoding="UTF-8"?>\n<Response><Hangup/></Response>'
