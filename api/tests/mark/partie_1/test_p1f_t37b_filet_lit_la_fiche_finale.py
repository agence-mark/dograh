"""[.mark] T37 reprise (et T39) : le filet du rattrapage relit la fiche finale de l'appel et applique la règle de la fin d'appel.

Client « Annulez ma commande. » / « Oui. » pendant une panne de la base du client ; l'agent dit « c'est annulé » ; la panne dure jusqu'à la fin de l'appel (la ligne reste
``retenue``) ; le filet passe plus tard. La fiche finale est écrite dans la base principale, qui n'est pas celle du client : le filet la relit. Commande non accordée sous ce
numéro : rien ne part, le restaurant est alerté une fois, la ligne passe à ``annulee``. Fiche absente : la règle d'avant (la marque, puis l'envoi).

| Test | Ce qu'il prouve |
|---|---|
| F1 | panne sur la marque au « oui », encore là à la fin, puis filet : caisse 0, ligne ``annulee``, une alerte ; rejoué : rien de plus |
| F2 | le client annule, panne sur le statut (marque posée), encore là à la fin, puis filet : fait ``commande_annulee``, caisse 0, une alerte |
| F3 | fiche finale accordée sous ce numéro, fin d'appel en panne : le filet l'envoie une fois, sans alerte |
"""

from __future__ import annotations

import json

from api.db import db_client
from api.db.bases_clients import connexion, restauration
from api.db.bases_clients import restauration_liaison as liaison_db
from api.services.actions_communes import conversation as CONV
from api.services.commande import panier as P
from api.tests.mark.partie_1 import aides_de_la_commande as AC
import pytest
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")

ORGANISATION = 7


async def _lignes(e) -> list[tuple[str, str]]:
    return [(r["numero"], r["statut"]) for r in await e.monde.c.fetch("SELECT numero::text AS numero, statut FROM mark.resto_commande WHERE appel_id = $1", str(e.ctx.run_id))]


async def _enregistree(essai_de):
    e, _ = await AC.jusqu_a_la_confirmation(essai_de)
    return e, str(e.p["enregistree"]["numero"])


async def _oui_a_l_annulation_pendant_la_panne(e, monkeypatch, cible, nom: str) -> dict:
    """« Annulez ma commande. » / « Oui. » pendant que ``cible.nom`` lève ; la base revient ensuite."""
    await e.tour("annulez ma commande", annuler_une_commande_enregistree=True)
    q = CONV.question_de(e.p)
    original = getattr(cible, nom)

    async def en_panne(*args, **kwargs):
        raise ConnectionError("base indisponible")

    monkeypatch.setattr(cible, nom, en_panne)
    try:
        return await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    finally:
        monkeypatch.setattr(cible, nom, original)


async def _fin_d_appel_en_panne(e, monkeypatch) -> None:
    """La panne dure jusqu'à la fin de l'appel : la connexion à la base du client lève pendant la fin d'appel, puis revient."""
    original = connexion.connecter

    async def en_panne(*args, **kwargs):
        raise ConnectionError("base indisponible")

    monkeypatch.setattr(connexion, "connecter", en_panne)
    try:
        await e.finir_l_appel()
    finally:
        monkeypatch.setattr(connexion, "connecter", original)


def _la_base_principale(monkeypatch, e, fiche: dict | None) -> None:
    """La base principale telle que le filet la lit : l'appel est noté terminé ; sa fiche finale n'est rendue que pour l'organisation de l'appel, et seulement si le filet la demande."""
    finale = json.loads(json.dumps(fiche[P.CLE], default=str)) if fiche is not None else None  # la base rend ``gathered_context[cle]`` : le panier de la fiche

    async def plusieurs(run_ids, *, organization_id=None, cle_de_la_fiche=None):
        lignes = [(i, True, "twilio") for i in run_ids if i == int(e.ctx.run_id)]
        if cle_de_la_fiche is None or organization_id is None:
            return lignes
        return [(i, fini, mode, finale if organization_id == ORGANISATION else None) for i, fini, mode in lignes]

    monkeypatch.setattr(db_client, "get_workflow_runs_completion", plusieurs, raising=False)


