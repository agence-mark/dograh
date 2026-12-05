"""[.mark] Lot 4, L4-9 (fiche « temps d'attente et conseil », lot C-2 « CO ») : le conseil au client qui hésite (D1 à D8 d'Evan ; CO-1 à CO-14).

Le client demande un conseil : ``lire {sujet: "carte", conseil: true}``. Le code rend des FAITS (jamais une phrase, piège 5) : les deux premiers plats de l'échelle
cœur, meilleure vente, plat du moment, filtrés (alcool, rupture, hors plage, allergie, déjà proposé) ; le modèle parle. Une donnée absente n'est jamais « sûr » (INV-14).
Ex. Client « Vous me conseillez quoi ? » / Agent (consigne : deux plats, les mots de leur description) « Le Tiramisu, fait maison, ou la Panna cotta, à la vanille. ».

Les cas de choix se jouent sur une source d'essai (la carte est un décor), la vraie porte ``lire`` et le vrai crochet du métier ; la lecture des données (``catalogue``,
``carte_a_lire``) se joue sur la vraie base.

| N° | Exigence | Test |
|---|---|---|
| C7 | deux cœurs disponibles : ces deux-là, ``coeur`` vrai, la description telle que saisie | ``test_coeurs_d_abord`` |
| C8 | cœur en rupture, non vendable ou hors de sa plage : sauté, la meilleure vente suit ; ``catalogue`` expose ``indisponible`` | ``test_rupture_sautee``, ``test_catalogue_expose_les_faits_du_conseil`` |
| C9 | rien à mettre en avant, plusieurs rubriques : ``rubriques`` (celles qui ont un plat permis), aucun plat | ``test_question_sur_les_rubriques`` |
| C10 | une seule rubrique : ses deux premiers plats, aucune question | ``test_une_seule_rubrique`` |
| C11 | allergie de l'appel ou ``a_eviter`` : seulement les plats sûrs ; donnée absente ou mot inconnu : jamais conseillé | ``test_allergie`` |
| C12 | l'alcool n'est jamais conseillé | ``test_pas_d_alcool`` |
| C13 | deuxième demande : deux autres plats ; troisième : ``tout_lire_possible`` | ``test_refus_et_redite`` |
| C14 | ``conseil`` avec ``article`` : ``cases_incompatibles`` | ``test_cases_incompatibles`` |
| C15 | aucune phrase composée ; sans description : ``None`` | ``test_que_des_faits`` |
| C16 | ``lire`` passe par ``METIER.conseiller`` ; le panier ne change pas ; un seul appelant | ``test_lire_route_le_conseil`` |
| C18 | D7 : la carte d'une rubrique range cœurs puis meilleures ventes, les nomme, et joint les deux consignes | ``test_carte_d7`` |
| C19 | aucun mot de restaurant dans ``services/commande/`` hors de ``lire.py`` et du crochet | ``test_vocabulaire_hors_moteur`` |
| C20 | un plat conseillé porte ``cle_du_conseil(id)`` au journal, la clé que la vente lit | ``test_cle_partagee_avec_la_vente`` |
| démonstration | Casa Italia, la vraie porte : deux plats, deux autres, puis la lecture de la rubrique | ``test_demonstration_casa_italia`` |
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

import pytest

from api.services.actions_communes import journal_du_dit as J
from api.services.actions_communes import phrases_d_information as INFO
from api.services.commande import moteur
from api.services.commande import panier as P
from api.services.commande.lire import lire
from api.services.commande.moteur.socle import CLE_NOTES_DU_GREFFIER
from api.services.commande.resultat import Resultat
from api.services.restauration import crochets
from api.tests.mark.banc_a.commun import faire_monde  # noqa: F401
from api.tests.mark.partie_1.aides_signal import Carte
from api.tests.mark.partie_1.porte_essai import essai_de  # noqa: F401
from api.tests.mark.test_restauration_classeur_commande import base_essai, base_prete, commerce  # noqa: F401

SERVICES = Path(__file__).resolve().parents[3] / "services"
_METIER = ("prealable", "faits_a_donner", "noter_les_faits_donnes", "voir_un_article", "conseiller")


@pytest.fixture(autouse=True)
def metier(monkeypatch):
    """Le module du métier branché comme au démarrage (``inscrire``), remis comme avant à la fin de l'essai."""
    for nom in _METIER:
        monkeypatch.setattr(moteur.METIER, nom, getattr(moteur.METIER, nom, None), raising=False)
    crochets.inscrire()


