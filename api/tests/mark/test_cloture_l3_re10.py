"""[.mark] Clôture lot 3, RE-10 / INV-54 (``98-invariants.md``) : un appel = une ligne au portail, après-appel éteint ou non.

Témoins : après-appel éteint, base rattachée -> la ligne seule (jamais synthèse ni courriel) ; essai de l'écran Dograh -> aucune ligne ;
agent sans base -> rien ; après-appel allumé -> inchangé.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from api.schemas.apres_appel import ApresAppelAgent
from api.services.apres_appel import chaine


def _run(mode="twilio"):
    return SimpleNamespace(gathered_context={}, initial_context={}, mode=mode, annotations={})


@pytest.fixture
def avec_base(monkeypatch):
    async def une_base(organization_id):
        return "base_du_client"

    monkeypatch.setattr(chaine, "nom_de_la_base", une_base)


@pytest.fixture
def sans_base(monkeypatch):
    async def aucune(organization_id):
        return None

    monkeypatch.setattr(chaine, "nom_de_la_base", aucune)


@pytest.mark.asyncio
async def test_apres_appel_eteint_la_ligne_seule_ni_synthese_ni_courriel(avec_base):
    agent = ApresAppelAgent(actif=False, synthese=True, mail=True)
    assert await chaine._etapes_a_jouer(_run(), 1, agent) == ["ecriture"]


@pytest.mark.asyncio
async def test_un_essai_de_l_ecran_n_ecrit_aucune_ligne(avec_base):
    agent = ApresAppelAgent(actif=False)
    assert await chaine._etapes_a_jouer(_run(mode="webrtc"), 1, agent) == []


@pytest.mark.asyncio
async def test_un_agent_sans_base_n_ecrit_rien(sans_base):
    assert await chaine._etapes_a_jouer(_run(), 1, ApresAppelAgent(actif=False)) == []


@pytest.mark.asyncio
async def test_apres_appel_allume_inchange(avec_base):
    agent = ApresAppelAgent(actif=True, synthese=True, mail=False)
    assert await chaine._etapes_a_jouer(_run(), 1, agent) == ["ecriture", "synthese"]


# --------------------------------------------------------------------------- #
# Q-N3 (Pierre, 03/12, ``decisions-du-coordinateur.md``, « réponses de Pierre (matin) ») : après-appel ÉTEINT = ligne
# MINIMALE au portail : heure, durée, issue, commande liée (par ``dograh_run_id`` = ``resto_commande.appel_id``). Ni
# transcription, ni fiche, ni numéro de l'appelant (la commande porte son propre téléphone). Allumé : inchangé.
# --------------------------------------------------------------------------- #

from api.schemas.apres_appel import ReglagesApresAppel  # noqa: E402
from api.services.apres_appel.modules import ContexteModule  # noqa: E402

CLES_DE_LA_LIGNE_MINIMALE = {
    "dograh_run_id", "dograh_workflow_id", "agent_nom", "dograh_definition_id", "numero_version",
    "etablissement", "numero_appele", "canal", "sens", "debut", "duree_s", "issue",
}


def _envoi_complet() -> dict:
    return {
        "dograh_run_id": 7, "dograh_workflow_id": 3, "agent_nom": "Pizza", "dograh_definition_id": 5, "numero_version": 2,
        "etablissement": "centre", "numero_appele": "+33100000000", "canal": "telephone", "sens": "entrant",
        "debut": "2026-12-03T12:00:00+00:00", "duree_s": 94, "issue": "commande_prise",
        "numero_appelant": "+33612345678",
        "contact": {"nom": "Léa", "prenom": None, "mail": "lea@example.org"},
        "demande": {"type": "commande", "resume": "Une regina au nom de Léa"},
        "champs": [{"nom": "telephone", "valeur": "06 12 34 56 78"}],
        "tours": [{"numero": 1, "locuteur": "agent"}], "verbatim": [{"role": "user", "texte": "Une regina"}],
        "mesures": {"fiche_de_fin": {"faits_cles": [{"nom": "x", "valeur": "y"}]}},
        "motif": "commande", "motifs": ["commande"], "jetons_entree": 10, "cout_estime": 0.1,
        "agents": [{"dograh_workflow_id": 3}], "avis": {"note": 5}, "page": "/menu", "mode_site": "ecrit",
        "qualite_fiche": {"verdict": "ok"}, "verifications": [{"x": 1}],
        "equipe": {"assignee": "marie", "gestes": [{"x": 1}]}, "hub": {"rendez_vous": [{"x": 1}]},
    }


class _Connexion:
    def __init__(self):
        self.requetes: list = []

    async def execute(self, *args):
        self.requetes.append(args)

    async def close(self):
        pass


def _contexte(actif: bool) -> ContexteModule:
    return ContexteModule(
        organization_id=1, run=_run(), reglages=ReglagesApresAppel(),
        agent=ApresAppelAgent(actif=actif), envoi=_envoi_complet(),
    )


@pytest.fixture
def base_espionne(monkeypatch):
    vu = {"envoi": None, "connexion": _Connexion(), "appeles": []}

    async def _base(organization_id):
        return vu["connexion"]

    async def recevoir(connexion, envoi):
        vu["envoi"] = envoi
        return {"appel_id": 11, "demande_id": 12, "contact_id": 13, "doublon": False}

    async def traces(*a, **k):
        vu["appeles"].append("traces")

    async def mentions(*a, **k):
        vu["appeles"].append("mentions")

    monkeypatch.setattr(chaine, "_base", _base)
    monkeypatch.setattr(chaine.sql, "recevoir_appel", recevoir)
    monkeypatch.setattr(chaine, "_traces_de_l_appel", traces)
    monkeypatch.setattr(chaine, "_mentions_des_noms", mentions)
    return vu


@pytest.mark.asyncio
async def test_apres_appel_eteint_la_ligne_ecrite_est_minimale(base_espionne):
    """Client : « Une regina, au nom de Léa, 06 12 34 56 78. » (après-appel éteint) -> le portail : heure, durée, issue,
    commande ; ni numéro de l'appelant, ni fiche, ni transcription."""
    await chaine._ecriture(_contexte(actif=False), {})
    ecrit = base_espionne["envoi"]
    assert set(ecrit) == CLES_DE_LA_LIGNE_MINIMALE
    assert (ecrit["debut"], ecrit["duree_s"], ecrit["issue"], ecrit["dograh_run_id"]) == (
        "2026-12-03T12:00:00+00:00", 94, "commande_prise", 7,
    )
    # ni les traces de transferts, ni les mentions, ni la qualité de la fiche, ni les gestes de l'équipe, ni l'avis.
    assert base_espionne["appeles"] == [] and base_espionne["connexion"].requetes == []


