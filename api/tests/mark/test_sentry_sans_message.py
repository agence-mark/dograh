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


# --- Une erreur loguru n'arrive à Sentry que par son texte (déjà masqué par le filtre central) : type, cadres et ligne [.mark] doivent y rester ---

@pytest.fixture
def loguru_branche(monkeypatch):
    """La vraie ``setup_logging`` (filtre central), hors environnement de test ; l'état de loguru et du journal standard est rendu après."""
    import loguru

    from api import logging_config

    racine = logging.getLogger()
    anciens = (list(racine.handlers), racine.level)
    patcher_d_avant = loguru.logger._core.patcher  # ``setup_logging`` pose le filtre de production : il ne doit pas fuir aux tests suivants
    deja = set(loguru.logger._core.handlers)  # dont celui de Sentry, posé une seule fois par processus : il reste
    monkeypatch.setattr(logging_config, "ENVIRONMENT", "local")
    monkeypatch.setattr(logging_config, "_logging_initialized", False)
    logging_config.setup_logging()
    yield loguru.logger
    for numero in set(loguru.logger._core.handlers) - deja:
        loguru.logger.remove(numero)
    racine.handlers[:], racine.level = anciens[0], anciens[1]
    loguru.logger._core.patcher = patcher_d_avant


def test_une_erreur_loguru_arrive_avec_son_type_sa_fonction_et_sa_ligne_mark_sans_donnee(transport, loguru_branche):
    from loguru import logger

    try:
        _echoue()
    except ValueError:
        logger.exception("[.mark] Hook x failed")
    texte = _texte(transport)
    assert not any(mot in texte for mot in INTERDITS), texte
    assert "ValueError" in texte and "_echoue" in texte and "[.mark] Hook x failed" in texte, texte


def test_une_ligne_loguru_sans_marque_mark_arrive_sans_son_texte(transport, loguru_branche):
    from loguru import logger

    adresse = PRIVE
    logger.error(f"amont en echec pour {adresse}")
    texte = _texte(transport)
    assert not any(mot in texte for mot in INTERDITS), texte
    assert "amont en echec" not in texte, texte


# --- Point 5 : ni en-tête d'authentification, ni cookie, ni adresse IP ne partent chez Sentry (casse ignorée) ---

def test_l_evenement_ressort_sans_entete_d_authentification_ni_adresse_ip():
    evenement = {
        "request": {
            "url": "http://x/api",
            "headers": {"X-API-Key": "cle-secrete-1", "Authorization": "Bearer jeton-2", "cOOkie": "session=3", "Accept": "json", "X-Forwarded-For": "1.2.3.4", "X-Access-Token": "jeton-caisse-9"},
            "env": {"REMOTE_ADDR": "1.2.3.4"},
        },
        "user": {"ip_address": "1.2.3.4", "id": "7"},
    }
    sortie = _avant_envoi()(evenement)
    texte = repr(sortie)
    assert not any(mot in texte for mot in ("cle-secrete-1", "jeton-2", "jeton-caisse-9", "session=3", "1.2.3.4")), texte
    assert sortie["request"]["headers"]["Accept"] == "json"


def test_app_ne_demande_pas_les_donnees_personnelles_par_defaut():
    source = (Path(__file__).resolve().parents[2] / "app.py").read_text(encoding="utf-8")
    assert "send_default_pii=False" in source
