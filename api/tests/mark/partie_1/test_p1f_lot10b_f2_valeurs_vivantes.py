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
from api.tests.mark.partie_1.test_l17_gabarit import _client_avec_sa_base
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
