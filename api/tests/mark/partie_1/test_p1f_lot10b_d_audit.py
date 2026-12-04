"""[.mark] Tranche 10B-d, corrections de l'audit : la commande prête, l'annulation d'une prête, la commande à part, la clé des SMS d'alerte, l'alerte supprimée à tort.

Sans modèle ni tiers : la vraie porte, la vraie base, la prise d'essai (mêmes aides que ``test_p1f_lot10b_d_prete``). Le code rend des FAITS ; le modèle dit les mots.

Ex. Client « Mettez-la en livraison. » (sa commande L12 est prête) / le code refuse (``commande_pas_modifiable``) et note la demande / à la fin, le restaurant la lit.
"""

from __future__ import annotations

import ast
from datetime import UTC, datetime, timedelta
import json
import uuid
import pathlib

import pytest

from api.services.commande import contrat as K
from api.services.equipe.transferts_humains import CLE as CLE_TRANSFERTS
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import REGINA, faits, ligne, lignes_de_l_appel, raisons, retrouver
from api.tests.mark.partie_1.test_p1f_lot10b_d_prete import NUMERO_DU_RESTAURANT, _enregistreurs, _prete
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")

RACINE = pathlib.Path(__file__).resolve().parents[3]

# --------------------------------------------------------------------------- D1 : une seule liste des cases qui changent la commande

LES_8_CASES = {
    "ajouter": [REGINA], "changer_quantite": [{"ligne": 1, "quantite": 2}], "retirer_article": [1], "vider_le_panier": True,
    "mode_de_retrait": "livraison", "adresse": "12 rue des Lilas", "commune": "Beauvais", "heure": "dix-neuf heures",
}


def test_d1_les_8_cases_sont_celles_du_contrat():
    assert set(LES_8_CASES) == set(K.CASES_QUI_CHANGENT_LA_COMMANDE), K.CASES_QUI_CHANGENT_LA_COMMANDE


def test_d1_aucune_redefinition_de_la_liste_des_cases():
    """Une seule constante : celle du contrat. Aucun module ne l'assigne ailleurs (la porte l'avait redéfinie avec 3 cases)."""
    for chemin in (RACINE / "services").rglob("*.py"):
        for noeud in ast.walk(ast.parse(chemin.read_text(encoding="utf-8"))):
            cibles = noeud.targets if isinstance(noeud, ast.Assign) else [noeud.target] if isinstance(noeud, ast.AnnAssign) else []
            for cible in cibles:
                nom = cible.id if isinstance(cible, ast.Name) else getattr(cible, "attr", None)
                assert nom != "CASES_QUI_CHANGENT_LA_COMMANDE" or chemin.name == "contrat.py", chemin


PAROLES = {
    "ajouter": "ajoutez une regina normale", "changer_quantite": "mettez la ligne 1 à 2 exemplaires", "retirer_article": "retirez la ligne 1", "vider_le_panier": "videz tout",
    "mode_de_retrait": "mettez-la en livraison", "adresse": "c'est au 12 rue des Lilas", "commune": "à Beauvais", "heure": "pour dix-neuf heures",
}


@pytest.mark.parametrize("case", list(LES_8_CASES))
async def test_d1_chaque_case_sur_une_prete_est_refusee_et_notee(essai_de, monkeypatch, case):
    """Retrouvée prête (tour 1), puis (tour 2) une des 8 cases : refus ``commande_pas_modifiable``, demande notée, rien en base, aucune ligne dans le panier."""
    courriels, _ = _enregistreurs(monkeypatch)
    e, numero, _ = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    avant = await ligne(e, numero)
    await retrouver(e)
    r = await e.tour(PAROLES[case], **{case: LES_8_CASES[case]})
    assert "commande_pas_modifiable" in raisons(r), (case, r)
    assert e.fiche_de_l_appel[K.CLE_DEMANDE_NON_REGLEE]["raison"] == "prete_changement_demande", (case, e.fiche_de_l_appel)
    assert e.p["lignes"] == [] and not e.p.get("mode") and await lignes_de_l_appel(e) == [] and await ligne(e, numero) == avant, (case, e.p)
    await e.finir_l_appel()
    assert len(courriels) == 1, (case, courriels)


