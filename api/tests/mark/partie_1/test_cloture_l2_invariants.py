"""[.mark] Clôture du moteur, lot 2 (R-F) : un test par invariant de ``labo-agent-vocal/plans/modele-des-traitements/98-invariants.md``.

- Invariant tenu, prouvé ici : un test ``test_inv<N>_…`` qui joue un vrai scénario et appelle le contrôle de ``invariants_moteur.py``.
- Invariant tenu, déjà prouvé ailleurs : ``PREUVES`` nomme le test existant ; ``test_inventaire_…`` échoue s'il disparaît.
- Invariant « non tenu » ou « à coder » (98) : test vu rouge, marqué ``xfail(strict=True)`` avec l'écart de ``99-a-valider.md`` ; le lot 3 le rend vert et ``strict``
  oblige alors à retirer la marque.
``test_inventaire_chaque_invariant_a_son_test`` échoue si un invariant de la table n'a ni test ici ni preuve nommée.
"""

from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path

import pytest

from api.tests.mark.partie_1 import invariants_moteur as INV
from api.tests.mark.partie_1.test_p1f_correctifs_audit_final_f1_version_remplacee import _alertes_recues
from api.tests.mark.partie_1.test_p1f_lot8_a1_allergie_apres_le_oui import _enregistree, _greffier_qui_note_l_allergie
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.equipe_commun import sans_preparation_des_organisations  # noqa: F401
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401
from api.tests.mark.test_contacts_portail import seconde_base  # noqa: F401
from api.tests.mark.test_restauration_reservation import salle  # noqa: F401
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")

ICI = Path(__file__).resolve().parent
MARK = ICI.parent

# Invariants tenus et déjà prouvés par un test existant (fichier relatif à ``api/tests/mark/``, nom du test)
PREUVES: dict[str, tuple[str, str]] = {
    "INV-3": ("partie_1/test_p1f_lot2_etape.py", "test_un_panier_change_efface_la_relecture_et_l_accord"),
    "INV-5": ("partie_1/test_l06_parole.py", "test_chiffre_retenu_dans_une_phrase_libre"),
    "INV-8": ("partie_1/test_p1f_lot10b_d_prete.py", "test_prete_transfert_puis_alerte"),
    "INV-13": ("partie_1/test_p1f_correctifs_c1_inconnu.py", "test_point_7_l_allergie_d_un_autre_n_est_pas_dite_a_un_inconnu_mais_reste_sur_le_ticket"),
    "INV-14": ("partie_1/test_p1f_lot7c7a_faits_du_secours.py", "test_f7_un_allergene_inconnu_selon_le_choix_porte_options_a_confirmer"),
    "INV-21": ("partie_1/test_p1f_lot10b_c_changer.py", "test_marque_reglable_et_difference"),
    "INV-32": ("partie_1/test_cloture_b7_simultanes.py", "test_deux_reservations_pour_la_derniere_place_vu_rouge_sans_le_verrou_du_jour"),
    "INV-40": ("partie_1/test_p1f_correctifs_c1_inconnu.py", "test_temoin_le_titulaire_connait_l_allergie_de_sa_commande"),
    "INV-41": ("partie_1/test_p1f_correctifs_d2_36_rappel_seulement_avec_un_numero.py", "test_commande_en_panne_sans_aucun_numero_aucun_fait_de_rappel"),  # R-2 : la réservation ne promet plus de rappel, la preuve reste celle de la commande en panne
    "INV-42": ("test_sms.py", "test_eteint_par_defaut_aucun_sms"),
    "INV-43": ("partie_1/test_p1f_lot7c5_relance_du_modele.py", "test_c3_une_seule_relance_du_fait_par_tour_de_la_personne"),
    "INV-50": ("partie_1/test_p1f_lot7c6_phrases_du_code.py", "test_la_liste_fermee_des_phrases_du_code_est_celle_de_la_decision_du_25_11"),
    "INV-53": ("partie_1/test_p1f_lot10b_b_cloisonnement.py", "test_jamais_la_commande_d_un_autre_etablissement"),
    "INV-52": ("partie_1/test_cloture_l1_structure.py", "test_cmd6_l_age_de_l_accord_survit_a_une_alerte_defaite_dans_un_autre_processus"),  # part I8 seulement
    "INV-30": ("partie_1/test_p1f_lot7c6_relectures_de_la_reservation.py", "test_un_oui_sans_relecture_dite_ne_reserve_pas_la_relecture_se_repose"),
}


def _invariants_de_la_table() -> list[str]:
    table = ICI.parents[4] / "labo-agent-vocal" / "plans" / "modele-des-traitements" / "98-invariants.md"
    if not table.exists():
        pytest.skip("la table 98-invariants.md n'est pas à côté du fork sur ce poste")
    return sorted(set(re.findall(r"^\| (INV-\d+) \|", table.read_text(encoding="utf-8"), re.M)), key=lambda x: int(x[4:]))


def test_inventaire_chaque_invariant_a_son_test_ou_sa_preuve():
    """Un invariant de la table sans test ici ni preuve nommée fait échouer ce test ; une preuve citée qui n'existe plus aussi."""
    ici = ICI.joinpath(Path(__file__).name).read_text(encoding="utf-8")
    sans = [n for n in _invariants_de_la_table() if n not in PREUVES and not re.search(rf"def test_inv{n[4:]}[a-z]?_", ici)]
    assert not sans, f"invariants sans test ni preuve : {sans}"
    disparues = [(n, f, t) for n, (f, t) in PREUVES.items() if not re.search(rf"def {t}\(", (MARK / f).read_text(encoding="utf-8"))]
    assert not disparues, disparues


# ------------------------------------------------------------------------------------------------------------------- A. la commande

