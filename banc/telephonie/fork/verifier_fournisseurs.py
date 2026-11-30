"""Preuves sans dépense, avant le premier appel aux vrais fournisseurs.

Lancé dans le conteneur de l'API par « ./banc.sh mode vrai », parce que c'est
lui qui sortira pendant un appel :

1. les quatre noms permis se joignent, avec un certificat valide pour le magasin
   d'autorités du système (celui que prend la connexion WebSocket du fork) ;
2. un nom hors liste ne se résout pas, et la passerelle le refuse quand on le
   lui présente de force ;
3. le modèle, le modèle de transcription, le modèle de voix et la voix figurent
   dans les listes des fournisseurs. L'enregistrement par l'écran ne vérifie que
   les clés : un identifiant faux ne se verrait qu'au premier appel payant. La
   liste des voix se lit avec la clé de transcription : le projet européen de
   Soniox sert sa voix par tts-rt.eu.soniox.com, et sa clé de voix n'est pas
   admise sur api.eu.soniox.com ;
4. la clé de voix est acceptée par la connexion de voix elle-même, présentée
   comme le fork la présente (en-tête de connexion et message de configuration
   du flux), en trois marches du moins coûteux au plus coûteux : l'ouverture ;
   un flux fermé sans texte, où rien n'est synthétisé ; un seul mot, seulement
   si les deux premières marches ne tranchent pas.

Ces lectures ne coûtent rien, sauf le mot de la troisième marche quand elle a
lieu, et le script le dit. Aucune clé ni aucun corps de réponse n'est affiché :
seulement des noms, des codes et des oui ou non.

Code de sortie : 0 si tout est prouvé, 3 si une clé est refusée par une adresse
européenne (la consigne est alors de s'arrêter sans essayer ailleurs), 1 sinon.
"""

from __future__ import annotations

import asyncio
import json
import os
import socket
import ssl
import sys
import urllib.error
import urllib.request

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

NOMS_PERMIS = (
    "api.eu.soniox.com",
    "stt-rt.eu.soniox.com",
    "tts-rt.eu.soniox.com",
    "api.scaleway.ai",
)
NOM_HORS_LISTE = "example.com"
MODELE = "gemma-4-26b-a4b-it"
MODELE_DE_TRANSCRIPTION = "stt-rt-v5"
MODELE_DE_VOIX = "tts-rt-v2"
VOIX = "Mathieu"
CLE_REFUSEE = (401, 403)
ADRESSE_DE_LA_VOIX = "wss://tts-rt.eu.soniox.com/tts-websocket"
MOT_D_ESSAI = "Bonjour"
ATTENTE_D_UNE_REPONSE_S = 15


def code_de_refus(code: object) -> bool:
    """Soniox peut rendre son code d'erreur en nombre ou en texte."""
    return str(code) in {str(refus) for refus in CLE_REFUSEE}


async def un_flux_de_voix(cle: str, flux: str, texte: str) -> tuple[str, str]:
    """Ouvre la connexion de voix, configure un flux, le ferme après « texte ».

    Rend un verdict (« refusee », « acceptee », « indecis ») et un détail fait
    seulement de codes et de genres, jamais d'un message du fournisseur.
    """
    try:
        async with connect(
            ADRESSE_DE_LA_VOIX,
            additional_headers={"Authorization": f"Bearer {cle}"},
            open_timeout=10,
            close_timeout=5,
        ) as connexion:
            await connexion.send(
                json.dumps(
                    {
                        "api_key": cle,
                        "stream_id": flux,
                        "model": MODELE_DE_VOIX,
                        "voice": VOIX,
                        "language": "fr",
                        "audio_format": "pcm_s16le",
                        "sample_rate": 8000,
                    }
                )
            )
            await connexion.send(json.dumps({"text": texte, "text_end": True, "stream_id": flux}))
            du_son = False
            while True:
                message = json.loads(
                    await asyncio.wait_for(connexion.recv(), timeout=ATTENTE_D_UNE_REPONSE_S)
                )
                code = message.get("error_code")
                if code is not None:
                    detail = f"erreur {code}, genre {message.get('error_type', '?')}"
                    return ("refusee" if code_de_refus(code) else "indecis"), detail
                du_son = du_son or bool(message.get("audio"))
                if message.get("terminated"):
                    if texte and not du_son:
                        return "indecis", "flux terminé sans son"
                    return "acceptee", "flux terminé" + (", avec du son" if du_son else "")
    except InvalidStatus as refus:
        code = refus.response.status_code
        return ("refusee" if code_de_refus(code) else "indecis"), f"ouverture refusée, code {code}"
    except ConnectionClosed as fermeture:
        code = fermeture.rcvd.code if fermeture.rcvd else "?"
        return "indecis", f"connexion fermée par Soniox, code {code}"
    except TimeoutError:
        return "indecis", f"aucune réponse en {ATTENTE_D_UNE_REPONSE_S} s"
    except (OSError, ValueError) as echec:
        return "indecis", type(echec).__name__


