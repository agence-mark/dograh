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



# Sixième audit de la réservation, suites (decisions-du-coordinateur.md, 03/12 02 h 36, points (k) et (l) ; applique (h) et (i) « rien de ce que le client a dit n'est perdu » et P8).
PHRASE_ANNULER_ET_EN_PLUS = "Annulez samedi et réservez-moi aussi dimanche à vingt heures pour deux, au nom de Bob, mon numéro est le 06 12 34 56 78."
CASES_ANNULER_ET_EN_PLUS = dict(annuler_une_reservation_enregistree=True, personnes=2, jour="dimanche", heure="vingt heures", nom="Bob", telephone="06 12 34 56 78", en_plus_de_la_premiere=True)
LA_MISE_DE_COTE = {"personnes": 2, "jour": "dimanche", "heure": "vingt heures", "nom": "Bob", "telephone": "06 12 34 56 78"}


def _fin_de_l_appel(essai):
    """La fin de l'appel, par le crochet que le moteur joue avant de ranger la fiche (voix : ``_end_call`` ; clavier : la fin de la partie)."""
    from api.services.modules import crochets

    return crochets.issue_de_fin(essai.fiche_de_l_appel)


async def test_l3_k_relecture_non_partie_puis_oui_la_mise_de_cote_est_gardee_puis_rendue(salle, monkeypatch):
    """(k) Client « Annulez samedi et réservez-moi aussi dimanche… » (la relecture de l'annulation n'est pas partie) … « Oui. » (la question est reposée, samedi n'est pas annulé) … « Oui. » :
    dimanche reste mis de côté tant que la question est posée ; il est rendu au modèle seulement à l'annulation faite."""
    essai = await _alice_samedi(salle, monkeypatch)
    essai.voix = False
    r = await essai.tour(PHRASE_ANNULER_ET_EN_PLUS, **CASES_ANNULER_ET_EN_PLUS)
    essai.voix = True
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["statut"] != "ANNULEE" and "reservation_mise_de_cote" not in r["faits"], r  # samedi pas annulé : rien n'est rendu
    assert (r.get("question") or {}).get("type") == "annulation", r
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["statut"] == "ANNULEE", r
    assert r["faits"].get("reservation_mise_de_cote") == LA_MISE_DE_COTE, r["faits"]


async def test_l3_k_panne_a_l_annulation_puis_oui_la_mise_de_cote_est_gardee_puis_rendue(salle, monkeypatch):
    """(k) Client « Annulez samedi et réservez-moi aussi dimanche… » … « Oui. » (la source tombe en panne : samedi n'est pas annulé) … « Oui. » (la source répond) : dimanche n'est pas perdu."""
    from api.services.reservation.moteur import Resultat

    essai = await _alice_samedi(salle, monkeypatch)
    r = await essai.tour(PHRASE_ANNULER_ET_EN_PLUS, **CASES_ANNULER_ET_EN_PLUS)
    vraie = essai.source.annuler

    async def en_panne(numero):
        return Resultat("INDISPONIBLE", {}, "", None)

    monkeypatch.setattr(essai.source, "annuler", en_panne)
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["statut"] != "ANNULEE" and "reservation_mise_de_cote" not in r["faits"], r
    assert essai.etat.get("mise_de_cote"), r  # gardée
    monkeypatch.setattr(essai.source, "annuler", vraie)
    r = await essai.tour("Oui, annulez samedi.", annuler_une_reservation_enregistree=True)  # la panne a fermé la question : le client redemande, la source répond
    assert (r.get("question") or {}).get("type") == "annulation", r
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["statut"] == "ANNULEE" and r["faits"].get("reservation_mise_de_cote") == LA_MISE_DE_COTE, r


async def test_l3_k_reponse_autre_la_mise_de_cote_reste_gardee(salle, monkeypatch):
    """(k) Client « … aussi dimanche à 20 h pour deux, au nom de Bob. » … « Attendez, c'est possible dimanche au moins ? » (réponse rangée « autre ») : dimanche reste en attente, rien n'est perdu
    ni transmis tant que l'appel dure."""
    essai = await _alice_samedi(salle, monkeypatch)
    r = await essai.tour(PHRASE_ANNULER_ET_EN_PLUS, **CASES_ANNULER_ET_EN_PLUS)
    r = await essai.tour("Attendez, c'est possible dimanche au moins ?", reponse={"question_id": r["question"]["id"], "sens": "autre"})
    assert essai.etat.get("mise_de_cote"), r  # gardée
    assert "reservation_mise_de_cote" not in r["faits"] and not _demandes_pour_l_equipe(essai), r["faits"]
    r = await essai.tour("Bon, annulez samedi alors.", annuler_une_reservation_enregistree=True)  # le client revient à l'annulation : dimanche n'a pas été perdu
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["statut"] == "ANNULEE" and r["faits"].get("reservation_mise_de_cote") == LA_MISE_DE_COTE, r


