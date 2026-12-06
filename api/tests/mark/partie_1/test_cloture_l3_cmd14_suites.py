"""[.mark] Clôture lot 3, suites de CMD-14 et CMD-15 (décision du coordinateur du 04/12 01 h 27, « CMD-14 rendu ») :

- R-G 2 : « Renvoyer » au portail (``echec`` -> ``envoyee``) remet le compteur d'essais à zéro : cinq essais avant une nouvelle alerte, jamais une alerte au premier échec.
- Point 8 (famille de CMD-13, 01 § D) : la caisse répond « annulée » au moment de l'envoi ou de la recherche avant un renvoi (``prises/envoi.py``, ``_appliquer``) :
  ``annulee`` avec ``cause_annulation = caisse``, et le SMS « annulée » au client par le même geste public si la confirmation est allumée (même clé : jamais deux).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from api.db.bases_clients import connexion as schema
from api.db.bases_clients.horloge import remplacer
from api.services.restauration.caisse import envoi_caisse as ec
from api.services.restauration.caisse import statut
from api.services.restauration.caisse.envoi_a_la_fin import dire_la_commande_annulee_par_la_caisse
from api.services.restauration.envois_et_sms import envois
from api.services.restauration.envois_et_sms import sms_restauration as sms_resto
from api.services.restauration.envois_et_sms.sms_restauration import Envoi
from api.tests.mark import equipe_commun as _equipe
from api.tests.mark import test_contacts_portail as _contacts
from api.tests.mark import test_restauration_caisse_routes as _routes
from api.tests.mark.test_restauration_caisse_routes import _corps
from api.tests.mark.test_restauration_envoi_caisse import CaisseQuiRegistre, Secours, commande_en_base, _etablissement_branche

sans_preparation_des_organisations = _equipe.sans_preparation_des_organisations
seconde_base = _contacts.seconde_base
application_configuree = _routes.application_configuree

MIDI = datetime(2026, 11, 12, 12, 0, tzinfo=ZoneInfo("Europe/Paris"))
TELEPHONE = "+33600000001"  # celui de ``commande_en_base``


@pytest.fixture
def sms_vus(monkeypatch):
    """Les SMS que le fournisseur recevrait, enregistrés : jamais un tiers appelé."""
    vus: list[dict] = []

    async def sms(organization_id, destinataire, modele, fiche, cle_unique):
        if cle_unique in {s["cle"] for s in vus}:
            return Envoi.DEJA_FAIT
        vus.append({"a": destinataire, "cle": cle_unique})
        return Envoi.PARTI

    monkeypatch.setattr(sms_resto, "envoyer_un_sms", sms)
    return vus


async def _executer(base: str, requete: str, *args) -> None:
    c = await schema.connecter(base)
    try:
        await c.execute(requete, *args)
    finally:
        await c.close()


async def _ligne(base: str, numero: str) -> dict:
    c = await schema.connecter(base)
    try:
        return dict(await c.fetchrow("SELECT statut, cause_annulation, tentatives FROM mark.resto_commande WHERE numero = $1", uuid.UUID(numero)))
    finally:
        await c.close()


# --------------------------------------------------------------------------- R-G 2 : « Renvoyer » remet le compteur à zéro


async def test_renvoyer_remet_le_compteur_un_echec_de_plus_n_alerte_pas(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    cas, etab = await _etablissement_branche(db_session, seconde_base)
    numero = await commande_en_base(cas.base_a, etab, statut="echec", tentatives=5)  # cinq essais ratés : en échec, le restaurant a déjà été alerté
    await _executer(cas.base_a, "UPDATE mark.resto_commande SET heure_annoncee = $2 WHERE numero = $1", uuid.UUID(numero), MIDI + timedelta(minutes=90))
    caisse, secours = CaisseQuiRegistre(mode="panne"), Secours()
    with remplacer(cas.base_a, MIDI):
        c = await schema.connecter(cas.base_a)
        try:
            resultat, _ = await statut.changer_le_statut(cas.a, c, etab, numero, "echec", "envoyee", cas.base_a)  # le geste « Renvoyer » du portail
        finally:
            await c.close()
        assert resultat.statut == "OK"
        assert (await _ligne(cas.base_a, numero))["tentatives"] == 1  # comme un premier envoi : le compteur repart
        await ec.envoyer_la_commande(cas.a, cas.base_a, etab, numero, transport=caisse.transport, secours=secours)  # la caisse ne répond toujours pas, une fois
    ligne = await _ligne(cas.base_a, numero)
    assert ligne["statut"] == "envoyee" and ligne["tentatives"] == 2
    assert secours.messages == []  # pas d'alerte au premier échec après le renvoi


# --------------------------------------------------------------------------- point 8 : la caisse dit « annulée » à la recherche avant un renvoi


async def _commande_que_la_caisse_dit_annulee(cas, etab: int) -> tuple[str, CaisseQuiRegistre]:
    numero = await commande_en_base(cas.base_a, etab, statut="envoyee", tentatives=1)
    await _executer(cas.base_a, "UPDATE mark.resto_commande SET dernier_essai_le = now() - interval '1 hour' WHERE numero = $1", uuid.UUID(numero))
    caisse = CaisseQuiRegistre(mode="panne")
    caisse.recues[numero] = {**_corps("12-commande-simple.json"), "id": "caisse-" + numero[:8], "private_ref": numero, "status": "cancelled"}  # la caisse l'a, annulée
    return numero, caisse


async def test_la_caisse_dit_annulee_a_la_recherche_cause_caisse_et_sms_une_fois(db_session, seconde_base, sans_preparation_des_organisations, application_configuree, sms_vus):
    cas, etab = await _etablissement_branche(db_session, seconde_base)
    await _executer(cas.base_a, "INSERT INTO mark.resto_envoi (site_id, type, declencheur, texte, actif) VALUES ($1, 'sms', $2, 'Merci {{prenom}} : {{numero_court}}', true)", etab, envois.COMMANDE_ENREGISTREE)
    numero, caisse = await _commande_que_la_caisse_dit_annulee(cas, etab)
    await ec.envoyer_la_commande(cas.a, cas.base_a, etab, numero, transport=caisse.transport, secours=Secours())
    ligne = await _ligne(cas.base_a, numero)
    assert (ligne["statut"], ligne["cause_annulation"]) == ("annulee", "caisse")
    assert [s["a"] for s in sms_vus] == [TELEPHONE] and sms_vus[0]["cle"] == f"{envois.COMMANDE_ANNULEE}:{etab}:{numero}:annulee"
    # même clé que toute annulation de cette commande : la caisse qui le redit par un message ne fait pas un second SMS
    c = await schema.connecter(cas.base_a)
    try:
        await dire_la_commande_annulee_par_la_caisse(c, cas.a, etab, numero)
    finally:
        await c.close()
    assert len(sms_vus) == 1


async def test_la_caisse_dit_annulee_a_la_recherche_sms_eteint_aucun_sms(db_session, seconde_base, sans_preparation_des_organisations, application_configuree, sms_vus):
    cas, etab = await _etablissement_branche(db_session, seconde_base)
    numero, caisse = await _commande_que_la_caisse_dit_annulee(cas, etab)
    await ec.envoyer_la_commande(cas.a, cas.base_a, etab, numero, transport=caisse.transport, secours=Secours())
    ligne = await _ligne(cas.base_a, numero)
    assert (ligne["statut"], ligne["cause_annulation"]) == ("annulee", "caisse")
    assert sms_vus == []
