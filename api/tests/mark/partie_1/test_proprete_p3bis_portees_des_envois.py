"""[.mark] Lot propreté P3 ter : Q-N1 appliqué aux huit envois que aucune table ne classait (validé par Evan, 99-a-valider.md, ligne Q-N1).

Partage : les pannes de NOTRE infrastructure (après-appel en échec, purge de nuit, purge de conservation, appels perdus, appel à rappeler) vont au restaurant (texte complet) ET à .mark
(texte court, sans donnée du client, note de Pierre du 04/12 § 2a « toute la famille ») ; l'alerte qualité de l'agent va à .mark seul ; le courriel des alertes d'appel et le récapitulatif
(son échec compris) vont au restaurant seul.

Exemple : un appel perdu pendant une panne, de « +33 6 12 34 56 78 » : le restaurant lit ce numéro et l'heure (il rappelle) ; .mark lit « Panne : appels perdus pendant une panne. Organisation : 5.
Détail au portail. », jamais le numéro.

| Test | Envoi | Portées attendues |
|---|---|---|
| ``test_apres_appel_en_echec`` | ``chaine._signaler`` | organisation puis mark |
| ``test_purge_de_nuit`` | ``taches.nuit_d_une_base`` | organisation puis mark |
| ``test_echec_du_recapitulatif`` | ``taches.recapitulatif`` | organisation seule |
| ``test_purge_de_conservation`` | ``purge.conservation_de_nuit`` | organisation puis mark |
| ``test_appel_a_rappeler`` | ``gardien._alerter`` | organisation puis mark |
| ``test_appels_perdus`` | ``rattrapage.rattraper`` | organisation puis mark |
| ``test_alerte_qualite_de_l_agent`` | ``alertes_agent.service.dire_par_mail`` | mark seul |
| ``test_courriel_des_alertes_d_appel`` | ``tri.alertes.envoyer_le_mail_de_l_appel`` | organisation seule |
"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

from api.services.apres_appel import notification

ORGANISATION = 5
NUMERO = "+33 6 12 34 56 78"
CHIFFRES = "612345678"
DONNEES_DU_CLIENT = ("612345678", "6 12 34", "Léa", "SECRET")


class _Envois:
    """Ce que ``notifier`` recevrait : (organisation, sujet, texte, portée), dans l'ordre."""

    def __init__(self):
        self.lus: list[tuple[int | None, str, str, str | None]] = []

    async def __call__(self, organization_id, sujet, texte, *, portee=None):
        self.lus.append((organization_id, sujet, texte, portee))
        return ["destinataire@example.test"]

    def portees(self) -> list[str | None]:
        return [e[3] for e in self.lus]

    def a_mark(self) -> list[tuple[int | None, str, str, str | None]]:
        return [e for e in self.lus if e[3] in ("mark", "tous")]


@pytest.fixture
def envois(monkeypatch):
    faux = _Envois()
    monkeypatch.setattr(notification, "notifier", faux)
    return faux


def _mark_ne_lit_aucune_donnee_du_client(envois: _Envois) -> None:
    assert envois.a_mark(), envois.lus  # une panne de notre infrastructure est toujours dite à .mark
    for _org, sujet, texte, _portee in envois.a_mark():
        lu = f"{sujet}\n{texte}"
        trouves = [d for d in DONNEES_DU_CLIENT if d.lower() in lu.lower()]
        assert not trouves, (trouves, lu)
        assert texte.startswith("Panne :") and "Détail au portail" in texte, texte


def _le_restaurant_lit_le_texte_complet(envois: _Envois, attendu: str) -> None:
    restaurant = [e for e in envois.lus if e[3] == "organisation"]
    assert len(restaurant) == 1 and attendu in restaurant[0][2], envois.lus


async def test_apres_appel_en_echec(monkeypatch):
    from api.services.apres_appel import chaine

    envois = _Envois()
    monkeypatch.setattr(chaine, "notifier", envois)

    async def pas_de_base(_organisation):
        raise RuntimeError("pas de base dans ce test")

    async def noter(*_a, **_k):
        return None

    monkeypatch.setattr(chaine, "_base", pas_de_base)
    monkeypatch.setattr(chaine.db_client, "fusionner_apres_appel", noter)
    run = SimpleNamespace(id=41, workflow_id=3, workflow=SimpleNamespace(name="Agent"))
    await chaine._signaler(ORGANISATION, run, "ecriture", f"Léa {NUMERO} refusée, SECRET", 3)
    assert envois.portees() == ["organisation", "mark"], envois.lus
    _le_restaurant_lit_le_texte_complet(envois, "SECRET")
    _mark_ne_lit_aucune_donnee_du_client(envois)


async def test_purge_de_nuit(monkeypatch):
    from api.services.apres_appel import taches

    envois = _Envois()
    monkeypatch.setattr(taches, "notifier", envois)

    async def connecter_qui_leve(_nom):
        raise RuntimeError(f"Léa {NUMERO} SECRET")

    monkeypatch.setattr(taches, "connecter", connecter_qui_leve)
    sortie = await taches.nuit_d_une_base(ORGANISATION, "base_5")
    assert sortie["statut"] == "echec"
    assert envois.portees() == ["organisation", "mark"], envois.lus
    _le_restaurant_lit_le_texte_complet(envois, "SECRET")
    _mark_ne_lit_aucune_donnee_du_client(envois)


