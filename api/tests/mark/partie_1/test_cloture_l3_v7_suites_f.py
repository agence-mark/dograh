"""[.mark] Clôture du moteur, lot 3 : troisième reprise des suites V-7 (« troisième audit des suites V-7 NON PRÊT (2 moyens), on simplifie », coordinateur 03/12 14 h 37).

Décision : la consigne de reprise annoncée à l'avance est RETIRÉE. Après un transfert d'abord raté, l'agent reprend avec l'outil de réservation comme pour toute demande ; c'est le retour de l'outil
qui dit quoi faire (réservation prise, heure libre la plus proche, précision à demander, rappel). UNE seule consigne par retour : quand le rappel est écrit, le refus visible dit la même chose que le
haut. Règle de Pierre : agent souple, filets oui, rails non.

- P2, P6, P7 (essais de l'auditeur) : sans numéro, sans jour, sans heure après un transfert raté : aucune promesse avant la place ; la précision se demande, puis le retour dit la suite.
- Moyen 1 : le refus visible (``refus[].a_faire``) dit la même chose que le haut quand le rappel est écrit (jamais « propose de laisser un message » à côté de « tu notes sa demande »).
- Consigne de Pierre : personne ne décroche au transfert, l'agent reprend proprement et prend la réservation (de bout en bout), sans consigne de reprise collée devant la relecture.

Client « Vingt-cinq, au nom d'Alice. » / transfert raté / Agent « Pour quel jour ? » (jamais « je prends votre réservation ») / « Samedi vingt heures. » / Agent « Je note votre demande, le
restaurant vous rappelle. »

Vraie base, vraie porte, transfert par l'outil (le gestionnaire du moteur).
"""

from __future__ import annotations

from api.services.apres_appel.rappels import CLE_RAPPEL
from api.tests.mark.partie_1.test_cloture_l3_v7_grands_groupes import (
    QUATORZE, _allumer_le_passage_par_une_personne, _essai, _grande_salle, _jusqu_a_la_reservation, _occuper_la_grande_table,
)
from api.tests.mark.partie_1.test_cloture_l3_v7_suites import MOTS_25, VINGT_CINQ, _transfert_par_l_outil
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401
from api.tests.mark.test_restauration_reservation import TEL, salle  # noqa: F401

PROMESSES = ("prends toi-même", "toi-même sa réservation", "rappelle", "notes sa demande")


def _sans_promesse(r: dict) -> None:
    """Ni la réservation promise, ni le rappel promis, ni le fait d'une reprise annoncée."""
    a_faire = str(r.get("a_faire") or "")
    assert not any(p in a_faire for p in PROMESSES), r
    assert "transfert_sans_reponse" not in (r.get("faits") or {}), r


def _une_seule_consigne_de_rappel(r: dict) -> None:
    """Le rappel est écrit : le haut et chaque refus visible disent la même chose (« tu notes sa demande, le restaurant rappelle »), jamais « laisser un message »."""
    assert "rappelle" in r["a_faire"] and "message" not in r["a_faire"], r["a_faire"]
    for refus in r.get("refus") or []:
        assert "rappelle" in refus["a_faire"] and "message" not in refus["a_faire"], r


# --------------------------------------------------------------------------- P2, P6, P7 : aucune promesse avant la place


async def test_p6_sans_jour_apres_le_transfert_rate_le_jour_se_demande_sans_promesse_puis_le_rappel_seul(salle, monkeypatch):
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    r = await essai.tour("une table pour vingt-cinq au nom d'Alice", personnes=25, nom="Alice")
    assert r["raison"] == "transfert_d_abord", r
    await _transfert_par_l_outil(essai, monkeypatch)
    r = await essai.tour("prenez ma réservation", personnes=25, nom="Alice")
    assert r["statut"] == "A_PRECISER", r
    _sans_promesse(r)
    r = await essai.tour("samedi à vingt heures", **VINGT_CINQ)
    assert r["raison"] == "grand_groupe_sans_place", r
    _une_seule_consigne_de_rappel(r)
    demandes = essai.fiche_de_l_appel.get(CLE_RAPPEL) or []
    assert len(demandes) == 1 and demandes[0]["numero"] == TEL, demandes
    assert await essai.nombre_de_reservations() == 0


async def test_p7_sans_heure_apres_le_transfert_rate_l_heure_se_demande_sans_promesse_puis_le_rappel_seul(salle, monkeypatch):
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    r = await essai.tour("vingt-cinq samedi au nom d'Alice", personnes=25, jour="samedi", nom="Alice")
    assert r["raison"] == "transfert_d_abord", r
    await _transfert_par_l_outil(essai, monkeypatch)
    r = await essai.tour("prenez ma réservation", personnes=25, jour="samedi", nom="Alice")
    _sans_promesse(r)
    r = await essai.tour("à vingt heures", **VINGT_CINQ)
    assert r["raison"] == "grand_groupe_sans_place", r
    _une_seule_consigne_de_rappel(r)
    assert len(essai.fiche_de_l_appel.get(CLE_RAPPEL) or []) == 1


