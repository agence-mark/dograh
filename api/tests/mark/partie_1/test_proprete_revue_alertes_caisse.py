"""[.mark] Lot propreté, revue « alertes caisse » (point 1) : une alerte que .mark a reçue et que le restaurant ne pouvait pas recevoir (aucune adresse de notification) est DITE.

Exemple : portail en échec, pas de SMS, le restaurant n'a aucune adresse : .mark reçoit son courriel court une fois ; la marque tient, le rejeu n'en renvoie pas un par passage.
Un restaurant qui a une adresse dont l'envoi échoue reste « non dit » (la marque se défait, le rejeu alerte).

| Test | Ce qu'il prouve |
|---|---|
| ``test_sans_adresse_mark_recu_un_seul_courriel_sur_deux_passages`` | organisation sans adresse, portail en échec, deux passages : un seul courriel à .mark |
| ``test_avec_adresse_envoi_en_echec_reste_non_dit`` | adresse présente, envoi au restaurant en échec : l'alerte reste non dite |
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from api.db.bases_clients import connexion as schema
from api.db.bases_clients import restauration_liaison as liaison_db
from api.db.bases_clients.horloge import horloge
from api.services.restauration.caisse import envoi_caisse as EC
from api.services.restauration.caisse import tickets as TK
from api.services.restauration.envois_et_sms import sms_restauration as sms_resto
from api.tests.mark.equipe_commun import sans_preparation_des_organisations  # noqa: F401
from api.tests.mark.test_contacts_portail import seconde_base  # noqa: F401
from api.tests.mark.test_restauration_envoi_caisse import Secours, commande_en_base
from api.tests.mark.test_restauration_imprimante import _avec_imprimante


async def _ticket_en_retard(db_session, seconde_base, monkeypatch):
    cas, etab, _chemin = await _avec_imprimante(db_session, seconde_base)
    numero = await commande_en_base(cas.base_a, etab)
    await EC.envoyer_la_commande(cas.a, cas.base_a, etab, numero, secours=Secours())
    c = await schema.connecter(cas.base_a)
    try:
        passe = horloge(cas.base_a).maintenant() - timedelta(minutes=10)
        await c.execute("UPDATE mark.resto_ticket SET maj_le = $2, cree_le = $2 WHERE numero = $1", uuid.UUID(numero), passe)
    finally:
        await c.close()

    async def leve(*_a, **_k):
        raise RuntimeError("bogue de .mark")

    async def aucun_numero(_c, _etablissement):
        return []

    monkeypatch.setattr(liaison_db, "ecrire_l_alerte_au_portail", leve)
    monkeypatch.setattr(sms_resto, "numeros_du_gerant", aucun_numero)
    return cas


def _secours_du_restaurant_muet(portees: list[str]):
    async def secours(_organisation, _sujet, _texte):
        portee = EC._PORTEE_DU_SECOURS.get()
        portees.append(portee)
        return ["destinataire"] if portee == "mark" else []  # le restaurant : rien n'est parti (``notifier`` rend ``[]``)

    return secours


async def test_sans_adresse_mark_recu_un_seul_courriel_sur_deux_passages(db_session, seconde_base, sans_preparation_des_organisations, monkeypatch):  # noqa: F811
    cas = await _ticket_en_retard(db_session, seconde_base, monkeypatch)

    async def aucune_adresse(_organisation):
        return []

    monkeypatch.setattr(EC, "adresses_de_lorganisation", aucune_adresse)
    portees: list[str] = []
    secours = _secours_du_restaurant_muet(portees)
    await TK.surveiller_les_tickets(None, bases=[(cas.a, cas.base_a)], secours=secours)
    await TK.surveiller_les_tickets(None, bases=[(cas.a, cas.base_a)], secours=secours)
    assert portees.count("mark") == 1, portees


async def test_avec_adresse_envoi_en_echec_reste_non_dit(db_session, seconde_base, sans_preparation_des_organisations, monkeypatch):  # noqa: F811
    cas = await _ticket_en_retard(db_session, seconde_base, monkeypatch)

    async def une_adresse(_organisation):
        return ["resto@example.com"]

    monkeypatch.setattr(EC, "adresses_de_lorganisation", une_adresse)
    portees: list[str] = []
    bilan = await TK.surveiller_les_tickets(None, bases=[(cas.a, cas.base_a)], secours=_secours_du_restaurant_muet(portees))
    assert bilan[str(cas.a)]["alertes"] == 0, (bilan, portees)