async def test_echec_du_recapitulatif(monkeypatch):
    """Q-N1 : le récapitulatif est au restaurant seul ; son échec aussi (rien de notre infrastructure n'est dit à .mark ici, l'envoi ne part pas)."""
    from api.services.apres_appel import taches

    envois = _Envois()
    monkeypatch.setattr(taches, "notifier", envois)

    async def configurations(_cle):
        return [{"organization_id": ORGANISATION, "value": {"recapitulatif": {"actif": True, "heures": [10]}}}]

    async def rattachees():
        return [(ORGANISATION, "base_5")]

    async def fuseau(_organisation):
        return ZoneInfo("UTC")

    async def recap_qui_leve(*_a, **_k):
        raise RuntimeError(f"SMTP refuse {NUMERO}")

    monkeypatch.setattr(taches.db_client, "get_all_configurations_by_key", configurations)
    monkeypatch.setattr(taches, "organisations_rattachees", rattachees)
    monkeypatch.setattr(taches, "_fuseau", fuseau)
    monkeypatch.setattr(taches, "recapitulatif_d_une_organisation", recap_qui_leve)

    async def sans_redis():
        raise RuntimeError("pas de Redis dans ce test : la marque de l'heure n'est jamais lue")

    monkeypatch.setattr("api.services.etablissements.copie._redis", sans_redis)
    sortie = await taches.recapitulatif(maintenant=datetime(2026, 12, 6, 10, 0, tzinfo=UTC))
    assert sortie[ORGANISATION]["statut"] == "echec"
    assert envois.portees() == ["organisation"], envois.lus


async def test_purge_de_conservation(monkeypatch, envois):
    from api.services.conservation_appels import purge

    async def organisations():
        return [ORGANISATION]

    async def purge_qui_leve(_organisation, **_k):
        raise RuntimeError(f"Léa {NUMERO} SECRET")

    monkeypatch.setattr(purge.db_client, "lister_ids_organisations", organisations)
    monkeypatch.setattr(purge, "purger_une_organisation", purge_qui_leve)
    await purge.conservation_de_nuit()
    assert envois.portees() == ["organisation", "mark"], envois.lus
    _le_restaurant_lit_le_texte_complet(envois, "SECRET")
    _mark_ne_lit_aucune_donnee_du_client(envois)


async def test_appel_a_rappeler(envois):
    from api.services.panne.gardien import ContextePanne, GardienPanne

    contexte = ContextePanne(run_id=41, organization_id=ORGANISATION, workflow_id=3, reglages=None, entrant=True)
    gardien = GardienPanne(contexte, None)
    await gardien._alerter({"decision": "rappel", "brique": "voix", "raison": "délai dépassé", "a_rappeler": NUMERO, "echec": "SECRET"})
    assert envois.portees() == ["organisation", "mark"], envois.lus
    _le_restaurant_lit_le_texte_complet(envois, NUMERO)
    _mark_ne_lit_aucune_donnee_du_client(envois)


async def test_appels_perdus(monkeypatch, envois):
    from api.services.base_client import rattachement
    from api.services.panne import rattrapage, routes

    async def reglages(_organisation):
        from api.schemas.panne import ReglagesPanne

        return ReglagesPanne()

    async def comptes(_organisation):
        return [("sid", "jeton", ["+33100000000"])]

    async def appels(*_a, **_k):
        return [{"sid": "CA1", "from": NUMERO, "to": "+33100000000", "start_time": datetime(2026, 12, 6, 9, 0, tzinfo=UTC), "status": "no-answer", "direction": "inbound"}]

    async def perdu(*_a, **_k):
        return True

    async def premiere(*_a, **_k):
        return True

    async def sans_base(_organisation):
        return None

    monkeypatch.setattr(routes, "lire_reglages", reglages)
    monkeypatch.setattr(rattrapage, "_comptes", comptes)
    monkeypatch.setattr(rattrapage.client_twilio, "appels_entrants", appels)
    monkeypatch.setattr(rattrapage, "_perdu", perdu)
    monkeypatch.setattr(rattrapage, "_premiere_alerte", premiere)
    monkeypatch.setattr(rattachement, "nom_de_la_base", sans_base)
    await rattrapage.rattraper(ORGANISATION, datetime(2026, 12, 6, 10, 0, tzinfo=UTC))
    assert envois.portees() == ["organisation", "mark"], envois.lus
    _le_restaurant_lit_le_texte_complet(envois, NUMERO)
    _mark_ne_lit_aucune_donnee_du_client(envois)


async def test_alerte_qualite_de_l_agent(envois):
    from api.services.alertes_agent import service, types

    alerte = {"type": types.TYPES_DES_APPELS[0], "workflow_nom": "Agent", "version": 4, "resume": "Les appels ratés montent."}
    assert await service.dire_par_mail(ORGANISATION, 3, alerte) is True
    assert envois.portees() == ["mark"], envois.lus  # Q-N1 : l'alerte qualité de l'agent est l'affaire de .mark seul


async def test_courriel_des_alertes_d_appel(envois):
    from api.services.tri import alertes, donnees

    moteur = SimpleNamespace(
        _gathered_context={donnees.CLE_ALERTES: [{"type": "outil_en_echec", "outil": "agenda", "detail": f"Léa {NUMERO}"}]},
        reglages_appel={alertes.CLE_ALERTES_PAR_MAIL: True},
    )
    assert await alertes.envoyer_le_mail_de_l_appel(moteur, 41, ORGANISATION) == "envoye"
    assert envois.portees() == ["organisation"], envois.lus  # Q-N1 : le courriel des alertes d'appel porte le détail de l'appel, au restaurant seul
    assert NUMERO in envois.lus[0][2]
