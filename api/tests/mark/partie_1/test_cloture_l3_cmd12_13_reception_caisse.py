"""[.mark] Clôture lot 3, CMD-12 et CMD-13 (tables ``01-commande.md`` E15 et E16, ``03-envoi-et-alertes.md`` § B et E, ``99-a-valider.md``) : ce que la caisse dit d'une commande
APRÈS son acceptation, par le vrai chemin de réception (message signé traité, caisse simulée par réponses enregistrées, vraie base).

- CMD-12 : la caisse dit « acceptée » (ou plus loin) d'une commande annulée chez nous : alerte « annulation perdue », UNE fois, la commande reste annulée.
- CMD-13 : la caisse refuse une commande déjà acceptée : ``annulee``, cause ``caisse``, SMS au client seulement si le SMS de confirmation est allumé (P14), jamais deux fois.
- Famille : la caisse annule (``cancelled``) une commande déjà acceptée : même traitement que son refus (``annulee``, cause ``caisse``, SMS si allumé).
"""

from __future__ import annotations

import uuid

import pytest

from api.db.bases_clients import connexion as schema
from api.services.restauration.caisse.prises import hubrise_reception as hr
from api.services.restauration.envois_et_sms import envois
from api.services.restauration.envois_et_sms import sms_restauration as sms_resto
from api.services.restauration.envois_et_sms.sms_restauration import Envoi
from api.tests.mark.equipe_commun import sans_preparation_des_organisations  # noqa: F401
from api.tests.mark.test_contacts_portail import seconde_base  # noqa: F401
from api.tests.mark.test_restauration_caisse_routes import _caisse_enregistree, application_configuree  # noqa: F401
from api.tests.mark.test_restauration_hubrise_reception import _commande_envoyee, _etablissement_branche, _message, _ordre
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")

TELEPHONE = "+33612345678"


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


async def _etat(base: str, numero: str) -> dict:
    c = await schema.connecter(base)
    try:
        r = await c.fetchrow("SELECT statut, cause_annulation FROM mark.resto_commande WHERE numero = $1", uuid.UUID(numero))
        return {"statut": r["statut"], "cause": r["cause_annulation"]}
    finally:
        await c.close()


async def _preparer(base: str, etab: int, numero: str, *, sms_allume: bool) -> None:
    """Décor : le téléphone du client et, si le restaurant l'a allumé, le SMS de confirmation (celui d'annulation le suit)."""
    c = await schema.connecter(base)
    try:
        await c.execute("UPDATE mark.resto_commande SET telephone = $2, prenom = 'Lea' WHERE numero = $1", uuid.UUID(numero), TELEPHONE)
        if sms_allume:
            await c.execute("INSERT INTO mark.resto_envoi (site_id, type, declencheur, texte, actif) VALUES ($1, 'sms', $2, 'Merci {{prenom}} : {{numero_court}}', true)", etab, envois.COMMANDE_ENREGISTREE)
    finally:
        await c.close()


async def _annulee_chez_nous(base: str, etab: int, ref: str) -> str:
    """Une commande en caisse que le client a annulée (cause ``client``), la caisse l'a toujours."""
    numero = await _commande_envoyee(base, etab, ref=ref, statut="acceptee")
    c = await schema.connecter(base)
    try:
        await c.execute("UPDATE mark.resto_commande SET statut = 'annulee', cause_annulation = 'client' WHERE numero = $1", uuid.UUID(numero))
    finally:
        await c.close()
    return numero


# --------------------------------------------------------------------------- CMD-12


async def test_cmd12_la_caisse_dit_acceptee_une_commande_annulee_alerte_annulation_perdue_une_fois(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):  # noqa: F811
    etape = "21-commande-acceptee.json"
    pdv = "pdv-cmd12-" + uuid.uuid4().hex[:6]
    cas, etab = await _etablissement_branche(db_session, seconde_base, pdv)
    numero = await _annulee_chez_nous(cas.base_a, etab, "ref-12")
    caisse = _caisse_enregistree(pdv=pdv, ordres={"ref-12": _ordre(etape, id="ref-12", private_ref=numero)})
    prevenus: list[str] = []

    async def secours(organisation, sujet, texte):
        prevenus.append(texte)

    assert (await hr.traiter_le_message(None, _message("m-12-a", location_id=pdv, order_id="ref-12"), transport=caisse, secours=secours))["statut"] == "traite"
    assert await _etat(cas.base_a, numero) == {"statut": "annulee", "cause": "client"}  # jamais ressuscitée
    assert len(prevenus) == 1 and "annulée" in prevenus[0] and "Annulez-la dans la caisse" in prevenus[0]
    await hr.traiter_le_message(None, _message("m-12-b", location_id=pdv, order_id="ref-12"), transport=caisse, secours=secours)  # un autre message, même constat
    assert len(prevenus) == 1  # une alerte par cause et par commande (CMD-9)


