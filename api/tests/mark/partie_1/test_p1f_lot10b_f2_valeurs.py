"""[.mark] Chantier Partie 1, tranche 10B-f2 : les valeurs dynamiques du gabarit restauration (consigne d'Evan, 30/11 : un restaurant neuf se configure
par des champs à compléter, la carte venant de la caisse, et que des valeurs dynamiques).

Décisions (fiche du lot 10B-f, « TRANCHÉ APRÈS LE SECOND LECTEUR », 01/12) :
* seul le NOM est exigé à la création (il sert de clé) ; commune, service ouvert et tous les autres trous ne bloquent jamais l'installation ;
* commune ou service ouvert manquants : la MISE EN LIGNE est refusée, avec la raison, par la porte de publication ;
* un trou vide de niveau A dit « non renseigné, tu ne peux pas le confirmer » ; un minimum absent (None) n'est pas un minimum nul (0) ;
* série de base générique, exemples d'étiquettes neutres, aucune valeur de restaurant dans les sources du gabarit.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from api.db import db_client
from api.services.gabarits import formulaire as F
from api.services.gabarits import installation as I
from api.tests.mark.equipe_commun import sans_preparation_des_organisations
from api.tests.mark.partie_1.test_l17_gabarit import FORMULAIRE_COMPLET, _client_avec_sa_base
from api.tests.mark.test_base_client import base_essai

API = Path(__file__).resolve().parents[3]

# --------------------------------------------------------------------------- 1. création : seul le nom est exigé


def test_seul_le_nom_est_exige_a_la_creation():
    """Un formulaire réduit au nom permet la création ; sans nom elle est refusée (le nom sert de clé de l'établissement)."""
    c = F.controler({"nom_etablissement": "Chez Neuf"})
    assert c.creation_permise and c.a_manquer == []
    sans_nom = F.controler({**FORMULAIRE_COMPLET, "nom_etablissement": "  "})
    assert not sans_nom.creation_permise and sans_nom.a_manquer == ["nom_etablissement"]


def test_commune_et_service_manquants_refusent_la_mise_en_ligne_les_autres_trous_non():
    """Nom seul : commune, service ouvert et horaires (D2) refusent la mise en ligne ; missions et voie sont « à compléter » sans la refuser ; un minimum de zone absent la refuse (D3)."""
    c = F.controler({"nom_etablissement": "Chez Neuf"})
    assert c.mise_en_ligne_refusee == ["adresse", "services", "horaires"]
    assert {"missions", "adresse", "services"} <= set(c.a_completer)
    assert F.controler(FORMULAIRE_COMPLET).mise_en_ligne_refusee == [] and F.controler(FORMULAIRE_COMPLET).a_completer == []
    sans_commune = {**FORMULAIRE_COMPLET, "adresse": {"voie": "5 rue Louis Boilet", "code_postal": "60700"}}
    assert F.controler(sans_commune).mise_en_ligne_refusee == ["adresse"]
    sans_voie = {**FORMULAIRE_COMPLET, "adresse": {"commune": "Pont-Sainte-Maxence"}}
    c = F.controler(sans_voie)
    assert c.mise_en_ligne_refusee == [] and "adresse" in c.a_completer
    sans_minimum = {**FORMULAIRE_COMPLET, "zones": [{"nom": "Pont", "communes": ["60509"]}]}
    c = F.controler(sans_minimum)
    assert c.mise_en_ligne_refusee == ["zones.minimum"] and "zones.minimum" in c.a_completer and c.zones_sans_minimum == ["Pont"]  # 10B-f2 (D3)


async def test_un_formulaire_reduit_au_nom_installe_un_agent(db_session, base_essai):
    """Aucun trou ne bloque l'installation : le nom seul installe l'accueil, sans erreur."""
    cas = await _client_avec_sa_base(db_session, base_essai)
    r = await I.installer_un_restaurant(cas.user, cas.org, {"nom_etablissement": "Chez Neuf"}, nom_base=base_essai)
    assert r["echec"] is None, r["echec"]
    assert r["application"]["agents"]["accueil"]
    assert await db_client.get_all_workflows_for_listing(organization_id=cas.org, status="active")


async def _refus_de_publication(cas, wid):
    from api.services.builder.tests_agent.publication import verifier_avant_publication

    workflow = await db_client.get_workflow(wid, organization_id=cas.org)
    return await verifier_avant_publication(workflow, await db_client.get_draft_version(wid), cas.org, cas.user.id)


async def test_la_publication_est_refusee_sans_commune_ni_service_avec_la_raison(db_session, base_essai):
    """La porte de publication refuse, dit pourquoi, et ce refus ne se force pas par un client (tests générés rouges)."""
    from api.services.gabarits.diffusion import tests_generes_rouges

    cas = await _client_avec_sa_base(db_session, base_essai)
    r = await I.installer_un_restaurant(cas.user, cas.org, {"nom_etablissement": "Chez Neuf", "missions": ["renseignements"]}, nom_base=base_essai)
    assert r["echec"] is None, r["echec"]
    refus = await _refus_de_publication(cas, r["application"]["agents"]["accueil"])
    assert refus is not None
    dit = " ".join(e["message"] for e in refus["errors"]).casefold()
    assert "avec sa commune" in dit and "services ouverts" in dit, dit
    assert tests_generes_rouges(refus)


async def test_complete_plus_tard_la_publication_n_est_plus_refusee_sur_ce_motif(db_session, base_essai):
    """Un restaurant à trous qui complète sa commune et ses services (saisie à l'écran, dans la base) n'est plus refusé pour cela, sans réinstaller."""
    from api.db.bases_clients import connexion as schema

    cas = await _client_avec_sa_base(db_session, base_essai)
    r = await I.installer_un_restaurant(cas.user, cas.org, {"nom_etablissement": "Chez Neuf", "missions": ["renseignements"]}, nom_base=base_essai)
    assert r["echec"] is None, r["echec"]
    wid = r["application"]["agents"]["accueil"]
    assert "avec sa commune" in " ".join(e["message"] for e in (await _refus_de_publication(cas, wid))["errors"]).casefold()
    c = await schema.connecter(base_essai)
    try:
        await c.execute("UPDATE mark.site SET adresse_commune = 'Creil'")
        await c.execute("UPDATE mark.resto_reglage_type SET ouvert = true WHERE type = 'emporter'")
    finally:
        await c.close()
    refus = await _refus_de_publication(cas, wid)
    dit = " ".join(e["message"] for e in (refus or {}).get("errors", [])).casefold()
    assert "avec sa commune" not in dit and "services ouverts" not in dit, dit


# La porte : une seule, et aucun chemin qui publie sans passer par elle (méthode § 14 : une porte par protection, plus son test d'inventaire).
ECRIVAINS_EN_LIGNE = {"publish_workflow_draft": {"routes/workflow.py"}, "publier_le_brouillon_de_branche": {"services/branches/service.py"},
                      "appliquer_la_fusion": {"services/branches/fusion.py"}}
# 10B-f2 (D1) : ``actualisation`` appelle ``diffusion.appliquer_la_fusion``, une fonction PURE (elle rend une définition) : il écrit le BROUILLON (``update_workflow``) ou une branche, jamais une version en ligne.
LIT_SANS_PUBLIER = {"services/gabarits/actualisation.py"}
PORTE = {"routes/workflow.py": "verifier_avant_publication", "services/branches/service.py": "exiger_la_porte", "services/branches/fusion.py": "exiger_la_porte"}


def _sources() -> dict[str, str]:
    return {p.relative_to(API).as_posix(): p.read_text(encoding="utf-8") for p in API.rglob("*.py")
            if "tests" not in p.relative_to(API).parts and "alembic" not in p.relative_to(API).parts}


def _fonctions_qui_appellent(source: str, nom: str) -> list[ast.AST]:
    arbre = ast.parse(source)
    trouvees = []
    for f in ast.walk(arbre):
        if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
            isinstance(n, ast.Call) and getattr(n.func, "attr", getattr(n.func, "id", None)) == nom for n in ast.walk(f)
        ):
            trouvees.append(f)
    return trouvees