async def test_inv1_au_plus_une_commande_vivante_par_appel(essai_de):
    """Client « Oui, c'est bon. » / « Ah, mon fils est allergique aux noix. » / nouveau « oui » / l'appel finit : une seule commande vivante pour l'appel."""
    e, _ = await _enregistree(essai_de)
    _greffier_qui_note_l_allergie(e)
    await e.tour("ah, et mon fils est allergique aux noix", note_generale="allergique aux noix")
    await AC.jusqu_a_l_enregistrement(e, prenom="Léa", telephone="0612345678")
    await e.finir_l_appel()
    assert await INV.inv1_une_commande_vivante_par_appel(e.monde.c, [str(e.ctx.run_id)]) == []


async def test_inv2_une_commande_part_une_seule_fois(essai_de):
    """Client « Oui, c'est bon. » / la fin d'appel est jouée deux fois (rejeu) : la caisse reçoit la commande une fois."""
    e, _ = await _enregistree(essai_de)
    await e.finir_l_appel()
    await e.finir_l_appel()
    assert len(e.source.prise.recues) == 1 and INV.inv2_une_seule_fois_en_caisse(e.source.prise.recues) == [], e.source.prise.recues


async def test_inv4_une_annulee_ne_revit_jamais(essai_de):
    """Client « Oui, c'est bon. » / « Ah, mon fils est allergique aux noix. » / Agent relit / Client « Oui. » : aujourd'hui la ligne passe annulee → retenue (journal)."""
    e, numero = await _enregistree(essai_de)
    _greffier_qui_note_l_allergie(e)
    await e.tour("ah, et mon fils est allergique aux noix", note_generale="allergique aux noix")
    await AC.jusqu_a_l_enregistrement(e, prenom="Léa", telephone="0612345678")
    assert str(e.p["enregistree"]["numero"]) == numero
    assert await INV.inv4_une_annulee_ne_revit_jamais(e.monde.c) == []


async def test_inv4b_annuler_puis_recommander_ne_rouvre_pas_l_annulee(essai_de):
    """Client « Oui, c'est bon. » / « Annulez. » / « Oui. » / « Finalement, un gâteau aux noix. » / « Oui. » : la ligne annulée reste annulée, la nouvelle commande
    est une ligne neuve (graine 20261202, suite 7 de ``test_cloture_l2_enchainements.py``)."""
    from api.tests.mark.partie_1.test_p1f_t37_annulation_base_en_panne import _demander_l_annulation

    e, numero = await _enregistree(essai_de)
    q = await _demander_l_annulation(e)
    await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    assert await e.monde.c.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1::uuid", numero) == "annulee"  # témoin
    await e.tour("finalement, un gâteau aux noix", ajouter=[{"article": "gâteau aux noix", "quantite": 1}])
    await AC.refuser_la_proposition(e)
    await AC.jusqu_a_l_enregistrement(e, prenom="Léa", telephone="0612345678")
    assert await INV.inv4_une_annulee_ne_revit_jamais(e.monde.c) == []
    assert str(e.p["enregistree"]["numero"]) != numero


async def test_inv7_le_oui_ne_dit_jamais_envoye(essai_de):
    """Client « Oui, c'est bon. » : rien n'est encore parti en cuisine (P2) ; aucun fait rendu au modèle ne dit « envoyée »."""
    e, _ = await _enregistree(essai_de)
    assert e.source.prise.recues == [] and e.retours
    faits = [r.get("faits") or {} for r in e.retours] + [x.get("faits") or {} for r in e.retours for x in r.get("resultats") or []]
    dits = [k for f in faits for k, v in f.items() if "envoy" in k.lower() and v]
    assert dits == [], dits


# ------------------------------------------------------------------------------------------------------------------- C. le restaurant prévenu juste

async def test_inv20_jamais_alerte_pour_une_commande_jamais_recue(essai_de, monkeypatch):
    """Client « Annulez ma commande. » / « Oui. » / l'appel finit : aucune alerte (P3, CMD-1 / CMD-4 au lot 1 ; DS-1 tranché par Pierre le 02/12 : l'allergie garde son alerte)."""
    from api.tests.mark.partie_1.test_p1f_t37_annulation_base_en_panne import _demander_l_annulation

    alertes = _alertes_recues(monkeypatch)
    e, _ = await _enregistree(essai_de)
    q = await _demander_l_annulation(e)
    await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    await e.finir_l_appel()
    assert alertes == [] and await INV.inv20_jamais_alerte_pour_une_jamais_recue(e.monde.c) == [], alertes


async def test_inv22a_une_marque_par_cause_et_par_commande(essai_de):
    """Deux causes sur une commande : deux marques ; la même cause rejouée : toujours une (``resto_alerte``, CMD-9 fait au lot 1)."""
    from api.db.bases_clients import restauration_liaison as liaison_db

    e, numero = await _enregistree(essai_de)
    c, site = e.monde.c, e.monde.a
    await liaison_db.marquer_l_alerte(c, site, numero, "filet")
    await liaison_db.marquer_l_alerte(c, site, numero, "filet")
    await liaison_db.marquer_l_alerte(c, site, numero, "accord_retire")
    assert await INV.inv22a_une_alerte_par_cause_et_par_commande(c) == []
    assert await c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE numero = $1::uuid", numero) == 2


