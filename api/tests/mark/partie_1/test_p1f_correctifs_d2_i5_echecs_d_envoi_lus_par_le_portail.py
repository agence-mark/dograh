"""[.mark] Correctifs D2, revérification du 02/12 : I5 n'est fermé que si un lecteur sert le journal des envois non partis. Il sort dans la réponse que l'écran « Envois » lit déjà
(``GET /restauration/etablissements/{id}/envois``, champ ``echecs``), cloisonné comme le reste : un autre établissement, une autre organisation, rien.
"""

from __future__ import annotations

import uuid

from api.db.bases_clients import connexion as schema
from api.db.bases_clients import restauration_ecran
from api.tests.mark import equipe_commun as _eq
from api.tests.mark import test_base_client as _tb
from api.tests.mark import test_contacts_portail as _cp
from api.tests.mark.test_restauration_flux import _deux_organisations_avec_des_etablissements

client_http, creer_compte, entetes = _eq.client_http, _eq.creer_compte, _eq.entetes
sans_preparation_des_organisations = _eq.sans_preparation_des_organisations
base_essai = _tb.base_essai
seconde_base = _cp.seconde_base
RACINE = "/api/v1/restauration/etablissements"


async def _noter(base, site, declencheur, cause):
    c = await schema.connecter(base)
    try:
        await restauration_ecran.noter_un_envoi_en_echec(c, site, declencheur, cause, "cle")
    finally:
        await c.close()


async def test_un_envoi_en_echec_sort_dans_la_reponse_des_envois_et_reste_cloisonne(db_session, seconde_base, sans_preparation_des_organisations):
    cas = await _deux_organisations_avec_des_etablissements(db_session, seconde_base)
    _, jeton = await creer_compte(db_session, f"echecs-{uuid.uuid4().hex[:8]}@example.com", role="Administrateur", organisations=[cas.a])
    session = entetes(jeton)
    etab = cas.sites_a[0]
    async with client_http() as c:
        assert (await c.get(f"{RACINE}/{etab}/envois", headers=session)).json()["echecs"] == []  # rien n'a échoué
        await _noter(cas.base_a, etab, "reservation_enregistree", "delai")
        if len(cas.sites_a) > 1:
            await _noter(cas.base_a, cas.sites_a[1], "carte", "fournisseur")  # un autre établissement de la même organisation
        await _noter(cas.base_b, cas.sites_b[0], "avis", "erreur")  # une autre organisation
        lu = (await c.get(f"{RACINE}/{etab}/envois", headers=session)).json()
        assert [(e["declencheur"], e["cause"]) for e in lu["echecs"]] == [("reservation_enregistree", "delai")]
        assert set(lu["echecs"][0]) == {"declencheur", "cause", "le"}  # ni numéro, ni texte, ni clé
        assert (await c.get(f"{RACINE}/{max(cas.sites_a + cas.sites_b) + 1000}/envois", headers=session)).status_code == 404  # un établissement qui n'est pas à cette organisation