def test_aucun_autre_chemin_ne_publie_sans_la_porte():
    """Inventaire : les trois seuls gestes qui mettent une version en ligne sont appelés de trois endroits connus, chacun dans une fonction qui passe par la porte
    (``verifier_avant_publication``, directement ou par ``exiger_la_porte``) ; la porte lit les données manquantes ; le contournement ``porte_deja_passee`` n'a
    qu'un appelant, placé après la porte."""
    sources = _sources()
    for ecrivain, permis in ECRIVAINS_EN_LIGNE.items():
        appelants = {f for f, s in sources.items() if _fonctions_qui_appellent(s, ecrivain) and not re.search(rf"def {ecrivain}\b", s)} - LIT_SANS_PUBLIER
        assert appelants == permis, (ecrivain, sorted(appelants))
        for fichier in permis:
            for fonction in _fonctions_qui_appellent(sources[fichier], ecrivain):
                assert PORTE[fichier] in ast.get_source_segment(sources[fichier], fonction), (fichier, fonction.name)
    for fichier in LIT_SANS_PUBLIER:  # ce qui le range hors de l'inventaire : aucun des gestes qui mettent en ligne
        assert not any(_fonctions_qui_appellent(sources[fichier], g) for g in ("publish_workflow_draft", "publier_le_brouillon_de_branche")), fichier
    assert [f for f, s in sources.items() if "porte_deja_passee=True" in s] == ["routes/workflow.py"]
    assert "verifier_avant_publication" in sources["services/branches/porte.py"]
    assert "donnees_manquantes_pour_la_mise_en_ligne" in sources["services/builder/tests_agent/publication.py"]


