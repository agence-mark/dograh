"""[.mark] Chantier final Partie 1, tranche « retenue » : le statut ``retenue`` est invisible au portail (décision d'Evan, 30/11, 00 h 08).

Une commande « retenue » (acceptée par le client, pas encore envoyée : elle part à la fin de l'appel) n'est jamais montrée au portail, et le portail ne peut
pas poser ce statut. Défait le refigeage de la route du 29/11 (``78cbbb3c``). Code seul : aucun texte du gabarit, aucun comportement du modèle.

| Test | Ce qu'il prouve |
|---|---|
| P1 la route | le schéma OpenAPI de la route du statut n'a pas ``retenue`` dans ``de`` ni dans ``vers`` |
| P2 poser | un corps ``de = retenue`` ou ``vers = retenue`` : 422 |
| P3 la ligne retenue | ``nouvelle -> acceptee`` sur une ligne retenue : 404, rien ne change, aucun événement |
| P4 lecture directe | sous le vrai rôle du portail, ni la commande retenue ni ses lignes ne se lisent ; la ``nouvelle`` voisine, oui |
| P5 migration | la 057 se descend deux fois et se remonte : politiques et fonction rendues à l'identique |
| P6 journal | sous le vrai rôle du portail, le journal ne rend aucune ligne d'une retenue ; celles d'une ``nouvelle`` restent |
"""

from __future__ import annotations

import os
import uuid
from urllib.parse import urlsplit

import asyncpg
import pytest

from api.app import app
from api.db.bases_clients import connexion as schema
from api.services.restauration.appel_et_memoire import flux
from api.tests.mark import equipe_commun as _equipe
from api.tests.mark import test_base_client as _base
from api.tests.mark import test_contacts_portail as _contacts
from api.tests.mark.partie_1.aides_briques import descendre_jusqu_a

# Fixtures du dossier reprises par nom, sans import de nom ni rustine de lint.
base_essai = _base.base_essai
base_prete = _base.base_prete
seconde_base = _contacts.seconde_base
sans_preparation_des_organisations = _equipe.sans_preparation_des_organisations
client_http = _equipe.client_http

MOT_DE_PASSE_PORTAIL = "essai-retenue-" + uuid.uuid4().hex[:8]
AJOUT = ("INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, accord_donne_le, dernier_essai_le) "  # décor (clôture lot 1) : les horloges que le statut exige (063)
            "VALUES ($1, $2, $3, 'emporter', 1500, $4, CASE WHEN $4 = 'retenue' THEN now() END, CASE WHEN $4 IN ('nouvelle', 'envoyee') THEN now() END)")
LIGNE = ("INSERT INTO mark.resto_commande_ligne (numero, site_id, rang, code_caisse, nom, quantite, prix_unitaire) VALUES ($1, $2, 1, 'P', 'Pizza', 1, 1500)")


@pytest.fixture(autouse=True)
def flux_court(monkeypatch):
    monkeypatch.setattr(flux, "BLOCAGE_LECTURE_MS", 150)
    monkeypatch.setattr(flux, "NB_BATTEMENTS_MAX", 1)


def _url(etablissement: int, numero: str) -> str:
    return f"/api/v1/restauration/etablissements/{etablissement}/commandes/{numero}/statut"


# --------------------------------------------------------------------------- P1, P2, P3 : la route


def test_route_sans_retenue():
    ouvert = app.openapi()
    corps = ouvert["paths"]["/api/v1/restauration/etablissements/{etablissement_id}/commandes/{numero}/statut"]["post"]["requestBody"]["content"]["application/json"]["schema"]
    schema_ouvert = ouvert["components"]["schemas"][corps["$ref"].rsplit("/", 1)[-1]]["properties"]
    for champ in ("de", "vers"):
        valeurs = schema_ouvert[champ].get("enum") or []
        assert valeurs and "retenue" not in valeurs, (champ, valeurs)
        assert "nouvelle" in valeurs  # le reste du chemin fermé est toujours publié


async def test_poser_retenue_refuse(db_session, seconde_base, sans_preparation_des_organisations):
    from api.tests.mark.test_contacts_portail import _cle
    from api.tests.mark.test_restauration_flux import _deux_organisations_avec_des_etablissements

    cas = await _deux_organisations_avec_des_etablissements(db_session, seconde_base)
    etab = cas.sites_a[0]
    numero = await _commande(cas.base_a, etab, "nouvelle")
    async with client_http() as c:
        depuis = await c.post(_url(etab, numero), json={"de": "retenue", "vers": "annulee"}, headers=_cle(cas.cle_a))
        vers = await c.post(_url(etab, numero), json={"de": "nouvelle", "vers": "retenue"}, headers=_cle(cas.cle_a))
    assert (depuis.status_code, vers.status_code) == (422, 422)
    assert await _statut_de(cas.base_a, numero) == "nouvelle"


