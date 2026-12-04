"""[.mark] Correctifs D1 (02/12), point 18 de l'audit complet de Pierre : toute marque « alerté » se pose APRÈS le départ d'au moins un canal (piège 36), par UNE porte.

Avant : « restée nouvelle », ticket non imprimé, annulation perdue, filet d'une retenue, etc. posaient leur marque puis alertaient ; si aucun canal ne partait (courriel en panne, aucun
destinataire), la marque restait et l'alerte ne se redisait jamais. Après : ``marquer_puis_alerter`` (``envoi_caisse``) défait la marque quand rien n'est parti ; le passage suivant alerte.
Ex. Client « Une regina » (commande reçue en caisse, personne ne la prend) / avant : le courriel tombe en panne à 12 h 05, plus jamais d'alerte ; après : l'alerte part à 12 h 06.

Un test d'inventaire (arbre syntaxique) échoue si une marque d'alerte est posée hors de la porte.
"""

from __future__ import annotations

import ast
import asyncio
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from api.db.bases_clients import connexion as schema
from api.db.bases_clients import horloge
from api.services.restauration.caisse import annulation_caisse as AN
from api.services.restauration.caisse import envoi_a_la_fin as FIN
from api.services.restauration.caisse import envoi_caisse as EC
from api.services.restauration.caisse import rattrapage as rat
from api.services.restauration.caisse import tickets as tk
from api.tests.mark import equipe_commun as _EQUIPE_COMMUN
sans_preparation_des_organisations = _EQUIPE_COMMUN.sans_preparation_des_organisations
from api.tests.mark import test_base_client as _TEST_BASE_CLIENT
base_essai = _TEST_BASE_CLIENT.base_essai
from api.tests.mark import test_contacts_portail as _TEST_CONTACTS_PORTAIL
seconde_base = _TEST_CONTACTS_PORTAIL.seconde_base
from api.tests.mark import test_restauration_caisse_routes as _TEST_RESTAURATION_CAISSE_ROUTES
application_configuree = _TEST_RESTAURATION_CAISSE_ROUTES.application_configuree
from api.tests.mark.test_restauration_envoi_caisse import commande_en_base
from api.tests.mark.test_restauration_imprimante import _avec_imprimante
from api.tests.mark.test_restauration_rattrapage import branche_de_la_caisse
from api.tests.mark.test_restauration_tickets import _ticket, _vieillir_le_ticket
import pytest
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")

SERVICES = Path(__file__).resolve().parents[3] / "services"
# Les marques d'alerte de la base (``restauration_liaison``) : chacune se pose dans la porte, jamais à la main (piège 36)
MARQUES = {"marquer_l_alerte_d_annulation", "marquer_l_alerte_du_filet", "marquer_l_alerte_d_une_commande_partie", "marquer_l_allergie_alertee", "marquer_l_alerte_nouvelle",
           "marquer_l_alerte_du_ticket"}


class SecoursEnPanne:
    """Le courriel tombe en panne ``pannes`` fois, puis part : aucun canal ne part tant qu'il lève (pas d'imprimante, pas de numéro de gérant dans ces bases)."""

    def __init__(self, pannes: int = 1):
        self.pannes, self.messages = pannes, []

    async def __call__(self, organisation, sujet, texte):
        if self.pannes > 0:
            self.pannes -= 1
            raise RuntimeError("courriel en panne")
        self.messages.append((organisation, sujet, texte))


JEUDI_MIDI = datetime(2026, 11, 12, 12, 0, tzinfo=ZoneInfo("Europe/Paris"))


async def _envoyee_sans_reponse(base: str, etab: int) -> str:
    """Une commande reçue par la caisse (``ref_fournisseur``), envoyée jeudi à midi, dans les heures d'ouverture : personne ne la prend."""
    numero = await commande_en_base(base, etab, statut="envoyee")
    c = await schema.connecter(base)
    try:
        for jour in range(1, 8):
            await c.execute("INSERT INTO mark.horaire (site_id, jour, ouverture, fermeture) VALUES ($1, $2, '11:00'::text::time, '14:00'::text::time)", etab, jour)
        await c.execute("UPDATE mark.resto_commande SET ref_fournisseur = 'r-1', envoyee_le = $2 WHERE numero = $1", uuid.UUID(numero), JEUDI_MIDI)
    finally:
        await c.close()
    return numero