@pytest.mark.parametrize("case", ["mode_de_retrait", "heure"])
async def test_d1_meme_fiche_que_la_recherche(essai_de, monkeypatch, case):
    """Dans la même fiche que la recherche (E7), les cases du mode et de l'heure sont refusées ET notées aussi."""
    _enregistreurs(monkeypatch)
    e, _, _ = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    r = await retrouver(e, **{case: LES_8_CASES[case]}, _parole=PAROLES[case])
    assert faits(r, K.CASE_RETROUVER)["ou_en_est"] == "prete" and "commande_pas_modifiable" in raisons(r), r
    assert e.fiche_de_l_appel[K.CLE_DEMANDE_NON_REGLEE]["raison"] == "prete_changement_demande", e.fiche_de_l_appel


# --------------------------------------------------------------------------- D2 : annuler une prête retrouvée au tour d'avant

async def test_d2_annuler_une_prete_retrouvee_au_tour_d_avant_alerte(essai_de, monkeypatch):
    """« Où en est ma commande ? » (tour 1) puis « Annulez-la » (tour 2) : la case d'annulation est montrée, la demande est notée, l'alerte « annulation demandée » part à la fin,
    le statut ne bouge pas, et le fait rendu au modèle ne dit jamais « annulée »."""
    courriels, textos = _enregistreurs(monkeypatch)
    e, numero, court = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    avant = await ligne(e, numero)
    await retrouver(e)
    r = await e.tour("annulez-la", annuler_une_commande_enregistree=True)
    assert "commande_pas_modifiable" in raisons(r) and "case_sans_objet" not in raisons(r), r
    assert "commande_annulee" not in json.dumps(r, default=str) and '"annulee"' not in json.dumps(r, default=str), r
    assert any("prete" in json.dumps(x, default=str) for x in r["refus"] if x["raison"] == "commande_pas_modifiable"), r
    assert e.fiche_de_l_appel[K.CLE_DEMANDE_NON_REGLEE]["raison"] == "prete_annulation_demandee", e.fiche_de_l_appel
    await e.finir_l_appel()
    assert await ligne(e, numero) == avant and (await ligne(e, numero))["statut"] == "prete"
    assert (len(courriels), len(textos)) == (1, 1) and court in courriels[0][1] and "annuler" in courriels[0][1], (courriels, textos)


# --------------------------------------------------------------------------- D3 : une commande à part, et « laissez, c'est bon »

async def test_d3a_commande_a_part_apres_une_prete_retrouvee(essai_de, monkeypatch):
    """Prête retrouvée, ajout refusé ; le client accepte « une commande à part » : ``garder_la_commande`` laisse la prête telle quelle (la visée est relâchée), l'ajout ouvre une
    commande neuve par le chemin ordinaire. 2 commandes, la neuve en caisse à la fin, aucune alerte de changement."""
    courriels, textos = _enregistreurs(monkeypatch)
    e, numero, _ = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    avant = await ligne(e, numero)
    await retrouver(e)
    assert K.CASE_GARDER not in K.cases_cachees(K.vue_de_l_appel(e.fiche_de_l_appel))  # le geste est offert tant que la prête est visée
    refuse = await e.tour("une regina", ajouter=[REGINA])
    assert "commande_pas_modifiable" in raisons(refuse) and await lignes_de_l_appel(e) == [], refuse
    r = await e.tour("oui, une nouvelle commande à part à emporter, une regina normale", **{K.CASE_GARDER: True, "mode_de_retrait": "emporter", "ajouter": [REGINA]})
    assert "commande_pas_modifiable" not in raisons(r) and len(e.p["lignes"]) == 1, r
    assert K.CLE_COMMANDE_VISEE not in e.fiche_de_l_appel and K.CLE_DEMANDE_NON_REGLEE not in e.fiche_de_l_appel, e.fiche_de_l_appel
    await AC.refuser_la_proposition(e)
    await AC.jusqu_a_l_enregistrement(e)
    await e.finir_l_appel()
    assert len(e.source.prise.recues) == 2, e.source.prise.recues  # la première (envoyée par son appel) et la neuve
    assert await ligne(e, numero) == avant and len(await lignes_de_l_appel(e)) == 1
    assert (courriels, textos) == ([], [])


