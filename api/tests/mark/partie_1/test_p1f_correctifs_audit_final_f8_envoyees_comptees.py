"""[.mark] Audit final, défaut F8 (petit de D1) : le rattrapage compte ce qu'il a ENVOYÉ même quand l'établissement lève ensuite (une commande repartie en caisse n'est pas « zéro »)."""

from __future__ import annotations

import uuid
from datetime import timedelta

from api.db.bases_clients import connexion as schema
from api.db.bases_clients.horloge import horloge
from api.services.restauration.caisse import rattrapage as rat
from api.tests.mark.test_restauration_envoi_caisse import CaisseQuiRegistre, Secours, commande_en_base
from api.tests.mark import test_restauration_rattrapage as _M
from api.tests.mark.test_restauration_rattrapage import (
    branche_de_la_caisse,
)

application_configuree = _M.application_configuree
sans_preparation_des_organisations = _M.sans_preparation_des_organisations
seconde_base = _M.seconde_base



async def test_une_commande_reprise_est_comptee_meme_si_l_etablissement_leve_ensuite(db_session, seconde_base, sans_preparation_des_organisations, application_configuree, monkeypatch):
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    numero = await commande_en_base(cas.base_a, etab, statut="envoyee", tentatives=1)
    c = await schema.connecter(cas.base_a)
    try:
        await c.execute("UPDATE mark.resto_commande SET maj_le = $2, dernier_essai_le = $2 WHERE numero = $1", uuid.UUID(numero), horloge(cas.base_a).maintenant() - timedelta(minutes=10))
    finally:
        await c.close()

    async def qui_leve(*_a, **_k):
        raise RuntimeError("la caisse ne répond plus")

    monkeypatch.setattr(rat, "_retirer_les_anciennes", qui_leve)  # après l'envoi de la commande reprise
    caisse = CaisseQuiRegistre()
    bilan = await rat.rattrapage_des_envois(None, bases=[(cas.a, cas.base_a)], transport=caisse.transport, secours=Secours())
    assert caisse.posts() == 1, "la commande est bien repartie en caisse"
    assert bilan == {str(cas.a): 1}, bilan
