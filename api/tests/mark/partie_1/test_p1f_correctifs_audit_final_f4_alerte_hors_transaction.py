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
        assert await _valeur(cas.base_a, "SELECT (SELECT min(a.le) FROM mark.resto_alerte a WHERE a.numero = resto_commande.numero AND a.raison IN ('filet', 'accord_retire', 'prete_annulee', 'retirer_l_ancien_ticket')) FROM mark.resto_commande WHERE numero = $1", uuid.UUID(numero)) is None
        await FIN.ne_pas_envoyer_une_retenue_sans_accord(c, cas.a, etab, numero, secours)
        assert len(secours.messages) == 1
    finally:
        await c.close()
