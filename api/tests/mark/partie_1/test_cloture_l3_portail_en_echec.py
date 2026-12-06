"""[.mark] Clôture du moteur, lot 3 : le portail en échec (décision du coordinateur du 04/12 08 h 49, « relecteur neuf 2 du lot 3 » ; tables P6, P14, 03 § A, A-3 ;
R-G 1 du 04/12 05 h 22, base illisible = envoi d'avant).

Un portail en échec équivaut à une base illisible pour CETTE alerte : SMS et courriel partent au restaurant comme avant P14, et .mark reçoit le courriel (panne de notre
code, A-3). Une seule fois par alerte, sans double au rejeu.

Exemple : la cuisine n'imprime pas le ticket d'une commande, l'écriture au portail lève (bogue) : le restaurant reçoit le courriel malgré P14 éteint, et .mark aussi
(« écriture au portail impossible »).

| Test | Ce qu'il prouve |
|---|---|
| ``test_portail_en_echec_le_restaurant_et_mark_sont_prevenus`` | alerte d'une commande, P14 éteint, portail qui lève (bogue ou coupure brève) : SMS et courriel au restaurant, courriel à .mark |
| ``test_portail_en_echec_sans_commande`` | « introuvable » en fin d'appel, même chose |
| ``test_portail_en_echec_les_alertes_au_texte_propre`` | ticket non imprimé, annulation perdue, écart de total, total non relu : courriel au restaurant et à .mark |
| ``test_portail_en_echec_ticket_non_imprime_une_seule_fois`` | la surveillance des tickets rejouée : un seul courriel, la marque du ticket tient |
| ``test_base_illisible_l_envoi_d_avant_part`` | la lecture des canaux lève (vrai chemin, pas le décor) : SMS et courriel au restaurant, comme avant P14 |
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest

from api.db.bases_clients import connexion as schema
from api.db.bases_clients import restauration_liaison as liaison_db
from api.db.bases_clients import restauration_reglage as reglage_db
from api.db.bases_clients.horloge import horloge
from api.services.restauration.caisse import annulation_caisse as AN
from api.services.restauration.caisse import envoi_caisse as EC
from api.services.restauration.caisse import tickets as TK
from api.services.restauration.envois_et_sms import sms_restauration as sms_resto
from api.tests.mark.partie_1.test_cloture_l2_invariants import _enregistree
from api.tests.mark.equipe_commun import sans_preparation_des_organisations  # noqa: F401
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401
from api.tests.mark.test_contacts_portail import seconde_base  # noqa: F401
from api.tests.mark.test_restauration_reservation import salle  # noqa: F401
from api.tests.mark.test_restauration_imprimante import _avec_imprimante
from api.tests.mark.test_restauration_envoi_caisse import Secours, commande_en_base

ORGANISATION = 7


class _Canaux:
    """Ce qui part par SMS au restaurant et par courriel (portée : ``organisation`` = restaurant seul, ``mark`` = .mark seul ; P3 : le restaurant ET .mark = deux envois, jamais ``tous``, le texte du restaurant ne part pas à .mark)."""

    def __init__(self, monkeypatch):
        self.sms: list[str] = []
        self.courriels: list[tuple[str, str, str]] = []

        async def numeros(_c, _etablissement):
            return ["+33600000001"]

        async def envoyer(_organisation, _destinataire, modele, _fiche, _cle):
            self.sms.append(modele)
            return sms_resto.Envoi.PARTI

        monkeypatch.setattr(sms_resto, "numeros_du_gerant", numeros)
        monkeypatch.setattr(sms_resto, "envoyer_un_sms", envoyer)

    async def secours(self, _organisation, sujet, texte):
        self.courriels.append((sujet, texte, EC._PORTEE_DU_SECOURS.get()))
        return ["destinataire"]

    def portees(self) -> list[str]:
        return [p for _, _, p in self.courriels]


def _portail_qui_leve(monkeypatch, erreur: Exception) -> None:
    """L'écriture de l'alerte au portail lève, sur une base qui répond (le reste de la base marche)."""

    async def leve(*_a, **_k):
        raise erreur

    monkeypatch.setattr(liaison_db, "ecrire_l_alerte_au_portail", leve)


@pytest.mark.parametrize("erreur", [RuntimeError("bogue de .mark"), ConnectionResetError("coupure brève")], ids=["bogue", "coupure"])
async def test_portail_en_echec_le_restaurant_et_mark_sont_prevenus(essai_de, monkeypatch, erreur):
    e, numero = await _enregistree(essai_de)
    canaux = _Canaux(monkeypatch)
    _portail_qui_leve(monkeypatch, erreur)
    assert await EC.alerter(e.monde.c, ORGANISATION, e.monde.a, numero, canaux.secours, "prete_annulee") is True
    assert len(canaux.sms) == 1, canaux.sms
    assert canaux.portees() == ["organisation", "mark"], canaux.courriels
    assert "portail" in canaux.courriels[0][1], canaux.courriels[0][1]


async def test_portail_en_echec_sans_commande(essai_de, monkeypatch):
    e, _ = await _enregistree(essai_de)
    canaux = _Canaux(monkeypatch)
    _portail_qui_leve(monkeypatch, RuntimeError("bogue de .mark"))
    assert await EC.alerter_sans_commande(e.monde.c, ORGANISATION, e.monde.a, "introuvable", canaux.secours, telephone="+33611111111", cle="portail-introuvable")
    assert len(canaux.sms) == 1 and canaux.portees() == ["organisation", "mark"], (canaux.sms, canaux.courriels)


@pytest.mark.parametrize("quoi", ["ticket_non_imprime", "annulation_perdue", "ecart_de_total", "total_non_relu"])
async def test_portail_en_echec_les_alertes_au_texte_propre(essai_de, monkeypatch, quoi):
    e, numero = await _enregistree(essai_de)
    canaux = _Canaux(monkeypatch)
    _portail_qui_leve(monkeypatch, RuntimeError("bogue de .mark"))
    if quoi == "ticket_non_imprime":
        assert await TK._dire_le_ticket_non_imprime(e.monde.c, ORGANISATION, e.monde.a, numero, canaux.secours) is True
    elif quoi == "annulation_perdue":
        assert await AN._alerter(e.monde.c, ORGANISATION, e.monde.a, numero, 3, canaux.secours) is True
        assert len(canaux.sms) == 1, canaux.sms
    elif quoi == "ecart_de_total":
        await EC._prevenir_d_un_ecart_de_total(e.monde.c, ORGANISATION, e.monde.a, numero, canaux.secours, 1250, 1300)
    else:
        await EC._prevenir_d_un_total_non_relu(e.monde.c, ORGANISATION, e.monde.a, numero, canaux.secours)
    assert canaux.portees() == ["organisation", "mark"], canaux.courriels


async def test_portail_en_echec_ticket_non_imprime_une_seule_fois(db_session, seconde_base, sans_preparation_des_organisations, monkeypatch):  # noqa: F811
    """La surveillance rejouée : l'alerte partie (courriel au restaurant et à .mark), la marque du ticket tient ; aucun double."""
    cas, etab, _chemin = await _avec_imprimante(db_session, seconde_base)
    numero = await commande_en_base(cas.base_a, etab)
    await EC.envoyer_la_commande(cas.a, cas.base_a, etab, numero, secours=Secours())
    c = await schema.connecter(cas.base_a)
    try:
        passe = horloge(cas.base_a).maintenant() - timedelta(minutes=10)
        await c.execute("UPDATE mark.resto_ticket SET maj_le = $2, cree_le = $2 WHERE numero = $1", uuid.UUID(numero), passe)
    finally:
        await c.close()
    _portail_qui_leve(monkeypatch, RuntimeError("bogue de .mark"))
    portees: list[str] = []

    async def secours(_organisation, _sujet, _texte):
        portees.append(EC._PORTEE_DU_SECOURS.get())
        return ["destinataire"]

    bilan = await TK.surveiller_les_tickets(None, bases=[(cas.a, cas.base_a)], secours=secours)
    assert bilan[str(cas.a)]["alertes"] == 1 and portees == ["organisation", "mark"], (bilan, portees)
    await TK.surveiller_les_tickets(None, bases=[(cas.a, cas.base_a)], secours=secours)
    assert portees == ["organisation", "mark"], portees


async def test_base_illisible_l_envoi_d_avant_part(essai_de, monkeypatch):
    """R-G 1 du 04/12 05 h 22 : le réglage des canaux illisible (la lecture lève, par ``canaux_du_restaurant`` réel) : SMS et courriel au restaurant, comme avant P14."""
    e, numero = await _enregistree(essai_de)
    canaux = _Canaux(monkeypatch)

    async def illisible(*_a, **_k):
        raise ConnectionResetError("base illisible")

    monkeypatch.setattr(reglage_db, "ligne_de_reglage", illisible)
    await EC.alerter(e.monde.c, ORGANISATION, e.monde.a, numero, canaux.secours, "prete_annulee")
    assert len(canaux.sms) == 1 and canaux.portees() == ["organisation"], (canaux.sms, canaux.courriels)
