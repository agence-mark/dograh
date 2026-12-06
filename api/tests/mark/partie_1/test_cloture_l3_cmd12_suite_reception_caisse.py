"""[.mark] Clôture lot 3, suite de CMD-12/13 (décision du coordinateur du 03/12 : « la caisse tient une commande que nous avons marquée échouée » ; faibles F2 et F3 de l'audit).

Client « Une regina. » / Agent « C'est pris. » / la commande passe en ``echec``, le restaurant la saisit à la main, puis la caisse dit « acceptée » : le restaurant reçoit UNE alerte
(« vérifiez qu'elle n'est pas saisie deux fois »), la commande garde son statut. Même chose pour une commande ``refusee`` chez nous. Les tests de F3 qui passaient déjà sont des témoins.
"""

from __future__ import annotations

import uuid

import pytest

from api.db.bases_clients import connexion as schema
from api.db.bases_clients import restauration_liaison as liaison_db
from api.services.restauration.caisse.prises import hubrise_reception as hr
from api.tests.mark.equipe_commun import sans_preparation_des_organisations  # noqa: F401
from api.tests.mark.partie_1.test_cloture_l3_cmd12_13_reception_caisse import TELEPHONE, _etat, _preparer, sms_vus  # noqa: F401
from api.tests.mark.test_contacts_portail import seconde_base  # noqa: F401
from api.tests.mark.test_restauration_caisse_routes import _caisse_enregistree, application_configuree  # noqa: F401
from api.tests.mark.test_restauration_hubrise_reception import _commande_envoyee, _etablissement_branche, _message, _ordre
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")


def _ordre_dit(statut: str, ref: str, numero: str, **plus) -> dict:
    return {**_ordre("21-commande-acceptee.json", id=ref, private_ref=numero), "status": statut, **plus}


class _Restaurant:
    def __init__(self) -> None:
        self.textes: list[str] = []

    async def __call__(self, organisation, sujet, texte):
        self.textes.append(texte)


@pytest.mark.parametrize("chez_nous", ["echec", "refusee"])
@pytest.mark.parametrize("dit_la_caisse", ["accepted", "in_preparation", "awaiting_collection", "completed"])
async def test_la_caisse_tient_une_commande_echouee_ou_refusee_chez_nous_une_alerte_une_fois_le_statut_reste(
    db_session, seconde_base, sans_preparation_des_organisations, application_configuree, chez_nous, dit_la_caisse  # noqa: F811
):
    pdv = "pdv-cs-" + uuid.uuid4().hex[:6]
    cas, etab = await _etablissement_branche(db_session, seconde_base, pdv)
    numero = await _commande_envoyee(cas.base_a, etab, ref="ref-cs", statut=chez_nous)
    caisse = _caisse_enregistree(pdv=pdv, ordres={"ref-cs": _ordre_dit(dit_la_caisse, "ref-cs", numero)})
    restaurant = _Restaurant()
    premier = await hr.traiter_le_message(None, _message("m-cs-a", location_id=pdv, order_id="ref-cs"), transport=caisse, secours=restaurant)
    assert premier["statut"] == "traite", premier
    assert (await _etat(cas.base_a, numero))["statut"] == chez_nous  # jamais ressuscitée
    assert len(restaurant.textes) == 1 and "saisie deux fois" in restaurant.textes[0] and "annulée mais la caisse ne l'a pas su" not in restaurant.textes[0]
    await hr.traiter_le_message(None, _message("m-cs-b", location_id=pdv, order_id="ref-cs"), transport=caisse, secours=restaurant)
    assert len(restaurant.textes) == 1  # une alerte par cause et par commande (CMD-9)


