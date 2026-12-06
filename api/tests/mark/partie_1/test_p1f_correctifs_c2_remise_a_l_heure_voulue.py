"""[.mark] Correctifs C2 (01/12), point 11 de l'audit complet de Pierre : une commande pour plus tard juge la remise à l'heure voulue, pour le total dit comme pour l'écriture.

Happy hour 18 h-19 h (10 %). Client (appelle à 18 h 30) « Pour 20 h 30. » : pas de remise, le total dit est le total écrit, aucune boucle (``remise_inconnue``). Avant : le total dit jugeait la remise à 18 h 30
(elle y était), l'écriture à 20 h 30 (elle n'y est plus) : refus à chaque essai. Témoin : « pour tout de suite » à 18 h 30 : la remise est dite et écrite.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

from api.db.bases_clients import horloge
from api.db.bases_clients import restauration_commande as RC
from api.tests.mark import test_base_client as BASE
from api.tests.mark import test_restauration_classeur_commande as CLASSEUR

base_essai, base_prete, commerce = BASE.base_essai, BASE.base_prete, CLASSEUR.commerce

PARIS = ZoneInfo("Europe/Paris")
JEUDI_18H30 = datetime(2026, 11, 12, 18, 30, tzinfo=PARIS)
JEUDI_20H30 = JEUDI_18H30.replace(hour=20)
LIGNES = [{"code_caisse": "PIZ-MARGHERITA-NORMALE", "quantite": 2}, {"code_caisse": "BOI-COCA-COLA-33-CL"}]


async def _happy_hour(commerce) -> None:
    await commerce.c.execute(
        "UPDATE mark.resto_reglage_type SET planifiee_permise = true, jours_a_l_avance = 1, delai_minimal = 10 WHERE site_id = $1 AND type = 'emporter'", commerce.a)
    await commerce.c.execute(
        "INSERT INTO mark.resto_remise (site_id, ref, nom, mecanisme, declencheur, effet, perimetre, etat, cumul, moment) "
        "VALUES ($1, 'HAPPY', 'Happy hour', 'pourcentage', '{}'::jsonb, '{\"pourcentage\": 10}'::jsonb, '{}'::jsonb, 'active', 'exclusive', $2::jsonb)",
        commerce.a, json.dumps({"heures": [["18:00", "19:00"]]}))


async def _dit_puis_ecrit(commerce, voulue: datetime | None):
    """Le total que le chiffrage dit, puis l'écriture avec les remises que ce chiffrage a nommées (comme le fait la porte)."""
    dit = await RC.chiffrer_panier(commerce.c, commerce.a, "emporter", LIGNES, None, servi_le=voulue)
    assert dit.statut == "OK", dit
    b = CLASSEUR.brouillon(lignes=LIGNES, heure_voulue=voulue, remises=[{"ref": r["ref"]} for r in dit.faits["remises"]],
                           paiement={"moyens": [{"moyen": "carte", "montant": dit.faits["total"]}]})
    return dit, await RC.enregistrer_commande(commerce.c, commerce.a, b, "relu-1")


async def test_commande_pour_20h30_appelee_a_18h30_pas_de_remise_et_aucune_boucle(commerce):
    await _happy_hour(commerce)
    with horloge.remplacer(commerce.base, JEUDI_18H30):
        dit, ecrit = await _dit_puis_ecrit(commerce, JEUDI_20H30)
    assert dit.faits["remises"] == [] and dit.faits["total"] == 2380, dit.faits
    assert ecrit.statut == "ENREGISTREE", ecrit
    assert ecrit.faits["total"] == dit.faits["total"]  # le total dit est le total écrit
    ligne = await commerce.c.fetchrow("SELECT remises, total FROM mark.resto_commande WHERE numero = $1", uuid.UUID(ecrit.faits["numero"]))
    assert json.loads(ligne["remises"]) == [] and ligne["total"] == 2380


async def test_temoin_tout_de_suite_a_18h30_la_remise_est_dite_et_ecrite(commerce):
    await _happy_hour(commerce)
    with horloge.remplacer(commerce.base, JEUDI_18H30):
        dit, ecrit = await _dit_puis_ecrit(commerce, None)
    assert [r["ref"] for r in dit.faits["remises"]] == ["HAPPY"] and dit.faits["total"] == 2142, dit.faits
    assert ecrit.statut == "ENREGISTREE" and ecrit.faits["total"] == 2142, ecrit


async def test_temoin_pour_18h45_la_remise_est_dite_et_ecrite(commerce):
    """Pour plus tard, mais encore dans le happy hour : la remise tient, à l'heure voulue."""
    await _happy_hour(commerce)
    with horloge.remplacer(commerce.base, JEUDI_18H30):
        dit, ecrit = await _dit_puis_ecrit(commerce, JEUDI_18H30.replace(minute=50))
    assert [r["ref"] for r in dit.faits["remises"]] == ["HAPPY"], dit.faits
    assert ecrit.statut == "ENREGISTREE" and ecrit.faits["total"] == dit.faits["total"], ecrit
