"""[.mark] Tranche 10B-d : commande prête, fait de transfert, demande non réglée (X10).

Sans modèle ni tiers : la vraie porte, la vraie base, la prise d'essai. Le code rend des FAITS (``ou_en_est``, ``transfert``) ; le modèle dit les mots.

Ex. restaurant fermé. Client « Passez-moi quelqu'un. » / le code : ``transfert = impossible`` (l'outil n'est pas montré) / Agent « Le restaurant est fermé pour l'instant,
je peux noter votre demande ? » (dit par le modèle, à partir du fait).

Le fait ``transfert`` suit EXACTEMENT ce que l'outil montre (la porte ``CustomToolManager._transfert_expose``) : numéro réglé, ouverture, un seul renvoi.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from api.services.annonce.constantes import FERME, OUVERT, SUR_RENDEZ_VOUS
from api.services.commande import contrat as K
from api.services.equipe.transferts_humains import CLE as CLE_TRANSFERTS
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import faits, premiere_commande, retrouver, second_appel, un_fait

NUMERO_DU_RESTAURANT = "+33344556677"


async def _introuvable_deux_fois(e, **appel: Any) -> dict[str, Any]:
    """Deux recherches sans résultat : la seconde dit ``il_manque = rien`` avec le fait ``transfert``."""
    e.ctx.appel.update(appel)
    for _ in range(2):
        r = await e.tour("c'est Zoe, pour ma commande de tout à l'heure", **{K.CASE_RETROUVER: {"prenom": "Zoe"}})
    return faits(r, K.CASE_RETROUVER)


async def _prete(essai_de, **appel: Any):
    """Une commande d'un autre appel, ``prete``, retrouvée par le numéro qui appelle."""
    e1, numero, court = await premiere_commande(essai_de)
    await e1.monde.c.execute("UPDATE mark.resto_commande SET statut = 'prete' WHERE numero = $1", uuid.UUID(numero))
    e2 = await second_appel(e1)
    e2.ctx.appel.update(appel)
    return e2, numero, court


# --------------------------------------------------------------------------- le fait ``transfert``


@pytest.mark.parametrize("etat,attendu", [(None, "possible"), (OUVERT, "possible"), (SUR_RENDEZ_VOUS, "possible"), (FERME, "impossible")])
async def test_transfert_suit_l_ouverture_du_restaurant(essai_de, etat, attendu):
    e = await essai_de()
    f = await _introuvable_deux_fois(e, numero_transfert=NUMERO_DU_RESTAURANT, **({"etat_ouverture": etat} if etat else {}))
    assert f["il_manque"] == "rien" and f["transfert"] == attendu, f


async def test_transfert_impossible_apres_un_renvoi_deja_rate(essai_de):
    """Un renvoi qui n'a pas décroché cache l'outil (réglage « un seul renvoi » : par défaut dans un groupe) : le fait ne promet plus rien."""
    e = await essai_de()
    e.fiche_de_l_appel[CLE_TRANSFERTS] = [{"issue": "sans_reponse"}]
    e.ctx.configurations = {"agents_specialises": [1]}
    f = await _introuvable_deux_fois(e, numero_transfert=NUMERO_DU_RESTAURANT)
    assert f["transfert"] == "impossible", f
