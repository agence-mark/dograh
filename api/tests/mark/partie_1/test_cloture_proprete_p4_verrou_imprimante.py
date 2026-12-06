"""[.mark] Lot propreté P4 (R-EV2, V-4) : deux demandes de l'imprimante au même instant pour le même ticket ne sortent jamais toutes deux sans « DOUBLE POSSIBLE ».

Décision d'Evan (99-a-valider, ligne 259) : verrou de ligne à la lecture du ticket. Deux vraies connexions (une par requête HTTP), sur la base de test, aucun mock.
"""

from __future__ import annotations

import asyncio

from api.tests.mark.equipe_commun import sans_preparation_des_organisations  # noqa: F401
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401
from api.tests.mark.test_contacts_portail import seconde_base  # noqa: F401

MENTION = "DOUBLE POSSIBLE"


async def test_deux_demandes_au_meme_instant_un_seul_ticket_sans_mention(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    from api.db.bases_clients import connexion as schema
    from api.tests.mark.equipe_commun import client_http
    from api.tests.mark.test_restauration_imprimante import _avec_imprimante
    from api.tests.mark.test_restauration_tickets import _ticket

    cas, etab, chemin = await _avec_imprimante(db_session, seconde_base)
    numero = await _ticket(cas.base_a, cas.a, etab)
    async with client_http() as c:
        reponses = await asyncio.gather(*(c.get(chemin, params={"type": "text/plain", "token": numero}) for _ in range(2)))
    assert [r.status_code for r in reponses] == [200, 200], [r.status_code for r in reponses]
    marques = sorted(MENTION in r.text for r in reponses)
    assert marques == [False, True], f"un seul ticket sans mention attendu, le second marqué : {marques}"
    base = await schema.connecter(cas.base_a)
    try:  # le ticket a bien été donné deux fois : le compte ne se perd pas
        import uuid

        assert await base.fetchval("SELECT tentatives FROM mark.resto_ticket WHERE numero = $1", uuid.UUID(numero)) == 2
    finally:
        await base.close()
