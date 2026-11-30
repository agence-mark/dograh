"""[.mark] Tranche 10B-e (audit, défaut 2) : un refus du fournisseur de SMS ne met jamais le téléphone du client au journal.

La forme d'une erreur de Twilio vient de sa documentation officielle (https://www.twilio.com/docs/usage/twilios-response, lue le 30/11/2026) : un corps JSON
``{"status": 400, "message": "No to number is specified", "code": 21201, "more_info": "http://www.twilio.com/docs/errors/21201"}`` ; ``code`` et ``more_info`` sont
facultatifs, ``status`` est le code HTTP, ``message`` décrit le problème : c'est lui qui peut citer le numéro (« The 'To' number +33612345678 is not a valid phone number. »,
le gabarit de la page https://www.twilio.com/docs/api/errors/21211). Le fournisseur ne donne aucun « nom » d'erreur à part ce texte : le journal garde le code et le statut HTTP.

Ex. Client +33 6 12 34 56 78, Twilio refuse : le journal dit « code 21211, HTTP 400 », jamais le numéro.

Sans tiers : le client HTTP, le compte et la clé d'envoi sont remplacés ici.
"""

from __future__ import annotations

import pytest
from loguru import logger

from api.services.apres_appel import sms
from api.services.restauration.envois_et_sms import sms_restauration as sms_resto
from api.services.restauration.envois_et_sms.sms_restauration import Envoi

NUMERO = "+33612345678"
CORPS_TWILIO = {  # forme documentée (status, message, code, more_info) ; le texte du message cite le numéro
    "status": 400,
    "message": f"The 'To' number {NUMERO} is not a valid phone number.",
    "code": 21211,
    "more_info": "https://www.twilio.com/docs/errors/21211",
}


class _Reponse:
    status_code = 400

    def json(self):
        return CORPS_TWILIO


class _Client:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, *a, **k):
        return _Reponse()


@pytest.fixture
def journal(monkeypatch):
    lignes: list[str] = []
    identifiant = logger.add(lambda m: lignes.append(str(m)), level="DEBUG")
    monkeypatch.setattr(sms, "nouveau_client", lambda **k: _Client())
    yield lignes
    logger.remove(identifiant)


def _sans_numero(texte: str) -> bool:
    return "612345678" not in texte and "33 6 12" not in texte


async def test_refus_du_fournisseur_sans_telephone_au_journal(journal, monkeypatch):
    async def identifiants(organisation):
        return ("AC1", "jeton", "+33700000000")

    async def oui(cle):
        return True

    async def oublier(cle):
        return None

    monkeypatch.setattr(sms_resto, "identifiants_d_envoi", identifiants)
    monkeypatch.setattr(sms_resto, "une_seule_fois", oui)
    monkeypatch.setattr(sms_resto, "oublier_une_fois", oublier)
    # la porte unique des SMS de la restauration
    assert await sms_resto.envoyer_un_sms(1, NUMERO, "Bonjour {{prenom}}", {"prenom": "Karim"}, "k") is Envoi.PANNE
    # la porte de bas niveau (le module d'après-appel et la vérification l'appellent aussi)
    with pytest.raises(sms.EchecTwilio) as erreur:
        await sms.envoyer("AC1", "jeton", "+33700000000", NUMERO, "Bonjour")
    tout = "\n".join(journal) + str(erreur.value)
    assert _sans_numero(tout), tout
    assert "21211" in tout and "400" in tout, tout  # le code et le statut restent : de quoi comprendre sans le numéro
    assert erreur.value.definitif is True
