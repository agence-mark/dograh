"""Joue un conteneur derrière la machine : répond sur des ports UDP et TCP.

    python3 echo.py

Chaque datagramme reçu est renvoyé à son expéditeur ; chaque connexion TCP est
acceptée puis fermée. Les ports sont ceux que sonde jouer.sh.
"""

import selectors
import socket

PORTS_UDP: tuple[int, ...] = (5060, 5061, 10000, 10050, 10100, 10101)
PORTS_TCP: tuple[int, ...] = (8000,)


def ecouter() -> None:
    selecteur = selectors.DefaultSelector()
    for port in PORTS_UDP:
        prise = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        prise.bind(("0.0.0.0", port))
        selecteur.register(prise, selectors.EVENT_READ, "udp")
    for port in PORTS_TCP:
        prise = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        prise.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        prise.bind(("0.0.0.0", port))
        prise.listen()
        selecteur.register(prise, selectors.EVENT_READ, "tcp")
    while True:
        for cle, _ in selecteur.select():
            prise = cle.fileobj
            assert isinstance(prise, socket.socket)
            if cle.data == "udp":
                donnees, expediteur = prise.recvfrom(1500)
                prise.sendto(donnees, expediteur)
            else:
                connexion, _ = prise.accept()
                connexion.close()


if __name__ == "__main__":
    ecouter()
