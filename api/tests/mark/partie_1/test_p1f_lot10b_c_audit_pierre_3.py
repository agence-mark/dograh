"""[.mark] Tranche 10B-c, reprise 4 : le second audit de Pierre (``propositions-pierre/2026-11-30-note-audit-10b-c-2.md``), ses points 1 à 3, 5 à 11 et 13 à 16 et ses petits.

Sans modèle ni tiers : la vraie porte, la vraie base, la prise d'essai. Chaque test rejoue le scénario de la note avec de fausses données. (Les points 4 et 12 sont dans
``test_p1f_lot10b_c_audit_fable.py``.)

| Point | Test | Ce qu'il prouve |
|---|---|---|
| 1 | ``test_numero_recharge_jamais_lu_a_un_inconnu`` | retrouvée par deux données, allergie puis relecture : aucun chiffre du numéro dans un fait ou une question |
| 2 | ``test_allergie_au_rappel_puis_raccroche_alerte_une_fois`` | allergie dite au rappel, l'appel coupe sans « oui » : le restaurant est alerté une fois, avec l'allergie |
| 3, 8 | ``test_allergie_de_la_commande_reprise_ouvre_toujours_la_note`` | la note d'une commande reprise garde l'allergie en tête et la lit (``allergie_connue``) |
| 5 | ``test_panne_a_l_ecriture_jamais_commande_enregistree`` | reprise, changement, écriture qui lève : jamais ``commande_enregistree`` |
| 6 | ``test_article_offert_jamais_repris_comme_paye`` | un article offert par un code reste offert à la reprise |
| 7 | ``test_rupture_ne_bloque_que_ce_qui_est_ajoute`` | une rupture ne bloque que l'article ajouté |
| 9 | ``test_allergie_puis_annulation_puis_commande_neuve_sans_lien`` | allergie, annulation, commande neuve : aucun lien gardé |
| 10 | ``test_annulation_d_une_commande_trouvee_par_deux_donnees_remet_tout_a_zero`` | la personne retrouvée est oubliée à l'annulation |
| 11 | ``test_ancienne_annulee_chez_nous_et_dite_a_la_caisse_en_une_transaction`` | l'ancienne annulée chez nous et en caisse en une transaction |
| 13, 14 | ``test_gardez_la_dit_au_modele_que_la_commande_est_gardee / test_tete_du_ticket_dit_l_allergie_seule`` | « gardez-la » est un fait ; la tête du ticket dit l'allergie seule |
| 15, 16 | ``test_changement_de_mode_prend_le_prefixe_du_nouveau_mode`` | le mode change : la neuve prend le préfixe du nouveau mode |
| petits | ``rang, issue gardez-la, étapes de formule, origine lue, ajout après panne, heure annoncée, annulation après remise, marque jamais vide, neuve partie, prénom/commune/paiement`` | les petits rejoués et lus |
| reprise 5 | ``test_allergie_au_rappel_appel_coupe_le_filet_alerte_une_fois`` · ``test_migration_059_monte_et_descend`` | le filet alerte l'allergie dite au rappel d'un appel coupé, une fois par appel et par commande |
| reprise 5 | ``test_livraison_dite_puis_adresse_dans_la_fiche_suivante_change_le_mode`` | le mode voulu d'un changement refusé faute d'adresse est gardé pour la fiche suivante |
| reprise 5 | ``test_gardez_la_garde_au_code_les_donnees_d_un_inconnu`` · ``test_inventaire_une_seule_porte_pour_recharger_une_commande_retrouvee`` | « gardez-la » garde l'origine deux données ; un seul chemin recharge une commande retrouvée |
| reprise 5 | ``test_rang_d_une_commande_changee_deux_fois_quand_une_autre_est_passee_entre_les_versions`` | le rang de fidélité se lit à l'origine de la chaîne ``remplace`` |
| reprise 5 | ``test_note_libre_offert_n_est_pas_une_ligne_offerte`` · ``test_migration_060_monte_et_descend`` | l'article offert est une donnée de la ligne, plus un mot de la note |
| reprise 5 | ``test_annule_apres_changement_serveur_mort_la_neuve_ne_part_pas`` | le « oui » d'annulation retire l'accord de la neuve |
| reprise 5 | ``test_deux_appels_changent_la_meme_commande_une_seule_neuve_part`` · ``test_retrait_rate_puis_un_autre_changement_le_filet_retire_toute_la_chaine`` | une commande ne se remplace qu'une fois ; le filet retire toute la chaîne |
"""

from __future__ import annotations

import uuid
from typing import Any

from api.services.commande import contrat as K
from api.services.commande import etape as ETAPE
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1 import test_p1f_lot10b_b_retrouver as _retrouver
from api.tests.mark.partie_1.porte_essai import Essai
from api.tests.mark.partie_1.test_p1f_lot10b_c_audit_fable import _alertes
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import (
    REGINA,
    alertes_de_la_raison,
    dans_le_retour,
    ligne,
    lignes_de_l_appel,
    premiere_commande,
    retrouver,
    second_appel,
    un_fait,
)
import pytest
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")


base_essai, base_prete = _retrouver.base_essai, _retrouver.base_prete  # les fixtures de la base d'essai, reprises par nom


def _allergie_dite_au_rappel(e: Essai, allergie: str = "noix") -> None:
    """Le greffier note l'allergie dans la fiche de l'appel à chaque tour (``ctx.rattraper``), comme en production."""

    async def rattraper(delai: float) -> bool:
        e.fiche_de_l_appel["allergie"] = allergie
        return True

    e.ctx.rattraper = rattraper


async def _un_inconnu_retrouve_par_deux_donnees(e1: Essai, ancienne: str) -> Essai:
    commande = await ligne(e1, ancienne)
    e2 = Essai(e1.monde, e1.monkeypatch, appelant="+33699999999")
    e2.source.prise = e1.source.prise
    demande = {"telephone": "0612345678", "prenom": commande["prenom"]}
    await e2.tour(f"c'est {commande['prenom']}, mon numéro c'est le zéro six douze trente-quatre cinquante-six soixante-dix-huit", **{K.CASE_RETROUVER: demande})
    assert (e2.p.get("enregistree") or {}).get("numero") == ancienne, e2.retours[-1]
    return e2


# --------------------------------------------------------------------------- point 1


async def test_numero_recharge_jamais_lu_a_un_inconnu(essai_de):
    """Un inconnu, d'un autre téléphone, retrouve la commande par son prénom et son numéro, dit une allergie, la relecture repart / avant : « Je note le zéro six… » lu à un
    inconnu (ou ``numero_retenu_dit``) / après : le numéro rechargé est noté déjà dit et accepté, aucun chiffre dans un fait ni une question."""
    e1, ancienne, _ = await premiere_commande(essai_de)
    e2 = await _un_inconnu_retrouve_par_deux_donnees(e1, ancienne)
    _allergie_dite_au_rappel(e2)
    await e2.tour("ma fille est allergique aux noix")
    await AC.jusqu_a_l_enregistrement(e2)  # la relecture repart, son « oui », jusqu'à l'écriture de la commande changée
    tout = "".join(dans_le_retour(r) for r in e2.retours)
    for interdit in ("zéro six", "numero_retenu_dit", "612345678"):
        assert interdit not in tout.replace("0 6", "06"), (interdit, tout[-1500:])


# --------------------------------------------------------------------------- point 2


