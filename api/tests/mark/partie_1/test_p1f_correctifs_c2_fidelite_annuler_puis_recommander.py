"""[.mark] Correctifs C2, reprise d'audit G1 (point 9) : annuler puis recommander dans le même appel garde la fidélité du total dit.

Remise « tous les 10 » à moitié prix. Client à 9 commandes : « oui » (la dixième, son compteur passe à 10), « annulez » (le compteur redescend à 9, la ligne est ``annulee``), « finalement je recommande » (CMD-17 : une ligne neuve qui remplace l'annulée) :
le total dit est celui d'une dixième commande, l'écriture doit le suivre (avant : rang 9 lu sur la ligne rouverte, ``remise_inconnue`` ; la neuve en est une de plus, rang 10). Témoin : 8 commandes, pas de remise ni au chiffrage ni à l'écriture.
"""

from __future__ import annotations

import pytest

from api.db.bases_clients import restauration_commande as RC
from api.tests.mark import test_base_client as BASE
from api.tests.mark import test_restauration_classeur_commande as CLASSEUR

base_essai, base_prete, commerce = BASE.base_essai, BASE.base_prete, CLASSEUR.commerce
LIGNES = [{"code_caisse": "PIZ-MARGHERITA-NORMALE", "quantite": 2}, {"code_caisse": "BOI-COCA-COLA-33-CL"}]


async def _brouillon(commerce, dit):
    return CLASSEUR.brouillon(lignes=LIGNES, remises=[{"ref": r["ref"]} for r in dit.faits["remises"]], paiement={"moyens": [{"moyen": "carte", "montant": dit.faits["total"]}]})


@pytest.mark.parametrize("deja, remise", [(9, True), (8, False)])
async def test_annuler_puis_recommander_garde_le_rang_du_total_dit(commerce, deja, remise):
    c, a = commerce.c, commerce.a
    await c.execute(
        "INSERT INTO mark.resto_remise (site_id, ref, nom, mecanisme, declencheur, effet, etat) VALUES ($1, 'FIDE', 'Fidélité', 'fidelite', '{\"tous_les\": 10}'::jsonb, '{\"pourcentage\": 50}'::jsonb, 'active')", a)
    await c.execute("INSERT INTO mark.resto_client (site_id, telephone, nb_commandes) VALUES ($1, $2, $3)", a, CLASSEUR.TEL, deja)
    client = {"telephone": CLASSEUR.TEL, "prenom": "Alice"}
    dit = await RC.chiffrer_panier(c, a, "emporter", LIGNES, None, client=client)
    assert (len(dit.faits["remises"]) == 1) is remise, dit.faits
    ecrite = await RC.enregistrer_commande(c, a, await _brouillon(commerce, dit), "relu-1")
    assert ecrite.statut == "ENREGISTREE", ecrite
    numero = ecrite.faits["numero"]
    annulee = await RC.changer_statut(c, a, numero, "retenue", "annulee", "agent")
    assert annulee.statut == "OK", annulee
    dit2 = await RC.chiffrer_panier(c, a, "emporter", LIGNES, None, client=client)
    assert (len(dit2.faits["remises"]) == 1) is remise, dit2.faits  # le compteur est redescendu : le rang est celui d'avant le « oui »
    # Attendu changé par CMD-17 (Pierre, 02/12 ; 99-a-valider, INV-4) : la ligne annulée ne revit jamais (avant : ``reecrire_la_commande(..., rouvrir=True)``, même numéro) ;
    # la nouvelle commande est une ligne NEUVE qui la remplace. Le total dit reste le total écrit, et la vérification de remplacement est ajoutée ci-dessous.
    refus = await RC.reecrire_la_commande(c, a, numero, await _brouillon(commerce, dit2), "relu-2")
    assert refus.statut == "INTERDIT" and refus.faits["statut_actuel"] == "annulee", refus
    r = await RC.enregistrer_commande(c, a, {**await _brouillon(commerce, dit2), "remplace": numero}, "relu-2")
    assert r.statut == "ENREGISTREE" and r.faits["total"] == dit2.faits["total"], r  # le total dit est le total écrit
    assert r.faits["numero"] != numero
    assert await c.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1::uuid", numero) == "annulee"  # l'annulée reste annulée
    assert await c.fetchval("SELECT remplace::text FROM mark.resto_commande WHERE numero = $1::uuid", r.faits["numero"]) == numero  # la neuve la remplace (lien)
    assert await c.fetchval("SELECT nb_commandes FROM mark.resto_client WHERE site_id = $1 AND telephone = $2", a, CLASSEUR.TEL) == deja + 1  # la neuve est une commande de plus