async def _le_filet(e, alertes: list) -> None:
    """Le filet joué sur la ligne de l'appel, vieillie de 60 minutes ; les alertes au restaurant sont recueillies."""
    from api.db.bases_clients.restauration_commun import maintenant
    from api.services.restauration.caisse import rattrapage
    from api.services.restauration.caisse.prises.prise import poser_prise_de_test

    await e.monde.c.execute("UPDATE mark.resto_commande SET maj_le = $2::timestamptz - interval '60 minutes', accord_donne_le = $2::timestamptz - interval '60 minutes' WHERE appel_id = $1",
                            str(e.ctx.run_id), await maintenant(e.monde.c))
    await e.monde.c.execute("INSERT INTO mark.resto_liaison (site_id, prise) VALUES ($1, 'test') ON CONFLICT (site_id) DO NOTHING", e.monde.a)

    async def secours(_organisation, sujet, texte):
        alertes.append((sujet, texte))

    poser_prise_de_test(e.source.prise)
    try:
        await rattrapage.rattrapage_des_envois(bases=[(ORGANISATION, e.monde.base)], secours=secours)
    finally:
        poser_prise_de_test(None)


async def test_f1_panne_encore_la_a_la_fin_puis_filet_rien_ne_part(essai_de, monkeypatch):
    """Client « Oui, annulez. » / la base tombe / « C'est annulé. » / le client raccroche, la panne dure / avant : le filet envoyait la commande à la cuisine sans alerte ; après : rien ne part,
    la ligne est annulée, le restaurant est prévenu une fois."""
    e, numero = await _enregistree(essai_de)
    await _oui_a_l_annulation_pendant_la_panne(e, monkeypatch, liaison_db, "marquer_l_accord_retire")
    await _fin_d_appel_en_panne(e, monkeypatch)
    assert await _lignes(e) == [(numero, "retenue")], await _lignes(e)  # la panne a tout laissé : c'est le cas du filet
    _la_base_principale(monkeypatch, e, e.fiche_de_l_appel)
    alertes: list = []
    await _le_filet(e, alertes)
    assert e.source.prise.recues == [] and await _lignes(e) == [(numero, "annulee")], (e.source.prise.recues, await _lignes(e))
    assert len(alertes) == 1, alertes
    await _le_filet(e, alertes)  # rejoué : rien de plus
    assert e.source.prise.recues == [] and len(alertes) == 1, (e.source.prise.recues, alertes)


async def test_f2_panne_sur_le_statut_quand_le_client_annule(essai_de, monkeypatch):
    """Client « Annulez » / « Oui » / la marque est posée, le changement de statut tombe, la panne dure : le modèle a reçu ``commande_annulee`` ; le filet n'envoie rien et alerte une fois."""
    e, numero = await _enregistree(essai_de)
    numero_court = e.p["enregistree"]["numero_court"]
    r = await _oui_a_l_annulation_pendant_la_panne(e, monkeypatch, restauration, "changer_statut")
    assert any(x.get("faits", {}).get("commande_annulee") == numero_court for x in r["resultats"] if x.get("statut_du_module") == "OK"), r["resultats"]
    await _fin_d_appel_en_panne(e, monkeypatch)
    _la_base_principale(monkeypatch, e, e.fiche_de_l_appel)
    alertes: list = []
    await _le_filet(e, alertes)
    assert e.source.prise.recues == [] and await _lignes(e) == [(numero, "annulee")], (e.source.prise.recues, await _lignes(e))
    # Clôture lot 1, décision CMD-4 (Evan et Pierre, 02/12 ; changement d'attendu autorisé par Pierre le 02/12) : une annulation confirmée n'alerte personne (P3). Avant : une alerte.
    assert alertes == [], alertes
    assert await e.monde.c.fetchval("SELECT cause_annulation FROM mark.resto_commande WHERE numero = $1::uuid", numero) == "client"  # clôture lot 1 (CMD-10, reprise de Pierre 02/12)


async def test_f3_fiche_accordee_le_filet_l_envoie(essai_de, monkeypatch):
    """Client « Oui, c'est bon. » / la fin d'appel tombe en panne / la fiche finale dit « enregistrée » sous ce numéro : le filet l'envoie, une fois, sans alerte."""
    e, numero = await _enregistree(essai_de)
    await _fin_d_appel_en_panne(e, monkeypatch)
    assert await _lignes(e) == [(numero, "retenue")], await _lignes(e)
    _la_base_principale(monkeypatch, e, e.fiche_de_l_appel)
    alertes: list = []
    await _le_filet(e, alertes)
    assert [str(x["numero"]) for x in e.source.prise.recues] == [numero] and await _lignes(e) == [(numero, "acceptee")], (e.source.prise.recues, await _lignes(e))
    assert alertes == [], alertes
