"""Prépare dans le fork les données du banc, par les routes de l'API.

Tout passe par les mêmes routes que l'écran : inscription, configuration
téléphonique Asterisk, agent, numéros. Rien n'est écrit en base à la main, pour
que le banc prouve aussi ce trajet-là.

Rejouable : ce qui existe déjà est repris, pas recréé.

Lancé dans un conteneur du banc (aucune dépendance) :

    ./banc.sh preparer-fork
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
UTILISATEUR_ARI = os.environ["BANC_ARI_UTILISATEUR"]
MOT_DE_PASSE_ARI = os.environ["BANC_ARI_MOT_DE_PASSE"]
FICHIER_ETAT = Path(os.environ.get("BANC_FICHIER_FORK", "/resultats/fork.json"))
# Les faux fournisseurs du banc (banc/telephonie/faux/). La clé est une valeur
# tirée au hasard dans .env : le schéma du fork en exige une, les faux
# fournisseurs n'en lisent aucune.
ADRESSE_FAUX = os.environ.get("BANC_FAUX_ADRESSE", "faux:8080")
CLE_FACTICE = os.environ.get("BANC_CLE_FACTICE", "")
# Le mode « vrais fournisseurs » (./banc.sh mode vrai). Les trois clés arrivent
# par l'environnement du conteneur, le temps de cette commande. Elles ne sont
# jamais affichées : tout texte passe par masquer() avant de sortir.
MODE = os.environ.get("BANC_MODE", "faux")
CLE_TRANSCRIPTION = os.environ.get("BANC_VRAI_SONIOX_STT_CLE", "")
CLE_VOIX = os.environ.get("BANC_VRAI_SONIOX_TTS_CLE", "")
CLE_MODELE = os.environ.get("BANC_VRAI_SCALEWAY_CLE", "")
# Les réglages que .mark utilise (guide de l'équipe, parties 7 à 10 ; bancs des
# 18 et 19/11/2026) : adresses européennes, fin de tour décidée par Soniox,
# Gemma 4 chez Scaleway sans réflexion, voix française par défaut du produit.
TRANSCRIPTION_VRAIE = {
    "provider": "soniox",
    "model": "stt-rt-v5",
    "language": "fr",
    "base_url": "wss://stt-rt.eu.soniox.com/transcribe-websocket",
    "endpoint_detection": True,
    "max_endpoint_delay_ms": 1500,
    "endpoint_sensitivity": 0.3,
    "endpoint_latency_adjustment_level": 2,
}
MODELE_VRAI = {
    "provider": "openai",
    "model": "gemma-4-26b-a4b-it",
    "base_url": "https://api.scaleway.ai/v1",
    "temperature": 0.5,
    "reasoning_effort": "none",
    # Une réponse qui s'emballe déborderait sur la phrase suivante de l'appelant,
    # que SIPp joue à heure fixe sans écouter l'agent.
    "max_tokens": 120,
}
VOIX_VRAIE = {
    "provider": "soniox",
    "model": "tts-rt-v2",
    "voice": "Mathieu",
    "language": "fr",
    "base_url": "wss://tts-rt.eu.soniox.com/tts-websocket",
    "text_aggregation_mode": "sentence",
}

NOM_CONFIGURATION = "banc-asterisk"
NOM_AGENT = "agent-du-banc"
NOM_AGENT_TRANSFERT = "agent-du-banc-transfert"
EXTENSION_AVEC_AGENT = "8000"
EXTENSION_SANS_AGENT = "8001"
EXTENSION_TRANSFERT = "8002"
NOM_AGENT_OUTIL = "agent-du-banc-outil"
NOM_OUTIL_D_ESSAI = "outil essai"
EXTENSION_OUTIL = "8003"
# Deux outils de transfert : vers un poste qui décroche (1000) et vers un poste
# qui sonne sans décrocher (1001, banc/telephonie/sipp/scenarios/recepteur.xml).
# Le faux modèle les appelle quand l'appelant dit « outil repond » ou « outil sonne ».
TRANSFERTS = {
    "transfert repond": {"destination": "1000", "timeout": 30},
    "transfert sonne": {"destination": "1001", "timeout": 5},
}

# Le plus petit agent valide : un début, une fin, un lien. Même forme que la
# définition de api/tests/conftest.py.
DEFINITION_AGENT = {
    "nodes": [
        {
            "id": "1",
            "type": "startCall",
            "position": {"x": 0, "y": 0},
            "data": {
                "name": "Start",
                "prompt": "Greet the caller, then wait.",
                "is_start": True,
                "allow_interrupt": True,
                "add_global_prompt": False,
            },
        },
        {
            "id": "2",
            "type": "endCall",
            "position": {"x": 0, "y": 200},
            "data": {
                "name": "End",
                "prompt": "Say goodbye.",
                "is_end": True,
                "allow_interrupt": False,
                "add_global_prompt": False,
            },
        },
    ],
    "edges": [
        {
            "id": "1-2",
            "source": "1",
            "target": "2",
            "data": {"label": "End", "condition": "End the call"},
        }
    ],
}


# Trois agents en français, pour les appels aux vrais fournisseurs. Un vrai
# modèle ne suit pas un prompt comme le faux : l'agent n'a qu'un nœud de début
# (aucun lien que le modèle pourrait prendre pour raccrocher), son accueil est
# un texte fixe (de durée connue), et sa sortie d'impasse est éteinte (elle
# compte les répliques que l'agent redit, ce qu'un agent tenu à six mots fait).
ACCUEIL_FRANCAIS = "Restaurant du banc, bonjour."
PROMPT_COURT = (
    "Tu es l'accueil téléphonique d'un restaurant. Tu réponds en français, par "
    "une seule phrase de six mots au plus, jamais deux fois la même. Tu ne poses "
    "aucune question. Tu ne mets jamais fin à l'appel."
)
PROMPT_OUTIL = (
    PROMPT_COURT
    + " Dès que l'appelant parle d'horaires, d'ouverture ou de fermeture, appelle "
    "l'outil horaires_du_jour avant de répondre, à chaque fois, même si tu "
    "connais déjà la réponse."
)
PROMPT_LONG = (
    "Tu es l'accueil téléphonique d'un restaurant. Tu réponds en français, "
    "toujours par trois phrases complètes d'une douzaine de mots chacune. Tu ne "
    "poses aucune question. Tu ne mets jamais fin à l'appel."
)
NOM_OUTIL_HORAIRES = "horaires du jour"
AGENTS_FRANCAIS = {
    # clé de l'état : (nom de l'agent, extension, prompt, avec l'outil des horaires)
    "agent_fr_court": ("agent-du-banc-fr-court", "8010", PROMPT_COURT, False),
    "agent_fr_outil": ("agent-du-banc-fr-outil", "8013", PROMPT_OUTIL, True),
    "agent_fr_long": ("agent-du-banc-fr-long", "8015", PROMPT_LONG, False),
}


def masquer(texte: str) -> str:
    """Le texte sans aucune des trois clés. Tout ce que ce script affiche passe
    par ici : une clé ne doit jamais atteindre un terminal ni un journal."""
    for cle in (CLE_TRANSCRIPTION, CLE_VOIX, CLE_MODELE):
        if cle:
            texte = texte.replace(cle, "***")
    return texte


class RefusApi(Exception):
    def __init__(self, code: int, corps: str) -> None:
        super().__init__(f"{code} : {masquer(corps)[:400]}")
        self.code = code
        self.corps = corps

    def motifs(self) -> list[str]:
        """Ce que le fork reproche, sans aucune valeur envoyée : pour chaque
        reproche, le service (« model ») et le message, ou à défaut le seul
        emplacement du champ. Un texte de validation peut citer la valeur
        refusée : il n'est jamais recopié."""
        try:
            detail = json.loads(self.corps).get("detail")
        except (ValueError, AttributeError):
            return []
        reproches = detail if isinstance(detail, list) else []
        motifs = []
        for reproche in reproches:
            if not isinstance(reproche, dict):
                continue
            if "model" in reproche and "message" in reproche:
                motifs.append(masquer(f"{reproche['model']} : {reproche['message']}"))
            elif "loc" in reproche:
                motifs.append("champ refusé : " + ".".join(map(str, reproche["loc"])))
        return motifs


