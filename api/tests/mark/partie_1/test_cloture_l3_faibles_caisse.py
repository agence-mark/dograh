"""[.mark] Clôture du moteur, lot 3, faibles « Caisse et alertes » (``cloture/faibles-lot-3-lots.md`` § 1 et § 2, lot 5 ; § 3 pour F47 ; CMD-12/13, A-1, A-3, DS-2).

| Test | Faible | Ce qu'il prouve |
|---|---|---|
| ``test_f47_pas_d_alerte_tant_que_l_annulation_est_en_route`` | F47 | la caisse dit « acceptée » d'une annulée dont l'annulation est encore dans son échelle : aucune alerte ; l'échelle échoue : UNE alerte |
| ``test_f38_fin_sans_organisation_mark_prevenu_une_fois`` | F38 | une vraie fin d'appel sans organisation avec une commande écrite : .mark prévenu, une fois (décision du 03/12 13 h 07) |
| ``test_f38_fin_sans_organisation_sans_commande_rien`` | F38 | témoin : rien d'écrit dans l'appel, rien à dire |
| ``test_f41_l_allergie_du_portail_reunit_l_ancienne_et_la_nouvelle`` | F41 | la même alerte redite avec une autre allergie : la ligne du portail porte les deux |
| ``test_f51_le_texte_de_l_echouee_vient_de_la_table`` | F51 | le texte et le SMS de « la caisse tient une échouée » sont lus dans ``TEXTES_D_ALERTE``, une seule écriture |
| ``test_f52_une_erreur_de_code_au_portail_se_journalise_a_part`` | F52 | ``au_portail`` : une erreur de code n'est plus avalée comme une panne de base (journal « code error », avec la pile) |
| ``test_f50_une_echec_tenue_par_la_caisse_n_est_jamais_renvoyee`` | F50 | témoin : une commande ``echec`` n'est ni relue par le rattrapage ni renvoyée |
| ``test_f54_la_confirmation_trouve_sa_marque_meme_si_la_neuve_change`` | F54 | la marque posée, puis la neuve change de statut avant la confirmation : la marque est confirmée (pas reprise, pas d'alerte en double) |
| ``test_f55_l_appel_de_l_ancienne_suit_toute_la_chaine`` | F55 | A remplacée par B, B par C : l'alerte de A est rattachée à l'appel de C (la neuve vivante la plus récente) |
| ``test_deja_fait_en_course_la_neuve_non_prise_est_dite`` | 04/12 02 h 03 | la neuve annulée par la caisse pendant son envoi (un autre geste passe avant) : l'ancienne reste et le restaurant le sait, une fois |
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from loguru import logger

from api.db.bases_clients import connexion as schema
from api.db.bases_clients import restauration
from api.db.bases_clients import restauration_liaison as liaison_db
from api.services.apres_appel import notification
from api.services.commande import panier as P
from api.services.restauration.caisse import annulation_caisse as AN
from api.services.restauration.caisse import envoi_a_la_fin as FIN
from api.services.restauration.caisse import envoi_caisse as EC
from api.services.restauration.caisse.prises import hubrise_reception as hr
from api.tests.mark.equipe_commun import sans_preparation_des_organisations  # noqa: F401
from api.tests.mark.partie_1.test_cloture_l2_invariants import _enregistree
from api.tests.mark.partie_1.test_cloture_l3_neuve_non_prise import CaisseQuiAnnule, _alertes, _ancienne_et_neuve, _statut, sms_vus  # noqa: F401
from api.tests.mark.test_contacts_portail import seconde_base  # noqa: F401
from api.tests.mark.test_restauration_caisse_routes import _caisse_enregistree, application_configuree  # noqa: F401
from api.tests.mark.test_restauration_envoi_caisse import Secours, commande_en_base
from api.tests.mark.test_restauration_envoi_caisse import _etablissement_branche as _branche_d_envoi
from api.tests.mark.test_restauration_hubrise_reception import _commande_envoyee, _etablissement_branche, _message, _ordre
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")


async def _refusee(*_a, **_k):
    from types import SimpleNamespace

    return SimpleNamespace(statut="REFUSEE")


def _journal() -> tuple[list[str], int]:
    lignes: list[str] = []
    return lignes, logger.add(lambda m: lignes.append(str(m)), level="DEBUG")


# ---------------------------------------------------------------- F47 (décision Q-N6 : pas d'alerte pendant l'échelle de rattrapage)


async def test_f47_pas_d_alerte_tant_que_l_annulation_est_en_route(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):  # noqa: F811
    """Client « Annulez ma commande. » / Agent « C'est annulé. » / la caisse dit encore « acceptée » pendant le deuxième essai : aucune alerte ; au dernier essai raté : une
    alerte « annulation perdue », une seule, même si la caisse le redit ensuite."""
    from types import SimpleNamespace

    pdv = "pdv-f47-" + uuid.uuid4().hex[:6]
    cas, etab = await _etablissement_branche(db_session, seconde_base, pdv)
    numero = await _commande_envoyee(cas.base_a, etab, ref="ref-f47", statut="acceptee")
    c = await schema.connecter(cas.base_a)
    try:
        await c.execute("UPDATE mark.resto_commande SET statut = 'annulee', cause_annulation = 'client', annulation_a_dire_le = now(), annulation_essais = 1 WHERE numero = $1",
                        uuid.UUID(numero))
    finally:
        await c.close()
    caisse = _caisse_enregistree(pdv=pdv, ordres={"ref-f47": _ordre("21-commande-acceptee.json", id="ref-f47", private_ref=numero)})
    prevenus: list[str] = []

    async def secours(_organisation, _sujet, texte):
        prevenus.append(texte)

    await hr.traiter_le_message(None, _message("m-f47-a", location_id=pdv, order_id="ref-f47"), transport=caisse, secours=secours)
    assert prevenus == [], "l'annulation est encore dans son échelle : aucune alerte"
    c = await schema.connecter(cas.base_a)
    try:
        await c.execute("UPDATE mark.resto_commande SET annulation_essais = $2 WHERE numero = $1", uuid.UUID(numero), EC.TENTATIVES_MAX - 1)
        prise = SimpleNamespace(capacites=SimpleNamespace(annulation=True), annuler_commande=_refusee)
        await AN.dire_l_annulation(c, cas.a, etab, prise, numero, secours=secours)  # le dernier essai rate
    finally:
        await c.close()
    assert len(prevenus) == 1 and "Annulez-la dans la caisse" in prevenus[0], prevenus
    await hr.traiter_le_message(None, _message("m-f47-b", location_id=pdv, order_id="ref-f47"), transport=caisse, secours=secours)
    assert len(prevenus) == 1, "une alerte par cause et par commande (CMD-9)"


# ---------------------------------------------------------------- F38 (fin d'appel sans organisation : panne de notre code, .mark une fois)


def _fiche_avec_une_commande_ecrite() -> dict:
    return {P.CLE: {**P.nouveau(), "enregistree": {"numero": str(uuid.uuid4())}}}


def _notifications(monkeypatch) -> list[tuple[Any, str, str]]:
    vus: list[tuple[Any, str, str]] = []
    prises: set[str] = set()

    async def notifier(organisation, sujet, _texte, *, portee: str = "tous"):
        vus.append((organisation, portee, sujet))
        return ["quelqu-un@essai.test"]

    async def une_fois(cle):
        if cle in prises:
            return False
        prises.add(cle)
        return True

    async def oublier(cle):
        prises.discard(cle)

    monkeypatch.setattr(notification, "notifier", notifier)
    monkeypatch.setattr(FIN, "une_seule_fois", une_fois, raising=False)
    monkeypatch.setattr(FIN, "oublier_une_fois", oublier, raising=False)
    return vus


@pytest.mark.asyncio
async def test_f38_fin_sans_organisation_mark_prevenu_une_fois(monkeypatch):
    """L'appel finit sans son organisation alors qu'il a écrit une commande : elle ne part pas, le restaurant ne peut pas le savoir ; .mark seul, UNE fois (fin rejouée)."""
    vus = _notifications(monkeypatch)
    fiche = _fiche_avec_une_commande_ecrite()
    await FIN.envoyer_la_commande_de_l_appel(None, "appel-f38", fiche)
    await FIN.envoyer_la_commande_de_l_appel(None, "appel-f38", fiche)
    assert [(o, p) for o, p, _ in vus] == [(None, "mark")], vus


@pytest.mark.asyncio
async def test_f38_fin_sans_organisation_sans_commande_rien(monkeypatch):
    """Témoin : sans commande écrite dans l'appel, rien n'est perdu, personne n'est dérangé."""
    vus = _notifications(monkeypatch)
    await FIN.envoyer_la_commande_de_l_appel(None, "appel-f38b", {P.CLE: P.nouveau()})
    assert vus == []


