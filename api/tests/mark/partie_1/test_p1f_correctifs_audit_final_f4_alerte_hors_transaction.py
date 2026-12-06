"""[.mark] Audit final, défaut F4 (02/12) : la marque « alerté » est posée et VALIDÉE avant l'alerte ; l'alerte (jusqu'à 10 s de réseau) ne tient plus le verrou de la commande ; rien
de parti défait la marque (le passage suivant alerte)."""

from __future__ import annotations

import asyncio
import uuid

import asyncpg

from api.db.bases_clients import connexion as schema
from api.services.restauration.caisse import envoi_a_la_fin as FIN
from api.tests.mark.partie_1 import test_p1f_correctifs_d1_18_porte_de_l_alerte as _M
from api.tests.mark.partie_1.test_p1f_correctifs_d1_18_porte_de_l_alerte import (
    SecoursEnPanne,
    _valeur,
    branche_de_la_caisse,
    commande_en_base,
)
import pytest
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")

application_configuree = _M.application_configuree
sans_preparation_des_organisations = _M.sans_preparation_des_organisations
seconde_base = _M.seconde_base



class SecoursLent:
    """Le courriel attend qu'on le libère : pendant ce temps, l'alerte est « en route »."""

    def __init__(self):
        self.parti, self.libere, self.messages = asyncio.Event(), asyncio.Event(), []

    async def __call__(self, organisation, sujet, texte):
        self.parti.set()
        await self.libere.wait()
        self.messages.append((organisation, sujet, texte))


async def test_un_secours_lent_ne_bloque_pas_une_lecture_concurrente_de_la_commande(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    numero = await commande_en_base(cas.base_a, etab, statut="retenue")
    c, autre = await schema.connecter(cas.base_a), await schema.connecter(cas.base_a)
    secours = SecoursLent()
    try:
        alerte = asyncio.create_task(FIN.ne_pas_envoyer_une_retenue_sans_accord(c, cas.a, etab, numero, secours))
        await asyncio.wait_for(secours.parti.wait(), 5)
        try:
            lue = await autre.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1 FOR UPDATE NOWAIT", uuid.UUID(numero))
        except asyncpg.LockNotAvailableError:
            lue = "verrouillee"
        finally:
            secours.libere.set()
            await asyncio.wait_for(alerte, 5)
        assert lue == "retenue", "la commande est restée verrouillée pendant l'alerte"
    finally:
        secours.libere.set()
        await c.close()
        await autre.close()


async def test_rien_parti_la_marque_est_defaite_puis_le_passage_suivant_alerte(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    numero = await commande_en_base(cas.base_a, etab, statut="retenue")
    c = await schema.connecter(cas.base_a)
    try:
        secours = SecoursEnPanne(1)
        await FIN.ne_pas_envoyer_une_retenue_sans_accord(c, cas.a, etab, numero, secours)
        # Règle 2, décision du coordinateur du 03/12 (R-G de la fiche 6, A-1 ; 03-envoi-et-alertes § B : « parti » = au moins écrite au portail) :
        # le courriel tombe, l'alerte est écrite au portail : partie, sa marque reste (confirmée, courriel raté lisible) ; le passage suivant ne la redit pas.
        # « Rien parti » ne reste vrai que si l'écriture au portail tombe aussi : test_cloture_l3_a1_alerte_au_portail.py::test_portail_et_courriel_tombes_la_marque_est_defaite
        assert await _valeur(cas.base_a, "SELECT count(*) FROM mark.resto_alerte WHERE numero = $1 AND raison = $2 AND reprendre_le IS NULL AND courriel = 'rate'", uuid.UUID(numero), "accord_retire") == 1
        await FIN.ne_pas_envoyer_une_retenue_sans_accord(c, cas.a, etab, numero, secours)
        assert secours.messages == []
    finally:
        await c.close()
