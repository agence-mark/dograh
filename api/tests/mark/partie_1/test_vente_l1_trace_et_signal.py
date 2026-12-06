"""[.mark] Vente additionnelle, lot 1 (lot 4 du moteur, L4-6) : la trace, l'état de la vente par appel et le signal ``presse``.

Fiche ``labo-agent-vocal/plans/moteur-trois-modules/vente-additionnelle-fiche.md`` § 5 (E1 à E10) ; tables F13 (« toute proposition enregistrée », « refus sec ou
client pressé »), V-1 (refus poli et refus sec), P2 (une commande par appel), P15 (allergie : rien), INV-55. Tout passe par la vraie porte, sans modèle.

| Test | Exigence |
|---|---|
| ``test_la_migration_076_monte_se_descend_et_remonte`` | E1 (la fiche disait 066 : 076 est le premier numéro libre) |
| ``test_une_vente_par_famille_et_par_appel_meme_rejouee`` | E2 |
| ``test_vente_d_un_site_invisible_pour_un_autre`` | E3 |
| ``test_trace_oui_non_sans_reponse_none_n_est_pas_zero`` | E4 |
| ``test_l_enregistrement_lie_les_ventes_et_survit_a_une_panne_de_trace`` | E5 |
| ``test_case_presse_cachee_sans_lignes`` | E6 |
| ``test_presse_coupe_toute_vente_et_rebranche_les_remises`` | E7 |
| ``test_refus_neutre_garde_la_fin_refus_sec_la_coupe`` | E8 |
| ``test_une_question_par_famille_et_rien_apres_l_enregistrement`` | E9 |
| ``test_le_contrat_6_est_intact_et_la_case_presse_vient_de_l_ecart_v7`` | E10 (avec ``test_p1f_lot10b_d0_transfert.py``) |
| ``test_seule_la_porte_de_la_vente_ecrit_son_etat`` | geste 13 (inventaire) |
"""

from __future__ import annotations

import hashlib
import json
import re
import uuid
from pathlib import Path

import pytest

from api.services.actions_communes import conversation as CONV
from api.tests.mark.partie_1 import aides_de_la_commande as AC

API = Path(__file__).resolve().parents[3]
CONTRATS = API / "services" / "gabarits" / "restauration" / "textes" / "gemma-4" / "contrats"
ECARTS_V7 = API / "services" / "gabarits" / "restauration" / "textes" / "gemma-4" / "banc" / "ecarts_v7.json"
CONTRAT_6_LF = "6c6e1c47b5cbe24b66a27ae7783517d82abe18387544ee6300dd26c34f80d324"  # sha256 de ``6.json`` en LF, au départ de L4-6 (6095e36af)
ORANGINA = {"article": "orangina", "quantite": 1}


async def _ventes(e) -> list[dict]:
    lignes = await e.monde.c.fetch(
        "SELECT famille, geste, proposee, sous_total_avant, reponse, montant_ajoute, commande_numero, appel_id, proposee_le, repondue_le "
        "FROM mark.resto_vente_proposee WHERE site_id = $1 ORDER BY id", e.monde.a)
    return [dict(l) for l in lignes]


def _q(e) -> dict:
    return CONV.question_de(e.p) or {}


async def _a_la_premiere_proposition(e) -> dict:
    await AC.a_emporter(e)
    await AC.premier_article(e)
    q = _q(e)
    assert q.get("type") == "proposition", e.retours[-1]
    return q


async def _second_site(c, site: int) -> int:
    return await c.fetchval("INSERT INTO mark.site (entreprise_id, cle, nom) SELECT entreprise_id, 'vente-b-' || $2, 'B' FROM mark.site WHERE id = $1 RETURNING id",
                            site, uuid.uuid4().hex[:8])


# --------------------------------------------------------------------------------------------------------------------------- E1 à E3 : la table


