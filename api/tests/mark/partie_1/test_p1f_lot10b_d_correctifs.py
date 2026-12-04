"""[.mark] Tranche 10B-d, correctifs de l'audit de Pierre (A1, A2, A3, R1, R2) : l'alerte au restaurant d'une commande prête.

Sans modèle ni tiers : la vraie porte, la vraie base, la prise d'essai ; les courriels et les SMS sont recueillis par les enregistreurs de ``test_p1f_lot10b_d_prete``.
Le code donne les faits et bloque ; le modèle dit les mots. Une allergie dite par le client arrive toujours à la cuisine.

Ex. Client « Ajoutez des cacahuètes… ah non, laissez, mon fils est allergique aux noix. » (commande L12 prête) / à la fin : le restaurant lit « ALLERGIE noix, prévenez la cuisine ».
"""

from __future__ import annotations

from typing import Any

import pytest

from api.services.commande import contrat as K
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import REGINA, retrouver
from api.tests.mark.partie_1.test_p1f_lot10b_d_prete import NUMERO_DU_RESTAURANT, _enregistreurs, _prete
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")

# --------------------------------------------------------------------------- A1 : une allergie dite sur une commande prête part toujours


async def _prete_et_demande(essai_de) -> tuple[Any, str]:
    """Une commande prête retrouvée, avec une demande d'ajout notée (sans transfert décroché)."""
    e, _, court = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    await retrouver(e, ajouter=[REGINA], _parole="ajoutez une regina normale")
    assert e.fiche_de_l_appel[K.CLE_DEMANDE_NON_REGLEE]["raison"] == "prete_changement_demande", e.fiche_de_l_appel
    return e, court


async def test_a1_allergie_puis_laissez_part_par_courriel_et_sms(essai_de, monkeypatch):
    """« Ajoutez… ah non, laissez, mon fils est allergique aux noix » : la demande tombe (garder_la_commande), l'allergie reste : 1 courriel ET 1 SMS qui la disent."""
    courriels, textos = _enregistreurs(monkeypatch)
    e, court = await _prete_et_demande(essai_de)
    await e.tour("ah non, laissez", **{K.CASE_GARDER: True})
    assert K.CLE_DEMANDE_NON_REGLEE not in e.fiche_de_l_appel, e.fiche_de_l_appel
    e.fiche_de_l_appel["allergie"] = "noix"  # le greffier l'a notée dans la fiche de l'appel
    await e.finir_l_appel()
    assert (len(courriels), len(textos)) == (1, 1), (courriels, textos)
    assert "noix" in courriels[0][1] and court in courriels[0][1] and "noix" in textos[0] and "cuisine" in textos[0], (courriels, textos)


async def test_a1_allergie_ecrite_apres_le_dernier_appel_de_la_porte(essai_de, monkeypatch):
    """L'allergie est écrite dans la fiche APRÈS le dernier appel de la porte (le panier n'en a jamais été rempli) et la demande reste : l'alerte de la demande la porte, courriel et SMS."""
    courriels, textos = _enregistreurs(monkeypatch)
    e, court = await _prete_et_demande(essai_de)
    assert not (e.p.get("notes_du_greffier") or {}).get("allergie"), e.p
    e.fiche_de_l_appel["allergie"] = "arachide"
    await e.finir_l_appel()
    assert (len(courriels), len(textos)) == (1, 1), (courriels, textos)
    assert "arachide" in courriels[0][1] and "arachide" in textos[0], (courriels, textos)


async def test_a1_allergie_seule_sur_une_prete_est_alertee(essai_de, monkeypatch):
    """« Elle est prête ? Au fait mon fils est allergique aux noix » : aucune demande, l'allergie est alertée quand même (courriel ET SMS)."""
    courriels, textos = _enregistreurs(monkeypatch)
    e, _, court = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    await retrouver(e)
    assert K.CLE_DEMANDE_NON_REGLEE not in e.fiche_de_l_appel, e.fiche_de_l_appel
    e.fiche_de_l_appel["allergie"] = "noix"
    await e.finir_l_appel()
    assert (len(courriels), len(textos)) == (1, 1), (courriels, textos)
    assert "noix" in courriels[0][1] and court in courriels[0][1] and "noix" in textos[0], (courriels, textos)