async def test_inv22b_une_alerte_par_appel_pour_les_lignes_non_accordees(essai_de, monkeypatch):
    """Client « Oui, c'est bon. » / « Ah, allergique aux noix. » / l'appel coupe, et une version d'avant de la même commande, elle aussi sans accord, reste « retenue »
    (coupure entre deux écritures) : le restaurant reçoit aujourd'hui deux alertes pour un seul appel."""
    _alertes_recues(monkeypatch)
    e, _ = await _enregistree(essai_de)
    _greffier_qui_note_l_allergie(e)
    await e.tour("ah, et mon fils est allergique aux noix", note_generale="allergique aux noix")
    await e.monde.c.execute(  # décor : une seconde ligne de l'appel, marquée par une allergie, que la fin d'appel n'a pas encore réglée
        "INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, appel_id, accord_retire_le, accord_donne_le) "
        "VALUES (gen_random_uuid(), 'X9', $1, 'emporter', 0, 'retenue', $2, now(), now())", e.monde.a, str(e.ctx.run_id))
    await e.finir_l_appel()
    assert await INV.inv22b_une_alerte_par_appel_pour_les_lignes_non_accordees(e.monde.c) == []


async def test_inv23_toute_alerte_arrive_d_abord_au_portail(essai_de, monkeypatch):
    """Client « Oui, c'est bon. » / « Ah, allergique aux noix. » / l'appel coupe : l'alerte « accord retiré » doit être lisible au portail, rattachée à l'appel."""
    _alertes_recues(monkeypatch)
    e, numero = await _enregistree(essai_de)
    _greffier_qui_note_l_allergie(e)
    await e.tour("ah, et mon fils est allergique aux noix", note_generale="allergique aux noix")
    await e.finir_l_appel()
    vue = await e.monde.c.fetchval(
        "SELECT count(*) FROM mark.resto_alerte WHERE numero = $1::uuid AND appel_id = $2", numero, str(e.ctx.run_id))
    assert vue == 1
    droits = await _proprietaire_lit(e, "SELECT count(*) FROM information_schema.role_table_grants WHERE table_schema = 'mark' AND table_name = 'resto_alerte' "
                                      "AND grantee LIKE '%portail' AND privilege_type = 'SELECT'")
    assert droits == 1


async def _proprietaire_lit(e, requete: str):
    """Décor (A-1) : les droits donnés au rôle du portail ne se lisent que par le propriétaire de la base (``information_schema`` ne montre au rôle du fork que ses propres
    droits) ; la requête est la même."""
    from api.db.bases_clients import connexion as schema

    p = await schema.connecter_proprietaire(await e.monde.c.fetchval("SELECT current_database()"))
    try:
        return await p.fetchval(requete)
    finally:
        await p.close()


# ------------------------------------------------------------------------------------------------------------------- B. l'allergie

def _greffier_qui_note(e, allergie: str) -> None:
    async def rattraper(delai: float) -> bool:
        e.fiche_de_l_appel["allergie"] = allergie
        return True

    e.ctx.rattraper = rattraper


def _secours_qui_note(vus: list[str]):
    async def secours(_org, _sujet, texte):
        vus.append(texte)
        return True

    return secours


async def test_inv10_l_allergie_qui_n_est_pas_sur_le_ticket_arrive_au_portail(essai_de):
    """Commande déjà chez la caisse / Client « Ah, allergique aux noix. » sans nouveau « oui » : l'alerte « allergie non transmise » doit être lisible au portail
    (``resto_alerte`` lue par le rôle du portail)."""
    from api.services.restauration.caisse.envoi_a_la_fin import alerter_l_allergie_de_l_appel

    vus: list[str] = []
    e, numero = await _enregistree(essai_de)
    await alerter_l_allergie_de_l_appel(e.monde.c, None, str(e.ctx.run_id), numero, "noix", _secours_qui_note(vus))
    assert vus, "témoin : l'alerte est partie par le secours"
    droits = await _proprietaire_lit(e, "SELECT count(*) FROM information_schema.role_table_grants WHERE table_schema = 'mark' AND table_name = 'resto_alerte' "
                                      "AND grantee LIKE '%portail' AND privilege_type = 'SELECT'")
    assert droits == 1


async def test_inv11_une_seconde_allergie_du_meme_appel_part_aussi(essai_de):
    """Client « Ah, allergique aux noix. » (alerte) / puis « Et au sésame aussi. » dans le même appel : chaque allergie nouvelle part ; aujourd'hui la seconde est tue."""
    from api.services.restauration.caisse.envoi_a_la_fin import alerter_l_allergie_de_l_appel

    vus: list[str] = []
    e, numero = await _enregistree(essai_de)
    await alerter_l_allergie_de_l_appel(e.monde.c, None, str(e.ctx.run_id), numero, "noix", _secours_qui_note(vus))
    assert len(vus) == 1, vus  # témoin : la première part
    await alerter_l_allergie_de_l_appel(e.monde.c, None, str(e.ctx.run_id), numero, "sésame", _secours_qui_note(vus))
    assert len(vus) == 2 and "sésame" in vus[1], vus

async def test_inv11_la_seconde_alerte_dit_la_nouvelle_et_rappelle_les_autres(essai_de):
    """Client « allergique aux noix » (alerte), puis « et au sésame aussi » : la seconde alerte dit « sésame » et rappelle « déjà signalé : noix » (DS-3, décision du 03/12)."""
    from api.services.restauration.caisse.envoi_a_la_fin import alerter_l_allergie_de_l_appel

    vus: list[str] = []
    e, numero = await _enregistree(essai_de)
    await alerter_l_allergie_de_l_appel(e.monde.c, None, str(e.ctx.run_id), numero, 'noix', _secours_qui_note(vus))
    await alerter_l_allergie_de_l_appel(e.monde.c, None, str(e.ctx.run_id), numero, 'sésame', _secours_qui_note(vus))
    assert len(vus) == 2, vus
    assert "déjà signalé" not in vus[0], vus[0]  # la première ne rappelle rien
    assert "sésame (déjà signalé : noix)" in vus[1], vus[1]


