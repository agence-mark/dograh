"""[.mark] Lot 4, L4-5, reprise 1 (coordinateur 04/12 22 h 58) : la lecture de l'écran, la publication, la migration des délais.

| Exigence | Test |
|---|---|
| Moyen de l'audit 1 : la règle du bouton à l'ENTRÉE seulement, jamais au rendu ; une zone déjà en base à 33 ou 600 se lit (l'écran Livraison ne fait plus 500) | ``test_moyen_l_ecran_livraison_lit_une_zone_hors_regle`` |
| Famille : aucun rendu de l'écran ne valide avec une règle d'entrée (``ZoneRendue``, les fermetures des réglages) | ``test_famille_rendus_sans_regle_d_entree``, ``test_famille_l_ecran_des_reglages_lit_une_fermeture_au_long_motif`` |
| Q-N10 (b), Pierre : la publication exige le chiffre de l'emporter ET du sur place ouverts ; la livraison ne regarde que ses zones | ``test_q_n10_b_la_base_exige_le_chiffre_de_l_emporter_et_du_sur_place``, ``test_q_n10_b_le_formulaire_exige_le_chiffre_de_l_emporter_et_du_sur_place`` |
| Q-N10 (c), Pierre : migration 075 des délais existants (multiple de 5 au-dessus, vide au-delà de 240, 0 vide) ; montée, descente, montée ; tête unique | ``test_q_n10_c_migration_075`` |

Ex. (b) : Client « Sur place, une margherita. » / Agent « C'est noté, elle sera prête vers douze heures vingt. » (le restaurant a dû saisir son chiffre pour publier).
"""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import asyncpg
import pytest

from api.db.bases_clients import connexion as schema
from api.db.bases_clients.restauration_formulaire import faits_de_l_etablissement
from api.schemas.restauration_ecran import LivraisonRendue, ReglagesRendus
from api.services.gabarits import formulaire as F
from api.tests.mark import test_base_client as BASE
from api.tests.mark import test_restauration_classeur_commande as CLASSEUR
from api.tests.mark.equipe_commun import (  # noqa: F401
    client_http,
    creer_compte,
    entetes,
    sans_preparation_des_organisations,
)
from api.tests.mark.partie_1.aides_briques import descendre_jusqu_a
from api.tests.mark.test_contacts_portail import seconde_base  # noqa: F401
from api.tests.mark.test_restauration_flux import _deux_organisations_avec_des_etablissements

base_essai, base_prete, commerce = BASE.base_essai, BASE.base_prete, CLASSEUR.commerce
RACINE = "/api/v1/restauration/etablissements"
DESCENTES = Path(schema.__file__).parent / "migrations" / "descentes"
MIGRATION = 75  # Q-N10 (c) : la suivante après la 074
# décor (R-C, clôture L4-rouges-2) : la 076 (L4-6) est venue au-dessus ; les plus hautes descendent d'abord (``descendre_jusqu_a``, commun avec la 068 et la 076),
# la 075 se descend et se remonte comme avant, puis ``appliquer_migrations`` remonte la 075 et toutes les plus hautes. Une 077 ne recasse rien.
HAUTES = [m.version for m in schema.migrations() if m.version > MIGRATION]
LONG = "Z" * 90  # plus long que l'entrée de l'écran (80) : écrit par le portail, qui écrit directement dans la base


async def _session(db_session, seconde_base):  # noqa: F811
    cas = await _deux_organisations_avec_des_etablissements(db_session, seconde_base)
    _, jeton = await creer_compte(db_session, f"l45r1-{uuid.uuid4().hex[:8]}@example.com", role="Administrateur", organisations=[cas.a])
    return cas, entetes(jeton)


