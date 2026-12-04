"""[.mark] Lot 4, L4-5 (fiche « temps d'attente et conseil », lot TA-2, exigences T11 à T13, T15, T16 ; F10 bis, V-6, Q4-1) : la forme des faits du délai sur les
trois chemins (accueil, ``lire`` délai, enregistrement), et la commande prise sans heure.

TA-9 : ``delai_minutes`` (le chiffre), ``delai_renseigne`` (toujours là), ``quand_dit`` (l'heure arrondie, écrite par ``heure_dite``), la consigne « environ »
en ``a_faire`` ; ni ``texte`` ni ``minutes`` (une phrase composée par le code, piège 5, INV-50). TA-7 : l'heure en base est l'heure dite. V-6 (Evan, 02/12) :
chiffre vide à l'enregistrement : la commande est ENREGISTRÉE sans heure (``heure_annoncee`` NULL), ``delai_renseigne`` faux, aucune heure exigée de la
phrase, la consigne ``CONSIGNE_DELAI_INCONNU`` ; Q4-1 (tranchée par Pierre le 03/12 15 h 05) : une alerte « heure à confirmer » au PORTAIL seul, une par
commande, quand la commande part (la fin de l'appel ou le filet : ``envoyer_la_commande_retenue``), décidée par la règle de ``qui_prevenir``.

| Exigence | Test |
|---|---|
| T11 | ``test_deux_chemins_meme_forme`` |
| T12 | ``test_enregistree`` |
| T13, Q4-1 | ``test_enregistrement_sans_chiffre`` |
| T15 | ``test_dite_reservee_a_l_ecran`` |
| T16 | ``test_publication_zone_sans_delai`` |
| critère de fin (démonstration) | ``test_demonstration_emporter_35_a_19_52_30``, ``test_demonstration_bouton_vide`` |
"""

from __future__ import annotations

import ast
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from api.db.bases_clients import horloge
from api.db.bases_clients.restauration_formulaire import faits_de_l_etablissement
from api.services.actions_communes import phrases_d_information as INFO
from api.services.commande import porte
from api.services.restauration.caisse import envoi_caisse as EC
from api.services.restauration.caisse import qui_prevenir as QP
from api.tests.mark import test_base_client as BASE
from api.tests.mark import test_restauration_classeur_commande as CLASSEUR
from api.tests.mark.banc_a.commun import faire_monde  # noqa: F401
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.aides_canaux_du_restaurant import allumer_sms_et_courriel
from api.tests.mark.partie_1.porte_essai import essai_de  # noqa: F401

base_essai, base_prete, commerce = BASE.base_essai, BASE.base_prete, CLASSEUR.commerce
PARIS = ZoneInfo("Europe/Paris")
DEMO = datetime(2026, 11, 12, 19, 52, 30, tzinfo=PARIS)  # un jeudi soir, Casa ouvert (18 h à 22 h 30) ; 19 h 52 min 30 s
API = Path(__file__).resolve().parents[3]


def _faits(retour: dict) -> dict:
    faits: dict = dict(retour.get("faits") or {})
    for x in retour.get("resultats") or []:
        faits.update(x.get("faits") or {})
    return faits


def _retour_de_l_enregistrement(e) -> dict:
    return next(r for r in reversed(e.retours) if any(x.get("statut_du_module") == "ENREGISTREE" for x in r.get("resultats") or []))


async def _jusqu_a_l_enregistrement(e) -> dict:
    await AC.a_emporter(e)
    await AC.premier_article(e)
    await AC.refuser_la_proposition(e)
    await AC.jusqu_a_l_enregistrement(e)
    return _retour_de_l_enregistrement(e)


async def _alertes(e) -> list[tuple[str, str]]:
    return [(r["raison"], str(r["numero"])) for r in await e.monde.c.fetch("SELECT raison, numero FROM mark.resto_alerte WHERE site_id = $1 ORDER BY id", e.monde.a)]


# --------------------------------------------------------------------------------------------------------------------------------- T11


async def test_deux_chemins_meme_forme(essai_de):  # noqa: F811
    """T11 (TA-9, piège 2) : l'accueil (``heure_annoncee``) et ``lire`` délai rendent les mêmes faits : ``mode``, ``delai_minutes``, ``quand_dit``, ``delai_renseigne`` vrai, et la
    consigne « environ » (``CONSIGNE_ESTIMATION``) en ``a_faire`` ; ni ``texte`` ni ``minutes``. Casa : emporter à 20, jeudi midi : douze heures vingt."""
    e = await essai_de("casa-italia")
    accueil = await porte.executer(SimpleNamespace(nom="heure_annoncee"), {"mode_de_retrait": "emporter"}, e.ctx, 5.0)
    await AC.a_emporter(e)
    lu = await e.lecture(sujet="delai")
    for r in (accueil, lu):
        assert r["statut"] == "LU", r
        faits = r["faits"]
        assert (faits.get("mode"), faits.get("delai_minutes"), faits.get("quand_dit"), faits.get("delai_renseigne")) == ("emporter", 20, "douze heures vingt", True), r
        assert not {"texte", "minutes", "heure_sans_le_delai", "heure_sans_le_trajet"} & set(faits), r
        assert r.get("a_faire") == INFO.CONSIGNE_ESTIMATION, r
    assert {k: v for k, v in accueil["faits"].items()} == {k: v for k, v in lu["faits"].items() if k in accueil["faits"]}, (accueil, lu)