async def test_a1_sans_allergie_une_prete_sans_demande_ne_dit_rien(essai_de, monkeypatch):
    """Garde : retrouver une prête sans allergie ni demande n'alerte personne."""
    courriels, textos = _enregistreurs(monkeypatch)
    e, _, _ = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    await retrouver(e)
    await e.finir_l_appel()
    assert (courriels, textos) == ([], [])


@pytest.mark.parametrize("avec_demande", [False, True])
async def test_a1_fin_rejouee_une_seule_alerte(essai_de, monkeypatch, avec_demande):
    """La fin rejouée (le filet, un second crochet) n'alerte pas deux fois : un courriel, un SMS, avec ou sans demande."""
    courriels, textos = _enregistreurs(monkeypatch)
    if avec_demande:
        e, _ = await _prete_et_demande(essai_de)
    else:
        e, _, _ = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
        await retrouver(e)
    e.fiche_de_l_appel["allergie"] = "noix"
    await e.finir_l_appel()
    await e.finir_l_appel()
    assert (len(courriels), len(textos)) == (1, 1), (courriels, textos)


async def test_a1_commande_a_part_l_allergie_part_avec_la_neuve_pas_sur_la_prete(essai_de, monkeypatch):
    """« Une commande à part » (``garder_la_commande`` puis des articles) : l'allergie est celle de la commande neuve, elle part avec sa note ; la prête n'est pas alertée à tort."""
    courriels, textos = _enregistreurs(monkeypatch)
    e, _ = await _prete_et_demande(essai_de)
    await e.tour("laissez, une commande à part", **{K.CASE_GARDER: True})
    e.p["lignes"] = [{"nom": "Regina", "quantite": 1}]
    e.fiche_de_l_appel["allergie"] = "noix"
    await e.finir_l_appel()
    assert (courriels, textos) == ([], [])


# --------------------------------------------------------------------------- A2 : le téléphone et la consigne d'allergie en tête du SMS, le détail en dernier (coupé à 160)

DETAIL_LONG = "\n".join(f"+ {n} tiramisu maison au café, sans cacao ni amande" for n in range(1, 6))


def _sms_rendu(modele: str, **fiche: Any) -> str:
    from api.services.apres_appel import sms as sms_modele

    return sms_modele.remplir(modele, {"numero_court": "L12", "telephone": "+33611111111", "resume": "1 Margherita", "raison": "x", "detail": DETAIL_LONG, **fiche})[0]


def test_a2_chaque_sms_de_la_table_garde_le_telephone_avec_un_detail_de_5_lignes():
    """Le SMS coupé à 160 caractères : le restaurant peut toujours rappeler (le téléphone est avant le détail), pour chaque raison de la table."""
    from api.services.restauration.caisse import envoi_caisse as EC

    for raison, entree in EC.TEXTES_D_ALERTE.items():
        texte = _sms_rendu(entree.sms)
        assert len(texte) <= 160 and "+33611111111" in texte, (raison, texte)


def test_a2_l_allergie_et_la_consigne_restent_dans_le_sms_coupe():
    """Une allergie dite : « prévenez la cuisine » et l'allergie sont dans le SMS coupé, pour l'alerte d'allergie seule et pour chaque alerte d'une prête qui la porte."""
    from api.services.restauration.caisse import envoi_caisse as EC
    from api.services.restauration.envois_et_sms import secours

    texte = _sms_rendu(EC.TEXTES_D_ALERTE["allergie_non_transmise"].sms, detail="noix, arachide")
    assert "+33611111111" in texte and "noix, arachide" in texte and "prévenez la cuisine" in texte, texte
    for raison in ("prete_changement_demande", "prete_annulation_demandee", "prete_changee", "prete_annulee"):
        modele = f"{secours.LIGNE_ALLERGIE_DU_SMS} {EC.TEXTES_D_ALERTE[raison].sms}"
        texte = _sms_rendu(modele, allergie_dite="noix")
        assert "+33611111111" in texte and "noix" in texte and "prévenez la cuisine" in texte, (raison, texte)


