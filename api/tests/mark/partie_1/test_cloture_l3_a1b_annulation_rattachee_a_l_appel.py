"""[.mark] Clôture du moteur, lot 3, A-1 (reprise, moyen 2 de l'audit du 03/12 21 h 33) : une alerte née d'une annulation est rattachée à l'appel qui a demandé l'annulation.

Décision du coordinateur (03/12 21 h 11, R-G de l'agent tranchée) : l'annulation perdue se rattache à l'appel qui a demandé l'annulation (``annulation_demandee_par``) quand il
existe ; sinon à l'appel de la commande (03 § A). Même famille : ``prete_annulee`` (la commande était déjà remise ou prête) et « retirez le ticket » d'une annulation sur une
imprimante seule.

Exemple : Client (2e appel) « Annulez ma commande. » / la caisse ne reçoit pas l'annulation → l'alerte est au portail sur la ligne de ce 2e appel, pas sur celle du 1er.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

from api.db.bases_clients import connexion as schema
from api.services.restauration.caisse import annulation_caisse as AN
from api.services.restauration.caisse import envoi_a_la_fin as FIN
from api.services.restauration.caisse import envoi_caisse as EC
from api.tests.mark.partie_1 import test_p1f_correctifs_d1_18_porte_de_l_alerte as _M
from api.tests.mark.partie_1.test_cloture_l3_a1_alerte_au_portail import APPEL, Courriel, _commande_de_l_appel
from api.tests.mark.test_base_client import _serveur, base_essai  # noqa: F401
from api.tests.mark.test_restauration_rattrapage import branche_de_la_caisse

application_configuree = _M.application_configuree
sans_preparation_des_organisations = _M.sans_preparation_des_organisations
seconde_base = _M.seconde_base

SECOND = "appel-second-" + uuid.uuid4().hex[:6]


async def _demandee_par_le_second(c, numero: str) -> None:
    """Décor : le 2e appel a reçu le « oui » de l'annulation (``liaison_db.demander_l_annulation`` l'écrit ainsi)."""
    await c.execute("UPDATE mark.resto_commande SET annulation_demandee_par = $2, annulation_demandee_le = now() WHERE numero = $1", uuid.UUID(numero), SECOND)


async def _appels(c, numero: str, raison: str) -> list:
    return [r["appel_id"] for r in await c.fetch("SELECT appel_id FROM mark.resto_alerte WHERE numero = $1 AND raison = $2", uuid.UUID(numero), raison)]


async def test_l_annulation_perdue_est_sur_l_appel_qui_l_a_demandee(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    """La caisse ne reçoit pas l'annulation (essai raté, l'heure promise est proche) : l'alerte ``annulation_perdue`` est sur la ligne du 2e appel."""
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    numero = await _commande_de_l_appel(cas.base_a, etab, statut="annulee")
    c = await schema.connecter(cas.base_a)
    try:
        await c.execute("UPDATE mark.resto_commande SET tentatives = 1, annulation_a_dire_le = now(), heure_annoncee = now() + interval '8 minutes' WHERE numero = $1",
                        uuid.UUID(numero))
        await _demandee_par_le_second(c, numero)
        prise = SimpleNamespace(capacites=SimpleNamespace(annulation=True), annuler_commande=_M._refusee)
        await AN.dire_l_annulation(c, cas.a, etab, prise, numero, secours=Courriel())
        assert await _appels(c, numero, "annulation_perdue") == [SECOND]
    finally:
        await c.close()


