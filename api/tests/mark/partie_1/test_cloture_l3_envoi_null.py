"""[.mark] Clôture du moteur, lot 3, suites : EnvoiChange (coordinateur 04/12 03 h 26, R-G tranchée au lot 6, même règle que l'écart 9 et F58).

Un ``null`` sur un champ obligatoire du texte envoyé quand l'heure change (``envoi_heure_changee.texte`` ou ``.actif`` : colonnes NOT NULL de ``resto_envoi``,
migration 027) donne 422 avec le nom du champ, jamais 200 sans rien changer, et jamais pour cause de champ inconnu.
Exemple : l'écran (ou un script) envoie ``{"envoi_heure_changee": {"actif": null}}`` : aujourd'hui 200 et rien ne change (le null est ignoré en silence) ;
attendu : 422 « actif », rien d'écrit.

Même famille (un schéma de l'écran qui ignore un null en silence) : ``ProduitDemande.alcool`` (colonnes ``resto_produit.alcool`` et ``resto_surcouche.alcool``
NOT NULL, migrations 030 et 042) : ``{"ref": …, "alcool": null}`` rend 200 sans rien écrire. Attendu : 422 « alcool ». ``allergenes`` garde son ``null``
(« inconnu », distinct de ``[]`` = aucun) : témoin.
"""

from __future__ import annotations

import pytest

from api.db.bases_clients.restauration_ecran import DECLENCHEUR_HEURE_CHANGEE
from api.tests.mark.equipe_commun import client_http, sans_preparation_des_organisations  # noqa: F401
from api.tests.mark.partie_1.test_cloture_l3_faibles_reglages_null import _client_sans_remontee, _executer, _refus_pour_le_null
from api.tests.mark.test_base_client import base_essai  # noqa: F401
from api.tests.mark.test_contacts_portail import seconde_base  # noqa: F401
from api.tests.mark.test_restauration_ecran_routes import RACINE, _cas, _donnees, _importer

TEXTE = "Votre commande est décalée à {heure}."


async def _envois(base: str, etab: int) -> list[tuple]:
    lignes = await _donnees(base, "SELECT texte, actif FROM mark.resto_envoi WHERE site_id = $1 AND declencheur = $2 ORDER BY id", etab, DECLENCHEUR_HEURE_CHANGEE)
    return [(x["texte"], x["actif"]) for x in lignes]


@pytest.mark.parametrize("nom", ("texte", "actif"))
async def test_un_null_sur_un_champ_de_l_envoi_existant_est_un_422(nom, db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    cas = await _cas(db_session, seconde_base)
    etab = cas.sites_a[0]
    await _executer(cas.base_a, "INSERT INTO mark.resto_envoi (site_id, type, declencheur, texte, actif) VALUES ($1, 'sms', $2, $3, true)", etab, DECLENCHEUR_HEURE_CHANGEE, TEXTE)
    async with _client_sans_remontee() as c:
        r = await c.put(f"{RACINE}/etablissements/{etab}/reglages", json={"envoi_heure_changee": {nom: None}}, headers=cas.session)
    _refus_pour_le_null(r, nom)
    assert await _envois(cas.base_a, etab) == [(TEXTE, True)]  # rien d'écrit


async def test_un_null_sur_actif_sans_envoi_existant_est_un_422_et_rien_n_est_cree(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    """Sans ligne d'envoi : aujourd'hui le null devient ``false`` en silence à la création. Attendu : 422, aucune ligne créée."""
    cas = await _cas(db_session, seconde_base)
    etab = cas.sites_a[0]
    async with _client_sans_remontee() as c:
        r = await c.put(f"{RACINE}/etablissements/{etab}/reglages", json={"envoi_heure_changee": {"texte": TEXTE, "actif": None}}, headers=cas.session)
    _refus_pour_le_null(r, "actif")
    assert await _envois(cas.base_a, etab) == []


async def test_un_champ_absent_de_l_envoi_ne_change_rien_temoin(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    """Le témoin : un champ absent (et non ``null``) laisse l'autre intact, 200."""
    cas = await _cas(db_session, seconde_base)
    etab = cas.sites_a[0]
    await _executer(cas.base_a, "INSERT INTO mark.resto_envoi (site_id, type, declencheur, texte, actif) VALUES ($1, 'sms', $2, $3, true)", etab, DECLENCHEUR_HEURE_CHANGEE, TEXTE)
    async with client_http() as c:
        r = await c.put(f"{RACINE}/etablissements/{etab}/reglages", json={"envoi_heure_changee": {"actif": False}}, headers=cas.session)
    assert r.status_code == 200, r.text[:300]
    assert await _envois(cas.base_a, etab) == [(TEXTE, False)]


async def test_un_null_sur_l_alcool_d_un_produit_est_un_422_et_les_allergenes_gardent_leur_null(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    cas = await _cas(db_session, seconde_base)
    etab = cas.sites_a[0]
    url = f"{RACINE}/etablissements/{etab}/carte/produit"
    async with client_http() as c:
        assert (await _importer(c, cas)).status_code == 200
        ref = (await c.get(f"{RACINE}/etablissements/{etab}/carte", headers=cas.session)).json()["produits"][0]["id"]
        assert (await c.put(url, json={"ref": ref, "alcool": True}, headers=cas.session)).status_code == 200
    async with _client_sans_remontee() as c:
        r = await c.put(url, json={"ref": ref, "alcool": None}, headers=cas.session)
        _refus_pour_le_null(r, "alcool")
        # le témoin : ``allergenes`` à null veut dire « inconnu », permis
        assert (await c.put(url, json={"ref": ref, "allergenes": None}, headers=cas.session)).status_code == 200
    assert (await _donnees(cas.base_a, "SELECT alcool FROM mark.resto_surcouche WHERE site_id = $1 AND ref = $2", etab, ref))[0]["alcool"] is True  # rien d'écrit