# --------------------------------------------------------------------------- A3 : sans numéro d'appelant, « numéro masqué » (jamais « Client - »)


async def test_a3_sans_numero_d_appelant_le_restaurant_lit_numero_masque(monkeypatch):
    """Commande sans téléphone (appel en numéro masqué) : le courriel et le SMS disent « numéro masqué », jamais « Client - » ; la raison sans commande aussi."""
    from api.services.apres_appel import sms as sms_modele
    from api.services.restauration.caisse import envoi_caisse as EC
    from api.tests.mark.partie_1.test_p1f_lot10b_d_alerte import _alerter, commande_d_essai, _echelle

    commande = commande_d_essai(client={"telephone": None})
    vu = _echelle(monkeypatch, commande)
    await _alerter(vu, "prete_annulation_demandee")
    sujet_et_corps = " ".join(vu["courriels"][0])
    assert "numéro masqué" in sujet_et_corps or "numéro masqué" in vu["courriels"][0][1], vu["courriels"]
    assert "Client -" not in vu["courriels"][0][1], vu["courriels"]
    sms = sms_modele.remplir(vu["sms"][0][0], vu["sms"][0][1])[0]
    assert "numéro masqué" in sms and "Client ." not in sms and "Client :" not in sms, sms
    _, sans_commande = EC.texte_du_secours(None, "introuvable", telephone="")
    assert "numéro masqué" in sans_commande and "Client -" not in sans_commande, sans_commande


# --------------------------------------------------------------------------- R1 : une case du panier dans la même fiche que la recherche d'une prête


@pytest.mark.parametrize("case", ["retirer_article", "changer_quantite", "vider_le_panier"])
async def test_r1_case_du_panier_dans_la_meme_fiche_que_retrouver(essai_de, monkeypatch, case):
    """« Où en est ma commande ? Et enlevez le tiramisu » dans la même fiche : la prête est retrouvée, la case est refusée (``commande_pas_modifiable``, jamais ``case_sans_objet``) et
    notée comme au tour 2 ; rien n'est changé en base ; à la fin le restaurant est alerté."""
    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import faits, ligne, lignes_de_l_appel, raisons
    from api.tests.mark.partie_1.test_p1f_lot10b_d_audit import LES_8_CASES, PAROLES

    courriels, textos = _enregistreurs(monkeypatch)
    e, numero, court = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    avant = await ligne(e, numero)
    r = await retrouver(e, **{case: LES_8_CASES[case]}, _parole=PAROLES[case])
    assert faits(r, K.CASE_RETROUVER)["ou_en_est"] == "prete", r
    assert "commande_pas_modifiable" in raisons(r) and "case_sans_objet" not in raisons(r), (case, raisons(r), r)
    assert e.fiche_de_l_appel[K.CLE_DEMANDE_NON_REGLEE]["raison"] == "prete_changement_demande", (case, e.fiche_de_l_appel)
    assert e.p["lignes"] == [] and await lignes_de_l_appel(e) == [] and await ligne(e, numero) == avant, case
    await e.finir_l_appel()
    assert (len(courriels), len(textos)) == (1, 1) and court in courriels[0][1], (case, courriels, textos)


# --------------------------------------------------------------------------- R2 : une alerte dont aucun canal n'est parti n'est pas perdue