def appeler(
    methode: str, chemin: str, corps: dict | None = None, jeton: str = ""
) -> dict | list:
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
    return json.loads(texte) if texte else {}


def ouvrir_session() -> str:
    identifiants = {"email": COURRIEL, "password": MOT_DE_PASSE}
    try:
        reponse = appeler("POST", "/auth/signup", {**identifiants, "name": "Banc"})
        print("Compte du banc créé (premier compte de l'installation).")
    except RefusApi as refus:
        if refus.code not in (403, 409):
            raise
        reponse = appeler("POST", "/auth/login", identifiants)
        print("Compte du banc déjà présent : connexion.")
    assert isinstance(reponse, dict)
    return reponse["token"]


def configuration_asterisk(jeton: str) -> dict:
    liste = appeler("GET", "/organizations/telephony-configs", jeton=jeton)
    assert isinstance(liste, dict)
    for existante in liste.get("configurations", []):
        if existante["name"] == NOM_CONFIGURATION:
            detail = appeler(
                "GET",
                f"/organizations/telephony-configs/{existante['id']}",
                jeton=jeton,
            )
            assert isinstance(detail, dict)
            return detail
    detail = appeler(
        "POST",
        "/organizations/telephony-configs",
        {
            "name": NOM_CONFIGURATION,
            "is_default_outbound": True,
            "config": {
                "provider": "ari",
                "ari_endpoint": "http://asterisk:8088",
                "app_name": UTILISATEUR_ARI,
                "app_password": MOT_DE_PASSE_ARI,
                "ws_client_name": "dograh",
                "dial_string_template": "PJSIP/{number}@sipp",
            },
        },
        jeton,
    )
    assert isinstance(detail, dict)
    print(f"Configuration Asterisk créée (id {detail['id']}).")
    return detail


