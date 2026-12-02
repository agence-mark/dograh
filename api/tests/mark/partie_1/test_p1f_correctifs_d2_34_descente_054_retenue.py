"""[.mark] Correctifs D2 (02/12), point 34 de l'audit de Pierre : la descente de la 054 repassait les lignes ``retenue`` en ``nouvelle``, donc le rattrapage les envoyait en caisse
alors que leur appel n'avait jamais dit « oui » jusqu'au bout (une retenue peut être jamais accordée). Décision : elles sont ANNULÉES avant la descente, jamais envoyables.

Lecteurs de ``nouvelle`` (``git grep "statut = 'nouvelle'"``) : le rattrapage (``liaison.commandes_a_reprendre``) et l'envoi en caisse ; aucun ne lit ``annulee``.
"""

from __future__ import annotations

import uuid

from api.db.bases_clients import connexion as schema
from api.tests.mark import test_base_client as _base
from api.tests.mark.partie_1.aides_briques import descendre_jusqu_a
from api.tests.mark.partie_1.test_p1f_lot8_retenue_migration import AJOUT, _site

base_prete = _base.base_prete


async def test_une_retenue_marquee_ne_part_pas_a_la_descente(base_prete):
    c = await schema.connecter_proprietaire(base_prete)
    try:
        site = await _site(c)
        retenue, ordinaire = uuid.uuid4(), uuid.uuid4()
        await c.execute(AJOUT, retenue, site, "retenue")
        await c.execute(AJOUT, ordinaire, site, "nouvelle")
        for _ in range(2):
            await descendre_jusqu_a(c, 54)
        assert await c.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1", retenue) == "annulee"
        assert await c.fetchval("SELECT count(*) FROM mark.resto_commande WHERE numero = $1 AND statut IN ('nouvelle', 'envoyee')", retenue) == 0  # ce que lit le rattrapage
        # témoin : une commande ordinaire reste envoyable, la descente n'y touche pas
        assert await c.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1", ordinaire) == "nouvelle"
    finally:
        await c.close()
