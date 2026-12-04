"""[.mark] Clôture du moteur, lot 3, écart 9 (DC-2, INV-51), deuxième tranche : la tolérance de l'heure voulue, le nombre de communes livrées citées, et les moyens de paiement
par défaut sont des RÉGLAGES DU SITE (``resto_reglage``), avec les valeurs d'aujourd'hui pour défaut (P11).

Décision du coordinateur « DC-2/RE-9, où vont les chiffres » (métier -> réglage du site) et bloc « DC-2 tranche 2 » du 04/12 00 h 28. Même modèle que la tranche 1 (migration 066,
``test_cloture_l3_reglages_1`` et ses suites) : même table, bornes serveur, ``null`` -> 422, réglage lu à chaque usage.

Exemples :
- Client « Pour dans trois minutes. » / le restaurant ne prend pas de commande pour plus tard : avec la tolérance d'aujourd'hui (1 min), c'est une commande pour plus tard, refusée ;
  réglée à 5 min, c'est « tout de suite » : prise.
- Client « Livrez-moi à Compiègne. » / hors zone : Agent « Nous ne livrons pas à Compiègne ; nous livrons Senlis, Chantilly… » : huit communes citées au plus aujourd'hui,
  trois si le restaurant a réglé trois.
- Les moyens de paiement : déjà un réglage du site (027, écran, formulaire) ; seul le défaut sans ligne de réglage reste dans le code (carte et espèces), comme le défaut de la
  quantité maximale à la tranche 1. Témoin ici : défaut sans ligne, et réglage écrit -> lu.
"""

from __future__ import annotations

from datetime import timedelta
from zoneinfo import ZoneInfo

import pytest
from httpx import ASGITransport, AsyncClient

from api.app import app
from api.db.bases_clients import restauration_commande as RC
from api.db.bases_clients import restauration_zone as Z
from api.db.bases_clients.restauration_ecran import ecrire_les_reglages, reglages_pour_l_ecran
from api.db.bases_clients.restauration_reglage import PAR_DEFAUT_DU_MODULE, reglages_de_paiement
from api.tests.mark import test_base_client as BASE
from api.tests.mark import test_restauration_classeur_commande as CLASSEUR
from api.tests.mark import test_restauration_zones as ZONES
from api.tests.mark.equipe_commun import client_http, sans_preparation_des_organisations  # noqa: F401
from api.tests.mark.test_contacts_portail import _cle, seconde_base  # noqa: F401
from api.tests.mark.test_restauration_classeur_carte import JEUDI_MIDI
from api.tests.mark.test_restauration_ecran_routes import RACINE, _cas

# Les fixtures du classeur, reprises par affectation (jamais d'import qui ne sert qu'à les enregistrer).
base_essai, base_prete, commerce = BASE.base_essai, BASE.base_prete, CLASSEUR.commerce

PARIS = ZoneInfo("Europe/Paris")


async def _regler(commerce, **valeurs):
    await ecrire_les_reglages(commerce.c, commerce.a, {"reglage": valeurs}, "essai")


# --------------------------------------------------------------------------- les défauts : les valeurs d'aujourd'hui


def test_les_defauts_sont_ceux_d_aujourd_hui():
    assert (PAR_DEFAUT_DU_MODULE["tolerance_heure_voulue_min"], PAR_DEFAUT_DU_MODULE["communes_livrees_max"]) == (1, 8)


async def test_l_ecran_rend_et_ecrit_les_deux_reglages(commerce):
    lu = (await reglages_pour_l_ecran(commerce.c, commerce.a))["reglage"]
    assert (lu["tolerance_heure_voulue_min"], lu["communes_livrees_max"]) == (1, 8)
    await _regler(commerce, tolerance_heure_voulue_min=5, communes_livrees_max=3)
    lu = (await reglages_pour_l_ecran(commerce.c, commerce.a))["reglage"]
    assert (lu["tolerance_heure_voulue_min"], lu["communes_livrees_max"]) == (5, 3)


# --------------------------------------------------------------------------- la tolérance de l'heure voulue (restauration_commande.creneau_refuse)


async def _creneau(commerce, dans_minutes: float):
    return await RC.creneau_refuse(commerce.c, commerce.a, "emporter", JEUDI_MIDI + timedelta(minutes=dans_minutes), JEUDI_MIDI, PARIS)


def _plus_tard_refuse(r) -> bool:
    return r is not None and bool(r.faits.get("plus_tard_refuse"))


async def test_le_temoin_sans_reglage_une_minute_de_tolerance(commerce):
    """Le restaurant ne prend pas de commande pour plus tard (défaut du type). Une minute pile : « tout de suite » ; trois minutes : pour plus tard, refusée."""
    assert not _plus_tard_refuse(await _creneau(commerce, 1))
    assert _plus_tard_refuse(await _creneau(commerce, 3))


async def test_une_tolerance_reglee_a_cinq_minutes_prend_trois_minutes_pour_tout_de_suite(commerce):
    await _regler(commerce, tolerance_heure_voulue_min=5)
    assert not _plus_tard_refuse(await _creneau(commerce, 3))
    assert not _plus_tard_refuse(await _creneau(commerce, 5))
    assert _plus_tard_refuse(await _creneau(commerce, 6))  # au-delà de la tolérance réglée : pour plus tard, refusée comme avant