@pytest.mark.asyncio
async def test_apres_appel_eteint_les_incidents_techniques_restent(base_espionne, monkeypatch):
    """Décision du 03/12 : restent les incidents techniques (les rendez-vous ont leur test sur une vraie base, plus bas)."""
    from api.db.bases_clients import traces

    vu = []

    async def incidents(connexion, appel_id, liste):
        vu.append((appel_id, liste))

    monkeypatch.setattr(traces, "ecrire_incidents", incidents)
    contexte = _contexte(actif=False)
    contexte.envoi.pop("hub")  # sans rendez-vous
    contexte.envoi["incidents"] = [{"cause": "caisse_muette"}]
    await chaine._ecriture(contexte, {})
    assert vu == [(11, [{"cause": "caisse_muette"}])]


@pytest.mark.asyncio
async def test_apres_appel_eteint_un_appel_perdu_par_une_panne_garde_sa_demande_a_rappeler(base_espionne):
    """Témoin (L7 / PN1) : le numéro est indispensable à la demande « à rappeler » d'une panne ; elle reste écrite."""
    contexte = _contexte(actif=False)
    contexte.envoi["demande"] = {
        "type": "autre", "priorite": 1, "resume": "à rappeler", "nee_d_une_panne": True,
        "sujet": "urgence", "degre_urgence": "haute", "assignee": "marie",
    }
    await chaine._ecriture(contexte, {})
    ecrit = base_espionne["envoi"]
    assert ecrit["numero_appelant"] == "+33612345678"
    # second audit : le numéro, « à rappeler » (priorité 1) et l'heure ; ni résumé, ni sujet, ni urgence, ni assigné.
    assert ecrit["demande"] == {"type": "autre", "priorite": 1, "nee_d_une_panne": True}
    assert "champs" not in ecrit and "verbatim" not in ecrit and "contact" not in ecrit