async def test_l3_k_fin_d_appel_avec_la_mise_de_cote_gardee_elle_est_transmise_a_l_equipe(salle, monkeypatch):
    """(k) Client « … aussi dimanche à vingt heures pour deux, au nom de Bob, mon numéro est le 06 12 34 56 78. » … il raccroche sans répondre à « J'annule samedi ? » : samedi est gardé, dimanche est
    transmis à l'équipe avec ses détails (même écriture que la seconde réservation refusée), une seule fois même si la fin est rejouée."""
    essai = await _alice_samedi(salle, monkeypatch)
    avant = await _les_reservations(salle)
    await essai.tour(PHRASE_ANNULER_ET_EN_PLUS, **CASES_ANNULER_ET_EN_PLUS)
    assert not _demandes_pour_l_equipe(essai)  # tant que l'appel dure, rien n'est transmis
    _fin_de_l_appel(essai)
    _fin_de_l_appel(essai)
    assert await _les_reservations(salle) == avant
    (transmise,) = _demandes_pour_l_equipe(essai)
    assert "dimanche" in transmise["objet"] and "Bob" in transmise["objet"] and "2 personnes" in transmise["objet"], transmise
    assert transmise["numero"] == "+33612345678", transmise


async def test_l3_k_fin_d_appel_sans_mise_de_cote_rien_n_est_transmis(salle, monkeypatch):
    """Témoin de (k) : Client « Annulez samedi. » … il raccroche : rien n'était mis de côté, rien n'est transmis."""
    essai = await _alice_samedi(salle, monkeypatch)
    await essai.tour("Annulez samedi.", annuler_une_reservation_enregistree=True)
    _fin_de_l_appel(essai)
    assert not _demandes_pour_l_equipe(essai)


async def test_l3_k_fin_d_appel_apres_le_oui_rien_n_est_transmis(salle, monkeypatch):
    """Témoin de (h) : la mise de côté rendue au « oui » n'est plus gardée ; la fin de l'appel ne la transmet pas."""
    essai = await _alice_samedi(salle, monkeypatch)
    r = await essai.tour(PHRASE_ANNULER_ET_EN_PLUS, **CASES_ANNULER_ET_EN_PLUS)
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["faits"].get("reservation_mise_de_cote") == LA_MISE_DE_COTE, r
    _fin_de_l_appel(essai)
    assert not _demandes_pour_l_equipe(essai)


async def test_l3_k_fin_d_appel_apres_le_non_une_seule_transmission(salle, monkeypatch):
    """Témoin de (i) : le « non » a transmis dimanche ; la fin de l'appel n'ajoute rien (une seule entrée)."""
    essai = await _alice_samedi(salle, monkeypatch)
    r = await essai.tour(PHRASE_ANNULER_ET_EN_PLUS, **CASES_ANNULER_ET_EN_PLUS)
    await essai.tour("non", reponse={"question_id": r["question"]["id"], "sens": "refuse"})
    _fin_de_l_appel(essai)
    assert len(_demandes_pour_l_equipe(essai)) == 1


async def test_l3_l_le_oui_avec_un_autre_jour_ou_une_autre_heure_rend_la_mise_de_cote_avec_la_nouvelle_valeur(salle, monkeypatch):
    """ATTENDU CHANGÉ PAR DÉCISION : (m) du 03/12 03 h 06 remplace (l). Avant : « Oui, mais finalement plutôt lundi à vingt heures pour deux. » ne rendait pas la mise de côté (``reservation_mise_de_cote``
    absent, ``mise_de_cote`` retirée). Maintenant : samedi est annulé et la mise de côté est rendue AVEC lundi par-dessus (le nom et le numéro dits ne sont pas perdus), lundi est relu ; rien n'est transmis."""
    essai = await _alice_samedi(salle, monkeypatch)
    r = await essai.tour(PHRASE_ANNULER_ET_EN_PLUS, **CASES_ANNULER_ET_EN_PLUS)
    r = await essai.tour("Oui, mais finalement plutôt lundi à vingt heures pour deux.", reponse={"question_id": r["question"]["id"], "sens": "accepte"},
                         jour="lundi", personnes=2, heure="vingt heures")
    assert r["faits"].get("reservation_mise_de_cote") == {**LA_MISE_DE_COTE, "jour": "lundi"}, r["faits"]
    assert "mise_de_cote" not in essai.etat
    assert (essai.etat.get("brouillon") or {}).get("jour") == "lundi", essai.etat
    assert not _demandes_pour_l_equipe(essai)


