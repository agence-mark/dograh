"""[.mark] Clôture, lot 3 : « et aussi… » (case ``en_plus_de_la_premiere``, décision de Pierre 02/12 21 h 45) sur une réservation RETROUVÉE (prise dans un autre appel),
avec un numéro dicté, après une annulation (R-2), et sans aucune valeur."""

from __future__ import annotations

from api.db.bases_clients.restauration_reservation import creer_reservation
from api.tests.mark import test_base_client as _BASE
from api.tests.mark import test_restauration_reservation as _RESA
from api.tests.mark.partie_1.porte_essai_reservation import EssaiReservation
from api.tests.mark.partie_1.test_l07_reservation import MOTS
from api.tests.mark.test_restauration_reservation import demande

base_essai, base_prete, salle = _BASE.base_essai, _BASE.base_prete, _RESA.salle  # les fixtures du classeur, reprises sans import inutile


async def _les_reservations(salle):
    return [dict(x) for x in await salle.c.fetch("SELECT numero, debut, couverts, prenom, statut FROM mark.resto_reservation")]


def _demandes_pour_l_equipe(essai):
    from api.services.apres_appel import rappels

    return [x for x in essai.fiche_de_l_appel.get(rappels.CLE_RAPPEL) or [] if rappels.origine(x) == rappels.ORIGINE_RESERVATION]


async def _alice_samedi(salle, monkeypatch):
    essai = EssaiReservation(salle, monkeypatch)
    r = await essai.tour(MOTS, personnes=4, jour="samedi", heure="vingt heures", nom="Alice")
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["statut"] == "ENREGISTREE", r
    return essai


async def test_l3_et_aussi_sur_une_reservation_retrouvee_la_premiere_est_gardee_la_seconde_transmise(salle, monkeypatch):
    """Client « J'ai réservé samedi au nom de Durand. » (prise dans un autre appel, retrouvée) … « Et aussi dimanche à vingt heures pour deux, au nom de Bob. » (case vraie) :
    samedi gardé, dimanche refusé et transmis à l'équipe (02-reservation, seconde réservation sans annulation)."""
    ancienne = (await creer_reservation(salle.c, salle.a, demande(prenom="Durand", appel_id="hier"))).faits["numero"]
    essai = EssaiReservation(salle, monkeypatch)
    await essai.tour("J'ai réservé samedi au nom de Durand.", retrouver_une_reservation_enregistree={"nom": "Durand", "jour": "samedi"})
    assert essai.etat.get("cible") == ancienne
    avant = await _les_reservations(salle)
    r = await essai.tour("Et aussi dimanche à vingt heures pour deux, au nom de Bob.", personnes=2, jour="dimanche", heure="vingt heures", nom="Bob", en_plus_de_la_premiere=True)
    if (r.get("question") or {}).get("id"):
        r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert await _les_reservations(salle) == avant, r  # Durand intacte, aucune seconde
    assert r["faits"].get("transmise_a_l_equipe") is True, r
    assert len(_demandes_pour_l_equipe(essai)) == 1


async def test_l3_et_aussi_avec_un_numero_dicte_le_numero_passe_dans_la_transmission(salle, monkeypatch):
    """Client « Et aussi dimanche à vingt heures pour deux, au nom de Bob, mon numéro est le 06 98 76 54 32. » : le numéro dicté avec la demande est écrit pour l'équipe."""
    essai = await _alice_samedi(salle, monkeypatch)
    await essai.tour("Et aussi dimanche à vingt heures pour deux, au nom de Bob, mon numéro est le 06 98 76 54 32.",
                     personnes=2, jour="dimanche", heure="vingt heures", nom="Bob", telephone="06 98 76 54 32", en_plus_de_la_premiere=True)
    (transmise,) = _demandes_pour_l_equipe(essai)
    assert transmise["numero"] == "+33698765432", transmise


async def test_l3_et_aussi_apres_l_annulation_de_la_premiere_la_nouvelle_se_prend(salle, monkeypatch):
    """R-2 + « et aussi » : la réservation d'Alice est annulée dans l'appel, puis « Et aussi dimanche… » (case vraie) : plus aucune vivante, la nouvelle se prend, rien n'est transmis."""
    essai = await _alice_samedi(salle, monkeypatch)
    r = await essai.tour("j'annule", annuler_une_reservation_enregistree=True)
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["statut"] == "ANNULEE", r
    r = await essai.tour("Et aussi dimanche à vingt heures pour deux, au nom de Bob.", personnes=2, jour="dimanche", heure="vingt heures", nom="Bob", en_plus_de_la_premiere=True)
    assert r["question"]["type"] == "recapitulatif", r
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["statut"] == "ENREGISTREE" and await essai.nombre_de_reservations() == 2, r
    assert "transmise_a_l_equipe" not in r["faits"] and not _demandes_pour_l_equipe(essai), r["faits"]


