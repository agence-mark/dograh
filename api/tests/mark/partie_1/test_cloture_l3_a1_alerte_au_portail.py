"""[.mark] Clôture du moteur, lot 3, écart 6 : A-1 (INV-23, INV-10) : toute alerte arrive d'abord au portail, rattachée à l'appel.

Tables : ``03-envoi-et-alertes.md`` § 0, § A (« Portail : toute alerte, toujours, rattachée à l'appel qui l'a causée ; sans appel : la commande, sinon le téléphone du
client »), § B (chaque raison ; « parti » veut dire au moins écrite au portail), § F (A-1 : la table ``resto_alerte`` lue par le portail, RLS, colonne « vu »).
Décision du coordinateur (03/12, R-G de la fiche 6) : une alerte écrite au portail compte comme « partie », même si courriel et SMS tombent ; le courriel raté est un état
visible au portail ; un restaurant sans adresse de notification ne voit plus son alerte rejouée sans fin.

Exemple : Client « Oui, c'est bon. » / la caisse ne répond pas / le restaurant n'a ni adresse ni SMS : l'alerte « la caisse ne répond pas » est au portail, sur la ligne
de l'appel, une fois.
"""

from __future__ import annotations

import uuid
from types import SimpleNamespace

import asyncpg

from api.db.bases_clients import connexion as schema
from api.services.restauration.caisse import annulation_caisse as AN
from api.services.restauration.caisse import demande_non_reglee as DNR
from api.services.restauration.caisse import envoi_a_la_fin as FIN
from api.services.restauration.caisse import envoi_caisse as EC
from api.services.restauration.caisse import rattrapage as rat
from api.services.restauration.caisse import tickets as tk
from api.tests.mark.partie_1 import test_p1f_correctifs_d1_18_porte_de_l_alerte as _M
from api.tests.mark.test_base_client import _serveur, base_essai, base_prete  # noqa: F401
from api.tests.mark.test_restauration_classeur_droits import _portail, classeur  # noqa: F401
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

application_configuree = _M.application_configuree
sans_preparation_des_organisations = _M.sans_preparation_des_organisations
seconde_base = _M.seconde_base

APPEL = "appel-a1-" + uuid.uuid4().hex[:6]


class Courriel:
    """Le courriel du restaurant : ``adresse`` faux = aucune adresse de notification (le ``notifier`` réel rend alors ``[]``)."""

    def __init__(self, adresse: bool = True):
        self.adresse, self.messages = adresse, []

    async def __call__(self, organisation, sujet, texte):
        if not self.adresse:
            return []
        self.messages.append((organisation, sujet, texte))
        return None


async def _commande_de_l_appel(base: str, etab: int, *, statut: str = "nouvelle", appel: str | None = APPEL) -> str:
    numero = await commande_en_base(base, etab, statut=statut)
    c = await schema.connecter(base)
    try:  # décor : la commande est née de l'appel ``appel``
        await c.execute("UPDATE mark.resto_commande SET appel_id = $2 WHERE numero = $1", uuid.UUID(numero), appel)
    finally:
        await c.close()
    return numero


async def _lignes(c, numero: str) -> list[dict]:
    return [dict(r) for r in await c.fetch("SELECT raison, appel_id, site_id FROM mark.resto_alerte WHERE numero = $1", uuid.UUID(numero))]


# Chaque raison de 03 § B qui passe par ``alerter`` (envoi en caisse, fin d'appel, filet, réception de la caisse, demande non réglée) : ``(raison, réglages de l'appel)``
RAISONS_PAR_ALERTER = [
    ("refus de la caisse : autre", {}),
    ("refus de la caisse : après réception (plus de pâte)", {}),  # hubrise_reception
    ("erreur de .mark, pas de la caisse", {}),
    ("la caisse refuse notre accès", {}),
    ("la caisse ne répond pas", {}),
    (rat.RAISON_DU_FILET, {}),
    ("restée nouvelle depuis 12 minutes", {"nouvelle_depuis_min": 12, "delai_min": 10}),
    (FIN.RAISON_PRETE_CHANGEE, {}),
    (FIN.RAISON_PRETE_ANNULEE, {}),
    (FIN.RAISON_ANNULEE_ET_CHANGEE, {}),
    (FIN.RAISON_CHANGEE_PAR_UN_AUTRE, {}),
    (EC.RAISON_ACCORD_RETIRE, {}),
    (EC.RAISON_RETIRER_L_ANCIEN_TICKET, {}),
    (EC.RAISON_ANNULEE_RETIRER_LE_TICKET, {}),
    (EC.RAISON_TICKET_NON_IMPRIME, {}),
    ("allergie_non_transmise", {"detail": "noix"}),
]