async def test_allergie_au_rappel_puis_raccroche_alerte_une_fois(essai_de, monkeypatch):
    """Client « Ma fille est allergique à l'arachide », puis il raccroche sans « oui » / avant : L12 part sans l'allergie, aucune alerte / après : L12 inchangée, le
    restaurant est alerté une fois avec l'allergie."""
    alertes = _alertes(monkeypatch)
    e1, ancienne, court = await premiere_commande(essai_de)
    statut = (await ligne(e1, ancienne))["statut"]
    e2 = await second_appel(e1)
    await retrouver(e2)
    _allergie_dite_au_rappel(e2, "arachide")
    await e2.tour("ma fille est allergique à l'arachide")
    await e2.finir_l_appel()
    assert (await ligne(e2, ancienne))["statut"] == statut and await lignes_de_l_appel(e2) == []
    assert len(alertes) == 1 and "arachide" in alertes[0][0] + alertes[0][1] and court in alertes[0][0] + alertes[0][1], alertes


# --------------------------------------------------------------------------- points 3 et 8


async def test_allergie_de_la_commande_reprise_ouvre_toujours_la_note(essai_de):
    """L12 porte « Allergie : noix ; bien cuite » ; au rappel : « Ajoutez : sans couverts » / avant : la neuve part avec « sans couverts » seul, l'allergie est perdue, et le
    code ne la connaît pas (aucun fait) / après : l'allergie ouvre la note, la note libre suit, et ``allergie_connue`` la lit."""
    e1, ancienne, _ = await premiere_commande(essai_de)
    await e1.monde.c.execute("UPDATE mark.resto_commande SET note = 'Allergie : noix ; bien cuite' WHERE numero = $1", uuid.UUID(ancienne))
    e2 = await second_appel(e1)
    await retrouver(e2)
    r = await e2.tour("et une regina, sans couverts", ajouter=[REGINA], note_generale="sans couverts")
    assert "noix" in dans_le_retour(r) and "a_confirmer_par_l_equipe" in dans_le_retour(r), r  # point 8 : l'allergie du premier appel est connue au rappel
    await AC.jusqu_a_l_enregistrement(e2)  # les faits de l'allergie sont donnés, la relecture repart, son « oui »
    await e2.finir_l_appel()
    neuve = (await lignes_de_l_appel(e2))[0]
    assert neuve["note"].startswith("Allergie : noix") and "sans couverts" in neuve["note"], neuve["note"]  # la case « note » dit la note de toute la commande : elle remplace la note libre, jamais l'allergie


# --------------------------------------------------------------------------- point 5


async def test_panne_a_l_ecriture_jamais_commande_enregistree(essai_de, monkeypatch):
    """« Mettez-en deux » sur une commande reprise, la base coupe à l'écriture / avant : l'agent reçoit « commande enregistrée » / après : l'indisponibilité."""
    from api.services.commande.moteur import changement

    e1, _, _ = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await retrouver(e2)

    async def panne(*_a: Any, **_k: Any):
        raise ConnectionError("base coupée")

    monkeypatch.setattr(changement, "enregistrer", panne)
    r = await e2.tour("et une regina en plus", ajouter=[REGINA])
    assert "commande_enregistree" not in dans_le_retour(r) and "indisponible" in dans_le_retour(r), r


# --------------------------------------------------------------------------- point 6


async def test_heure_gardee_seulement_pour_le_meme_mode(essai_de):
    """« À emporter pour 19 h », puis « en livraison finalement » : l'heure gardée ne vaut que pour le mode de la commande remplacée / avant : la livraison (fermée, ou sans
    commande planifiée) était acceptée à 19 h sans contrôle / après : refusée comme pour une commande neuve ; le même mode reste accepté."""
    from datetime import timedelta
    from zoneinfo import ZoneInfo

    from api.db.bases_clients import restauration_commande as COMMANDE_DB
    from api.db.bases_clients.restauration_commun import fuseau_de, maintenant

    e1, ancienne, _ = await premiere_commande(essai_de)
    c, site = e1.monde.c, e1.monde.a
    maintenant_ = await maintenant(c)
    heure = maintenant_ + timedelta(hours=3)
    await c.execute("UPDATE mark.resto_commande SET heure_voulue = $2, mode = 'emporter' WHERE numero = $1", uuid.UUID(ancienne), heure)
    await c.execute("UPDATE mark.resto_reglage_type SET planifiee_permise = true WHERE site_id = $1 AND type = 'emporter'", site)
    await c.execute("UPDATE mark.resto_reglage_type SET planifiee_permise = false WHERE site_id = $1 AND type = 'livraison'", site)
    remplacee = await COMMANDE_DB.commande_remplacee(c, site, ancienne)
    fuseau = ZoneInfo(await fuseau_de(c, site))
    assert await COMMANDE_DB.creneau_refuse(c, site, "emporter", heure, maintenant_, fuseau, remplacee=remplacee) is None
    assert await COMMANDE_DB.creneau_refuse(c, site, "livraison", heure, maintenant_, fuseau, remplacee=remplacee) is not None


# --------------------------------------------------------------------------- point 7


async def test_article_offert_jamais_repris_comme_paye(essai_de):
    """Deux regina, un Coca offert dès 20 € / « Ajoutez une regina » au rappel / avant : le Coca repris comme une ligne payée (+ 2 €) et un second offert / après : mêmes lignes
    et même total qu'en un seul appel, un seul Coca (offert)."""
    from api.db.bases_clients.restauration_commande import commande_complete
    from api.tests.mark.partie_1.test_p1f_lot10b_c_audit_pierre_2 import _geste, _premiere_avec_remise

    coca = "BOI-COCA-COLA-33-CL"
    e1, ancienne = await _premiere_avec_remise(
        essai_de, "casa-italia", ("OFFERT", "Coca offert", "seuil_panier", '{"minimum": 2000}', '{"offert": {"codes": ["' + coca + '"], "quantite": 1}}'),
        _geste("deux regina", ajouter=[{"article": "regina", "quantite": 2, "variante": "Normale"}]))
    avant = await commande_complete(e1.monde.c, e1.monde.a, ancienne)
    assert [(l["code_caisse"], l["quantite"]) for l in avant["lignes"]] == [("PIZ-REGINA-NORMALE", 2), (coca, 1)], avant["lignes"]
    e2 = await second_appel(e1)
    await retrouver(e2)
    assert [l["code"] for l in e2.p["lignes"]] == ["PIZ-REGINA-NORMALE"], e2.p["lignes"]  # le Coca offert n'est pas une ligne commandée
    await e2.tour("et une regina de plus", ajouter=[{"article": "regina", "quantite": 1, "variante": "Normale"}])
    neuve = await commande_complete(e2.monde.c, e2.monde.a, str((await lignes_de_l_appel(e2))[0]["numero"]))
    assert [(l["code_caisse"], l["quantite"]) for l in neuve["lignes"]] == [("PIZ-REGINA-NORMALE", 3), (coca, 1)], neuve["lignes"]
    assert neuve["total"] == 3 * 1290, neuve["total"]


# --------------------------------------------------------------------------- point 9


async def test_rupture_ne_bloque_que_ce_qui_est_ajoute(essai_de):
    """L12 porte une margherita ; elle passe en rupture avant le rappel / avant : tout changement refusé, même « ajoutez un Coca » / après : le Coca est accepté (la neuve garde la
    margherita déjà commandée), une margherita de plus est refusée."""
    from api.db.bases_clients.restauration_commun import maintenant

    e1, ancienne, _ = await premiere_commande(essai_de)
    code = (await e1.monde.c.fetchval("SELECT code_caisse FROM mark.resto_commande_ligne WHERE numero = $1 ORDER BY rang LIMIT 1", uuid.UUID(ancienne)))
    await e1.monde.c.execute("INSERT INTO mark.resto_rupture (site_id, code_caisse, disponible, debut) VALUES ($1, $2, false, $3)", e1.monde.a, code, await maintenant(e1.monde.c))
    e2 = await second_appel(e1)
    await retrouver(e2)
    reprise = e2.p["lignes"][0]
    r = await e2.tour("une margherita de plus", changer_quantite=[{"ligne": reprise["n"], "quantite": reprise["quantite"] + 1}])
    assert not await lignes_de_l_appel(e2) and "rupture" in dans_le_retour(r).lower(), r
    await e2.tour("et un coca", ajouter=[{"article": "coca", "quantite": 1}])
    neuve = await lignes_de_l_appel(e2)
    assert len(neuve) == 1, neuve
    lignes = await e2.monde.c.fetch("SELECT code_caisse, quantite FROM mark.resto_commande_ligne WHERE numero = $1 ORDER BY rang", neuve[0]["numero"])
    assert [(l["code_caisse"], l["quantite"]) for l in lignes] == [(code, reprise["quantite"]), ("BOI-COCA-COLA-33-CL", 1)], lignes