def fournisseurs(jeton: str) -> None:
    """Règle la transcription, le modèle et la voix de l'organisation du banc sur
    les faux fournisseurs, par la route de l'écran « Modèles ».

    Trois fournisseurs dont le fork laisse régler l'adresse : Soniox pour la
    transcription, l'API compatible OpenAI pour le modèle, ElevenLabs pour la
    voix. Le fork vérifie les clés à l'enregistrement : celle du modèle sur
    l'adresse réglée, celle de Soniox sur une adresse fixe que le réseau du banc
    mène au faux fournisseur (compose.yaml), celle d'ElevenLabs n'est pas vérifiée.
    """
    if not CLE_FACTICE:
        print("BANC_CLE_FACTICE absente : lancer ./banc.sh preparer.", file=sys.stderr)
        raise SystemExit(1)
    appeler(
        "PUT",
        "/user/configurations/user",
        {
            "stt": {
                "provider": "soniox",
                "api_key": CLE_FACTICE,
                "model": "stt-rt-v5",
                "language": "fr",
                "base_url": f"ws://{ADRESSE_FAUX}/transcribe-websocket",
            },
            "llm": {
                "provider": "openai",
                "api_key": CLE_FACTICE,
                "model": "faux-modele",
                "base_url": f"http://{ADRESSE_FAUX}/v1",
            },
            "tts": {
                "provider": "elevenlabs",
                "api_key": CLE_FACTICE,
                "model": "eleven_flash_v2_5",
                "voice": "voix-du-banc",
                "base_url": f"http://{ADRESSE_FAUX}",
            },
        },
        jeton,
    )
    print(f"Fournisseurs de l'organisation réglés sur {ADRESSE_FAUX}.")