# ---------------------------------------------------------------- F41 (l'allergie du portail réunit, jamais l'une à la place de l'autre)


async def test_f41_l_allergie_du_portail_reunit_l_ancienne_et_la_nouvelle(essai_de):
    """La même alerte (même cause, même commande, même appel) écrite deux fois, avec « noix » puis « sésame » : la ligne du portail dit les deux."""
    e, numero = await _enregistree(essai_de)
    premier = await EC.au_portail(e.monde.c, e.monde.a, numero, "accord_retire", allergie="noix")
    second = await EC.au_portail(e.monde.c, e.monde.a, numero, "accord_retire", allergie="sésame")
    assert premier is not None and premier == second
    allergie = await e.monde.c.fetchval("SELECT allergie FROM mark.resto_alerte WHERE id = $1", premier)
    assert "noix" in (allergie or "") and "sésame" in (allergie or ""), allergie
    await EC.au_portail(e.monde.c, e.monde.a, numero, "accord_retire", allergie="noix")  # déjà dite : rien de doublé
    assert await e.monde.c.fetchval("SELECT allergie FROM mark.resto_alerte WHERE id = $1", premier) == allergie


# ---------------------------------------------------------------- F51 (une seule écriture du texte « la caisse tient une échouée »)


@pytest.mark.asyncio
async def test_f51_le_texte_de_l_echouee_vient_de_la_table(monkeypatch):
    raison = AN.RAISON_ECHOUEE_TENUE_PAR_LA_CAISSE
    monkeypatch.setitem(EC.TEXTES_D_ALERTE, raison, EC.TexteDAlerte("Sujet {court} lu", "Texte {court} lu", "Text {court} read", "SMS {{numero_court}} lu"))
    commande = {"numero": str(uuid.uuid4()), "numero_court": "C9", "client": {"telephone": "+33600000009"}, "note": None}
    sujet, texte = AN.texte_de_l_echouee_tenue_par_la_caisse(commande)
    assert sujet == "Sujet C9 lu" and texte.startswith("Texte C9 lu\nText C9 read\n"), (sujet, texte)
    vus: dict[str, Any] = {}

    async def commande_complete(*_a, **_k):
        return commande

    async def portail(*_a, **_k):
        return None

    async def echelle(*_a, modele_sms=None, **_k):
        vus["sms"] = modele_sms
        return {"sms": 0, "ticket": None}

    async def courriel(*_a, **_k):
        return None

    monkeypatch.setattr(AN, "commande_complete", commande_complete)
    monkeypatch.setattr(AN, "au_portail", portail)
    monkeypatch.setattr(AN, "secours_de_la_commande", echelle)
    monkeypatch.setattr(EC, "noter_le_courriel", courriel)  # P14 (décor) : l'état du courriel est noté par envoi_caisse.courriel_de_l_alerte, plus par annulation_caisse

    async def secours(*_a):
        return ["x"]

    await AN._alerter(None, 7, 3, commande["numero"], 0, secours, raison)
    assert vus["sms"] == "SMS {{numero_court}} lu", vus