def art(ident: str, nom: str, categorie: str = "Burgers", **plus: Any) -> dict[str, Any]:
    """Un article du catalogue tel que la source le donne (``signalements`` ``[]`` : la fiche dit « aucun »)."""
    return {"id": ident, "nom": nom, "categorie": categorie, "signalements": [], "obligatoires": [], **plus}


def noms(retour: dict[str, Any]) -> list[str]:
    return [c["nom"] for c in retour["faits"].get("conseils") or []]


async def conseil(articles: list[dict[str, Any]], p: dict[str, Any] | None = None, **cases: Any) -> dict[str, Any]:
    """``lire`` avec ``conseil`` sur la carte d'essai : la vraie porte, le vrai crochet du métier."""
    return await lire(Carte(articles), P.nouveau() if p is None else p, None, {"sujet": "carte", "conseil": True, **cases})


async def test_coeurs_d_abord():
    """C7 : deux cœurs disponibles, après une meilleure vente dans la carte : ces deux-là, dans l'ordre de la carte, avec leur description saisie."""
    r = await conseil([art("a", "Classic", meilleure_vente=True), art("b", "Bacon", coeur=True, description="Bœuf, bacon fumé"), art("c", "Veggie"),
                       art("d", "Cheese", coeur=True, description="Cheddar, oignons")], rubrique="Burgers")
    assert r["statut"] == "LU" and noms(r) == ["Bacon", "Cheese"], r
    assert [(c["coeur"], c["description"]) for c in r["faits"]["conseils"]] == [(True, "Bœuf, bacon fumé"), (True, "Cheddar, oignons")], r
    assert r.get("a_faire") == INFO.CONSIGNE_CONSEIL, r


async def test_echelle_meilleure_vente_puis_du_moment():
    """D2 : un seul cœur, puis la meilleure vente, puis le plat du moment dont le texte du jour est renseigné ; sans doublon, deux plats au plus."""
    r = await conseil([art("a", "Classic"), art("b", "Bacon", coeur=True), art("c", "Veggie", meilleure_vente=True),
                       art("d", "Cheese", du_moment={"renseigne": True, "texte_du_jour": "au bleu"})], rubrique="Burgers")
    assert noms(r) == ["Bacon", "Veggie"], r
    r = await conseil([art("a", "Classic"), art("b", "Bacon", du_moment={"renseigne": False}), art("d", "Cheese", du_moment={"renseigne": True, "texte_du_jour": "au bleu"})],
                      rubrique="Burgers")
    assert noms(r) == ["Cheese", "Classic"] and r["faits"]["conseils"][0]["texte_du_moment"] == "au bleu", r  # le texte du jour tel que saisi ; complété (R-G 1)


@pytest.mark.parametrize("cas", ["rupture", "non_vendable", "hors_plage"])
async def test_rupture_sautee(cas):
    """C8 : un cœur en rupture ou non vendable n'est pas au catalogue ; un cœur hors de sa plage y est, marqué ``indisponible`` : sauté, la meilleure vente suit."""
    coeur = art("a", "Bacon", coeur=True, **({"indisponible": {"jusqu_a": "11:00"}} if cas == "hors_plage" else {}))
    articles = [art("b", "Classic"), art("c", "Veggie", meilleure_vente=True)] + ([] if cas != "hors_plage" else [coeur])
    r = await conseil(articles, rubrique="Burgers")
    assert noms(r) == ["Veggie", "Classic"], r  # le cœur sauté ; l'échelle n'a qu'un plat, complété du premier plat permis de sa rubrique (coordinateur 05/12, R-G 1)


async def test_question_sur_les_rubriques():
    """C9 : rien à mettre en avant et plusieurs rubriques : les rubriques qui ont un plat permis (jamais celle de l'alcool seul), aucun plat, la consigne de demander laquelle."""
    r = await conseil([art("a", "Classic"), art("b", "Tiramisu", "Desserts"), art("c", "Mojito", "Cocktails", alcool=True)])
    assert r["faits"].get("rubriques") == ["Burgers", "Desserts"], r
    assert not r["faits"].get("conseils"), r
    assert r.get("a_faire") == INFO.CONSIGNE_CHOISIR_UNE_RUBRIQUE, r


