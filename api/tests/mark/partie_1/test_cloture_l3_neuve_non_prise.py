"""[.mark] Clôture lot 3, décision du coordinateur du 04/12 (défaut trouvé avec les suites de CMD-14) : l'ancienne version d'une commande n'est retirée que si la neuve qui la
remplace a bien été reçue par la caisse. Neuve annulée ou refusée par la caisse à l'envoi : l'ancienne reste, et le restaurant reçoit UNE alerte, « la nouvelle version n'a
pas été prise par la caisse, l'ancienne reste » (raison ``neuve_non_prise``), par ``marquer_puis_alerter`` : écrite au portail (A-1), avec l'allergie de la commande (DS-2).

Client « Finalement, une regina au lieu de la margherita, et je suis allergique au sésame. » / la caisse refuse ou annule la nouvelle version / la margherita reste en cuisine,
le restaurant le sait (une alerte), le client n'apprend jamais une « annulation » de sa commande.
"""

from __future__ import annotations

import json
import uuid

import httpx
import pytest

from api.db.bases_clients import connexion as schema
from api.services.commande.note import note_avec_l_allergie
from api.services.restauration.caisse import envoi_caisse as ec
from api.services.restauration.envois_et_sms import envois
from api.services.restauration.envois_et_sms import sms_restauration as sms_resto
from api.services.restauration.envois_et_sms.sms_restauration import Envoi
from api.tests.mark import equipe_commun as _equipe
from api.tests.mark import test_contacts_portail as _contacts
from api.tests.mark import test_restauration_caisse_routes as _routes
from api.tests.mark.test_restauration_envoi_caisse import CaisseQuiRegistre, Secours, commande_en_base, _etablissement_branche
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")

sans_preparation_des_organisations = _equipe.sans_preparation_des_organisations
seconde_base = _contacts.seconde_base
application_configuree = _routes.application_configuree


class CaisseQuiAnnule(CaisseQuiRegistre):
    """La caisse prend la commande et la rend déjà annulée (``cancelled``) dans sa réponse."""

    def __call__(self, r: httpx.Request) -> httpx.Response:
        reponse = super().__call__(r)
        if r.url.path == "/v1/location/orders" and r.method == "POST" and reponse.status_code == 200:
            ordre = {**json.loads(reponse.content), "status": "cancelled"}
            self.recues[ordre["private_ref"]] = ordre
            return httpx.Response(200, json=ordre)
        return reponse


@pytest.fixture
def sms_vus(monkeypatch):
    vus: list[dict] = []

    async def sms(organization_id, destinataire, modele, fiche, cle_unique):
        vus.append({"a": destinataire, "cle": cle_unique})
        return Envoi.PARTI

    monkeypatch.setattr(sms_resto, "envoyer_un_sms", sms)
    return vus


async def _ancienne_et_neuve(base: str, etab: int) -> tuple[str, str]:
    """Décor : l'ancienne est en caisse (acceptée, sa référence connue) ; la neuve qui la remplace, avec une allergie en tête de sa note, n'est pas encore partie."""
    ancienne = await commande_en_base(base, etab, statut="acceptee", tentatives=1)
    neuve = await commande_en_base(base, etab)
    c = await schema.connecter(base)
    try:
        await c.execute("UPDATE mark.resto_commande SET ref_fournisseur = 'caisse-ancienne' WHERE numero = $1", uuid.UUID(ancienne))
        await c.execute("UPDATE mark.resto_commande SET remplace = $2, note = $3 WHERE numero = $1", uuid.UUID(neuve), uuid.UUID(ancienne), note_avec_l_allergie(None, "sésame"))
        await c.execute("INSERT INTO mark.resto_envoi (site_id, type, declencheur, texte, actif) VALUES ($1, 'sms', $2, 'Merci {{prenom}} : {{numero_court}}', true)", etab, envois.COMMANDE_ENREGISTREE)
    finally:
        await c.close()
    return ancienne, neuve


async def _statut(base: str, numero: str) -> str:
    c = await schema.connecter(base)
    try:
        return await c.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1", uuid.UUID(numero))
    finally:
        await c.close()


async def _alertes(base: str, numero: str) -> list[tuple[str, str | None]]:
    c = await schema.connecter(base)
    try:
        return [(r["raison"], r["allergie"]) for r in await c.fetch("SELECT raison, allergie FROM mark.resto_alerte WHERE numero = $1 ORDER BY id", uuid.UUID(numero))]
    finally:
        await c.close()


@pytest.mark.parametrize("caisse", [CaisseQuiAnnule, lambda: CaisseQuiRegistre(mode="refus_relu")], ids=["annulee", "refusee"])
async def test_neuve_annulee_ou_refusee_a_l_envoi_l_ancienne_reste_et_une_alerte(db_session, seconde_base, sans_preparation_des_organisations, application_configuree, sms_vus, caisse):
    cas, etab = await _etablissement_branche(db_session, seconde_base)
    ancienne, neuve = await _ancienne_et_neuve(cas.base_a, etab)
    caisse, secours = caisse(), Secours()
    await ec.envoyer_la_commande(cas.a, cas.base_a, etab, neuve, transport=caisse.transport, secours=secours)
    assert await _statut(cas.base_a, ancienne) == "acceptee"  # l'ancienne n'est pas retirée : c'est elle qui est en cuisine
    assert await _alertes(cas.base_a, neuve) == [("neuve_non_prise", "sésame")]  # au portail, avec l'allergie (DS-2)
    assert len(secours.messages) == 1, secours.messages  # UNE alerte, pas aussi « refus de la caisse, saisissez-la »
    assert "l'ancienne reste" in secours.messages[0][2] and "sésame" in secours.messages[0][2]
    assert sms_vus == []  # la commande du client tient (l'ancienne) : jamais un SMS « annulée »
    await ec.envoyer_la_commande(cas.a, cas.base_a, etab, neuve, transport=caisse.transport, secours=secours)  # rejoué : rien de plus
    assert len(secours.messages) == 1 and await _statut(cas.base_a, ancienne) == "acceptee"
