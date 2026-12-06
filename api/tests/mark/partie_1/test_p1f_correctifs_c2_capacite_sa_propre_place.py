"""[.mark] Correctifs C2 (01/12), point 13 de l'audit complet de Pierre : la commande de l'appel n'occupe pas sa propre place quand elle est réécrite.

Capacité 1 par quart d'heure. Client « Une margherita et un coca pour 19 h. » (enregistrée) puis « Ajoutez un coca. » : avant, la réécriture comptait la commande déjà écrite dans son propre quart
d'heure : ``creneau_plein`` (avec heure) ou heure repoussée au quart suivant (sans heure) ; après : la même heure, l'ajout est écrit. Témoin : une AUTRE commande pour 19 h trouve le quart plein.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from api.db.bases_clients import restauration_commande as RC
from api.tests.mark import test_base_client as BASE
from api.tests.mark import test_restauration_classeur_commande as CLASSEUR
from api.tests.mark.test_restauration_classeur_carte import JEUDI_MIDI

base_essai, base_prete, commerce = BASE.base_essai, BASE.base_prete, CLASSEUR.commerce

DIX_NEUF = JEUDI_MIDI.replace(hour=19)
AJOUT = [{"code_caisse": "PIZ-MARGHERITA-NORMALE", "quantite": 2}, {"code_caisse": "BOI-COCA-COLA-33-CL", "quantite": 2}]


async def _regler(commerce) -> None:
    await commerce.c.execute(
        "UPDATE mark.resto_reglage_type SET planifiee_permise = true, jours_a_l_avance = 1, delai_minimal = 30, capacite_quart_heure = 1 WHERE site_id = $1 AND type = 'emporter'", commerce.a)


async def _payee(ecrire, b: dict):
    r = await ecrire(b)
    if (r.statut, r.manque) == ("INCOMPLETE", "paiement") and "total" in r.faits:
        b["paiement"] = {"moyens": [{"moyen": "carte", "montant": r.faits["total"]}]}
        r = await ecrire(b)
    return r


async def _enregistree(commerce, **plus) -> dict:
    r = await _payee(lambda b: RC.enregistrer_commande(commerce.c, commerce.a, b, "relu-1"), CLASSEUR.brouillon(**plus))
    assert r.statut == "ENREGISTREE", r
    return r.faits


async def _reecrite(commerce, numero: str, **plus):
    return await _payee(lambda b: RC.reecrire_la_commande(commerce.c, commerce.a, numero, b, "relu-2"), CLASSEUR.brouillon(lignes=AJOUT, **plus))


async def test_ajout_a_la_commande_de_l_appel_avec_heure_ne_la_declare_pas_pleine(commerce):
    await _regler(commerce)
    avant = await _enregistree(commerce, heure_voulue=DIX_NEUF)
    r = await _reecrite(commerce, avant["numero"], heure_voulue=DIX_NEUF)
    assert r.statut == "ENREGISTREE" and r.faits["heure_annoncee"] == DIX_NEUF, r
    assert r.faits.get("raison") != "creneau_plein", r


async def test_ajout_a_la_commande_de_l_appel_sans_heure_ne_repousse_pas_l_heure(commerce):
    await _regler(commerce)
    avant = await _enregistree(commerce)
    r = await _reecrite(commerce, avant["numero"])
    assert r.statut == "ENREGISTREE" and r.faits["heure_annoncee"] == avant["heure_annoncee"], (avant["heure_annoncee"], r)


async def test_temoin_une_autre_commande_trouve_le_quart_plein(commerce):
    await _regler(commerce)
    await _enregistree(commerce, heure_voulue=DIX_NEUF)
    autre = await _payee(lambda b: RC.enregistrer_commande(commerce.c, commerce.a, b, "relu-9"), CLASSEUR.brouillon(heure_voulue=DIX_NEUF, appel_id="autre-appel", client={"telephone": "+33699999999", "prenom": "Bob"}))
    assert autre.statut == "ARGUMENT_INVALIDE" and autre.faits.get("raison") == "creneau_plein", autre
