"""[.mark] Chantier « une seule voix » (plan Labo-agent-vocal/plans/une-seule-voix/) : mêmes fixtures et même garde réseau que la Partie 1.

Aucun test de ce dossier ne joint un fournisseur de modèle : la garde autouse de ``partie_1/conftest.py`` est reprise ici.
"""

import socket

import pytest

from api.tests.mark.banc_a.commun import base_essai, base_prete, faire_monde  # noqa: F401
from api.tests.mark.partie_1.conftest import AppelAUnFournisseurDeModele, est_un_fournisseur_de_modele
from api.tests.mark.partie_1.porte_essai import essai_de  # noqa: F401


@pytest.fixture(autouse=True)
def aucun_appel_a_un_fournisseur_de_modele(monkeypatch):
    vrai = socket.getaddrinfo

    def garde(hote, *a, **k):
        if est_un_fournisseur_de_modele(hote):
            raise AppelAUnFournisseurDeModele(f"un test joint un fournisseur de modèle : {hote}")
        return vrai(hote, *a, **k)

    monkeypatch.setattr(socket, "getaddrinfo", garde)
