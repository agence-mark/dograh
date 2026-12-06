"""[.mark] Tranche 10B-d : commande prête, fait de transfert, demande non réglée (X10).

Sans modèle ni tiers : la vraie porte, la vraie base, la prise d'essai. Le code rend des FAITS (``ou_en_est``, ``transfert``) ; le modèle dit les mots.

Ex. restaurant fermé. Client « Passez-moi quelqu'un. » / le code : ``transfert = impossible`` (l'outil n'est pas montré) / Agent « Le restaurant est fermé pour l'instant,
je peux noter votre demande ? » (dit par le modèle, à partir du fait).

Le fait ``transfert`` suit EXACTEMENT ce que l'outil montre (la porte ``CustomToolManager._transfert_expose``) : numéro réglé, ouverture, un seul renvoi.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
import uuid
from typing import Any

import pytest

from api.db.bases_clients.connexion import BaseClientIndisponible
from api.services.annonce.constantes import FERME, OUVERT, SUR_RENDEZ_VOUS
from api.services.commande import contrat as K
from api.services.commande import moteur
from api.services.equipe.transferts_humains import CLE as CLE_TRANSFERTS
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import REGINA, faits, ligne, lignes_de_l_appel, premiere_commande, raisons, retrouver, second_appel
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")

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

    async def oublier_une_fois(cle):
        deja.discard(cle)

    async def notifier(_organisation, sujet, texte, *, portee: str):  # A-3 : le secours dit sa portée (décor)
        courriels.append((sujet, texte))

    async def numeros(_connexion, _etablissement):
        return ["+33600000001"]

    async def envoyer(_organisation, _destinataire, modele, fiche, _cle):
        textos.append(sms_modele.remplir(modele, fiche)[0])
        return sms_resto.Envoi.PARTI

    monkeypatch.setattr(notification, "notifier", notifier)
    monkeypatch.setattr(demande_non_reglee, "une_seule_fois", une_seule_fois)
    monkeypatch.setattr(demande_non_reglee, "oublier_une_fois", oublier_une_fois, raising=False)  # la clé rendue quand l'alerte n'a pas pu partir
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


@pytest.mark.parametrize("entrees,alertes", [([{"issue": "sans_reponse"}], 1), ([{"le": (datetime.now(UTC) + timedelta(hours=1)).isoformat(), "issue": "decroche"}], 0), ([], 1)])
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


@pytest.mark.parametrize("appel,entrees", [({}, []), ({"numero_transfert": NUMERO_DU_RESTAURANT, "etat_ouverture": FERME}, []), ({"numero_transfert": NUMERO_DU_RESTAURANT}, [{"issue": "sans_reponse"}])])
async def test_prete_sans_numero_de_transfert(essai_de, monkeypatch, appel, entrees):
    """Sans numéro réglé, restaurant fermé, ou un renvoi déjà raté (réglage « un seul renvoi ») : ``transfert = impossible`` ; l'annulation demandée sur une commande prête ne part
    jamais (ni ``commande_annulee`` ni ``changement_note``) ; à la fin, l'alerte dit l'annulation demandée."""
    courriels, textos = _enregistreurs(monkeypatch)
    e, numero, court = await _prete(essai_de, **appel)
    e.ctx.configurations = {"agents_specialises": [1]}
    e.fiche_de_l_appel[CLE_TRANSFERTS] = list(entrees)
    avant = await ligne(e, numero)
    r = await retrouver(e, annuler_une_commande_enregistree=True, _parole="annulez ma commande")
    f = faits(r, K.CASE_RETROUVER)
    assert f["ou_en_est"] == "prete" and f["transfert"] == "impossible", f
    assert "commande_pas_modifiable" in raisons(r) and "commande_annulee" not in json.dumps(r, default=str) and "changement_note" not in json.dumps(r, default=str), r
    assert await ligne(e, numero) == avant
    assert e.fiche_de_l_appel[K.CLE_DEMANDE_NON_REGLEE]["raison"] == "prete_annulation_demandee", e.fiche_de_l_appel
    await e.finir_l_appel()
    assert (len(courriels), len(textos)) == (1, 1) and court in courriels[0][1] and "annuler" in courriels[0][1], (courriels, textos)


async def test_prete_sans_demande_aucune_alerte(essai_de, monkeypatch):
    """Retrouvée prête sans qu'on veuille la changer (« elle est prête ? ») : rien n'est noté, aucune alerte. Une étape du service : aucune demande non plus."""
    courriels, textos = _enregistreurs(monkeypatch)
    e, _, _ = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    r = await retrouver(e)
    assert faits(r, K.CASE_RETROUVER)["ou_en_est"] == "prete", r
    assert K.CLE_DEMANDE_NON_REGLEE not in e.fiche_de_l_appel, e.fiche_de_l_appel
    await e.finir_l_appel()
    assert (courriels, textos) == ([], [])


async def test_introuvable_et_panne_alertent(essai_de, monkeypatch):
    """Une commande introuvable : à la fin, le restaurant lit le téléphone du client. La base qui ne répond pas : le courriel part quand même (sans SMS)."""
    from api.db.bases_clients import connexion as base_client

    courriels, textos = _enregistreurs(monkeypatch)
    e = await essai_de()
    await _introuvable_deux_fois(e, numero_transfert=NUMERO_DU_RESTAURANT)
    assert e.fiche_de_l_appel[K.CLE_DEMANDE_NON_REGLEE]["raison"] == "introuvable", e.fiche_de_l_appel
    await e.finir_l_appel()
    assert (len(courriels), len(textos)) == (1, 1) and e.ctx.appel["caller_number"] in courriels[0][1], (courriels, textos)
    e.fiche_de_l_appel[K.CLE_DEMANDE_NON_REGLEE]["raison"] = "panne_de_base"
    e.ctx.run_id = f"{e.ctx.run_id}-panne"

    async def base_coupee(_nom):
        raise BaseClientIndisponible("base coupée")

    e.monkeypatch.setattr(base_client, "connecter", base_coupee)
    await e.finir_l_appel()
    # Q-N1 (99-a-valider ; note du 04/12 § 2a) : une base qui ne répond pas est une panne de notre infrastructure : le restaurant (texte complet) ET .mark (texte court, sans téléphone) : 2 courriels de plus, plus un seul.
    assert (len(courriels), len(textos)) == (3, 1), (courriels, textos)
    assert e.ctx.appel["caller_number"] not in courriels[2][1], courriels


async def test_prete_et_allergie_dite_part_dans_l_alerte(essai_de, monkeypatch):
    """L'allergie que le greffier a notée dans cet appel part avec l'alerte d'une commande prête (une seule lecture : celle de la commande)."""
    courriels, _ = _enregistreurs(monkeypatch)
    e, _, _ = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    await retrouver(e, ajouter=[REGINA], _parole="ajoutez une regina normale")
    e.p[moteur.CLE_NOTES_DU_GREFFIER] = {"allergie": "arachide"}
    await e.finir_l_appel()
    assert "arachide" in courriels[0][1], courriels


async def test_ajout_au_tour_suivant_sur_prete_refuse(essai_de):
    """Commande prête, retrouvée : un ajout dit au tour d'après est refusé (aucune commande neuve ne s'ouvre à côté). Une commande finie (remise) ou pas passée : l'ajout reste permis."""
    e, numero, _ = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    await retrouver(e)
    r = await e.tour("et une regina normale en plus", ajouter=[REGINA])
    assert "commande_pas_modifiable" in raisons(r) and await lignes_de_l_appel(e) == [], r
    for statut in ("terminee", "refusee"):
        e2, n2, _ = await _prete(essai_de)
        await e2.monde.c.execute("UPDATE mark.resto_commande SET statut = $2 WHERE numero = $1", uuid.UUID(n2), statut)
        await retrouver(e2)
        r2 = await e2.tour("et une regina normale en plus", ajouter=[REGINA])
        assert "commande_pas_modifiable" not in raisons(r2), (statut, r2)
