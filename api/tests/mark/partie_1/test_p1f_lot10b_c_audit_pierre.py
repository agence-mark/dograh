"""[.mark] Tranche 10B-c, reprise après l'audit de Pierre (note du 30/11, ``propositions-pierre/2026-11-30-note-audit-10b-c.md``) : points 1, 2, 3, 4, 5, 7 et 12.

Sans modèle ni tiers : la vraie porte, la vraie base, la prise d'essai. Chaque test rejoue le scénario de panne de la note, avec de fausses données.

| Point | Test | Ce qu'il prouve |
|---|---|---|
| 1 | ``test_allergie_en_rappelant_ne_touche_pas_la_commande_reprise`` | allergie dite sur la commande reprise : statut inchangé, rien en caisse ; au nouveau « oui », la neuve la remplace, un envoi |
| 2 | ``test_coupure_apres_l_envoi_de_la_neuve_le_filet_retire_l_ancienne`` | exception juste après l'envoi de la neuve : le filet retire l'ancienne, une fois |
| 2 | ``test_retrait_refuse_de_l_ancienne_alerte_une_fois`` | l'ancienne n'est plus annulable quand le filet la retire : une alerte, une seule |
| 3 | ``test_coupure_entre_les_deux_statuts_la_neuve_part`` | exception entre l'annulation de l'ancienne jamais partie et l'accord de la neuve : rien n'est écrit, le filet envoie la neuve |
| 4 | ``test_deux_changements_de_suite_heritent_de_la_racine`` | N1 (retenue, remplace L12) changée par un autre appel : N2 remplace L12, N1 annulée ; L12 retirée une fois, N1 jamais envoyée |
| 4 | ``test_annulation_d_une_neuve_pas_partie_vise_la_racine`` | N1 (retenue, remplace L12) annulée par un autre appel : L12 retirée une fois, N1 jamais envoyée |
| 5 | ``test_annulation_perdue_base_coupee_au_oui_et_a_la_fin`` | base coupée au « oui » et à la fin : le filet relit la fiche finale et pose la marque ; commande déjà remise : une alerte, une seule |
| 7 | ``test_panne_au_rechargement_la_recherche_reste_offerte`` | panne au rechargement : la commande n'est pas « visée », la recherche suivante reprend la commande et l'ajout est un changement |
| 12 | ``test_plus_annulable_au_oui_rien_n_est_dit_annule`` | commande remise entre la recherche et le « oui » : jamais « annulation notée », le fait ``annulation_impossible`` |
| 12 | ``test_finalement_gardez_la`` | « oui » puis « gardez-la » : la marque est retirée, à la fin de l'appel la commande reste |
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from api.db.bases_clients import restauration_liaison as liaison_db
from api.services.actions_communes import conversation as CONV
from api.services.commande import contrat as K
from api.services.commande import registre as RQ
from api.services.restauration.appel_et_memoire import memoire_de_l_appel as MEMOIRE
from api.services.restauration.caisse import envoi_a_la_fin as FIN
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import (
    CASE_ANNULER,
    REGINA,
    alertes_de_la_raison,
    changer,
    faits,
    faits_du_changement,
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

CASE_GARDER = "garder_la_commande"
MEGA = {"article": "margherita", "quantite": 1, "variante": "Mega"}


def _alertes(monkeypatch) -> list[tuple[str, str]]:
    """Les messages de secours au restaurant (le mail de ``notifier``), recueillis."""
    from api.services.apres_appel import notification

    vues: list[tuple[str, str]] = []

    async def notifier(_organisation, sujet, texte, *, portee: str = "tous"):  # A-3 : le secours dit sa portée (décor)
        vues.append((sujet, texte))

    monkeypatch.setattr(notification, "notifier", notifier)
    return vues


async def _le_filet(e, *appels: Any, a_poser: list[MEMOIRE.AnnulationAPoser] | None = None) -> None:
    """Le filet du rattrapage : les appels nommés (``e`` et ``appels``) sont notés terminés sans fiche finale, leurs lignes vieilles d'une heure ; ``a_poser`` : les
    annulations restées à poser que la base principale rend (fiches finales d'appels finis)."""
    from api.db.bases_clients.restauration_commun import maintenant
    from api.services.restauration.caisse import rattrapage
    from api.services.restauration.caisse.prises.prise import poser_prise_de_test

    finis = {str(x.ctx.run_id) for x in (e, *appels)}
    await e.monde.c.execute("UPDATE mark.resto_commande SET maj_le = $2::timestamptz - interval '60 minutes', accord_donne_le = $2::timestamptz - interval '60 minutes', "
                            "annulation_demandee_le = $2::timestamptz - interval '60 minutes' WHERE site_id = $1", e.monde.a, await maintenant(e.monde.c))
    await e.monde.c.execute("INSERT INTO mark.resto_liaison (site_id, prise) VALUES ($1, 'test') ON CONFLICT (site_id) DO NOTHING", e.monde.a)

    async def etats_des_appels(cles: list[str], organization_id: int) -> dict:
        return {c: MEMOIRE.EtatDeLAppel(termine=True, au_clavier=False) for c in cles if c in finis}

    async def annulations_a_poser(organization_id: int, depuis) -> list[MEMOIRE.AnnulationAPoser]:
        return list(a_poser or [])

    lectures: dict[str, Any] = {"etats_des_appels": etats_des_appels}
    if a_poser is not None:
        lectures["annulations_a_poser"] = annulations_a_poser
    poser_prise_de_test(e.source.prise)
    try:
        await rattrapage.rattrapage_des_envois(bases=[(7, e.monde.base)], **lectures)  # le secours par défaut : les alertes passent par ``notifier`` (``_alertes``)
    finally:
        poser_prise_de_test(None)


def _recues(e, numero: str) -> list[dict]:
    return [c for c in e.source.prise.recues if str(c["numero"]) == numero]


async def _oui(e, **plus):
    q = CONV.question_de(e.p)
    assert q is not None and q.get("type") == RQ.TYPE_ANNULATION, e.retours[-1]
    return await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"}, **plus)


# --------------------------------------------------------------------------- point 1


async def test_allergie_en_rappelant_ne_touche_pas_la_commande_reprise(essai_de):
    """Client « Je rappelle pour ma commande, c'est Karim, ma fille est allergique aux noix. » / avant : L12 annulée pendant l'appel, sans « oui » / après : L12 reste en
    caisse ; au nouveau « oui », la commande changée la remplace (l'allergie y est), un seul envoi."""
    e1, ancienne, court = await premiere_commande(essai_de)
    statut = (await ligne(e1, ancienne))["statut"]
    e2 = await second_appel(e1)
    await retrouver(e2)

    async def rattraper(delai: float) -> bool:
        e2.fiche_de_l_appel["allergie"] = "noix"
        return True

    e2.ctx.rattraper = rattraper
    await e2.tour("ma fille est allergique aux noix")  # le greffier la note ; la fiche ne change rien d'autre
    pendant = await ligne(e2, ancienne)
    assert pendant["statut"] == statut and pendant["accord_retire_le"] is None, pendant  # rien n'a touché L12
    assert e2.source.prise.annulees == [] and await lignes_de_l_appel(e2) == []

    await AC.jusqu_a_l_enregistrement(e2)  # la relecture repart, le « oui » est redonné
    neuve = await lignes_de_l_appel(e2)
    assert [(str(n["remplace"]), n["numero_court"]) for n in neuve] == [(ancienne, court)], neuve
    await e2.finir_l_appel()
    assert len(_recues(e2, str(neuve[0]["numero"]))) == 1
    assert (await ligne(e2, ancienne))["statut"] == "annulee" and e2.source.prise.annulees == [ancienne]


# --------------------------------------------------------------------------- point 2


async def _neuve_partie_ancienne_laissee(essai_de, monkeypatch) -> tuple[Any, str, str, str]:
    """L12 en caisse, changée ; la fin de l'appel envoie la neuve, puis le serveur coupe avant le retrait de L12 (``annuler_en_caisse`` lève)."""
    from api.services.restauration.caisse import envoi_caisse

    e1, ancienne, court = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await changer(e2)
    vrai = envoi_caisse.annuler_en_caisse

    async def coupure(*_a, **_k):
        raise ConnectionError("serveur coupé")

    monkeypatch.setattr(envoi_caisse, "annuler_en_caisse", coupure)
    await e2.finir_l_appel()
    monkeypatch.setattr(envoi_caisse, "annuler_en_caisse", vrai)
    neuve = str((await lignes_de_l_appel(e2))[0]["numero"])
    assert len(_recues(e2, neuve)) == 1 and (await ligne(e2, ancienne))["statut"] != "annulee"
    return e2, ancienne, court, neuve


async def test_coupure_apres_l_envoi_de_la_neuve_le_filet_retire_l_ancienne(essai_de, monkeypatch):
    e2, ancienne, _, neuve = await _neuve_partie_ancienne_laissee(essai_de, monkeypatch)
    for _ in range(2):
        await _le_filet(e2)
    assert (await ligne(e2, ancienne))["statut"] == "annulee"
    assert e2.source.prise.annulees == [ancienne] and len(_recues(e2, neuve)) == 1


async def test_retrait_refuse_de_l_ancienne_alerte_une_fois(essai_de, monkeypatch):
    alertes = _alertes(monkeypatch)
    e2, ancienne, court, _ = await _neuve_partie_ancienne_laissee(essai_de, monkeypatch)
    await e2.monde.c.execute("UPDATE mark.resto_commande SET statut = 'terminee' WHERE numero = $1", uuid.UUID(ancienne))  # remise entre-temps : plus annulable
    for _ in range(2):
        await _le_filet(e2)
    assert e2.source.prise.annulees == []
    vues = alertes_de_la_raison(alertes, "retirer_l_ancien_ticket", court)
    assert len(vues) == 1, alertes


# --------------------------------------------------------------------------- point 3


async def test_coupure_entre_les_deux_statuts_la_neuve_part(essai_de, monkeypatch):
    from api.db.bases_clients import restauration, restauration_commande

    alertes = _alertes(monkeypatch)
    e1, ancienne, _ = await premiere_commande(essai_de, envoyer=False)
    await e1.monde.c.execute("UPDATE mark.resto_commande SET statut = 'nouvelle', dernier_essai_le = now() WHERE numero = $1", uuid.UUID(ancienne))  # partie de l'appel, jamais tentée décor (clôture lot 1) : l'horloge que le statut exige (063)
    e2 = await second_appel(e1)
    await changer(e2)
    neuve = str((await lignes_de_l_appel(e2))[0]["numero"])
    vrai = restauration_commande.changer_statut

    async def coupure(connexion, etablissement_id, numero, de, vers, source):
        if str(numero) == neuve and (de, vers) == ("retenue", "nouvelle"):
            raise ConnectionError("serveur coupé")
        return await vrai(connexion, etablissement_id, numero, de, vers, source)

    for module in (restauration, restauration_commande):
        monkeypatch.setattr(module, "changer_statut", coupure)
    await e2.finir_l_appel()
    for module in (restauration, restauration_commande):
        monkeypatch.setattr(module, "changer_statut", vrai)
    assert (await ligne(e2, ancienne))["statut"] == "nouvelle" and (await ligne(e2, neuve))["statut"] == "retenue"  # tout ou rien

    await _le_filet(e2)
    assert len(_recues(e2, neuve)) == 1 and _recues(e2, ancienne) == []
    assert (await ligne(e2, ancienne))["statut"] == "annulee" and alertes == []


# --------------------------------------------------------------------------- point 4


async def _premiere_neuve_plantee(essai_de) -> tuple[Any, Any, str, str]:
    """L12 en caisse ; un appel la change (N1 ``retenue``, remplace L12) puis plante sans sa fin ; un autre appel retrouve N1."""
    e1, ancienne, _ = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await changer(e2)
    n1 = str((await lignes_de_l_appel(e2))[0]["numero"])
    e3 = await second_appel(e1)
    r = await retrouver(e3)
    assert str(faits(r, K.CASE_RETROUVER).get("numero_court")) and str(e3.p["enregistree"]["numero"]) == n1, r
    return e2, e3, ancienne, n1


async def test_deux_changements_de_suite_heritent_de_la_racine(essai_de):
    e2, e3, ancienne, n1 = await _premiere_neuve_plantee(essai_de)
    await e3.tour("et une margherita mega aussi", ajouter=[MEGA])
    n2 = await lignes_de_l_appel(e3)
    assert [str(n["remplace"]) for n in n2] == [ancienne], n2  # la racine, jamais N1
    assert (await ligne(e3, n1))["statut"] == "annulee"
    await e3.finir_l_appel()
    await _le_filet(e3, e2)
    assert len(_recues(e3, str(n2[0]["numero"]))) == 1 and _recues(e3, n1) == []
    assert e3.source.prise.annulees == [ancienne] and (await ligne(e3, ancienne))["statut"] == "annulee"


async def test_annulation_d_une_neuve_pas_partie_vise_la_racine(essai_de):
    e2, e3, ancienne, n1 = await _premiere_neuve_plantee(essai_de)
    await e3.tour("j'annule ma commande", **{CASE_ANNULER: True})
    await _oui(e3)
    assert (await ligne(e3, ancienne))["annulation_demandee_par"] == str(e3.ctx.run_id)
    await e3.finir_l_appel()
    await _le_filet(e3, e2)
    assert e3.source.prise.annulees == [ancienne] and (await ligne(e3, ancienne))["statut"] == "annulee"
    assert (await ligne(e3, n1))["statut"] == "annulee" and _recues(e3, n1) == []


# --------------------------------------------------------------------------- point 5


@pytest.mark.parametrize("cas", ["en_caisse", "deja_remise"])
async def test_annulation_perdue_base_coupee_au_oui_et_a_la_fin(essai_de, monkeypatch, cas):
    from api.db.bases_clients import connexion as base_client
    from api.services.commande.moteur import changement as CH

    alertes = _alertes(monkeypatch)
    e1, ancienne, court = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await retrouver(e2)
    await e2.tour("j'annule ma commande", **{CASE_ANNULER: True})
    vraie_demande, vraie_connexion = liaison_db.demander_l_annulation, base_client.connecter

    async def coupure(*_a, **_k):
        raise ConnectionError("base indisponible")

    monkeypatch.setattr(liaison_db, "demander_l_annulation", coupure)
    await _oui(e2)
    monkeypatch.setattr(liaison_db, "demander_l_annulation", vraie_demande)
    assert e2.p[CH.CLE_ANNULATION_DEMANDEE_A_REFAIRE] == ancienne
    monkeypatch.setattr(base_client, "connecter", coupure)
    await e2.finir_l_appel()  # la fin ne joint pas la base : rien n'est posé
    monkeypatch.setattr(base_client, "connecter", vraie_connexion)
    assert (await ligne(e2, ancienne))["annulation_demandee_par"] is None
    if cas == "deja_remise":
        await e2.monde.c.execute("UPDATE mark.resto_commande SET statut = 'terminee' WHERE numero = $1", uuid.UUID(ancienne))

    a_poser = [MEMOIRE.AnnulationAPoser(appel_id=str(e2.ctx.run_id), numero=ancienne, etat=MEMOIRE.EtatDeLAppel(termine=True, au_clavier=False))]
    for _ in range(2):
        await _le_filet(e2, a_poser=a_poser)
    if cas == "en_caisse":
        assert (await ligne(e2, ancienne))["statut"] == "annulee" and e2.source.prise.annulees == [ancienne]
    else:
        assert e2.source.prise.annulees == []
        assert len(alertes_de_la_raison(alertes, FIN.RAISON_PRETE_ANNULEE, court)) == 1, alertes


async def test_demande_retentee_refusee_parce_que_remise_alerte_a_la_fin(essai_de, monkeypatch):
    """Audit de la grille (retour ignoré, suite du point 5) : base coupée au « oui », la commande est remise avant la retente du tour suivant / avant : la retente refusée
    oubliait le numéro, le client avait entendu « c'est noté » et personne n'était prévenu / après : la fin de l'appel alerte le restaurant une fois."""
    alertes = _alertes(monkeypatch)
    e1, ancienne, court = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await retrouver(e2)
    await e2.tour("j'annule ma commande", **{CASE_ANNULER: True})
    vraie_demande = liaison_db.demander_l_annulation

    async def coupure(*_a, **_k):
        raise ConnectionError("base indisponible")

    monkeypatch.setattr(liaison_db, "demander_l_annulation", coupure)
    await _oui(e2)
    monkeypatch.setattr(liaison_db, "demander_l_annulation", vraie_demande)
    await e2.monde.c.execute("UPDATE mark.resto_commande SET statut = 'terminee' WHERE numero = $1", uuid.UUID(ancienne))
    from api.services.commande.moteur import changement as CH

    await CH.refaire_l_annulation(e2.source, e2.p, str(e2.ctx.run_id))  # la retente du tour suivant (le crochet de l'appel) : refusée par la base, la commande est remise
    await e2.finir_l_appel()
    assert len(alertes_de_la_raison(alertes, FIN.RAISON_PRETE_ANNULEE, court)) == 1, alertes


# --------------------------------------------------------------------------- point 7


async def test_panne_au_rechargement_la_recherche_reste_offerte(essai_de, monkeypatch):
    from api.services.restauration.source_commande import SourceClasseur

    e1, ancienne, _ = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    vraie = SourceClasseur.commande_pour_le_panier

    async def coupure(*_a, **_k):
        raise ConnectionError("base indisponible")

    monkeypatch.setattr(SourceClasseur, "commande_pour_le_panier", coupure)
    await retrouver(e2)
    monkeypatch.setattr(SourceClasseur, "commande_pour_le_panier", vraie)
    assert K.CLE_COMMANDE_VISEE not in e2.fiche_de_l_appel and not e2.p.get("enregistree")
    assert K.CASE_RETROUVER not in K.cases_cachees(K.vue_de_l_appel(e2.fiche_de_l_appel))  # la recherche reste offerte

    r = await retrouver(e2, ajouter=[REGINA], _parole="ajoutez une regina normale")  # la recherche refaite reprend la commande : l'ajout la change
    assert faits_du_changement(r).get("changement_note") is True, r
    assert [str(n["remplace"]) for n in await lignes_de_l_appel(e2)] == [ancienne]


# --------------------------------------------------------------------------- point 12


async def test_plus_annulable_au_oui_rien_n_est_dit_annule(essai_de):
    e1, ancienne, _ = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await retrouver(e2)
    await e2.tour("j'annule ma commande", **{CASE_ANNULER: True})
    await e2.monde.c.execute("UPDATE mark.resto_commande SET statut = 'terminee' WHERE numero = $1", uuid.UUID(ancienne))  # remise entre la recherche et le « oui »
    r = await _oui(e2)
    assert un_fait(r, "annulation_notee") is None and un_fait(r, "commande_annulee") is None, r
    assert un_fait(r, "raison") == "annulation_impossible", r
    assert (await ligne(e2, ancienne))["annulation_demandee_par"] is None


async def test_finalement_gardez_la(essai_de):
    """Client « Annulez-la. » / « Oui. » / « Non finalement, gardez-la. » / avant : annulée à la fin de l'appel / après : la marque est retirée, la commande reste."""
    e1, ancienne, _ = await premiere_commande(essai_de)
    statut = (await ligne(e1, ancienne))["statut"]
    e2 = await second_appel(e1)
    await retrouver(e2)
    await e2.tour("annulez-la", **{CASE_ANNULER: True})
    await _oui(e2)
    assert (await ligne(e2, ancienne))["annulation_demandee_par"] == str(e2.ctx.run_id)
    assert CASE_GARDER not in K.cases_cachees(K.vue_de_l_appel(e2.fiche_de_l_appel))  # le geste est offert tant que la demande tient
    r = await e2.tour("non finalement, gardez-la", **{CASE_GARDER: True})
    assert un_fait(r, "annulation_retiree") is True, r
    assert (await ligne(e2, ancienne))["annulation_demandee_par"] is None
    await e2.finir_l_appel()
    apres = await ligne(e2, ancienne)
    assert apres["statut"] == statut and apres["annulation_demandee_par"] is None, apres
    assert e2.source.prise.annulees == []


async def test_les_annulations_restees_se_lisent_dans_les_fiches_finales_de_l_organisation_seulement():
    """Point 5, la lecture de la base principale : la clé restée dans la fiche finale est rendue pour l'organisation de l'appel, jamais pour une autre ; une clé vidée (JSON
    ``null``) ou absente n'est pas rendue."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import delete

    from api.db import db_client
    from api.db.models import OrganizationModel, WorkflowModel, WorkflowRunModel
    from api.services.commande import panier as P
    from api.services.commande.moteur.changement import CLE_ANNULATION_DEMANDEE_A_REFAIRE

    numero = str(uuid.uuid4())
    async with db_client.async_session() as session:
        orgs = [OrganizationModel(provider_id=f"test-10b-c-p5-{uuid.uuid4()}") for _ in range(2)]
        session.add_all(orgs)
        await session.flush()
        agents = [WorkflowModel(name="agent", organization_id=o.id, workflow_definition={}, workflow_configurations={}) for o in orgs]
        session.add_all(agents)
        await session.flush()
        fiches = [{P.CLE: {CLE_ANNULATION_DEMANDEE_A_REFAIRE: numero}}, {P.CLE: {CLE_ANNULATION_DEMANDEE_A_REFAIRE: None}}, {P.CLE: {}}]
        appels = [WorkflowRunModel(name="appel", workflow_id=agents[0].id, mode="twilio", is_completed=True, gathered_context=f) for f in fiches]
        autre = WorkflowRunModel(name="appel", workflow_id=agents[1].id, mode="twilio", is_completed=True, gathered_context=fiches[0])
        session.add_all([*appels, autre])
        await session.flush()
        ids, org_a, org_b, agents_ids = [a.id for a in appels], orgs[0].id, orgs[1].id, [a.id for a in agents]
        await session.commit()
    try:
        lues = await MEMOIRE.annulations_a_poser_en_base(org_a, datetime.now(UTC) - timedelta(hours=1))
        assert [(a.appel_id, a.numero, a.etat.termine) for a in lues] == [(str(ids[0]), numero, True)], lues
        assert [a.appel_id for a in await MEMOIRE.annulations_a_poser_en_base(org_b, datetime.now(UTC) - timedelta(hours=1))] != [str(ids[0])]
    finally:
        async with db_client.async_session() as session:
            await session.execute(delete(WorkflowRunModel).where(WorkflowRunModel.workflow_id.in_(agents_ids)))
            await session.execute(delete(WorkflowModel).where(WorkflowModel.id.in_(agents_ids)))
            await session.execute(delete(OrganizationModel).where(OrganizationModel.id.in_([org_a, org_b])))
            await session.commit()