# --------------------------------------------------------------------------- point 11


async def test_allergie_puis_annulation_puis_commande_neuve_sans_lien(essai_de):
    """Client (rappel) « Ma fille est allergique aux noix. » / « Annulez-la. » / « Oui. » / puis une commande neuve / avant : le lien avec L12 survit à l'annulation, la neuve part
    « remplace L12 » / après : la neuve n'a pas de ``remplace`` ; L12 est annulée à la fin comme demandé."""
    from api.services.actions_communes import conversation as CONV
    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import CASE_ANNULER

    e1, ancienne, _ = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await retrouver(e2)
    _allergie_dite_au_rappel(e2)
    await e2.tour("ma fille est allergique aux noix")
    await e2.tour("annulez-la", **{CASE_ANNULER: True})
    q = CONV.question_de(e2.p)
    await e2.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    assert not e2.p.get("enregistree"), e2.p
    await AC.a_emporter(e2)
    await AC.premier_article(e2)
    await AC.jusqu_a_l_enregistrement(e2)
    neuve = await lignes_de_l_appel(e2)
    assert len(neuve) == 1 and neuve[0]["remplace"] is None, neuve


# --------------------------------------------------------------------------- point 10


async def test_annulation_d_une_commande_trouvee_par_deux_donnees_remet_tout_a_zero(essai_de):
    """Un inconnu retrouve L12 par son prénom et son numéro, l'annule (« oui »), puis commande / avant : la neuve porte le téléphone, l'adresse et la note du client de L12 /
    après : client, adresse, note et consigne repartent à zéro, le numéro est redemandé ; « gardez-la » recharge tout."""
    from api.services.actions_communes import conversation as CONV
    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import CASE_ANNULER

    e1, ancienne, _ = await premiere_commande(essai_de)
    await e1.monde.c.execute("UPDATE mark.resto_commande SET note = 'sans oignon', consigne_livreur = 'code 1234' WHERE numero = $1", uuid.UUID(ancienne))
    e2 = await _un_inconnu_retrouve_par_deux_donnees(e1, ancienne)
    assert e2.p["client"].get("telephone") and e2.p.get("note") == "sans oignon", e2.p
    await e2.tour("annulez-la", **{CASE_ANNULER: True})
    q = CONV.question_de(e2.p)
    await e2.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    p = e2.p
    assert not p["client"] and p["adresse"] is None and p["zone"] is None and not p.get("note") and not p.get("consigne_livreur"), p
    assert not p.get("numero_dicte_accepte") and not p.get(ETAPE.CLE_DONNEES_GARDEES_AU_CODE), p
    r = await e2.tour("non, finalement gardez-la", **{K.CASE_GARDER: True})
    assert e2.p["client"].get("telephone") and e2.p.get("note") == "sans oignon", (r, e2.p)


# --------------------------------------------------------------------------- point 13


async def test_ancienne_annulee_chez_nous_et_dite_a_la_caisse_en_une_transaction(essai_de, monkeypatch):
    """Client change sa commande ; à la fin de l'appel la neuve part, puis la base coupe entre « annulée chez nous » et « annulation à dire » / avant : L12 annulée chez nous,
    jamais dite à la caisse, le filet ne la voit plus (``anciennes_a_retirer`` écarte les annulées) : L12 et la neuve préparées / après : les deux écritures tiennent ou
    tombent ensemble ; le filet retire L12 en caisse."""
    from api.db.bases_clients import restauration_liaison as liaison_db
    from api.tests.mark.partie_1.test_p1f_lot10b_c_audit_pierre import _le_filet, _recues
    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import changer

    e1, ancienne, _ = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await changer(e2)
    vrai = liaison_db.garder_l_annulation_a_dire

    async def coupure(*_a, **_k):
        raise ConnectionError("base coupée")

    monkeypatch.setattr(liaison_db, "garder_l_annulation_a_dire", coupure)
    await e2.finir_l_appel()
    monkeypatch.setattr(liaison_db, "garder_l_annulation_a_dire", vrai)
    neuve = str((await lignes_de_l_appel(e2))[0]["numero"])
    assert len(_recues(e2, neuve)) == 1
    assert (await ligne(e2, ancienne))["statut"] != "annulee" or (await ligne(e2, ancienne))["annulation_a_dire_le"] is not None  # jamais annulée chez nous sans être à dire
    for _ in range(2):
        await _le_filet(e2)
    assert (await ligne(e2, ancienne))["statut"] == "annulee" and e2.source.prise.annulees == [ancienne]


# --------------------------------------------------------------------------- point 14

FAITS_A_DIRE = {
    "annulation_retiree": True, "annulation_deja_demandee": True, "remise_ne_s_applique_plus": ["Deux euros"], "heure_annoncee_passee": True, "changement_annule": True,
    "commande_rechargee": False,
}


def test_chaque_fait_nouveau_a_sa_consigne():
    """Les faits ajoutés en 10B-c (``annulation_retiree``, ``annulation_deja_demandee``, ``remise_ne_s_applique_plus``, ``heure_annoncee_passee``, ``changement_annule``,
    ``commande_rechargee`` faux) ont chacun leur consigne, par le mécanisme des consignes ; un fait absent n'en a pas, et ``commande_rechargee`` vrai non plus."""
    from api.services.commande.porte import consignes_des_faits
    from api.services.commande.resultat import Resultat

    for fait, valeur in FAITS_A_DIRE.items():
        consignes = consignes_des_faits([Resultat("OK", {fait: valeur}, "")])
        assert len(consignes) == 1 and consignes[0][1], (fait, consignes)
    assert consignes_des_faits([Resultat("OK", {"total": 1200, "commande_rechargee": True}, "")]) == []
    deux = consignes_des_faits([Resultat("OK", {"annulation_retiree": True}, ""), Resultat("OK", {"annulation_retiree": True, "commande_rechargee": False}, "")])
    assert len(deux) == 2, deux  # une consigne par fait, jamais deux fois la même


async def test_gardez_la_dit_au_modele_que_la_commande_est_gardee(essai_de):
    """« Annulez-la », « oui », « finalement gardez-la » : le retour porte la consigne de dire que la commande est gardée (avant : ``a_faire`` vide)."""
    from api.services.actions_communes import conversation as CONV
    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import CASE_ANNULER

    e1, _, _ = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await retrouver(e2)
    await e2.tour("annulez-la", **{CASE_ANNULER: True})
    await e2.tour("oui", reponse={"question_id": CONV.question_de(e2.p)["id"], "sens": "accepte"})
    r = await e2.tour("non, finalement gardez-la", **{K.CASE_GARDER: True})
    assert un_fait(r, "annulation_retiree") is True and "gardée" in str(r.get("a_faire")), r


# --------------------------------------------------------------------------- point 15


