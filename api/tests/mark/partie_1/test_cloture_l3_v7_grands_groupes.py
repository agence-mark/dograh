"""[.mark] Clôture du moteur, lot 3 : V-7 (décision d'Evan, D129 du 20/11 confirmée le 02/12 ; remplace RE-5). Plus de refus « groupe trop grand ».

Règle (``20-decisions-restaurant.md`` F41, ``99-a-valider.md`` V-7) : un grand groupe (plus que le seuil réglé, ``couverts_max_groupe``) est traité comme les autres.
- il y a la place : l'agent réserve ;
- pas de place : transfert au numéro réglé (``numero_transfert``) ; sans transfert possible, un message à l'équipe ;
- réglage « passer d'abord par une personne » (ÉTEINT par défaut) : transfert d'abord ; personne ne répond : l'agent REPREND l'appel et prend la réservation.

Client « Une table pour quatorze samedi soir. » : place libre, Agent « C'est réservé » ; pas de place, Agent « Je vous passe le restaurant » ; réglage allumé et personne ne
décroche, Agent « Personne n'est disponible, je prends votre réservation ».

Vraie base, vraie porte (``EssaiReservation``) ; le transfert sans réponse passe par le vrai traitement du résultat d'un transfert (``CustomToolManager``).
"""

from __future__ import annotations

from unittest.mock import MagicMock

from api.db.bases_clients.restauration_reservation import creer_reservation
from api.services.equipe.transferts_humains import CLE as CLE_TRANSFERTS
from api.tests.mark.partie_1.porte_essai_reservation import EssaiReservation
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401
from api.tests.mark.test_diriger_vers_personne import _moteur
from api.tests.mark.test_restauration_reservation import SAMEDI_20H, TEL, salle  # noqa: F401

MOTS = "une table pour quatorze samedi à vingt heures au nom d'Alice"
QUATORZE = {"personnes": 14, "jour": "samedi", "heure": "vingt heures", "nom": "Alice"}
NUMERO_DU_RESTAURANT = "+33611223344"
GROUPE = {"agents_specialises": [1]}   # le réglage « un seul renvoi par appel » est allumé dans un groupe (lot 6, A7)


async def _grande_salle(salle) -> None:
    """Décor : une grande table (jusqu'à seize) et la durée d'un repas de onze à vingt personnes ; la salle d'essai ne reçoit que six personnes au plus (seuil du grand groupe : six)."""
    s = await salle.c.fetchval("SELECT id FROM mark.resto_salle WHERE site_id = $1", salle.a)
    await salle.c.execute("INSERT INTO mark.resto_table (site_id, salle_id, nom, couverts_min, couverts_max) VALUES ($1, $2, 'Grande', 1, 16)", salle.a, s)
    await salle.c.execute("INSERT INTO mark.resto_duree_groupe (site_id, couverts_min, couverts_max, duree_minutes) VALUES ($1, 11, 20, 150)", salle.a)


async def _allumer_le_passage_par_une_personne(salle) -> None:
    await salle.c.execute("UPDATE mark.resto_regle_reservation SET passer_d_abord_par_une_personne = true WHERE site_id = $1", salle.a)


def _essai(salle, monkeypatch, *, numero: str | None = NUMERO_DU_RESTAURANT) -> EssaiReservation:
    essai = EssaiReservation(salle, monkeypatch)
    essai.ctx.configurations = dict(GROUPE)
    if numero:
        essai.ctx.appel["numero_transfert"] = numero
    return essai


async def _occuper_la_grande_table(salle) -> None:
    r = await creer_reservation(salle.c, salle.a, {"debut": SAMEDI_20H, "couverts": 14, "prenom": "Avant", "telephone": "+33600000099", "appel_id": "avant"})
    assert r.statut == "ENREGISTREE", r


async def _jusqu_a_la_reservation(essai: EssaiReservation, r: dict) -> dict:
    """La relecture est posée : le « oui » du client l'enregistre."""
    assert r["question"]["type"] == "recapitulatif", r
    return await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})


# --------------------------------------------------------------------------- il y a la place : l'agent réserve (réglage éteint, par défaut)


async def test_le_reglage_passer_d_abord_par_une_personne_est_eteint_par_defaut(salle):
    assert await salle.c.fetchval("SELECT passer_d_abord_par_une_personne FROM mark.resto_regle_reservation WHERE site_id = $1", salle.a) is False


async def test_place_libre_un_grand_groupe_est_reserve_comme_les_autres(salle, monkeypatch):
    """Client « Une table pour quatorze samedi soir. », place libre : Agent « C'est réservé. » Plus aucun refus « groupe trop grand »."""
    await _grande_salle(salle)
    essai = _essai(salle, monkeypatch)
    r = await essai.tour(MOTS, **QUATORZE)
    r = await _jusqu_a_la_reservation(essai, r)
    assert r["statut"] == "ENREGISTREE" and "refus" not in r, r
    ligne = await salle.c.fetchrow("SELECT couverts, statut FROM mark.resto_reservation WHERE site_id = $1", salle.a)
    assert (ligne["couverts"], ligne["statut"]) == (14, "confirmee")


