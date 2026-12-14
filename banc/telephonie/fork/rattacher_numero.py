"""Rattache un numéro de téléphone à un agent du banc, par les routes de l'écran.

    ./banc.sh numero <numéro> <agent | aucun | retirer>

<numéro> : la forme unique que le plan d'appels du trunk donne au fork, par
exemple +33199000042 (banc/deploiement/asterisk/extensions.trunk.conf).
<agent>  : une clé de resultats/fork.json (agent, agent_fr_court...) ou un
identifiant d'agent. « aucun » garde le numéro sans agent : un appel est refusé
avant le décroché. « retirer » supprime le numéro.

Un vrai numéro ne reste rattaché à un agent que le temps d'un essai : tant
qu'il l'est, tout appel reçu sur la ligne fait travailler les fournisseurs.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

API = os.environ.get("BANC_API_ADRESSE", "http://api:8000") + "/api/v1"
COURRIEL = os.environ["BANC_COMPTE_COURRIEL"]
MOT_DE_PASSE = os.environ["BANC_COMPTE_MOT_DE_PASSE"]
FICHIER_ETAT = Path(os.environ.get("BANC_FICHIER_FORK", "/resultats/fork.json"))


class RefusApi(Exception):
    def __init__(self, code: int, corps: str) -> None:
        super().__init__(f"{code} : {corps[:400]}")
        self.code = code


def appeler(
    methode: str, chemin: str, corps: dict | None = None, jeton: str = ""
) -> dict:
    requete = urllib.request.Request(
        API + chemin,
        method=methode,
        data=json.dumps(corps).encode() if corps is not None else None,
        headers={"Content-Type": "application/json"},
    )
    if jeton:
        requete.add_header("Authorization", f"Bearer {jeton}")
    try:
        with urllib.request.urlopen(requete, timeout=30) as reponse:
            texte = reponse.read().decode()
    except urllib.error.HTTPError as erreur:
        raise RefusApi(erreur.code, erreur.read().decode()) from erreur
    rendu = json.loads(texte) if texte else {}
    return rendu if isinstance(rendu, dict) else {}


def identifiant_de_l_agent(etat: dict, agent: str) -> int:
    """L'identifiant d'un agent donné par sa clé de fork.json ou par son numéro."""
    if agent.isdigit():
        return int(agent)
    if isinstance(etat.get(agent), int):
        return int(etat[agent])
    raise SystemExit(f"Agent inconnu : {agent} (clé de fork.json ou identifiant).")


def principal(numero: str, agent: str) -> int:
    etat = json.loads(FICHIER_ETAT.read_text())
    configuration = etat["configuration"]
    jeton = appeler(
        "POST", "/auth/login", {"email": COURRIEL, "password": MOT_DE_PASSE}
    )["token"]
    chemin = f"/organizations/telephony-configs/{configuration}/phone-numbers"
    existants = appeler("GET", chemin, jeton=jeton).get("phone_numbers", [])
    present = next((n for n in existants if n["address"] == numero), None)

    if agent == "retirer":
        if present is None:
            print(f"Numéro {numero} absent : rien à retirer.")
            return 0
        appeler("DELETE", f"{chemin}/{present['id']}", jeton=jeton)
        print(f"Numéro {numero} retiré.")
        return 0

    rattache = None if agent == "aucun" else identifiant_de_l_agent(etat, agent)
    if present is None:
        appeler(
            "POST",
            chemin,
            {
                "address": numero,
                "label": "trunk",
                "inbound_workflow_id": rattache,
            },
            jeton,
        )
    elif rattache is None:
        appeler(
            "PUT",
            f"{chemin}/{present['id']}",
            {"clear_inbound_workflow": True},
            jeton,
        )
    else:
        appeler(
            "PUT",
            f"{chemin}/{present['id']}",
            {"inbound_workflow_id": rattache},
            jeton,
        )
    print(f"Numéro {numero} : agent {rattache if rattache is not None else 'aucun'}.")
    return 0


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__, file=sys.stderr)
        raise SystemExit(2)
    try:
        raise SystemExit(principal(sys.argv[1], sys.argv[2]))
    except RefusApi as refus:
        print(f"Refus de l'API : {refus}", file=sys.stderr)
        raise SystemExit(1) from refus