@pytest.mark.asyncio
async def test_apres_appel_allume_la_ligne_est_complete(base_espionne):
    """Témoin : après-appel allumé, l'envoi entier part comme avant (fiche, transcription, numéro)."""
    contexte = _contexte(actif=True)
    for cle in ("equipe", "hub", "verifications", "avis"):  # leurs écritures ont leurs propres tests
        contexte.envoi.pop(cle)
    await chaine._ecriture(contexte, {})
    ecrit = base_espionne["envoi"]
    for cle in ("numero_appelant", "contact", "champs", "verbatim", "tours", "demande", "mesures"):
        assert cle in ecrit
    assert "traces" in base_espionne["appeles"]


@pytest.mark.asyncio
async def test_un_essai_de_l_ecran_apres_appel_eteint_meme_option_essais_n_ecrit_rien(avec_base):
    """RE-10, suite de l'audit : l'option « essais » ne vaut que si l'après-appel est allumé."""
    agent = ApresAppelAgent(actif=False, essais=True)
    assert await chaine._etapes_a_jouer(_run(mode="webrtc"), 1, agent) == []


@pytest.mark.asyncio
async def test_un_essai_de_l_ecran_apres_appel_allume_et_essais_ecrit_toujours(avec_base):
    """Témoin : allumé + « essais » : l'essai de l'écran s'écrit, comme avant."""
    agent = ApresAppelAgent(actif=True, essais=True, synthese=False, mail=False)
    assert "ecriture" in await chaine._etapes_a_jouer(_run(mode="webrtc"), 1, agent)


# --------------------------------------------------------------------------- #
# Second audit RE-10 (03/12 08 h 18) : après-appel éteint, un rendez-vous posé s'écrit au portail, SANS adresse ni donnée
# personnelle ; sur une VRAIE base (le faux ``recevoir_appel`` de l'ancien test cachait l'absence de demande).
# --------------------------------------------------------------------------- #