async def test_une_seule_rubrique():
    """C10 : une seule rubrique avec un plat permis : ses deux premiers plats dans l'ordre de la carte, aucune question."""
    r = await conseil([art("a", "Classic"), art("b", "Bacon"), art("c", "Veggie"), art("d", "Mojito", "Cocktails", alcool=True)])
    assert noms(r) == ["Classic", "Bacon"] and "rubriques" not in r["faits"], r


async def test_allergie(monkeypatch):
    """C11 : ``a_eviter`` ou l'allergie de l'appel : seulement les plats que la donnée prouve sans l'allergène ; sans donnée, avec l'allergène, ou un mot inconnu : jamais conseillé."""
    articles = [art("a", "Classic", signalements=[{"code": "gluten"}]), art("b", "Bacon", signalements=None), art("c", "Veggie"), art("d", "Cheese")]
    r = await conseil(articles, rubrique="Burgers", a_eviter="gluten")
    assert noms(r) == ["Veggie", "Cheese"], r
    p = P.nouveau()
    p[CLE_NOTES_DU_GREFFIER] = {"allergie": "gluten"}  # l'allergie dite dans l'appel, sans que la case soit remplie
    assert noms(await conseil(articles, p, rubrique="Burgers")) == ["Veggie", "Cheese"]
    inconnu = await conseil(articles, rubrique="Burgers", a_eviter="kiwi")
    assert not noms(inconnu) and inconnu["faits"].get("aucun_plat_permis") is True and inconnu.get("a_faire") == INFO.CONSIGNE_NON_GARANTI, inconnu
    source = Carte(articles)

    async def regles():
        return {"allergies_renvoyees_au_restaurant": True}

    monkeypatch.setattr(source, "regles_d_information", regles)
    renvoye = await lire(source, P.nouveau(), None, {"sujet": "carte", "conseil": True, "a_eviter": "gluten"})
    assert renvoye["faits"].get("signalement") == "renvoye_au_restaurant" and not noms(renvoye), renvoye  # D22 : le restaurant répond


async def test_pas_d_alcool():
    """C12 : un cœur qui est de l'alcool n'est jamais conseillé."""
    r = await conseil([art("a", "Mojito", coeur=True, alcool=True), art("b", "Classic")], rubrique="Burgers")
    assert noms(r) == ["Classic"], r


async def test_filtre_du_mode():
    """CO-4 : un plat qui ne se commande que dans d'autres modes n'est pas conseillé à une commande dont le mode est connu."""
    p = {**P.nouveau(), "mode": "livraison"}
    r = await conseil([art("a", "Classic", coeur=True, modes=["emporter"]), art("b", "Bacon", modes=["livraison", "emporter"]), art("c", "Veggie")], p, rubrique="Burgers")
    assert noms(r) == ["Bacon", "Veggie"], r


async def test_refus_et_redite():
    """C13 (D8) : deuxième demande, deux autres plats jamais les mêmes ; troisième, ``tout_lire_possible`` et aucun plat. Une autre rubrique garde sa propre demande."""
    articles = [art(str(i), f"Plat {i}") for i in range(5)] + [art("x", "Tiramisu", "Desserts"), art("y", "Panna cotta", "Desserts")]
    p = P.nouveau()
    un = noms(await conseil(articles, p, rubrique="Burgers"))
    deux = noms(await conseil(articles, p, rubrique="Burgers"))
    assert len(un) == len(deux) == 2 and not set(un) & set(deux), (un, deux)
    trois = await conseil(articles, p, rubrique="Burgers")
    assert trois["faits"].get("tout_lire_possible") is True and not noms(trois), trois
    assert trois.get("a_faire") == INFO.CONSIGNE_TOUT_LIRE, trois
    assert noms(await conseil(articles, p, rubrique="Desserts")) == ["Tiramisu", "Panna cotta"]  # la demande se compte par rubrique