async def test_d3b_laissez_c_est_bon_efface_la_demande(essai_de, monkeypatch):
    """Une demande notée sur la prête, puis « laissez, c'est bon » : la demande tombe, zéro alerte."""
    courriels, textos = _enregistreurs(monkeypatch)
    e, _, _ = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    await retrouver(e, ajouter=[REGINA], _parole="ajoutez une regina normale")
    assert e.fiche_de_l_appel[K.CLE_DEMANDE_NON_REGLEE]["raison"] == "prete_changement_demande"
    await e.tour("laissez, c'est bon", **{K.CASE_GARDER: True})
    assert K.CLE_DEMANDE_NON_REGLEE not in e.fiche_de_l_appel, e.fiche_de_l_appel
    await e.finir_l_appel()
    assert (courriels, textos) == ([], [])


# --------------------------------------------------------------------------- D4 : la clé du SMS d'alerte porte l'appel (et l'allergie)

def _sms_a_cle_unique(monkeypatch) -> list[tuple[str, str]]:
    """Comme le vrai envoi : un SMS dont la clé est déjà prise n'est pas renvoyé (``DEJA_FAIT``). Rend les SMS partis ``(clé, texte)``."""
    from api.services.apres_appel import sms as sms_modele
    from api.services.restauration.envois_et_sms import sms_restauration as sms_resto

    partis: list[tuple[str, str]] = []
    prises: set[str] = set()

    async def envoyer(_organisation, _destinataire, modele, fiche, cle):
        if cle in prises:
            return sms_resto.Envoi.DEJA_FAIT
        prises.add(cle)
        partis.append((cle, sms_modele.remplir(modele, fiche)[0]))
        return sms_resto.Envoi.PARTI

    monkeypatch.setattr(sms_resto, "envoyer_un_sms", envoyer)
    return partis


async def test_d4_deux_appels_meme_commande_meme_raison_deux_sms(essai_de, monkeypatch):
    """Deux appels demandent un changement de la MÊME commande prête dans les 24 h : le restaurant reçoit deux SMS (la clé porte l'appel)."""
    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import premiere_commande, second_appel

    _enregistreurs(monkeypatch)
    partis = _sms_a_cle_unique(monkeypatch)
    e1, numero, _ = await premiere_commande(essai_de)
    await e1.monde.c.execute("UPDATE mark.resto_commande SET statut = 'prete' WHERE numero = $1", uuid.UUID(numero))
    for _ in range(2):
        e = await second_appel(e1)
        e.ctx.appel.update(numero_transfert=NUMERO_DU_RESTAURANT)
        await retrouver(e, ajouter=[REGINA], _parole="ajoutez une regina normale")
        await e.finir_l_appel()
    assert len(partis) == 2 and partis[0][0] != partis[1][0], partis


async def test_d4_meme_appel_rejoue_un_seul_sms(essai_de, monkeypatch):
    _enregistreurs(monkeypatch)
    partis = _sms_a_cle_unique(monkeypatch)
    e, _, _ = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    await retrouver(e, ajouter=[REGINA], _parole="ajoutez une regina normale")
    await e.finir_l_appel()
    await e.finir_l_appel()
    assert len(partis) == 1, partis


async def test_d4_deux_allergies_differentes_deux_sms(monkeypatch):
    """L'allergie non transmise : une seconde allergie, dite sur la même commande dans les 24 h, part aussi ; la même allergie deux fois n'envoie qu'un SMS."""
    from api.tests.mark.partie_1.test_p1f_lot10b_d_alerte import _alerter, commande_d_essai, _echelle

    vu = _echelle(monkeypatch, commande_d_essai())
    for allergie in ("arachide", "gluten", "arachide"):
        await _alerter(vu, "allergie_non_transmise", detail=allergie)
    cles = [cle for _m, _f, cle in vu["sms"]]
    assert len(cles) == 3 and len(set(cles)) == 2 and cles[0] == cles[2] != cles[1], cles