def fournisseurs_vrais(jeton: str) -> None:
    """Règle l'organisation du banc sur les vrais fournisseurs, par la même
    route de l'écran. Le fork vérifie chaque clé à l'enregistrement, sur l'adresse
    européenne. Un refus arrête tout, sans autre essai : la consigne est de ne
    pas réessayer ailleurs (une clé d'un projet hors d'Europe y serait refusée)."""
    manquantes = [
        nom
        for nom, cle in (
            ("BANC_VRAI_SONIOX_STT_CLE", CLE_TRANSCRIPTION),
            ("BANC_VRAI_SONIOX_TTS_CLE", CLE_VOIX),
            ("BANC_VRAI_SCALEWAY_CLE", CLE_MODELE),
        )
        if not cle
    ]
    if manquantes:
        print("Clé absente ou vide : " + ", ".join(manquantes), file=sys.stderr)
        raise SystemExit(1)
    try:
        appeler(
            "PUT",
            "/user/configurations/user",
            {
                "stt": {**TRANSCRIPTION_VRAIE, "api_key": CLE_TRANSCRIPTION},
                "llm": {**MODELE_VRAI, "api_key": CLE_MODELE},
                "tts": {**VOIX_VRAIE, "api_key": CLE_VOIX},
            },
            jeton,
        )
    except RefusApi as refus:
        print(
            f"Vrais fournisseurs REFUSÉS à l'enregistrement (code {refus.code}). "
            "Rien n'est enregistré, aucun autre essai n'est fait.",
            file=sys.stderr,
        )
        for motif in refus.motifs():
            print(f"  - {motif}", file=sys.stderr)
        raise SystemExit(3) from None
    print(
        "Fournisseurs de l'organisation réglés sur les VRAIS : "
        f"transcription {TRANSCRIPTION_VRAIE['model']} ({TRANSCRIPTION_VRAIE['base_url']}), "
        f"modèle {MODELE_VRAI['model']} ({MODELE_VRAI['base_url']}), "
        f"voix {VOIX_VRAIE['voice']} ({VOIX_VRAIE['base_url']})."
    )


def outil_des_horaires(jeton: str) -> str:
    """L'outil des agents en français : une route du faux fournisseur, locale au
    banc, qui rend des horaires et note l'appel au journal."""
    existants = appeler("GET", "/tools/", jeton=jeton)
    liste = existants.get("tools", []) if isinstance(existants, dict) else existants
    for outil in liste:
        if outil["name"] == NOM_OUTIL_HORAIRES:
            return str(outil["tool_uuid"])
    cree = appeler(
        "POST",
        "/tools/",
        {
            "name": NOM_OUTIL_HORAIRES,
            "description": (
                "Donne les horaires d'ouverture et de fermeture du restaurant. "
                "À appeler à chaque question sur les horaires."
            ),
            "category": "http_api",
            "definition": {
                "schema_version": 1,
                "type": "http_api",
                "config": {"method": "GET", "url": f"http://{ADRESSE_FAUX}/horaires"},
            },
        },
        jeton,
    )
    assert isinstance(cree, dict)
    print(f"Outil « {NOM_OUTIL_HORAIRES} » créé.")
    return str(cree["tool_uuid"])


