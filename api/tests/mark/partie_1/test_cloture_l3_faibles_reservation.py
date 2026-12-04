"""[.mark] Clôture du moteur, lot 3 : faibles de la réservation (lot 2 des faibles, ``cloture/faibles-lot-3-lots.md`` § 1 et § 3).

- F18 (Q-N6, appliquée en attendant Pierre) : modifier vers un grand groupe (après un transfert raté, et toute la famille : réglage éteint, réglage allumé) : la lecture des places
  (ses propres tables comptées libres) se fait AVANT la relecture. Jamais « Je prends : quatorze, c'est bon ? » puis « pas de place ».
  Client « On sera quatorze. » (transfert déjà raté) / Agent « À vingt heures c'est complet pour quatorze, j'ai vingt heures trente, ça vous va ? »
- F19 (Q-N6) : une réservation prise le même jour, dans le même appel, retire le rappel de ce jour laissé par le transfert raté (une seule trace pour l'équipe).
  Client « Vingt-cinq samedi. » (transfert raté, rappel écrit) / « Bon, on sera quatorze. » / Agent « C'est réservé pour quatorze samedi à vingt heures. » : pas de « rappeler pour vingt-cinq ».
- F25 (03/12 03 h 37 (n)) : deux demandes transmises se distinguent par le jour, l'heure, le nombre et le numéro LUS, jamais par le texte : « lundi à vingt heures » et « lundi à 20 h » sont la
  même ; « pour mon frère, au 07… » est une autre.
- F26 (03/12 03 h 37 (m)) : le nombre et le nom dits dans le « oui » sont portés sur la mise de côté rendue (« Oui, mais on sera trois » : trois).
- F27 (03/12 03 h 37) : au clavier, une demande déjà transmise et redite à la fin de la partie ne se double pas dans la fiche finale.

Vraie base, vraie porte (``EssaiReservation``), transfert par l'outil (le gestionnaire du moteur).
"""

from __future__ import annotations

import copy
from datetime import UTC, datetime
from types import SimpleNamespace

from api.services.apres_appel import rappels
from api.tests.mark.partie_1.test_cloture_l3_et_aussi import (
    CASES_ANNULER_ET_EN_PLUS, LA_MISE_DE_COTE, PHRASE_ANNULER_ET_EN_PLUS, _alice_samedi, _demandes_pour_l_equipe, _fin_de_l_appel,
)
from api.tests.mark.partie_1.test_cloture_l3_v7_grands_groupes import (
    QUATORZE, _allumer_le_passage_par_une_personne, _essai, _grande_salle, _jusqu_a_la_reservation, _occuper_la_grande_table,
)
from api.tests.mark.partie_1.test_cloture_l3_v7_suites import (
    MOTS_25, VINGT_CINQ, _occuper_la_grande_table_jusqu_a_vingt_heures_trente, _reserver_pour, _transfert_par_l_outil,
)
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401
from api.tests.mark.test_restauration_reservation import salle  # noqa: F401


def _couverts_de_martin(salle):
    return salle.c.fetchval("SELECT couverts FROM mark.resto_reservation WHERE prenom = 'Martin'")


async def _martin_a_quatre_puis_transfert_rate_vers(essai, monkeypatch, personnes: int) -> None:
    """Réservation de Martin pour quatre ; Client « On sera N. » (réglage allumé) : le transfert d'abord ; personne ne décroche."""
    await _reserver_pour(essai, essai.salle, 4)
    r = await essai.tour(f"on sera {personnes}", nom="Martin", personnes=personnes)
    assert r["raison"] == "transfert_d_abord", r
    await _transfert_par_l_outil(essai, monkeypatch)


# --------------------------------------------------------------------------- F18 : la place avant la relecture du changement


async def test_f18_apres_le_transfert_rate_quatorze_a_une_heure_prise_l_horaire_libre_est_propose_avant_toute_relecture(salle, monkeypatch):
    """Martin, quatre, samedi vingt heures ; « On sera quatorze. » (transfert d'abord, raté) ; la grande table est prise de vingt heures à vingt heures trente ; « On sera quatorze. » :
    Agent « À vingt heures c'est complet pour quatorze, j'ai vingt heures trente, ça vous va ? » ; jamais la relecture du changement d'abord."""
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    await _martin_a_quatre_puis_transfert_rate_vers(essai, monkeypatch, 14)
    await _occuper_la_grande_table_jusqu_a_vingt_heures_trente(salle)
    r = await essai.tour("on sera quatorze", nom="Martin", personnes=14)
    assert (r.get("question") or {}).get("type") != "recap_modif", r
    assert r["raison"] == "complet_a_cette_heure" and r["faits"]["horaires_libres"], r
    assert await _couverts_de_martin(salle) == 4


