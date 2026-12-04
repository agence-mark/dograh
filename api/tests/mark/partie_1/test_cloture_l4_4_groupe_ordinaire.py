"""[.mark] Lot 4, L4-4 (plan du lot 4 § 2 bis) : F18 pour un groupe ORDINAIRE (Q-N6, tranchée par Pierre le 04/12 10 h 19 : « lire la place avant la relecture, comme pour le
grand groupe »).

Un changement de réservation vers un nombre ou une heure sans place lit les places AVANT la relecture (ses propres tables comptées libres), comme le grand groupe (F18).
Client « On sera cinq. » / Agent « Cinq à vingt heures, c'est complet, j'ai vingt heures trente, ça vous va ? » ; plus jamais « Je prends : cinq, c'est bon ? » puis « complet ».

Décor : la salle d'essai (T1, T2 de deux, assemblables ; T3 de deux à quatre ; T4 de quatre à six ; seuil du grand groupe : six). Cinq personnes ne tiennent qu'à T4.
Vraie base, vraie porte (``EssaiReservation``).
"""

from __future__ import annotations

from api.db.bases_clients.restauration_reservation import creer_reservation
from api.tests.mark.partie_1.aides_de_la_reservation import SAMEDI_20H
from api.tests.mark.partie_1.test_cloture_l3_v7_grands_groupes import _essai
from api.tests.mark.partie_1.test_cloture_l3_v7_suites import _reserver_pour
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401
from api.tests.mark.test_restauration_reservation import salle  # noqa: F401


async def _occuper_t4(salle, duree_minutes: int) -> None:
    """Une autre réservation de cinq à vingt heures : elle prend T4 (la seule table de cinq) pour ``duree_minutes``."""
    r = await creer_reservation(salle.c, salle.a, {"debut": SAMEDI_20H, "duree_minutes": duree_minutes, "couverts": 5, "prenom": "Avant", "telephone": "+33600000099",
                                                   "appel_id": "avant"})
    assert r.statut == "ENREGISTREE" and r.faits["tables"] == ["T4"], r


def _couverts_de_martin(salle):
    return salle.c.fetchval("SELECT couverts FROM mark.resto_reservation WHERE prenom = 'Martin'")


async def test_groupe_ordinaire_cinq_a_une_heure_prise_l_horaire_libre_est_propose_avant_toute_relecture(salle, monkeypatch):
    """Martin, deux, samedi vingt heures ; T4 prise de vingt heures à vingt heures trente ; « On sera cinq. » : l'horaire libre le plus proche, jamais la relecture d'abord."""
    essai = _essai(salle, monkeypatch)
    await _reserver_pour(essai, salle, 2)
    await _occuper_t4(salle, 30)
    r = await essai.tour("on sera cinq", nom="Martin", personnes=5)
    assert (r.get("question") or {}).get("type") != "recap_modif", r
    assert r["raison"] == "complet_a_cette_heure" and r["faits"]["horaires_libres"], r
    assert await _couverts_de_martin(salle) == 2


async def test_groupe_ordinaire_cinq_sans_place_du_soir_aucune_relecture(salle, monkeypatch):
    """Même chose, T4 prise toute la soirée : « complet », sans horaire inventé, jamais « Je prends : cinq, c'est bon ? » d'abord."""
    essai = _essai(salle, monkeypatch)
    await _reserver_pour(essai, salle, 2)
    await _occuper_t4(salle, 240)
    r = await essai.tour("on sera cinq", nom="Martin", personnes=5)
    assert (r.get("question") or {}).get("type") != "recap_modif", r
    assert not (r.get("faits") or {}).get("horaires_libres"), r
    assert await _couverts_de_martin(salle) == 2


async def test_groupe_ordinaire_temoin_place_libre_la_relecture_est_posee(salle, monkeypatch):
    """Témoin : T4 libre, « On sera cinq. » : la relecture du changement est posée (aucun « complet » à tort)."""
    essai = _essai(salle, monkeypatch)
    await _reserver_pour(essai, salle, 2)
    r = await essai.tour("on sera cinq", nom="Martin", personnes=5)
    assert (r.get("question") or {}).get("type") == "recap_modif", r
