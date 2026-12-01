"""[.mark] Chantier Partie 1, tranche 10B-f2 (correctifs de l'audit) : ce que dit l'agent suit ce que la base dit, jamais le formulaire figé à l'installation.

Consigne d'Evan : « un nouveau restau se configure en quelques clics, que des valeurs dynamiques ». Le modèle parle ; le code donne les faits et bloque.

* D1 : le prompt écrit à l'installation (« non renseigné », « On ne mange pas sur place ») est réécrit quand la fiche ou les services changent ; la mise en ligne
  est refusée tant que le brouillon porte encore le marqueur d'un trou vide ;
* D2 : des horaires vides refusent la mise en ligne ; à l'appel ils ne disent jamais « ouvert » ; un paiement non donné est « non renseigné », jamais « carte et espèces » ;
* D3 : une zone sans minimum n'est pas perdue (ses communes, ses frais, son délai), elle est signalée « à compléter » et refuse la mise en ligne ;
* D4 : X24 et le test « deux restaurants » couvrent les numéros, heures, montants, rues, et les variables d'appel, réglages et tests générés.
"""

from __future__ import annotations

import ast
from pathlib import Path

from api.db import db_client
from api.services.gabarits import installation as I
from api.tests.mark.equipe_commun import sans_preparation_des_organisations
from api.tests.mark.partie_1.test_l17_gabarit import FORMULAIRE_COMPLET, _client_avec_sa_base
from api.tests.mark.test_base_client import base_essai

API = Path(__file__).resolve().parents[3]
NON_RENSEIGNE = "non renseigné, tu ne peux pas le confirmer"
PAS_SUR_PLACE = "On ne mange pas sur place"


def _feuilles(o, sortie: list[str]) -> list[str]:
    if isinstance(o, dict):
        for v in o.values():
            _feuilles(v, sortie)
    elif isinstance(o, list):
        for v in o:
            _feuilles(v, sortie)
    elif isinstance(o, str):
        sortie.append(o)
    return sortie


async def _brouillon_dit(wid: int) -> str:
    return "\n".join(_feuilles((await db_client.get_draft_version(wid)).workflow_json, []))


async def _refus(cas, wid: int) -> dict | None:
    from api.services.builder.tests_agent.publication import verifier_avant_publication

    workflow = await db_client.get_workflow(wid, organization_id=cas.org)
    return await verifier_avant_publication(workflow, await db_client.get_draft_version(wid), cas.org, cas.user.id)


def _codes(refus: dict | None) -> set[str]:
    return {t["code"] for t in (refus or {}).get("tests_obligatoires", [])}


async def _installer_au_nom_seul(db_session, base_essai):
    cas = await _client_avec_sa_base(db_session, base_essai)
    r = await I.installer_un_restaurant(cas.user, cas.org, {"nom_etablissement": "Chez Neuf"}, nom_base=base_essai)
    assert r["echec"] is None, r["echec"]
    return cas, r["application"]["agents"]["accueil"]


async def _completer_dans_la_base(base: str) -> None:
    """Ce que font la fiche et les réglages du portail : la commune, la salle et l'emporter ouverts, des horaires (D2 n'est pas le sujet ici)."""
    from api.db.bases_clients import connexion as schema

    c = await schema.connecter(base)
    try:
        await c.execute("UPDATE mark.site SET adresse_commune = 'Creil', adresse_cp = '60100', adresse_insee = '60175', adresse_voie = '9 rue des Tilleuls'")
        await c.execute("UPDATE mark.resto_reglage_type SET ouvert = true WHERE type IN ('emporter', 'sur_place')")
        site = await c.fetchval("SELECT id FROM mark.site")
        await c.execute("INSERT INTO mark.horaire (site_id, jour, ouverture, fermeture) SELECT $1, j, '11:00', '23:00' FROM generate_series(1, 7) j", site)
    finally:
        await c.close()


# --------------------------------------------------------------------------- D1 : le prompt suit la base