async def test_place_libre_la_lecture_des_places_d_un_grand_groupe_donne_les_horaires(salle, monkeypatch):
    await _grande_salle(salle)
    lu = await _essai(salle, monkeypatch).lecture(sujet="places_libres", jour="samedi", personnes=14)
    assert lu["statut"] == "LU" and lu["faits"]["horaires_libres"] and not lu["faits"]["complet"] and "raison" not in lu, lu


# --------------------------------------------------------------------------- pas de place : transfert au numéro réglé


async def test_pas_de_place_un_grand_groupe_est_transfere_au_numero_regle(salle, monkeypatch):
    """Client « Une table pour quatorze samedi soir. », pas de place : Agent « Je vous passe le restaurant. » (le transfert est possible : numéro réglé)."""
    await _grande_salle(salle)
    await _occuper_la_grande_table(salle)
    essai = _essai(salle, monkeypatch)
    r = await essai.tour(MOTS, **QUATORZE)
    assert r["statut"] == "PARTIEL" and r["raison"] == "grand_groupe_sans_place", r
    assert "transf" in r["a_faire"] and "restaurant" in r["a_faire"] and "message" not in r["a_faire"], r["a_faire"]
    assert not r["faits"].get("horaires_libres"), r   # le restaurant décide : pas d'horaires proposés à un grand groupe
    assert await essai.nombre_de_reservations() == 1   # seule celle d'avant


async def test_pas_de_place_et_pas_de_numero_regle_un_message_a_l_equipe(salle, monkeypatch):
    """Sans numéro de transfert réglé, le transfert est impossible (P7, R-3) : l'agent le dit et propose de laisser un message à l'équipe."""
    await _grande_salle(salle)
    await _occuper_la_grande_table(salle)
    essai = _essai(salle, monkeypatch, numero=None)
    r = await essai.tour(MOTS, **QUATORZE)
    assert r["raison"] == "grand_groupe_sans_place" and "message" in r["a_faire"] and "transf" not in r["a_faire"], r
    assert await essai.nombre_de_reservations() == 1


async def test_pas_de_place_la_lecture_des_places_d_un_grand_groupe_dit_le_transfert(salle, monkeypatch):
    await _grande_salle(salle)
    await _occuper_la_grande_table(salle)
    lu = await _essai(salle, monkeypatch).lecture(sujet="places_libres", jour="samedi", personnes=14)
    assert lu["raison"] == "grand_groupe_sans_place" and "restaurant" in lu["a_faire"] and not lu["faits"].get("horaires_libres"), lu


async def test_temoin_un_groupe_ordinaire_sans_place_garde_ses_propositions(salle, monkeypatch):
    """Sous le seuil (six), rien ne change : « complet » et les horaires libres."""
    for i, tel in enumerate(("+33600000001", "+33600000002", "+33600000003", "+33600000004")):
        await creer_reservation(salle.c, salle.a, {"debut": SAMEDI_20H, "couverts": (2, 2, 4, 6)[i], "prenom": "Avant", "telephone": tel, "appel_id": f"a{i}"})
    essai = _essai(salle, monkeypatch)
    r = await essai.tour("une table pour quatre samedi à vingt heures au nom d'Alice", personnes=4, jour="samedi", heure="vingt heures", nom="Alice")
    assert r["raison"] == "complet_a_cette_heure" and r["faits"].get("horaires_libres"), r


# --------------------------------------------------------------------------- réglage allumé : transfert d'abord


async def test_reglage_allume_un_grand_groupe_passe_d_abord_par_une_personne(salle, monkeypatch):
    """Réglage allumé, place libre : Agent « Je vous passe le restaurant. » Rien n'est réservé avant le transfert."""
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    r = await essai.tour(MOTS, **QUATORZE)
    assert r["statut"] == "PARTIEL" and r["raison"] == "transfert_d_abord" and "transf" in r["a_faire"], r
    assert "question" not in r and await essai.nombre_de_reservations() == 0, r


async def test_reglage_allume_la_lecture_des_places_d_un_grand_groupe_dit_aussi_le_transfert(salle, monkeypatch):
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    lu = await _essai(salle, monkeypatch).lecture(sujet="places_libres", jour="samedi", personnes=14)
    assert lu["raison"] == "transfert_d_abord" and "transf" in lu["a_faire"] and not lu["faits"].get("horaires_libres"), lu


async def test_temoin_reglage_allume_un_groupe_ordinaire_n_est_jamais_transfere(salle, monkeypatch):
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    r = await essai.tour("une table pour quatre samedi à vingt heures au nom d'Alice", personnes=4, jour="samedi", heure="vingt heures", nom="Alice")
    assert r["question"]["type"] == "recapitulatif" and r.get("raison") is None, r


async def test_reglage_allume_sans_numero_de_transfert_l_agent_prend_la_reservation(salle, monkeypatch):
    """Personne à qui passer l'appel (aucun numéro réglé) : le réglage ne bloque pas, l'agent réserve."""
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch, numero=None)
    r = await essai.tour(MOTS, **QUATORZE)
    assert r["question"]["type"] == "recapitulatif", r