async def test_l3_et_aussi_sans_aucune_valeur_un_fait_dit_ce_qui_manque_jamais_le_silence(salle, monkeypatch):
    """Client « Et aussi une autre table. » (case vraie, ni jour ni heure ni personnes) : la première est gardée et le modèle reçoit un fait (ce qui manque), jamais un retour vide."""
    essai = await _alice_samedi(salle, monkeypatch)
    avant = await _les_reservations(salle)
    r = await essai.tour("Et aussi une autre table.", en_plus_de_la_premiere=True)
    assert await _les_reservations(salle) == avant, r
    assert r["faits"].get("en_plus_de_la_premiere") is True and r.get("manque"), r  # le fait : ce qui manque (jour, heure, personnes)


async def test_l3_annuler_et_et_aussi_dans_la_meme_fiche_la_question_d_annulation_d_abord(salle, monkeypatch):
    """Quatrième audit (03/12 01 h 50, R-2) : Client « Annulez samedi et réservez-moi aussi dimanche à vingt heures pour deux, au nom de Bob. » (annulation + valeurs + case « en plus ») :
    la case ne joue pas ; Agent « J'annule samedi ? » ; rien n'est refusé ni transmis ; après le « oui », samedi est annulée et dimanche se prend."""
    essai = await _alice_samedi(salle, monkeypatch)
    r = await essai.tour("Annulez samedi et réservez-moi aussi dimanche à vingt heures pour deux, au nom de Bob.", annuler_une_reservation_enregistree=True,
                         personnes=2, jour="dimanche", heure="vingt heures", nom="Bob", en_plus_de_la_premiere=True)
    assert (r.get("question") or {}).get("type") == "annulation", r
    assert "transmise_a_l_equipe" not in r["faits"] and not _demandes_pour_l_equipe(essai), r["faits"]
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["statut"] == "ANNULEE", r
    r = await essai.tour("Dimanche à vingt heures pour deux, au nom de Bob.", personnes=2, jour="dimanche", heure="vingt heures", nom="Bob")
    assert r["question"]["type"] == "recapitulatif", r
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["statut"] == "ENREGISTREE" and not _demandes_pour_l_equipe(essai), r


async def test_l3_et_aussi_sans_jour_ni_heure_est_un_changement_de_la_premiere(salle, monkeypatch):
    """Quatrième audit (03/12 01 h 50, décision de Pierre 02/12 21 h 45) : Client « Et aussi, on sera cinq. » (case vraie, ni jour ni heure) : pas une seconde réservation, un changement de la
    première relu (« oui ») ; rien n'est refusé ni transmis."""
    essai = await _alice_samedi(salle, monkeypatch)
    r = await essai.tour("Et aussi, on sera cinq.", personnes=5, en_plus_de_la_premiere=True)
    assert "transmise_a_l_equipe" not in r["faits"] and not _demandes_pour_l_equipe(essai), r["faits"]
    assert r["question"]["type"] == "recap_modif", r
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert [x["couverts"] for x in await _les_reservations(salle)] == [5], r


# Cinquième audit de la réservation, suites (decisions-du-coordinateur.md, 03/12 02 h 03 et 02 h 11, points (f), (h), (i)).
async def test_l3_annuler_et_reserver_sans_la_case_en_plus_est_un_deplacement_relu(salle, monkeypatch):
    """(f) Client « Annulez samedi et réservez dimanche à vingt heures pour deux. » (SANS la case « en plus ») : un déplacement, relu avec « oui » (case 13 de 02-reservation) ;
    Agent « Je déplace votre table de samedi à dimanche 20 h, pour deux ? » ; pas de question d'annulation, rien de transmis ; après le « oui », la réservation est déplacée."""
    essai = await _alice_samedi(salle, monkeypatch)
    r = await essai.tour("Annulez samedi et réservez dimanche à vingt heures pour deux.", annuler_une_reservation_enregistree=True, personnes=2, jour="dimanche", heure="vingt heures")
    assert (r.get("question") or {}).get("type") == "recap_modif", r
    assert "transmise_a_l_equipe" not in r["faits"] and not _demandes_pour_l_equipe(essai), r["faits"]
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    lignes = await _les_reservations(salle)
    assert [x["couverts"] for x in lignes] == [2], (r, lignes)


