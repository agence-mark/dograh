"""[.mark] Correctifs C2, reprise d'audit I3 (point 13) : réécrire la commande de l'appel ne fige pas l'heure annoncée d'avant.

La commande de l'appel qui se réécrit ne compte pas dans sa propre place du quart d'heure (point 13), mais elle ne devient pas pour autant « une commande remplacée » dont on garderait l'heure.
Client « une margherita et un coca » à 12 h (annoncée dans 20 minutes), puis « ajoutez un coca » à 12 h 10 : l'annonce repart du moment (12 h 30), comme avant C2 ; elle n'est pas figée à 12 h 20.
"""

from __future__ import annotations

from datetime import timedelta

from api.db.bases_clients import horloge
from api.db.bases_clients import restauration_commande as RC
from api.tests.mark import test_base_client as BASE
from api.tests.mark import test_restauration_classeur_commande as CLASSEUR
from api.tests.mark.test_restauration_classeur_carte import JEUDI_MIDI

base_essai, base_prete, commerce = BASE.base_essai, BASE.base_prete, CLASSEUR.commerce
AJOUT = [{"code_caisse": "PIZ-MARGHERITA-NORMALE", "quantite": 2}, {"code_caisse": "BOI-COCA-COLA-33-CL", "quantite": 2}]


async def _payee(ecrire, b: dict):
    r = await ecrire(b)
    if (r.statut, r.manque) == ("INCOMPLETE", "paiement") and "total" in r.faits:
        b["paiement"] = {"moyens": [{"moyen": "carte", "montant": r.faits["total"]}]}
        r = await ecrire(b)
    return r


async def test_reecrire_dix_minutes_plus_tard_annonce_depuis_le_moment_pas_l_heure_d_avant(commerce):
    with horloge.remplacer(commerce.base, JEUDI_MIDI):
        avant = await _payee(lambda b: RC.enregistrer_commande(commerce.c, commerce.a, b, "relu-1"), CLASSEUR.brouillon())
        assert avant.statut == "ENREGISTREE", avant
    plus_tard = JEUDI_MIDI + timedelta(minutes=10)
    with horloge.remplacer(commerce.base, plus_tard):
        r = await _payee(lambda b: RC.reecrire_la_commande(commerce.c, commerce.a, avant.faits["numero"], b, "relu-2"), CLASSEUR.brouillon(lignes=AJOUT))
    assert r.statut == "ENREGISTREE", r
    assert r.faits["heure_annoncee"] == plus_tard + timedelta(minutes=20), (avant.faits["heure_annoncee"], r.faits["heure_annoncee"])