async def test_p2_sans_numero_apres_le_transfert_rate_aucune_promesse_ni_rappel_avant_le_numero(salle, monkeypatch):
    """Sans numéro (ligne masquée) : le numéro se demande, sans promettre la réservation ni le rappel (D2-36, RI7 : sans numéro, « le restaurant rappelle » n'est pas un fait)."""
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    essai.ctx.appel["caller_number"] = None
    r = await essai.tour(MOTS_25, **VINGT_CINQ)
    assert r["raison"] == "transfert_d_abord", r
    await _transfert_par_l_outil(essai, monkeypatch)
    r = await essai.tour("prenez ma réservation", **VINGT_CINQ)
    _sans_promesse(r)
    assert not [d for d in essai.fiche_de_l_appel.get(CLE_RAPPEL) or [] if d.get("origine") == "reservation"], essai.fiche_de_l_appel.get(CLE_RAPPEL)


# --------------------------------------------------------------------------- moyen 1 : le refus visible dit la même chose que le haut


async def test_moyen_1_vingt_cinq_apres_le_transfert_rate_le_refus_visible_dit_le_rappel_comme_le_haut(salle, monkeypatch):
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    await essai.tour(MOTS_25, **VINGT_CINQ)
    await _transfert_par_l_outil(essai, monkeypatch)
    r = await essai.tour("prenez ma réservation", **VINGT_CINQ)
    assert r["raison"] == "grand_groupe_sans_place" and r["refus"], r
    _une_seule_consigne_de_rappel(r)
    assert len(essai.fiche_de_l_appel.get(CLE_RAPPEL) or []) == 1


async def test_moyen_1_quatorze_journee_pleine_apres_le_transfert_rate_le_refus_visible_dit_le_rappel_comme_le_haut(salle, monkeypatch):
    """Quatorze samedi (transfert d'abord, raté), puis vingt heures alors que la grande table est prise toute la soirée : le rappel, dit pareil en haut et dans le refus."""
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    await essai.tour("quatorze samedi au nom d'Alice", personnes=14, jour="samedi", nom="Alice")
    await _transfert_par_l_outil(essai, monkeypatch)
    await _occuper_la_grande_table(salle)
    r = await essai.tour("à vingt heures", **QUATORZE)
    assert r["raison"] == "grand_groupe_sans_place", r
    _une_seule_consigne_de_rappel(r)


# --------------------------------------------------------------------------- consigne de Pierre : personne ne décroche, l'agent reprend et prend la réservation, sans reprise annoncée


async def test_bout_en_bout_personne_ne_decroche_la_reservation_se_prend_sans_consigne_de_reprise(salle, monkeypatch):
    """Client « Quatorze samedi à vingt heures. » (réglage allumé) / personne ne décroche (l'outil de transfert le dit, une fois) / la reprise passe par l'outil de réservation comme toute demande :
    la relecture, sans consigne de reprise devant, puis le « oui » : la réservation est en base, aucune demande à rappeler."""
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    await essai.tour("une table pour quatorze samedi à vingt heures au nom d'Alice", **QUATORZE)
    entendu = await _transfert_par_l_outil(essai, monkeypatch)
    assert "personne n'est disponible" in entendu["message"].lower(), entendu
    r = await essai.tour("prenez ma réservation", **QUATORZE)
    assert r["question"]["type"] == "recapitulatif", r
    _sans_promesse(r)
    assert "personne n" not in r["a_faire"], r["a_faire"]   # l'échec est dit une fois, par l'outil de transfert
    r = await _jusqu_a_la_reservation(essai, r)
    assert r["statut"] == "ENREGISTREE" and not essai.fiche_de_l_appel.get(CLE_RAPPEL), r
    assert await essai.nombre_de_reservations() == 1


async def test_une_lecture_des_places_apres_le_transfert_rate_ne_dit_aucune_reprise(salle, monkeypatch):
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    await essai.tour("une table pour quatorze samedi à vingt heures au nom d'Alice", **QUATORZE)
    await _transfert_par_l_outil(essai, monkeypatch)
    lu = await essai.lecture(sujet="places_libres", jour="samedi", personnes=14)
    assert lu["statut"] == "LU" and lu["faits"]["horaires_libres"], lu
    _sans_promesse(lu)
