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
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import REGINA, faits, ligne, lignes_de_l_appel, premiere_commande, raisons, retrouver, second_appel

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


def _enregistreurs(monkeypatch) -> tuple[list[tuple[str, str]], list[str]]:
    """Ce que le restaurant reçoit, sans tiers : les courriels (sujet, texte) et les SMS (texte rempli). Rien n'est envoyé pour de vrai."""
    from api.services.apres_appel import notification
    from api.services.apres_appel import sms as sms_modele
    from api.services.restauration.envois_et_sms import sms_restauration as sms_resto

    from api.services.restauration.caisse import demande_non_reglee

    courriels: list[tuple[str, str]] = []
    textos: list[str] = []
    deja: set[str] = set()  # la clé « une seule fois » en mémoire : jamais le Redis réel (le numéro d'appel d'essai revient d'un essai à l'autre)

    async def une_seule_fois(cle):
        premiere = cle not in deja
        deja.add(cle)
        return premiere

    async def notifier(_organisation, sujet, texte):
        courriels.append((sujet, texte))

    async def numeros(_connexion, _etablissement):
        return ["+33600000001"]

    async def envoyer(_organisation, _destinataire, modele, fiche, _cle):
        textos.append(sms_modele.remplir(modele, fiche)[0])
        return sms_resto.Envoi.PARTI

    monkeypatch.setattr(notification, "notifier", notifier)
    monkeypatch.setattr(demande_non_reglee, "une_seule_fois", une_seule_fois)
    monkeypatch.setattr(sms_resto, "numeros_du_gerant", numeros)
    monkeypatch.setattr(sms_resto, "envoyer_un_sms", envoyer)
    return courriels, textos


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


# --------------------------------------------------------------------------- X10 : la commande prête


@pytest.mark.parametrize("entrees,alertes", [([{"issue": "sans_reponse"}], 1), ([{"issue": "decroche"}], 0), ([], 1)])
async def test_prete_transfert_puis_alerte(essai_de, monkeypatch, entrees, alertes):
    """Retrouvée ``prete`` : rien en caisse, refus, faits ``ou_en_est`` et ``transfert``, la demande est notée. À la fin : alerte au restaurant, sauf si un transfert a décroché ;
    elle dit ce que le client voulait (l'article demandé)."""
    courriels, textos = _enregistreurs(monkeypatch)
    e, numero, court = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    avant = await ligne(e, numero)
    r = await retrouver(e, ajouter=[REGINA], _parole="ajoutez une regina normale")
    f = faits(r, K.CASE_RETROUVER)
    assert f["ou_en_est"] == "prete" and f["transfert"] == "possible", f
    assert "commande_pas_modifiable" in raisons(r), r
    assert e.p["lignes"] == [] and not e.p.get("enregistree") and await lignes_de_l_appel(e) == [] and await ligne(e, numero) == avant
    assert e.fiche_de_l_appel[K.CLE_DEMANDE_NON_REGLEE]["raison"] == "prete_changement_demande", e.fiche_de_l_appel
    e.fiche_de_l_appel[CLE_TRANSFERTS] = list(entrees)
    await e.finir_l_appel()
    assert (len(courriels), len(textos)) == (alertes, alertes), (courriels, textos)
    if alertes:
        assert court in courriels[0][1] and "regina" in courriels[0][1].lower() and "regina" in textos[0].lower(), (courriels, textos)