@pytest.mark.parametrize("ecritures", [("Burgers", "burgers", "burger"), ("Burgers", " BURGERS ", "Burgers")])
async def test_refus_compte_la_rubrique_retenue(ecritures):
    """D8 (F14 ligne 4, audit L4-9) : la demande se compte sur la rubrique RETENUE, jamais sur le texte dit : « Burgers », « burgers », « burger » (hors liste : toute la carte, qui n'a qu'une rubrique) font la même demande."""
    articles = [art(str(i), f"Plat {i}") for i in range(5)]
    p = P.nouveau()
    un = noms(await conseil(articles, p, rubrique=ecritures[0]))
    deux = noms(await conseil(articles, p, rubrique=ecritures[1]))
    assert len(un) == len(deux) == 2 and not set(un) & set(deux), (un, deux)
    trois = await conseil(articles, p, rubrique=ecritures[2])
    assert trois["faits"].get("tout_lire_possible") is True and not noms(trois), trois  # un seul plat restait : il n'est pas reproposé, la rubrique se lit
    assert trois["faits"].get("rubrique") == "Burgers", trois


async def test_refus_deux_rubriques_ecrites_autrement():
    """D8 : avec deux rubriques à la carte, « Burgers » puis « burgers » puis « BURGERS » comptent ensemble ; « Desserts » garde sa propre demande."""
    articles = [art(str(i), f"Plat {i}") for i in range(5)] + [art("x", "Tiramisu", "Desserts"), art("y", "Panna cotta", "Desserts")]
    p = P.nouveau()
    for ecrit in ("Burgers", "burgers"):
        assert len(noms(await conseil(articles, p, rubrique=ecrit))) == 2
    assert (await conseil(articles, p, rubrique="BURGERS"))["faits"].get("tout_lire_possible") is True
    assert noms(await conseil(articles, p, rubrique="Desserts")) == ["Tiramisu", "Panna cotta"]


async def test_sans_rubrique_la_troisieme_redonne_les_rubriques():
    """D8 : sans rubrique dite et plusieurs rubriques, aucune demande ne rend jamais ``tout_lire_possible`` avec ``rubrique: None`` : on redonne les rubriques (la consigne d'en choisir une)."""
    articles = [art("a", "Classic"), art("b", "Bacon"), art("c", "Tiramisu", "Desserts")]
    p = P.nouveau()
    for _ in range(3):
        r = await conseil(articles, p)
        assert r["faits"].get("rubriques") == ["Burgers", "Desserts"] and not r["faits"].get("tout_lire_possible") and not noms(r), r
        assert r.get("a_faire") == INFO.CONSIGNE_CHOISIR_UNE_RUBRIQUE, r


async def test_sans_rubrique_tout_propose_redonne_les_rubriques():
    """D8, R-G 2 sans rubrique : tout a été proposé (une rubrique dite, puis plus aucune) et plusieurs rubriques : les rubriques, jamais ``rubrique: None``."""
    articles = [art("a", "Classic"), art("b", "Tiramisu", "Desserts")]
    p = P.nouveau()
    assert noms(await conseil(articles, p, rubrique="Burgers")) == ["Classic"] and noms(await conseil(articles, p, rubrique="Desserts")) == ["Tiramisu"]
    r = await conseil(articles, p)
    assert r["faits"].get("rubriques") == ["Burgers", "Desserts"] and not r["faits"].get("tout_lire_possible"), r
    assert r.get("a_faire") == INFO.CONSIGNE_CHOISIR_UNE_RUBRIQUE, r


async def test_plats_epuises_sans_allergie():
    """R-G 2 (coordinateur 05/12) : tout a été proposé et aucune allergie en jeu : ``tout_lire_possible``, jamais « je ne peux pas le garantir » (réservé à l'allergie)."""
    p = P.nouveau()
    articles = [art("a", "Classic"), art("b", "Bacon")]
    assert noms(await conseil(articles, p, rubrique="Burgers")) == ["Classic", "Bacon"]
    r = await conseil(articles, p, rubrique="Burgers")
    assert r["faits"].get("tout_lire_possible") is True and not noms(r) and r.get("a_faire") == INFO.CONSIGNE_TOUT_LIRE, r


async def test_cases_incompatibles():
    """C14 : ``conseil`` avec ``article`` (ou contient, regime, la_liste) pose deux questions : ``cases_incompatibles``, aucun plat."""
    for autre in ({"article": "Bacon"}, {"contient": "bacon"}, {"regime": "halal"}, {"la_liste": True}):
        r = await conseil([art("a", "Classic")], **autre)
        assert r["faits"].get("cases_incompatibles") == ["conseil", next(iter(autre))] and not noms(r), (autre, r)


