"""[.mark] Correctifs C1 (01/12), point 3 de l'audit complet de Pierre, décision C1-a : annuler puis recommander ne perd pas l'allergie du titulaire.

Même numéro (la commande est retrouvée par le numéro qui appelle), la commande porte « Allergie : noix ». Client « Annulez, je prends plutôt une margherita. »
- avant : l'annulation oublie l'allergie de la reprise, le ticket de la margherita n'en porte aucune ;
- après : le ticket de la margherita porte « Allergie : noix », sans la redemander.
Autre numéro (retrouvée par deux données) : tout est oublié, l'allergie d'un autre ne suit jamais un inconnu (point 7). Témoin : une commande sans allergie part sans.
"""

from __future__ import annotations

import uuid

from api.services.commande import contrat as K
from api.services.actions_communes import conversation as CONV
from api.services.commande import etape as ETAPE
from api.services.commande.moteur.socle import allergie_de_la_commande
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.porte_essai import Essai
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import (
    CASE_ANNULER,
    lignes_de_l_appel,
    ligne,
    premiere_commande,
    retrouver,
    second_appel,
)

NOTE = "Allergie : noix"


async def _annuler_puis_une_margherita(e2: Essai) -> None:
    await e2.tour("annulez-la", **{CASE_ANNULER: True})
    q = CONV.question_de(e2.p)
    await e2.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    await AC.a_emporter(e2)
    await AC.premier_article(e2)
    await AC.refuser_la_proposition(e2)


async def _titulaire(essai_de, note: str | None = NOTE) -> Essai:
    e1, ancienne, _ = await premiere_commande(essai_de)
    await e1.monde.c.execute("UPDATE mark.resto_commande SET note = $2 WHERE numero = $1", uuid.UUID(ancienne), note)
    e2 = await second_appel(e1)
    await retrouver(e2)
    assert e2.p.get(ETAPE.CLE_ALLERGIE_DE_LA_REPRISE) == ("noix" if note else None)
    return e2


async def test_titulaire_l_allergie_suit_la_margherita(essai_de):
    e2 = await _titulaire(essai_de)
    await _annuler_puis_une_margherita(e2)
    assert allergie_de_la_commande(e2.p) == "noix", e2.p.get(ETAPE.CLE_ALLERGIE_DE_LA_REPRISE)
    await AC.jusqu_a_l_enregistrement(e2)
    await e2.finir_l_appel()
    neuve = [l for l in await lignes_de_l_appel(e2) if l["statut"] != "annulee"]
    assert len(neuve) == 1 and str(neuve[0]["note"]).startswith(NOTE), neuve


async def test_temoin_sans_allergie_rien_n_est_ajoute(essai_de):
    e2 = await _titulaire(essai_de, note=None)
    await _annuler_puis_une_margherita(e2)
    assert allergie_de_la_commande(e2.p) is None


async def test_autre_numero_tout_est_oublie(essai_de):
    e1, ancienne, _ = await premiere_commande(essai_de)
    await e1.monde.c.execute("UPDATE mark.resto_commande SET note = $2 WHERE numero = $1", uuid.UUID(ancienne), NOTE)
    commande = await ligne(e1, ancienne)
    e2 = Essai(e1.monde, e1.monkeypatch, appelant="+33699999999")
    e2.source.prise = e1.source.prise
    await e2.tour(f"c'est {commande['prenom']}, mon numéro c'est le zéro six douze trente-quatre cinquante-six soixante-dix-huit",
                  **{K.CASE_RETROUVER: {"telephone": "0612345678", "prenom": commande["prenom"]}})
    assert e2.p.get(ETAPE.CLE_DONNEES_GARDEES_AU_CODE)
    await _annuler_puis_une_margherita(e2)
    assert allergie_de_la_commande(e2.p) is None