async def test_la_marque_de_l_echouee_est_propre_a_sa_cause_et_n_empeche_pas_l_annulation_perdue(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):  # noqa: F811
    """CMD-9 : une marque par cause. Une commande déjà alertée d'une autre cause (``annulation_perdue``) reçoit quand même l'alerte « saisie deux fois »."""
    pdv = "pdv-cs2-" + uuid.uuid4().hex[:6]
    cas, etab = await _etablissement_branche(db_session, seconde_base, pdv)
    numero = await _commande_envoyee(cas.base_a, etab, ref="ref-cs2", statut="echec")
    c = await schema.connecter(cas.base_a)
    try:
        assert await liaison_db.marquer_l_alerte(c, etab, numero, "annulation_perdue") is True
        await liaison_db.confirmer_l_alerte(c, etab, numero, "annulation_perdue")
        caisse = _caisse_enregistree(pdv=pdv, ordres={"ref-cs2": _ordre_dit("accepted", "ref-cs2", numero)})
        restaurant = _Restaurant()
        await hr.traiter_le_message(None, _message("m-cs2", location_id=pdv, order_id="ref-cs2"), transport=caisse, secours=restaurant)
        assert len(restaurant.textes) == 1 and "saisie deux fois" in restaurant.textes[0]
        raisons = {r["raison"] for r in await c.fetch("SELECT raison FROM mark.resto_alerte WHERE numero = $1", uuid.UUID(numero))}
        assert len(raisons) == 2 and "annulation_perdue" in raisons
    finally:
        await c.close()


@pytest.mark.parametrize("chez_nous", ["echec", "refusee"])
@pytest.mark.parametrize("dit_la_caisse", ["cancelled", "rejected"])
async def test_temoin_la_caisse_qui_n_a_plus_la_commande_n_alerte_pas(db_session, seconde_base, sans_preparation_des_organisations, application_configuree, chez_nous, dit_la_caisse):  # noqa: F811
    """Témoin (passe déjà) : la caisse dit « annulée » ou « refusée » d'une commande échouée ou refusée chez nous : elle ne la tient pas, rien à dire."""
    pdv = "pdv-cs3-" + uuid.uuid4().hex[:6]
    cas, etab = await _etablissement_branche(db_session, seconde_base, pdv)
    numero = await _commande_envoyee(cas.base_a, etab, ref="ref-cs3", statut=chez_nous)
    caisse = _caisse_enregistree(pdv=pdv, ordres={"ref-cs3": _ordre_dit(dit_la_caisse, "ref-cs3", numero)})
    restaurant = _Restaurant()
    await hr.traiter_le_message(None, _message("m-cs3", location_id=pdv, order_id="ref-cs3"), transport=caisse, secours=restaurant)
    assert restaurant.textes == [] and (await _etat(cas.base_a, numero))["statut"] == chez_nous


# --------------------------------------------------------------------------- F2 : le motif écrit par la caisse, aussi quand le refus devient une annulation


async def test_f2_le_motif_de_la_caisse_est_garde_quand_son_refus_devient_une_annulation(db_session, seconde_base, sans_preparation_des_organisations, application_configuree, sms_vus):  # noqa: F811
    pdv = "pdv-f2-" + uuid.uuid4().hex[:6]
    cas, etab = await _etablissement_branche(db_session, seconde_base, pdv)
    numero = await _commande_envoyee(cas.base_a, etab, ref="ref-f2", statut="acceptee")
    caisse = _caisse_enregistree(pdv=pdv, ordres={"ref-f2": _ordre_dit("rejected", "ref-f2", numero, seller_notes="Plus de pate ce soir")})
    await hr.traiter_le_message(None, _message("m-f2", location_id=pdv, order_id="ref-f2"), transport=caisse)
    assert await _etat(cas.base_a, numero) == {"statut": "annulee", "cause": "caisse"}
    c = await schema.connecter(cas.base_a)
    try:
        assert await c.fetchval("SELECT motif_refus_caisse FROM mark.resto_commande WHERE numero = $1", uuid.UUID(numero)) == "Plus de pate ce soir"
    finally:
        await c.close()


# --------------------------------------------------------------------------- F3 : les tests absents