# --------------------------------------------------------------------------- 2. un trou vide dit « non renseigné » ; un minimum absent n'est pas un minimum nul

NON_RENSEIGNE = "non renseigné, tu ne peux pas le confirmer"


def test_un_trou_a_vide_devient_un_texte_neutre_visible_jamais_un_trou_ouvert():
    """Commune absente : le prompt de chaque étape dit « non renseigné, tu ne peux pas le confirmer » ; jamais ``{{commune}}``, jamais « : . », jamais « à compléter »."""
    from api.services.gabarits import gabarit as G
    from api.services.gabarits import styles as ST
    from api.services.gabarits import trous as T

    g = G.charger()
    valeurs = T.valeurs_des_trous(g.trous, F.completer({"nom_etablissement": "Chez Neuf"}), ST.textes())
    assert NON_RENSEIGNE in valeurs["commune"]
    for etape, texte in g.textes.items():
        rendu = T.remplir(texte, valeurs, trous=set(g.trous))  # ne lève plus TrouManquant
        assert not set(T.noms_cites(rendu)) & set(g.trous), etape
        assert ": ." not in rendu.replace("Minimum de commande : {{commande_minimum}}.", "") and "à compléter" not in rendu, etape
    assert any(NON_RENSEIGNE in T.remplir(t, valeurs, trous=set(g.trous)) for t in g.textes.values())


def test_un_trou_sans_aucune_source_reste_refuse():
    """S5 gardé : un trou dont aucune donnée du formulaire ne parle (``pourboire_du_formulaire``) n'est jamais comblé par le texte neutre."""
    from api.services.gabarits import styles as ST
    from api.services.gabarits import trous as T

    valeurs = T.valeurs_des_trous({"pourboire": {"donnee": "pourboire_du_formulaire"}}, F.completer({"nom_etablissement": "X"}), ST.textes())
    assert "pourboire" not in valeurs
    with pytest.raises(T.TrouManquant):
        T.remplir("Pourboire : {{pourboire}}.", valeurs, trous={"pourboire"})


def test_minimum_absent_n_est_pas_minimum_nul():
    """0 = « pas de minimum » (rien à dire, comme avant) ; None, ou une livraison ouverte sans aucune zone = « non renseigné »."""
    from api.services.restauration.appel_et_memoire.etiquettes import minimum_dit

    assert minimum_dit([{"minimum": 0}, {"minimum": 0}]) == ""
    assert minimum_dit([{"minimum": 1500}]) == "quinze euros en livraison"
    assert NON_RENSEIGNE in minimum_dit([{"minimum": None}])
    assert NON_RENSEIGNE in minimum_dit([{"minimum": 1500}, {"minimum": None}])
    assert NON_RENSEIGNE in minimum_dit([], livraison_ouverte=True)
    assert minimum_dit([], livraison_ouverte=False) == "" and minimum_dit([{"minimum": 0}], livraison_ouverte=True) == ""


def test_paiements_absents_disent_non_renseigne():
    from api.services.restauration.appel_et_memoire.etiquettes import phrase_des_paiements

    assert phrase_des_paiements(["par carte", "en espèces"]) == "par carte et en espèces"
    assert NON_RENSEIGNE in phrase_des_paiements([])


