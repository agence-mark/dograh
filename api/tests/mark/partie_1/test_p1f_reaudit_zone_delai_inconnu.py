"""[.mark] Réaudit R5 : un délai de zone inconnu (ou 0) reste NULL à l'installation."""
import pytest
from api.db.bases_clients import connexion as schema
from api.db.bases_clients import restauration_formulaire as RF
from api.tests.mark.partie_1 import test_p1f_correctifs_d1_18_porte_de_l_alerte as _M
from api.tests.mark.partie_1.test_p1f_correctifs_d1_18_porte_de_l_alerte import branche_de_la_caisse

application_configuree = _M.application_configuree
sans_preparation_des_organisations = _M.sans_preparation_des_organisations
seconde_base = _M.seconde_base


@pytest.mark.parametrize("delai", [None, 0, 25])
async def test_installation_zone_delai(db_session, seconde_base, sans_preparation_des_organisations, application_configuree, delai):
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    c = await schema.connecter(cas.base_a)
    try:
        f = {"services": ["livraison"], "zones": [{"nom": "Z" + str(delai), "minimum": 1500, "frais": 300, "delai": delai, "communes": ["60000"]}]}
        await RF._ecrire_les_services(c, etab, f)
        lu = await c.fetchval("SELECT delai FROM mark.resto_zone WHERE site_id=$1 AND nom=$2", etab, "Z" + str(delai))
        assert lu == (delai or None), (delai, lu)  # R5 : inconnu ou 0 = non renseigné (NULL), jamais « 0 minute »
    finally:
        await c.close()