async def test_chaque_raison_d_alerte_ecrit_sa_ligne_au_portail_rattachee_a_l_appel(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    """03 § B, chaque raison : une ligne de ``resto_alerte`` (la commande, l'établissement, l'appel qui l'a causée), quel que soit le canal parti."""
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    c = await schema.connecter(cas.base_a)
    try:
        sans_ligne = []
        for raison, reglages in RAISONS_PAR_ALERTER:
            numero = await _commande_de_l_appel(cas.base_a, etab)
            await EC.alerter(c, cas.a, etab, numero, Courriel(), raison, **reglages)
            if [(l["appel_id"], l["site_id"]) for l in await _lignes(c, numero)] != [(APPEL, etab)]:
                sans_ligne.append(raison)
        assert sans_ligne == [], f"raisons sans leur ligne au portail rattachée à l'appel : {sans_ligne}"
    finally:
        await c.close()


async def test_une_demande_d_un_autre_appel_est_rattachee_a_cet_appel(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    """Client (second appel) « Changez ma commande prête » / transfert sans réponse : l'alerte ``prete_changement_demande`` est rattachée à l'appel qui l'a demandée,
    pas à celui qui a créé la commande."""
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    numero = await _commande_de_l_appel(cas.base_a, etab, statut="prete")
    c = await schema.connecter(cas.base_a)
    try:
        await EC.alerter(c, cas.a, etab, numero, Courriel(), "prete_changement_demande", cle_d_appel="appel-second")
        assert [l["appel_id"] for l in await _lignes(c, numero)] == ["appel-second"]
    finally:
        await c.close()


async def test_les_alertes_hors_de_alerter_ecrivent_aussi_leur_ligne(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    """La famille : annulation perdue, commande échouée tenue par la caisse (ajoutée le 03/12), écart de total, total non relu : chacune a sa ligne, rattachée à l'appel."""
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    c = await schema.connecter(cas.base_a)
    try:
        perdue = await _commande_de_l_appel(cas.base_a, etab, statut="annulee")
        await AN.alerter_si_la_caisse_tient_une_annulee(c, cas.a, etab, perdue, Courriel())
        echouee = await _commande_de_l_appel(cas.base_a, etab, statut="echec")
        await AN.alerter_si_la_caisse_tient_une_echouee(c, cas.a, etab, echouee, Courriel())
        ecart = await _commande_de_l_appel(cas.base_a, etab, statut="envoyee")
        await EC._prevenir_d_un_ecart_de_total(c, cas.a, etab, ecart, Courriel(), 1250, 1400)
        non_relu = await _commande_de_l_appel(cas.base_a, etab, statut="envoyee")
        await EC._prevenir_d_un_total_non_relu(c, cas.a, etab, non_relu, Courriel())
        vues = {nom: [l["appel_id"] for l in await _lignes(c, n)] for nom, n in
                (("annulation perdue", perdue), ("échouée tenue", echouee), ("écart de total", ecart), ("total non relu", non_relu))}
        assert vues == {nom: [APPEL] for nom in vues}, vues
    finally:
        await c.close()


async def test_le_ticket_non_imprime_a_sa_ligne_au_portail(db_session, seconde_base, sans_preparation_des_organisations):
    """03 § B « ticket non imprimé » : l'alerte n'est plus seulement une heure sur le ticket (``resto_ticket.alerte_le``) : une ligne de ``resto_alerte``."""
    cas, etab, _ = await _avec_imprimante(db_session, seconde_base)
    numero = await _ticket(cas.base_a, cas.a, etab)
    await _vieillir_le_ticket(cas.base_a, numero, 10)
    await tk.surveiller_les_tickets(None, bases=[(cas.a, cas.base_a)], secours=Courriel())
    c = await schema.connecter(cas.base_a)
    try:
        assert [(l["raison"], l["site_id"]) for l in await _lignes(c, numero)] == [(EC.RAISON_TICKET_NON_IMPRIME, etab)]
    finally:
        await c.close()


async def test_une_alerte_sans_commande_est_visible_au_portail_avec_le_telephone_et_l_appel(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    """Client « J'ai commandé tout à l'heure… » / la commande est introuvable : l'alerte ``introuvable`` n'a pas de commande ; elle est au portail avec le téléphone, sur la
    ligne de l'appel (03 § A : sans commande, le téléphone)."""
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    c = await schema.connecter(cas.base_a)
    try:
        async def prendre() -> bool:
            return True

        demande = {"raison": "introuvable", "etablissement_id": etab, "telephone": "+33612345678"}
        await DNR._alerter_sur_la_base(c, cas.a, "appel-introuvable", demande, "", prendre)
        lignes = [dict(r) for r in await c.fetch("SELECT numero, telephone, appel_id FROM mark.resto_alerte WHERE site_id = $1 AND raison = 'introuvable'", etab)]
        assert lignes == [{"numero": None, "telephone": "+33612345678", "appel_id": "appel-introuvable"}], lignes
    finally:
        await c.close()


async def test_sans_adresse_l_alerte_est_au_portail_sa_marque_tient_et_elle_n_est_pas_rejouee(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    """Décision du 03/12 (R-G de la fiche 6) : le restaurant n'a aucune adresse de notification ni SMS. Avant : rien de parti, la marque défaite, l'alerte rejouée à
    chaque passage sans fin. Après : écrite au portail = partie ; la marque est confirmée ; le courriel raté se lit au portail ; le passage suivant ne la redit pas."""
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    numero = await _commande_de_l_appel(cas.base_a, etab, statut="annulee")
    c = await schema.connecter(cas.base_a)
    try:
        sans = Courriel(adresse=False)
        assert await AN.alerter_si_la_caisse_tient_une_annulee(c, cas.a, etab, numero, sans) == EC.PARTI
        ligne = await c.fetchrow("SELECT appel_id, reprendre_le, courriel FROM mark.resto_alerte WHERE numero = $1 AND raison = 'annulation_perdue'", uuid.UUID(numero))
        assert ligne is not None and (ligne["appel_id"], ligne["reprendre_le"], ligne["courriel"]) == (APPEL, None, "rate"), ligne
        assert await AN.alerter_si_la_caisse_tient_une_annulee(c, cas.a, etab, numero, sans) == EC.DEJA, "pas de rejeu"
        assert await c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE numero = $1", uuid.UUID(numero)) == 1
    finally:
        await c.close()


async def test_le_portail_du_site_a_ne_lit_pas_les_alertes_du_site_b_et_ne_marque_vu_que_les_siennes(classeur):
    """Bonnes pratiques du serveur (RLS) : le portail de A lit les alertes de A, jamais celles de B ; il pose « vu » sur les siennes seulement ; il n'écrit ni n'efface
    aucune alerte."""
    a, b = classeur.a, classeur.b
    c = await _portail(classeur.base, str(a.site))
    try:
        assert {r["site_id"] for r in await c.fetch("SELECT site_id FROM mark.resto_alerte")} == {a.site}
        assert await c.execute("UPDATE mark.resto_alerte SET vu_le = now() WHERE site_id = $1", a.site) == "UPDATE 1"
        assert await c.execute("UPDATE mark.resto_alerte SET vu_le = now() WHERE site_id = $1", b.site) == "UPDATE 0"
        for interdit in ("DELETE FROM mark.resto_alerte", "UPDATE mark.resto_alerte SET raison = 'x'",
                         f"INSERT INTO mark.resto_alerte (site_id, numero, raison) VALUES ({a.site}, '{a.numero}', 'faux')"):
            try:
                await c.execute(interdit)
            except asyncpg.InsufficientPrivilegeError:
                continue
            raise AssertionError(f"le portail a pu : {interdit}")
    finally:
        await c.close()
    assert await classeur.fork.fetchval("SELECT vu_le FROM mark.resto_alerte WHERE site_id = $1", b.site) is None
    lu = SimpleNamespace(vu=await classeur.fork.fetchval("SELECT vu_le FROM mark.resto_alerte WHERE site_id = $1", a.site))
    assert lu.vu is not None


async def test_la_068_monte_descend_et_remonte(base_prete):  # noqa: F811
    """Bonnes pratiques du serveur : migration réversible. Descendue : plus de lecture du portail, plus de « vu » ni d'alerte sans commande, la commande redevient
    obligatoire ; remontée : tout revient ; la descente se rejoue."""
    from api.tests.mark.test_cloture_descentes_migrations_clientes import DESCENTES, _jouer, _versions

    c = await schema.connecter_proprietaire(base_prete)
    try:
        def droits():
            return c.fetchval("SELECT count(*) FROM information_schema.role_table_grants WHERE table_schema = 'mark' AND table_name = 'resto_alerte' AND grantee LIKE '%portail'")

        async def colonnes():
            return {r["column_name"]: r["is_nullable"] for r in await c.fetch(
                "SELECT column_name, is_nullable FROM information_schema.columns WHERE table_schema = 'mark' AND table_name = 'resto_alerte'")}

        assert 68 in await _versions(c)
        site = await c.fetchval("INSERT INTO mark.site (entreprise_id, cle, nom, fuseau) SELECT id, 's68', 's68', 'Europe/Paris' FROM mark.entreprise LIMIT 1 RETURNING id") \
            or await c.fetchval("WITH e AS (INSERT INTO mark.entreprise (raison_sociale) VALUES ('E') RETURNING id) "
                                "INSERT INTO mark.site (entreprise_id, cle, nom, fuseau) SELECT id, 's68', 's68', 'Europe/Paris' FROM e RETURNING id")
        await c.execute("INSERT INTO mark.resto_alerte (site_id, raison, appel_id, telephone) VALUES ($1, 'introuvable', 'appel-68', '+33600000068')", site)
        monte = await colonnes()
        assert monte["numero"] == "YES" and {"vu_le", "telephone", "courriel"} <= set(monte) and await droits() >= 1
        from api.tests.mark.partie_1.aides_briques import descendre_jusqu_a

        await descendre_jusqu_a(c, 69)  # décor (DS-2, 069) : les migrations au-dessus de la 068 descendent d'abord ; la 068 reste celle qu'on descend et remonte
        for _ in range(2):  # rejouable
            await _jouer(c, "068-descente.sql")
        assert 68 not in await _versions(c)
        descendu = await colonnes()
        assert descendu["numero"] == "NO" and not ({"vu_le", "telephone", "courriel"} & set(descendu)) and await droits() == 0
        assert (DESCENTES / "068-descente.sql").exists()
        await schema.appliquer_migrations(c)
        assert await colonnes() == monte and await droits() >= 1
    finally:
        await c.close()


async def test_portail_et_courriel_tombes_la_marque_est_defaite(db_session, seconde_base, sans_preparation_des_organisations, application_configuree, monkeypatch):
    """Règle 2 (remplace l'attendu « rien parti → marque défaite » des tests D1-18 et F4) : si l'écriture au portail tombe AUSSI (la base lève) et que le courriel tombe,
    rien n'est parti : la marque est défaite, la ligne reste ``retenue``, le passage suivant alerte."""
    from api.db.bases_clients import restauration_liaison as lia

    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)

    async def une_adresse(_organisation):
        return ["resto@example.com"]  # le restaurant a une adresse : son courriel tombé est un vrai échec (sans adresse, l'alerte compte « dite » dès que .mark l'a reçue, revue point 1)

    monkeypatch.setattr(EC, "lire_les_adresses_de_lorganisation", une_adresse)
    numero = await commande_en_base(cas.base_a, etab, statut="retenue")
    c = await schema.connecter(cas.base_a)
    try:
        ecrire = lia.ecrire_l_alerte_au_portail

        async def portail_en_panne(*_a, **_k):
            raise asyncpg.PostgresError("panne")

        monkeypatch.setattr(lia, "ecrire_l_alerte_au_portail", portail_en_panne)
        secours = _M.SecoursEnPanne(1)
        await FIN.ne_pas_envoyer_une_retenue_sans_accord(c, cas.a, etab, numero, secours)
        assert await c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE numero = $1", uuid.UUID(numero)) == 0
        assert await c.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1", uuid.UUID(numero)) == "retenue"
        monkeypatch.setattr(lia, "ecrire_l_alerte_au_portail", ecrire)
        await FIN.ne_pas_envoyer_une_retenue_sans_accord(c, cas.a, etab, numero, secours)
        # P3 (note du 04/12 § 2a, décision d'Evan du 05/12) : le portail en échec dit la panne à .mark par un envoi court à part (celui du premier passage) ; le courriel du restaurant, lui,
        # est tombé : le passage suivant l'envoie. Avant : un seul envoi « tous », tombé avec le courriel du restaurant.
        assert len(secours.messages) == 2, "le passage suivant alerte"
        assert await c.fetchval("SELECT courriel FROM mark.resto_alerte WHERE numero = $1 AND raison = 'accord_retire'", uuid.UUID(numero)) == "parti"
    finally:
        await c.close()