async def test_inv11_la_meme_allergie_rejouee_n_alerte_qu_une_fois(essai_de):
    """Client « allergique aux noix » : la fin de l'appel est rejouée, avec la même allergie dite autrement (« Noix ») : une seule alerte."""
    from api.services.restauration.caisse.envoi_a_la_fin import alerter_l_allergie_de_l_appel

    vus: list[str] = []
    e, numero = await _enregistree(essai_de)
    for dite in ("noix", "noix", "Noix", " noix "):
        await alerter_l_allergie_de_l_appel(e.monde.c, None, str(e.ctx.run_id), numero, dite, _secours_qui_note(vus))
    assert len(vus) == 1, vus


async def test_inv11_un_texte_qui_reunit_l_ancienne_et_la_nouvelle_ne_dit_que_la_nouvelle(essai_de):
    """Le greffier réécrit l'allergie de l'appel en la réunissant (« noix, sésame ») : l'alerte du sésame dit « sésame » seul et rappelle « noix » ; rejoué, rien de plus."""
    from api.services.restauration.caisse.envoi_a_la_fin import alerter_l_allergie_de_l_appel

    vus: list[str] = []
    e, numero = await _enregistree(essai_de)
    await alerter_l_allergie_de_l_appel(e.monde.c, None, str(e.ctx.run_id), numero, 'noix', _secours_qui_note(vus))
    for dite in ("noix, sésame", "noix, sésame", "sésame"):
        await alerter_l_allergie_de_l_appel(e.monde.c, None, str(e.ctx.run_id), numero, dite, _secours_qui_note(vus))
    assert len(vus) == 2 and "sésame (déjà signalé : noix)" in vus[1], vus


async def test_inv11_fruits_a_coque_apres_noix_est_nouvelle_selon_deja_dit(essai_de):
    """« noix » puis « fruits à coque » : ``deja_dit`` ne les tient pas pour la même allergie (mots entiers) : la seconde part (la nouveauté ne se juge qu'avec ``deja_dit``)."""
    from api.services.restauration.caisse.envoi_a_la_fin import alerter_l_allergie_de_l_appel

    vus: list[str] = []
    e, numero = await _enregistree(essai_de)
    from api.services.commande.note import deja_dit

    assert not deja_dit("fruits à coque", "noix")
    await alerter_l_allergie_de_l_appel(e.monde.c, None, str(e.ctx.run_id), numero, 'noix', _secours_qui_note(vus))
    await alerter_l_allergie_de_l_appel(e.monde.c, None, str(e.ctx.run_id), numero, 'fruits à coque', _secours_qui_note(vus))
    assert len(vus) == 2 and "fruits à coque (déjà signalé : noix)" in vus[1], vus


async def test_inv11_la_meme_allergie_d_un_autre_appel_alerte_aussi(essai_de):
    """Deux appels, la même allergie sur la même commande : chaque appel alerte (la marque reste par appel), le rappel ne cite que ce que CET appel a déjà signalé."""
    from api.services.restauration.caisse.envoi_a_la_fin import alerter_l_allergie_de_l_appel

    vus: list[str] = []
    e, numero = await _enregistree(essai_de)
    await alerter_l_allergie_de_l_appel(e.monde.c, None, str(e.ctx.run_id), numero, 'noix', _secours_qui_note(vus))
    await alerter_l_allergie_de_l_appel(e.monde.c, None, "un-autre-appel", numero, 'noix', _secours_qui_note(vus))
    assert len(vus) == 2 and "déjà signalé" not in vus[1], vus


async def test_inv12_toute_alerte_d_une_commande_a_allergie_porte_l_allergie(essai_de, monkeypatch):
    """Client « Oui, c'est bon. » / « Ah, je suis allergique au sésame. » / l'appel coupe : l'alerte « ne la saisissez pas » doit dire « sésame »."""
    alertes = _alertes_recues(monkeypatch)
    e, _ = await _enregistree(essai_de)
    _greffier_qui_note(e, "sésame")
    await e.tour("ah, et je suis allergique au sésame", note_generale="allergique au sésame")
    await e.finir_l_appel()
    assert alertes, "témoin : une alerte est partie"
    assert all("sésame" in texte for _, texte in alertes), alertes


# ------------------------------------------------------------------------------------------------------------------- C. qui reçoit quoi (suite)

async def test_inv24_mark_ne_recoit_que_ses_pannes(essai_de, monkeypatch):
    """Client « Oui, c'est bon. » / « Ah, allergique aux noix. » / l'appel coupe : l'alerte « accord retiré » est une affaire du restaurant, jamais envoyée à .mark."""
    from api.services.apres_appel import notification

    portees: list[str] = []

    async def notifier(_organisation, _sujet, _texte, *, portee: str = "tous"):
        portees.append(portee)
        return ["restaurant@essai.test"]

    monkeypatch.setattr(notification, "notifier", notifier)
    e, _ = await _enregistree(essai_de)
    _greffier_qui_note_l_allergie(e)
    await e.tour("ah, et mon fils est allergique aux noix", note_generale="allergique aux noix")
    await e.finir_l_appel()
    assert portees, "témoin : une alerte est partie"
    assert all(p == "organisation" for p in portees), portees


