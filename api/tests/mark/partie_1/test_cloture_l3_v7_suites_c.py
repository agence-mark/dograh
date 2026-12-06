"""[.mark] Clôture du moteur, lot 3 : reprise des suites de V-7 après le NON PRÊT de l'audit (coordinateur 03/12, réponse de Pierre du 03/12 : « sans place, proposer d'abord l'heure libre la plus
proche, puis transférer si le client refuse »).

(1) Le rappel écrit au raccroché garde le numéro de la ligne (marque « transfert d'abord », comme la mise de côté) ; sans numéro affiché ni dicté, la demande part sans numéro.
(3) Réglage « passer d'abord par une personne » allumé, pas de place à l'heure dite mais plus tard dans la journée : l'heure libre la plus proche d'abord ; le transfert d'abord part ensuite avec
    l'heure acceptée, ou le transfert ordinaire si le client refuse. Jamais en même temps « prends toi-même sa réservation » et « plus de place à cette heure ».
(4) Rejeu de la fin d'appel : une seule demande ; transfert par un central externe : noté « décroché » comme l'autre chemin.

Client « Quatorze samedi à vingt heures. » / Agent « À vingt heures c'est complet, vingt heures trente vous irait ? » / Client « Oui. » / Agent « Je vous passe le restaurant pour la confirmer. »
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from pipecat.utils.enums import EndTaskReason

from api.enums import WorkflowRunMode
from api.services.apres_appel.rappels import CLE_RAPPEL
from api.services.equipe.transferts_humains import CLE as CLE_TRANSFERTS
from api.services.reservation import porte as module_porte
from api.services.workflow.pipecat_engine_custom_tools import CustomToolManager
from api.services.workflow.tools.transfer_resolver import ResolvedTransferConfig
from api.tests.mark.partie_1.test_cloture_l3_v7_grands_groupes import (
    MOTS, QUATORZE, _allumer_le_passage_par_une_personne, _essai, _grande_salle,
)
from api.tests.mark.partie_1.test_cloture_l3_v7_suites import _occuper_la_grande_table_jusqu_a_vingt_heures_trente, _transfert_par_l_outil
from api.tests.mark.test_base_client import base_essai, base_modele, base_prete  # noqa: F401
from api.tests.mark.test_restauration_reservation import salle  # noqa: F401
from api.tests.test_transfer_message_playback import RecordingEngine, TransferToolModel

LIGNE = "+33612345678"
VINGT_HEURES_TRENTE = {**QUATORZE, "heure": "vingt heures trente"}


# --------------------------------------------------------------------------- (1) le numéro de la ligne dans la demande du raccroché


async def test_1_le_client_qui_raccroche_pendant_l_attente_laisse_une_demande_avec_le_numero_de_la_ligne(salle, monkeypatch):
    """Client « Quatorze samedi. » (ligne +33612345678) / Agent « Je vous passe le restaurant. » / le client raccroche : la demande à rappeler porte le numéro de la ligne."""
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    essai.ctx.appel["caller_number"] = LIGNE
    r = await essai.tour(MOTS, **QUATORZE)
    assert r["raison"] == "transfert_d_abord", r
    module_porte.issue_de_fin_d_appel(essai.fiche_de_l_appel)
    demandes = essai.fiche_de_l_appel.get(CLE_RAPPEL) or []
    assert len(demandes) == 1 and demandes[0].get("numero") == LIGNE, demandes


async def test_1_sans_numero_affiche_ni_dicte_la_demande_part_sans_numero(salle, monkeypatch):
    """Témoin : ligne masquée, rien de dicté : la demande est écrite quand même, sans numéro."""
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    essai.ctx.appel.pop("caller_number", None)   # décor : l'essai affiche une ligne par défaut
    r = await essai.tour(MOTS, **QUATORZE)
    assert r["raison"] == "transfert_d_abord", r
    module_porte.issue_de_fin_d_appel(essai.fiche_de_l_appel)
    demandes = essai.fiche_de_l_appel.get(CLE_RAPPEL) or []
    assert len(demandes) == 1 and demandes[0].get("numero") is None, demandes


# --------------------------------------------------------------------------- (3) pas de place à l'heure, de la place plus tard, réglage allumé : l'heure libre d'abord


async def test_3_reglage_allume_pas_de_place_a_l_heure_l_heure_libre_la_plus_proche_est_proposee_avant_le_transfert(salle, monkeypatch):
    """Client « Quatorze samedi à vingt heures. » / Agent « À vingt heures c'est complet, vingt heures trente vous irait ? » : pas de transfert d'abord tout de suite."""
    await _grande_salle(salle)
    await _occuper_la_grande_table_jusqu_a_vingt_heures_trente(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    r = await essai.tour(MOTS, **QUATORZE)
    assert r["raison"] == "complet_a_cette_heure" and r["faits"]["horaires_libres"], r
    assert "propose" in r["a_faire"] and "s'il refuse" in r["a_faire"] and "tu ne réserves rien toi-même avant" not in r["a_faire"], r["a_faire"]
    assert (essai.fiche_de_l_appel.get("reservation_etat") or {}).get("transfert_d_abord_demande") is None   # marque absente (c'est un numéro de ligne quand elle est posée, jamais True)


async def test_3_le_client_accepte_une_heure_qui_a_de_la_place_le_transfert_d_abord_part_avec_cette_heure(salle, monkeypatch):
    """Client « Oui, vingt heures trente. » / Agent « Je vous passe le restaurant pour la confirmer. » ; s'il raccroche, la demande garde cette heure."""
    await _grande_salle(salle)
    await _occuper_la_grande_table_jusqu_a_vingt_heures_trente(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    await essai.tour(MOTS, **QUATORZE)
    r = await essai.tour("oui, vingt heures trente", **VINGT_HEURES_TRENTE)
    assert r["raison"] == "transfert_d_abord" and "tu ne réserves rien toi-même avant" in r["a_faire"], r
    module_porte.issue_de_fin_d_appel(essai.fiche_de_l_appel)
    demandes = essai.fiche_de_l_appel.get(CLE_RAPPEL) or []
    assert len(demandes) == 1 and "20" in str(demandes[0]), demandes
    assert await essai.nombre_de_reservations() == 1   # seule celle d'avant


async def test_3_le_client_refuse_l_heure_proposee_le_transfert_qui_suit_est_ordinaire_et_laisse_sa_demande(salle, monkeypatch):
    """Client « Non. » / Agent « Je vous passe le restaurant. » / personne ne répond : consigne de rappel, jamais « prends la réservation » (plus de place à cette heure)."""
    await _grande_salle(salle)
    await _occuper_la_grande_table_jusqu_a_vingt_heures_trente(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    await essai.tour(MOTS, **QUATORZE)
    entendu = await _transfert_par_l_outil(essai, monkeypatch)
    assert "rappel" in entendu["message"].lower() and "réservation" not in entendu["message"].lower(), entendu
    assert essai.fiche_de_l_appel.get(CLE_RAPPEL)


# --------------------------------------------------------------------------- (4) rejeu de la fin d'appel ; central externe


async def test_4_la_fin_d_appel_jouee_deux_fois_ne_laisse_qu_une_demande(salle, monkeypatch):
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    r = await essai.tour(MOTS, **QUATORZE)
    assert r["raison"] == "transfert_d_abord", r
    module_porte.issue_de_fin_d_appel(essai.fiche_de_l_appel)
    module_porte.issue_de_fin_d_appel(essai.fiche_de_l_appel)
    assert len(essai.fiche_de_l_appel.get(CLE_RAPPEL) or []) == 1


async def test_4_transfert_par_un_central_externe_reussi_est_note_decroche_comme_l_autre_chemin():
    """Un grand groupe passé par un central externe qui rend « succès » : l'issue « décroché » est dans la fiche, la réservation ne finit pas en abandon."""
    engine = RecordingEngine()
    manager = CustomToolManager(engine)
    handler = manager._create_transfer_call_handler(TransferToolModel(), "transfer_call")
    run = SimpleNamespace(mode=WorkflowRunMode.ARI.value, initial_context={"external_pbx_call": {"type": "vicidial", "lead_id": "42"}}, gathered_context={"call_id": "1786379595.10"})
    provider = SimpleNamespace(transfer_external_pbx_call=AsyncMock(return_value={"status": "success", "action": "external_pbx_transfer"}),
                               supports_transfers=lambda: True, validate_config=lambda: True)
    params = SimpleNamespace(arguments={}, result_callback=AsyncMock())
    base = "api.services.workflow.pipecat_engine_custom_tools"
    with (
        patch(f"{base}.db_client.get_workflow_run_by_id", AsyncMock(return_value=run)),
        patch(f"{base}.db_client.get_workflow_run_configurations", AsyncMock(return_value={"external_pbx_field_mappings": []})),
        patch(f"{base}.db_client.update_workflow_run", AsyncMock()),
        patch(f"{base}.get_telephony_provider_for_run", AsyncMock(return_value=provider)),
        patch(f"{base}.resolve_transfer_config", AsyncMock(return_value=ResolvedTransferConfig(destination="Florida", timeout_seconds=30, source="context_mapping"))),
        patch(f"{base}.asyncio.sleep", AsyncMock()),
    ):
        await handler(params)
    assert ("end_call", EndTaskReason.CALL_TRANSFERRED.value) in engine.events
    assert [e.get("issue") for e in engine._gathered_context.get(CLE_TRANSFERTS) or []] == ["decroche"], engine._gathered_context