async def test_un_restaurant_a_trous_donne_des_etiquettes_sans_phrase_cassee(base_prete, monkeypatch):
    """Livraison ouverte, aucune zone, aucun moyen de paiement : aucune étiquette n'est vide ni ne casse sa phrase (« Minimum de commande : . »)."""
    from api.db.bases_clients import connexion as schema
    from api.db.bases_clients.restauration_ecran import poser_le_module
    from api.services.base_client import rattachement
    from api.services.etablissements import appel as appel_etablissement
    from api.services.restauration.appel_et_memoire import etiquettes as valeurs_resto

    async def la_base(_organisation):
        return base_prete

    async def aucun_choix(*_args, **_kwargs):
        return None

    monkeypatch.setattr(rattachement, "nom_de_la_base", la_base)
    monkeypatch.setattr(appel_etablissement, "etablissement_de_lappel", aucun_choix)
    c = await schema.connecter(base_prete)
    try:
        await c.execute("INSERT INTO mark.entreprise (raison_sociale) VALUES ('Entreprise')")
        site = await c.fetchval("INSERT INTO mark.site (entreprise_id, cle, nom, fuseau) SELECT id, 'a', 'a', 'Europe/Paris' FROM mark.entreprise RETURNING id")
        await poser_le_module(c, True, "test")
        await c.execute("INSERT INTO mark.resto_reglage (site_id, moyens_paiement) VALUES ($1, '{}') ON CONFLICT (site_id) DO UPDATE SET moyens_paiement = '{}'", site)
        await c.execute("INSERT INTO mark.resto_reglage_type (site_id, type, ouvert) VALUES ($1, 'livraison', true)", site)
    finally:
        await c.close()
    sortie = await valeurs_resto.valeurs(1, 2, {})
    assert NON_RENSEIGNE in sortie["commande_minimum"] and NON_RENSEIGNE in sortie["commande_paiements_acceptes"], sortie


# --------------------------------------------------------------------------- 3. série de base générique, sources sans nom de client, exemples neutres

GABARIT = API / "services" / "gabarits" / "restauration"
CARTES_DU_BANC = Path(__file__).resolve().parents[1] / "banc_a" / "cartes"
NOMS_D_ETABLISSEMENTS = ("casa", "étoile d'or", "etoile d'or", "lusitalia", "kebab", "certus", "nuances de feu")


def _noms_des_cartes() -> set[str]:
    """Les noms de produits et de catégories des cartes du banc (4 lettres au moins, en minuscules) : la liste de ce qu'un gabarit ne doit jamais dire."""
    import json

    noms: set[str] = set()
    for f in CARTES_DU_BANC.glob("*.json"):
        carte = json.loads(f.read_text(encoding="utf-8"))["carte"]
        for cle in ("produits", "categories"):
            noms |= {x["nom"].strip().lower() for x in carte.get(cle, []) if len(x.get("nom", "").strip()) >= 4}
    return noms


def _cite(texte: str, mots) -> list[str]:
    return sorted(m for m in mots if re.search(rf"(?<!\w){re.escape(m)}(?!\w)", texte.casefold()))


def test_serie_de_base_sans_aucun_nom_de_plat_ni_d_enseigne():
    """Les scénarios de la série de base se jouent sur chaque carte : « un plat de la carte », « un dessert », « une boisson », jamais un nom de plat, de boisson
    ou d'enseigne (R4, R18, R26, R84, R86, R87 en portaient)."""
    import json

    serie = json.loads((GABARIT / "serie_de_base.json").read_text(encoding="utf-8"))
    texte = json.dumps(serie, ensure_ascii=False)
    assert _cite(texte, (_noms_des_cartes() - {"boissons"}) | {"pizzas", "pizza", "tiramisu", "pistache", "orangina", "coca", "sardines", *NOMS_D_ETABLISSEMENTS}) == []
    par_id = {s["id"]: s["scenario"] for s in serie["scenarios"]}
    assert "un plat de la carte" in par_id["R4"] and "un dessert" in par_id["R18"] and "boisson" in par_id["R26"]


def test_les_sources_du_gabarit_ne_nomment_aucun_client():
    """``_source`` du gabarit (celle de l'accueil au décroché est imbriquée, elle reste dans la définition et dans l'empreinte) et de la série : aucun nom de client."""
    import json

    for nom in ("gabarit.json", "serie_de_base.json", "reglages.json"):
        texte = (GABARIT / nom).read_text(encoding="utf-8")
        sources = ' '.join(re.findall(r'"_source":\s*"([^"]*)"', texte))
        assert _cite(sources, NOMS_D_ETABLISSEMENTS) == [], nom
    assert json.loads((GABARIT / "gabarit.json").read_text(encoding="utf-8"))["accueil_au_decroche"]["_source"]