def verifier_la_cle_de_voix(cle: str) -> str:
    """« refusee », « acceptee » ou « indecis », après au plus un mot synthétisé."""
    verdict, detail = asyncio.run(un_flux_de_voix(cle, "banc-verification-sans-texte", ""))
    print(f"Soniox Europe, voix, flux sans texte (rien de synthétisé) : {verdict}, {detail}")
    if verdict != "indecis":
        return verdict
    verdict, detail = asyncio.run(un_flux_de_voix(cle, "banc-verification-un-mot", MOT_D_ESSAI))
    print(f"Soniox Europe, voix, un mot synthétisé ({MOT_D_ESSAI}) : {verdict}, {detail}")
    return verdict


def poignee_de_main(adresse: str, nom: str) -> str:
    """« ok », ou le genre de l'échec. Le nom est présenté tel quel à l'adresse."""
    try:
        with socket.create_connection((adresse, 443), timeout=10) as brut:
            with ssl.create_default_context().wrap_socket(brut, server_hostname=nom):
                return "ok"
    except (OSError, ssl.SSLError) as echec:
        return type(echec).__name__


def lire_une_liste(adresse: str, cle: str) -> tuple[int, str]:
    """Le code de la réponse et son corps, qui n'est jamais affiché."""
    requete = urllib.request.Request(adresse, headers={"Authorization": f"Bearer {cle}"})
    try:
        with urllib.request.urlopen(requete, timeout=15) as reponse:
            return reponse.status, reponse.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as refus:
        return refus.code, ""
    except (urllib.error.URLError, OSError):
        return 0, ""


def principal() -> int:
    echecs = 0
    cle_refusee = False

    for nom in NOMS_PERMIS:
        etat = poignee_de_main(nom, nom)
        print(f"{nom} : {'joint, certificat valide' if etat == 'ok' else 'NON JOINT, ' + etat}")
        echecs += etat != "ok"

    try:
        socket.gethostbyname(NOM_HORS_LISTE)
        print(f"{NOM_HORS_LISTE} : SE RÉSOUT, le réseau de l'API n'est pas fermé")
        echecs += 1
    except OSError:
        print(f"{NOM_HORS_LISTE} : ne se résout pas depuis l'API")
    force = poignee_de_main(NOMS_PERMIS[0], NOM_HORS_LISTE)
    print(
        f"{NOM_HORS_LISTE} présenté de force à la passerelle : "
        + ("PASSE, la passerelle ne filtre pas" if force == "ok" else f"refusé ({force})")
    )
    echecs += force == "ok"

    listes = (
        (
            "Scaleway, modèles",
            "https://api.scaleway.ai/v1/models",
            os.environ.get("BANC_VRAI_SCALEWAY_CLE", ""),
            (MODELE,),
            False,
        ),
        (
            "Soniox Europe, transcription",
            "https://api.eu.soniox.com/v1/models",
            os.environ.get("BANC_VRAI_SONIOX_STT_CLE", ""),
            (MODELE_DE_TRANSCRIPTION,),
            True,
        ),
        (
            "Soniox Europe, liste des voix (clé de transcription)",
            "https://api.eu.soniox.com/v1/tts-models",
            os.environ.get("BANC_VRAI_SONIOX_STT_CLE", ""),
            (MODELE_DE_VOIX, VOIX),
            True,
        ),
    )
    for titre, adresse, cle, attendus, europeenne in listes:
        if not cle:
            print(f"{titre} : clé absente")
            echecs += 1
            continue
        code, corps = lire_une_liste(adresse, cle)
        if code in CLE_REFUSEE:
            print(f"{titre} : CLÉ REFUSÉE (code {code})")
            cle_refusee = cle_refusee or europeenne
            echecs += 1
            continue
        if code != 200:
            print(f"{titre} : liste non lue (code {code})")
            echecs += 1
            continue
        for attendu in attendus:
            present = f'"{attendu}"' in corps
            print(f"{titre} : {attendu} {'présent' if present else 'ABSENT de la liste'}")
            echecs += not present

    cle_de_voix = os.environ.get("BANC_VRAI_SONIOX_TTS_CLE", "")
    if not cle_de_voix:
        print("Soniox Europe, voix : clé absente")
        echecs += 1
    else:
        verdict = verifier_la_cle_de_voix(cle_de_voix)
        if verdict == "refusee":
            print("Soniox Europe, voix : CLÉ REFUSÉE par tts-rt.eu.soniox.com")
            cle_refusee = True
            echecs += 1
        elif verdict == "indecis":
            print("Soniox Europe, voix : clé NI ACCEPTÉE NI REFUSÉE, à lire")
            echecs += 1
        else:
            print("Soniox Europe, voix : clé acceptée par tts-rt.eu.soniox.com")

    if cle_refusee:
        print(
            "Une clé est refusée par une adresse européenne : arrêt, aucun essai ailleurs.",
            file=sys.stderr,
        )
        return 3
    return 1 if echecs else 0


if __name__ == "__main__":
    sys.exit(principal())