async def test_f3_temoin_cinquieme_essai_rate_puis_acceptee_pas_de_seconde_alerte(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):  # noqa: F811
    """Témoin : l'annulation n'est jamais arrivée en caisse (5 essais ratés, alerte « annulation perdue » partie) ; la caisse dit ensuite « acceptée » : pas une seconde alerte."""
    pdv = "pdv-f3a-" + uuid.uuid4().hex[:6]
    cas, etab = await _etablissement_branche(db_session, seconde_base, pdv)
    numero = await _commande_envoyee(cas.base_a, etab, ref="ref-f3a", statut="acceptee")
    c = await schema.connecter(cas.base_a)
    try:
        await c.execute("UPDATE mark.resto_commande SET statut = 'annulee', cause_annulation = 'client' WHERE numero = $1", uuid.UUID(numero))
        assert await liaison_db.garder_l_annulation_a_dire(c, etab, numero)
        assert await liaison_db.marquer_l_alerte_d_annulation(c, etab, numero) is True  # le 5e essai raté : l'alerte part, sa marque est confirmée
        await liaison_db.confirmer_l_alerte_d_annulation(c, etab, numero)
    finally:
        await c.close()
    caisse = _caisse_enregistree(pdv=pdv, ordres={"ref-f3a": _ordre_dit("accepted", "ref-f3a", numero)})
    restaurant = _Restaurant()
    await hr.traiter_le_message(None, _message("m-f3a", location_id=pdv, order_id="ref-f3a"), transport=caisse, secours=restaurant)
    assert restaurant.textes == [] and (await _etat(cas.base_a, numero))["statut"] == "annulee"


@pytest.mark.parametrize("depart", ["envoyee", "recue"])
@pytest.mark.parametrize("sms_allume", [True, False])
async def test_f3_temoin_cancelled_depuis_envoyee_ou_recue_annulee_cause_caisse_sms_selon_l_interrupteur(
    db_session, seconde_base, sans_preparation_des_organisations, application_configuree, sms_vus, depart, sms_allume  # noqa: F811
):
    pdv = "pdv-f3b-" + uuid.uuid4().hex[:6]
    cas, etab = await _etablissement_branche(db_session, seconde_base, pdv)
    numero = await _commande_envoyee(cas.base_a, etab, ref="ref-f3b", statut=depart)
    await _preparer(cas.base_a, etab, numero, sms_allume=sms_allume)
    caisse = _caisse_enregistree(pdv=pdv, ordres={"ref-f3b": _ordre_dit("cancelled", "ref-f3b", numero)})
    await hr.traiter_le_message(None, _message("m-f3b", location_id=pdv, order_id="ref-f3b"), transport=caisse)
    assert await _etat(cas.base_a, numero) == {"statut": "annulee", "cause": "caisse"}
    assert [s["a"] for s in sms_vus] == ([TELEPHONE] if sms_allume else [])


async def test_f3_temoin_cancelled_sur_une_commande_annulee_par_le_client_aucun_sms(db_session, seconde_base, sans_preparation_des_organisations, application_configuree, sms_vus):  # noqa: F811
    pdv = "pdv-f3c-" + uuid.uuid4().hex[:6]
    cas, etab = await _etablissement_branche(db_session, seconde_base, pdv)
    numero = await _commande_envoyee(cas.base_a, etab, ref="ref-f3c", statut="acceptee")
    await _preparer(cas.base_a, etab, numero, sms_allume=True)
    c = await schema.connecter(cas.base_a)
    try:
        await c.execute("UPDATE mark.resto_commande SET statut = 'annulee', cause_annulation = 'client' WHERE numero = $1", uuid.UUID(numero))
    finally:
        await c.close()
    caisse = _caisse_enregistree(pdv=pdv, ordres={"ref-f3c": _ordre_dit("cancelled", "ref-f3c", numero)})
    await hr.traiter_le_message(None, _message("m-f3c", location_id=pdv, order_id="ref-f3c"), transport=caisse)
    assert await _etat(cas.base_a, numero) == {"statut": "annulee", "cause": "client"} and sms_vus == []