def test_les_exemples_d_etiquettes_du_registre_sont_neutres():
    """``registre.py`` : les exemples montrés à l'éditeur ne portent ni zone, ni prénom, ni plat d'un vrai restaurant."""
    from api.services.modules.registre import PAR_CODE

    exemples = " ".join(e.exemple for e in PAR_CODE["restauration"].etiquettes)
    assert _cite(exemples, {"beauvais", "auneuil", "karim", "regina", "coca-cola", "normale", *_noms_des_cartes()}) == []


# --------------------------------------------------------------------------- 4. X24 : aucune valeur propre à un restaurant dans les sources du gabarit

PERMIS = {"le quinze ou le cent douze", "en euros"}  # phrases génériques déjà au gabarit (exemples de lecture d'un numéro), pas des valeurs de restaurant


def _sources_du_gabarit() -> dict[str, str]:
    fichiers = [GABARIT / "gabarit.json", GABARIT / "reglages.json", GABARIT / "serie_de_base.json",
                GABARIT / "textes/gemma-4/contrats/7.json", *sorted((GABARIT / "textes_a_trous").glob("*.txt"))]
    return {f.relative_to(GABARIT).as_posix(): f.read_text(encoding="utf-8") for f in fichiers}


def _valeurs_de_restaurant() -> set[str]:
    """Ce qu'un gabarit ne dit jamais : enseignes, noms de plats et de catégories des cartes du banc, noms propres des formulaires de labo (communes, rues)."""
    import json

    valeurs = set(NOMS_D_ETABLISSEMENTS) | (_noms_des_cartes() - {"boissons"})
    for f in CARTES_DU_BANC.glob("*.json"):
        d = json.loads(f.read_text(encoding="utf-8"))
        valeurs |= {str(d.get("ville") or "").strip().lower()}
    return {v for v in valeurs if len(v) >= 4} - PERMIS


def test_x24_aucune_valeur_de_restaurant_dans_les_sources_du_gabarit():
    """Inventaire : un restaurant neuf n'hérite d'aucune valeur d'un autre. Le banc (fixtures) n'est pas lu."""
    valeurs = _valeurs_de_restaurant()
    assert {"casa", "certus"} <= valeurs
    trouves = sorted((nom, v) for nom, t in _sources_du_gabarit().items() for v in _cite(t, valeurs))
    assert not trouves, trouves


def test_x24_voit_rouge_quand_on_reinjecte_casa_ou_un_plat():
    valeurs = _valeurs_de_restaurant()
    plat = sorted(n for n in _noms_des_cartes() if len(n) >= 6)[0]
    for intrus in ("Casa Italia", plat):
        assert _cite(f"Bienvenue chez {intrus}, que puis-je faire", valeurs), intrus


async def test_une_donnee_b_vide_ne_bloque_pas_la_publication_elle_reste_a_completer(db_session, base_essai):
    """Fiche 10B-f, « À compléter est un état du portail » : horaires, paiements, transfert… (niveau B) vides ne refusent plus la mise en ligne ; l'agent dit qu'il ne sait pas."""
    from api.db.bases_clients import connexion as schema

    cas = await _client_avec_sa_base(db_session, base_essai)
    formulaire = {"nom_etablissement": "Chez Neuf", "missions": ["renseignements"], "adresse": {"commune": "Creil"}, "services": ["emporter"]}
    r = await I.installer_un_restaurant(cas.user, cas.org, formulaire, nom_base=base_essai)
    assert r["echec"] is None, r["echec"]
    c = await schema.connecter(base_essai)
    try:
        await c.execute("UPDATE mark.resto_reglage_type SET ouvert = true WHERE type = 'emporter'")
    finally:
        await c.close()
    refus = await _refus_de_publication(cas, r["application"]["agents"]["accueil"])
    dit = " ".join(e["message"] for e in (refus or {}).get("errors", [])).casefold()
    # 10B-f2 (D2) : les horaires refusent la mise en ligne ; paiements, transfert, temps de préparation (autres données B) ne la refusent toujours pas
    assert "les horaires" in dit and dit.count("donnée à renseigner") == 1, dit