async def test_inv25_un_transfert_decroche_avant_la_demande_ne_la_fait_pas_taire(essai_de, monkeypatch):
    """Agent transfère au restaurant, qui décroche (il y a une heure) / plus tard, Client « Ajoutez une regina. » sur sa commande déjà prête (refus, demande notée) /
    l'appel finit : le restaurant n'a pas entendu cette demande, l'alerte part."""
    from datetime import UTC, datetime

    from api.services.equipe.transferts_humains import CLE as CLE_TRANSFERTS
    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import REGINA, retrouver
    from api.tests.mark.partie_1.test_p1f_lot10b_d_prete import NUMERO_DU_RESTAURANT, _enregistreurs, _prete

    courriels, _ = _enregistreurs(monkeypatch)
    e, _, _ = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    e.fiche_de_l_appel[CLE_TRANSFERTS] = [{"le": (datetime.now(UTC) - timedelta(hours=1)).isoformat(), "issue": "decroche", "cible": "numero:***"}]
    await retrouver(e, ajouter=[REGINA], _parole="ajoutez une regina normale")
    await e.finir_l_appel()
    assert len(courriels) == 1, courriels


async def test_inv25_un_transfert_decroche_apres_la_demande_la_fait_taire(essai_de, monkeypatch):
    """Témoin de DS-5 : Client « Ajoutez une regina. » (refus, demande notée) / Agent transfère au restaurant, qui décroche, après la demande / l'appel finit : le restaurant l'a
    entendue en direct, aucune alerte."""
    from datetime import UTC, datetime

    from api.services.equipe.transferts_humains import CLE as CLE_TRANSFERTS
    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import REGINA, retrouver
    from api.tests.mark.partie_1.test_p1f_lot10b_d_prete import NUMERO_DU_RESTAURANT, _enregistreurs, _prete

    courriels, _ = _enregistreurs(monkeypatch)
    e, _, _ = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    await retrouver(e, ajouter=[REGINA], _parole="ajoutez une regina normale")
    e.fiche_de_l_appel[CLE_TRANSFERTS] = [{"le": (datetime.now(UTC) + timedelta(minutes=1)).isoformat(), "issue": "decroche", "cible": "numero:***"}]
    await e.finir_l_appel()
    assert courriels == [], courriels