async def test_f18_apres_le_transfert_rate_quatorze_sans_place_de_la_journee_le_rappel_avant_toute_relecture(salle, monkeypatch):
    """Même chose, la grande table prise toute la soirée : le rappel (« je note votre demande, le restaurant vous rappelle »), avec ce qui a été dit, jamais la relecture d'abord."""
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    await _martin_a_quatre_puis_transfert_rate_vers(essai, monkeypatch, 14)
    await _occuper_la_grande_table(salle)
    r = await essai.tour("on sera quatorze", nom="Martin", personnes=14)
    assert (r.get("question") or {}).get("type") != "recap_modif", r
    assert r["raison"] == "grand_groupe_sans_place" and "rappelle" in r["a_faire"], r
    (demande,) = _demandes_pour_l_equipe(essai)
    assert "14 personnes" in str(demande["objet"]) and "Martin" in str(demande["objet"]), demande   # la demande dite n'est pas perdue (P8)
    assert await _couverts_de_martin(salle) == 4


async def test_f18_famille_reglage_eteint_quatorze_sans_place_le_restaurant_decide_avant_toute_relecture(salle, monkeypatch):
    """Réglage éteint (aucun transfert encore), la grande table prise : « On sera quatorze. » : « je vous passe le restaurant » tout de suite, jamais « Je prends : quatorze, c'est bon ? » d'abord."""
    await _grande_salle(salle)
    await _occuper_la_grande_table(salle)
    essai = _essai(salle, monkeypatch)
    await _reserver_pour(essai, salle, 2)
    r = await essai.tour("on sera quatorze", nom="Martin", personnes=14)
    assert (r.get("question") or {}).get("type") != "recap_modif", r
    assert r["raison"] == "grand_groupe_sans_place", r


async def test_f18_famille_reglage_allume_les_places_avant_le_transfert_d_abord(salle, monkeypatch):
    """Réglage allumé, la grande table prise toute la soirée : « On sera quatorze. » : le chemin « pas de place » (second audit V-7 (1)), jamais le transfert d'abord suivi de « pas de place »."""
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    await _occuper_la_grande_table(salle)
    essai = _essai(salle, monkeypatch)
    await _reserver_pour(essai, salle, 2)
    r = await essai.tour("on sera quatorze", nom="Martin", personnes=14)
    assert r["raison"] == "grand_groupe_sans_place", r