async def test_la_migration_076_monte_se_descend_et_remonte(base_prete):
    """E1 : la 076 (table ``resto_vente_proposee``, réglage ``vente_seuil_gratuite_centimes``) se monte, se descend (rejouable) et se remonte."""
    from api.db.bases_clients import connexion as schema
    from api.tests.mark.partie_1.aides_briques import descendre_jusqu_a

    async def colonne():
        return await c.fetchval("SELECT 1 FROM information_schema.columns WHERE table_schema = 'mark' AND table_name = 'resto_reglage' "
                                "AND column_name = 'vente_seuil_gratuite_centimes'")

    c = await schema.connecter_proprietaire(base_prete)
    try:
        assert await c.fetchval("SELECT 1 FROM mark.schema_version WHERE version = 76") == 1
        assert await c.fetchval("SELECT to_regclass('mark.resto_vente_proposee') IS NOT NULL") and await colonne()
        await c.execute("INSERT INTO mark.entreprise (raison_sociale) VALUES ('E')")
        site = await c.fetchval("INSERT INTO mark.site (entreprise_id, cle, nom) SELECT id, 'a', 'A' FROM mark.entreprise LIMIT 1 RETURNING id")
        await c.execute("INSERT INTO mark.resto_reglage (site_id) VALUES ($1)", site)
        assert await c.fetchval("SELECT vente_seuil_gratuite_centimes FROM mark.resto_reglage WHERE site_id = $1", site) == 500  # C1 : défaut 5 €
        for hors in (99, 5001, None):
            with pytest.raises(Exception):
                async with c.transaction():
                    await c.execute("UPDATE mark.resto_reglage SET vente_seuil_gratuite_centimes = $2 WHERE site_id = $1", site, hors)
        for faux in ("famille = 'autre'", "reponse = 'peut-etre'", "montant_ajoute = -1", "geste = ' '", "sous_total_avant = -1"):
            with pytest.raises(Exception):
                async with c.transaction():
                    await c.execute("INSERT INTO mark.resto_vente_proposee (site_id, appel_id, famille, geste, proposee, sous_total_avant, proposee_le) "
                                    "VALUES ($1, 'x', 'completer', 'boisson', '[]', 0, now())", site)
                    await c.execute(f"UPDATE mark.resto_vente_proposee SET {faux} WHERE site_id = $1", site)
        for _ in range(2):  # la descente se rejoue
            await descendre_jusqu_a(c, 76)
        assert await c.fetchval("SELECT 1 FROM mark.schema_version WHERE version = 76") is None
        assert await c.fetchval("SELECT to_regclass('mark.resto_vente_proposee')") is None and await colonne() is None
        assert 76 in await schema.appliquer_migrations(c)
        assert await c.fetchval("SELECT to_regclass('mark.resto_vente_proposee') IS NOT NULL") and await colonne()
        assert await c.fetchval("SELECT vente_seuil_gratuite_centimes FROM mark.resto_reglage WHERE site_id = $1", site) == 500  # la ligne d'avant reprend le défaut
    finally:
        await c.close()


async def test_une_vente_par_famille_et_par_appel_meme_rejouee(essai_de):
    """E2 (décision 1 d'Evan) : une seule ligne par appel et par famille, même rejouée ; une autre famille, un autre appel : une ligne de plus."""
    from api.db.bases_clients import restauration_vente_proposee as V

    e = await essai_de()
    c, site = e.monde.c, e.monde.a
    idee = [{"ref": "coca", "nom": "Coca-Cola"}]
    assert await V.noter_une_vente_proposee(c, site, "appel-1", "completer", "boisson", idee, 1000) is True
    assert await V.noter_une_vente_proposee(c, site, "appel-1", "completer", "boisson", idee, 1000) is False
    assert await V.noter_une_vente_proposee(c, site, "appel-1", "completer", "dessert", idee, 1200) is False  # la famille compte, pas le geste
    assert await V.noter_une_vente_proposee(c, site, "appel-1", "proposer", "dessert", idee, 1200) is True
    assert await V.noter_une_vente_proposee(c, site, "appel-2", "completer", "boisson", idee, 1000) is True
    assert [(v["appel_id"], v["famille"]) for v in await _ventes(e)] == [("appel-1", "completer"), ("appel-1", "proposer"), ("appel-2", "completer")]
    assert await V.noter_une_vente_proposee(c, site, "  ", "completer", "boisson", idee, 1000) is True  # un appel vide est un appel inconnu
    assert (await _ventes(e))[-1]["appel_id"] is None


