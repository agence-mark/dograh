"""Sonde un port et dit ce qu'il en revient, en un mot.

    python3 sonder.py <udp|tcp> <hôte> <port>

passe   une réponse est revenue (UDP) ou la connexion s'est ouverte (TCP)
refuse  la cible a répondu que le port est fermé
muet    rien n'est revenu : le paquet a été jeté en route
"""

import socket
import sys

DELAI_S = 1.5


def sonder(protocole: str, hote: str, port: int) -> str:
    genre = socket.SOCK_DGRAM if protocole == "udp" else socket.SOCK_STREAM
    with socket.socket(socket.AF_INET, genre) as prise:
        prise.settimeout(DELAI_S)
        try:
            prise.connect((hote, port))
            if protocole == "udp":
                prise.send(b"essai")
                prise.recv(64)
        except ConnectionRefusedError:
            return "refuse"
        except OSError:
            return "muet"
    return "passe"


if __name__ == "__main__":
    print(sonder(sys.argv[1], sys.argv[2], int(sys.argv[3])))