async def test_ligne_retenue_404(db_session, seconde_base, sans_preparation_des_organisations):
    """Mini-dialogue : le client réfléchit (« une regina… attendez »), la commande est retenue ; le restaurant clique « accepter » depuis un écran
    resté ouvert. Avant : 409 qui dit ``retenue``. Après : 404, comme si la commande n'existait pas encore pour le portail."""
    from api.tests.mark.test_contacts_portail import _cle
    from api.tests.mark.test_restauration_flux import (
        _deux_organisations_avec_des_etablissements,
        _depuis_le_debut,
        _evenements,
    )

    cas = await _deux_organisations_avec_des_etablissements(db_session, seconde_base)
    etab = cas.sites_a[0]
    numero = await _commande(cas.base_a, etab, "retenue")
    async with client_http() as c:
        r = await c.post(_url(etab, numero), json={"de": "nouvelle", "vers": "acceptee"}, headers=_cle(cas.cle_a))
    assert r.status_code == 404 and r.json()["detail"] == "Order not found.", (r.status_code, r.text)
    assert "retenue" not in r.text
    assert await _statut_de(cas.base_a, numero) == "retenue"
    texte = "".join([m async for m in flux.ecouter(cas.a, [etab], role="equipe", reprise=_depuis_le_debut(etab), nb_battements_max=1)])
    assert [e for e in _evenements(texte) if e["event"] == "commande.statut"] == []


async def _commande(base: str, etablissement: int, statut_depart: str) -> str:
    numero = uuid.uuid4()
    c = await schema.connecter(base)
    try:
        await c.execute(AJOUT, numero, f"C{numero.hex[:3]}", etablissement, statut_depart)
    finally:
        await c.close()
    return str(numero)


async def _statut_de(base: str, numero: str) -> str:
    c = await schema.connecter(base)
    try:
        return await c.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1", uuid.UUID(numero))
    finally:
        await c.close()


# --------------------------------------------------------------------------- P4, P6 : le rôle du portail, sur une vraie base


async def _decor(base_prete) -> dict:
    """Un établissement, une commande ``retenue`` et une ``nouvelle`` (chacune avec une ligne), puis le compte de connexion du portail."""
    c = await schema.connecter_proprietaire(base_prete)
    try:
        await c.execute("INSERT INTO mark.entreprise (raison_sociale) VALUES ('Entreprise')")
        site = await c.fetchval("INSERT INTO mark.site (entreprise_id, cle, nom, fuseau) SELECT id, 'a', 'A', 'Europe/Paris' FROM mark.entreprise RETURNING id")
        autre = await c.fetchval("INSERT INTO mark.site (entreprise_id, cle, nom, fuseau) SELECT id, 'b', 'B', 'Europe/Paris' FROM mark.entreprise RETURNING id")
        numeros = {}
        for statut, lieu in (("retenue", site), ("nouvelle", site), ("retenue", autre)):
            numero = uuid.uuid4()
            await c.execute(AJOUT, numero, f"C{numero.hex[:3]}", lieu, statut)
            await c.execute(LIGNE, numero, lieu)
            numeros[(statut, lieu)] = numero
        role = await c.fetchval("SELECT mark.donner_connexion_portail($1)", MOT_DE_PASSE_PORTAIL)
        assert role == f"{base_prete}_portail_c"
        return {"site": site, "retenue": numeros[("retenue", site)], "nouvelle": numeros[("nouvelle", site)]}
    finally:
        await c.close()


async def _portail(base: str, sites: str) -> asyncpg.Connection:
    """Le portail se connecte pour de bon, avec son compte de connexion, et pose ses établissements."""
    hote = urlsplit(os.environ["DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://", 1)).netloc.rsplit("@", 1)[-1]
    c = await asyncpg.connect(f"postgresql://{base}_portail_c:{MOT_DE_PASSE_PORTAIL}@{hote}/{base}", timeout=5)
    await c.execute(f'SET ROLE "{base}_portail"')
    await c.execute("SELECT set_config('mark.sites_portail', $1, false)", sites)
    return c


async def test_rls_portail_ne_lit_pas_retenue(base_prete):
    ids = await _decor(base_prete)
    c = await _portail(base_prete, "*")
    try:
        commandes = {r["numero"] for r in await c.fetch("SELECT numero FROM mark.resto_commande")}
        lignes = {r["numero"] for r in await c.fetch("SELECT numero FROM mark.resto_commande_ligne")}
        assert commandes == {ids["nouvelle"]}, commandes
        assert lignes == {ids["nouvelle"]}, lignes
        assert await c.fetchval("SELECT count(*) FROM mark.resto_commande WHERE statut = 'retenue'") == 0
    finally:
        await c.close()