def _canaux_en_panne(monkeypatch, *, courriel: bool, sms: bool) -> dict[str, bool]:
    """Pose, par-dessus les enregistreurs, un courriel et un SMS qui tombent SANS lever vers l'appelant (la panne est avalée plus bas) tant que ``panne[...]`` est vrai."""
    from api.services.apres_appel import notification
    from api.services.restauration.envois_et_sms import sms_restauration as sms_resto

    panne = {"courriel": courriel, "sms": sms}
    vrai_notifier, vrai_envoyer = notification.notifier, sms_resto.envoyer_un_sms

    async def notifier(organisation, sujet, texte, *, portee: str = "tous"):  # A-3 : le secours dit sa portée (décor)
        if panne["courriel"]:
            return []  # aucune adresse : rien n'est parti, sans lever (le ``notifier`` réel ne lève jamais)
        return await vrai_notifier(organisation, sujet, texte, portee=portee)

    async def envoyer(organisation, destinataire, modele, fiche, cle):
        if panne["sms"]:
            return sms_resto.Envoi.PANNE
        return await vrai_envoyer(organisation, destinataire, modele, fiche, cle)

    monkeypatch.setattr(notification, "notifier", notifier)
    monkeypatch.setattr(sms_resto, "envoyer_un_sms", envoyer)
    return panne


@pytest.mark.parametrize("par_une_demande", [True, False])
async def test_r2_les_deux_canaux_tombent_le_rejeu_alerte(essai_de, monkeypatch, par_une_demande):
    """Le SMS et le courriel tombent sans lever : l'alerte est écrite au portail, rattachée à cet appel, avec son courriel raté ; elle est partie (A-1), la fin rejouée ne la
    redit pas.
    Règle 2, décision du coordinateur du 03/12 (R-G de la fiche 6, A-1 ; 03-envoi-et-alertes § B : « parti » veut dire au moins écrite au portail) : l'ancien attendu
    (« la clé est rendue, la fin rejouée alerte : 1 courriel et 1 SMS ») est remplacé par la ligne du portail vérifiée ci-dessous et l'absence de rejeu."""
    courriels, textos = _enregistreurs(monkeypatch)
    panne = _canaux_en_panne(monkeypatch, courriel=True, sms=True)
    if par_une_demande:
        e, _ = await _prete_et_demande(essai_de)
    else:
        e, _, _ = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
        await retrouver(e)
        e.fiche_de_l_appel["allergie"] = "noix"
    await e.finir_l_appel()
    assert (courriels, textos) == ([], [])
    raison = "prete_changement_demande" if par_une_demande else "allergie_non_transmise"
    lignes = [dict(r) for r in await e.monde.c.fetch("SELECT raison, courriel, reprendre_le FROM mark.resto_alerte WHERE appel_id = $1", str(e.ctx.run_id))]
    assert lignes == [{"raison": raison, "courriel": "rate", "reprendre_le": None}], lignes  # vérification de remplacement : au portail, sur la ligne de l'appel
    panne.update(courriel=False, sms=False)
    await e.finir_l_appel()
    await e.finir_l_appel()
    assert (courriels, textos) == ([], []), (courriels, textos)  # partie au portail : la fin rejouée ne la redit pas
    assert await e.monde.c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE appel_id = $1", str(e.ctx.run_id)) == 1


@pytest.mark.parametrize("canal", ["sms", "courriel"])
async def test_r2_un_seul_canal_tombe_pas_de_doublon_au_rejeu(essai_de, monkeypatch, canal):
    """Un canal est parti, l'autre est tombé : la clé reste prise, le rejeu ne renvoie pas le canal qui est déjà parti."""
    courriels, textos = _enregistreurs(monkeypatch)
    panne = _canaux_en_panne(monkeypatch, courriel=canal == "courriel", sms=canal == "sms")
    e, _ = await _prete_et_demande(essai_de)
    await e.finir_l_appel()
    parti = (len(courriels), len(textos))
    assert parti == ((0, 1) if canal == "courriel" else (1, 0)), (courriels, textos)
    panne.update(courriel=False, sms=False)
    await e.finir_l_appel()
    assert (len(courriels), len(textos)) == parti, (courriels, textos)
