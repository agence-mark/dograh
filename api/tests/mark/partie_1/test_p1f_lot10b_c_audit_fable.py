"""[.mark] Tranche 10B-c, reprise après l'audit de Fable (``fiches/10b-c-audit-fable.md`` du 30/11) : D1, D2, D3 et les mineurs m1 à m3.

Sans modèle ni tiers : la vraie porte, la vraie base, la prise d'essai. Chaque test rejoue le scénario de l'audit, avec de fausses données.

| Défaut | Test | Ce qu'il prouve |
|---|---|---|
| D1 | ``test_deux_changements_de_suite_une_seule_commande_vivante`` | deux changements d'appels différents, un 4e appel : la recherche rend UNE commande (la vivante), jamais « deux T1 » |
| D1 | ``test_changer_puis_annuler_une_seule_commande_rendue`` | changer puis annuler dans le même appel, puis rappel : une seule commande rendue, annulée |
| D1 | ``test_deux_appels_qui_changent_ensemble_une_seule_commande_rendue`` | deux appels changent la même commande en même temps, puis rappel : une seule commande rendue |
| D2 | ``test_le_client_se_ravise_rien_ne_part`` | « une regina… non, finalement pas de regina » : rien en caisse, aucune annulation, l'ancienne garde son statut |
| D3 | ``test_annulez_tout_puis_gardez_la_garde_l_ajout`` | « ajoutez une regina », « annulez tout », « oui », « non, gardez-la » : la commande gardée a la regina, un seul ticket |
| Pierre 4 | ``test_ticket_de_secours_sort_quand_la_caisse_echoue`` | ticket en file, commande ``echec`` ou ``refusee`` : servi ; ``annulee`` : rien |
| m1 | ``test_annulation_demandee_ni_sms_ni_commande_creee`` | commande dont l'annulation est demandée par un autre appel : aucun ``commande.creee``, aucun SMS |
| m2 | ``test_annulation_et_changement_en_meme_temps_laissent_une_trace`` | l'annulation d'un appel et le changement d'un autre : le restaurant est alerté, une seule fois |
| m3 | ``test_gardez_la_commande_plus_rechargeable_le_dit`` | « gardez-la » alors que la commande n'est plus rechargeable : le fait est rendu au modèle |
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from api.db.bases_clients import restauration_liaison as liaison_db
from api.services.actions_communes import conversation as CONV
from api.services.commande import contrat as K
from api.services.commande import registre as RQ
from api.services.restauration.appel_et_memoire import flux
from api.services.restauration.envois_et_sms import envois
from api.services.restauration.envois_et_sms import sms_restauration as sms_resto
from api.services.restauration.envois_et_sms.sms_restauration import Envoi
from api.tests.mark.partie_1.porte_essai import ORGANISATION_D_ESSAI, Essai
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import (
    CASE_ANNULER,
    REGINA,
    faits,
    ligne,
    lignes_de_l_appel,
    premiere_commande,
    retrouver,
    second_appel,
    un_fait,
)
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")

CASE_GARDER = K.CASE_GARDER


def _alertes(monkeypatch) -> list[tuple[str, str]]:
    """Les messages de secours au restaurant (le mail de ``notifier``), recueillis."""
    from api.services.apres_appel import notification

    vues: list[tuple[str, str]] = []

    async def notifier(_organisation, sujet, texte, *, portee: str = "tous"):  # A-3 : le secours dit sa portée (décor)
        vues.append((sujet, texte))

    monkeypatch.setattr(notification, "notifier", notifier)
    return vues


async def _oui(e: Essai) -> dict[str, Any]:
    q = CONV.question_de(e.p)
    assert q is not None and q.get("type") == RQ.TYPE_ANNULATION, e.retours[-1]
    return await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})


async def _un_changement(e1: Essai, parole: str = "et une regina normale en plus") -> tuple[Essai, str]:
    """Un appel du même téléphone retrouve la commande vivante et la change ; rend (l'appel, le numéro de sa neuve)."""
    e = await second_appel(e1)
    await retrouver(e)
    await e.tour(parole, ajouter=[REGINA])
    return e, str((await lignes_de_l_appel(e))[0]["numero"])


def _commande_rendue(r: dict[str, Any]) -> dict[str, Any]:
    """La commande que la recherche rend : UNE seule (``OK``), jamais deux candidates pour un même numéro court (``AMBIGU``)."""
    rendu = next(x for x in r["resultats"] if x.get("operation") == K.CASE_RETROUVER)
    assert rendu["statut_du_module"] == "OK", r
    return rendu["faits"]["commande"]


# --------------------------------------------------------------------------- D1


async def test_deux_changements_de_suite_une_seule_commande_vivante(essai_de):
    """Client « Rajoutez un coca. » au 4e appel / avant : « j'ai deux commandes T1, laquelle ? » (l'originale, annulée, ressortait) / après : la commande vivante change."""
    e1, ancienne, court = await premiere_commande(essai_de)
    e2, n1 = await _un_changement(e1)
    await e2.finir_l_appel()
    e3 = await second_appel(e1)
    await retrouver(e3)
    assert str(e3.p["enregistree"]["numero"]) == n1
    await e3.tour("encore une regina", ajouter=[REGINA])
    n2 = str((await lignes_de_l_appel(e3))[0]["numero"])
    await e3.finir_l_appel()
    assert (await ligne(e3, ancienne))["statut"] == "annulee" and (await ligne(e3, n1))["statut"] == "annulee"

    e4 = await second_appel(e1)
    r = await retrouver(e4)
    _commande_rendue(r)  # une famille, une commande
    assert str(e4.p["enregistree"]["numero"]) == n2 and e4.p["enregistree"]["numero_court"] == court
    await e4.tour("rajoutez une regina", ajouter=[REGINA])
    assert [str(n["remplace"]) for n in await lignes_de_l_appel(e4)] == [n2]  # la vivante change, jamais une commande neuve à côté


async def test_changer_puis_annuler_une_seule_commande_rendue(essai_de):
    """Client « Ajoutez une regina. » / « Non, annulez tout. » « Oui. » puis, plus tard, il rappelle : une seule commande, annulée (jamais deux T1 annulées)."""
    e1, ancienne, court = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await retrouver(e2)
    await e2.tour("et une regina normale en plus", ajouter=[REGINA])
    await e2.tour("non, annulez tout", **{CASE_ANNULER: True})
    await _oui(e2)
    await e2.finir_l_appel()
    assert (await ligne(e2, ancienne))["statut"] == "annulee"

    e3 = await second_appel(e1)
    r = await retrouver(e3)
    assert _commande_rendue(r)["numero_court"] == court, r


async def test_deux_appels_qui_changent_ensemble_une_seule_commande_rendue(essai_de):
    """Deux appels du même foyer changent T1 en même temps ; le premier finit, le second finit : au rappel, une seule commande est rendue."""
    e1, _, _ = await premiere_commande(essai_de)
    e2, _ = await _un_changement(e1)
    e3, _ = await _un_changement(e1, "et une margherita normale en plus")
    await e2.finir_l_appel()
    await e3.finir_l_appel()
    e4 = await second_appel(e1)
    r = await retrouver(e4)
    _commande_rendue(r)


# --------------------------------------------------------------------------- D2


async def test_le_client_se_ravise_rien_ne_part(essai_de):
    """Client « Rajoutez une regina. … Non, finalement pas de regina. » / avant : une commande neuve identique part en caisse, puis l'ancienne est annulée / après : rien
    ne part, rien ne s'annule, l'ancienne garde son statut."""
    e1, ancienne, _ = await premiere_commande(essai_de)
    avant = (await ligne(e1, ancienne))["statut"]
    envois_avant = len(e1.source.prise.recues)
    e2, neuve = await _un_changement(e1)
    regina = next(l["n"] for l in e2.p["lignes"] if "regina" in l["nom"].lower())
    await e2.tour("non, finalement pas de regina", retirer_article=[regina])
    # note de Pierre du 30/11 (point 12) : la commande redevient celle d'origine, à son prix, rien rechiffré ; la neuve écrite pour rien est annulée tout de suite
    assert e2.p["enregistree"]["numero"] == ancienne == e2.p["enregistree"]["remplace"], e2.p["enregistree"]
    assert e2.p["enregistree"]["total"] == (await ligne(e2, ancienne))["total"]
    assert (await ligne(e2, neuve))["statut"] == "annulee"
    await e2.finir_l_appel()
    assert len(e2.source.prise.recues) == envois_avant, e2.source.prise.recues  # aucun ticket de plus
    assert e2.source.prise.annulees == []  # aucune annulation de l'ancienne
    assert (await ligne(e2, ancienne))["statut"] == avant
    assert (await ligne(e2, neuve))["statut"] == "annulee"  # la neuve identique n'est jamais partie

    e3 = await second_appel(e1)
    await retrouver(e3)
    assert str(e3.p["enregistree"]["numero"]) == ancienne  # la commande à retrouver reste l'ancienne


# --------------------------------------------------------------------------- D3


async def test_annulez_tout_puis_gardez_la_garde_l_ajout(essai_de):
    """Client « Ajoutez une regina. » / « Non, annulez tout. » « Oui. » / « Non, finalement gardez-la. » / avant : la commande gardée est la margherita seule, la regina
    confirmée est perdue sans que personne le sache / après : margherita et regina, un seul ticket de plus."""
    e1, ancienne, court = await premiere_commande(essai_de)
    envois_avant = len(e1.source.prise.recues)
    e2, neuve = await _un_changement(e1)
    await e2.tour("non, annulez tout", **{CASE_ANNULER: True})
    await _oui(e2)
    r = await e2.tour("non, finalement gardez-la", **{CASE_GARDER: True})
    assert un_fait(r, "annulation_retiree") is True, r
    assert (await ligne(e2, ancienne))["annulation_demandee_par"] is None
    assert e2.p["enregistree"]["numero_court"] == court
    assert sorted(l["nom"] for l in e2.p["lignes"]) == sorted(["Margherita Normale", "Regina Normale"]), e2.p["lignes"]
    await e2.finir_l_appel()
    parties = e2.source.prise.recues[envois_avant:]
    assert [str(c["numero"]) for c in parties] == [neuve], parties
    assert sorted(l["code_caisse"] for l in parties[0]["lignes"]) == ["PIZ-MARGHERITA-NORMALE", "PIZ-REGINA-NORMALE"], parties[0]["lignes"]
    assert (await ligne(e2, ancienne))["statut"] == "annulee"
    assert [x["statut"] for x in await lignes_de_l_appel(e2)] == ["nouvelle"] or (await ligne(e2, neuve))["statut"] != "annulee"


# --------------------------------------------------------------------------- m1, m2, m3


@pytest.fixture
def evenements(monkeypatch):
    """Le flux du portail (``commande.creee``) et les SMS de l'établissement, enregistrés : jamais un tiers appelé."""
    vus: dict[str, list] = {"flux": [], "sms": []}

    async def emettre(organisation, etablissement, type_, donnees, **_k):
        vus["flux"].append((type_, donnees))

    async def sms(organization_id, destinataire, modele, fiche, cle_unique):
        vus["sms"].append(cle_unique)
        return Envoi.PARTI

    monkeypatch.setattr(flux, "emettre", emettre)
    monkeypatch.setattr(sms_resto, "envoyer_un_sms", sms)
    return vus


async def test_annulation_demandee_ni_sms_ni_commande_creee(essai_de, evenements):
    """L'appel 1 est encore en ligne, un autre appel annule sa commande (« oui ») ; l'appel 1 finit : avant, le portail voyait une commande créée et le client recevait
    son SMS de confirmation / après : ni l'un ni l'autre (la commande est annulée par l'autre appel)."""
    e1, numero, _ = await premiere_commande(essai_de, envoyer=False)
    e1.ctx.organization_id = ORGANISATION_D_ESSAI
    await e1.monde.c.execute(
        "INSERT INTO mark.resto_envoi (site_id, type, declencheur, texte, actif) VALUES ($1, 'sms', $2, 'Merci {{prenom}} : {{numero_court}}', true)",
        e1.monde.a, envois.COMMANDE_ENREGISTREE)
    assert await liaison_db.demander_l_annulation(e1.monde.c, e1.monde.a, numero, "appel-d-un-autre")
    await e1.finir_l_appel()
    assert [t for t, _ in evenements["flux"] if t == "commande.creee"] == [] and evenements["sms"] == []
    assert e1.source.prise.recues == []  # rien ne part en caisse non plus


async def test_annulation_et_changement_en_meme_temps_laissent_une_trace(essai_de, monkeypatch):
    """Un appel dit « oui » à l'annulation de T1 ; un autre la change avant la fin du premier : le changement part, l'annulation ne disparaît pas sans trace : le
    restaurant est alerté, une seule fois."""
    alertes = _alertes(monkeypatch)
    e1, ancienne, court = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await retrouver(e2)
    await e2.tour("annulez-la", **{CASE_ANNULER: True})
    await _oui(e2)
    e3, neuve = await _un_changement(e1)
    await e3.finir_l_appel()
    assert len(alertes) == 1 and court in alertes[0][0] + alertes[0][1], alertes
    await e2.finir_l_appel()
    assert len(alertes) == 1, alertes
    assert (await ligne(e2, neuve))["statut"] != "annulee"


async def test_gardez_la_commande_plus_rechargeable_le_dit(essai_de):
    """« Finalement, gardez-la » alors que la commande a été remise entre-temps : la marque est retirée, mais elle ne se recharge plus ; le modèle le sait (il ne dit pas
    qu'il peut encore la changer)."""
    e1, ancienne, _ = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await retrouver(e2)
    await e2.tour("annulez-la", **{CASE_ANNULER: True})
    await _oui(e2)
    await e2.monde.c.execute("DELETE FROM mark.resto_commande_ligne WHERE numero = $1", uuid.UUID(ancienne))  # plus rien à recharger
    r = await e2.tour("non, finalement gardez-la", **{CASE_GARDER: True})
    assert un_fait(r, "annulation_retiree") is True and un_fait(r, "commande_rechargee") is False, r


# --------------------------------------------------------------------------- note de Pierre du 30/11 (second audit), point 4


@pytest.mark.parametrize("statut, servi", [("echec", True), ("refusee", True), ("annulee", False)])
async def test_ticket_de_secours_sort_quand_la_caisse_echoue(essai_de, statut, servi):
    """Le ticket de secours se crée juste après le passage à ``echec`` : il doit sortir (et l'alerte « non imprimé » le suivre) ; seule une commande ``annulee`` n'imprime rien."""
    from api.services.restauration.caisse.prises import ticket as TICKET
    from api.services.restauration.caisse.prises.imprimante_cloudprnt import donner_le_ticket

    e1, numero, _ = await premiere_commande(essai_de)
    c, site = e1.monde.c, e1.monde.a
    assert await liaison_db.creer_le_ticket(c, site, numero)
    await c.execute("UPDATE mark.resto_commande SET statut = $2 WHERE numero = $1", uuid.UUID(numero), statut)
    assert (await liaison_db.ticket_a_imprimer(c, site) == numero) is servi
    assert (numero in [t["numero"] for t in await liaison_db.tickets_non_imprimes(c, site, 0)]) is servi
    corps = await donner_le_ticket(c, ORGANISATION_D_ESSAI, {"site_id": site}, TICKET.MEDIAS[0], numero)
    assert (corps is not None) is servi