# ---------------------------------------------------------------- F52 (au_portail n'avale plus une erreur de code)


class _Connexion:
    def transaction(self):
        class _T:
            async def __aenter__(self_):
                return None

            async def __aexit__(self_, *_):
                return False

        return _T()


@pytest.mark.asyncio
@pytest.mark.parametrize(("erreur", "attendu", "pas_attendu"), [(KeyError("champ"), "code error", "database"), (OSError("base tombée"), "database", "code error")],
                         ids=["code", "base"])
async def test_f52_une_erreur_de_code_au_portail_se_journalise_a_part(monkeypatch, erreur, attendu, pas_attendu):
    async def ecrire(*_a, **_k):
        raise erreur

    monkeypatch.setattr(liaison_db, "ecrire_l_alerte_au_portail", ecrire)
    lignes, puits = _journal()
    try:
        assert await EC.au_portail(_Connexion(), 3, str(uuid.uuid4()), "accord_retire") is None  # ne lève jamais : les autres canaux partent
    finally:
        logger.remove(puits)
    dites = [ligne for ligne in lignes if "portal" in ligne]
    assert dites and any(attendu in ligne for ligne in dites) and not any(pas_attendu in ligne for ligne in dites), dites


# ---------------------------------------------------------------- F50 (témoin : une échouée tenue par la caisse n'est jamais renvoyée)