async def test_journal_portail_sans_retenue(base_prete):
    ids = await _decor(base_prete)
    proprietaire = await schema.connecter_proprietaire(base_prete)
    try:
        # La retenue part (retenue -> nouvelle) : ses lignes d'avant, comme celle du passage, restent cachées ; ce que la ``nouvelle`` écrit ensuite, non.
        await proprietaire.execute("UPDATE mark.resto_commande SET statut = 'nouvelle', dernier_essai_le = now() WHERE numero = $1", ids["retenue"])  # décor (clôture lot 1) : l'horloge d'essai que « nouvelle » exige (063)
        await proprietaire.execute("UPDATE mark.resto_commande SET statut = 'envoyee' WHERE numero = $1", ids["retenue"])
        vues = await proprietaire.fetch("SELECT ligne_id, avant ->> 'statut' AS avant, apres ->> 'statut' AS apres FROM mark.resto_journal WHERE objet = 'resto_commande'")
        assert any(v["apres"] == "retenue" for v in vues), vues  # le journal du fork garde tout
    finally:
        await proprietaire.close()
    c = await _portail(base_prete, "*")
    try:
        lues = await c.fetch("SELECT ligne_id, avant ->> 'statut' AS avant, apres ->> 'statut' AS apres FROM mark.resto_journal WHERE objet = 'resto_commande'")
    finally:
        await c.close()
    assert not [v for v in lues if "retenue" in (v["avant"], v["apres"])], lues
    assert {v["ligne_id"] for v in lues} == {str(ids["nouvelle"]), str(ids["retenue"])}, lues  # la nouvelle voisine, et la retenue une fois envoyée
    assert [v["apres"] for v in lues if v["ligne_id"] == str(ids["retenue"])] == ["envoyee"], lues


# --------------------------------------------------------------------------- P5 : la migration 057


ETAT = """
SELECT (SELECT coalesce(json_agg(json_build_array(tablename, policyname, cmd, roles::text, qual, with_check) ORDER BY tablename, policyname), '[]'::json)
        FROM pg_policies WHERE schemaname = 'mark' AND tablename IN ('resto_commande', 'resto_commande_ligne', 'resto_journal'))::text AS politiques,
       pg_get_functiondef('mark.resto_ventilation_commandes(bigint, timestamptz)'::regprocedure) AS fonction
"""


async def _etat(c):
    """L'état lu avec le même chemin de recherche à chaque fois : les migrations et les descentes posent le leur, et ``pg_get_expr`` écrit les noms en conséquence."""
    await c.execute("RESET search_path")
    return await c.fetchrow(ETAT)


async def test_migration_057_reversible(base_prete):
    c = await schema.connecter_proprietaire(base_prete)
    try:
        assert await c.fetchval("SELECT 1 FROM mark.schema_version WHERE version = 57") == 1
        monte = await _etat(c)
        assert monte["politiques"].count("retenue") >= 3 and "'retenue'" in monte["fonction"], dict(monte)
        await c.execute("INSERT INTO mark.entreprise (raison_sociale) VALUES ('E')")
        site = await c.fetchval("INSERT INTO mark.site (entreprise_id, cle, nom) SELECT id, 'a', 'A' FROM mark.entreprise LIMIT 1 RETURNING id")
        numero = uuid.uuid4()
        await c.execute(AJOUT, numero, "C1", site, "retenue")

        descendu = []
        for _ in range(2):  # la descente se rejoue
            await descendre_jusqu_a(c, 57)
            descendu.append(await _etat(c))
        assert await c.fetchval("SELECT 1 FROM mark.schema_version WHERE version = 57") is None
        assert descendu[0] == descendu[1]
        assert "retenue" not in descendu[0]["politiques"] and "retenue" not in descendu[0]["fonction"]
        # L'état de la 026 / 028 / 033, pas un autre : la lecture seule du portail et les politiques du fork sont toujours là.
        assert await c.fetchval("SELECT count(*) FROM pg_policies WHERE schemaname = 'mark' AND policyname IN ('resto_commande_portail', 'resto_commande_ligne_portail', 'resto_journal_portail', 'resto_commande_autres', 'resto_commande_ligne_autres', 'resto_journal_autres')") == 6
        assert "'echec'" in descendu[0]["fonction"]  # la liste de la 033 est revenue
        assert await c.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1", numero) == "retenue"  # rien de perdu

        assert 57 in await schema.appliquer_migrations(c)
        remonte = await _etat(c)
        assert remonte["politiques"] == monte["politiques"], (remonte["politiques"], monte["politiques"])
        assert remonte["fonction"] == monte["fonction"]  # rendu à l'identique
        assert await c.fetchval("SELECT count(*) FROM mark.schema_version WHERE version = 57") == 1
    finally:
        await c.close()
