"""[.mark] Clôture du moteur, lot 3, faibles du lot 3, lot 6 « Écran des réglages » (F58) et faibles de l'audit de DC-2, deuxième tranche.

F58 : pour CHAQUE schéma que l'écran des réglages écrit (``PUT …/reglages`` : types, réglage, fermetures, envoi, seuils, imprimante ; ``PUT …/temps``),
un ``null`` envoyé à un champ obligatoire donne 422, jamais 500. Même modèle que l'écart 9, première tranche (``ReglageChange``, 6e49ab2b7) : un champ absent ne change
rien, un ``null`` EXPLICITE sur une colonne NOT NULL est refusé avant toute écriture.
Exemple : l'écran (ou un script) envoie ``{"types": [{"type": "emporter", "ouvert": null}]}`` : aujourd'hui l'UPDATE écrit NULL dans une colonne NOT NULL, erreur 500 ;
attendu : 422, rien d'écrit.

Chaque refus est vérifié pour la BONNE raison : le détail du 422 nomme le champ, et ce n'est jamais un champ inconnu (``extra_forbidden``), faible de l'audit de DC-2
(« les tests null -> 422 étaient déjà verts au rouge pour une autre raison »).

Faibles de l'audit de DC-2 pris ici aussi :
- le cloisonnement propre aux deux réglages neufs (``tolerance_heure_voulue_min``, ``communes_livrees_max``) : écrire et lire chez une autre organisation, ou un site
  inconnu, est refusé (404) ; écrire un site ne touche pas l'autre ;
- le bout en bout jusqu'à la route PUT : le réglage écrit par la route est celui que le moteur lit (``creneau_refuse``, ``verifier_adresse``).
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from zoneinfo import ZoneInfo

import pytest
from httpx import ASGITransport, AsyncClient

from api.app import app
from api.db.bases_clients import connexion as schema
from api.db.bases_clients import restauration_commande as RC
from api.db.bases_clients import restauration_zone as Z
from api.tests.mark import test_restauration_zones as ZONES
from api.tests.mark.equipe_commun import client_http, sans_preparation_des_organisations  # noqa: F401
from api.tests.mark.test_base_client import base_essai  # noqa: F401
from api.tests.mark.test_contacts_portail import _cle, seconde_base  # noqa: F401
from api.tests.mark.test_restauration_classeur_carte import JEUDI_MIDI
from api.tests.mark.test_restauration_ecran_routes import RACINE, _cas, _donnees

PARIS = ZoneInfo("Europe/Paris")


def _client_sans_remontee() -> AsyncClient:
    """Un 500 se lit en 500 (il ne remonte pas en exception dans le test)."""
    return AsyncClient(transport=ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test")


def _refus_pour_le_null(r, nom: str) -> None:
    """Un 422 pour la bonne raison : le détail nomme ``nom`` et aucune erreur n'est un champ inconnu."""
    assert r.status_code == 422, (nom, r.status_code, r.text[:300])
    erreurs = r.json()["detail"]
    assert not any(e.get("type") == "extra_forbidden" for e in erreurs), (nom, erreurs)  # un champ inconnu serait un 422 pour une autre raison
    assert any(nom in e.get("msg", "") or nom in [str(x) for x in e.get("loc", [])] for e in erreurs), (nom, erreurs)


async def _executer(base: str, requete: str, *args):
    c = await schema.connecter(base)
    try:
        return await c.execute(requete, *args)
    finally:
        await c.close()


# --------------------------------------------------------------------------- les types de commande (resto_reglage_type)

# Les colonnes NOT NULL de ``resto_reglage_type`` que l'écran écrit (migration 026). ``delai_annonce`` est nullable : vide = non renseigné (témoin plus bas).
_TYPE_NON_NULLES = ("ouvert", "fin_par_jour", "planifiee_permise", "delai_minimal", "jours_a_l_avance", "annonce")