async def test_f50_une_echec_tenue_par_la_caisse_n_est_jamais_renvoyee(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):  # noqa: F811
    cas, etab = await _branche_d_envoi(db_session, seconde_base)
    numero = await commande_en_base(cas.base_a, etab, statut="echec", tentatives=5)
    c = await schema.connecter(cas.base_a)
    try:
        await c.execute("UPDATE mark.resto_commande SET ref_fournisseur = 'ref-f50', dernier_essai_le = now() - interval '1 day' WHERE numero = $1", uuid.UUID(numero))
        assert numero not in await liaison_db.commandes_a_reprendre(c, etab)
    finally:
        await c.close()
    from api.tests.mark.test_restauration_envoi_caisse import CaisseQuiRegistre

    caisse, secours = CaisseQuiRegistre(), Secours()
    issue = await EC.envoyer_la_commande(cas.a, cas.base_a, etab, numero, transport=caisse.transport, secours=secours)
    assert issue is not None and issue.issue == "fait" and caisse.posts() == 0 and secours.messages == []
    assert await _statut(cas.base_a, numero) == "echec"


# ---------------------------------------------------------------- F54, F55 (l'appel d'une alerte : stable, et le long de la chaîne)


async def _commande(c, etab: int, *, statut: str, appel: str | None = None, remplace: str | None = None, il_y_a_min: int = 0) -> str:
    numero = uuid.uuid4()
    await c.execute(
        "INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, telephone, tentatives, ref_fournisseur, appel_id, remplace, cree_le, accord_donne_le, "
        "dernier_essai_le) VALUES ($1, 'C5', $2, 'emporter', 1000, $3::text, '+33600000005', 1, $7, $4, $5, now() - ($6 * interval '1 minute'), "
        "CASE WHEN $3::text = 'retenue' THEN now() END, CASE WHEN $3::text IN ('nouvelle', 'envoyee') THEN now() END)",
        numero, etab, statut, appel, uuid.UUID(remplace) if remplace else None, il_y_a_min, f"ref-{numero}")
    return str(numero)


async def test_f54_la_confirmation_trouve_sa_marque_meme_si_la_neuve_change(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):  # noqa: F811
    """L'ancienne A est annulée (son annulation perdue), deux neuves l'ont visée : B (appel 1, en caisse) et C (appel 2, déjà annulée). La marque est posée sur l'appel de B ;
    pendant l'envoi de l'alerte, la caisse annule B : la confirmation doit trouver la même marque (sinon elle est reprise et l'alerte redite)."""
    cas, etab = await _branche_d_envoi(db_session, seconde_base)
    c = await schema.connecter(cas.base_a)
    try:
        a = await _commande(c, etab, statut="annulee", il_y_a_min=30)
        await c.execute("UPDATE mark.resto_commande SET annulation_a_dire_le = now() WHERE numero = $1", uuid.UUID(a))
        await _commande(c, etab, statut="acceptee", appel="appel-1", remplace=a, il_y_a_min=20)
        await _commande(c, etab, statut="annulee", appel="appel-2", remplace=a, il_y_a_min=10)
        assert await liaison_db.marquer_l_alerte_d_annulation(c, etab, a) is True
        assert await c.fetchval("SELECT appel_id FROM mark.resto_alerte WHERE numero = $1", uuid.UUID(a)) == "appel-1"
        await c.execute("UPDATE mark.resto_commande SET statut = 'annulee' WHERE appel_id = 'appel-1'")
        await liaison_db.confirmer_l_alerte_d_annulation(c, etab, a)
        assert await c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE numero = $1 AND reprendre_le IS NOT NULL", uuid.UUID(a)) == 0
        assert await c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE numero = $1", uuid.UUID(a)) == 1
    finally:
        await c.close()