async def test_vente_d_un_site_invisible_pour_un_autre(essai_de):
    """E3 : le site B ne répond pas, ne lie pas, ne change pas la vente du site A (toute requête porte l'établissement)."""
    from api.db.bases_clients import restauration_vente_proposee as V

    e = await essai_de()
    c, a = e.monde.c, e.monde.a
    b = await _second_site(c, a)
    await V.noter_une_vente_proposee(c, a, "appel-1", "completer", "boisson", [{"ref": "coca", "nom": "Coca-Cola"}], 1000)
    assert await V.noter_la_reponse(c, b, "appel-1", "completer", "oui", 300) is False
    assert await V.lier_a_la_commande(c, b, "appel-1", uuid.uuid4(), 5000) == 0
    [vente] = await _ventes(e)
    assert vente["reponse"] is None and vente["montant_ajoute"] is None and vente["commande_numero"] is None, vente
    assert await V.noter_la_reponse(c, a, "appel-1", "completer", "non", 0) is True
    assert await V.noter_la_reponse(c, a, "appel-1", "completer", "oui", 300) is False  # une réponse notée ne change plus


# --------------------------------------------------------------------------------------------------------------------------- E4, E5 : la trace en ligne


async def test_trace_oui_non_sans_reponse_none_n_est_pas_zero(essai_de):
    """E4 (C22) : Agent « Avec un Coca ? » : la question est tracée sans réponse (montant vide, jamais 0) ; Client « Oui. » : le montant est celui de la ligne
    ajoutée (le chiffrage) ; un autre appel, Client « Non merci. » : 0."""
    # Règle 2, L4-7 (C12, C13 de la fiche de la vente) : la margherita normale de midi appelle désormais le menu (la ligne remplacée, montant = la différence) ;
    # la même exigence (montant = le prix chiffré de la ligne ajoutée) se joue sur la boisson : la Mega n'entre dans aucun menu, « oui, un Orangina » nomme l'idée
    e = await essai_de()
    await AC.a_emporter(e)
    await e.tour("une margherita mega", ajouter=[{"article": "margherita", "quantite": 1, "variante": "Mega"}])
    [vente] = await _ventes(e)
    assert (vente["famille"], vente["reponse"], vente["montant_ajoute"], vente["repondue_le"]) == ("completer", None, None, None), vente
    assert vente["appel_id"] == str(e.ctx.run_id) and vente["sous_total_avant"] > 0, vente
    assert [i["nom"] for i in json.loads(vente["proposee"])] == _q(e)["idees"] and "Orangina" in _q(e)["idees"], vente
    prix = next(i["prix"] for i in e.p["proposition_en_plus"]["idees"] if i["nom"] == "Orangina")
    await e.tour("oui, un orangina", reponse={"question_id": _q(e)["id"], "sens": "accepte", "valeurs": ["Orangina"]})
    [vente] = await _ventes(e)
    assert vente["reponse"] == "oui" and vente["montant_ajoute"] == prix and prix > 0 and vente["repondue_le"] >= vente["proposee_le"], (vente, prix)
    assert e.p["ventes"]["completer"]["reponse"] == "oui", e.p["ventes"]

    autre = await essai_de()
    q = await _a_la_premiere_proposition(autre)
    await autre.tour("non merci", reponse={"question_id": q["id"], "sens": "refuse"})
    [vente] = await _ventes(autre)
    assert (vente["reponse"], vente["montant_ajoute"]) == ("non", 0), vente