@pytest.mark.parametrize("nom", _TYPE_NON_NULLES)
async def test_un_null_explicite_sur_un_champ_du_type_est_un_422(nom, db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    cas = await _cas(db_session, seconde_base)
    url = f"{RACINE}/etablissements/{cas.sites_a[0]}/reglages"
    async with _client_sans_remontee() as c:
        r = await c.put(url, json={"types": [{"type": "emporter", nom: None}]}, headers=cas.session)
    _refus_pour_le_null(r, nom)
    assert await _donnees(cas.base_a, "SELECT 1 FROM mark.resto_reglage_type WHERE site_id = $1", cas.sites_a[0]) == []  # rien d'écrit, pas même la ligne du type


async def test_le_delai_annonce_n_est_plus_ecrit_par_l_ecran_des_reglages(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    """Décision du coordinateur (04/12 16 h 4x, V-5, P10 ; règle 2) : le chiffre n'a qu'un écrivain, le bouton du temps d'attente. Le témoin d'avant
    (« ``delai_annonce`` reste effaçable par un null » à l'écran des réglages) est retiré avec cette écriture ; à la place : envoyé ici, ``delai_annonce``
    est un champ inconnu (422), avec un nombre comme avec ``null``, et rien n'est écrit."""
    cas = await _cas(db_session, seconde_base)
    url = f"{RACINE}/etablissements/{cas.sites_a[0]}/reglages"
    async with client_http() as c:
        for valeur in (25, None):
            r = await c.put(url, json={"types": [{"type": "emporter", "delai_annonce": valeur}]}, headers=cas.session)
            assert r.status_code == 422 and any(e.get("type") == "extra_forbidden" for e in r.json()["detail"]), (valeur, r.text[:300])
    assert await _donnees(cas.base_a, "SELECT 1 FROM mark.resto_reglage_type WHERE site_id = $1", cas.sites_a[0]) == []


# --------------------------------------------------------------------------- les seuils de la liaison (resto_liaison) et l'imprimante (resto_imprimante)


@pytest.mark.parametrize("nom", ("alerte_sans_reponse_min", "releve_messages_min"))
async def test_un_null_explicite_sur_un_seuil_est_un_422(nom, db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    cas = await _cas(db_session, seconde_base)
    etab = cas.sites_a[0]
    await _executer(cas.base_a, "INSERT INTO mark.resto_liaison (site_id, prise, etat) VALUES ($1, 'hubrise', 'ok')", etab)
    async with _client_sans_remontee() as c:
        r = await c.put(f"{RACINE}/etablissements/{etab}/reglages", json={"seuils": {nom: None}}, headers=cas.session)
    _refus_pour_le_null(r, nom)
    lu = await _donnees(cas.base_a, "SELECT alerte_sans_reponse_min, releve_messages_min FROM mark.resto_liaison WHERE site_id = $1", etab)
    assert dict(lu[0]) == {"alerte_sans_reponse_min": 5, "releve_messages_min": 5}  # rien d'écrit


@pytest.mark.parametrize("nom", ("mode_planifiee", "minutes_avant"))
async def test_un_null_explicite_sur_l_imprimante_est_un_422(nom, db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    cas = await _cas(db_session, seconde_base)
    etab = cas.sites_a[0]
    await _executer(cas.base_a, "INSERT INTO mark.resto_imprimante (site_id, jeton_empreinte) VALUES ($1, $2)", etab, uuid.uuid4().hex * 2)
    async with _client_sans_remontee() as c:
        r = await c.put(f"{RACINE}/etablissements/{etab}/reglages", json={"imprimante": {nom: None}}, headers=cas.session)
    _refus_pour_le_null(r, nom)
    lu = await _donnees(cas.base_a, "SELECT mode_planifiee, minutes_avant FROM mark.resto_imprimante WHERE site_id = $1", etab)
    assert dict(lu[0]) == {"mode_planifiee": "differe", "minutes_avant": 20}  # rien d'écrit


# --------------------------------------------------------------------------- les schémas déjà sûrs : témoins (422 pour le null, jamais un champ inconnu)


@pytest.mark.parametrize(
    "corps, nom",
    [
        ({"reglage": {"tolerance_heure_voulue_min": None}}, "tolerance_heure_voulue_min"),  # DC-2, deuxième tranche : la bonne raison, cette fois
        ({"reglage": {"communes_livrees_max": None}}, "communes_livrees_max"),
        ({"types": [{"type": None}]}, "type"),
        # V-5 (Evan, 02/12 ; L4-3) : les soirs chargés (``recurrents``) sont retirés avec leur schéma (règle 2) ; leur retrait est vérifié par
        # ``test_restauration_ecran_routes.py::test_les_soirs_charges_n_existent_plus`` (champ inconnu, 422)
        ({"fermetures": [{"du": None, "au": "2027-01-02"}]}, "du"),
        ({"fermetures": [{"du": "2027-01-01", "au": None}]}, "au"),
    ],
)
async def test_un_null_sur_un_champ_obligatoire_des_autres_schemas_est_un_422(corps, nom, db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    cas = await _cas(db_session, seconde_base)
    async with _client_sans_remontee() as c:
        r = await c.put(f"{RACINE}/etablissements/{cas.sites_a[0]}/reglages", json=corps, headers=cas.session)
    _refus_pour_le_null(r, nom)


@pytest.mark.parametrize("nom", ("type", "minutes", "zone_id"))
async def test_un_null_sur_la_puce_du_temps_est_un_422(nom, db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    cas = await _cas(db_session, seconde_base)
    corps = {"type": "emporter", "minutes": 10, nom: None}  # TA-13 (règle 2) : le chiffre ``minutes`` remplace la durée ajoutée ; ``zone_id`` (le bouton d'une zone) a la même garde
    async with _client_sans_remontee() as c:
        r = await c.put(f"{RACINE}/etablissements/{cas.sites_a[0]}/temps", json=corps, headers=cas.session)
    _refus_pour_le_null(r, nom)


# --------------------------------------------------------------------------- DC-2 : le cloisonnement des deux réglages neufs

_NEUFS = ({"tolerance_heure_voulue_min": 5}, {"communes_livrees_max": 3})


async def test_les_deux_reglages_neufs_d_un_site_d_une_autre_organisation_ne_s_ecrivent_ni_ne_se_lisent(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    cas = await _cas(db_session, seconde_base)
    c_b = await schema.connecter(cas.base_b)
    try:
        chez_b = await c_b.fetchval("INSERT INTO mark.site (entreprise_id, cle, nom, fuseau) SELECT id, 'trois', 'trois', 'Europe/Paris' FROM mark.entreprise LIMIT 1 RETURNING id")
    finally:
        await c_b.close()
    assert chez_b not in cas.sites_a
    inconnu = max(cas.sites_a + [chez_b]) + 1000
    async with client_http() as c:
        for site in (chez_b, inconnu):
            for corps in _NEUFS:
                r = await c.put(f"{RACINE}/etablissements/{site}/reglages", json={"reglage": corps}, headers=cas.session)
                assert r.status_code == 404, (site, corps, r.status_code)
            assert (await c.get(f"{RACINE}/etablissements/{site}/reglages", headers=cas.session)).status_code == 404, site
    # rien n'est écrit chez B, ni chez A
    assert await _donnees(cas.base_b, "SELECT 1 FROM mark.resto_reglage") == []
    assert await _donnees(cas.base_a, "SELECT 1 FROM mark.resto_reglage") == []


async def test_les_deux_reglages_neufs_d_un_site_ne_touchent_pas_l_autre_site(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    cas = await _cas(db_session, seconde_base)
    assert len(cas.sites_a) >= 2, cas.sites_a
    un, deux = cas.sites_a[0], cas.sites_a[1]
    async with client_http() as c:
        r = await c.put(f"{RACINE}/etablissements/{un}/reglages", json={"reglage": {"tolerance_heure_voulue_min": 5, "communes_livrees_max": 3}}, headers=cas.session)
        assert r.status_code == 200, r.text[:300]
        lu_un = (await c.get(f"{RACINE}/etablissements/{un}/reglages", headers=cas.session)).json()["reglage"]
        lu_deux = (await c.get(f"{RACINE}/etablissements/{deux}/reglages", headers=cas.session)).json()["reglage"]
    assert (lu_un["tolerance_heure_voulue_min"], lu_un["communes_livrees_max"]) == (5, 3)
    assert (lu_deux["tolerance_heure_voulue_min"], lu_deux["communes_livrees_max"]) == (1, 8)  # les défauts d'aujourd'hui, intacts


# --------------------------------------------------------------------------- DC-2 : le bout en bout, de la route PUT au moteur


def _plus_tard_refuse(r) -> bool:
    return r is not None and bool(r.faits.get("plus_tard_refuse"))


async def test_la_tolerance_ecrite_par_la_route_est_celle_que_le_moteur_lit(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    """Client « Pour dans trois minutes. » / pas de commande pour plus tard : refusée avec la tolérance d'aujourd'hui, prise une fois 5 min réglées PAR L'ÉCRAN."""
    cas = await _cas(db_session, seconde_base)
    etab = cas.sites_a[0]
    c_a = await schema.connecter(cas.base_a)
    try:
        dans_trois = (c_a, etab, "emporter", JEUDI_MIDI + timedelta(minutes=3), JEUDI_MIDI, PARIS)
        assert _plus_tard_refuse(await RC.creneau_refuse(*dans_trois))  # le témoin
        async with client_http() as c:
            assert (await c.put(f"{RACINE}/etablissements/{etab}/reglages", json={"reglage": {"tolerance_heure_voulue_min": 5}}, headers=cas.session)).status_code == 200
        assert not _plus_tard_refuse(await RC.creneau_refuse(*dans_trois))
    finally:
        await c_a.close()


async def test_les_communes_citees_ecrites_par_la_route_sont_celles_que_le_moteur_lit(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    """Client « Livrez-moi à Compiègne. » / hors zone : huit communes citées aujourd'hui, trois une fois trois réglées PAR L'ÉCRAN, les mêmes premières."""
    cas = await _cas(db_session, seconde_base)
    etab = cas.sites_a[0]
    c_a = await schema.connecter(cas.base_a)
    try:
        await c_a.execute("UPDATE mark.site SET adresse_insee = $2 WHERE id = $1", etab, ZONES.SENLIS)
        await c_a.execute("DELETE FROM mark.resto_zone WHERE site_id = $1", etab)
        for nom, forme, communes, rayon, ordre in (("Chantilly", "communes", [ZONES.CHANTILLY], None, 0), ("Centre", "rayon", [], 8, 1)):
            await c_a.execute("INSERT INTO mark.resto_zone (site_id, nom, forme, communes, rayon_km, exclues, frais, delai, ordre) VALUES ($1,$2,$3,$4,$5,$6,200,30,$7)",
                              etab, nom, forme, communes, rayon, [], ordre)

        async def livrees() -> list:
            r = await Z.verifier_adresse(c_a, etab, "7 rue Victor Hugo, Compiègne")
            assert r.statut == "HORS_ZONE", r
            return r.faits["communes_livrees"]

        huit = await livrees()
        assert len(huit) == 8, huit  # le témoin
        async with client_http() as c:
            assert (await c.put(f"{RACINE}/etablissements/{etab}/reglages", json={"reglage": {"communes_livrees_max": 3}}, headers=cas.session)).status_code == 200
        assert await livrees() == huit[:3]
    finally:
        await c_a.close()