async def test_l3_l_le_oui_qui_redit_le_meme_jour_et_la_meme_heure_rend_la_mise_de_cote(salle, monkeypatch):
    """Témoin de (l) : « Oui, dimanche à vingt heures, c'est bien ça. » : rien de nouveau, la mise de côté est rendue comme au (h)."""
    essai = await _alice_samedi(salle, monkeypatch)
    r = await essai.tour(PHRASE_ANNULER_ET_EN_PLUS, **CASES_ANNULER_ET_EN_PLUS)
    r = await essai.tour("Oui, dimanche à vingt heures, c'est bien ça.", reponse={"question_id": r["question"]["id"], "sens": "accepte"}, jour="dimanche", heure="vingt heures")
    assert r["faits"].get("reservation_mise_de_cote") == LA_MISE_DE_COTE, r


# Reprise 6 de la réservation, questions (decisions-du-coordinateur.md, 03/12 02 h 48).
async def test_l3_k_une_autre_question_remplace_l_annulation_la_mise_de_cote_est_transmise_une_fois(salle, monkeypatch):
    """(1) Client « Annulez samedi et réservez-moi aussi dimanche… » … « Non attendez, on sera cinq samedi. » (une autre question, le changement de samedi, remplace celle de l'annulation) :
    dimanche n'est pas retiré en silence, il est transmis à l'équipe (même écriture que le « non »), une seule fois, même si la fin de l'appel est jouée ensuite."""
    essai = await _alice_samedi(salle, monkeypatch)
    r = await essai.tour(PHRASE_ANNULER_ET_EN_PLUS, **CASES_ANNULER_ET_EN_PLUS)
    r = await essai.tour("Non attendez, on sera cinq samedi.", personnes=5)
    assert (r.get("question") or {}).get("type") == "recap_modif", r
    r = await essai.tour("Euh, attendez.", reponse={"question_id": r["question"]["id"], "sens": "autre"})  # la question qui a remplacé l'annulation est posée : dimanche part chez l'équipe
    (transmise,) = _demandes_pour_l_equipe(essai)
    assert "dimanche" in transmise["objet"] and "Bob" in transmise["objet"], transmise
    assert "mise_de_cote" not in essai.etat
    _fin_de_l_appel(essai)
    assert len(_demandes_pour_l_equipe(essai)) == 1


async def test_l3_k_apres_la_reponse_autre_la_fin_de_l_appel_transmet_la_mise_de_cote(salle, monkeypatch):
    """(2) Client « … aussi dimanche… » … « Attendez, c'est possible dimanche au moins ? » (« autre », la question se ferme) … il raccroche : dimanche, resté gardé, est transmis à l'équipe."""
    essai = await _alice_samedi(salle, monkeypatch)
    r = await essai.tour(PHRASE_ANNULER_ET_EN_PLUS, **CASES_ANNULER_ET_EN_PLUS)
    await essai.tour("Attendez, c'est possible dimanche au moins ?", reponse={"question_id": r["question"]["id"], "sens": "autre"})
    assert not _demandes_pour_l_equipe(essai)
    _fin_de_l_appel(essai)
    (transmise,) = _demandes_pour_l_equipe(essai)
    assert "dimanche" in transmise["objet"], transmise


async def test_l3_k_apres_la_panne_la_fin_de_l_appel_transmet_la_mise_de_cote(salle, monkeypatch):
    """(2) Client « … aussi dimanche… » … « Oui. » (panne à l'annulation, la question se ferme) … il raccroche : dimanche est transmis à l'équipe."""
    from api.services.reservation.moteur import Resultat

    essai = await _alice_samedi(salle, monkeypatch)
    r = await essai.tour(PHRASE_ANNULER_ET_EN_PLUS, **CASES_ANNULER_ET_EN_PLUS)

    async def en_panne(numero):
        return Resultat("INDISPONIBLE", {}, "", None)

    monkeypatch.setattr(essai.source, "annuler", en_panne)
    await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    _fin_de_l_appel(essai)
    (transmise,) = _demandes_pour_l_equipe(essai)
    assert "dimanche" in transmise["objet"], transmise