async def test_f54_le_retrait_trouve_sa_marque_meme_si_la_neuve_change(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):  # noqa: F811
    """Même décor ; rien n'est parti : le retrait de la marque la trouve (sinon elle reste en attente et le passage suivant n'alerte qu'après le délai de reprise)."""
    cas, etab = await _branche_d_envoi(db_session, seconde_base)
    c = await schema.connecter(cas.base_a)
    try:
        a = await _commande(c, etab, statut="annulee", il_y_a_min=30)
        await c.execute("UPDATE mark.resto_commande SET annulation_a_dire_le = now() WHERE numero = $1", uuid.UUID(a))
        await _commande(c, etab, statut="acceptee", appel="appel-1", remplace=a, il_y_a_min=20)
        await _commande(c, etab, statut="annulee", appel="appel-2", remplace=a, il_y_a_min=10)
        assert await liaison_db.marquer_l_alerte_d_annulation(c, etab, a) is True
        await c.execute("UPDATE mark.resto_commande SET statut = 'annulee' WHERE appel_id = 'appel-1'")
        await liaison_db.defaire_l_alerte_d_annulation(c, etab, a)
        assert await c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE numero = $1", uuid.UUID(a)) == 0
        assert await liaison_db.marquer_l_alerte_d_annulation(c, etab, a) is True  # le passage suivant alerte tout de suite
    finally:
        await c.close()


async def test_f55_l_appel_de_l_ancienne_suit_toute_la_chaine(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):  # noqa: F811
    """A remplacée par B (appel 1, morte), B remplacée par C (appel 2, en caisse) : l'ancienne A n'est plus retirable, son alerte « retirez l'ancien ticket » est rattachée
    à l'appel qui a écrit la neuve qui tient, C (règle du 03/12 22 h 13 : la neuve la plus récente, une neuve valable d'abord)."""
    cas, etab = await _branche_d_envoi(db_session, seconde_base)
    c = await schema.connecter(cas.base_a)
    try:
        a = await _commande(c, etab, statut="terminee", il_y_a_min=30)
        b = await _commande(c, etab, statut="annulee", appel="appel-1", remplace=a, il_y_a_min=20)
        await _commande(c, etab, statut="acceptee", appel="appel-2", remplace=b, il_y_a_min=10)
        assert await liaison_db.marquer_l_alerte_d_une_commande_partie(c, etab, a, EC.RAISON_RETIRER_L_ANCIEN_TICKET) is True
        assert await c.fetchval("SELECT appel_id FROM mark.resto_alerte WHERE numero = $1", uuid.UUID(a)) == "appel-2"
        await liaison_db.confirmer_l_alerte_de_la_commande(c, etab, a, EC.RAISON_RETIRER_L_ANCIEN_TICKET)
        assert await c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE numero = $1 AND reprendre_le IS NULL", uuid.UUID(a)) == 1
    finally:
        await c.close()


# ---------------------------------------------------------------- DEJA_FAIT en course (faible de l'audit CMD-14 du 04/12 02 h 03)


async def test_deja_fait_en_course_la_neuve_non_prise_est_dite(db_session, seconde_base, sans_preparation_des_organisations, application_configuree, sms_vus, monkeypatch):  # noqa: F811
    """Client « Plutôt une regina. » / la caisse annule la neuve ; un autre geste (le message de la caisse) passe la neuve « annulée » juste avant l'envoi qui le lit : l'ancienne
    reste en cuisine et le restaurant reçoit « la nouvelle version n'est pas prise », une fois (jamais personne alerté)."""
    cas, etab = await _branche_d_envoi(db_session, seconde_base)
    ancienne, neuve = await _ancienne_et_neuve(cas.base_a, etab)
    vrai = restauration.changer_statut
    course = [True]

    async def changer(connexion, etablissement_id, numero, de, vers, source, **plus):
        if course and str(numero) == neuve and vers == "annulee":
            course.clear()
            await vrai(connexion, etablissement_id, numero, de, vers, "caisse", **plus)  # l'autre geste gagne : le pas suivant rend DEJA_FAIT
        return await vrai(connexion, etablissement_id, numero, de, vers, source, **plus)

    monkeypatch.setattr(restauration, "changer_statut", changer)
    caisse, secours = CaisseQuiAnnule(), Secours()
    await EC.envoyer_la_commande(cas.a, cas.base_a, etab, neuve, transport=caisse.transport, secours=secours)
    assert not course, "décor : la course a eu lieu"
    assert await _statut(cas.base_a, ancienne) == "acceptee"
    assert [r for r, _ in await _alertes(cas.base_a, neuve)] == ["neuve_non_prise"]
    assert len(secours.messages) == 1 and "l'ancienne reste" in secours.messages[0][2], secours.messages
