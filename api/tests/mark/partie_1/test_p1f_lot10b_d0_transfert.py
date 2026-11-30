"""[.mark] Tranche 10B-d0 (T-d1 = A) : quand l'agent dit « je vous passe le restaurant », il transfère vraiment.

Ce qu'il faut protéger (méthode § 14), et tous les chemins :
- l'outil de transfert n'est montré au modèle QU'AVEC un numéro réglé (un seul endroit : ``_transfert_expose``, appelé pour chaque outil de transfert d'un nœud) ;
- UN seul renvoi par appel : un renvoi raté cache l'outil, et le geste lui-même refuse le second (déjà en place, lot 6 A7) ;
- hors ouverture, l'outil reste caché (lot 6 K3) ;
- la version 6 du gabarit ne le porte jamais ; la 7 le porte sur l'étape commande seulement ;
- un agent ordinaire (destination écrite, ou résolue à l'appel) garde exactement son comportement d'avant ;
- une commande ordinaire, sans transfert, ne change pas.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from api.services.annonce.constantes import FERME, OUVERT, SUR_RENDEZ_VOUS
from api.services.equipe.transferts_humains import CLE as CLE_TRANSFERTS
from api.services.workflow.pipecat_engine_custom_tools import CustomToolManager

GROUPE = {"agents_specialises": [1]}


def _gestionnaire(variables=None, *, gathered=None, reglages=GROUPE) -> CustomToolManager:
    moteur = SimpleNamespace(_call_context_vars=variables or {}, _gathered_context=gathered or {}, reglages_appel=reglages)
    return CustomToolManager(moteur, agent=SimpleNamespace())


def _transfert(destination: str, source: str = "static") -> SimpleNamespace:
    return SimpleNamespace(category="transfer_call", definition={"type": "transfer_call", "config": {"destination_source": source, "destination": destination}})


DESTINATION_DU_GABARIT = "{{numero_transfert}}"


def test_l_outil_est_montre_avec_un_numero_regle():
    assert _gestionnaire({"numero_transfert": "+33611223344"})._transfert_expose(_transfert(DESTINATION_DU_GABARIT)) is True


@pytest.mark.parametrize("variables", [{}, {"numero_transfert": ""}, {"numero_transfert": "   "}, {"numero_transfert": None}])
def test_l_outil_est_cache_sans_numero_regle(variables):
    """Sans numéro réglé : outil caché (et le fait ``transfert`` vaut ``impossible``, jamais une promesse sans geste)."""
    assert _gestionnaire(variables)._transfert_expose(_transfert(DESTINATION_DU_GABARIT)) is False


def test_l_outil_est_cache_apres_un_renvoi_rate_meme_avec_un_numero():
    fiche = {CLE_TRANSFERTS: [{"issue": "sans_reponse"}]}
    g = _gestionnaire({"numero_transfert": "+33611223344"}, gathered=fiche)
    assert g._transfert_expose(_transfert(DESTINATION_DU_GABARIT)) is False


def test_un_renvoi_decroche_ne_cache_pas_l_outil():
    fiche = {CLE_TRANSFERTS: [{"issue": "decroche"}]}
    assert _gestionnaire({"numero_transfert": "+33611223344"}, gathered=fiche)._transfert_expose(_transfert(DESTINATION_DU_GABARIT)) is True


@pytest.mark.parametrize("etat,attendu", [(OUVERT, True), (SUR_RENDEZ_VOUS, True), (FERME, False)])
def test_l_outil_suit_l_ouverture(etat, attendu):
    g = _gestionnaire({"numero_transfert": "+33611223344", "etat_ouverture": etat})
    assert g._transfert_expose(_transfert(DESTINATION_DU_GABARIT)) is attendu


def test_un_agent_ordinaire_garde_son_comportement():
    """Destination écrite, destination résolue à l'appel (dynamique) ou appel sans outil donné : exposé comme avant."""
    g = _gestionnaire({})
    assert g._transfert_expose(_transfert("+33600000000")) is True
    assert g._transfert_expose(_transfert("", source="dynamic")) is True
    assert g._transfert_expose(_transfert("", source="context_mapping")) is True
    assert g._transfert_expose() is True