def _cles(valeur: Any):
    if isinstance(valeur, dict):
        for cle, v in valeur.items():
            yield cle
            yield from _cles(v)
    elif isinstance(valeur, list):
        for v in valeur:
            yield from _cles(v)


async def test_que_des_faits():
    """C15 : aucune phrase composée par le code ; sans description, ``description`` vaut ``None`` (jamais ``""``) ; un plat du moment sans texte vaut ``False``."""
    r = await conseil([art("a", "Classic", description=""), art("b", "Bacon", du_moment={"renseigne": False}, coeur=True)], rubrique="Burgers")
    assert not {"texte", "phrase"} & set(_cles(r["faits"])), r  # ``texte_du_moment`` est un autre nom, un fait saisi
    par_nom = {c["nom"]: c for c in r["faits"]["conseils"]}
    assert par_nom["Classic"]["description"] is None and par_nom["Bacon"]["description"] is None, r
    assert par_nom["Bacon"]["texte_du_moment"] is False and par_nom["Classic"]["texte_du_moment"] is False, r
    assert set(par_nom["Bacon"]) == {"nom", "description", "coeur", "meilleure_vente", "texte_du_moment"}, r  # CO-8 ; ``du_moment`` garde son sens côté vente (R-G 4)


async def test_lire_route_le_conseil(monkeypatch):
    """C16 : ``lire`` avec ``conseil`` passe par ``METIER.conseiller`` avec les cases dites ; sans crochet, INDISPONIBLE ; le panier ne bouge pas ; un seul appelant."""
    appels = []

    async def faux(source, copie, regles, **cases):
        appels.append(cases)
        return Resultat("OK", {"conseils": []}, "")

    monkeypatch.setattr(moteur.METIER, "conseiller", faux)
    p = P.nouveau()
    avant = copy.deepcopy(p)
    r = await lire(Carte([]), p, None, {"sujet": "carte", "conseil": True, "rubrique": "Burgers", "a_eviter": "gluten"})
    assert appels == [{"rubrique": "Burgers", "a_eviter": "gluten", "autres": []}], appels
    assert r["resultats"][0]["statut_du_module"] == "OK" and p == avant, (r, p)
    monkeypatch.setattr(moteur.METIER, "conseiller", None)
    r = await lire(Carte([]), p, None, {"sujet": "carte", "conseil": True})
    assert r["resultats"][0]["statut_du_module"] == "INDISPONIBLE", r
    lecteurs = sorted(f.name for f in SERVICES.rglob("*.py") if re.search(r"moteur\.METIER\.conseiller", f.read_text(encoding="utf-8")))
    assert lecteurs == ["lire.py"], lecteurs  # piège 2 : un seul chemin vers le conseil


async def test_cle_partagee_avec_la_vente():
    """C20 (CO-13) : chaque plat conseillé est posé au journal sous ``cle_du_conseil(id)`` (groupe ``conseil``), la clé que la vente lit ; un plat proposé n'est pas reproposé."""
    p = P.nouveau()
    articles = [art("p1", "Classic"), art("p2", "Bacon"), art("p3", "Veggie")]
    r = await conseil(articles, p, rubrique="Burgers")
    assert noms(r) == ["Classic", "Bacon"], r
    assert J.refs_du_conseil(p) == {"p1", "p2"} and J.deja_dit(p, J.cle_du_conseil("p1")), J._lu(p)
    assert J.entree(p, J.cle_du_conseil("p1")).get("groupe") == "conseil"
    assert noms(await conseil(articles, p, rubrique="Burgers")) == ["Veggie"]


def test_vocabulaire_hors_moteur():
    """C19 (piège 11) : ``coeur``, ``meilleure_vente`` et le crochet ``conseiller`` ne sont dans aucun fichier de ``services/commande/`` hors de ``lire.py`` et du socle (le crochet)."""
    motif = re.compile(r"coeur|meilleure_vente|conseiller")
    autorises = {"lire.py", "socle.py"}
    trouves = sorted(f"{f.parent.name}/{f.name}" for f in (SERVICES / "commande").rglob("*.py") if f.name not in autorises and motif.search(f.read_text(encoding="utf-8")))
    assert not trouves, trouves


# --------------------------------------------------------------------------- #
# La lecture des données : le vrai catalogue et la vraie carte, sur la vraie base
# --------------------------------------------------------------------------- #