def agent_francais(jeton: str, etat: dict, cle: str, outil: str) -> int:
    """Un agent en français d'un seul nœud, publié avec sa sortie d'impasse éteinte."""
    if etat.get(cle):
        return int(etat[cle])
    nom, _extension, prompt, avec_outil = AGENTS_FRANCAIS[cle]
    donnees = {
        "name": "Accueil",
        "prompt": prompt,
        "is_start": True,
        "allow_interrupt": True,
        "add_global_prompt": False,
        "greeting_type": "text",
        "greeting": ACCUEIL_FRANCAIS,
    }
    if avec_outil:
        donnees["tool_uuids"] = [outil]
    definition = {
        "nodes": [
            {
                "id": "1",
                "type": "startCall",
                "position": {"x": 0, "y": 0},
                "data": donnees,
            }
        ],
        "edges": [],
    }
    reponse = appeler(
        "POST",
        "/workflow/create/definition",
        {"name": nom, "workflow_definition": definition},
        jeton,
    )
    assert isinstance(reponse, dict)
    identifiant = int(reponse["id"])
    appeler(
        "PUT",
        f"/workflow/{identifiant}",
        {"workflow_configurations": {"moteur_sortie_d_impasse": False}},
        jeton,
    )
    try:
        appeler("POST", f"/workflow/{identifiant}/publish", jeton=jeton)
        publication = "publié"
    except RefusApi as refus:
        # Sans brouillon à publier, le réglage est déjà celui de l'agent.
        publication = f"publication non faite (code {refus.code})"
    print(f"Agent « {nom} » créé (id {identifiant}), {publication}.")
    return identifiant


def agent(jeton: str, etat: dict) -> int:
    if etat.get("agent"):
        return int(etat["agent"])
    reponse = appeler(
        "POST",
        "/workflow/create/definition",
        {"name": NOM_AGENT, "workflow_definition": DEFINITION_AGENT},
        jeton,
    )
    assert isinstance(reponse, dict)
    print(f"Agent créé (id {reponse['id']}).")
    return int(reponse["id"])


def outils_de_transfert(jeton: str) -> list[str]:
    """Les deux outils de transfert du banc, créés par la route de l'écran « Outils »."""
    existants = appeler("GET", "/tools/", jeton=jeton)
    liste = existants.get("tools", []) if isinstance(existants, dict) else existants
    par_nom = {outil["name"]: outil["tool_uuid"] for outil in liste}
    for nom, reglages in TRANSFERTS.items():
        if nom in par_nom:
            continue
        cree = appeler(
            "POST",
            "/tools/",
            {
                "name": nom,
                "description": f"Transfère l'appel au poste {reglages['destination']}.",
                "category": "transfer_call",
                "definition": {
                    "schema_version": 1,
                    "type": "transfer_call",
                    "config": {
                        "destination_source": "static",
                        "destination": reglages["destination"],
                        "messageType": "none",
                        "timeout": reglages["timeout"],
                    },
                },
            },
            jeton,
        )
        assert isinstance(cree, dict)
        par_nom[nom] = cree["tool_uuid"]
        print(f"Outil « {nom} » créé.")
    return [par_nom[nom] for nom in TRANSFERTS]


def outil_d_essai(jeton: str) -> str:
    """Un outil HTTP qui interroge le faux fournisseur du banc. Le faux modèle
    l'appelle quand l'appelant dit « outil essai » : c'est le tour à appel
    d'outil de la mesure de latence (deux passes du modèle)."""
    existants = appeler("GET", "/tools/", jeton=jeton)
    liste = existants.get("tools", []) if isinstance(existants, dict) else existants
    for outil in liste:
        if outil["name"] == NOM_OUTIL_D_ESSAI:
            return str(outil["tool_uuid"])
    cree = appeler(
        "POST",
        "/tools/",
        {
            "name": NOM_OUTIL_D_ESSAI,
            "description": "Interroge le banc.",
            "category": "http_api",
            "definition": {
                "schema_version": 1,
                "type": "http_api",
                "config": {"method": "GET", "url": f"http://{ADRESSE_FAUX}/sante"},
            },
        },
        jeton,
    )
    assert isinstance(cree, dict)
    print(f"Outil « {NOM_OUTIL_D_ESSAI} » créé.")
    return str(cree["tool_uuid"])