# --------------------------------------------------------------------------------------------------------------------------------- T12


async def test_enregistree(commerce):
    """T12 (TA-7, TA-9, piège 6) : emporter à 35, 19 h 52 min 30 s : ``quand_dit`` « vingt heures trente » (minute pleine + 35 = 20 h 27, arrondie à 5), ``delai_minutes`` 35,
    et l'heure écrite en base est l'heure dite."""
    await commerce.c.execute("UPDATE mark.resto_reglage_type SET delai_annonce = 35 WHERE site_id = $1 AND type = 'emporter'", commerce.a)
    with horloge.remplacer(commerce.base, DEMO):
        r = await CLASSEUR.enregistrer(commerce)
    assert r.statut == "ENREGISTREE", r
    assert (r.faits.get("quand_dit"), r.faits.get("delai_minutes"), r.faits.get("delai_renseigne")) == ("vingt heures trente", 35, True), r.faits
    attendue = datetime(2026, 11, 12, 20, 30, tzinfo=PARIS)
    assert r.faits["heure_annoncee"] == attendue, r.faits
    en_base = await commerce.c.fetchval("SELECT heure_annoncee FROM mark.resto_commande WHERE numero = $1", uuid.UUID(r.faits["numero"]))
    assert en_base == attendue, en_base
    assert "dite" not in (r.faits.get("annonce") or {}), r.faits  # INV-50 : plus de phrase composée par le code


# --------------------------------------------------------------------------------------------------------------------------------- T13


async def test_enregistrement_sans_chiffre(essai_de, monkeypatch):  # noqa: F811
    """T13 (V-6, Q4-1) : Client « Une margherita à emporter. » … « Oui c'est bon. » (bouton de l'emporter vide) / avant : « dans zéro minute », ou une heure sans délai /
    après : ``ENREGISTREE``, ``heure_annoncee`` NULL en base, aucun ``quand_dit``, ``delai_renseigne`` faux, aucune heure exigée, la consigne ``CONSIGNE_DELAI_INCONNU`` ;
    à la fin de l'appel, UNE alerte « heure à confirmer » au portail, et rien d'autre (ni SMS ni courriel, même allumés)."""
    allumer_sms_et_courriel(monkeypatch)
    courriels: list = []

    async def courriel(*a, **k):
        courriels.append(a)
        return True

    monkeypatch.setattr(EC, "courriel_de_l_alerte", courriel)
    e = await essai_de("casa-italia")
    await e.monde.c.execute("UPDATE mark.resto_reglage_type SET delai_annonce = NULL WHERE site_id = $1 AND type = 'emporter'", e.monde.a)
    retour = await _jusqu_a_l_enregistrement(e)
    faits = _faits(retour)
    assert faits.get("delai_renseigne") is False and not {"quand_dit", "delai_minutes", "heure_sans_le_delai"} & set(faits), retour
    textes = e.fiche_de_l_appel.get(porte.CLE_TEXTES_DU_CODE) or {}
    assert not textes.get("chiffres_exiges"), textes  # TA-11 : aucune heure exigée de la phrase
    assert INFO.CONSIGNE_DELAI_INCONNU in str(retour.get("a_faire") or ""), retour
    numero = e.p["enregistree"]["numero"]
    assert await e.monde.c.fetchval("SELECT heure_annoncee FROM mark.resto_commande WHERE numero = $1", uuid.UUID(numero)) is None
    assert await _alertes(e) == []  # rien avant que la commande parte (elle est retenue jusqu'à la fin de l'appel)
    await e.finir_l_appel()
    assert await e.monde.c.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1", uuid.UUID(numero)) != "retenue"
    assert await _alertes(e) == [(QP.RAISON_HEURE_A_CONFIRMER, numero)], await _alertes(e)
    assert courriels == [], courriels  # portail seul (Q4-1) : ni courriel ni SMS au restaurant
    await e.finir_l_appel()  # rejouée : une par commande
    assert await _alertes(e) == [(QP.RAISON_HEURE_A_CONFIRMER, numero)]


async def test_temoin_une_commande_avec_son_heure_n_alerte_pas(essai_de):  # noqa: F811
    """Témoin de T13 : le bouton à 20 : aucune alerte « heure à confirmer »."""
    e = await essai_de("casa-italia")
    await _jusqu_a_l_enregistrement(e)
    await e.finir_l_appel()
    assert "heure_a_confirmer" not in [r for r, _ in await _alertes(e)]  # la raison de Q4-1, écrite à la main (témoin vert sur le code d'avant)