async def test_l_enregistrement_lie_les_ventes_et_survit_a_une_panne_de_trace(essai_de):
    """E5 : l'enregistrement pose la commande sur les questions de l'appel ; sans la table de la trace (base pas à jour), la question est posée et la commande
    s'enregistre quand même (une trace ne casse jamais un appel)."""
    e = await essai_de()
    await _a_la_premiere_proposition(e)
    await AC.refuser_la_proposition(e)
    await AC.jusqu_a_l_enregistrement(e)
    numero = str(e.p["enregistree"]["numero"])
    ventes = await _ventes(e)
    assert ventes and all(str(v["commande_numero"]) == numero for v in ventes), (ventes, numero)

    panne = await essai_de()
    from api.db.bases_clients import connexion as schema

    proprietaire = await schema.connecter_proprietaire(panne.monde.base)  # décor : la base pas encore mise à niveau (la table de la trace manque)
    try:
        await proprietaire.execute("ALTER TABLE mark.resto_vente_proposee RENAME TO resto_vente_proposee_absente")
    finally:
        await proprietaire.close()
    q = await _a_la_premiere_proposition(panne)
    assert q["type"] == "proposition"
    await AC.refuser_la_proposition(panne)
    await AC.jusqu_a_l_enregistrement(panne)
    assert panne.p.get("enregistree"), panne.retours[-1]


# --------------------------------------------------------------------------------------------------------------------------- E6 à E9 : l'état et le signal


async def test_case_presse_cachee_sans_lignes(essai_de):
    """E6 (C6, C24) : la case ``presse`` n'est pas dans l'état ``vide`` (le budget de caractères n'est pas touché, aucun chiffre affirmé ici) ; montrée dès que le
    panier a des lignes ; cachée quand la vente est coupée. Vente éteinte (``commande_vente_en_plus`` faux) : la porte ignore la case (fiche § 6, geste 11)."""
    from api.services.commande import contrat
    from api.services.gabarits.restauration.textes import banc

    outils_de_vide = [json.loads(o) for etape, _, o in banc.requetes_types("gemma-4") if etape == "commande"]
    assert outils_de_vide and not any('"presse"' in json.dumps(o) for o in outils_de_vide)
    assert "presse" not in contrat.cases_visibles_de_la_vue(contrat.VueDeLaCommande())
    assert "presse" in contrat.cases_visibles_de_la_vue(contrat.VueDeLaCommande(lignes=1))
    assert "presse" not in contrat.cases_visibles_de_la_vue(contrat.VueDeLaCommande(lignes=1, vente_ouverte=False))
    assert "presse" not in contrat.cases_visibles_de_la_vue(contrat.VueDeLaCommande(lignes=1, enregistree=True))  # C8 : aucune vente sur une commande enregistrée
    assert "presse" not in contrat.cases_visibles_de_la_vue(contrat.VueDeLaCommande(lignes=1, commande_visee=True))  # ni sur une commande reprise

    e = await essai_de()
    await AC.a_emporter(e)
    assert "presse" not in e.montrer()
    await AC.premier_article(e)
    assert "presse" in e.montrer()
    await e.tour("non non, juste ça", reponse={"question_id": _q(e)["id"], "sens": "refuse"}, presse=True)
    assert "presse" not in e.montrer()

    eteinte = await essai_de()
    eteinte.ctx.configurations = {"commande_vente_en_plus": False}
    await AC.a_emporter(eteinte)
    await AC.premier_article(eteinte)
    assert _q(eteinte).get("type") != "proposition"
    await eteinte.tour("je suis pressé", presse=True)
    assert not eteinte.p.get("vente_coupee") and not eteinte.p.get("presse") and await _ventes(eteinte) == []