# --------------------------------------------------------------------------- D5 : l'alerte n'est tue que par un transfert vers le restaurant, et seulement une fois composée

@pytest.mark.parametrize("cible,alertes", [("numero:***", 0), ("numero:***6677", 0), (None, 0), ("personne:marie", 1), ("autre", 1)])
async def test_d5a_decroche_vers_une_autre_cible_alerte(essai_de, monkeypatch, cible, alertes):
    """Un transfert décroché vers une personne de l'équipe ne dit rien au restaurant : l'alerte part. Vers le restaurant (le numéro, ``numero:…``, ou sans cible dite comme l'outil le
    note par défaut) : le restaurant a eu la demande en direct, aucune alerte."""
    courriels, textos = _enregistreurs(monkeypatch)
    e, _, _ = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    await retrouver(e, ajouter=[REGINA], _parole="ajoutez une regina normale")
    e.fiche_de_l_appel[CLE_TRANSFERTS] = [{"le": (datetime.now(UTC) + timedelta(minutes=1)).isoformat(), "issue": "decroche", **({"cible": cible} if cible else {})}]
    await e.finir_l_appel()
    assert (len(courriels), len(textos)) == (alertes, alertes), (cible, courriels, textos)


@pytest.mark.parametrize("panne", ["lecture_de_la_commande", "envoi_du_secours"])
async def test_d5b_une_panne_avant_l_envoi_ne_consomme_pas_la_cle(essai_de, monkeypatch, panne):
    """Une erreur de base (ou d'envoi) pendant que l'alerte se compose est avalée, mais la clé « une seule fois » n'est pas prise : la fin rejouée envoie l'alerte, une seule fois."""
    from api.db.bases_clients.connexion import BaseClientIndisponible
    from api.services.restauration.caisse import demande_non_reglee as DNR
    from api.services.restauration.caisse import envoi_caisse as EC

    courriels, textos = _enregistreurs(monkeypatch)
    e, _, _ = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    await retrouver(e, ajouter=[REGINA], _parole="ajoutez une regina normale")
    e.fiche_de_l_appel[CLE_TRANSFERTS] = [{"issue": "sans_reponse"}]
    cible, nom, vrai = (DNR, "commande_complete", DNR.commande_complete) if panne == "lecture_de_la_commande" else (EC, "secours_de_la_commande", EC.secours_de_la_commande)
    restantes = [1]

    async def tombe_une_fois(*a, **k):
        if restantes:
            restantes.pop()
            raise BaseClientIndisponible("base coupée")
        return await vrai(*a, **k)

    monkeypatch.setattr(cible, nom, tombe_une_fois)
    await e.finir_l_appel()
    assert (courriels, textos) == ([], []) and not restantes, (courriels, textos)
    await e.finir_l_appel()
    assert (len(courriels), len(textos)) == (1, 1), (courriels, textos)
    await e.finir_l_appel()
    assert (len(courriels), len(textos)) == (1, 1), (courriels, textos)


# --------------------------------------------------------------------------- juste après : se raviser

async def test_retrouver_de_nouveau_ne_perd_pas_la_demande_notee_sur_la_prete(essai_de, monkeypatch):
    """Demande notée sur la prête (« ajoutez une regina »), puis « elle est bien prête ? » (la recherche rejouée) : la demande reste, l'alerte part. Seule une commande enfin
    retrouvée efface ce qui était « introuvable » ou « base en panne »."""
    courriels, textos = _enregistreurs(monkeypatch)
    e, _, _ = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    await retrouver(e, ajouter=[REGINA], _parole="ajoutez une regina normale")
    await retrouver(e, _parole="elle est bien prête ?")
    assert e.fiche_de_l_appel[K.CLE_DEMANDE_NON_REGLEE]["raison"] == "prete_changement_demande", e.fiche_de_l_appel
    await e.finir_l_appel()
    assert (len(courriels), len(textos)) == (1, 1), (courriels, textos)