async def test_d1_le_prompt_installe_au_nom_seul_est_reecrit_quand_on_complete_la_fiche(db_session, base_essai):
    """Nom seul installé ; commune, emporter et salle complétés dans la base ; la réécriture (celle des enregistrements de la fiche) passe : le brouillon ne dit
    plus ni « non renseigné » ni « On ne mange pas sur place », et la mise en ligne ne porte plus le refus du texte périmé."""
    from api.services.gabarits import actualisation as A

    cas, wid = await _installer_au_nom_seul(db_session, base_essai)
    avant = await _brouillon_dit(wid)
    assert NON_RENSEIGNE in avant
    await _completer_dans_la_base(base_essai)
    await A.actualiser_les_textes(cas.org)
    apres = await _brouillon_dit(wid)
    assert NON_RENSEIGNE not in apres and PAS_SUR_PLACE not in apres, [l for l in apres.splitlines() if NON_RENSEIGNE in l or PAS_SUR_PLACE in l]
    assert "Creil" in apres and "On mange en salle" in apres
    assert "texte_non_a_jour" not in _codes(await _refus(cas, wid))


async def test_d1_sans_reecriture_la_mise_en_ligne_est_refusee_avec_sa_raison(db_session, base_essai):
    """La base est complétée mais le prompt ne l'a pas suivi : refus lisible, que l'équipe seule force (comme les tests générés rouges)."""
    from api.services.gabarits.diffusion import tests_generes_rouges

    cas, wid = await _installer_au_nom_seul(db_session, base_essai)
    await _completer_dans_la_base(base_essai)
    refus = await _refus(cas, wid)
    assert "texte_non_a_jour" in _codes(refus), _codes(refus)
    dit = " ".join(e["message"] for e in refus["errors"]).casefold()
    assert "textes de l'agent à réécrire" in dit and "non renseigné" in dit, dit
    assert any(t["code"] == "texte_non_a_jour" for t in tests_generes_rouges(refus))


async def test_d1_enregistrer_la_fiche_reecrit_le_prompt(db_session, base_essai):
    """Le chemin réel de la fiche (``stockage.enregistrer_un_etablissement``, appelé par la route) réécrit le prompt : la commune est dite tout de suite."""
    from api.schemas.etablissements import Etablissement
    from api.schemas.organization_preferences import AdresseEtablissement
    from api.services.etablissements import stockage

    cas, wid = await _installer_au_nom_seul(db_session, base_essai)
    assert "Creil" not in await _brouillon_dit(wid)
    fiche = Etablissement(id="chez-neuf", nom="Chez Neuf", adresse=AdresseEtablissement(code_postal="60100", code_insee="60175", commune="Creil", voie="9 rue des Tilleuls"))
    await stockage.enregistrer_un_etablissement(cas.org, fiche, "essai")
    apres = await _brouillon_dit(wid)
    assert "à Creil" in apres and "à (non renseigné" not in apres  # la commune suit ; le lieu reste « non renseigné » tant qu'aucun service n'est ouvert


async def test_d1_un_service_ouvert_reecrit_aussi_la_phrase_du_lieu(db_session, base_essai):
    """Les services (réglages du portail) changent ce que dit le prompt du lieu : réécrit par la même porte."""
    from api.db.bases_clients import connexion as schema
    from api.services.gabarits import actualisation as A

    cas, wid = await _installer_au_nom_seul(db_session, base_essai)
    c = await schema.connecter(base_essai)
    try:
        await c.execute("UPDATE mark.resto_reglage_type SET ouvert = true WHERE type = 'sur_place'")
    finally:
        await c.close()
    await A.actualiser_les_textes(cas.org)
    apres = await _brouillon_dit(wid)
    assert PAS_SUR_PLACE not in apres and "On mange en salle" in apres


# Les gestes qui écrivent la fiche ou les services d'un établissement, hors couche de données : chacun réécrit le prompt (Q1 de Pierre : « un autre chemin ? »).
ECRIVAINS_DE_LA_FICHE = {
    "ecrire_un_etablissement": {"services/etablissements/stockage.py"},
    "ecrire_etablissements": {"services/etablissements/stockage.py", "routes/base_client.py"},  # base_client : le versement d'un miroir dans une base NEUVE (aucun agent installé n'y est lu)
    "ecrire_les_reglages": {"routes/restauration_ecran.py", "routes/builder_c2.py"},  # builder_c2 : réglages des sous-agents (homonyme, autre sujet)
}
SANS_AGENT_INSTALLE = {"routes/base_client.py", "routes/builder_c2.py"}


