"""[.mark] Correctifs D2 (02/12), point 32 de l'audit complet de Pierre : zone supprimée ou service fermé, la publication restait bloquée. Les tests obligatoires
générés (« Zone de livraison : X », « Mode ouvert : Y ») n'étaient régénérés que si la VERSION DE LA CARTE changeait (``a_jour_de_la_carte``) ; l'objet disparu, son test
rejoué disait « la zone n'existe plus » et la porte refusait de publier.

Décision : les tests de zone et de mode sont régénérés quand l'ensemble des zones ou des services OUVERTS de la base n'est plus celui des tests (suppression, fermeture,
ajout), à la porte de publication ET au rejeu par le code ; les modes se lisent dans la base (les services ouverts), jamais dans le formulaire figé.

Lecteurs inventoriés (``git grep``) : ``tests_generes.generer`` (écrit), ``a_jour_de_la_carte`` (publication.problemes_des_tests_obligatoires), ``jouer_les_tests_du_code``
(execution.py, route ``/tests/jouer``), ``regenerer`` (installation, diffusion, route).
"""

from __future__ import annotations

from api.db.bases_clients import connexion as schema
from api.services.builder.tests_agent import stockage
from api.services.gabarits import tests_generes as TG
from api.tests.mark.partie_1.test_l19bis_installation import _problemes_de_la_commande
from api.tests.mark import equipe_commun as _equipe_commun
from api.tests.mark.partie_1 import test_l17_gabarit as _test_l17_gabarit
from api.tests.mark import test_base_client as _test_base_client

sans_preparation_des_organisations = _equipe_commun.sans_preparation_des_organisations
installe = _test_l17_gabarit.installe
base_essai = _test_base_client.base_essai


async def _genres(cas, genre: str) -> set[str]:
    wid = cas.application["agents"]["commande"]
    return {t["genere"]["sujet"] for t in await stockage.lister(cas.org, wid) if (t.get("genere") or {}).get("genre") == genre}


async def _a_la_base(cas, instruction: str):
    c = await schema.connecter_proprietaire(cas.base)
    try:
        await c.execute(instruction, cas.application["formulaire"]["etablissement_id"])
    finally:
        await c.close()


async def test_zone_supprimee_la_publication_n_est_plus_bloquee_apres_le_rejeu(installe):
    await TG.jouer_les_tests_du_code(installe.org, installe.application)
    zones = await _genres(installe, "zone")
    assert zones and not [s for s in await _problemes_de_la_commande(installe) if s.startswith("genere-zone")]  # vert avant
    await _a_la_base(installe, "DELETE FROM mark.resto_zone WHERE site_id = $1")
    await TG.jouer_les_tests_du_code(installe.org, installe.application)
    problemes = await _problemes_de_la_commande(installe)
    assert not [s for s in problemes if s.startswith("genere-zone")], problemes
    assert await _genres(installe, "zone") == set()


async def test_zone_supprimee_la_porte_de_publication_regenere_sans_rejeu(installe):
    await TG.jouer_les_tests_du_code(installe.org, installe.application)
    await _a_la_base(installe, "DELETE FROM mark.resto_zone WHERE site_id = $1")
    problemes = await _problemes_de_la_commande(installe)
    assert not [s for s in problemes if s.startswith("genere-zone")], problemes
    assert await _genres(installe, "zone") == set()


async def test_service_ferme_le_test_du_mode_disparait_et_les_autres_modes_restent_verts(installe):
    await TG.jouer_les_tests_du_code(installe.org, installe.application)
    avant = await _genres(installe, "mode")
    assert {"emporter", "livraison", "sur_place"} <= avant
    await _a_la_base(installe, "UPDATE mark.resto_reglage_type SET ouvert = false WHERE site_id = $1 AND type = 'sur_place'")
    await TG.jouer_les_tests_du_code(installe.org, installe.application)
    problemes = await _problemes_de_la_commande(installe)
    assert not [s for s in problemes if s.startswith("genere-mode")], problemes
    assert await _genres(installe, "mode") == {"emporter", "livraison"}  # témoin : les services restés ouverts gardent leur test


async def test_temoin_rien_ne_change_les_tests_ne_sont_pas_reecrits(installe):
    await TG.jouer_les_tests_du_code(installe.org, installe.application)
    avant = await _genres(installe, "zone"), await _genres(installe, "mode")
    assert await TG.a_jour_de_la_carte(installe.org, installe.application["agents"]["commande"]) is False  # carte et objets inchangés : aucune régénération
    assert (await _genres(installe, "zone"), await _genres(installe, "mode")) == avant