async def test_moyen_l_ecran_livraison_lit_une_zone_hors_regle(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    """Avant : ``ZoneRendue`` hérite du contrôle 5 à 240 de ``ZoneDite`` : une zone à 33 ou 600 déjà en base fait un 500 à la LECTURE, le restaurateur ne peut ni voir ni
    corriger ses zones. Après : 200, les valeurs telles qu'en base ; l'entrée refuse toujours 33 (422)."""
    cas, session = await _session(db_session, seconde_base)
    etab = cas.sites_a[0]
    c = await schema.connecter(cas.base_a)
    try:
        # décision R-EV7 (99-a-valider, lot 4, migration 077) : la base refuse désormais un délai hors règle ; vérification de remplacement : le refus, puis le décor
        # d'une base d'avant la 077 (la contrainte retirée) pour que la LECTURE d'une zone déjà hors règle reste prouvée
        with pytest.raises(asyncpg.CheckViolationError):
            await c.execute("INSERT INTO mark.resto_zone (site_id, nom, forme, communes, delai) VALUES ($1, 'Refusee', 'communes', '{60057}', 33)", etab)
        proprietaire = await schema.connecter_proprietaire(cas.base_a)
        try:
            await proprietaire.execute("ALTER TABLE mark.resto_zone DROP CONSTRAINT resto_zone_delai_regle")
        finally:
            await proprietaire.close()
        for nom, delai, frais in (("Trente-trois", 33, 200), ("Six cents", 600, 200), (LONG, 30, 150_000)):
            await c.execute("INSERT INTO mark.resto_zone (site_id, nom, forme, communes, delai, frais) VALUES ($1, $2, 'communes', '{60057}', $3, $4)", etab, nom, delai, frais)
    finally:
        await c.close()
    url = f"{RACINE}/{etab}/livraison"
    async with client_http() as h:
        r = await h.get(url, headers=session)
        assert r.status_code == 200, (r.status_code, r.text[:300])
        zones = {z["nom"]: z for z in r.json()["zones"]}
        assert (zones["Trente-trois"]["delai"], zones["Six cents"]["delai"], zones[LONG]["frais"]) == (33, 600, 150_000), zones
        z = zones["Trente-trois"]
        entree = {"zones": [{"id": z["id"], "nom": "Trente-trois", "forme": "communes", "cercle_km": 5, "communes": ["60057"], "delai": 33}]}
        assert (await h.put(f"{url}/zones", json=entree, headers=session)).status_code == 422  # la règle reste à l'entrée


def test_famille_rendus_sans_regle_d_entree():
    """Famille du moyen : les schémas de RENDU de l'écran acceptent ce que la base peut porter (le portail y écrit directement) ; la règle d'entrée reste à l'entrée."""
    zone = {"id": 1, "nom": LONG, "forme": "communes", "delai": 33, "frais": 150_000, "minimum": 2_000_000, "gratuite_des": 2_000_000, "cercle_km": 250.0,
            "communes": [str(i) for i in range(450)], "exclues": [], "ordre": 0}
    for delai in (33, 600, 3):
        assert LivraisonRendue.model_validate({"centre_connu": False, "zones": [{**zone, "delai": delai}], "communes": []}).zones[0].delai == delai
    ferme = {"id": 1, "du": "2026-12-10", "au": "2026-12-09", "motif": "M" * 300}  # tel que ``_fermetures_a_venir`` peut le rendre (au < du d'un jour, motif libre)
    rendu = ReglagesRendus.model_validate({
        "types": [], "reglage": {}, "fermetures": [ferme], "envoi_heure_changee": {}, "sources": [], "prise": "aucune", "caisse_porte_l_etat": False,
    })
    assert rendu.fermetures[0].motif == "M" * 300


async def test_famille_l_ecran_des_reglages_lit_une_fermeture_au_long_motif(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    """Famille : une fermeture au motif de 300 caractères (la colonne est libre) se lit à l'écran des réglages (avant : 500, le rendu héritait du contrôle d'entrée de 120)."""
    cas, session = await _session(db_session, seconde_base)
    etab = cas.sites_a[0]
    c = await schema.connecter(cas.base_a)
    try:
        debut = datetime.now(UTC) + timedelta(days=3)
        await c.execute("INSERT INTO mark.fermeture (site_id, du, au, motif) VALUES ($1, $2, $3, $4)", etab, debut, debut + timedelta(days=1), "M" * 300)
    finally:
        await c.close()
    async with client_http() as h:
        r = await h.get(f"{RACINE}/{etab}/reglages", headers=session)
    assert r.status_code == 200, (r.status_code, r.text[:300])
    assert [f["motif"] for f in r.json()["fermetures"]] == ["M" * 300], r.json()["fermetures"]


async def _type(c, site: int, type_: str, delai: int | None, ouvert: bool = True) -> None:
    await c.execute(
        "INSERT INTO mark.resto_reglage_type (site_id, type, ouvert, delai_annonce) VALUES ($1, $2, $3, $4) "
        "ON CONFLICT (site_id, type) DO UPDATE SET ouvert = $3, delai_annonce = $4", site, type_, ouvert, delai,
    )


async def test_q_n10_b_la_base_exige_le_chiffre_de_l_emporter_et_du_sur_place(commerce):
    """La base (``faits_de_l_etablissement``) : l'emporter à 20, la livraison ouverte SANS ``delai_annonce`` (ses zones portent le chiffre) : rien ne manque ;
    le sur place ouvert sans chiffre : manque ; saisi : rien ne manque ; fermé : il ne compte pas."""
    c, a = commerce.c, commerce.a
    assert (await faits_de_l_etablissement(c, a))["temps_de_preparation"] is True  # avant : la livraison sans delai_annonce manquait
    await _type(c, a, "sur_place", None)
    assert (await faits_de_l_etablissement(c, a))["temps_de_preparation"] is False  # avant : le sur place n'était pas regardé
    await _type(c, a, "sur_place", 15)
    assert (await faits_de_l_etablissement(c, a))["temps_de_preparation"] is True
    await _type(c, a, "emporter", None)
    assert (await faits_de_l_etablissement(c, a))["temps_de_preparation"] is False
    await _type(c, a, "emporter", None, ouvert=False)
    assert (await faits_de_l_etablissement(c, a))["temps_de_preparation"] is True


def test_q_n10_b_le_formulaire_exige_le_chiffre_de_l_emporter_et_du_sur_place():
    """Le formulaire (avant la base) : même règle ; un 0 saisi est vide (la règle du bouton), il manque."""
    base = {"missions": ["prise_de_commande"], "nom_etablissement": "X"}

    def manque(services, preparation):
        return "temps_de_preparation" in F.controler({**base, "services": services, "temps_de_preparation": preparation}).b_manquer

    assert manque(["emporter", "sur_place"], {"emporter": 20})  # avant : le sur place n'était pas regardé
    assert not manque(["emporter", "sur_place"], {"emporter": 20, "sur_place": 15})
    assert not manque(["emporter", "livraison"], {"emporter": 20})  # avant : la livraison exigeait son temps de préparation
    assert not manque(["livraison"], {})
    assert manque(["emporter"], {"emporter": 0})


async def test_q_n10_c_migration_075(base_prete):  # noqa: F811
    """La 075 ramène les délais existants dans la règle du bouton : 33 → 35, 238 → 240, au-delà de 240 → vide, 0 → vide ; les justes et les vides ne bougent
    pas ; zones et ``delai_annonce`` des types. Descente : les valeurs ne reviennent pas (dit dans son commentaire), la version part ; rejouable ; remontée."""
    numeros = [m.version for m in schema.migrations()]
    # décor (R-C) : « tête unique » ne peut plus dire « la 075 est la dernière » (la 076 est au-dessus) ; il reste vérifié tel quel : la 075 une seule fois,
    # un seul fichier 075, et chaque numéro une seule fois (donc une seule tête), la 075 sous la tête
    assert numeros.count(MIGRATION) == 1 and len(list(DESCENTES.parent.glob(f"{MIGRATION:03d}-*.sql"))) == 1, numeros[-3:]
    assert numeros == sorted(set(numeros)) and numeros[-1] >= MIGRATION and numeros[-1 - len(HAUTES)] == MIGRATION, numeros[-3:]
    descente = (DESCENTES / f"{MIGRATION:03d}-descente.sql").read_text(encoding="utf-8")
    assert "ne reviennent pas" in descente, descente[:400]
    c = await schema.connecter_proprietaire(base_prete)
    try:
        async def versions():
            return [r["version"] for r in await c.fetch("SELECT version FROM mark.schema_version ORDER BY version")]

        async def jouer_la_descente():
            await descendre_jusqu_a(c, MIGRATION + 1)  # décor : les plus hautes d'abord
            async with c.transaction():
                await c.execute(descente)

        await jouer_la_descente()
        assert MIGRATION not in await versions() and (await versions())[-1] == MIGRATION - 1
        site = await c.fetchval(
            "WITH e AS (INSERT INTO mark.entreprise (raison_sociale) VALUES ('E') RETURNING id) "
            "INSERT INTO mark.site (entreprise_id, cle, nom, fuseau) SELECT id, 'm75', 'm75', 'Europe/Paris' FROM e RETURNING id"
        )
        avant = {"a": 33, "b": 238, "c": 241, "d": 600, "e": 35, "f": None, "g": 5, "h": 1}
        for nom, delai in avant.items():
            await c.execute("INSERT INTO mark.resto_zone (site_id, nom, forme, communes, delai) VALUES ($1, $2, 'communes', '{x}', $3)", site, nom, delai)
        for type_, delai in (("emporter", 33), ("livraison", 300), ("sur_place", 20)):
            await c.execute("INSERT INTO mark.resto_reglage_type (site_id, type, delai_annonce) VALUES ($1, $2, $3)", site, type_, delai)

        async def zones():
            return {r["nom"]: r["delai"] for r in await c.fetch("SELECT nom, delai FROM mark.resto_zone WHERE site_id = $1", site)}

        async def types():
            return {r["type"]: r["delai_annonce"] for r in await c.fetch("SELECT type, delai_annonce FROM mark.resto_reglage_type WHERE site_id = $1", site)}

        apres_zones = {"a": 35, "b": 240, "c": None, "d": None, "e": 35, "f": None, "g": 5, "h": 5}
        apres_types = {"emporter": 35, "livraison": None, "sur_place": 20}
        assert await schema.appliquer_migrations(c) == [MIGRATION, *HAUTES]
        assert (await zones(), await types()) == (apres_zones, apres_types)
        await jouer_la_descente()
        await jouer_la_descente()  # rejouable
        assert MIGRATION not in await versions()
        assert (await zones(), await types()) == (apres_zones, apres_types)  # sans retour possible des valeurs
        assert await schema.appliquer_migrations(c) == [MIGRATION, *HAUTES]
        assert (await zones(), await types()) == (apres_zones, apres_types)
        assert MIGRATION in await versions() and (await versions())[-1] == numeros[-1]  # décor : la tête après la remontée est la plus haute, la 075 comprise
    finally:
        await c.close()


async def test_q_n10_c_compte_rendu_des_zones_changees(base_prete):  # noqa: F811
    """Précision de Pierre (04/12 23 h) : la 075 liste les restaurants dont une zone a changé (établissement, zone, ancienne valeur, nouvelle valeur), pour les
    prévenir ; aucun envoi automatique. Le compte rendu est le journal du module (``resto_journal``, auteur ``migration:075``) ; une zone dans la règle n'y est pas."""
    descente = (DESCENTES / f"{MIGRATION:03d}-descente.sql").read_text(encoding="utf-8")
    c = await schema.connecter_proprietaire(base_prete)
    try:
        await descendre_jusqu_a(c, MIGRATION + 1)  # décor : les plus hautes d'abord
        async with c.transaction():
            await c.execute(descente)
        site = await c.fetchval(
            "WITH e AS (INSERT INTO mark.entreprise (raison_sociale) VALUES ('E') RETURNING id) "
            "INSERT INTO mark.site (entreprise_id, cle, nom, fuseau) SELECT id, 'cr75', 'Pizzeria du compte rendu', 'Europe/Paris' FROM e RETURNING id"
        )
        ids = {}
        for nom, delai in (("Trente-trois", 33), ("Six cents", 600), ("Juste", 30)):
            ids[nom] = await c.fetchval("INSERT INTO mark.resto_zone (site_id, nom, forme, communes, delai) VALUES ($1, $2, 'communes', '{x}', $3) RETURNING id", site, nom, delai)
        await c.execute("INSERT INTO mark.resto_reglage_type (site_id, type, delai_annonce) VALUES ($1, 'emporter', 33)", site)
        notices: list[str] = []
        c.add_log_listener(lambda _c, message: notices.append(str(message)))
        assert await schema.appliquer_migrations(c) == [MIGRATION, *HAUTES]
        lignes = await c.fetch(
            "SELECT site_id, objet, ligne_id, source, avant, apres FROM mark.resto_journal WHERE auteur = 'migration:075' AND site_id = $1 ORDER BY objet, ligne_id", site)
        vus = {(r["objet"], r["ligne_id"]): (json.loads(r["avant"]), json.loads(r["apres"]), r["source"]) for r in lignes}
        zones = {k: (a.get("nom"), a.get("delai"), b.get("delai"), s) for k, (a, b, s) in vus.items() if k[0] == "resto_zone"}
        assert zones == {("resto_zone", str(ids["Trente-trois"])): ("Trente-trois", 33, 35, "migration"),
                         ("resto_zone", str(ids["Six cents"])): ("Six cents", 600, None, "migration")}, zones
        types = {k: (a.get("delai_annonce"), b.get("delai_annonce")) for k, (a, b, _) in vus.items() if k[0] == "resto_reglage_type"}
        assert types == {("resto_reglage_type", f"{site}:emporter"): (33, 35)}, types
        assert any("Pizzeria du compte rendu" in n and "Trente-trois" in n for n in notices), notices
        # après la migration, une écriture ordinaire n'est plus attribuée à la migration
        await c.execute("UPDATE mark.resto_zone SET delai = 40 WHERE id = $1", ids["Juste"])
        assert await c.fetchval("SELECT count(*) FROM mark.resto_journal WHERE auteur = 'migration:075' AND ligne_id = $1", str(ids["Juste"])) == 0
    finally:
        await c.close()
