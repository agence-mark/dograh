"""[.mark] Clôture, lot propreté P6b (R-EV6) : Sentry ne reçoit jamais le message d'une erreur, ni les variables locales, ni le texte des journaux.

``app.py`` initialisait Sentry avec ``send_default_pii=True`` : le message de chaque erreur (``logging.exception``, exception non attrapée) et
les variables locales de chaque cadre partaient chez le tiers, avec ce qu'un client avait dicté. ``avant_envoi_sentry`` garde le TYPE et les
CADRES, retire le reste ; l'événement est relevé ici dans un transport local, jamais envoyé.
"""

from __future__ import annotations

import json
import logging
import sys
from pathlib import Path

import pytest
import sentry_sdk
from sentry_sdk.transport import Transport

from api.utils import masque_des_journaux

# écrit en morceaux : Sentry joint aussi le code source des cadres, dont celui de ce fichier
INTERDITS = ("Lil" + "as", "06 " + "12")
PRIVE = "12 rue des " + INTERDITS[0] + ", " + INTERDITS[1] + " 34 56 78"


class _Local(Transport):
    def __init__(self, options=None):
        super().__init__(options)
        self.evenements: list[dict] = []

    def capture_envelope(self, envelope):
        for item in envelope.items:
            if item.type == "event":
                self.evenements.append(item.payload.json)


def _avant_envoi():
    return getattr(masque_des_journaux, "avant_envoi_sentry", None)


@pytest.fixture(params=[False, True], ids=["sans_variables", "avec_variables"])
def transport(request):
    local = _Local()
    sentry_sdk.init(
        dsn="http://cle@127.0.0.1:1/1",
        transport=local,
        send_default_pii=True,
        include_local_variables=request.param,  # même avec les variables, le filtre les retire
        before_send=_avant_envoi(),
    )
    yield local
    sentry_sdk.init()


def _echoue():
    adresse = PRIVE  # noqa: F841 - la variable locale que Sentry joindrait au cadre
    raise ValueError(PRIVE)


def _texte(transport: _Local) -> str:
    sentry_sdk.flush()
    assert transport.evenements, "aucun événement relevé"
    return json.dumps(transport.evenements, ensure_ascii=False)


def test_une_exception_journalisee_par_logging_exception_part_sans_message(transport):
    journal = logging.getLogger("test_sentry")
    journal.info(f"le client dicte {PRIVE}")  # un fil d'Ariane de journal
    try:
        _echoue()
    except ValueError:
        journal.exception(f"échec avec {PRIVE}")
    texte = _texte(transport)
    assert not any(mot in texte for mot in INTERDITS), texte
    assert "ValueError" in texte and "_echoue" in texte, texte  # le type et les cadres restent


def test_une_exception_non_attrapee_part_sans_message(transport):
    try:
        _echoue()
    except ValueError:
        sys.excepthook(*sys.exc_info())
    texte = _texte(transport)
    assert not any(mot in texte for mot in INTERDITS), texte
    assert "ValueError" in texte and "_echoue" in texte, texte


def test_app_branche_le_filtre_et_coupe_les_variables_locales():
    source = (Path(__file__).resolve().parents[2] / "app.py").read_text(encoding="utf-8")
    assert "include_local_variables=False" in source and "before_send=avant_envoi_sentry" in source