async def test_presse_coupe_toute_vente_et_rebranche_les_remises(essai_de):
    """E7 (décisions 2 et 11 d'Evan, V-1) : Client « Non non, juste ça. » : plus aucune proposition de l'appel, ni après un autre article ni à la fin ; ``presse``
    est posé pour tout l'appel (le règlement ne dit plus d'offre de lui-même) et une fiche suivante d'une autre case ne l'efface pas (piège 3)."""
    e = await essai_de()
    q = await _a_la_premiere_proposition(e)
    await e.tour("non non, juste ça", reponse={"question_id": q["id"], "sens": "refuse"}, presse=True)
    assert e.p.get("vente_coupee") is True and e.p.get("presse") is True, {k: e.p.get(k) for k in ("vente_coupee", "presse", "ventes")}
    assert e.p["ventes"]["completer"]["reponse"] == "non"
    await e.tour("et une regina normale", ajouter=[{"article": "regina", "quantite": 1, "variante": "Normale"}])
    assert _q(e).get("type") != "proposition" and e.p["vente_coupee"] is True and e.p["presse"] is True
    await e.tour("c'est tout", c_est_tout=True)
    assert _q(e).get("type") == "relecture", e.retours[-1]
    assert set(e.p["ventes"]) == {"completer"} and [(v["famille"], v["reponse"], v["montant_ajoute"]) for v in await _ventes(e)] == [("completer", "non", 0)]

    seule = await essai_de()  # « je suis pressé » sans réponse : la question en attente se ferme, notée « non »
    await _a_la_premiere_proposition(seule)
    await seule.tour("je suis pressée", presse=True)
    assert seule.p["vente_coupee"] is True and _q(seule).get("type") != "proposition" and seule.p["ventes"]["completer"]["reponse"] == "non"


async def _apres_un_refus_et_une_boisson(e, **presse) -> None:
    q = await _a_la_premiere_proposition(e)
    await e.tour("non merci", reponse={"question_id": q["id"], "sens": "refuse"}, **presse)
    await e.tour("plutôt un orangina", ajouter=[ORANGINA])
    if _q(e).get("type") == "variante":
        await e.tour("la petite", reponse={"question_id": _q(e)["id"], "sens": "accepte", "valeurs": [(_q(e).get("choix") or ["?"])[0]]})
    assert _q(e).get("type") != "proposition", e.retours[-1]  # le complément est posé : plus de question après un autre article


async def test_refus_neutre_garde_la_fin_refus_sec_la_coupe(essai_de):
    """E8 (V-1, décision 2 d'Evan) : Client « Non merci. » au complément : à « c'est tout », la question de fin reste possible. Client « Non non, juste ça. » :
    plus rien, la relecture suit."""
    neutre = await essai_de()
    await _apres_un_refus_et_une_boisson(neutre)
    await neutre.tour("c'est tout", c_est_tout=True)
    assert _q(neutre).get("type") == "proposition" and neutre.p["ventes"]["proposer"]["reponse"] is None, neutre.retours[-1]
    assert [v["famille"] for v in await _ventes(neutre)] == ["completer", "proposer"]

    sec = await essai_de()
    await _apres_un_refus_et_une_boisson(sec, presse=True)
    await sec.tour("c'est tout", c_est_tout=True)
    assert _q(sec).get("type") == "relecture" and "proposer" not in sec.p["ventes"], sec.retours[-1]