async def test_f18_temoin_ses_propres_tables_comptent_libres(salle, monkeypatch):
    """Martin a la grande table pour douze ; « On sera quatorze. » : sa propre table compte libre, la relecture du changement est posée (aucun « pas de place » à tort)."""
    await _grande_salle(salle)
    essai = _essai(salle, monkeypatch)
    await _reserver_pour(essai, salle, 12)
    r = await essai.tour("on sera quatorze", nom="Martin", personnes=14)
    assert (r.get("question") or {}).get("type") == "recap_modif", r
    r = await essai.tour("oui", nom="Martin", personnes=14, reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert await _couverts_de_martin(salle) == 14, r


# --------------------------------------------------------------------------- F19 : la réservation prise retire le rappel de ce jour


async def test_f19_vingt_cinq_samedi_rappel_puis_quatorze_samedi_reserve_le_rappel_de_samedi_est_retire(salle, monkeypatch):
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    await essai.tour(MOTS_25, **VINGT_CINQ)
    await _transfert_par_l_outil(essai, monkeypatch)
    r = await essai.tour("prenez ma réservation", **VINGT_CINQ)
    assert r["raison"] == "grand_groupe_sans_place" and len(_demandes_pour_l_equipe(essai)) == 1, r
    r = await essai.tour("bon, on sera quatorze alors", **QUATORZE)
    r = await _jusqu_a_la_reservation(essai, r)
    assert r["statut"] == "ENREGISTREE", r
    assert _demandes_pour_l_equipe(essai) == [], essai.fiche_de_l_appel.get(rappels.CLE_RAPPEL)


async def test_f19_temoin_le_rappel_d_un_autre_jour_reste(salle, monkeypatch):
    """Vingt-cinq DIMANCHE (rappel), puis quatorze SAMEDI réservé : le rappel de dimanche reste (une autre demande)."""
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    dimanche = {**VINGT_CINQ, "jour": "dimanche"}
    await essai.tour("une table pour vingt-cinq dimanche à vingt heures au nom d'Alice", **dimanche)
    await _transfert_par_l_outil(essai, monkeypatch)
    await essai.tour("prenez ma réservation", **dimanche)
    assert len(_demandes_pour_l_equipe(essai)) == 1
    r = await essai.tour("bon, quatorze samedi à vingt heures alors", **QUATORZE)
    r = await _jusqu_a_la_reservation(essai, r)
    assert r["statut"] == "ENREGISTREE", r
    (reste,) = _demandes_pour_l_equipe(essai)
    assert "dimanche" in reste["objet"], reste


async def test_f19_famille_au_changement_vingt_cinq_rappel_puis_quatorze_change_le_rappel_de_samedi_est_retire(salle, monkeypatch):
    """Martin, quatre, samedi ; « On sera vingt-cinq. » (transfert d'abord, raté ; place inconnue : le rappel) ; « Bon, quatorze. » : le changement fait retire le rappel de samedi."""
    await _grande_salle(salle)
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    await _martin_a_quatre_puis_transfert_rate_vers(essai, monkeypatch, 25)
    r = await essai.tour("on sera vingt-cinq", nom="Martin", personnes=25)
    assert r["raison"] == "grand_groupe_sans_place" and len(_demandes_pour_l_equipe(essai)) == 1, r
    r = await essai.tour("bon, quatorze", nom="Martin", personnes=14)
    assert (r.get("question") or {}).get("type") == "recap_modif", r
    await essai.tour("oui", nom="Martin", personnes=14, reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert await _couverts_de_martin(salle) == 14
    assert _demandes_pour_l_equipe(essai) == [], essai.fiche_de_l_appel.get(rappels.CLE_RAPPEL)


# --------------------------------------------------------------------------- F25 : une demande se reconnaît à ce qui est lu, pas au texte


async def test_f25_lundi_a_vingt_heures_et_lundi_a_20_h_sont_la_meme_demande(salle, monkeypatch):
    essai = await _alice_samedi(salle, monkeypatch)
    await essai.tour("Et aussi lundi à vingt heures pour trois.", jour="lundi", heure="vingt heures", personnes=3, en_plus_de_la_premiere=True)
    await essai.tour("Et aussi lundi à 20 h pour trois.", jour="lundi", heure="20 h", personnes=3, en_plus_de_la_premiere=True)
    assert len(_demandes_pour_l_equipe(essai)) == 1, _demandes_pour_l_equipe(essai)


async def test_f25_pour_mon_frere_au_07_est_une_autre_demande(salle, monkeypatch):
    essai = await _alice_samedi(salle, monkeypatch)
    await essai.tour("Et aussi lundi à vingt heures pour trois.", jour="lundi", heure="vingt heures", personnes=3, en_plus_de_la_premiere=True)
    await essai.tour("Et aussi lundi à vingt heures pour trois, pour mon frère, au 07 11 22 33 44.", jour="lundi", heure="vingt heures", personnes=3,
                     telephone="07 11 22 33 44", en_plus_de_la_premiere=True)
    demandes = _demandes_pour_l_equipe(essai)
    assert sorted(d["numero"] for d in demandes) == ["+33612345678", "+33711223344"], demandes


async def test_f25_un_autre_nombre_est_une_autre_demande(salle, monkeypatch):
    essai = await _alice_samedi(salle, monkeypatch)
    await essai.tour("Et aussi lundi à vingt heures pour trois.", jour="lundi", heure="vingt heures", personnes=3, en_plus_de_la_premiere=True)
    await essai.tour("Et aussi lundi à vingt heures pour cinq.", jour="lundi", heure="vingt heures", personnes=5, en_plus_de_la_premiere=True)
    assert len(_demandes_pour_l_equipe(essai)) == 2, _demandes_pour_l_equipe(essai)


async def test_f25_la_meme_demande_redite_avec_un_nom_garde_le_nom_dans_l_entree(salle, monkeypatch):
    """P8 (rien de ce qui est dit n'est perdu) : la même demande redite avec un nom reste une seule entrée, qui porte le nom."""
    essai = await _alice_samedi(salle, monkeypatch)
    await essai.tour("Et aussi lundi à vingt heures pour trois.", jour="lundi", heure="vingt heures", personnes=3, en_plus_de_la_premiere=True)
    await essai.tour("Et aussi lundi à 20 h pour trois, au nom de Bob.", jour="lundi", heure="20 h", personnes=3, nom="Bob", en_plus_de_la_premiere=True)
    (demande,) = _demandes_pour_l_equipe(essai)
    assert "Bob" in demande["objet"], demande


# --------------------------------------------------------------------------- F26 : le nombre et le nom dits dans le « oui »


async def test_f26_oui_mais_on_sera_trois_la_mise_de_cote_est_rendue_pour_trois(salle, monkeypatch):
    essai = await _alice_samedi(salle, monkeypatch)
    r = await essai.tour(PHRASE_ANNULER_ET_EN_PLUS, **CASES_ANNULER_ET_EN_PLUS)
    r = await essai.tour("Oui, mais on sera trois.", reponse={"question_id": r["question"]["id"], "sens": "accepte"}, personnes=3)
    assert r["faits"].get("reservation_mise_de_cote") == {**LA_MISE_DE_COTE, "personnes": 3}, r["faits"]


async def test_f26_oui_au_nom_de_charles_la_mise_de_cote_est_rendue_au_nom_de_charles(salle, monkeypatch):
    essai = await _alice_samedi(salle, monkeypatch)
    r = await essai.tour(PHRASE_ANNULER_ET_EN_PLUS, **CASES_ANNULER_ET_EN_PLUS)
    r = await essai.tour("Oui, mais au nom de Charles.", reponse={"question_id": r["question"]["id"], "sens": "accepte"}, nom="Charles")
    assert r["faits"].get("reservation_mise_de_cote") == {**LA_MISE_DE_COTE, "nom": "Charles"}, r["faits"]


async def test_f26_temoin_le_meme_nombre_redit_ne_change_rien(salle, monkeypatch):
    essai = await _alice_samedi(salle, monkeypatch)
    r = await essai.tour(PHRASE_ANNULER_ET_EN_PLUS, **CASES_ANNULER_ET_EN_PLUS)
    r = await essai.tour("Oui, pour deux.", reponse={"question_id": r["question"]["id"], "sens": "accepte"}, personnes=2)
    assert r["faits"].get("reservation_mise_de_cote") == LA_MISE_DE_COTE, r["faits"]


# --------------------------------------------------------------------------- F27 : au clavier, la demande redite à la fin ne se double pas


LUNDI_EN_PLUS = dict(jour="lundi", heure="vingt heures", personnes=3, en_plus_de_la_premiere=True)
ANNULER_ET_LUNDI = dict(annuler_une_reservation_enregistree=True, personnes=3, jour="lundi", heure="20 h", nom="Bob", en_plus_de_la_premiere=True)


def _fiche_finale_au_clavier(essai) -> dict:
    """Ce que la base garde à la fin d'une partie au clavier : la fiche du dernier tour, puis ce que la fin de la partie a écrit dans la copie du point de reprise (même montage que (o))."""
    from api.services.workflow import text_chat_session_service as T

    en_base = copy.deepcopy(essai.fiche_de_l_appel)
    session = SimpleNamespace(checkpoint={"gathered_context": essai.fiche_de_l_appel}, session_data={}, workflow_run=SimpleNamespace(gathered_context=en_base, usage_info={}))
    issue = T.crochets.issue_de_fin(T._fiche_de_la_partie(session))
    ecrit = T._build_text_chat_completion_write(text_session=session, completed_at=datetime.now(UTC), disposition="user_hangup", mapped_disposition="user_hangup", extracted={}, issue=issue)
    return {**en_base, **ecrit["gathered_context"]}


async def test_f27_au_clavier_la_demande_transmise_puis_gardee_a_la_fin_reste_une_seule(salle, monkeypatch):
    """« Et aussi lundi à vingt heures pour trois. » (transmis) … « Annulez samedi et aussi lundi à 20 h pour trois, au nom de Bob. » (gardé) … fin de la partie : une seule entrée pour lundi."""
    essai = await _alice_samedi(salle, monkeypatch)
    await essai.tour("Et aussi lundi à vingt heures pour trois.", **LUNDI_EN_PLUS)
    await essai.tour("Annulez samedi et réservez-moi aussi lundi à 20 h pour trois, au nom de Bob.", **ANNULER_ET_LUNDI)
    final = _fiche_finale_au_clavier(essai)
    demandes = [x for x in rappels.rappels_de(final) if rappels.origine(x) == rappels.ORIGINE_RESERVATION]
    assert len(demandes) == 1 and "lundi" in demandes[0]["objet"], demandes


async def test_f27_a_la_voix_la_meme_fin_reste_une_seule(salle, monkeypatch):
    essai = await _alice_samedi(salle, monkeypatch)
    await essai.tour("Et aussi lundi à vingt heures pour trois.", **LUNDI_EN_PLUS)
    await essai.tour("Annulez samedi et réservez-moi aussi lundi à 20 h pour trois, au nom de Bob.", **ANNULER_ET_LUNDI)
    _fin_de_l_appel(essai)
    assert len(_demandes_pour_l_equipe(essai)) == 1, _demandes_pour_l_equipe(essai)


# --------------------------------------------------------------------------- reprise de l'audit du lot 2 (decisions-du-coordinateur.md, 04/12 02 h 44)


async def test_reprise_moyen_1_l_heure_seule_changee_lit_la_place_avec_la_duree_de_la_reservation(salle, monkeypatch):
    """Moyen 1 : Martin, douze, samedi vingt heures, durée saisie à la main (une heure) ; la grande table est prise à vingt et une heures quarante-cinq. « Plutôt à vingt heures trente. » :
    le nombre ne change pas, la place se lit avec SA durée (vingt heures trente à vingt et une heures trente, libre), comme l'écriture ; jamais un faux « grand groupe sans place »."""
    from datetime import timedelta

    from api.db.bases_clients.restauration_reservation import creer_reservation
    from api.tests.mark.test_restauration_reservation import SAMEDI_20H, TEL

    await _grande_salle(salle)
    r = await creer_reservation(salle.c, salle.a, {"debut": SAMEDI_20H, "duree_minutes": 60, "couverts": 12, "prenom": "Martin", "telephone": TEL, "appel_id": "hier"})
    assert r.statut == "ENREGISTREE", r
    r = await creer_reservation(salle.c, salle.a, {"debut": SAMEDI_20H + timedelta(minutes=105), "duree_minutes": 30, "couverts": 14, "prenom": "Apres", "telephone": "+33600000098",
                                                   "appel_id": "autre"})
    assert r.statut == "ENREGISTREE", r
    essai = _essai(salle, monkeypatch)
    await essai.tour("J'ai réservé samedi au nom de Martin.", retrouver_une_reservation_enregistree={"nom": "Martin", "jour": "samedi"})
    r = await essai.tour("plutôt à vingt heures trente", heure="vingt heures trente")
    assert (r.get("question") or {}).get("type") == "recap_modif", r


async def test_reprise_f19_resserre_le_changement_d_une_autre_reservation_du_jour_ne_retire_pas_le_rappel(salle, monkeypatch):
    """F19 resserré (04/12 02 h 44) : Client « Vingt-cinq samedi. » (transfert raté, rappel) / « Laissez tomber. » / « Et décalez ma table de quatre de samedi à 21 h. » : le rappel pour
    vingt-cinq reste (le changement d'une AUTRE réservation du même jour n'est pas la réservation prise pour cette demande)."""
    from api.db.bases_clients.restauration_reservation import creer_reservation
    from api.tests.mark.test_restauration_reservation import SAMEDI_20H, TEL

    r = await creer_reservation(salle.c, salle.a, {"debut": SAMEDI_20H, "couverts": 4, "prenom": "Durand", "telephone": TEL, "appel_id": "hier"})
    assert r.statut == "ENREGISTREE", r
    await _allumer_le_passage_par_une_personne(salle)
    essai = _essai(salle, monkeypatch)
    await essai.tour(MOTS_25, **VINGT_CINQ)
    await _transfert_par_l_outil(essai, monkeypatch)
    r = await essai.tour("prenez ma réservation", **VINGT_CINQ)
    assert r["raison"] == "grand_groupe_sans_place" and len(_demandes_pour_l_equipe(essai)) == 1, r
    await essai.tour("laissez tomber", annuler_la_reservation=True)
    await essai.tour("j'ai une table au nom de Durand samedi", retrouver_une_reservation_enregistree={"nom": "Durand", "jour": "samedi"})
    r = await essai.tour("décalez ma table de quatre à vingt et une heures", heure="vingt et une heures")
    assert (r.get("question") or {}).get("type") == "recap_modif", r
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert await salle.c.fetchval("SELECT to_char(debut AT TIME ZONE 'Europe/Paris', 'HH24:MI') FROM mark.resto_reservation WHERE prenom = 'Durand'") == "21:00", r
    assert len(_demandes_pour_l_equipe(essai)) == 1, essai.fiche_de_l_appel.get(rappels.CLE_RAPPEL)