async def test_la_tolerance_est_lue_a_chaque_usage(commerce):
    """Hors d'un appel, la ligne de réglage est relue à chaque contrôle : le réglage changé vaut au contrôle suivant."""
    assert _plus_tard_refuse(await _creneau(commerce, 3))
    await _regler(commerce, tolerance_heure_voulue_min=5)
    assert not _plus_tard_refuse(await _creneau(commerce, 3))
    await _regler(commerce, tolerance_heure_voulue_min=1)
    assert _plus_tard_refuse(await _creneau(commerce, 3))


# --------------------------------------------------------------------------- les communes livrées citées (restauration_zone.verifier_adresse)


async def _zones_de_senlis(commerce):
    """Deux zones autour de Senlis : Chantilly nommée, et un rayon de huit kilomètres (bien plus de huit communes livrées)."""
    c, a = commerce.c, commerce.a
    await c.execute("UPDATE mark.site SET adresse_insee = $2 WHERE id = $1", a, ZONES.SENLIS)
    await c.execute("DELETE FROM mark.resto_zone WHERE site_id = $1", a)
    for nom, forme, communes, rayon, ordre in (("Chantilly", "communes", [ZONES.CHANTILLY], None, 0), ("Centre", "rayon", [], 8, 1)):
        await c.execute("INSERT INTO mark.resto_zone (site_id, nom, forme, communes, rayon_km, exclues, frais, delai, ordre) VALUES ($1,$2,$3,$4,$5,$6,200,30,$7)",
                        a, nom, forme, communes, rayon, [], ordre)


async def _livrees(commerce) -> list:
    r = await Z.verifier_adresse(commerce.c, commerce.a, "7 rue Victor Hugo, Compiègne")
    assert r.statut == "HORS_ZONE" and r.faits["commune"]["nom"] == "Compiègne", r
    return r.faits["communes_livrees"]


async def test_le_temoin_sans_reglage_huit_communes_citees(commerce):
    await _zones_de_senlis(commerce)
    livrees = await _livrees(commerce)
    assert len(livrees) == 8 and livrees[0] == "Chantilly", livrees


async def test_trois_communes_reglees_trois_communes_citees_les_premieres(commerce):
    await _zones_de_senlis(commerce)
    huit = await _livrees(commerce)
    await _regler(commerce, communes_livrees_max=3)
    assert await _livrees(commerce) == huit[:3]  # les mêmes, dans le même ordre (les plus proches d'abord), coupées au nombre réglé
    await _regler(commerce, communes_livrees_max=20)
    assert len(await _livrees(commerce)) > 8  # le réglage relevé : plus de huit communes citées


# --------------------------------------------------------------------------- les moyens de paiement par défaut (déjà un réglage du site : témoin)


async def test_les_moyens_par_defaut_sans_ligne_de_reglage_puis_le_reglage_du_site(commerce):
    """Le site B n'a pas de ligne de réglage : carte et espèces (le défaut d'aujourd'hui). Réglé à « espèces » seul : lu tel quel."""
    assert (await reglages_de_paiement(commerce.c, commerce.b))["moyens_paiement"] == ["carte", "especes"]
    await ecrire_les_reglages(commerce.c, commerce.b, {"reglage": {"moyens_paiement": ["especes"]}}, "essai")
    assert (await reglages_de_paiement(commerce.c, commerce.b))["moyens_paiement"] == ["especes"]


# --------------------------------------------------------------------------- les routes : bornes, null -> 422


async def test_les_bornes_serveur_de_la_tolerance_et_des_communes(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    cas = await _cas(db_session, seconde_base)
    url = f"{RACINE}/etablissements/{cas.sites_a[0]}/reglages"
    async with client_http() as c:
        for mauvais in ({"tolerance_heure_voulue_min": 0}, {"tolerance_heure_voulue_min": 16}, {"communes_livrees_max": 0}, {"communes_livrees_max": 21}):
            r = await c.put(url, json={"reglage": mauvais}, headers=cas.session)
            assert r.status_code == 422, (mauvais, r.status_code)
        lu = (await c.get(url, headers=cas.session)).json()["reglage"]
        assert (lu["tolerance_heure_voulue_min"], lu["communes_livrees_max"]) == (1, 8)  # rien n'a été écrit par les refus
        for bon in ({"tolerance_heure_voulue_min": 1}, {"tolerance_heure_voulue_min": 15}, {"communes_livrees_max": 1}, {"communes_livrees_max": 20}):
            assert (await c.put(url, json={"reglage": bon}, headers=cas.session)).status_code == 200, bon


@pytest.mark.parametrize("nom", ("tolerance_heure_voulue_min", "communes_livrees_max"))
async def test_un_null_explicite_sur_les_nouveaux_reglages_est_un_422(nom, db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    cas = await _cas(db_session, seconde_base)
    url = f"{RACINE}/etablissements/{cas.sites_a[0]}/reglages"
    async with AsyncClient(transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test") as c:
        r = await c.put(url, json={"reglage": {nom: None}}, headers=cas.session)
    assert r.status_code == 422, (nom, r.status_code)
