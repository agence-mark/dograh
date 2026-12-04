"""[.mark] Lot 4, L4-5 (plan du lot 4, § 2 bis ; décision du coordinateur du 04/12 14 h 30, P10, piège 38) : les autres écrivains du délai passent par la règle du bouton.

Le bouton (TA-13) écrit un chiffre de 5 à 240, par pas de 5, ou rien (vide = NULL), jamais 0. L'installation (``restauration_formulaire`` : ``delai_annonce`` par type et
``resto_zone.delai`` d'une zone neuve) et l'écran Livraison (``ZoneDite``, avant 0 à 600) suivent la même règle : un 0 saisi devient vide (« le restaurant vous confirmera
l'heure », jamais « dans zéro minute ») ; 600, 3 ou 33 sont refusés, rien n'est écrit.
Ex. à l'installation, une zone saisie « 0 » : Client « C'est long ? » / Agent « Le restaurant vous confirmera l'heure. »
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from api.db.bases_clients import connexion as schema
from api.db.bases_clients.restauration_formulaire import ecrire_le_formulaire
from api.schemas.restauration_ecran import ZoneDite
from api.services.gabarits import formulaire as F
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401

ZONE = {"nom": "Centre", "minimum": 1500, "frais": 200, "communes": ["Beauvais"]}


def _formulaire(preparation: dict, delai_de_zone) -> dict:
    return {"nom_etablissement": "Pizzeria délais", "services": ["emporter", "livraison"], "temps_de_preparation": preparation, "zones": [{**ZONE, "delai": delai_de_zone}]}


async def _delais(c, site: int) -> tuple:
    emporter = await c.fetchval("SELECT delai_annonce FROM mark.resto_reglage_type WHERE site_id = $1 AND type = 'emporter'", site)
    zone = await c.fetchval("SELECT delai FROM mark.resto_zone WHERE site_id = $1 AND nom = 'Centre'", site)
    return emporter, zone


async def test_installation_un_zero_devient_vide(base_prete):  # noqa: F811
    """Un 0 saisi à l'installation (type et zone) est écrit vide (NULL), jamais 0 ; un chiffre juste est écrit tel quel."""
    c = await schema.connecter_proprietaire(base_prete)
    try:
        site = (await ecrire_le_formulaire(c, "delais-zero", _formulaire({"emporter": 0}, 0), "installation:1"))["etablissement_id"]
        assert await _delais(c, site) == (None, None)
        site = (await ecrire_le_formulaire(c, "delais-justes", _formulaire({"emporter": 25}, 40), "installation:1"))["etablissement_id"]
        assert await _delais(c, site) == (25, 40)
    finally:
        await c.close()


@pytest.mark.parametrize("mauvais", [600, 3, 33, 245])
async def test_installation_hors_bornes_refusee(base_prete, mauvais):  # noqa: F811
    """600, 3, 33, 245 : refusés à la saisie (le contrôle du formulaire le dit par champ, 422 à la route) et jamais écrits par la base (tout ou rien)."""
    for f, champ in ((_formulaire({"emporter": mauvais}, 30), "temps_de_preparation.emporter"), (_formulaire({"emporter": 20}, mauvais), "zones.0.delai")):
        assert F.erreurs_de_saisie(F.completer(f)).get(champ) == "chiffre_hors_bornes", (mauvais, champ, F.erreurs_de_saisie(F.completer(f)))
        c = await schema.connecter_proprietaire(base_prete)
        try:
            with pytest.raises(ValueError):
                await ecrire_le_formulaire(c, f"delais-{mauvais}-{champ}", f, "installation:1")
            assert await c.fetchval("SELECT count(*) FROM mark.site WHERE cle = $1", f"delais-{mauvais}-{champ}") == 0
        finally:
            await c.close()


def test_installation_zero_et_vide_ne_sont_pas_des_erreurs():
    for valeur in (0, None):
        assert F.erreurs_de_saisie(F.completer(_formulaire({"emporter": valeur}, valeur))) == {}


@pytest.mark.parametrize("mauvais", [600, 3, 33, 245])
def test_ecran_livraison_hors_bornes_refuse(mauvais):
    """L'écran Livraison (``ZoneDite``) : 600, 3, 33, 245 refusés (422) ; 0 et vide acceptés (écrits vides) ; 5 à 240 par pas de 5 acceptés."""
    with pytest.raises(ValidationError):
        ZoneDite(nom="Nord", forme="communes", delai=mauvais)


@pytest.mark.parametrize("juste", [None, 0, 5, 35, 240])
def test_ecran_livraison_dans_les_bornes(juste):
    assert ZoneDite(nom="Nord", forme="communes", delai=juste).delai == juste
