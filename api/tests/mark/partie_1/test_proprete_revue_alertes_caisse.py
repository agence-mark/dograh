"""[.mark] Lot propreté, revue « alertes caisse » (point 1) : une alerte que .mark a reçue et que le restaurant ne pouvait pas recevoir (aucune adresse de notification) est DITE.

Exemple : portail en échec, pas de SMS, le restaurant n'a aucune adresse : .mark reçoit son courriel court une fois ; la marque tient, le rejeu n'en renvoie pas un par passage.
Un restaurant qui a une adresse dont l'envoi échoue reste « non dit » (la marque se défait, le rejeu alerte).

| Test | Ce qu'il prouve |
|---|---|
| ``test_sans_adresse_mark_recu_un_seul_courriel_sur_deux_passages`` | organisation sans adresse, portail en échec, deux passages : un seul courriel à .mark |
| ``test_avec_adresse_envoi_en_echec_reste_non_dit`` | adresse présente, envoi au restaurant en échec : l'alerte reste non dite |
| ``test_lecture_des_adresses_en_panne_l_alerte_reste_non_dite`` | la lecture des adresses lève : on ne sait pas, l'alerte reste non dite |
| ``test_portail_en_echec_le_texte_pour_mark_porte_le_numero_et_ne_renvoie_pas_au_portail`` | point 2 : annulation perdue, écart de total, ticket non imprimé, portail en échec : le texte à .mark porte le numéro de la commande et ne renvoie pas au portail |
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from api.db.bases_clients import connexion as schema
from api.db.bases_clients import restauration_liaison as liaison_db
from api.db.bases_clients.horloge import horloge
import pytest

from api.services.restauration.caisse import annulation_caisse as AN
from api.services.restauration.caisse import envoi_caisse as EC
from api.services.restauration.caisse import tickets as TK
from api.services.restauration.envois_et_sms import sms_restauration as sms_resto
from api.tests.mark.equipe_commun import sans_preparation_des_organisations  # noqa: F401
from api.tests.mark.test_contacts_portail import seconde_base  # noqa: F401
from api.tests.mark.partie_1.test_cloture_l2_invariants import _enregistree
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

    monkeypatch.setattr(EC, "lire_les_adresses_de_lorganisation", aucune_adresse)
    portees: list[str] = []
    secours = _secours_du_restaurant_muet(portees)
    await TK.surveiller_les_tickets(None, bases=[(cas.a, cas.base_a)], secours=secours)
    await TK.surveiller_les_tickets(None, bases=[(cas.a, cas.base_a)], secours=secours)
    assert portees.count("mark") == 1, portees


async def test_avec_adresse_envoi_en_echec_reste_non_dit(db_session, seconde_base, sans_preparation_des_organisations, monkeypatch):  # noqa: F811
    cas = await _ticket_en_retard(db_session, seconde_base, monkeypatch)

    async def une_adresse(_organisation):
        return ["resto@example.com"]

    monkeypatch.setattr(EC, "lire_les_adresses_de_lorganisation", une_adresse)
    portees: list[str] = []
    bilan = await TK.surveiller_les_tickets(None, bases=[(cas.a, cas.base_a)], secours=_secours_du_restaurant_muet(portees))
    assert bilan[str(cas.a)]["alertes"] == 0, (bilan, portees)


@pytest.mark.parametrize("quoi", ["annulation_perdue", "ecart_de_total", "ticket_non_imprime"])
async def test_portail_en_echec_le_texte_pour_mark_porte_le_numero_et_ne_renvoie_pas_au_portail(essai_de, monkeypatch, quoi):
    """Exemple : l'annulation de la commande C7 est perdue et le portail est en échec : .mark lit « Commande C7 », jamais « Détail au portail » (il n'y a rien au portail)."""
    e, numero = await _enregistree(essai_de)
    commande = await EC.commande_complete(e.monde.c, e.monde.a, numero)
    court = EC.identite_de_la_commande(commande)[0]

    async def leve(*_a, **_k):
        raise RuntimeError("bogue de .mark")

    async def aucun_numero(_c, _etablissement):
        return []

    monkeypatch.setattr(liaison_db, "ecrire_l_alerte_au_portail", leve)
    monkeypatch.setattr(sms_resto, "numeros_du_gerant", aucun_numero)
    envois: list[tuple[str, str]] = []

    async def secours(_organisation, _sujet, texte):
        envois.append((EC._PORTEE_DU_SECOURS.get(), texte))
        return ["destinataire"]

    if quoi == "annulation_perdue":
        await AN._alerter(e.monde.c, 7, e.monde.a, numero, 3, secours)
    elif quoi == "ecart_de_total":
        await EC._prevenir_d_un_ecart_de_total(e.monde.c, 7, e.monde.a, numero, secours, 1250, 1300)
    else:
        await TK._dire_le_ticket_non_imprime(e.monde.c, 7, e.monde.a, numero, secours)
    pour_mark = [texte for portee, texte in envois if portee == "mark"]
    assert len(pour_mark) == 1, envois
    assert f"Commande {court}" in pour_mark[0], pour_mark[0]
    assert "Détail au portail" not in pour_mark[0], pour_mark[0]


async def test_lecture_des_adresses_en_panne_l_alerte_reste_non_dite(db_session, seconde_base, sans_preparation_des_organisations, monkeypatch):  # noqa: F811
    """Audit neuf, point 1 : la base des réglages tousse : on ne sait pas si le restaurant a une adresse, l'alerte reste non dite (le rejeu repart), jamais « dite »."""
    from api.services.apres_appel import reglages

    cas = await _ticket_en_retard(db_session, seconde_base, monkeypatch)

    async def tousse(*_a, **_k):
        raise ConnectionResetError("base des réglages illisible")

    monkeypatch.setattr(reglages.db_client, "get_configuration", tousse)
    portees: list[str] = []
    bilan = await TK.surveiller_les_tickets(None, bases=[(cas.a, cas.base_a)], secours=_secours_du_restaurant_muet(portees))
    assert bilan[str(cas.a)]["alertes"] == 0, (bilan, portees)