async def test_cmd12_une_annulee_que_la_caisse_dit_annulee_n_alerte_pas(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):  # noqa: F811
    pdv = "pdv-cmd12b-" + uuid.uuid4().hex[:6]
    cas, etab = await _etablissement_branche(db_session, seconde_base, pdv)
    numero = await _annulee_chez_nous(cas.base_a, etab, "ref-12b")
    caisse = _caisse_enregistree(pdv=pdv, ordres={"ref-12b": {**_ordre("21-commande-acceptee.json", id="ref-12b", private_ref=numero), "status": "cancelled"}})
    prevenus: list[str] = []

    async def secours(organisation, sujet, texte):
        prevenus.append(texte)

    await hr.traiter_le_message(None, _message("m-12b", location_id=pdv, order_id="ref-12b"), transport=caisse, secours=secours)
    assert prevenus == [] and (await _etat(cas.base_a, numero))["statut"] == "annulee"


# --------------------------------------------------------------------------- CMD-13 et sa famille


@pytest.mark.parametrize("depart", ["acceptee", "en_preparation", "prete"])
@pytest.mark.parametrize("dit_la_caisse", ["rejected", "cancelled"])
async def test_cmd13_la_caisse_refuse_ou_annule_apres_acceptation_annulee_cause_caisse_et_sms_si_allume(
    db_session, seconde_base, sans_preparation_des_organisations, application_configuree, sms_vus, depart, dit_la_caisse  # noqa: F811
):
    pdv = "pdv-cmd13-" + uuid.uuid4().hex[:6]
    cas, etab = await _etablissement_branche(db_session, seconde_base, pdv)
    numero = await _commande_envoyee(cas.base_a, etab, ref="ref-13", statut=depart)
    await _preparer(cas.base_a, etab, numero, sms_allume=True)
    caisse = _caisse_enregistree(pdv=pdv, ordres={"ref-13": {**_ordre("22-commande-refusee.json", id="ref-13", private_ref=numero), "status": dit_la_caisse}})
    message = _message("m-13-a", location_id=pdv, order_id="ref-13")
    assert (await hr.traiter_le_message(None, message, transport=caisse))["effet"] == "statut"
    assert await _etat(cas.base_a, numero) == {"statut": "annulee", "cause": "caisse"}
    assert [s["a"] for s in sms_vus] == [TELEPHONE]  # le client est prévenu, une fois
    await hr.traiter_le_message(None, _message("m-13-b", location_id=pdv, order_id="ref-13"), transport=caisse)
    assert len(sms_vus) == 1


async def test_cmd13_sms_eteint_aucun_sms(db_session, seconde_base, sans_preparation_des_organisations, application_configuree, sms_vus):  # noqa: F811
    pdv = "pdv-cmd13b-" + uuid.uuid4().hex[:6]
    cas, etab = await _etablissement_branche(db_session, seconde_base, pdv)
    numero = await _commande_envoyee(cas.base_a, etab, ref="ref-13b", statut="acceptee")
    await _preparer(cas.base_a, etab, numero, sms_allume=False)
    caisse = _caisse_enregistree(pdv=pdv, ordres={"ref-13b": _ordre("22-commande-refusee.json", id="ref-13b", private_ref=numero)})
    await hr.traiter_le_message(None, _message("m-13c", location_id=pdv, order_id="ref-13b"), transport=caisse)
    assert await _etat(cas.base_a, numero) == {"statut": "annulee", "cause": "caisse"}
    assert sms_vus == []


async def test_cmd13_un_refus_apres_reception_reste_un_refus_avec_alerte(db_session, seconde_base, sans_preparation_des_organisations, application_configuree, sms_vus):  # noqa: F811
    """E16, ligne « recue » (décidée, inchangée) : ``refusee`` et alerte au restaurant ; ce n'est pas une annulation, pas de SMS d'annulation."""
    pdv = "pdv-cmd13c-" + uuid.uuid4().hex[:6]
    cas, etab = await _etablissement_branche(db_session, seconde_base, pdv)
    numero = await _commande_envoyee(cas.base_a, etab, ref="ref-13c", statut="recue")
    await _preparer(cas.base_a, etab, numero, sms_allume=True)
    caisse = _caisse_enregistree(pdv=pdv, ordres={"ref-13c": _ordre("22-commande-refusee.json", id="ref-13c", private_ref=numero)})
    prevenus: list[str] = []

    async def secours(organisation, sujet, texte):
        prevenus.append(texte)

    await hr.traiter_le_message(None, _message("m-13d", location_id=pdv, order_id="ref-13c"), transport=caisse, secours=secours)
    assert await _etat(cas.base_a, numero) == {"statut": "refusee", "cause": None}
    assert len(prevenus) == 1 and sms_vus == []