async def test_tete_du_ticket_dit_l_allergie_seule(essai_de):
    """Rappel, « ma fille est allergique aux noix », « oui » / avant : la tête du ticket « aucun article changé » (l'allergie est plus bas) / après : la tête dit l'allergie."""
    from api.db.bases_clients.restauration_commande import commande_complete
    from api.services.restauration.caisse.prises.modification import tete_de_la_modification

    e1, ancienne, _ = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await retrouver(e2)
    _allergie_dite_au_rappel(e2)
    await e2.tour("ma fille est allergique aux noix")
    await AC.jusqu_a_l_enregistrement(e2)
    neuve = await commande_complete(e2.monde.c, e2.monde.a, str((await lignes_de_l_appel(e2))[0]["numero"]))
    tete = tete_de_la_modification(neuve)
    assert tete and "noix" in tete and "aucun article" not in tete, tete


def test_tete_du_ticket_dit_mode_heure_adresse_et_note_de_ligne():
    """Chaque donnée changée d'une version à l'autre est dite dans la tête : le mode, l'heure, l'adresse, la note d'une ligne (jamais « aucun article changé » seul)."""
    from datetime import datetime, timezone

    from api.services.restauration.caisse.prises.modification import tete_de_la_modification

    ligne_avant = {"code_caisse": "PIZ", "nom": "Regina", "quantite": 1, "choix": [], "retires": [], "note": None}
    modification = {
        "marque": "MODIF", "mot_du_remplacement": "remplace", "aucun_article_change": "aucun article changé", "mot_du_retrait": "sans", "remplace": "E12", "fuseau": "Europe/Paris",
        "lignes_avant": [ligne_avant], "avant": {"note": None, "mode": "emporter", "heure": "19:00", "adresse": None},
    }
    base = {"modification": modification, "lignes": [dict(ligne_avant)], "note": None, "mode": "emporter", "heure_voulue": datetime(2026, 11, 30, 18, 0, tzinfo=timezone.utc),
            "adresse": None}
    assert "aucun article changé" in tete_de_la_modification(base)  # rien d'autre n'a changé
    changements = {
        "mode": {"mode": "livraison", "adresse": {"voie": "3 rue des Lilas", "commune": "Creil"}},
        "heure": {"heure_voulue": datetime(2026, 11, 30, 19, 30, tzinfo=timezone.utc)},
        "ligne": {"lignes": [{**ligne_avant, "note": "bien cuite"}]},
    }
    for nom, changement in changements.items():
        tete = tete_de_la_modification({**base, **changement})
        assert "aucun article" not in tete, (nom, tete)
    assert "livraison" in tete_de_la_modification({**base, **changements["mode"]}) and "Lilas" in tete_de_la_modification({**base, **changements["mode"]})
    assert "20:30" in tete_de_la_modification({**base, **changements["heure"]}) or "19:30" in tete_de_la_modification({**base, **changements["heure"]})
    assert "bien cuite" in tete_de_la_modification({**base, **changements["ligne"]})


# --------------------------------------------------------------------------- point 16


async def test_changement_de_mode_prend_le_prefixe_du_nouveau_mode(essai_de):
    """Réglage « numéro préfixé par le type » ; L12 était à emporter (E12) / « Finalement sur place. » / avant : la neuve garde « E12 » pour une commande sur place / après : la
    neuve est « L12 », la marque dit « remplace E12 », le modèle reçoit le nouveau numéro en fait."""
    from api.db.bases_clients.restauration_commande import commande_complete

    e1, ancienne, court = await premiere_commande(essai_de)
    c, site = e1.monde.c, e1.monde.a
    await c.execute("UPDATE mark.resto_reglage SET numero_mode = 'type' WHERE site_id = $1", site)
    await c.execute("UPDATE mark.resto_commande SET numero_court = 'E' || $2 WHERE numero = $1", uuid.UUID(ancienne), court)
    e2 = await second_appel(e1)
    await retrouver(e2)
    r = await e2.tour("finalement en livraison au 12 rue de la République à Senlis", mode_de_retrait="livraison", adresse="12 rue de la République", commune="Senlis")
    neuve = (await lignes_de_l_appel(e2))[0]
    assert neuve["numero_court"] == f"L{court}", (neuve["numero_court"], neuve["mode"], r)
    assert (await commande_complete(c, site, str(neuve["numero"])))["modification"]["remplace"] == f"E{court}"
    assert un_fait(r, "numero_court") == f"L{court}" and un_fait(r, "remplace") == f"E{court}", r


# --------------------------------------------------------------------------- petits rejoués : le rang de fidélité


async def test_rang_de_la_remplacee_quand_une_autre_commande_a_suivi(essai_de):
    """Le client passe sa dixième commande (la dixième à moitié prix), en passe une onzième PLUS TARD ; la remplacée est lue avec son rang / avant : onzième (pas de remise) /
    après : dixième."""
    from api.tests.mark.partie_1.test_p1f_lot10b_c_audit_pierre_2 import _poser_la_remise
    e1, ancienne, _ = await premiere_commande(essai_de)
    c, site = e1.monde.c, e1.monde.a
    telephone = (await ligne(e1, ancienne))["telephone"]
    await _poser_la_remise(e1, "FIDE", "Fidélité", "fidelite", '{"tous_les": 10}', '{"pourcentage": 50}')
    await c.execute("UPDATE mark.resto_client SET nb_commandes = 11 WHERE site_id = $1 AND telephone = $2", site, telephone)
    await c.execute("CREATE TEMP TABLE suivante AS SELECT * FROM mark.resto_commande WHERE numero = $1", uuid.UUID(ancienne))
    await c.execute("UPDATE suivante SET numero = gen_random_uuid(), numero_court = 'Z9', cle_doublon = NULL, remplace = NULL, cree_le = cree_le + interval '5 minutes'")
    await c.execute("INSERT INTO mark.resto_commande SELECT * FROM suivante")
    from datetime import datetime, timezone

    from api.db.bases_clients.instantane import oublier
    from api.db.bases_clients.restauration_remise import remises_applicables

    for cle in (("remises_actives", site), ("nb_commandes_du_client", site, telephone)):
        oublier(c, cle)  # la connexion de l'essai a gardé ce que le premier appel a lu ; on veut l'état de la base maintenant

    lignes_ = await remises_applicables(c, site, {"mode": "emporter", "sous_total": 1290, "lignes": [{"code_caisse": "PIZ-REGINA-NORMALE", "prix_unitaire": 1290, "quantite": 1}]}, datetime.now(timezone.utc), {"telephone": telephone, "remplace": ancienne})
    fidelite = next((r for r in lignes_ if r["nom"] == "Fidélité"), None)
    assert fidelite, lignes_
    assert fidelite["montant"], fidelite  # la remplacée est la dixième : la remise tombe, même si une onzième est passée depuis


# --------------------------------------------------------------------------- petits rejoués : l'issue après « gardez-la »


async def test_issue_annulee_retiree_par_gardez_la(essai_de):
    """« Annulez tout », « oui », puis « finalement gardez-la » / avant : l'appel finit avec l'issue « commande annulée » alors que la commande est gardée / après : l'issue posée
    par l'annulation est retirée (la commande reprise n'est ni annulée ni écrite par cet appel)."""
    from api.tests.mark.partie_1.test_p1f_lot10b_c_audit_fable import _oui
    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import CASE_ANNULER

    e1, _, _ = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await retrouver(e2)
    await e2.tour("annulez tout", **{CASE_ANNULER: True})
    await _oui(e2)
    assert e2.fiche_de_l_appel.get("call_disposition") == "commande_annulee", e2.fiche_de_l_appel.get("call_disposition")
    await e2.tour("non, finalement gardez-la", **{K.CASE_GARDER: True})
    assert e2.fiche_de_l_appel.get("call_disposition") != "commande_annulee", e2.fiche_de_l_appel.get("call_disposition")