async def test_inv26_temoin_le_premier_passage_d_un_ticket_n_est_pas_marque(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    """Témoin (V-4) : l'imprimante reçoit le ticket pour la première fois : pas de « DOUBLE POSSIBLE »."""
    from api.tests.mark.equipe_commun import client_http
    from api.tests.mark.test_restauration_imprimante import _avec_imprimante
    from api.tests.mark.test_restauration_tickets import _ticket

    cas, etab, chemin = await _avec_imprimante(db_session, seconde_base)
    numero = await _ticket(cas.base_a, cas.a, etab)
    async with client_http() as c:
        r = await c.get(chemin, params={"type": "text/plain", "token": numero})
        assert r.status_code == 200 and "DOUBLE POSSIBLE" not in r.text, r.text[:200]


async def test_inv26_un_ticket_remis_en_file_sort_marque_double_possible(db_session, seconde_base, sans_preparation_des_organisations):  # noqa: F811
    """L'imprimante récupère le ticket, la confirmation se perd / 5 minutes après, il est remis en file : le second passage porte « DOUBLE POSSIBLE »."""
    from api.services.restauration.caisse import tickets as tk
    from api.tests.mark.equipe_commun import client_http
    from api.tests.mark.test_restauration_envoi_caisse import Secours
    from api.tests.mark.test_restauration_imprimante import _avec_imprimante
    from api.tests.mark.test_restauration_tickets import _ticket, _vieillir_le_ticket

    cas, etab, chemin = await _avec_imprimante(db_session, seconde_base)
    numero = await _ticket(cas.base_a, cas.a, etab)
    async with client_http() as c:
        premier = await c.get(chemin, params={"type": "text/plain", "token": numero})
        assert "DOUBLE POSSIBLE" not in premier.text  # témoin : le premier passage n'est pas marqué
        await _vieillir_le_ticket(cas.base_a, numero, 5)
        assert (await tk.surveiller_les_tickets(None, bases=[(cas.a, cas.base_a)], secours=Secours()))[str(cas.a)]["remis_en_file"] == 1
        second = await c.get(chemin, params={"type": "text/plain", "token": numero})
        assert "DOUBLE POSSIBLE" in second.text, second.text[:300]


def _commande_de_ticket():
    return {"numero": "E12", "numero_court": "E12", "mode": "emporter", "total": 1000, "lignes": [], "paiement": {}}


def test_inv26_la_mention_double_possible_tient_sur_une_ligne_en_largeur_normale_texte_et_balisage():
    """V-4 (decisions-du-coordinateur, 03/12 02 h 02) : l'imprimante redemande le ticket E12 : le second papier porte, sur UNE ligne, « DOUBLE POSSIBLE, VÉRIFIER »
    (25 signes, majuscules, largeur normale), en texte simple comme en balisage Star."""
    from api.services.restauration.caisse.prises import ticket as t

    mention = "DOUBLE POSSIBLE, VÉRIFIER"
    assert len(mention) == 25 <= t.LARGEUR
    texte = t.rendre(_commande_de_ticket(), t.MEDIA_TEXTE, double_possible=True).decode("utf-8").splitlines()
    assert texte.count(mention) == 1 and not any("DOUBLE" in x and x != mention for x in texte), texte
    balisage = t.rendre(_commande_de_ticket(), t.MEDIA_MARKUP, double_possible=True).decode("utf-8").splitlines()
    lignes = [x for x in balisage if "DOUBLE" in x or "VÉRIFIER" in x or "érifier" in x]
    assert len(lignes) == 1, lignes
    assert "magnify" not in lignes[0] and mention in lignes[0] and "vérifier" not in lignes[0], lignes[0]


# ------------------------------------------------------------------------------------------------------------------- D. la réservation

async def test_inv31_une_reservation_vivante_par_appel_une_nouvelle_apres_annulation(salle, monkeypatch):  # noqa: F811
    """Client réserve samedi pour quatre / « J'annule. » / « Oui. » / « Plutôt dimanche pour deux, au nom de Bob. » / « Oui. » : une seconde réservation est prise,
    une seule vivante."""
    from api.tests.mark.partie_1.porte_essai_reservation import EssaiReservation
    from api.tests.mark.partie_1.test_l07_reservation import MOTS

    essai = EssaiReservation(salle, monkeypatch)
    r = await essai.tour(MOTS, personnes=4, jour="samedi", heure="vingt heures", nom="Alice")
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    r = await essai.tour("j'annule", annuler_une_reservation_enregistree=True)
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["statut"] == "ANNULEE", r
    r = await essai.tour("et plutôt dimanche à vingt heures pour deux au nom de Bob", personnes=2, jour="dimanche", heure="vingt heures", nom="Bob")
    if (r.get("question") or {}).get("id"):
        r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert await essai.nombre_de_reservations() == 2, r
    assert await INV.inv31_une_reservation_vivante_par_appel(salle.c) == []


async def test_inv31b_une_reservation_d_un_autre_appel_annulee_ici_une_nouvelle_se_prend(salle, monkeypatch):  # noqa: F811
    """R-2 étendu (décision du coordinateur 02/12 21 h 15) : Client « J'annule ma réservation de samedi (prise hier). » / « Oui. » / « Plutôt dimanche pour deux, au nom de Bob. » / « Oui. » :
    la réservation de dimanche est prise, une seule vivante par appel."""
    from api.db.bases_clients.restauration_reservation import creer_reservation
    from api.tests.mark.partie_1.porte_essai_reservation import EssaiReservation
    from api.tests.mark.test_restauration_reservation import demande

    ancienne = (await creer_reservation(salle.c, salle.a, demande(appel_id="hier"))).faits["numero"]
    essai = EssaiReservation(salle, monkeypatch)
    await essai.tour("ma réservation de samedi", retrouver_une_reservation_enregistree={"nom": "Alice", "jour": "samedi"})
    assert essai.etat.get("cible") == ancienne
    r = await essai.tour("j'annule", annuler_une_reservation_enregistree=True)
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["statut"] == "ANNULEE" and await salle.c.fetchval("SELECT statut FROM mark.resto_reservation WHERE numero = $1::uuid", ancienne) == "annulee", r
    r = await essai.tour("et plutôt dimanche à vingt heures pour deux au nom de Bob", personnes=2, jour="dimanche", heure="vingt heures", nom="Bob")
    if (r.get("question") or {}).get("id"):
        r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    vivantes = await salle.c.fetch("SELECT numero FROM mark.resto_reservation WHERE statut = 'confirmee' AND prenom = 'Bob'")
    assert len(vivantes) == 1, r


@pytest.mark.parametrize("paroles, heure, dite", [
    (["et plutôt dimanche à vingt heures pour deux au nom de Bob"], "vingt heures", True),
    (["Une table dimanche à vingt heures pour deux, au nom de Bob."], "vingt heures", True),  # premier tour de l'appel
    (["à 20 h pour deux"], "20:00", True),
    (["vers vingt heures pour deux personnes"], "vingt heures", True),
    (["samedi à vingt heures", "deux personnes"], "20:00", True),  # deux paroles : « deux » de la suivante n'est pas des minutes
    (["à vingt heures trente pour deux"], "20:30", True),
    # témoins : une heure jamais dite reste refusée
    (["dimanche pour deux au nom de Bob"], "vingt heures", False),
    (["à vingt heures trente pour deux"], "20:00", False),
    (["à vingt heures pour deux"], "20:02", False),
])
def test_inv31c_l_heure_dite_avant_le_nombre_de_personnes_est_dite(paroles, heure, dite):
    """Décision de Pierre du 02/12 21 h 31 (INV-31b) : Client « Et plutôt dimanche à vingt heures pour deux au nom de Bob. » : l'heure est dite (vingt heures,
    jamais 20 h 02 lu à travers « pour ») ; une heure qu'il n'a pas dite reste refusée (barrière des valeurs dites, D57)."""
    from api.services.actions_communes.forme import valeur_dite_par_elle

    assert valeur_dite_par_elle(heure, "heure", paroles) is dite


async def test_inv31d_premier_tour_une_table_dimanche_a_vingt_heures_pour_deux(salle, monkeypatch):  # noqa: F811
    """Client « Une table dimanche à vingt heures pour deux, au nom de Bob. » / « Oui. », premier tour de l'appel (aucun « vingt heures » dit avant) :
    la réservation est prise (décision de Pierre du 02/12 21 h 31, barrière des valeurs dites)."""
    from api.tests.mark.partie_1.porte_essai_reservation import EssaiReservation

    essai = EssaiReservation(salle, monkeypatch)
    r = await essai.tour("Une table dimanche à vingt heures pour deux, au nom de Bob.", personnes=2, jour="dimanche", heure="vingt heures", nom="Bob")
    assert (r.get("question") or {}).get("id"), r
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert len(await salle.c.fetch("SELECT numero FROM mark.resto_reservation WHERE statut = 'confirmee' AND prenom = 'Bob'")) == 1, r


async def test_inv33_une_reservation_annulee_ne_revit_jamais_une_passee_est_figee(salle):  # noqa: F811
    """Le portail annule la réservation d'Alice, puis l'équipe la pointe « arrivée » : refusé, elle reste annulée. Une réservation passée ne s'annule plus."""
    from api.db.bases_clients import horloge
    from api.db.bases_clients.restauration_reservation import annuler_reservation, creer_reservation
    from api.db.bases_clients.restauration_salle_ecran import poser_le_statut
    from api.tests.mark.test_restauration_reservation import SAMEDI_20H, demande

    r = await creer_reservation(salle.c, salle.a, demande())
    numero = r.faits["numero"]
    assert (await annuler_reservation(salle.c, salle.a, numero, source="portail")).statut == "OK"
    assert await poser_le_statut(salle.c, salle.a, numero, "honoree", "equipe") is False
    assert await salle.c.fetchval("SELECT statut FROM mark.resto_reservation WHERE numero = $1::uuid", numero) == "annulee"
    assert await INV.inv33_une_reservation_annulee_ne_revit_jamais(salle.c) == []
    autre = (await creer_reservation(salle.c, salle.a, demande(appel_id="appel-2", prenom="Bob"))).faits["numero"]
    with horloge.remplacer(salle.base, SAMEDI_20H + timedelta(days=1)):
        figee = await annuler_reservation(salle.c, salle.a, autre, source="portail")
    assert figee.statut == "REFUSEE" and figee.faits.get("detail") == "passee", figee


async def test_inv34_pointer_seulement_a_partir_du_jour_de_la_reservation(salle):  # noqa: F811
    """Jeudi midi, l'équipe pointe « arrivée » la réservation de samedi soir : refusé ; samedi, accepté."""
    from api.db.bases_clients import horloge
    from api.db.bases_clients.restauration_reservation import creer_reservation
    from api.db.bases_clients.restauration_salle_ecran import poser_le_statut
    from api.tests.mark.test_restauration_reservation import SAMEDI_20H, demande

    numero = (await creer_reservation(salle.c, salle.a, demande())).faits["numero"]
    assert await poser_le_statut(salle.c, salle.a, numero, "honoree", "equipe") is False
    with horloge.remplacer(salle.base, SAMEDI_20H):
        assert await poser_le_statut(salle.c, salle.a, numero, "honoree", "equipe") is True


async def test_inv34b_pointer_le_jour_de_la_reservation_se_compte_a_l_heure_du_restaurant(salle):  # noqa: F811
    """02-reservation case 23 (passage de minuit) : samedi 0 h 30 à Paris (vendredi 23 h 30 en UTC), l'équipe pointe « absente » la réservation de samedi soir :
    accepté, c'est déjà le jour de la réservation au restaurant ; vendredi 23 h 30 à Paris : refusé."""
    from datetime import timedelta

    from api.db.bases_clients import horloge
    from api.db.bases_clients.restauration_reservation import creer_reservation
    from api.db.bases_clients.restauration_salle_ecran import poser_le_statut
    from api.tests.mark.test_restauration_reservation import SAMEDI_20H, demande

    numero = (await creer_reservation(salle.c, salle.a, demande())).faits["numero"]
    samedi_minuit_et_demie = SAMEDI_20H.replace(hour=0, minute=30)
    assert samedi_minuit_et_demie.utcoffset() and (samedi_minuit_et_demie - samedi_minuit_et_demie.utcoffset()).day == 13  # vendredi en UTC
    with horloge.remplacer(salle.base, samedi_minuit_et_demie - timedelta(hours=1)):
        assert await poser_le_statut(salle.c, salle.a, numero, "absente", "equipe") is False
    with horloge.remplacer(salle.base, samedi_minuit_et_demie):
        assert await poser_le_statut(salle.c, salle.a, numero, "absente", "equipe") is True


# ------------------------------------------------------------------------------------------------------------------- E. réglages, sens, portail, vente

async def test_inv6_une_valeur_vide_n_est_jamais_un_zero(salle):  # noqa: F811
    """Le restaurant crée une zone sans dire ses frais ni son minimum : la base doit les garder inconnus (vides), jamais 0 que l'agent dirait « gratuit »."""
    z = await salle.c.fetchrow("INSERT INTO mark.resto_zone (site_id, nom, forme, communes) VALUES ($1, 'Centre', 'communes', '{Beauvais}') RETURNING frais, minimum, delai",
                               salle.a)
    assert (z["frais"], z["minimum"], z["delai"]) == (None, None, None), dict(z)


def test_inv51_aucun_chiffre_du_metier_en_dur_la_quantite_maximale_est_un_reglage():
    """Client « Quarante pizzas. » : le plafond vient d'un réglage du restaurant, avec 20 par défaut."""
    import dataclasses

    from api.services.commande.moteur.socle import Reglages

    champs = {f.name: f.default for f in dataclasses.fields(Reglages)}
    assert champs.get("quantite_max") == 20, sorted(champs)


# INV-52 : la part I8 (une donnée = un sens) est prouvée au lot 1 (``PREUVES``). La part « une seule source d'horaires, fériés compris » (RE-2) reste À INSTRUIRE :
# le décroché et la commande lisent déjà ``lire_l_ouverture`` (une seule lecture, lot 4) ; l'écart des jours fériés n'est pas encore localisé. Son test rouge s'écrit
# au lot 3, avant la correction (R-A).


async def test_inv54_un_appel_une_ligne_au_portail_meme_apres_l_appel_eteint(monkeypatch):
    """Un appel d'un agent dont l'après-appel est éteint, une base client rattachée : l'étape « ecriture » (la ligne au portail) est jouée quand même (INV-54, RE-10)."""
    from types import SimpleNamespace

    from api.services.apres_appel import chaine
    from api.services.apres_appel.reglages import reglages_de_lagent

    async def une_base(organization_id):
        return "base_du_client"

    monkeypatch.setattr(chaine, "nom_de_la_base", une_base)  # le décor : une base est rattachée
    agent = reglages_de_lagent({})
    assert not agent.actif  # témoin : l'après-appel est éteint
    run = SimpleNamespace(gathered_context={}, initial_context={}, mode="telephone", annotations={})
    assert "ecriture" in await chaine._etapes_a_jouer(run, 1, agent)


async def test_inv55_une_proposition_de_vente_est_enregistree_pour_la_mesure(essai_de):
    """Client « Une margherita. » / Agent « Avec un Coca ? » / Client « Oui. » … « C'est tout. » / Agent « Un dessert pour finir ? » / Client « Non merci. » :
    chaque question de vente posée est tracée (``resto_vente_proposee``, une ligne par question, avec sa réponse et le montant), et la commande enregistrée y est liée
    (INV-55, F13 « toute proposition enregistrée », L4-6). Le marqueur ``xfail`` du lot 2 est retiré : le test joue le vrai scénario."""
    import json as _json

    # Règle 2, L4-7 (C12, C13) : la margherita normale de midi appelle le menu ; la Mega garde le scénario (« Avec une boisson ? » / « Oui, un Coca. ») ; à plusieurs
    # idées la question porte leurs noms : la première est la première proposée (la trace la garde dans le même ordre)
    e = await essai_de()
    await AC.a_emporter(e)
    await AC.premier_article(e, variante="Mega")
    posees: dict[str, str] = {}

    def noter_la_question() -> dict:
        from api.services.actions_communes import conversation as CONV

        q = CONV.question_de(e.p) or {}
        if q.get("type") == "proposition":
            posees[q["id"]] = (q.get("idees") or [q.get("article_propose")])[0]
        return q

    q = noter_la_question()
    assert q.get("type") == "proposition", e.retours[-1]
    await e.tour("oui, un coca", reponse={"question_id": q["id"], "sens": "accepte", "valeurs": ["Coca-Cola"]})
    await e.tour("c'est tout", c_est_tout=True)
    q = noter_la_question()
    if q.get("type") == "proposition":
        await e.tour("non merci", reponse={"question_id": q["id"], "sens": "refuse"})
    await AC.jusqu_a_l_enregistrement(e)
    lignes = await e.monde.c.fetch("SELECT famille, proposee, reponse, montant_ajoute, commande_numero, appel_id FROM mark.resto_vente_proposee WHERE site_id = $1 ORDER BY id",
                                   e.monde.a)
    assert len(lignes) == len(posees) >= 1, (posees, [dict(l) for l in lignes])  # une ligne par question posée, ni plus ni moins
    assert [_json.loads(l["proposee"])[0]["nom"] for l in lignes] == list(posees.values()), ([dict(l) for l in lignes], posees)
    assert lignes[0]["reponse"] == "oui" and lignes[0]["montant_ajoute"] > 0, dict(lignes[0])
    assert all(l["reponse"] in ("oui", "non") and l["appel_id"] == str(e.ctx.run_id) and str(l["commande_numero"]) == str(e.p["enregistree"]["numero"]) for l in lignes), \
        [dict(l) for l in lignes]


@pytest.mark.parametrize("sans_heure", ["transfert", "demande"])
async def test_inv25_une_heure_manquante_ne_fait_pas_taire_l_alerte(essai_de, monkeypatch, sans_heure):
    """DS-5, P7 (décision du coordinateur du 02/12) : Agent transfère au restaurant, qui décroche (l'heure du transfert est perdue) / Client « Ajoutez une regina. » sur sa commande
    prête (refus, demande notée) / l'appel finit : l'alerte part. Même chose si c'est l'heure de la demande qui manque : sans heure lisible des deux côtés, rien ne prouve que le
    restaurant ait entendu la demande."""
    from datetime import UTC, datetime

    from api.services.commande import contrat
    from api.services.equipe.transferts_humains import CLE as CLE_TRANSFERTS
    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import REGINA, retrouver
    from api.tests.mark.partie_1.test_p1f_lot10b_d_prete import NUMERO_DU_RESTAURANT, _enregistreurs, _prete

    courriels, _ = _enregistreurs(monkeypatch)
    e, _, _ = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    await retrouver(e, ajouter=[REGINA], _parole="ajoutez une regina normale")
    transfert = {"le": (datetime.now(UTC) + timedelta(minutes=1)).isoformat(), "issue": "decroche", "cible": "numero:***"}
    if sans_heure == "transfert":
        del transfert["le"]
    else:
        e.fiche_de_l_appel[contrat.CLE_DEMANDE_NON_REGLEE].pop("le")
    e.fiche_de_l_appel[CLE_TRANSFERTS] = [transfert]
    await e.finir_l_appel()
    assert len(courriels) == 1, courriels


async def test_inv24_temoin_une_panne_de_caisse_va_aussi_a_mark(monkeypatch):
    """Témoin de INV-24 (A-3) : Agent « envoi en caisse » / la caisse ne répond pas (5 essais) : c'est une panne de .mark, l'alerte va au restaurant ET à .mark.
    Une alerte du restaurant (« accord retiré ») ne va qu'au restaurant."""
    from api.services.apres_appel import notification
    from api.services.restauration.caisse import envoi_caisse as EC
    from api.tests.mark.partie_1.test_p1f_lot10b_d_alerte import _Connexion, _echelle, commande_d_essai

    portees: list[str] = []

    async def notifier(_organisation, _sujet, _texte, *, portee: str = "tous"):
        portees.append(portee)
        return ["quelqu-un@essai.test"]

    monkeypatch.setattr(notification, "notifier", notifier)
    _echelle(monkeypatch, commande_d_essai())
    await EC.alerter(_Connexion(), 7, 3, commande_d_essai()["numero"], EC.secours_par_defaut, "la caisse ne répond pas")
    assert portees, "témoin : une alerte est partie"
    assert "tous" in portees or "mark" in portees, portees  # .mark la reçoit (avec le restaurant ou en plus)