# Septième audit de la réservation, suites (decisions-du-coordinateur.md, 03/12 03 h 06, points (m), (n), (o) ; applique (k) et P8 « rien de ce que le client a dit n'est perdu »).
async def test_l3_m_le_oui_avec_une_autre_heure_rend_la_mise_de_cote_avec_la_nouvelle_heure(salle, monkeypatch):
    """(m) Client « Annulez samedi et réservez-moi aussi dimanche à 20 h pour deux, au nom de Bob… » … « Oui, mais plutôt à 21 h. » : samedi est annulé ; la mise de côté est rendue AVEC la nouvelle
    heure par-dessus (le reste dit n'est pas perdu) ; Agent « Samedi est annulé. Je réserve dimanche à 21 h pour deux, au nom de Bob ? »"""
    essai = await _alice_samedi(salle, monkeypatch)
    r = await essai.tour(PHRASE_ANNULER_ET_EN_PLUS, **CASES_ANNULER_ET_EN_PLUS)
    r = await essai.tour("Oui, mais plutôt à vingt et une heures.", reponse={"question_id": r["question"]["id"], "sens": "accepte"}, heure="vingt et une heures")
    assert r["faits"].get("reservation_mise_de_cote") == {**LA_MISE_DE_COTE, "heure": "vingt et une heures"}, r["faits"]
    r = await essai.tour("", personnes=2, jour="dimanche", heure="vingt et une heures", nom="Bob", telephone="06 12 34 56 78")
    assert (r.get("question") or {}).get("type") == "recapitulatif", r
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["statut"] == "ENREGISTREE", r
    assert sorted(x["debut"].strftime("%H:%M") for x in await _les_reservations(salle) if x["prenom"] == "Bob") == ["20:00"], await _les_reservations(salle)  # la base dit l'UTC : 21 h à Paris


async def test_l3_m_le_oui_avec_un_autre_jour_rend_la_mise_de_cote_avec_le_nouveau_jour(salle, monkeypatch):
    """(m) « Oui, mais finalement plutôt lundi. » : la mise de côté est rendue avec lundi par-dessus ; l'heure, le nombre, le nom et le numéro dits restent."""
    essai = await _alice_samedi(salle, monkeypatch)
    r = await essai.tour(PHRASE_ANNULER_ET_EN_PLUS, **CASES_ANNULER_ET_EN_PLUS)
    r = await essai.tour("Oui, mais finalement plutôt lundi.", reponse={"question_id": r["question"]["id"], "sens": "accepte"}, jour="lundi")
    assert r["faits"].get("reservation_mise_de_cote") == {**LA_MISE_DE_COTE, "jour": "lundi"}, r["faits"]


async def test_l3_n_deux_demandes_distinctes_transmises_aucune_n_efface_l_autre(salle, monkeypatch):
    """(n) Client « Et aussi lundi pour trois. » (transmis) … « Annulez samedi et aussi dimanche… » … « Non. » : lundi ET dimanche sont transmis à l'équipe."""
    essai = await _alice_samedi(salle, monkeypatch)
    await essai.tour("Et aussi lundi à vingt heures pour trois.", jour="lundi", heure="vingt heures", personnes=3, en_plus_de_la_premiere=True)
    assert len(_demandes_pour_l_equipe(essai)) == 1
    r = await essai.tour(PHRASE_ANNULER_ET_EN_PLUS, **CASES_ANNULER_ET_EN_PLUS)
    await essai.tour("non", reponse={"question_id": r["question"]["id"], "sens": "refuse"})
    demandes = _demandes_pour_l_equipe(essai)
    assert len(demandes) == 2 and any("lundi" in x["objet"] for x in demandes) and any("dimanche" in x["objet"] for x in demandes), demandes