# --------------------------------------------------------------------------- petits rejoués : les étapes d'une formule


async def test_etapes_d_une_formule_ecrites_avec_la_commande(essai_de):
    """Formule midi (nems, bo bun) enregistrée / avant : les choix de la ligne n'ont pas leur étape (« Entrée », « Plat »), la reprise ne peut pas les remettre à la bonne place /
    après : chaque choix de la formule porte l'étape qu'il remplit, lue au rappel."""
    from api.db.bases_clients.restauration_commande import commande_complete
    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import premiere_commande_de

    async def formule(e: Essai) -> None:
        await e.tour("la formule midi avec des nems", ajouter=[{"article": "formule midi", "quantite": 1, "composition": ["nems"]}])
        q = AC.question_posee(e)
        await e.tour("un bo bun", reponse={"question_id": q["id"], "valeurs": ["bo bun"]})

    e1, ancienne, _ = await premiere_commande_de(essai_de, "briques/FOR2", formule)
    complete = await commande_complete(e1.monde.c, e1.monde.a, ancienne)
    etapes = [c.get("etape") for l in complete["lignes"] if l.get("formule_id") for c in l["choix"]]
    assert len(etapes) == 2 and all(etapes) and etapes[0] != etapes[1], etapes


# --------------------------------------------------------------------------- petits rejoués : la famille de l'appel en cours


async def test_commande_d_origine_toujours_lue_quand_la_neuve_est_celle_de_cet_appel(essai_de):
    """L12 est en cuisine, cet appel en a écrit la neuve (retenue) / avant : la famille ne garde que la neuve, que la lecture écarte (c'est celle de l'appel) : L12 n'est plus
    retrouvable de cet appel / après : l'écartée n'est pas comptée, L12 reste lue."""
    from api.db.bases_clients.restauration_commande import commandes_du_jour_de_service

    e1, ancienne, court = await premiere_commande(essai_de)
    c, site = e1.monde.c, e1.monde.a
    await c.execute("CREATE TEMP TABLE neuve_de_l_appel AS SELECT * FROM mark.resto_commande WHERE numero = $1", uuid.UUID(ancienne))
    await c.execute("UPDATE neuve_de_l_appel SET numero = gen_random_uuid(), cle_doublon = NULL, remplace = $1, statut = 'retenue', appel_id = 'appel-en-cours', "
                    "envoyee_le = NULL, ref_fournisseur = NULL, cree_le = cree_le + interval '1 minute'", uuid.UUID(ancienne))
    await c.execute("INSERT INTO mark.resto_commande SELECT * FROM neuve_de_l_appel")
    vues = await commandes_du_jour_de_service(c, site, "appel-en-cours")
    assert [v["numero_court"] for v in vues] == [court], vues


# --------------------------------------------------------------------------- petits rejoués : « ajouter » après une panne au rechargement


async def test_ajout_refuse_apres_une_panne_au_rechargement(essai_de, monkeypatch):
    """La commande est trouvée mais ne se recharge pas (base coupée), puis « ajoutez une regina » sans refaire la recherche / avant : le panier vide prend l'ajout, une commande
    NEUVE s'ouvre à côté de L12 / après : l'ajout est refusé (la commande cherchée n'est pas reprise), rien n'est ouvert."""
    from api.services.restauration.source_commande import SourceClasseur

    e1, ancienne, _ = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    vraie = SourceClasseur.commande_pour_le_panier

    async def coupure(*_a, **_k):
        raise ConnectionError("base indisponible")

    monkeypatch.setattr(SourceClasseur, "commande_pour_le_panier", coupure)
    await retrouver(e2)
    monkeypatch.setattr(SourceClasseur, "commande_pour_le_panier", vraie)
    r = await e2.tour("ajoutez une regina normale", ajouter=[REGINA])
    assert not e2.p.get("lignes"), e2.p.get("lignes")
    assert any(x.get("raison") == "commande_pas_modifiable" for x in r.get("refus") or []), r


# --------------------------------------------------------------------------- petits lus : l'heure annoncée d'une commande changée


async def test_heure_annoncee_gardee_a_un_changement(essai_de):
    """« Prête dans vingt minutes », puis « et une reine en plus » / avant : la neuve recalcule son délai à partir de maintenant, le client entend une autre heure pour la même
    commande déjà en cuisine / après : l'heure annoncée est celle de la commande remplacée (tant qu'elle n'est pas passée et que le mode ne change pas)."""
    from datetime import timedelta

    from api.db.bases_clients.restauration_commun import maintenant

    e1, ancienne, _ = await premiere_commande(essai_de)
    c = e1.monde.c
    annoncee = (await maintenant(c) + timedelta(minutes=47)).replace(second=0, microsecond=0)
    await c.execute("UPDATE mark.resto_commande SET heure_annoncee = $2, heure_voulue = NULL WHERE numero = $1", uuid.UUID(ancienne), annoncee)
    e2 = await second_appel(e1)
    await retrouver(e2)
    await e2.tour("et une regina normale en plus", ajouter=[REGINA])
    neuve = (await lignes_de_l_appel(e2))[0]
    assert (await ligne(e2, str(neuve["numero"])))["heure_annoncee"] == annoncee, (await ligne(e2, str(neuve["numero"])))["heure_annoncee"]


# --------------------------------------------------------------------------- petits lus : marque posée, commande remise avant la fin de l'appel


async def test_annulation_demandee_sur_une_commande_remise_avant_la_fin_alerte(essai_de, monkeypatch):
    """« Annulez-la », « oui » (la marque est posée), puis la commande est remise au comptoir avant la fin de l'appel / avant : la fin de l'appel ne règle rien d'une commande
    finale, personne n'est prévenu que le client l'a annulée / après : le restaurant est alerté une fois (la commande est déjà partie)."""
    from api.services.restauration.caisse import envoi_a_la_fin as FIN
    from api.tests.mark.partie_1.test_p1f_lot10b_c_audit_fable import _oui
    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import CASE_ANNULER

    alertes = _alertes(monkeypatch)
    e1, ancienne, court = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await retrouver(e2)
    await e2.tour("j'annule ma commande", **{CASE_ANNULER: True})
    await _oui(e2)
    assert (await ligne(e2, ancienne))["annulation_demandee_par"] is not None
    await e2.monde.c.execute("UPDATE mark.resto_commande SET statut = 'terminee' WHERE numero = $1", uuid.UUID(ancienne))
    await e2.finir_l_appel()
    assert len(alertes_de_la_raison(alertes, FIN.RAISON_PRETE_ANNULEE, court)) == 1, alertes


# --------------------------------------------------------------------------- petits lus : la marque d'annulation sans appel


async def test_marque_d_annulation_jamais_vide(essai_de):
    """Un appel sans identifiant ne peut pas poser « annulation demandée par … » / avant : la marque est posée VIDE (« »), qu'aucune fin d'appel ni aucun filet ne règle jamais /
    après : refusée (``False``), la commande est intacte et le modèle ne dit pas « annulée »."""
    from api.db.bases_clients import restauration_liaison as liaison_db

    e1, ancienne, _ = await premiere_commande(essai_de)
    c, site = e1.monde.c, e1.monde.a
    assert await liaison_db.demander_l_annulation(c, site, ancienne, "") is False
    assert (await ligne(e1, ancienne))["annulation_demandee_par"] is None


# --------------------------------------------------------------------------- petits lus : la neuve partie, l'appel coupé, puis l'annulation


