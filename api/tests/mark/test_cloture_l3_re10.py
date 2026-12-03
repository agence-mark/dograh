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
async def test_apres_appel_eteint_les_rendez_vous_poses_et_les_incidents_restent(base_espionne, monkeypatch):
    """Décision du 03/12 : restent les liens vers ce que l'agent a fait (rendez-vous posés) et les incidents techniques."""
    from api.db.bases_clients import hub, traces

    vu = []

    async def rdv(connexion, appel_id, demande_id, contact_id, rendez_vous):
        vu.append(("rdv", appel_id, contact_id, rendez_vous))

    async def incidents(connexion, appel_id, liste):
        vu.append(("incidents", appel_id, liste))

    monkeypatch.setattr(hub, "ecrire_rendez_vous", rdv)
    monkeypatch.setattr(traces, "ecrire_incidents", incidents)
    contexte = _contexte(actif=False)
    contexte.envoi["incidents"] = [{"cause": "caisse_muette"}]
    await chaine._ecriture(contexte, {})
    assert vu == [("rdv", 11, None, [{"x": 1}]), ("incidents", 11, [{"cause": "caisse_muette"}])]


@pytest.mark.asyncio
async def test_apres_appel_eteint_un_appel_perdu_par_une_panne_garde_sa_demande_a_rappeler(base_espionne):
    """Témoin (L7 / PN1) : le numéro est indispensable à la demande « à rappeler » d'une panne ; elle reste écrite."""
    contexte = _contexte(actif=False)
    contexte.envoi["demande"] = {"type": "autre", "priorite": 1, "resume": "à rappeler", "nee_d_une_panne": True}
    await chaine._ecriture(contexte, {})
    ecrit = base_espionne["envoi"]
    assert ecrit["numero_appelant"] == "+33612345678" and ecrit["demande"]["nee_d_une_panne"] is True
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
