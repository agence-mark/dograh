"""[.mark] Chantier Partie 1, tranche 10B-f2 : DEUX restaurants neufs de suite, sans rien à la main (fiche 10B-f, « Second lecteur » E).

Deux formulaires fictifs différents, sans carte. Pour chacun : installation par le script, puis la carte arrive de la caisse de démo (réponses HubRise
enregistrées, aucun appel réel). Aucune retouche à la main. Ce que le test prouve : aucune valeur du restaurant 1 (nom, commune, adresse, horaires,
plats, numéro) dans ce que le restaurant 2 a reçu, et réciproquement ; le témoin positif (chaque restaurant porte SA valeur) évite un test aveugle.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from api.db import db_client
from api.db.bases_clients import connexion as schema
from api.services.gabarits import installation as I
from api.services.restauration.caisse.caisse_demo import branchement, garde, restaurants
from api.services.restauration.caisse.caisse_demo.transport import TransportDeDemo
from api.services.restauration.caisse.prises import hubrise_traduction as ht
from api.tests.mark.banc_a.commun import carte_de
from api.tests.mark.equipe_commun import sans_preparation_des_organisations
from api.tests.mark.partie_1.test_l17_gabarit import FORMULAIRE_COMPLET
from api.tests.mark.test_base_client import base_essai
from api.tests.mark.test_contacts_portail import seconde_base
from api.tests.mark.test_restauration_caisse_routes import _corps

GABARIT = Path(__file__).resolve().parents[3] / "services" / "gabarits" / "restauration"

SANS_CARTE = {k: v for k, v in FORMULAIRE_COMPLET.items() if k != "carte"}
# 10B-f2 (D4) : zones, paiements et numéros de transfert DIFFÉRENTS d'un restaurant à l'autre (la fuite se cherche aussi dans les variables d'appel, les réglages et les tests).
RESTAURANT_1 = {**SANS_CARTE, "nom_etablissement": "Auberge du Moulin Alpha",
                "zones": [{"nom": "Vallée Alpha", "communes": ["60612"], "minimum": 1850, "frais": 250, "delai": 35}],
                "moyens_paiement": ["carte"], "transfert": {"numero": "+33344110011"},
                "adresse": {"voie": "3 allée des Tilleuls", "code_postal": "60300", "commune": "Senlis", "insee": "60612"},
                "horaires": {str(j): [["11:07", "14:13"], ["18:47", "22:19"]] for j in range(1, 8)}}
RESTAURANT_2 = {**SANS_CARTE, "nom_etablissement": "Le Bosphore Omega",
                "zones": [{"nom": "Rive Omega", "communes": ["60175"], "minimum": 2350, "frais": 390, "delai": 55}],
                "moyens_paiement": ["especes", "cheque"], "transfert": {"numero": "+33344220022"},
                "adresse": {"voie": "88 quai des Mariniers", "code_postal": "60100", "commune": "Creil", "insee": "60175"},
                "horaires": {str(j): [["10:41", "13:29"], ["19:23", "23:37"]] for j in range(1, 8)}}


@pytest.fixture
def demo_allumee(monkeypatch):
    monkeypatch.setenv("CAISSE_DEMO_ACTIVE", "1")
    monkeypatch.setenv("HUBRISE_CLIENT_ID", "id-de-notre-application")
    monkeypatch.setenv("HUBRISE_CLIENT_SECRET", "secret-de-notre-application")


async def _pas_de_pause(_secondes: float) -> None:
    return None


async def _client_sur(db, base: str):
    """Une organisation rattachée à une base DÉJÀ créée (la fixture ``seconde_base`` crée les deux)."""
    import uuid
    from types import SimpleNamespace

    from api.enums import OrganizationConfigurationKey
    from api.tests.mark.equipe_commun import creer_compte, creer_organisation

    org = await creer_organisation(db, f"f2-{uuid.uuid4().hex[:8]}")
    await db.upsert_configuration(org, OrganizationConfigurationKey.BASE_CLIENT.value, {"nom_base": base})
    user, _ = await creer_compte(db, f"f2-{uuid.uuid4().hex[:8]}@example.com", role="Administrateur", organisations=[org])
    user.selected_organization_id = org
    return SimpleNamespace(org=org, user=user, base=base)


async def _site_de(base: str) -> int:
    c = await schema.connecter(base)
    try:
        return await c.fetchval("SELECT max(id) FROM mark.site")
    finally:
        await c.close()


async def _monter(cas, base: str, formulaire: dict, carte: dict) -> dict:
    """Installation par le script, puis la carte de la caisse de démo : aucun geste à la main entre les deux."""
    r = await I.installer_un_restaurant(cas.user, cas.org, formulaire, nom_base=base)
    assert r["echec"] is None, r["echec"]
    etab = await _site_de(base)
    caisse = await restaurants.creer(cas.org, formulaire["nom_etablissement"], carte=carte)
    bilan = await branchement.brancher(cas.org, cas.user.id, caisse["id"], etab, transport=TransportDeDemo(dormir=_pas_de_pause))
    assert bilan["import"] and bilan["import"]["erreur"] is None
    textes = []
    for etape, wid in r["application"]["agents"].items():
        if str(etape).startswith("_"):
            continue
        textes.append(json.dumps((await db_client.get_draft_version(wid)).workflow_json, ensure_ascii=False))
    # 10B-f2 (D4) : ce que l'agent reçoit ENCORE, hors du texte des étapes : les variables d'appel (étiquettes du module, établissement servi), les réglages et les tests générés.
    from api.services.builder.tests_agent import stockage
    from api.services.restauration.appel_et_memoire import etiquettes

    principal = r["application"]["agents"]["accueil"]
    appel = dict(await etiquettes.valeurs(cas.org, principal, {}))
    c = await schema.connecter(base)
    try:  # le numéro que l'appel reçoit vient de la fiche de la base (la copie de l'organisation n'est pas montée dans ce test)
        appel["numero_transfert"] = await c.fetchval("SELECT numero_transfert FROM mark.site WHERE id = $1", etab)
    finally:
        await c.close()
    brouillon = await db_client.get_draft_version(principal)
    reglages = json.dumps(brouillon.workflow_configurations or {}, ensure_ascii=False, default=str)
    tests = " ".join([json.dumps(await stockage.lister(cas.org, wid), ensure_ascii=False, default=str) for etape, wid in r["application"]["agents"].items() if not str(etape).startswith("_")])
    return {"texte": " ".join(textes), "carte": carte, "appel": json.dumps(appel, ensure_ascii=False), "reglages": reglages, "tests": tests}


def _noms_de_la_carte(carte: dict) -> set[str]:
    return {x["nom"].strip().lower() for cle in ("produits", "categories") for x in carte.get(cle, []) if len(x.get("nom", "").strip()) >= 6}


async def test_deux_restaurants_neufs_sans_retouche_aucune_valeur_de_l_un_chez_l_autre(db_session, seconde_base, sans_preparation_des_organisations, demo_allumee, monkeypatch):
    base_1, base_2 = seconde_base
    sha_avant = hashlib.sha256((GABARIT / "textes/gemma-4/contrats/6.json").read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    cas_1 = await _client_sur(db_session, base_1)
    cas_2 = await _client_sur(db_session, base_2)

    async def est_labo(o):
        return o in (cas_1.org, cas_2.org)

    monkeypatch.setattr(garde, "organisation_est_labo", est_labo)
    carte_1 = ht.carte_de_hubrise(_corps("04-carte-relue.json")).carte
    carte_2 = copy.deepcopy(carte_de("kebab-demo"))
    un = await _monter(cas_1, base_1, RESTAURANT_1, carte_1)
    deux = await _monter(cas_2, base_2, RESTAURANT_2, carte_2)

    valeurs_1 = ["Auberge du Moulin Alpha", "Senlis", "allée des Tilleuls", "11:07", "18:47", "22:19", "Vallée Alpha", "+33344110011", *sorted(_noms_de_la_carte(carte_1) - _noms_de_la_carte(carte_2))[:5]]
    valeurs_2 = ["Le Bosphore Omega", "Creil", "quai des Mariniers", "10:41", "19:23", "23:37", "Rive Omega", "+33344220022", *sorted(_noms_de_la_carte(carte_2) - _noms_de_la_carte(carte_1))[:5]]
    assert un["texte"].count("Senlis") and deux["texte"].count("Creil")  # témoin : chacun porte SA commune (un test sans témoin ne voit rien)
    assert "Auberge du Moulin Alpha" in un["texte"] and "Le Bosphore Omega" in deux["texte"]
    # témoins des variables d'appel : chacun dit SA zone, SON transfert, SES moyens de paiement (jamais « carte et espèces » par défaut)
    assert "Vallée Alpha" in un["appel"] and "+33344110011" in un["appel"] and "carte" in un["appel"] and "espèces" not in un["appel"], un["appel"]
    assert "Rive Omega" in deux["appel"] and "+33344220022" in deux["appel"] and "espèces" in deux["appel"] and "chèque" in deux["appel"], deux["appel"]
    fuites = [(v, "1 chez 2", ou) for v in valeurs_1 for ou in ("texte", "appel", "reglages", "tests") if v.lower() in deux[ou].lower()]
    fuites += [(v, "2 chez 1", ou) for v in valeurs_2 for ou in ("texte", "appel", "reglages", "tests") if v.lower() in un[ou].lower()]
    assert not fuites, fuites
    assert hashlib.sha256((GABARIT / "textes/gemma-4/contrats/6.json").read_bytes().replace(b"\r\n", b"\n")).hexdigest() == sha_avant