def _sources_hors_tests() -> dict[str, str]:
    return {p.relative_to(API).as_posix(): p.read_text(encoding="utf-8") for p in API.rglob("*.py")
            if p.relative_to(API).parts[0] not in {"tests", "alembic", "db"}}


def _appelle(source: str, nom: str) -> bool:
    return any(isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", None)) == nom for n in ast.walk(ast.parse(source)))


def test_d1_tout_geste_qui_ecrit_la_fiche_ou_les_services_passe_par_la_reecriture():
    """Inventaire : l'ensemble des appelants est celui qu'on connaît, et chacun (hors versement dans une base neuve et homonyme) appelle ``actualiser_les_textes``."""
    sources = _sources_hors_tests()
    for geste, permis in ECRIVAINS_DE_LA_FICHE.items():
        appelants = {f for f, s in sources.items() if _appelle(s, geste)}
        assert appelants == permis, (geste, sorted(appelants))
        for f in permis - SANS_AGENT_INSTALLE:
            assert "actualiser_les_textes" in sources[f], (geste, f)


def test_d1_sans_aucun_service_connu_la_phrase_du_lieu_ne_dit_pas_qu_on_ne_mange_pas_sur_place():
    """Aucun service dit : le prompt ne l'affirme pas (« On ne mange pas sur place » serait un fait inventé) ; avec des services sans salle, il le dit."""
    from api.services.gabarits import trous as T

    assert PAS_SUR_PLACE not in T.phrase_du_lieu({"services": []}) and NON_RENSEIGNE in T.phrase_du_lieu({})
    assert T.phrase_du_lieu({"services": ["emporter"]}).startswith(PAS_SUR_PLACE)
    assert T.phrase_du_lieu({"services": ["sur_place"]}).startswith("On mange en salle")


# --------------------------------------------------------------------------- D2 : horaires et paiements vides ne sont jamais dits comme des faits


async def _installer_complete_sans_horaires(db_session, base_essai):
    """Commune, emporter et salle donnés au formulaire ; ni horaires ni moyens de paiement (le restaurateur n'a rien coché)."""
    cas = await _client_avec_sa_base(db_session, base_essai)
    f = {"nom_etablissement": "Chez Neuf", "missions": ["renseignements"], "services": ["emporter", "sur_place"],
         "adresse": {"voie": "9 rue des Tilleuls", "code_postal": "60100", "commune": "Creil", "insee": "60175"}}
    r = await I.installer_un_restaurant(cas.user, cas.org, f, nom_base=base_essai)
    assert r["echec"] is None, r["echec"]
    return cas, r["application"]["agents"]["accueil"]


async def test_d2_des_horaires_vides_refusent_la_mise_en_ligne_avec_leur_raison(db_session, base_essai):
    """L'installation passe, la mise en ligne non : « horaires » est refusé comme la commune, et cesse de l'être dès que des horaires sont saisis."""
    from api.db.bases_clients import connexion as schema

    cas, wid = await _installer_complete_sans_horaires(db_session, base_essai)
    assert "donnee_manquante_horaires" in _codes(await _refus(cas, wid))
    c = await schema.connecter(base_essai)
    try:
        await c.execute("INSERT INTO mark.horaire (site_id, jour, ouverture, fermeture) SELECT id, 1, '11:00', '23:00' FROM mark.site")
    finally:
        await c.close()
    assert "donnee_manquante_horaires" not in _codes(await _refus(cas, wid))


async def test_d2_sans_horaires_etat_combine_ne_dit_pas_ouvert_et_la_porte_de_commande_refuse(db_session, base_essai):
    """À toute heure, sans horaires : jamais « ouvert » ; la raison est un fait (« horaires non renseignés »), et la prise de commande refuse avec ce fait.
    Avec des horaires, rien ne change (hors plage : fermé par les horaires ; dans la plage : ouvert)."""
    from datetime import UTC, datetime

    from api.db.bases_clients import connexion as schema
    from api.db.bases_clients.restauration_carte import etat_combine
    from api.db.bases_clients.restauration_commande import creneau_refuse
    from zoneinfo import ZoneInfo

    await _installer_complete_sans_horaires(db_session, base_essai)
    c = await schema.connecter(base_essai)
    try:
        site = await c.fetchval("SELECT id FROM mark.site")
        await c.execute("UPDATE mark.resto_reglage_type SET ouvert = true WHERE type = 'emporter'")
        trois_heures, quinze_heures = datetime(2026, 12, 2, 2, 0, tzinfo=UTC), datetime(2026, 12, 2, 14, 0, tzinfo=UTC)
        for moment in (trois_heures, quinze_heures):
            etat = await etat_combine(c, site, "emporter", moment)
            assert etat["ouvert"] is False and etat["raison"] == "horaires_non_renseignes", etat
        refus = await creneau_refuse(c, site, "emporter", None, quinze_heures, ZoneInfo("Europe/Paris"))
        assert refus is not None and refus.statut == "FERME" and refus.faits["raison"] == "horaires_non_renseignes", refus
        await c.execute("INSERT INTO mark.horaire (site_id, jour, ouverture, fermeture) SELECT $1, j, '11:00', '23:00' FROM generate_series(1, 7) j", site)
        assert (await etat_combine(c, site, "emporter", trois_heures))["raison"] == "ferme_horaires"
        assert (await etat_combine(c, site, "emporter", quinze_heures))["ouvert"] is True
    finally:
        await c.close()


def test_d2_au_decroche_des_horaires_non_renseignes_ne_disent_ni_ouvert_ni_ferme():
    """L'état injecté au décroché est le fait « non renseigné » : ni « fermé » (faux : on ne sait pas) ni une annonce de fermeture."""
    from api.services.pipecat.etat_ouverture import etat_de_la_caisse_au_decroche

    sortie = etat_de_la_caisse_au_decroche({}, {"ouvert": False, "etat": "NON_RENSEIGNE", "reprise": None, "modes": {}})
    assert NON_RENSEIGNE in sortie["etat_ouverture"] and sortie["annonce_ouverture"] == "" and sortie["reouverture"] == ""


async def test_d2_installer_au_nom_seul_ne_dit_pas_carte_et_especes(db_session, base_essai, monkeypatch):
    """Aucun moyen de paiement donné : l'installation écrit « aucun » dans la base, le modèle lit « non renseigné » (jamais « par carte et en espèces »). Rien n'est inséré à la main."""
    from api.services.base_client import rattachement
    from api.services.etablissements import appel as appel_etablissement
    from api.services.restauration.appel_et_memoire import etiquettes
    from api.db.bases_clients import connexion as schema

    cas, _wid = await _installer_complete_sans_horaires(db_session, base_essai)

    async def la_base(_organisation):
        return base_essai

    async def aucun_choix(*_args, **_kwargs):
        return None

    monkeypatch.setattr(rattachement, "nom_de_la_base", la_base)
    monkeypatch.setattr(appel_etablissement, "etablissement_de_lappel", aucun_choix)
    c = await schema.connecter(base_essai)
    try:
        assert await c.fetchval("SELECT moyens_paiement FROM mark.resto_reglage") == []
    finally:
        await c.close()
    dit = (await etiquettes.valeurs(cas.org, None, {}))["commande_paiements_acceptes"]
    assert NON_RENSEIGNE in dit and "carte" not in dit and "espèces" not in dit, dit


async def test_d2_un_moyen_de_paiement_donne_est_dit_et_survit_a_la_reinstallation(db_session, base_essai):
    """Le formulaire qui donne des moyens les écrit ; rejouée, l'installation n'efface jamais ce que le portail a réglé."""
    from api.db.bases_clients import connexion as schema
    from api.db.bases_clients.restauration_formulaire import ecrire_le_formulaire

    cas = await _client_avec_sa_base(db_session, base_essai)
    c = await schema.connecter(base_essai)
    try:
        await ecrire_le_formulaire(c, "chez-neuf", {"nom_etablissement": "Chez Neuf", "moyens_paiement": ["carte"]}, "essai")
        assert await c.fetchval("SELECT moyens_paiement FROM mark.resto_reglage") == ["carte"]
        await c.execute("UPDATE mark.resto_reglage SET moyens_paiement = '{carte,especes,cheque}'")
        await ecrire_le_formulaire(c, "chez-neuf", {"nom_etablissement": "Chez Neuf"}, "essai")
        assert await c.fetchval("SELECT moyens_paiement FROM mark.resto_reglage") == ["carte", "especes", "cheque"]
    finally:
        await c.close()
    assert cas.org


# --------------------------------------------------------------------------- D3 : une zone sans minimum n'est jamais perdue en silence ni inventée à 0


async def test_d3_une_zone_sans_minimum_est_signalee_gardee_et_refuse_la_mise_en_ligne(db_session, base_essai):
    """Rapport : « zone X : minimum à compléter » ; rien n'est écrit à 0 dans la base ; le formulaire gardé porte la zone entière (communes, frais, délai) ;
    la mise en ligne est refusée avec cette raison, et cesse de l'être quand le portail écrit la zone avec son minimum."""
    from api.db import db_client
    from api.db.bases_clients import connexion as schema

    cas = await _client_avec_sa_base(db_session, base_essai)
    zones = [{"nom": "Centre", "communes": ["Creil"], "minimum": 15, "frais": 2, "delai": 30}, {"nom": "Nogent", "communes": ["Nogent-sur-Oise"], "frais": 3, "delai": 40}]
    f = {"nom_etablissement": "Chez Dix", "missions": ["renseignements"], "services": ["livraison"], "zones": zones,
         "adresse": {"voie": "1 rue des Tilleuls", "code_postal": "60100", "commune": "Creil", "insee": "60175"}}
    r = await I.installer_un_restaurant(cas.user, cas.org, f, nom_base=base_essai)
    assert r["echec"] is None, r["echec"]
    assert r["etape_6"]["zones_sans_minimum"] == ["Nogent"]  # le rapport d installation
    wid = r["application"]["agents"]["accueil"]
    c = await schema.connecter(base_essai)
    try:
        assert [(z["nom"], z["minimum"]) for z in await c.fetch("SELECT nom, minimum FROM mark.resto_zone")] == [("Centre", 15)]  # jamais « Nogent » à 0
        gardees = (await db_client.application_de(cas.org, wid))["formulaire"]["zones"]
        assert [z["nom"] for z in gardees] == ["Centre", "Nogent"] and gardees[1]["communes"] == ["Nogent-sur-Oise"] and gardees[1]["frais"] == 3
        erreurs = (await _refus(cas, wid))["errors"]
        refus = [e["message"] for e in erreurs if "zone Nogent : minimum à compléter" in e["message"]]
        assert len(refus) == 1 and "Centre" not in refus[0], erreurs
        await c.execute("INSERT INTO mark.resto_zone (site_id, nom, forme, communes, minimum, frais, delai, ordre, couleur) SELECT id, 'Nogent', 'communes', '{Nogent-sur-Oise}', 20, 3, 40, 1, 2 FROM mark.site")
    finally:
        await c.close()
    assert "donnee_manquante_zone_minimum" not in _codes(await _refus(cas, wid))


# --------------------------------------------------------------------------- revérification : coupure en route, retouche à la main, exception inattendue


def _fiche(commune: str = "Creil", insee: str = "60175"):
    from api.schemas.etablissements import Etablissement
    from api.schemas.organization_preferences import AdresseEtablissement

    return Etablissement(id="chez-neuf", nom="Chez Neuf", adresse=AdresseEtablissement(code_postal="60100", code_insee=insee, commune=commune, voie="9 rue des Tilleuls"))


async def _commune_en_base(base: str, commune: str, insee: str) -> None:
    from api.db.bases_clients import connexion as schema

    c = await schema.connecter(base)
    try:
        await c.execute("UPDATE mark.site SET adresse_commune = $1, adresse_cp = '60100', adresse_insee = $2, adresse_voie = '9 rue des Tilleuls'", commune, insee)
    finally:
        await c.close()


async def test_g1_coupure_a_la_deuxieme_etape_puis_changement_de_commune_les_quatre_etapes_suivent(db_session, base_essai, monkeypatch):
    """Une coupure laisse la 1re étape écrite et la base des retouches ancienne : au rejeu elle ne doit pas passer pour « retouchée ». La commune change ensuite :
    les quatre étapes disent la nouvelle (Senlis), aucune ne garde l'ancienne (Creil)."""
    from api.services.gabarits import actualisation as A

    cas = await _client_avec_sa_base(db_session, base_essai)
    r = await I.installer_un_restaurant(cas.user, cas.org, {**FORMULAIRE_COMPLET, "nom_etablissement": "Chez Mi", "adresse": {}}, nom_base=base_essai)
    assert r["echec"] is None, r["echec"]
    agents = {e: w for e, w in r["application"]["agents"].items() if not str(e).startswith("_")}
    assert len(agents) == 4
    await _commune_en_base(base_essai, "Creil", "60175")
    vrai, appels = I.definition_de_l_etape, {"n": 0}

    async def coupe_a_la_deuxieme(*args, **kwargs):
        appels["n"] += 1
        if appels["n"] == 2:
            raise OSError("coupure")
        return await vrai(*args, **kwargs)

    monkeypatch.setattr(I, "definition_de_l_etape", coupe_a_la_deuxieme)
    await A.actualiser_les_textes(cas.org)
    monkeypatch.setattr(I, "definition_de_l_etape", vrai)
    await A.actualiser_les_textes(cas.org)  # le rejeu
    await _commune_en_base(base_essai, "Senlis", "60612")
    await A.actualiser_les_textes(cas.org)
    for etape, wid in agents.items():
        dit = await _brouillon_dit(wid)
        assert "Senlis" in dit and "Creil" not in dit, etape


async def test_g2_une_retouche_a_la_main_est_gardee_et_le_refus_nomme_l_etape(db_session, base_essai):
    """L'étape retouchée à la main n'est jamais réécrite en silence : la mise en ligne reste refusée, et le refus dit quelle étape, pourquoi, et ce qui n'a pas pu y entrer."""
    import copy

    from api.services.builder.tests_agent.publication import verifier_avant_publication
    from api.services.etablissements import stockage

    cas = await _client_avec_sa_base(db_session, base_essai)
    r = await I.installer_un_restaurant(cas.user, cas.org, {"nom_etablissement": "Chez Neuf"}, nom_base=base_essai)
    wid = r["application"]["agents"]["accueil"]
    definition = copy.deepcopy((await db_client.get_draft_version(wid)).workflow_json)
    for noeud in definition["nodes"]:
        for cle, valeur in (noeud.get("data") or {}).items():
            if isinstance(valeur, str) and NON_RENSEIGNE in valeur and "RETOUCHE" not in definition["nodes"][0].get("data", {}).get("prompt", ""):
                noeud["data"][cle] = valeur + "\nRETOUCHE : ne jamais parler de la météo."
                break
    await db_client.update_workflow(workflow_id=wid, name=None, workflow_definition=definition, template_context_variables=None, workflow_configurations=None, organization_id=cas.org)
    await stockage.enregistrer_un_etablissement(cas.org, _fiche(), "essai")
    assert "RETOUCHE : ne jamais parler de la météo." in await _brouillon_dit(wid)  # la retouche est gardée
    workflow = await db_client.get_workflow(wid, organization_id=cas.org)
    refus = await verifier_avant_publication(workflow, await db_client.get_draft_version(wid), cas.org, cas.user.id)
    messages = [e["message"] for e in refus["errors"]]
    assert any("étape accueil retouchée à la main" in m for m in messages), messages


async def test_g3_une_exception_inattendue_de_la_reecriture_n_empeche_pas_d_enregistrer_la_fiche(db_session, base_essai, monkeypatch):
    """Une ``RuntimeError`` (hors des échecs prévus) ne fait pas échouer l'enregistrement : la fiche est écrite, la mise en ligne reste refusée tant que le texte n'est pas à jour."""
    from api.services.builder.tests_agent.publication import verifier_avant_publication
    from api.services.etablissements import stockage
    from api.services.gabarits import actualisation as A

    cas = await _client_avec_sa_base(db_session, base_essai)
    r = await I.installer_un_restaurant(cas.user, cas.org, {"nom_etablissement": "Chez Neuf"}, nom_base=base_essai)
    wid = r["application"]["agents"]["accueil"]

    async def casse(*_args, **_kwargs):
        raise RuntimeError("imprévu")

    monkeypatch.setattr(A, "_actualiser_une_application", casse)
    await stockage.enregistrer_un_etablissement(cas.org, _fiche(), "essai")  # ne lève pas
    workflow = await db_client.get_workflow(wid, organization_id=cas.org)
    refus = await verifier_avant_publication(workflow, await db_client.get_draft_version(wid), cas.org, cas.user.id)
    assert "texte_non_a_jour" in _codes(refus)
