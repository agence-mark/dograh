"""[.mark] Correctifs D1 (02/12), point 23 de l'audit complet de Pierre : un texte par cas pour la cuisine, jamais celui d'un autre cas.

Ex. Restaurant à imprimante seule, le client annule : avant, « commande modifiée, le nouveau ticket la remplace » (il n'y a pas de nouveau ticket) ; après, « annulée, retirez son ticket ».
Ex. Ticket posé mais pas encore sorti (papier) : avant, « n'a pas pu être transmise, saisissez-la à la main » (elle sortira, deux préparations) ; après, « le ticket sortira dès que l'imprimante répond ».
Ces textes vont au restaurant (courriel, SMS), jamais à la voix.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from types import SimpleNamespace

from api.services.restauration.caisse import envoi_caisse as EC
from api.services.restauration.caisse import tickets as tk

COMMANDE = {"numero": "11111111-2222-3333-4444-555555555555", "numero_court": "L12", "mode": "emporter", "heure_annoncee": None, "total": 1250, "note": None,
            "client": {"telephone": "+33611111111"}, "lignes": [{"nom": "Margherita", "quantite": 1}]}


class _Connexion:
    @asynccontextmanager
    async def transaction(self):
        yield


def _poser_une_annulation_sans_caisse(monkeypatch) -> list[str]:
    """``annuler_en_caisse`` face à une imprimante seule (``prise`` sans geste d'annulation) : les raisons des alertes qu'elle pose."""
    raisons: list[str] = []

    async def etat(*_a, **_k):
        return {"statut": "envoyee", "tentatives": 1, "ref_fournisseur": None, "numero": COMMANDE["numero"]}

    async def passe(*_a, **_k):
        return SimpleNamespace(statut="OK")

    async def rien(*_a, **_k):
        return True

    async def alerte(_c, _o, _e, _numero, _secours, raison, **_plus):
        raisons.append(raison)
        return True

    monkeypatch.setattr(EC.liaison_db, "etat_de_la_commande", etat)
    monkeypatch.setattr(EC.liaison_db, "garder_l_annulation_a_dire", rien)
    monkeypatch.setattr(EC.restauration, "changer_statut", passe)
    monkeypatch.setattr(EC, "alerter", alerte)
    return raisons


async def test_simple_annulation_sur_imprimante_dit_annulee_pas_remplacee(monkeypatch):
    raisons = _poser_une_annulation_sans_caisse(monkeypatch)
    prise = SimpleNamespace(capacites=SimpleNamespace(annulation=False))
    assert await EC.annuler_en_caisse(_Connexion(), None, 1, prise, COMMANDE["numero"], None)
    assert raisons and raisons != [EC.RAISON_RETIRER_L_ANCIEN_TICKET], raisons
    sujet, corps = EC.texte_du_secours(COMMANDE, raisons[0])
    assert "annul" in (sujet + corps).lower() and "remplace" not in corps, corps


def test_temoin_la_version_remplacee_garde_son_texte():
    sujet, corps = EC.texte_du_secours(COMMANDE, EC.RAISON_RETIRER_L_ANCIEN_TICKET)
    assert "le nouveau le remplace" in corps


async def test_ticket_non_imprime_dit_qu_il_sortira_pas_de_le_saisir(monkeypatch):
    envoyes: list[tuple[str, str]] = []

    async def commande(*_a, **_k):
        return dict(COMMANDE)

    async def secours(_organisation, sujet, texte):
        envoyes.append((sujet, texte))

    monkeypatch.setattr(tk, "commande_complete", commande)
    assert await tk._dire_le_ticket_non_imprime(_Connexion(), 1, 1, COMMANDE["numero"], secours)
    sujet, corps = envoyes[0]
    for mot in ("saisir à la main", "enter it by hand", "n'a pas pu être transmise"):
        assert mot not in sujet + corps, mot
    assert "sortira" in corps and "will print" in corps, corps