async def test_l3_annuler_seul_ne_rend_aucune_reservation_mise_de_cote(salle, monkeypatch):
    """Témoin de (h) : Client « Annulez samedi. » … « Oui. » : rien n'est mis de côté, donc rien n'est rendu au modèle."""
    essai = await _alice_samedi(salle, monkeypatch)
    r = await essai.tour("Annulez samedi.", annuler_une_reservation_enregistree=True)
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["statut"] == "ANNULEE" and "reservation_mise_de_cote" not in r["faits"], r


async def test_l3_apres_le_oui_a_l_annulation_la_reservation_mise_de_cote_est_rendue_au_modele(salle, monkeypatch):
    """(h) Client « Annulez samedi et réservez-moi aussi dimanche à vingt heures pour deux, au nom de Bob, mon numéro est le 06 12 34 56 78. » … « Oui. » : samedi est annulé et le moteur rend au
    modèle ce qui était mis de côté (jour, heure, nombre, nom, numéro dits) ; Agent « Samedi est annulé. Je réserve dimanche à 20 h pour deux, au nom de Bob ? » ; la fiche du tour suivant
    (les mêmes valeurs, sans que le client les redise) ouvre la relecture, puis le « oui » l'enregistre."""
    essai = await _alice_samedi(salle, monkeypatch)
    r = await essai.tour("Annulez samedi et réservez-moi aussi dimanche à vingt heures pour deux, au nom de Bob, mon numéro est le 06 12 34 56 78.", annuler_une_reservation_enregistree=True,
                         personnes=2, jour="dimanche", heure="vingt heures", nom="Bob", telephone="06 12 34 56 78", en_plus_de_la_premiere=True)
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["statut"] == "ANNULEE", r
    cote = r["faits"].get("reservation_mise_de_cote") or {}
    assert cote == {"personnes": 2, "jour": "dimanche", "heure": "vingt heures", "nom": "Bob", "telephone": "06 12 34 56 78"}, r["faits"]
    assert "mise de côté" in str(r.get("a_faire")), r.get("a_faire")
    r = await essai.tour("", personnes=2, jour="dimanche", heure="vingt heures", nom="Bob", telephone="06 12 34 56 78")
    assert (r.get("question") or {}).get("type") == "recapitulatif", r
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["statut"] == "ENREGISTREE" and len(await _les_reservations(salle)) == 2, r


async def test_l3_au_non_a_l_annulation_samedi_est_garde_et_dimanche_est_transmis(salle, monkeypatch):
    """(i) Client « Annulez samedi et réservez-moi aussi dimanche à vingt heures pour deux, au nom de Bob. » … « Non. » : samedi est gardé ; dimanche est refusé en le disant et transmis à
    l'équipe avec ses détails ; Agent « Je garde samedi. Je ne peux prendre qu'une réservation par appel ; je transmets dimanche à l'équipe, qui vous rappelle. »"""
    essai = await _alice_samedi(salle, monkeypatch)
    avant = await _les_reservations(salle)
    r = await essai.tour("Annulez samedi et réservez-moi aussi dimanche à vingt heures pour deux, au nom de Bob, mon numéro est le 06 12 34 56 78.", annuler_une_reservation_enregistree=True,
                         personnes=2, jour="dimanche", heure="vingt heures", nom="Bob", telephone="06 12 34 56 78", en_plus_de_la_premiere=True)
    r = await essai.tour("non", reponse={"question_id": r["question"]["id"], "sens": "refuse"})
    assert await _les_reservations(salle) == avant, r  # samedi gardé, aucune seconde
    assert r["faits"].get("transmise_a_l_equipe") is True, r
    (transmise,) = _demandes_pour_l_equipe(essai)
    assert "dimanche" in transmise["objet"] and "Bob" in transmise["objet"] and "2 personnes" in transmise["objet"], transmise
    assert transmise["numero"] == "+33612345678", transmise


async def test_l3_au_non_a_une_annulation_seule_rien_n_est_transmis(salle, monkeypatch):
    """Témoin de (i) : Client « Annulez samedi. » … « Non. » : samedi est gardé et rien n'est transmis (aucune valeur mise de côté)."""
    essai = await _alice_samedi(salle, monkeypatch)
    avant = await _les_reservations(salle)
    r = await essai.tour("Annulez samedi.", annuler_une_reservation_enregistree=True)
    r = await essai.tour("non", reponse={"question_id": r["question"]["id"], "sens": "refuse"})
    assert await _les_reservations(salle) == avant and not _demandes_pour_l_equipe(essai) and "transmise_a_l_equipe" not in r["faits"], r
