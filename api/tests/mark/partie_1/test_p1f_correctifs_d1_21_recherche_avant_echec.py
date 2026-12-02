"""[.mark] Correctifs D1 (02/12), point 21 de l'audit complet de Pierre : avant de dire « à saisir à la main » près de l'heure, on cherche la commande en caisse par notre numéro.

Ex. Client « Une regina pour 19 h » : le POST expire à 18 h 55 mais la caisse l'a reçue.
Avant : la commande passe en échec et le restaurant reçoit « saisissez-la à la main » (deux regina en cuisine) ; après : trouvée par notre numéro = reçue, aucune alerte.
Témoin : la caisse n'a rien reçu (vraie panne) : l'échec et l'alerte partent comme avant.
"""

from __future__ import annotations

import uuid

from api.db.bases_clients import connexion as schema
from api.services.restauration.caisse import envoi_caisse as ec
from api.tests.mark import equipe_commun as _EQUIPE_COMMUN
sans_preparation_des_organisations = _EQUIPE_COMMUN.sans_preparation_des_organisations
from api.tests.mark import test_base_client as _TEST_BASE_CLIENT
base_essai = _TEST_BASE_CLIENT.base_essai
from api.tests.mark import test_contacts_portail as _TEST_CONTACTS_PORTAIL
seconde_base = _TEST_CONTACTS_PORTAIL.seconde_base
from api.tests.mark import test_restauration_caisse_routes as _TEST_RESTAURATION_CAISSE_ROUTES
application_configuree = _TEST_RESTAURATION_CAISSE_ROUTES.application_configuree
from api.tests.mark.test_restauration_envoi_caisse import CaisseQuiRegistre, Secours, _etablissement_branche, _etat, commande_en_base


async def _commande_pour_dans_cinq_minutes(cas, etab) -> str:
    numero = await commande_en_base(cas.base_a, etab)
    c = await schema.connecter(cas.base_a)
    try:
        await c.execute("UPDATE mark.resto_commande SET heure_annoncee = now() + interval '5 minutes' WHERE numero = $1", uuid.UUID(numero))
    finally:
        await c.close()
    return numero


async def test_post_expire_mais_recue_pas_d_echec_ni_d_alerte(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    cas, etab = await _etablissement_branche(db_session, seconde_base)
    numero = await _commande_pour_dans_cinq_minutes(cas, etab)
    caisse, secours = CaisseQuiRegistre(mode="perd_la_reponse"), Secours()
    await ec.envoyer_la_commande(cas.a, cas.base_a, etab, numero, transport=caisse.transport, secours=secours)
    assert (await _etat(cas.base_a, numero))["statut"] != "echec" and secours.messages == [], secours.messages
    assert caisse.posts() == 1, "jamais deux envois"


async def test_temoin_rien_recu_l_echec_et_l_alerte_partent(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    cas, etab = await _etablissement_branche(db_session, seconde_base)
    numero = await _commande_pour_dans_cinq_minutes(cas, etab)
    await ec.envoyer_la_commande(cas.a, cas.base_a, etab, numero, transport=CaisseQuiRegistre(mode="panne").transport, secours=(secours := Secours()))
    assert (await _etat(cas.base_a, numero))["statut"] == "echec" and len(secours.messages) == 1