async def test_l3_n_la_fin_de_l_appel_ajoute_la_mise_de_cote_sans_effacer_la_demande_deja_transmise(salle, monkeypatch):
    """(n) « Et aussi lundi… » (transmis) … « Annulez samedi et aussi dimanche… » (gardé) … il raccroche : lundi ET dimanche sont transmis."""
    essai = await _alice_samedi(salle, monkeypatch)
    await essai.tour("Et aussi lundi à vingt heures pour trois.", jour="lundi", heure="vingt heures", personnes=3, en_plus_de_la_premiere=True)
    await essai.tour(PHRASE_ANNULER_ET_EN_PLUS, **CASES_ANNULER_ET_EN_PLUS)
    _fin_de_l_appel(essai)
    demandes = _demandes_pour_l_equipe(essai)
    assert len(demandes) == 2 and any("lundi" in x["objet"] for x in demandes) and any("dimanche" in x["objet"] for x in demandes), demandes


async def test_l3_n_la_meme_demande_redite_reste_une_seule(salle, monkeypatch):
    """Témoin de (n), décision de Pierre 02/12 21 h 45 « même refus, même transmission » : « Et aussi lundi pour trois. » dit deux fois : une seule entrée."""
    essai = await _alice_samedi(salle, monkeypatch)
    for _ in range(2):
        await essai.tour("Et aussi lundi à vingt heures pour trois.", jour="lundi", heure="vingt heures", personnes=3, en_plus_de_la_premiere=True)
    assert len(_demandes_pour_l_equipe(essai)) == 1


async def test_l3_o_au_clavier_la_transmission_de_fin_est_ecrite_dans_la_fiche_finale(salle, monkeypatch):
    """(o) Au clavier : la fin de la partie transmet la mise de côté gardée dans la fiche du point de reprise ; l'écriture finale (celle de ``complete_workflow_run_text_session``, qui fusionne
    ``gathered_context`` sur celui du dernier tour) la porte : même résultat qu'à la voix. Rien d'autre n'est écrasé."""
    import copy
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from api.services.apres_appel import rappels
    from api.services.workflow import text_chat_session_service as T

    essai = await _alice_samedi(salle, monkeypatch)
    await essai.tour("Et aussi lundi à vingt heures pour trois.", jour="lundi", heure="vingt heures", personnes=3, en_plus_de_la_premiere=True)
    await essai.tour(PHRASE_ANNULER_ET_EN_PLUS, **CASES_ANNULER_ET_EN_PLUS)
    en_base = copy.deepcopy(essai.fiche_de_l_appel)  # écrit à la fin du dernier tour
    en_base["autre_variable"] = "gardée"
    session = SimpleNamespace(checkpoint={"gathered_context": essai.fiche_de_l_appel}, session_data={}, workflow_run=SimpleNamespace(gathered_context=en_base, usage_info={}))
    issue = T.crochets.issue_de_fin(T._fiche_de_la_partie(session))  # la transmission de fin, dans la copie du point de reprise
    ecrit = T._build_text_chat_completion_write(text_session=session, completed_at=datetime.now(UTC), disposition="user_hangup", mapped_disposition="user_hangup", extracted={}, issue=issue)
    final = {**en_base, **ecrit["gathered_context"]}  # ce que fait la base
    demandes = [x for x in rappels.rappels_de(final) if rappels.origine(x) == rappels.ORIGINE_RESERVATION]
    assert len(demandes) == 2 and any("lundi" in x["objet"] for x in demandes) and any("dimanche" in x["objet"] for x in demandes), demandes
    assert final["autre_variable"] == "gardée"


def test_l3_vue_de_l_equipe_une_demande_de_reservation_de_plus_montre_ses_details():
    """Décision de Pierre 02/12 21 h 45 (la demande est transmise avec tous les détails dits), suite du 03/12 : Client « Et aussi lundi pour trois. » → la vue de l'équipe dit « Réservation de plus : … »
    avec l'objet (jour, heure, nombre, nom) et le numéro, jamais « appelant non vérifié »."""
    from api.services.apres_appel import rappels
    from api.services.equipe.vue_du_run import actions_pour_lequipe

    contexte = {rappels.CLE_RAPPEL: [{"origine": rappels.ORIGINE_RESERVATION, "mode": "rappel", "numero": "+33612345678", "objet": "3 personnes, lundi, vingt heures, Bob", "souhait": None}]}
    (action,) = actions_pour_lequipe(contexte)
    assert action.type == "rappel"
    assert action.detail.startswith("Réservation de plus") and "3 personnes, lundi, vingt heures, Bob" in action.detail and "+33612345678" in action.detail, action
    assert "non vérifié" not in action.detail