async def test_une_question_par_famille_et_rien_apres_l_enregistrement(essai_de):
    """E9 (C8, P2) : une question par famille et par appel ; aucune question sur une commande enregistrée (« ah, et une regina » après le « oui ») ni sur une
    commande reprise d'un autre appel ; aucune quand une allergie est connue (P15)."""
    from api.services.commande import etape as ETAPE
    from api.services.commande import moteur
    from api.services.commande import panier as P

    e = await essai_de()
    q = await _a_la_premiere_proposition(e)
    await e.tour("non merci", reponse={"question_id": q["id"], "sens": "refuse"})
    await e.tour("une regina normale", ajouter=[{"article": "regina", "quantite": 1, "variante": "Normale"}])
    assert _q(e).get("type") != "proposition" and set(e.p["ventes"]) == {"completer"}
    await AC.jusqu_a_l_enregistrement(e)
    avant = json.dumps(e.p["ventes"], sort_keys=True)
    await e.tour("ah, et une regina normale", ajouter=[{"article": "regina", "quantite": 1, "variante": "Normale"}])
    assert _q(e).get("type") != "proposition" and json.dumps(e.p["ventes"], sort_keys=True) == avant, e.retours[-1]
    assert len(await _ventes(e)) == len(e.p["ventes"])

    regles = moteur.Reglages()
    p = P.nouveau()
    assert moteur.famille_libre(p, regles, "completer") and moteur.famille_libre(p, regles, "proposer")
    reprise = {**P.nouveau(), ETAPE.CLE_DE_LA_REPRISE: {"remplace": str(uuid.uuid4())}}
    assert not moteur.famille_libre(reprise, regles, "completer") and not moteur.famille_libre(reprise, regles, "proposer")
    enregistree = {**P.nouveau(), "enregistree": {"numero": str(uuid.uuid4())}}
    assert not moteur.famille_libre(enregistree, regles, "completer") and not moteur.famille_libre(enregistree, regles, "proposer")
    allergie = {**P.nouveau(), "notes_du_greffier": {"allergie": "noix"}}
    assert not moteur.famille_libre(allergie, regles, "completer")
    assert not moteur.famille_libre(P.nouveau(), moteur.Reglages(vente_en_plus=False), "completer")


# --------------------------------------------------------------------------------------------------------------------------- E10 et l'inventaire


def test_le_contrat_6_est_intact_et_la_case_presse_vient_de_l_ecart_v7():
    """E10 : ``6.json`` identique à l'octet (comparé en LF) ; la case ``presse`` entre en v7 par l'écart ``V1-presse`` (états qui ont des lignes) et ``7.json`` est sa dérivation."""
    from api.services.commande.contrat import LISTES
    from api.services.gabarits.restauration.textes import banc as B

    assert hashlib.sha256((CONTRATS / "6.json").read_bytes().replace(b"\r\n", b"\n")).hexdigest() == CONTRAT_6_LF
    assert '"presse"' not in (CONTRATS / "6.json").read_text(encoding="utf-8")
    [ecart] = [a for a in json.loads(ECARTS_V7.read_text(encoding="utf-8"))["cases_ajoutees"] if a["n"] == "V1-presse"]
    assert (ecart["case"], ecart["quand"], ecart["schema"]["type"]) == ("presse", ["c_est_tout", "retirer_article"], "boolean")
    assert json.loads((CONTRATS / "7.json").read_text(encoding="utf-8")) == B.derivation_du_contrat(B.rendus(), {"commande": set(LISTES)})
    assert '"presse"' in (CONTRATS / "7.json").read_text(encoding="utf-8")


def test_seule_la_porte_de_la_vente_ecrit_son_etat():
    """Geste 13 (piège 2) : ``vente_coupee`` et ``ventes`` ne sont écrits que par la porte de la vente (``moteur/proposition.py``) et le panier neuf (``panier.py``) ;
    les anciens marqueurs (``proposition_refusee``, ``vente_en_plus_faite``) et ``repartir_de_zero`` (DC-6) n'existent plus nulle part dans ``services``."""
    ecriture = re.compile(r"""\[['"](vente_coupee|ventes)['"]\]\s*=(?!=)|['"](vente_coupee|ventes)['"]\s*:|setdefault\(['"](vente_coupee|ventes)['"]|pop\(['"](vente_coupee|ventes)['"]""")
    ecrivains, morts = set(), set()
    for f in (API / "services").rglob("*.py"):
        texte = f.read_text(encoding="utf-8")
        nom = f.relative_to(API / "services").as_posix()
        if ecriture.search(texte):
            ecrivains.add(nom)
        if re.search(r"proposition_refusee|vente_en_plus_faite|repartir_de_zero", texte):
            morts.add(nom)
    assert ecrivains == {"commande/moteur/proposition.py", "commande/panier.py"}, sorted(ecrivains)
    assert not morts, sorted(morts)