async def _valeur(base: str, requete: str, *args):
    c = await schema.connecter(base)
    try:
        return await c.fetchval(requete, *args)
    finally:
        await c.close()


async def test_restee_nouvelle_courriel_en_panne_ecrite_au_portail_des_le_premier_passage(  # F53 : renommé (A-1, 03 § B : au portail dès le premier passage)
    db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    numero = await _envoyee_sans_reponse(cas.base_a, etab)
    secours = SecoursEnPanne(1)

    async def passer(minutes: int) -> None:
        with horloge.remplacer(cas.base_a, JEUDI_MIDI + timedelta(minutes=minutes)):  # temps simulé, ouvert (11 h à 14 h)
            await rat.alerte_des_commandes_sans_reponse(None, bases=[(cas.a, cas.base_a)], secours=secours)

    await passer(6)
    # Règle 2, décision du coordinateur du 03/12 (R-G de la fiche 6, A-1 ; 03-envoi-et-alertes § B : « parti » = au moins écrite au portail) :
    # le courriel tombe mais l'alerte est écrite au portail : partie, sa marque confirmée, le courriel raté lisible ; le passage suivant ne la redit pas
    assert secours.messages == [] and await _valeur(cas.base_a, "SELECT count(*) FROM mark.resto_alerte WHERE numero = $1 AND raison = $2 AND reprendre_le IS NULL AND courriel = 'rate'", uuid.UUID(numero), "restee_nouvelle") == 1
    await passer(7)
    assert secours.messages == [], "écrite au portail = partie : pas de rejeu"
    await passer(8)
    assert secours.messages == [], "témoin : une fois partie, jamais deux fois"


async def test_ticket_non_imprime_courriel_en_panne_ecrit_au_portail_des_le_premier_passage(  # F53 : renommé (A-1)
    db_session, seconde_base, sans_preparation_des_organisations):
    cas, etab, _ = await _avec_imprimante(db_session, seconde_base)
    numero = await _ticket(cas.base_a, cas.a, etab)
    await _vieillir_le_ticket(cas.base_a, numero, 10)
    secours = SecoursEnPanne(1)
    await tk.surveiller_les_tickets(None, bases=[(cas.a, cas.base_a)], secours=secours)
    # Règle 2, décision du coordinateur du 03/12 (R-G de la fiche 6, A-1 ; 03-envoi-et-alertes § B : « parti » = au moins écrite au portail) :
    # le ticket non imprimé est au portail (sa ligne, courriel raté), la marque du ticket tient et confirmée ; pas de rejeu
    assert secours.messages == [] and await _valeur(cas.base_a, "SELECT count(*) FROM mark.resto_alerte WHERE numero = $1 AND raison = $2 AND reprendre_le IS NULL AND courriel = 'rate'", uuid.UUID(numero), EC.RAISON_TICKET_NON_IMPRIME) == 1
    assert await _valeur(cas.base_a, "SELECT alerte_le IS NOT NULL AND alerte_reprendre_le IS NULL FROM mark.resto_ticket WHERE numero = $1", uuid.UUID(numero))
    await tk.surveiller_les_tickets(None, bases=[(cas.a, cas.base_a)], secours=secours)
    assert secours.messages == []
    await tk.surveiller_les_tickets(None, bases=[(cas.a, cas.base_a)], secours=secours)
    assert secours.messages == []


async def test_filet_d_une_retenue_sans_accord_courriel_en_panne_ecrite_au_portail_la_ligne_annulee(  # F53 : renommé (A-1)
    db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    numero = await commande_en_base(cas.base_a, etab, statut="retenue")
    c = await schema.connecter(cas.base_a)
    try:
        secours = SecoursEnPanne(1)
        await FIN.ne_pas_envoyer_une_retenue_sans_accord(c, cas.a, etab, numero, secours)
        # Règle 2, décision du coordinateur du 03/12 (R-G de la fiche 6, A-1 ; 03-envoi-et-alertes § B : « parti » = au moins écrite au portail) :
        # au premier passage l'alerte « accord retiré » est au portail (courriel raté) : partie, la ligne est annulée ; le second passage ne redit rien
        ligne = await c.fetchrow("SELECT statut FROM mark.resto_commande WHERE numero = $1", uuid.UUID(numero))
        assert secours.messages == [] and ligne["statut"] == "annulee", dict(ligne)
        assert await c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE numero = $1 AND raison = $2 AND reprendre_le IS NULL AND courriel = 'rate'", uuid.UUID(numero), "accord_retire") == 1
        await FIN.ne_pas_envoyer_une_retenue_sans_accord(c, cas.a, etab, numero, secours)
        assert secours.messages == []
    finally:
        await c.close()


async def test_annulation_perdue_courriel_en_panne_ecrite_au_portail_des_le_dernier_essai(  # F53 : renommé (A-1)
    db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    numero = await commande_en_base(cas.base_a, etab, statut="annulee", tentatives=1)
    prise = SimpleNamespace(capacites=SimpleNamespace(annulation=True), annuler_commande=_refusee)
    c = await schema.connecter(cas.base_a)
    try:
        await c.execute("UPDATE mark.resto_commande SET annulation_a_dire_le = now(), annulation_essais = $2 WHERE numero = $1", uuid.UUID(numero), EC.TENTATIVES_MAX - 1)
        secours = SecoursEnPanne(1)
        await AN.dire_l_annulation(c, cas.a, etab, prise, numero, secours=secours)
        # Règle 2, décision du coordinateur du 03/12 (R-G de la fiche 6, A-1 ; 03-envoi-et-alertes § B : « parti » = au moins écrite au portail) :
        # l'annulation perdue est au portail au dernier essai (courriel raté) : partie ; l'essai suivant ne la redit pas
        assert secours.messages == [] and await c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE numero = $1 AND raison = $2 AND reprendre_le IS NULL AND courriel = 'rate'", uuid.UUID(numero), "annulation_perdue") == 1
        await AN.dire_l_annulation(c, cas.a, etab, prise, numero, secours=secours)
        assert secours.messages == []
    finally:
        await c.close()


async def _refusee(*_a, **_k):
    return SimpleNamespace(statut="REFUSEE")


def _marques_posees_hors_de_la_porte() -> list[str]:
    """Chaque appel d'une marque d'alerte de ``MARQUES`` dans ``services/`` (arbre syntaxique) qui n'est pas DANS un appel de ``marquer_puis_alerter``."""
    hors = []
    for chemin in SERVICES.rglob("*.py"):
        arbre = ast.parse(chemin.read_text(encoding="utf-8"))
        dans_la_porte: set[int] = set()
        for noeud in ast.walk(arbre):
            if isinstance(noeud, ast.Call) and _nom(noeud) == "marquer_puis_alerter":
                dans_la_porte |= {id(n) for n in ast.walk(noeud)}
        for noeud in ast.walk(arbre):
            if isinstance(noeud, ast.Call) and _nom(noeud) in MARQUES and id(noeud) not in dans_la_porte:
                hors.append(f"{chemin.name}:{noeud.lineno} {_nom(noeud)}")
            if isinstance(noeud, ast.Attribute) and noeud.attr in MARQUES and id(noeud) not in dans_la_porte and not _est_un_appel(arbre, noeud):
                hors.append(f"{chemin.name}:{noeud.lineno} {noeud.attr} (référence)")
    return hors


def _nom(appel: ast.Call) -> str:
    return appel.func.attr if isinstance(appel.func, ast.Attribute) else getattr(appel.func, "id", "")


def _est_un_appel(arbre: ast.AST, attribut: ast.Attribute) -> bool:
    return any(isinstance(n, ast.Call) and n.func is attribut for n in ast.walk(arbre))


def test_inventaire_aucune_marque_d_alerte_hors_de_la_porte():
    """Les huit endroits de la note (rattrapage ×2, annulation_caisse, envoi_caisse, envoi_a_la_fin ×3, tickets) et les deux déjà gardés passent TOUS par ``marquer_puis_alerter`` ; un endroit neuf qui
    pose sa marque à la main fait échouer ce test."""
    assert _marques_posees_hors_de_la_porte() == []
    assert hasattr(EC, "marquer_puis_alerter")


def test_inventaire_la_porte_est_utilisee_a_chaque_endroit_connu():  # renommé (règle 2) : « dix » ne disait plus le compte depuis CMD-12
    utilises = []
    appels_par_fonction: dict[str, int] = {}
    for chemin in SERVICES.rglob("*.py"):
        arbre = ast.parse(chemin.read_text(encoding="utf-8"))
        for noeud in ast.walk(arbre):
            if isinstance(noeud, ast.Call) and _nom(noeud) == "marquer_puis_alerter":
                utilises.append(chemin.name)
        if chemin.name == "envoi_caisse.py":
            for f in ast.walk(arbre):
                if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    appels_par_fonction[f.name] = sum(1 for n in ast.walk(f) if isinstance(n, ast.Call) and _nom(n) == "marquer_puis_alerter")
    # Règle 2, décision du coordinateur du 04/12 01 h 40 (« défaut zéro commande », 03 § B) : un treizième endroit, l'alerte « neuve_non_prise » (la neuve n'est pas prise par la
    # caisse, l'ancienne reste), second appel de la porte dans ``envoi_caisse.py`` (``dire_la_neuve_non_prise``) ; vérification de remplacement : elle passe par la porte, une fois
    assert appels_par_fonction.get("dire_la_neuve_non_prise") == 1 and appels_par_fonction.get("retirer_l_ancienne") == 1, appels_par_fonction
    # Clôture lot 3, CMD-12 (99-a-valider.md) : un onzième endroit, l'alerte « annulation perdue » quand la caisse tient une annulée (``alerter_si_la_caisse_tient_une_annulee``, seconde porte de ``annulation_caisse.py``)
    # Suite de CMD-12 (décision du coordinateur, 03/12, bloc « CMD-12/13 rendus » de decisions-du-coordinateur.md) : un douzième, l'alerte « la caisse tient une commande échouée »
    # (``alerter_si_la_caisse_tient_une_echouee``, troisième porte de ``annulation_caisse.py``), vérifiée par ``test_cloture_l3_cmd12_suite_reception_caisse.py``
    assert sorted(utilises) == sorted(["rattrapage.py"] * 2 + ["annulation_caisse.py"] * 3 + ["envoi_caisse.py"] * 2 + ["envoi_a_la_fin.py"] * 5 + ["tickets.py"]), utilises


async def test_un_courriel_qui_pend_est_coupe_la_marque_n_est_pas_posee_le_passage_suivant_alerte(db_session, seconde_base, sans_preparation_des_organisations, application_configuree, monkeypatch):
    """Reprise de l'audit : un courriel qui pend gardait le verrou de la commande. Coupé au délai, il compte pour « rien parti » : la marque est défaite, le passage suivant alerte."""
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    numero = await _envoyee_sans_reponse(cas.base_a, etab)
    monkeypatch.setattr(EC, "DELAI_DU_SECOURS", 0.05, raising=False)
    pendant = []

    async def courriel_qui_pend(_organisation, _sujet, _texte):
        pendant.append(1)
        await asyncio.sleep(2)

    secours = SecoursEnPanne(0)

    async def passer(minutes: int, qui) -> None:
        with horloge.remplacer(cas.base_a, JEUDI_MIDI + timedelta(minutes=minutes)):
            await rat.alerte_des_commandes_sans_reponse(None, bases=[(cas.a, cas.base_a)], secours=qui)

    await passer(6, courriel_qui_pend)
    # Règle 2, décision du coordinateur du 03/12 (R-G de la fiche 6, A-1 ; 03-envoi-et-alertes § B : « parti » = au moins écrite au portail) :
    # le courriel qui pend est coupé (raté) ; l'alerte est déjà écrite au portail : partie, marque confirmée ; le passage suivant ne la redit pas
    assert pendant == [1] and await _valeur(cas.base_a, "SELECT count(*) FROM mark.resto_alerte WHERE numero = $1 AND raison = $2 AND reprendre_le IS NULL AND courriel = 'rate'", uuid.UUID(numero), "restee_nouvelle") == 1
    await passer(7, secours)
    assert secours.messages == [], "écrite au portail = partie : pas de rejeu"