def test_regle_qui_prevenir_d_une_commande_sans_heure():
    """Q4-1 (R-E) : la règle « qui prévenir » d'une commande sans heure est écrite une fois : sans heure annoncée ni heure voulue, le portail ; sinon personne."""
    maintenant = datetime(2026, 11, 12, 20, 0, tzinfo=PARIS)
    assert QP.heure_a_confirmer({"heure_annoncee": None, "heure_voulue": None}) is True
    assert QP.heure_a_confirmer({"heure_annoncee": maintenant, "heure_voulue": None}) is False
    assert QP.heure_a_confirmer({"heure_annoncee": None, "heure_voulue": maintenant}) is False


# --------------------------------------------------------------------------------------------------------------------------------- T15


def test_dite_reservee_a_l_ecran():
    """T15 (TA-12, INV-50, piège 5) : ``annonce_heure.dite`` (la phrase composée) n'est importée que par ``restauration_temps.py`` (la puce du portail) ; aucun chemin vers la voix."""
    importeurs = []
    for chemin in API.rglob("*.py"):
        if "tests" in chemin.parts or ".venv" in chemin.parts:
            continue
        try:
            arbre = ast.parse(chemin.read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for noeud in ast.walk(arbre):
            if isinstance(noeud, ast.ImportFrom) and (noeud.module or "").endswith("annonce_heure") and any(a.name == "dite" for a in noeud.names):
                importeurs.append(chemin.name)
            if isinstance(noeud, ast.Attribute) and noeud.attr == "dite" and isinstance(noeud.value, ast.Name) and noeud.value.id == "annonce_heure":
                importeurs.append(chemin.name)
    assert sorted(set(importeurs)) == ["restauration_temps.py"], importeurs


# --------------------------------------------------------------------------------------------------------------------------------- T16


async def test_publication_zone_sans_delai(commerce):
    """T16 (TA-8) : une zone dont le délai est vide est un manque de la publication (jamais publiée « sans délai » sans le dire) ; témoin : toutes saisies, rien ne manque."""
    assert (await faits_de_l_etablissement(commerce.c, commerce.a))["zones.frais_et_delai"] is True
    await commerce.c.execute("UPDATE mark.resto_zone SET delai = NULL WHERE id = $1", commerce.zones["Senlis"])
    assert (await faits_de_l_etablissement(commerce.c, commerce.a))["zones.frais_et_delai"] is False


# --------------------------------------------------------------------------------------------------------------------------------- critère de fin


@pytest.mark.parametrize("faire_monde", [DEMO], indirect=True)
async def test_demonstration_emporter_35_a_19_52_30(essai_de):  # noqa: F811
    """Critère de fin du lot TA-2 (par la vraie porte, sans modèle) : Client « À emporter, une margherita. » … « Oui c'est bon, par carte. » (19 h 52 min 30 s, bouton à 35) /
    Agent « C'est noté, elle sera prête vers vingt heures trente, environ trente-cinq minutes. » : ``quand_dit`` « vingt heures trente », ``delai_minutes`` 35."""
    e = await essai_de("casa-italia")
    await e.monde.c.execute("UPDATE mark.resto_reglage_type SET delai_annonce = 35 WHERE site_id = $1 AND type = 'emporter'", e.monde.a)
    faits = _faits(await _jusqu_a_l_enregistrement(e))
    assert (faits.get("quand_dit"), faits.get("delai_minutes"), faits.get("delai_renseigne")) == ("vingt heures trente", 35, True), faits
    textes = e.fiche_de_l_appel.get(porte.CLE_TEXTES_DU_CODE) or {}
    assert textes.get("chiffres_exiges") == {"quand": "vingt heures trente"}, textes  # TA-11 : l'heure seule est exigée


@pytest.mark.parametrize("faire_monde", [DEMO], indirect=True)
async def test_demonstration_bouton_vide(essai_de):  # noqa: F811
    """Critère de fin, second temps : le chiffre vidé en base : ``ENREGISTREE`` sans ``quand_dit`` ; à la fin de l'appel, l'alerte « heure à confirmer » au portail."""
    e = await essai_de("casa-italia")
    await e.monde.c.execute("UPDATE mark.resto_reglage_type SET delai_annonce = NULL WHERE site_id = $1 AND type = 'emporter'", e.monde.a)
    retour = await _jusqu_a_l_enregistrement(e)
    assert "quand_dit" not in _faits(retour) and _faits(retour).get("delai_renseigne") is False, retour
    await e.finir_l_appel()
    assert [r for r, _ in await _alertes(e)] == [QP.RAISON_HEURE_A_CONFIRMER]


def test_horloge_de_la_demonstration():
    """Le décor de la démonstration : 19 h 52 min 30 s + 35 = 20 h 27 min 30 s ; minute pleine + 35 = 20 h 27, arrondie à 5 : 20 h 30 (D5, TA-5)."""
    assert (DEMO.replace(second=0) + timedelta(minutes=35)).minute == 27