async def _source(commerce):
    from api.services.restauration.appel_et_memoire.appel import Lieu
    from api.services.restauration.caisse.prises.prise_essai import PriseTest
    from api.services.restauration.source_commande import SourceClasseur

    return SourceClasseur(commerce.c, Lieu(commerce.base, commerce.a, 1), nom_prise="test", prise=PriseTest())


async def _coeur(commerce, ref: str) -> None:
    await commerce.c.execute("INSERT INTO mark.resto_surcouche (site_id, objet, ref, etoile) VALUES ($1, 'produit', $2, true) ON CONFLICT (site_id, objet, ref) DO UPDATE SET etoile = true",
                             commerce.a, ref)


async def test_catalogue_expose_les_faits_du_conseil(commerce):
    """C8 (piège 39) et geste 5 : le catalogue porte ``coeur``, ``description``, ``alcool``, ``modes``, ``du_moment``, ``meilleure_vente`` et ``indisponible`` pour chaque article."""
    from api.db.bases_clients import horloge
    from api.tests.mark.test_restauration_classeur_carte import JEUDI_MIDI

    source = await _source(commerce)
    with horloge.remplacer(commerce.base, JEUDI_MIDI):
        articles = (await source.catalogue("emporter"))["articles"]
    assert articles and all({"coeur", "description", "alcool", "modes", "du_moment", "meilleure_vente", "indisponible"} <= set(a) for a in articles), articles[:1]
    assert not any(a["coeur"] or a["meilleure_vente"] or a["indisponible"] for a in articles)  # rien n'est mis en avant : aucun cœur, aucune vente
    assert any(a["description"] for a in articles), "la carte de référence a des descriptions"


async def test_carte_d7(commerce):
    """C18 (D7, CO-10) : ``lire carte`` d'une rubrique range le cœur en tête, nomme ``coeurs`` et ``meilleures_ventes`` quand il y en a, et joint les deux consignes."""
    from api.db.bases_clients import horloge
    from api.tests.mark.test_restauration_classeur_carte import JEUDI_MIDI

    source = await _source(commerce)
    with horloge.remplacer(commerce.base, JEUDI_MIDI):
        avant = await lire(source, P.nouveau(), None, {"sujet": "carte", "rubrique": "Desserts"})
        liste = avant["faits"]["rubriques"][0]["articles"]
        assert len(liste) > 1 and "coeurs" not in avant["faits"]["rubriques"][0], avant  # sans cœur, la carte est inchangée (D7 : rien à mettre en avant)
        dernier = next(a for a in (await source.catalogue("emporter"))["articles"] if a["nom"] == liste[-1])
        await _coeur(commerce, dernier["id"])
        r = await lire(source, P.nouveau(), None, {"sujet": "carte", "rubrique": "Desserts"})
    assert r["faits"]["rubriques"][0]["articles"][0] == liste[-1] and r["faits"]["rubriques"][0]["coeurs"] == [liste[-1]], r  # par rubrique (R-G 3)
    assert "meilleures_ventes" not in r["faits"]["rubriques"][0] and "coeurs" not in r["faits"], r
    assert INFO.CONSIGNE_MIS_EN_AVANT in r["a_faire"] and INFO.CONSIGNE_QUELQUES_NOMS in r["a_faire"], r  # les deux consignes, aucune écrasée (CO-10)


async def test_demonstration_casa_italia(essai_de):  # noqa: F811
    """Critère de fin : la vraie porte, sans modèle, la carte de Casa Italia : deux plats, deux autres, puis ``tout_lire_possible`` ; et la lecture de la rubrique."""
    e = await essai_de("casa-italia")
    rubrique = "Pizzas Eccellenza"
    un = await e.lecture(sujet="carte", conseil=True, rubrique=rubrique)
    deux = await e.lecture(sujet="carte", conseil=True, rubrique=rubrique)
    assert len(noms(un)) == len(noms(deux)) == 2 and not set(noms(un)) & set(noms(deux)), (un, deux)
    trois = await e.lecture(sujet="carte", conseil=True, rubrique=rubrique)
    assert trois["faits"].get("tout_lire_possible") is True and not noms(trois), trois
    lue = await e.lecture(sujet="carte", rubrique=rubrique)
    assert set(noms(un) + noms(deux)) <= set(lue["faits"]["rubriques"][0]["articles"]), lue
