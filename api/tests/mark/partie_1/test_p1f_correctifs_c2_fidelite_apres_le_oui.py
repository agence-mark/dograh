"""[.mark] Correctifs C2 (01/12), point 9 de l'audit complet de Pierre : la fidélité ne bouge pas quand le client change sa commande après le « oui ».

Remise de fidélité « tous les 10 » (moitié prix). Le « oui » écrit la commande (``retenue``) et le compteur du client monte ; « finalement deux » refait le total : avant, le rang du total dit
valait « 1 + compte », la commande de l'appel comprise.
Client (9 commandes avant l'appel) : « oui », puis « finalement deux margherita » : la remise est gardée (sa dixième). Témoin : 8 commandes avant, pas de remise, ni au « oui » ni après.
"""

from __future__ import annotations

import pytest

from api.db.bases_clients.restauration_commande import commande_complete
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.test_p1f_lot10b_c_audit_pierre_2 import _poser_la_remise
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import lignes_de_l_appel

TELEPHONE = "+33612345678"


async def _avant_le_oui(essai_de, deja: int):
    e = await essai_de("casa-italia")
    await _poser_la_remise(e, "FIDE", "Fidélité", "fidelite", '{"tous_les": 10}', '{"pourcentage": 50}')
    await e.monde.c.execute(
        "INSERT INTO mark.resto_client (site_id, telephone, prenom, nb_commandes, cree_le, maj_le) VALUES ($1, $2, 'Léa', $3, now(), now())", e.monde.a, TELEPHONE, deja)
    await AC.a_emporter(e)
    await AC.premier_article(e)
    await AC.refuser_la_proposition(e)
    await AC.jusqu_au_recapitulatif(e)
    for _ in range(8):  # le numéro donné fait entrer la remise de fidélité dans le total : la relecture peut repartir avec elle ; chaque « oui » la reprend
        if e.p.get("enregistree"):
            break
        q = AC.question_posee(e)
        manque = [x.get("manque") for x in e.retours[-1].get("resultats") or []]
        if q.get("type") in ("relecture", "numero_dicte"):
            await e.tour("oui c'est bon", reponse={"question_id": q["id"], "sens": "accepte"}, moyen_de_paiement="carte_bancaire")
        elif "telephone" in manque or "confirmer_numero" in manque:
            await e.tour("zéro six douze trente-quatre cinquante-six soixante-dix-huit", telephone="0612345678")
        elif "prenom" in manque:
            await e.tour("Léa", prenom="Léa")
        else:
            break
    assert e.p.get("enregistree"), e.retours[-1]
    return e


async def _remises_de_la_commande_en_cours(e) -> list[str]:
    vivantes = [l for l in await lignes_de_l_appel(e) if l["statut"] != "annulee"]
    assert len(vivantes) == 1, vivantes
    return [r["nom"] for r in (await commande_complete(e.monde.c, e.monde.a, str(vivantes[0]["numero"])))["remises"] or []]


async def _finalement_deux(e) -> None:
    reprise = e.p["lignes"][0]
    await e.tour("finalement deux", changer_quantite=[{"ligne": reprise["n"], "quantite": 2}])


@pytest.mark.parametrize("deja, remise", [(9, True), (8, False)])
async def test_fidelite_apres_le_oui_puis_un_changement(essai_de, deja, remise):
    e = await _avant_le_oui(essai_de, deja)
    assert ("Fidélité" in await _remises_de_la_commande_en_cours(e)) is remise  # au « oui » : la dixième (9 avant) a la remise, la neuvième non
    await _finalement_deux(e)
    assert ("Fidélité" in await _remises_de_la_commande_en_cours(e)) is remise, deja
    total_dit = e.p["enregistree"]["total"]
    vivante = next(l for l in await lignes_de_l_appel(e) if l["statut"] != "annulee")
    assert total_dit == vivante["total"], (total_dit, vivante["total"])  # le total dit est le total écrit
    compte = await e.monde.c.fetchval("SELECT nb_commandes FROM mark.resto_client WHERE site_id = $1 AND telephone = $2", e.monde.a, TELEPHONE)
    assert compte == deja + 1, compte  # la neuve remplace : une seule commande de plus pour le client