async def test_apres_appel_eteint_le_rendez_vous_pose_est_ecrit_sans_adresse(
    base_v4, smtp, modele, db_session, async_session
):
    """Client : « Un rendez-vous mardi à 10 h. » (après-appel éteint) -> la ligne du rendez-vous existe, sans adresse."""
    from unittest.mock import patch

    from api.db.bases_clients import connexion as schema
    from api.db.bases_clients.equipe import ecrire_equipe
    from api.schemas.base_client import Equipe, Personne
    from api.tasks.workflow_completion import process_workflow_completion
    from api.tests.mark import test_apres_appel as t

    org = await t._organisation(async_session, db_session, actif=False)
    await t._regler(db_session, org, base_v4, smtp)
    await t._equipe(base_v4)
    connexion = await schema.connecter(base_v4)
    try:
        await ecrire_equipe(connexion, Equipe(personnes=[
            Personne(cle="camille", prenom="Camille", mail="camille@example.org",
                     agendas={"google_agenda": "camille@example.org"})]), "test")
    finally:
        await connexion.close()
    run = await t._run(db_session, org)
    poses = [{
        "systeme": "google_agenda", "agenda": "inconnu@example.org", "personne": "camille", "id_externe": "evt-1",
        "debut": "2030-01-08T10:00:00+01:00", "fin": "2030-01-08T11:00:00+01:00", "motif": "visite chez Mme Durand",
        "adresse": {"voie": "rue de l'Exemple", "numero": "1", "code_postal": "60000", "commune": "Ville"},
    }]
    await db_session.update_workflow_run(run.id, gathered_context={**run.gathered_context, "hub_rendez_vous": poses})
    file: list[dict] = []
    with patch("api.tasks.arq.enqueue_job", await t._executer_tout_de_suite(file)):
        await process_workflow_completion(None, run.id)

    # Troisième audit : la fin d'appel rejouée (l'écriture refaite) n'écrit rien de plus.
    await db_session.fusionner_apres_appel(run.id, etape="ecriture", valeur={"statut": "echec"})
    from api.services.apres_appel import chaine as _chaine

    await _chaine.executer(run.id, ["ecriture"])

    connexion = await schema.connecter(base_v4)
    try:
        assert await connexion.fetchval("SELECT count(*) FROM mark.demande") == 1
        assert await connexion.fetchval("SELECT count(*) FROM mark.rendez_vous") == 1
        # La demande vide naît CLOSE : ni « à rappeler », ni ouverte, ni comptée « transmis » (3e audit).
        vide = await connexion.fetchrow("SELECT statut, close_le FROM mark.demande")
        assert vide["statut"] == "close" and vide["close_le"] is not None
        assert await connexion.fetchval("SELECT demande_id FROM mark.appel") is None
        assert await connexion.fetchval("SELECT count(*) FROM mark.v_a_rappeler") == 0
        # Les prédicats de v_portail_rappels (« ouvertes », 015) et de v_portail_kpi (« transmis », 022), lus tels quels (ces vues
        # ne se lisent que par le compte du portail).
        assert await connexion.fetchval(
            "SELECT count(*) FROM mark.demande WHERE rappelee_le IS NULL AND close_le IS NULL AND rattachee_a_id IS NULL") == 0
        assert await connexion.fetchval(
            "SELECT count(*) FROM mark.appel a WHERE a.demande_id IS NOT NULL "
            "OR EXISTS (SELECT 1 FROM mark.transfert tr WHERE tr.appel_id = a.id)") == 0
        # L'intervenant de l'équipe (la « personne » nommée) est gardé.
        assert await connexion.fetchval(
            "SELECT p.cle FROM mark.rendez_vous r JOIN mark.personne p ON p.id = r.intervenant_id") == "camille"
        rdv = await connexion.fetchrow("SELECT r.*, d.resume, d.contact_id FROM mark.rendez_vous r JOIN mark.demande d ON d.id = r.demande_id")
        assert rdv is not None and rdv["adresse_id"] is None
        assert rdv["debut"].isoformat() == "2030-01-08T09:00:00+00:00"
        assert (rdv["resume"], rdv["contact_id"]) == (None, None)
        assert await connexion.fetchval("SELECT count(*) FROM mark.adresse") == 0
        assert await connexion.fetchval("SELECT count(*) FROM mark.mention WHERE extrait IS NOT NULL") == 0
    finally:
        await connexion.close()


# --------------------------------------------------------------------------- #
# Faible F59 (lot 4 des faibles du lot 3) : le test ci-dessus recopie les filtres des vues du portail au lieu de les lire
# avec le rôle du portail, et retrouve l'intervenant par la « personne » nommée, jamais par son agenda. Celui-ci lit
# ``v_portail_rappels`` et ``v_portail_kpi`` avec le compte du portail (RLS comprise) et retrouve l'intervenant par
# l'agenda où le rendez-vous est posé (H7, ``hub._intervenant``). Le test ci-dessus reste tel quel.
# --------------------------------------------------------------------------- #

import uuid  # noqa: E402

MOT_DE_PASSE_PORTAIL_F59 = "essai-re10-" + uuid.uuid4().hex[:8]