async def test_annulation_de_la_neuve_partie_marque_aussi_l_origine_pas_encore_retiree(essai_de):
    """La neuve est partie en caisse, l'appel a été coupé avant que L12 soit retirée, puis le client annule dans un autre appel / avant : la marque ne se pose que sur la neuve,
    le filet voit la neuve annulée et L12 reste en cuisine / après : la marque se pose aussi sur L12, les deux sont réglées."""
    from api.db.bases_clients import restauration_liaison as liaison_db

    e1, ancienne, _ = await premiere_commande(essai_de)
    c, site = e1.monde.c, e1.monde.a
    await c.execute("CREATE TEMP TABLE neuve_partie AS SELECT * FROM mark.resto_commande WHERE numero = $1", uuid.UUID(ancienne))
    await c.execute("UPDATE neuve_partie SET numero = gen_random_uuid(), cle_doublon = NULL, remplace = $1, statut = 'acceptee', appel_id = 'appel-coupe', tentatives = 1, "
                    "ref_fournisseur = 'REF-NEUVE', cree_le = cree_le + interval '1 minute'", uuid.UUID(ancienne))
    await c.execute("INSERT INTO mark.resto_commande SELECT * FROM neuve_partie")
    neuve = str(await c.fetchval("SELECT numero FROM mark.resto_commande WHERE site_id = $1 AND remplace = $2", site, uuid.UUID(ancienne)))
    assert await liaison_db.demander_l_annulation(c, site, neuve, "appel-suivant") is True
    assert (await ligne(e1, neuve))["annulation_demandee_par"] == "appel-suivant"
    assert (await ligne(e1, ancienne))["annulation_demandee_par"] == "appel-suivant"


# --------------------------------------------------------------------------- petits lus : prénom, commune et paiement d'une commande retrouvée par deux données


async def test_prenom_commune_et_paiement_restent_au_code_apres_deux_donnees(essai_de):
    """Un inconnu donne le numéro de téléphone et la rue de la commande (jamais le prénom) / avant : l'état donné au modèle écrit le prénom, la commune et le moyen de paiement
    de l'autre personne / après : seuls « posé » les remplace, comme le téléphone et la rue."""
    from api.services.commande import etat_pour_le_modele as ETAT

    e1, ancienne, _ = await premiere_commande(essai_de)
    await e1.monde.c.execute(
        "UPDATE mark.resto_commande SET adresse = '{\"voie\": \"12 rue des Lilas\", \"code_postal\": \"60300\", \"commune\": \"Senlis\"}'::jsonb WHERE numero = $1", uuid.UUID(ancienne))
    commande = await ligne(e1, ancienne)
    assert commande["prenom"], commande
    e2 = Essai(e1.monde, e1.monkeypatch, appelant="+33699999999")
    e2.source.prise = e1.source.prise
    await e2.tour("mon numéro c'est le zéro six douze trente-quatre cinquante-six soixante-dix-huit, au douze rue des Lilas",
                  **{K.CASE_RETROUVER: {"telephone": "0612345678", "adresse": "12 rue des Lilas"}})
    assert (e2.p.get("enregistree") or {}).get("numero") == ancienne, e2.retours[-1]
    vu = ETAT.texte(e2.fiche_de_l_appel, e2.ctx.appel) or ""
    assert commande["prenom"] not in vu and "Senlis" not in vu and "paiement carte" not in vu and "moyen de paiement carte" not in vu, vu


# --------------------------------------------------------------------------- reprise 5 : le filet couvre l'allergie dite au rappel (point 2)


async def test_allergie_au_rappel_appel_coupe_le_filet_alerte_une_fois(essai_de, monkeypatch):
    """Client « Ma fille est allergique à l'arachide » en rappelant, puis la ligne coupe sans « oui » ET sans fin d'appel (serveur tombé) / avant : seul le crochet de fin
    d'appel savait l'alerte, le filet ne la jouait pas : personne n'est prévenu / après : le filet relit la fiche finale, L12 reste inchangée, le restaurant est alerté UNE
    fois avec l'allergie, quels que soient les passages suivants du filet, et la fin d'appel qui arrive après n'alerte pas une seconde fois."""
    from api.services.restauration.appel_et_memoire import memoire_de_l_appel as MEMOIRE
    from api.services.commande import panier as P

    alertes = _alertes(monkeypatch)
    e1, ancienne, court = await premiere_commande(essai_de)
    statut = (await ligne(e1, ancienne))["statut"]
    e2 = await second_appel(e1)
    await retrouver(e2)
    _allergie_dite_au_rappel(e2, "arachide")
    await e2.tour("ma fille est allergique à l'arachide")

    async def fiches(_organisation, _depuis):
        return [MEMOIRE.FicheFinie(appel_id=str(e2.ctx.run_id), etat=MEMOIRE.EtatDeLAppel(termine=True, au_clavier=False, commande=e2.fiche_de_l_appel[P.CLE]))]

    from api.services.restauration.caisse import rattrapage
    from api.services.restauration.caisse.prises.prise import poser_prise_de_test

    await e2.monde.c.execute("INSERT INTO mark.resto_liaison (site_id, prise) VALUES ($1, 'test') ON CONFLICT (site_id) DO NOTHING", e2.monde.a)
    poser_prise_de_test(e2.source.prise)
    try:
        for _ in range(2):
            await rattrapage.rattrapage_des_envois(bases=[(7, e2.monde.base)], fiches_aux_notes=fiches)
    finally:
        poser_prise_de_test(None)
    assert (await ligne(e2, ancienne))["statut"] == statut and await lignes_de_l_appel(e2) == []
    assert len(alertes) == 1 and "arachide" in alertes[0][0] + alertes[0][1] and court in alertes[0][0] + alertes[0][1], alertes
    await e2.finir_l_appel()  # la fin d'appel qui arrive quand même : déjà alertée, pas une seconde fois
    assert len(alertes) == 1, alertes


async def test_migration_059_monte_et_descend(base_prete):
    """La colonne des appels déjà alertés d'une allergie dite au rappel : montée, descente rejouée, remontée ; aucune commande perdue."""
    from api.db.bases_clients import connexion as schema
    from api.tests.mark.partie_1.aides_briques import descendre_jusqu_a

    colonne = "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'mark' AND table_name = 'resto_commande' AND column_name = 'allergies_alertees_par'"
    c = await schema.connecter_proprietaire(base_prete)
    try:
        await descendre_jusqu_a(c, 63)  # clôture lot 1 (décor) : la 063 a remplacé cette colonne ; on la regarde avant la 063
        assert await c.fetchval("SELECT 1 FROM mark.schema_version WHERE version = 59") == 1 and await c.fetchval(colonne) == 1
        await c.execute("INSERT INTO mark.entreprise (raison_sociale) VALUES ('E')")
        site = await c.fetchval("INSERT INTO mark.site (entreprise_id, cle, nom) SELECT id, 'a', 'A' FROM mark.entreprise LIMIT 1 RETURNING id")
        numero = uuid.uuid4()
        await c.execute("INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut) VALUES ($1, 'C1', $2, 'emporter', 1500, 'envoyee')", numero, site)
        assert await c.fetchval("SELECT allergies_alertees_par FROM mark.resto_commande WHERE numero = $1", numero) == []
        for _ in range(2):
            await descendre_jusqu_a(c, 59)
            assert await c.fetchval(colonne) == 0
        assert await c.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1", numero) == "envoyee"
        assert 59 in await schema.appliquer_migrations(c)
        await descendre_jusqu_a(c, 63)  # clôture lot 1 (décor) : la 063 a remplacé cette colonne ; on la regarde avant la 063
        assert await c.fetchval(colonne) == 1
    finally:
        await c.close()


# --------------------------------------------------------------------------- reprise 5 : le changement de mode réparti sur deux fiches


