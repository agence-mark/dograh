"""[.mark] Clôture du moteur, lot 3, écart 9 (DC-2, RE-9), première tranche : les SUITES de l'audit (PRÊT).

1. Le trajet entier, vraie base : le réglage du site écrit (vraie écriture des réglages), puis un tour par la VRAIE porte de la commande (``porte.executer``, source du site,
   comme en production), jamais ``Appel(commerce, quantite_max=10)``.
   Exemple : Client « Onze margherita. » / réglage 10 : Agent « Je ne peux pas en prendre plus de dix à la fois » ; Client « Dix margherita. » : pris.
   Témoin : réglage absent, vingt et une refusées, vingt prises ; trois propositions.
2. Les bornes serveur de la route des réglages (1 à 99 ; 1 à 5), le journal, le cloisonnement entre organisations.
3. Un ``null`` explicite sur un réglage entier est un 422 (colonne NOT NULL), jamais une erreur 500.
"""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from api.app import app
from api.db.bases_clients import connexion as schema
from api.db.bases_clients.restauration_ecran import ecrire_les_reglages
from api.tests.mark.equipe_commun import client_http, sans_preparation_des_organisations  # noqa: F401
from api.tests.mark.test_base_client import base_essai  # noqa: F401
from api.tests.mark.test_contacts_portail import _cle, seconde_base  # noqa: F401
from api.tests.mark.test_restauration_ecran_routes import RACINE, _cas, _donnees

# --------------------------------------------------------------------------- 1. le trajet entier, par la vraie porte


async def _regler(e, **valeurs):
    await ecrire_les_reglages(e.monde.c, e.monde.a, {"reglage": valeurs}, "essai")


async def _commencer(essai_de, **reglages):
    e = await essai_de()
    if reglages:
        await _regler(e, **reglages)
    await e.tour("à emporter", mode_de_retrait="emporter")
    return e


def _plafond(r) -> str | None:
    """L'explication du refus de plafond de la fiche (``plafond_d_operations``), ``None`` si la fiche n'a pas été refusée pour cela."""
    return next((x["explication"] for x in r.get("refus") or [] if x.get("raison") == "plafond_d_operations"), None)


def _trouver(valeur, cle):
    """Toutes les valeurs de ``cle`` dans un retour de la porte, à n'importe quelle profondeur."""
    if isinstance(valeur, dict):
        for k, v in valeur.items():
            if k == cle:
                yield v
            yield from _trouver(v, cle)
    elif isinstance(valeur, (list, tuple)):
        for v in valeur:
            yield from _trouver(v, cle)


async def test_onze_margherita_sont_refusees_quand_le_site_a_regle_dix_et_dix_passent(essai_de):
    e = await _commencer(essai_de, quantite_max=10)
    r = await e.tour("Onze margherita.", ajouter=[{"article": "margherita", "quantite": 11, "variante": "Normale"}])
    assert _plafond(r) == "au plus 6 articles par phrase et 10 par ligne" and not e.p["lignes"], r
    r = await e.tour("Dix margherita.", ajouter=[{"article": "margherita", "quantite": 10, "variante": "Normale"}])
    assert _plafond(r) is None and sum(l["quantite"] for l in e.p["lignes"]) == 10, r


async def test_le_temoin_sans_reglage_vingt_et_une_refusees_et_vingt_prises(essai_de):
    e = await _commencer(essai_de)
    r = await e.tour("Vingt et une margherita.", ajouter=[{"article": "margherita", "quantite": 21, "variante": "Normale"}])
    assert _plafond(r) == "au plus 6 articles par phrase et 20 par ligne" and not e.p["lignes"], r
    r = await e.tour("Vingt margherita.", ajouter=[{"article": "margherita", "quantite": 20, "variante": "Normale"}])
    assert _plafond(r) is None and sum(l["quantite"] for l in e.p["lignes"]) == 20, r


async def _proches(e) -> list:
    r = await e.tour("Une marg.", ajouter=[{"article": "marg", "quantite": 1}])
    trouves = list(_trouver(r, "plus_proches"))
    assert trouves, r
    return trouves[0]


async def test_le_temoin_sans_reglage_trois_propositions_au_plus(essai_de):
    e = await _commencer(essai_de)
    proches = await _proches(e)
    assert len(proches) == 3, proches


async def test_deux_propositions_reglees_deux_propositions_rendues(essai_de):
    e = await _commencer(essai_de, nombre_de_propositions=2)
    proches = await _proches(e)
    assert len(proches) == 2, proches


# --------------------------------------------------------------------------- 2. les routes : bornes, journal, cloisonnement