async def _lu_par_le_portail(base: str, requete: str):
    """Le portail se connecte pour de bon (son compte de connexion, son rôle, tous ses établissements) et lit ``requete``."""
    import os
    from urllib.parse import urlsplit

    import asyncpg

    from api.db.bases_clients import connexion as schema

    proprietaire = await schema.connecter_proprietaire(base)
    try:
        assert await proprietaire.fetchval("SELECT mark.donner_connexion_portail($1)", MOT_DE_PASSE_PORTAIL_F59) == f"{base}_portail_c"
    finally:
        await proprietaire.close()
    hote = urlsplit(os.environ["DATABASE_URL"].replace("postgresql+asyncpg://", "postgresql://", 1)).netloc.rsplit("@", 1)[-1]
    c = await asyncpg.connect(f"postgresql://{base}_portail_c:{MOT_DE_PASSE_PORTAIL_F59}@{hote}/{base}", timeout=5)
    try:
        await c.execute(f'SET ROLE "{base}_portail"')
        await c.execute("SELECT set_config('mark.sites_portail', '*', false)")
        return await c.fetchval(requete)
    finally:
        await c.close()


async def test_f59_rendez_vous_par_l_agenda_et_vues_lues_par_le_portail(
    base_v4, smtp, modele, db_session, async_session
):
    """Client : « Un rendez-vous mardi à 10 h. » (après-appel éteint), posé dans l'agenda de Camille sans la nommer ->
    l'intervenant est Camille (par son agenda) ; le portail, avec son propre compte, ne voit rien « à rappeler » ni « transmis »."""
    from unittest.mock import patch

    from api.db.bases_clients import connexion as schema
    from api.db.bases_clients.equipe import ecrire_equipe
    from api.schemas.base_client import Equipe, Personne
    from api.tasks.workflow_completion import process_workflow_completion
    from api.tests.mark import test_apres_appel as t

    org = await t._organisation(async_session, db_session, actif=False)
    await t._regler(db_session, org, base_v4, smtp)
    await t._equipe(base_v4)
    connexion = await schema.connecter(base_v4)
    try:
        await ecrire_equipe(connexion, Equipe(personnes=[
            Personne(cle="camille", prenom="Camille", mail="camille@example.org",
                     agendas={"google_agenda": "camille@example.org"})]), "test")
    finally:
        await connexion.close()
    run = await t._run(db_session, org)
    poses = [{  # aucune « personne » nommée : seul l'agenda dit qui reçoit
        "systeme": "google_agenda", "agenda": "camille@example.org", "id_externe": "evt-f59",
        "debut": "2030-01-08T10:00:00+01:00", "fin": "2030-01-08T11:00:00+01:00", "motif": "visite",
    }]
    await db_session.update_workflow_run(run.id, gathered_context={**run.gathered_context, "hub_rendez_vous": poses})
    file: list[dict] = []
    with patch("api.tasks.arq.enqueue_job", await t._executer_tout_de_suite(file)):
        await process_workflow_completion(None, run.id)

    connexion = await schema.connecter(base_v4)
    try:
        assert await connexion.fetchval("SELECT count(*) FROM mark.rendez_vous") == 1
        assert await connexion.fetchval(
            "SELECT p.cle FROM mark.rendez_vous r JOIN mark.personne p ON p.id = r.intervenant_id") == "camille"
    finally:
        await connexion.close()
    assert await _lu_par_le_portail(base_v4, "SELECT coalesce(sum(demandes), 0)::int FROM mark.v_portail_rappels") >= 1, (
        "témoin : la demande du rendez-vous est vue par le portail (sinon les zéros plus bas ne prouvent rien)")
    assert await _lu_par_le_portail(base_v4, "SELECT coalesce(sum(ouvertes), 0)::int FROM mark.v_portail_rappels") == 0
    assert await _lu_par_le_portail(base_v4, "SELECT coalesce(sum(appels), 0)::int FROM mark.v_portail_kpi") == 1, (
        "témoin : l'appel est vu par le portail")
    assert await _lu_par_le_portail(base_v4, "SELECT coalesce(sum(transmis), 0)::int FROM mark.v_portail_kpi") == 0


from api.tests.mark.test_apres_appel import base_v4, modele, smtp  # noqa: E402, F401
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: E402, F401
