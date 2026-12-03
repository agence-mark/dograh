"""[.mark] Correctifs D2 (02/12), point 34 de l'audit de Pierre : la descente de la 054 repassait les lignes ``retenue`` en ``nouvelle``, donc le rattrapage les envoyait en caisse
alors que leur appel n'avait jamais dit « oui » jusqu'au bout (une retenue peut être jamais accordée). Décision : elles sont ANNULÉES avant la descente, jamais envoyables.

Lecteurs de ``nouvelle`` (``git grep "statut = 'nouvelle'"``) : le rattrapage (``liaison.commandes_a_reprendre``) et l'envoi en caisse ; aucun ne lit ``annulee``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from api.db.bases_clients import connexion as schema
from api.tests.mark import test_base_client as _base
from api.tests.mark.partie_1.aides_briques import descendre_jusqu_a
from api.tests.mark.partie_1.test_p1f_lot8_retenue_migration import AJOUT_063, _site

base_prete = _base.base_prete

AJOUT_NOUVELLE_063 = ("INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, dernier_essai_le) "  # décor (clôture lot 3) : la 063 exige la date du dernier essai pour « nouvelle »
                      "VALUES ($1, 'C1', $2, 'emporter', 1000, $3, now())")


async def test_une_retenue_marquee_ne_part_pas_a_la_descente(base_prete):
    c = await schema.connecter_proprietaire(base_prete)
    try:
        site = await _site(c)
        retenue, ordinaire = uuid.uuid4(), uuid.uuid4()
        await c.execute(AJOUT_063, retenue, site, "retenue")  # décor (clôture lot 3) : la 063 exige l'heure d'accord pour « retenue »
        await c.execute(AJOUT_NOUVELLE_063, ordinaire, site, "nouvelle")
        for _ in range(2):
            await descendre_jusqu_a(c, 54)
        assert await c.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1", retenue) == "annulee"
        assert await c.fetchval("SELECT count(*) FROM mark.resto_commande WHERE numero = $1 AND statut IN ('nouvelle', 'envoyee')", retenue) == 0  # ce que lit le rattrapage
        # témoin : une commande ordinaire reste envoyable, la descente n'y touche pas
        assert await c.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1", ordinaire) == "nouvelle"
    finally:
        await c.close()


async def test_p4_la_descente_sort_les_retenues_du_compte_du_client_et_de_sa_derniere_commande(base_prete):
    """P4 (audit D2 rejoué) : une retenue annulée par la descente sort aussi du compte (``nb_commandes``) et de « dernière commande » du client, comme toute annulation ; rejouée, la descente ne
    retire rien une seconde fois."""
    ajout = ("INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, telephone, cree_le, accord_donne_le) "  # décor (clôture lot 3) : l'heure d'accord que « retenue » exige (063)
             "VALUES ($1, $2, $3, 'emporter', 1000, $4, $5, $6, $7)")
    c = await schema.connecter_proprietaire(base_prete)
    try:
        site = await _site(c)
        a_tel, b_tel = "+33611111111", "+33622222222"
        ancienne, retenue_a, retenue_b = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        await c.execute(ajout, ancienne, "C1", site, "terminee", a_tel, datetime(2026, 11, 1, 12, tzinfo=UTC), None)
        await c.execute(ajout, retenue_a, "C2", site, "retenue", a_tel, datetime(2026, 11, 2, 12, tzinfo=UTC), datetime(2026, 11, 2, 12, tzinfo=UTC))
        await c.execute(ajout, retenue_b, "C3", site, "retenue", b_tel, datetime(2026, 11, 3, 12, tzinfo=UTC), datetime(2026, 11, 3, 12, tzinfo=UTC))
        cree = ("INSERT INTO mark.resto_client (site_id, telephone, nb_commandes, derniere_commande_id, derniere_commande_le) VALUES ($1, $2, $3, $4, $5)")
        await c.execute(cree, site, a_tel, 2, retenue_a, datetime(2026, 11, 2, 12, tzinfo=UTC))
        await c.execute(cree, site, b_tel, 1, retenue_b, datetime(2026, 11, 3, 12, tzinfo=UTC))
        for _ in range(2):
            await descendre_jusqu_a(c, 54)
        a = await c.fetchrow("SELECT nb_commandes, derniere_commande_id, derniere_commande_le FROM mark.resto_client WHERE telephone = $1", a_tel)
        b = await c.fetchrow("SELECT nb_commandes, derniere_commande_id, derniere_commande_le FROM mark.resto_client WHERE telephone = $1", b_tel)
        assert (a["nb_commandes"], a["derniere_commande_id"], a["derniere_commande_le"]) == (1, ancienne, datetime(2026, 11, 1, 12, tzinfo=UTC))
        assert (b["nb_commandes"], b["derniere_commande_id"], b["derniere_commande_le"]) == (0, None, None)
    finally:
        await c.close()