async def test_les_bornes_serveur_de_la_quantite_et_des_propositions(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    cas = await _cas(db_session, seconde_base)
    url = f"{RACINE}/etablissements/{cas.sites_a[0]}/reglages"
    async with client_http() as c:
        for mauvais in ({"quantite_max": 0}, {"quantite_max": 100}, {"nombre_de_propositions": 0}, {"nombre_de_propositions": 6}):
            r = await c.put(url, json={"reglage": mauvais}, headers=cas.session)
            assert r.status_code == 422, (mauvais, r.status_code)
        # rien n'a été écrit par les refus
        assert (await c.get(url, headers=cas.session)).json()["reglage"]["quantite_max"] == 20
        # les bornes elles-mêmes passent
        for bon in ({"quantite_max": 1}, {"quantite_max": 99}, {"nombre_de_propositions": 1}, {"nombre_de_propositions": 5}):
            assert (await c.put(url, json={"reglage": bon}, headers=cas.session)).status_code == 200, bon


async def test_une_valeur_valide_est_journalisee(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    cas = await _cas(db_session, seconde_base)
    etab = cas.sites_a[0]
    async with client_http() as c:
        assert (await c.put(f"{RACINE}/etablissements/{etab}/reglages", json={"reglage": {"quantite_max": 10, "nombre_de_propositions": 2}}, headers=cas.session)).status_code == 200
        histo = (await c.get(f"{RACINE}/etablissements/{etab}/historique", headers=cas.session)).json()
    ligne = next((h for h in histo["lignes"] if h["objet"] == "resto_reglage"), None)
    assert ligne is not None, histo["lignes"][:2]
    dit = (ligne["avant"] or "") + (ligne["apres"] or "")
    assert "quantite_max" in dit and "nombre_de_propositions" in dit, ligne


async def test_une_autre_organisation_ne_peut_pas_ecrire_le_reglage_d_un_site_qui_n_est_pas_le_sien(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    cas = await _cas(db_session, seconde_base)
    c_b = await schema.connecter(cas.base_b)
    try:
        chez_b = await c_b.fetchval("INSERT INTO mark.site (entreprise_id, cle, nom, fuseau) SELECT id, 'trois', 'trois', 'Europe/Paris' FROM mark.entreprise LIMIT 1 RETURNING id")
    finally:
        await c_b.close()
    assert chez_b not in cas.sites_a
    async with client_http() as c:
        # le compte de l'organisation A vise le site de B : 404, pour les deux réglages
        for corps in ({"quantite_max": 5}, {"nombre_de_propositions": 2}):
            r = await c.put(f"{RACINE}/etablissements/{chez_b}/reglages", json={"reglage": corps}, headers=cas.session)
            assert r.status_code == 404, (corps, r.status_code)
    # rien n'est écrit chez B, ni chez A
    assert await _donnees(cas.base_b, "SELECT 1 FROM mark.resto_reglage") == []
    assert await _donnees(cas.base_a, "SELECT 1 FROM mark.resto_reglage") == []


# --------------------------------------------------------------------------- 3. un null explicite : 422, jamais 500

# Toutes les colonnes de ``resto_reglage`` que l'écran écrit et qui sont NOT NULL (les entiers d'abord). ``plafond_titre_restaurant`` est la seule nullable : « aucun plafond ».
_NON_NULLES = (
    "quantite_max", "nombre_de_propositions", "conservation_client_mois", "filet_retenue_min", "reprise_de_l_alerte_min",
    "prefixe_numero_court", "numero_mode", "prefixe_mixte", "notes_libres", "titre_alcool_exclu", "titre_sans_rendu", "pause_caisse_pause_telephone", "sources", "moyens_paiement",
)


@pytest.mark.parametrize("nom", _NON_NULLES)
async def test_un_null_explicite_sur_un_reglage_non_nul_est_un_422(nom, db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    cas = await _cas(db_session, seconde_base)
    url = f"{RACINE}/etablissements/{cas.sites_a[0]}/reglages"
    async with AsyncClient(transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test") as c:  # un 500 se lit en 500, il ne remonte pas en exception
        r = await c.put(url, json={"reglage": {nom: None}}, headers=cas.session)
    assert r.status_code == 422, (nom, r.status_code)


async def test_le_plafond_du_titre_restaurant_reste_effacable_par_un_null(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    """Le témoin : seule colonne nullable, ``null`` y veut dire « aucun plafond » et reste permis."""
    cas = await _cas(db_session, seconde_base)
    url = f"{RACINE}/etablissements/{cas.sites_a[0]}/reglages"
    async with client_http() as c:
        assert (await c.put(url, json={"reglage": {"plafond_titre_restaurant": 2500}}, headers=cas.session)).status_code == 200
        r = await c.put(url, json={"reglage": {"plafond_titre_restaurant": None}}, headers=cas.session)
        assert r.status_code == 200 and r.json()["reglage"]["plafond_titre_restaurant"] is None