async def test_livraison_dite_puis_adresse_dans_la_fiche_suivante_change_le_mode(essai_de):
    """« Finalement en livraison. » (le modèle remplit le mode), la livraison manque d'adresse : ``changement_incomplet`` ; puis « au 12 rue de la République à Senlis » dans la fiche
    suivante, SANS rappeler le mode / avant : le mode d'avant (à emporter) est revenu, la neuve reste à emporter et la personne n'est jamais livrée / après : la neuve est en
    livraison à cette adresse et remplace L12 ; la commande d'avant n'a rien perdu entre les deux fiches."""
    e1, ancienne, _ = await premiere_commande(essai_de)
    mode_d_avant = (await ligne(e1, ancienne))["mode"]
    e2 = await second_appel(e1)
    await retrouver(e2)
    r1 = await e2.tour("finalement en livraison", mode_de_retrait="livraison")
    assert un_fait(r1, "raison") == "changement_incomplet" and un_fait(r1, "manque") == "adresse", r1
    assert await lignes_de_l_appel(e2) == [] and (await ligne(e2, ancienne))["mode"] == mode_d_avant
    await e2.tour("au 12 rue de la République à Senlis", adresse="12 rue de la République", commune="Senlis")
    neuve = (await lignes_de_l_appel(e2))[0]
    assert neuve["mode"] == "livraison" and neuve["remplace"] is not None, neuve


# --------------------------------------------------------------------------- reprise 5 : « gardez-la » recharge sans perdre l'origine « deux données »


async def test_gardez_la_garde_au_code_les_donnees_d_un_inconnu(essai_de):
    """Un inconnu retrouve la commande par deux données, dit « annulez », « oui », puis « finalement gardez-la » / avant : le rechargement ne savait plus qu'elle avait été
    trouvée par deux données : téléphone, prénom, rue, note et paiement du client écrits dans l'état du modèle / après : rien de personnel dans l'état ni dans les faits ;
    témoin, le même enchaînement par le numéro de l'appelant : les données sont visibles."""
    from api.services.commande import etat_pour_le_modele as ETAT
    from api.tests.mark.partie_1.test_p1f_lot10b_c_audit_fable import CASE_GARDER, _oui
    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import CASE_ANNULER

    e1, ancienne, _ = await premiere_commande(essai_de)
    await e1.monde.c.execute(
        "UPDATE mark.resto_commande SET note = 'digicode 4512', adresse = '{\"voie\": \"12 rue des Lilas\", \"code_postal\": \"60300\", \"commune\": \"Senlis\"}'::jsonb "
        "WHERE numero = $1", uuid.UUID(ancienne))
    commande = await ligne(e1, ancienne)

    async def enchainement(e: Essai) -> tuple[str, str]:
        await e.tour("j'annule ma commande", **{CASE_ANNULER: True})
        await _oui(e)
        r = await e.tour("non, finalement gardez-la", **{CASE_GARDER: True})
        assert (e.p.get("enregistree") or {}).get("numero") == ancienne, r
        return ETAT.texte(e.fiche_de_l_appel, e.ctx.appel) or "", dans_le_retour(r)

    inconnu = await _un_inconnu_retrouve_par_deux_donnees(e1, ancienne)
    vu, retour = await enchainement(inconnu)
    for personnel in (commande["prenom"], "Lilas", "4512", "612345678", "paiement carte"):
        assert personnel not in vu.replace(" ", "") if personnel == "612345678" else personnel not in vu, (personnel, vu)
        assert personnel not in retour, (personnel, retour)

    connu = await second_appel(e1)
    await retrouver(connu)
    vu_connu, _ = await enchainement(connu)
    assert commande["prenom"] in vu_connu and "4512" in vu_connu, vu_connu  # le témoin : par son propre numéro, les données de la commande sont lues


async def test_rang_d_une_commande_changee_deux_fois_quand_une_autre_est_passee_entre_les_versions(essai_de):
    """A est la dixième commande du client ; il en passe une onzième (X) ; puis il change A (version B), puis change B / avant : le rang se lisait par la date de la version
    changée (B, plus récente que X) : X comptée avant elle, onzième au lieu de dixième, la remise de fidélité perdue / après : le rang se lit à l'origine de la chaîne
    ``remplace`` (A) : dixième."""
    from datetime import datetime, timezone

    from api.db.bases_clients.instantane import oublier
    from api.db.bases_clients.restauration_remise import remises_applicables
    from api.tests.mark.partie_1.test_p1f_lot10b_c_audit_pierre_2 import _poser_la_remise

    e1, ancienne, _ = await premiere_commande(essai_de)
    c, site = e1.monde.c, e1.monde.a
    telephone = (await ligne(e1, ancienne))["telephone"]
    await _poser_la_remise(e1, "FIDE", "Fidélité", "fidelite", '{"tous_les": 10}', '{"pourcentage": 50}')
    await c.execute("UPDATE mark.resto_client SET nb_commandes = 11 WHERE site_id = $1 AND telephone = $2", site, telephone)
    for court, remplace, minutes in (("Z9", None, 5), ("B1", uuid.UUID(ancienne), 10)):  # X (une autre commande) puis B (la version changée de A)
        await c.execute("CREATE TEMP TABLE IF NOT EXISTS copie AS SELECT * FROM mark.resto_commande WHERE false")
        await c.execute("DELETE FROM copie")
        await c.execute("INSERT INTO copie SELECT * FROM mark.resto_commande WHERE numero = $1", uuid.UUID(ancienne))
        await c.execute("UPDATE copie SET numero = gen_random_uuid(), numero_court = $1, cle_doublon = NULL, remplace = $2, cree_le = cree_le + make_interval(mins => $3)", court, remplace, minutes)
        await c.execute("INSERT INTO mark.resto_commande SELECT * FROM copie")
    version_b = await c.fetchval("SELECT numero FROM mark.resto_commande WHERE site_id = $1 AND numero_court = 'B1'", site)
    for cle in (("remises_actives", site), ("nb_commandes_du_client", site, telephone)):
        oublier(c, cle)
    panier = {"mode": "emporter", "sous_total": 1290, "lignes": [{"code_caisse": "PIZ-REGINA-NORMALE", "prix_unitaire": 1290, "quantite": 1}]}
    lignes_ = await remises_applicables(c, site, panier, datetime.now(timezone.utc), {"telephone": telephone, "remplace": str(version_b)})
    fidelite = next((r for r in lignes_ if r["nom"] == "Fidélité"), None)
    assert fidelite and fidelite["montant"], lignes_


