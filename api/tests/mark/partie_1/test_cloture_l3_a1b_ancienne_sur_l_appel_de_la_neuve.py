"""[.mark] Clôture du moteur, lot 3, A-1 (R-G 2 tranchée le 03/12 22 h 13, même règle que le 21 h 11) : l'alerte d'une ancienne version remplacée par la commande neuve
d'un autre appel est sur l'appel qui a écrit la neuve : l'annulation perdue de l'ancienne, et « retirez l'ancien ticket » (imprimante seule, ou ancienne plus annulable).

Exemple : Client (2e appel) « Mettez plutôt une regina. », la caisse ne reçoit pas l'annulation de l'ancienne → l'alerte est sur la ligne du 2e appel.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

from api.db.bases_clients import connexion as schema
from api.services.restauration.caisse import annulation_caisse as AN
from api.services.restauration.caisse import envoi_caisse as EC
from api.tests.mark.partie_1 import test_p1f_correctifs_d1_18_porte_de_l_alerte as _M
from api.tests.mark.partie_1.test_cloture_l3_a1_alerte_au_portail import APPEL, Courriel, _commande_de_l_appel
from api.tests.mark.test_base_client import _serveur, base_essai  # noqa: F401
from api.tests.mark.test_restauration_rattrapage import branche_de_la_caisse

application_configuree = _M.application_configuree
sans_preparation_des_organisations = _M.sans_preparation_des_organisations
seconde_base = _M.seconde_base

SECOND = "appel-neuve-" + uuid.uuid4().hex[:6]


async def _ancienne_et_sa_neuve(db_session, seconde_base, statut: str):
    """Décor : l'ancienne (1er appel, ``APPEL``) et la neuve qui la remplace, écrite et partie par le 2e appel."""
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    ancienne = await _commande_de_l_appel(cas.base_a, etab, statut=statut)
    neuve = await _commande_de_l_appel(cas.base_a, etab, statut="envoyee", appel=SECOND)
    c = await schema.connecter(cas.base_a)
    await c.execute("UPDATE mark.resto_commande SET remplace = $2 WHERE numero = $1", uuid.UUID(neuve), uuid.UUID(ancienne))
    await c.execute("UPDATE mark.resto_commande SET tentatives = 1 WHERE numero = $1", uuid.UUID(ancienne))
    return cas, etab, ancienne, c


async def _appels(c, numero: str, raison: str) -> list:
    return [r["appel_id"] for r in await c.fetch("SELECT appel_id FROM mark.resto_alerte WHERE numero = $1 AND raison = $2", uuid.UUID(numero), raison)]


async def test_l_annulation_perdue_de_l_ancienne_est_sur_l_appel_de_la_neuve(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    cas, etab, ancienne, c = await _ancienne_et_sa_neuve(db_session, seconde_base, "annulee")
    try:
        await c.execute("UPDATE mark.resto_commande SET cause_annulation = 'remplacee', annulation_a_dire_le = now(), heure_annoncee = now() + interval '8 minutes' "
                        "WHERE numero = $1", uuid.UUID(ancienne))
        prise = SimpleNamespace(capacites=SimpleNamespace(annulation=True), annuler_commande=_M._refusee)
        await AN.dire_l_annulation(c, cas.a, etab, prise, ancienne, secours=Courriel())
        assert await _appels(c, ancienne, "annulation_perdue") == [SECOND]
    finally:
        await c.close()


async def test_imprimante_seule_retirez_l_ancien_ticket_est_sur_l_appel_de_la_neuve(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    cas, etab, ancienne, c = await _ancienne_et_sa_neuve(db_session, seconde_base, "envoyee")
    try:
        assert await EC.annuler_en_caisse(c, cas.a, etab, None, ancienne, Courriel(), remplacee=True)
        assert await _appels(c, ancienne, EC.RAISON_RETIRER_L_ANCIEN_TICKET) == [SECOND]
    finally:
        await c.close()


async def test_ancienne_plus_annulable_retirez_l_ancien_ticket_est_sur_l_appel_de_la_neuve(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    cas, etab, ancienne, c = await _ancienne_et_sa_neuve(db_session, seconde_base, "terminee")
    try:
        await EC.retirer_l_ancienne(c, cas.a, etab, None, ancienne, Courriel())
        assert await _appels(c, ancienne, EC.RAISON_RETIRER_L_ANCIEN_TICKET) == [SECOND]
    finally:
        await c.close()


async def test_temoin_sans_neuve_retirez_l_ancien_ticket_reste_sur_l_appel_de_la_commande(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    numero = await _commande_de_l_appel(cas.base_a, etab, statut="terminee")
    c = await schema.connecter(cas.base_a)
    try:
        await EC.alerter(c, cas.a, etab, numero, Courriel(), EC.RAISON_RETIRER_L_ANCIEN_TICKET)
        assert await _appels(c, numero, EC.RAISON_RETIRER_L_ANCIEN_TICKET) == [APPEL]
    finally:
        await c.close()
