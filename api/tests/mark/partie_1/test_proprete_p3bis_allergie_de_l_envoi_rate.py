"""[.mark] Lot propreté P3 ter (audit P3 du 06/12 : « les vrais appels de l'envoi raté ne passent jamais ``allergie=`` »).

Bout en bout, sans appeler ``alerter`` à la main : ``envoyer_la_commande`` avec la caisse en panne, la caisse qui refuse notre accès, une erreur de notre code, sur une commande dont
la note ouvre par l'allergie. Le courriel au restaurant dit l'allergie ; celui de .mark non (note de Pierre du 04/12 § 2a).

Exemple : Léa, allergique à l'arachide (note « Allergie : arachide ; sans oignon »), la caisse ne répond pas au cinquième essai : le restaurant lit « Allergie dite : arachide », .mark lit
« Panne : caisse muette. Restaurant : … Commande C7. Détail au portail. ».
"""

from __future__ import annotations

import uuid

import pytest

from api.db.bases_clients import connexion as schema
from api.services.restauration.caisse import envoi_caisse as EC
from api.services.restauration.caisse.prises import hubrise_traduction as ht
from api.tests.mark.equipe_commun import sans_preparation_des_organisations  # noqa: F401
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor
from api.tests.mark.test_contacts_portail import seconde_base  # noqa: F401
from api.tests.mark.test_restauration_caisse_routes import application_configuree  # noqa: F401
from api.tests.mark.test_restauration_envoi_caisse import CaisseQuiRegistre, Secours, _etablissement_branche, commande_en_base

pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")

ALLERGIE = "arachide"


async def _commande_allergique(cas, etab: int, **options) -> str:
    numero = await commande_en_base(cas.base_a, etab, **options)
    c = await schema.connecter(cas.base_a)
    try:
        await c.execute("UPDATE mark.resto_commande SET note = $2 WHERE numero = $1", uuid.UUID(numero), f"Allergie : {ALLERGIE} ; sans oignon")
    finally:
        await c.close()
    return numero


@pytest.mark.parametrize("panne", ["la caisse ne répond pas", "la caisse refuse notre accès", "erreur de .mark, pas de la caisse"])
async def test_l_envoi_rate_dit_l_allergie_au_restaurant_pas_a_mark(db_session, seconde_base, sans_preparation_des_organisations, application_configuree, monkeypatch, panne):  # noqa: F811
    cas, etab = await _etablissement_branche(db_session, seconde_base)
    numero = await _commande_allergique(cas, etab, statut="envoyee", tentatives=EC.TENTATIVES_MAX - 1)
    if panne == "la caisse refuse notre accès":
        caisse = CaisseQuiRegistre(mode="jeton_faux")
    elif panne == "erreur de .mark, pas de la caisse":
        caisse = CaisseQuiRegistre()

        def casse(_commande, **_plus):
            raise AttributeError("'NoneType' object has no attribute 'get'")

        monkeypatch.setattr(ht, "commande_vers_hubrise", casse)
    else:
        caisse = CaisseQuiRegistre(mode="panne")
    secours = Secours()
    await EC.envoyer_la_commande(cas.a, cas.base_a, etab, numero, transport=caisse.transport, secours=secours)
    assert len(secours.messages) == 2, secours.messages  # le courriel complet au restaurant, puis le court à .mark
    restaurant, mark = secours.messages[0][2], secours.messages[1][2]
    assert f"Allergie dite : {ALLERGIE}" in restaurant, restaurant
    assert ALLERGIE not in mark.lower() and "Allerg" not in mark and mark.startswith("Panne :"), mark