def test_inventaire_une_seule_porte_pour_recharger_une_commande_retrouvee():
    """Un chemin neuf ne peut plus recharger une commande retrouvée sans porter l'origine de la reprise : seule ``reprendre_la_commande_visee`` lit une commande pour le panier
    (``commande_pour_le_panier``), et chacun de ses appels dit comment la commande a été trouvée (``trouvee_par``, même ``None``), jamais par défaut."""
    import ast
    from pathlib import Path

    racine = Path(__file__).resolve().parents[3] / "services"
    lecteurs, appels_sans_origine = [], []
    for chemin in racine.rglob("*.py"):
        arbre = ast.parse(chemin.read_text(encoding="utf-8"))
        for fonction in (n for n in ast.walk(arbre) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
            for appel in (n for n in ast.walk(fonction) if isinstance(n, ast.Call)):
                nom = appel.func.attr if isinstance(appel.func, ast.Attribute) else getattr(appel.func, "id", "")
                if nom == "commande_pour_le_panier":
                    lecteurs.append(fonction.name)
                if nom == "reprendre_la_commande_visee" and "trouvee_par" not in {k.arg for k in appel.keywords}:
                    appels_sans_origine.append(f"{chemin.name}:{appel.lineno}")
    assert set(lecteurs) <= {"reprendre_la_commande_visee", "commande_pour_le_panier"}, lecteurs  # la définition de la source n'est pas un appel
    assert not appels_sans_origine, appels_sans_origine


async def test_note_libre_offert_n_est_pas_une_ligne_offerte(essai_de):
    """Le client a mis « offert » en note libre sur sa pizza (« c'est pour offrir ») / avant : la ligne était prise pour un article offert par la remise et jamais rechargée (la
    commande retrouvée perdait sa pizza) / après : l'article offert est une donnée de la ligne (``offerte``), la note libre n'y change rien : la pizza est rechargée."""
    e1, ancienne, _ = await premiere_commande(essai_de)
    await e1.monde.c.execute("UPDATE mark.resto_commande_ligne SET note = 'offert' WHERE numero = $1", uuid.UUID(ancienne))
    e2 = await second_appel(e1)
    await retrouver(e2)
    assert (e2.p.get("enregistree") or {}).get("numero") == ancienne and len(e2.p["lignes"]) == 1, e2.retours[-1]


async def test_migration_060_monte_et_descend(base_prete):
    """La colonne ``offerte`` d'une ligne : montée, les lignes à note « offert » marquées, descente rejouée, remontée ; aucune ligne perdue."""
    from api.db.bases_clients import connexion as schema
    from api.tests.mark.partie_1.aides_briques import descendre_jusqu_a

    colonne = "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'mark' AND table_name = 'resto_commande_ligne' AND column_name = 'offerte'"
    c = await schema.connecter_proprietaire(base_prete)
    try:
        assert await c.fetchval("SELECT 1 FROM mark.schema_version WHERE version = 60") == 1 and await c.fetchval(colonne) == 1
        await c.execute("INSERT INTO mark.entreprise (raison_sociale) VALUES ('E')")
        site = await c.fetchval("INSERT INTO mark.site (entreprise_id, cle, nom) SELECT id, 'a', 'A' FROM mark.entreprise LIMIT 1 RETURNING id")
        numero = uuid.uuid4()
        await c.execute("INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, dernier_essai_le) VALUES ($1, 'C1', $2, 'emporter', 1500, 'envoyee', now())", numero, site)  # décor (clôture lot 1) : l'horloge que le statut exige (063)
        await c.execute("INSERT INTO mark.resto_commande_ligne (numero, site_id, rang, code_caisse, nom, prix_unitaire, quantite) VALUES ($1, $2, 1, 'X', 'X', 100, 1)", numero, site)
        assert await c.fetchval("SELECT offerte FROM mark.resto_commande_ligne WHERE numero = $1", numero) is False
        for _ in range(2):
            await descendre_jusqu_a(c, 60)
            assert await c.fetchval(colonne) == 0
        assert await c.fetchval("SELECT count(*) FROM mark.resto_commande_ligne WHERE numero = $1", numero) == 1
        await c.execute("UPDATE mark.resto_commande_ligne SET note = 'offert' WHERE numero = $1", numero)
        assert 60 in await schema.appliquer_migrations(c) and await c.fetchval("SELECT offerte FROM mark.resto_commande_ligne WHERE numero = $1", numero) is True
    finally:
        await c.close()


# --------------------------------------------------------------------------- reprise 5 : le « oui » d'annulation ferme aussi la neuve


async def test_annule_apres_changement_serveur_mort_la_neuve_ne_part_pas(essai_de):
    """« Et une regina en plus » (la neuve N1 est écrite), « non finalement annulez tout », « oui », puis le serveur meurt avant la fiche finale / avant : le filet envoyait N1
    en cuisine (seule la racine portait la marque) / après : le « oui » retire l'accord de N1 dans la même écriture que la marque d'annulation ; le filet n'envoie rien, la racine
    est annulée, et « gardez-la » (appel vivant) rend à N1 son accord."""
    from api.tests.mark.partie_1.test_p1f_lot10b_c_audit_pierre import _le_filet, _recues, _oui
    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import CASE_ANNULER, changer

    e1, ancienne, _ = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await changer(e2)
    neuve = str((await lignes_de_l_appel(e2))[0]["numero"])
    await e2.tour("non, finalement annulez tout", **{CASE_ANNULER: True})
    await _oui(e2)
    assert (await ligne(e2, neuve))["annulee_par_le_client_le"] is not None  # (clôture lot 1, CMD-3 : la marque d'une annulation par le client a sa colonne) la neuve a perdu son accord en même temps que la racine a reçu la marque
    for _ in range(2):
        await _le_filet(e2)
    assert _recues(e2, neuve) == [], "la commande annulée est partie en cuisine"
    assert (await ligne(e2, ancienne))["statut"] == "annulee"


async def test_deux_appels_changent_la_meme_commande_une_seule_neuve_part(essai_de, monkeypatch):
    """Deux appels retrouvent la même commande L12 ; l'un ajoute une regina, l'autre une autre pizza ; les deux finissent / avant : les deux neuves étaient acceptées et reçues en
    caisse, deux tickets pour un repas / après : la base ne laisse partir qu'une neuve par commande remplacée ; l'autre est annulée, sans ticket, et le restaurant est alerté."""
    from api.tests.mark.partie_1.test_p1f_lot10b_c_audit_pierre import _recues
    alertes = _alertes(monkeypatch)
    e1, ancienne, _ = await premiere_commande(essai_de)
    e2, e3 = await second_appel(e1), await second_appel(e1)
    await retrouver(e2)
    await retrouver(e3)  # les deux ont retrouvé la même commande AVANT que l'un des deux ait fini
    await e2.tour("et une regina normale en plus", ajouter=[REGINA])
    await e3.tour("et une regina normale aussi", ajouter=[REGINA])
    await e2.finir_l_appel()
    await e3.finir_l_appel()
    neuves = [l for l in await lignes_de_l_appel(e2) + await lignes_de_l_appel(e3) if str(l["remplace"] or "") == ancienne]
    assert len(neuves) == 2, neuves
    parties = [l for l in neuves if _recues(e2, str(l["numero"]))]
    assert len(parties) == 1 and sorted(l["statut"] for l in neuves if l not in parties) == ["annulee"], [(l["statut"], len(_recues(e2, str(l["numero"])))) for l in neuves]
    assert len(alertes) == 1, alertes


async def test_retrait_rate_puis_un_autre_changement_le_filet_retire_toute_la_chaine(essai_de, monkeypatch):
    """L12 est changée en N1 ; la caisse ne répond pas au retrait de L12 ; AVANT le filet un autre appel change N1 en N2 / avant : N1 annulée, N2 partie, L12 restée en cuisine
    (l'ancienne version se prépare aussi) / après : le filet retire tout ancêtre vivant d'une neuve partie, pas seulement le dernier maillon."""
    from api.services.restauration.caisse import envoi_caisse
    from api.tests.mark.partie_1.test_p1f_lot10b_c_audit_pierre import _le_filet
    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import changer

    e1, ancienne, _ = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await changer(e2)
    vraie = envoi_caisse.retirer_l_ancienne

    async def coupure(*_a, **_k):
        return None  # le retrait de l'ancienne n'a pas eu lieu

    monkeypatch.setattr(envoi_caisse, "retirer_l_ancienne", coupure)
    await e2.finir_l_appel()
    monkeypatch.setattr(envoi_caisse, "retirer_l_ancienne", vraie)
    assert (await ligne(e2, ancienne))["statut"] not in ("annulee", "refusee"), "le retrait coupé devait laisser L12 en cuisine"
    e3 = await second_appel(e1)
    await retrouver(e3)
    await e3.tour("et une margherita normale en plus", ajouter=[REGINA])
    await e3.finir_l_appel()
    await _le_filet(e3)
    assert (await ligne(e3, ancienne))["statut"] == "annulee", (await ligne(e3, ancienne))["statut"]