async def test_la_caisse_tient_l_annulee_l_alerte_est_sur_l_appel_qui_l_a_demandee(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    """CMD-12 : la caisse dit « acceptée » d'une commande que le 2e appel a annulée : même alerte, même ligne (le 2e appel)."""
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    numero = await _commande_de_l_appel(cas.base_a, etab, statut="annulee")
    c = await schema.connecter(cas.base_a)
    try:
        await _demandee_par_le_second(c, numero)
        assert await AN.alerter_si_la_caisse_tient_une_annulee(c, cas.a, etab, numero, Courriel()) == EC.PARTI
        assert await _appels(c, numero, "annulation_perdue") == [SECOND]
    finally:
        await c.close()


async def test_temoin_sans_demande_d_un_autre_appel_l_annulation_perdue_reste_sur_l_appel_de_la_commande(
        db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    """Témoin : aucune demande d'un autre appel (``annulation_demandee_par`` vide) : l'appel de la commande (03 § A)."""
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    numero = await _commande_de_l_appel(cas.base_a, etab, statut="annulee")
    c = await schema.connecter(cas.base_a)
    try:
        await AN.alerter_si_la_caisse_tient_une_annulee(c, cas.a, etab, numero, Courriel())
        assert await _appels(c, numero, "annulation_perdue") == [APPEL]
    finally:
        await c.close()


async def test_remise_avant_la_fin_prete_annulee_est_sur_l_appel_qui_l_a_demandee(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    """Le 2e appel a annulé, la commande a été remise avant sa fin (``terminee``) : ``prete_annulee`` est sur la ligne du 2e appel (envoi_a_la_fin, boucle des remises)."""
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    numero = await _commande_de_l_appel(cas.base_a, etab, statut="terminee")
    c = await schema.connecter(cas.base_a)
    try:
        await _demandee_par_le_second(c, numero)
        await FIN.regler_les_annulations_demandees(c, cas.a, cas.base_a, etab, [SECOND], secours=Courriel())
        assert await _appels(c, numero, FIN.RAISON_PRETE_ANNULEE) == [SECOND]
    finally:
        await c.close()


async def test_annulation_restee_sur_une_remise_prete_annulee_est_sur_l_appel_qui_l_a_demandee(
        db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    """La marque d'annulation n'a pas pu être posée pendant le 2e appel ; à sa fin la commande est déjà remise : ``prete_annulee`` est sur la ligne du 2e appel."""
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    numero = await _commande_de_l_appel(cas.base_a, etab, statut="terminee")
    c = await schema.connecter(cas.base_a)
    try:
        await FIN.poser_l_annulation_restee(c, cas.a, SECOND, numero, Courriel())
        assert await _appels(c, numero, FIN.RAISON_PRETE_ANNULEE) == [SECOND]
    finally:
        await c.close()


async def test_relue_prete_chez_la_caisse_prete_annulee_est_sur_l_appel_qui_l_a_demandee(
        db_session, seconde_base, sans_preparation_des_organisations, application_configuree, monkeypatch):
    """Le 2e appel a annulé une commande que la caisse dit prête : l'annulation part, ``prete_annulee`` est sur la ligne du 2e appel."""
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    numero = await _commande_de_l_appel(cas.base_a, etab, statut="envoyee")
    c = await schema.connecter(cas.base_a)
    try:
        await _demandee_par_le_second(c, numero)

        async def prise(*_a):
            return None

        async def prete(*_a):
            return "prete"

        async def annulee(*_a, **_k):
            return True

        # décor : la caisse relit « prête » ; l'annulation elle-même n'est pas le sujet ici
        monkeypatch.setattr(FIN, "_prise", prise)
        monkeypatch.setattr(FIN, "ou_en_est_chez_la_caisse", prete)
        monkeypatch.setattr(FIN, "annuler_en_caisse", annulee)
        await FIN.regler_les_annulations_demandees(c, cas.a, cas.base_a, etab, [SECOND], secours=Courriel())
        assert await _appels(c, numero, FIN.RAISON_PRETE_ANNULEE) == [SECOND]
    finally:
        await c.close()


async def test_imprimante_seule_retirez_le_ticket_est_sur_l_appel_qui_l_a_demandee(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    """Imprimante seule (aucune prise qui annule) : « retirez le ticket » d'une commande que le 2e appel a annulée est sur la ligne du 2e appel."""
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    numero = await _commande_de_l_appel(cas.base_a, etab, statut="envoyee")
    c = await schema.connecter(cas.base_a)
    try:
        await c.execute("UPDATE mark.resto_commande SET tentatives = 1 WHERE numero = $1", uuid.UUID(numero))
        await _demandee_par_le_second(c, numero)
        assert await EC.annuler_en_caisse(c, cas.a, etab, None, numero, Courriel())
        assert await _appels(c, numero, EC.RAISON_ANNULEE_RETIRER_LE_TICKET) == [SECOND]
    finally:
        await c.close()