# --------------------------------------------------------------------------- ⛔ PRIORITÉ de Pierre : personne ne décroche, l'agent reprend l'appel, de bout en bout


async def _transfert_sans_reponse(essai: EssaiReservation, monkeypatch) -> None:
    """Le transfert part et personne ne décroche : le résultat que rend le fournisseur de téléphonie est traité par le VRAI gestionnaire de transfert du moteur,
    qui écrit l'issue dans la fiche de l'appel (``transferts_humains``) ; la fiche est celle de la réservation."""
    engine, gestionnaire, _ = _moteur(monkeypatch, contexte=dict(essai.ctx.appel))
    engine._gathered_context = essai.fiche_de_l_appel
    engine.reglages_appel = essai.ctx.configurations
    rendus: list = []

    async def rappel(resultat, *args, **kwargs):
        rendus.append(resultat)

    await gestionnaire._handle_transfer_result(
        {"action": "transfer_failed", "reason": "no_answer", "status": "transfer_failed", "message": "no-answer"}, MagicMock(result_callback=rappel), None)
    assert [e["issue"] for e in essai.fiche_de_l_appel[CLE_TRANSFERTS]] == ["sans_reponse"] and rendus, rendus


async def test_de_bout_en_bout_personne_ne_decroche_l_agent_reprend_l_appel_et_la_reservation_est_en_base(salle, monkeypatch):
    """Client « Une table pour quatorze samedi soir. » (réglage allumé) : Agent « Je vous passe le restaurant. » Le transfert part, personne ne décroche : Agent « Personne n'est
    disponible, je prends votre réservation : quatorze personnes samedi à vingt heures, au nom d'Alice ? » Client « Oui. » : la ligne de réservation est en base."""
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    # 1. la demande : transfert d'abord, rien n'est réservé
    r = await essai.tour(MOTS, **QUATORZE)
    assert r["raison"] == "transfert_d_abord" and await essai.nombre_de_reservations() == 0, r
    # 2. le transfert part, personne ne décroche
    await _transfert_sans_reponse(essai, monkeypatch)
    assert await essai.nombre_de_reservations() == 0
    # 3. l'agent reprend l'appel : même demande, la réservation avance (relecture)
    r = await essai.tour("personne ne répond ? alors prenez ma réservation", **QUATORZE)
    assert r["question"]["type"] == "recapitulatif" and r.get("raison") is None, r
    # Attendu changé par décision (« troisième audit des suites V-7, on simplifie », coordinateur 03/12 14 h 37) : plus de consigne de reprise annoncée (ni fait ``transfert_sans_reponse``) ;
    # l'échec est dit par l'outil de transfert, la réservation reprend comme toute demande. Vérification qui remplace : ``test_cloture_l3_v7_suites_f.py`` (bout en bout, par l'outil de transfert).
    assert "transfert_sans_reponse" not in r["faits"] and "prends toi-même" not in r["a_faire"], r
    # 4. le client confirme : la ligne est en base, le transfert n'est pas reproposé
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["statut"] == "ENREGISTREE", r
    lignes = await salle.c.fetch("SELECT couverts, prenom, statut, telephone, cree_par FROM mark.resto_reservation WHERE site_id = $1", salle.a)
    assert [(x["couverts"], x["prenom"], x["statut"], x["telephone"], x["cree_par"]) for x in lignes] == [(14, "Alice", "confirmee", TEL, "agent")]


async def test_apres_un_transfert_sans_reponse_un_grand_groupe_sans_place_n_est_pas_transfere_une_seconde_fois(salle, monkeypatch):
    """Un seul renvoi par appel : après l'échec, pas de place pour quatorze : l'agent propose un message à l'équipe, jamais un second transfert."""
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    await _occuper_la_grande_table(salle)
    essai = _essai(salle, monkeypatch)
    await essai.tour(MOTS, **QUATORZE)
    await _transfert_sans_reponse(essai, monkeypatch)
    r = await essai.tour("prenez ma réservation", **QUATORZE)
    assert r["raison"] == "grand_groupe_sans_place" and "message" in r["a_faire"] and "transf" not in r["a_faire"], r


# --------------------------------------------------------------------------- l'écran (règles de réservation de la salle)


async def test_le_reglage_se_lit_et_s_ecrit_a_l_ecran_de_la_salle(salle):
    from api.db.bases_clients import restauration_salle_ecran as ecran

    regles = (await ecran.salle_pour_l_ecran(salle.c, salle.a, 7))["regles"]
    assert regles["passer_d_abord_par_une_personne"] is False and regles["couverts_max_groupe"] == 6, regles
    await ecran.ecrire_les_creneaux(salle.c, salle.a, {"regles": {"passer_d_abord_par_une_personne": True}}, "essai")
    assert (await ecran.salle_pour_l_ecran(salle.c, salle.a, 7))["regles"]["passer_d_abord_par_une_personne"] is True