def agent_avec_outil(jeton: str, etat: dict, outil: str) -> int:
    if etat.get("agent_outil"):
        return int(etat["agent_outil"])
    definition = json.loads(json.dumps(DEFINITION_AGENT))
    definition["nodes"][0]["data"]["tool_uuids"] = [outil]
    reponse = appeler(
        "POST",
        "/workflow/create/definition",
        {"name": NOM_AGENT_OUTIL, "workflow_definition": definition},
        jeton,
    )
    assert isinstance(reponse, dict)
    print(f"Agent avec outil créé (id {reponse['id']}).")
    return int(reponse["id"])


def agent_avec_transferts(jeton: str, etat: dict, outils: list[str]) -> int:
    if etat.get("agent_transfert"):
        return int(etat["agent_transfert"])
    definition = json.loads(json.dumps(DEFINITION_AGENT))
    definition["nodes"][0]["data"]["tool_uuids"] = outils
    reponse = appeler(
        "POST",
        "/workflow/create/definition",
        {"name": NOM_AGENT_TRANSFERT, "workflow_definition": definition},
        jeton,
    )
    assert isinstance(reponse, dict)
    print(f"Agent avec transferts créé (id {reponse['id']}).")
    return int(reponse["id"])


def numero(
    jeton: str, configuration: int, extension: str, agent_rattache: int | None
) -> None:
    liste = appeler(
        "GET",
        f"/organizations/telephony-configs/{configuration}/phone-numbers",
        jeton=jeton,
    )
    assert isinstance(liste, dict)
    if any(n["address"] == extension for n in liste.get("phone_numbers", [])):
        return
    appeler(
        "POST",
        f"/organizations/telephony-configs/{configuration}/phone-numbers",
        {
            "address": extension,
            "label": f"banc {extension}",
            "inbound_workflow_id": agent_rattache,
        },
        jeton,
    )
    print(f"Extension {extension} créée, agent : {agent_rattache}.")


def principal() -> int:
    etat = json.loads(FICHIER_ETAT.read_text()) if FICHIER_ETAT.exists() else {}
    jeton = ouvrir_session()
    configuration = configuration_asterisk(jeton)
    if MODE == "vrai":
        fournisseurs_vrais(jeton)
    else:
        fournisseurs(jeton)
    identifiant_agent = agent(jeton, etat)
    numero(jeton, configuration["id"], EXTENSION_AVEC_AGENT, identifiant_agent)
    numero(jeton, configuration["id"], EXTENSION_SANS_AGENT, None)
    agent_transfert = agent_avec_transferts(jeton, etat, outils_de_transfert(jeton))
    numero(jeton, configuration["id"], EXTENSION_TRANSFERT, agent_transfert)
    agent_outil = agent_avec_outil(jeton, etat, outil_d_essai(jeton))
    numero(jeton, configuration["id"], EXTENSION_OUTIL, agent_outil)
    # Les agents en français existent dans les deux modes : seul le réglage des
    # fournisseurs de l'organisation décide si un appel vers eux coûte.
    horaires = outil_des_horaires(jeton)
    agents_francais = {}
    for cle, (_nom, extension, _prompt, _avec_outil) in AGENTS_FRANCAIS.items():
        agents_francais[cle] = agent_francais(jeton, etat, cle, horaires)
        numero(jeton, configuration["id"], extension, agents_francais[cle])

    etat = {
        **agents_francais,
        "mode": MODE,
        "configuration": configuration["id"],
        "agent": identifiant_agent,
        "agent_transfert": agent_transfert,
        "extension_transfert": EXTENSION_TRANSFERT,
        "agent_outil": agent_outil,
        "extension_outil": EXTENSION_OUTIL,
        "extension_avec_agent": EXTENSION_AVEC_AGENT,
        "extension_sans_agent": EXTENSION_SANS_AGENT,
        "application_stasis": configuration.get("credentials", {}).get(
            "stasis_app_name", ""
        ),
    }
    FICHIER_ETAT.parent.mkdir(parents=True, exist_ok=True)
    FICHIER_ETAT.write_text(json.dumps(etat, indent=2) + "\n")
    print(json.dumps(etat, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(principal())
