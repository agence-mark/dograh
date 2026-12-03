"""[.mark] Lot 7b, lignes 26 et 67 (Q1 = A) : le refus de la réservation (complet, une seule réservation par appel) est dit par le modèle, le code ne le dit plus d'avance.

26. Client « Une table pour quatre samedi à vingt heures » (la salle se remplit avant son « oui »). Avant : le code dit « Nous ne pouvons pas à cette heure-là. Je peux vous proposer … » ;
    après : le modèle dit le refus et propose les horaires libres avec ses mots, d'après ``faits.horaires_libres`` (la barrière des chiffres les laisse passer).
67. Client « Annulez samedi et réservez-moi dimanche ». Avant : le code dit « Je ne peux prendre qu'une réservation par appel… Je vous passe à l'équipe » et le tour s'arrête là,
    le transfert promis n'est jamais demandé au modèle ; après : le modèle reçoit le fait et la consigne « ta demande est transmise, l'équipe rappelle » (seulement si la transmission est faite), il dit le refus et la suite.
"""

from __future__ import annotations

from api.db.bases_clients.restauration_reservation import creer_reservation
from api.services.actions_communes import parole as PAROLE
from api.services.actions_communes.barriere_des_chiffres import chiffre_dans_la_phrase
from api.services.actions_communes.du import faits_du_refus
from api.services.reservation import porte as PORTE
from api.services.workflow import parole_de_la_fiche as PF
from api.tests.mark.partie_1.porte_essai_reservation import EssaiReservation
from api.tests.mark.partie_1.test_l07_reservation import MOTS
from api.tests.mark import test_base_client as _BASE
from api.tests.mark import test_restauration_reservation as _RESA
from api.tests.mark.test_restauration_reservation import demande

base_essai, base_prete, salle = _BASE.base_essai, _BASE.base_prete, _RESA.salle  # les fixtures du classeur, reprises sans import inutile


async def test_26_complet_le_modele_dit_le_refus_et_propose_les_horaires_libres(salle, monkeypatch):
    essai = EssaiReservation(salle, monkeypatch)
    r = await essai.tour(MOTS, personnes=4, jour="samedi", heure="vingt heures", nom="Alice")
    q = r["question"]
    for i, (couverts, tel) in enumerate(((2, "+33600000001"), (2, "+33600000002"), (4, "+33600000003"), (6, "+33600000004"))):  # quelqu'un d'autre prend la salle
        assert (await creer_reservation(salle.c, salle.a, demande(couverts=couverts, telephone=tel, appel_id=f"p{i}"))).statut == "ENREGISTREE"
    r = await essai.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    assert not (essai.fiche_de_l_appel.get(PORTE.CLE_TEXTES_DU_CODE) or {}).get("avant"), essai.fiche_de_l_appel.get(PORTE.CLE_TEXTES_DU_CODE)  # le code ne dit pas le refus
    libres = r["faits"]["horaires_libres"]
    assert libres and all(isinstance(h, str) and h for h in libres), r
    d = PF.decider_apres_la_fiche(essai.fiche_de_l_appel, r, {"a_dire": "Cette heure est complète, mais j'ai de la place à d'autres heures."})
    assert d.mode != PAROLE.A_DIRE_SEUL, d
    dite = f"Cette heure est complète, mais j'ai {libres[0]}, ça vous irait ?"
    assert not chiffre_dans_la_phrase(dite, faits=faits_du_refus(r)), "les horaires libres sont des faits du retour : la barrière les laisse passer"


async def test_67_une_seule_reservation_vivante_par_appel_sans_annulation_la_seconde_est_refusee(salle, monkeypatch):
    """R-2 (02/12, 02-reservation case 17 et RI2) : l'attendu a changé (avant : même après une annulation, refus et transmission à l'équipe ; voir le test suivant). Ce qui reste vrai :
    SANS annulation, « et aussi dimanche » ne crée jamais une seconde réservation vivante ; sans la case ``en_plus_de_la_premiere`` c'est un déplacement de la première (avec la case : refus et transmission, voir 67c)."""
    essai = EssaiReservation(salle, monkeypatch)
    r = await essai.tour(MOTS, personnes=4, jour="samedi", heure="vingt heures", nom="Alice")
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["statut"] == "ENREGISTREE", r
    r = await essai.tour("et aussi dimanche à vingt heures pour deux au nom de Bob", personnes=2, jour="dimanche", heure="vingt heures", nom="Bob")
    if (r.get("question") or {}).get("id"):
        r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert await essai.nombre_de_reservations() == 1  # jamais deux vivantes : la seconde demande n'a fait que changer la première
    assert not (essai.fiche_de_l_appel.get(PORTE.CLE_TEXTES_DU_CODE) or {}).get("avant"), essai.fiche_de_l_appel.get(PORTE.CLE_TEXTES_DU_CODE)  # le code ne dit rien


async def _alice_samedi(salle, monkeypatch, **options):
    essai = EssaiReservation(salle, monkeypatch, **options)
    r = await essai.tour(MOTS, personnes=4, jour="samedi", heure="vingt heures", nom="Alice")
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["statut"] == "ENREGISTREE", r
    return essai


async def _et_aussi_dimanche(essai, parole="Et aussi dimanche à vingt heures pour deux, au nom de Bob."):
    """Le modèle remplit la case ``en_plus_de_la_premiere`` : « et aussi … », une réservation DE PLUS (décision de Pierre 02/12 21 h 45)."""
    r = await essai.tour(parole, personnes=2, jour="dimanche", heure="vingt heures", nom="Bob", en_plus_de_la_premiere=True)
    if (r.get("question") or {}).get("id"):
        r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    return r


async def _les_reservations(salle):
    return [dict(x) for x in await salle.c.fetch("SELECT numero, debut, couverts, prenom, statut FROM mark.resto_reservation")]


def _demandes_pour_l_equipe(essai):
    from api.services.apres_appel import rappels

    return [x for x in essai.fiche_de_l_appel.get(rappels.CLE_RAPPEL) or [] if rappels.origine(x) == rappels.ORIGINE_RESERVATION]


async def test_67c_et_aussi_dimanche_ne_remplace_jamais_la_premiere_la_demande_est_transmise(salle, monkeypatch):
    """Décision de Pierre du 02/12 21 h 45 (seconde réservation sans annulation) : Client « Une table samedi à vingt heures pour quatre, au nom d'Alice. » … « Oui. » …
    « Et aussi dimanche à vingt heures pour deux, au nom de Bob. » : la réservation d'Alice reste intacte ; le refus est un fait rendu au modèle (le code ne dit rien) ;
    la demande est écrite pour l'équipe dans les rappels de l'appel avec tout ce qui a été dit (jour, heure, personnes, nom, numéro). Le modèle remplit ``en_plus_de_la_premiere``."""
    essai = await _alice_samedi(salle, monkeypatch)
    avant = await _les_reservations(salle)
    r = await _et_aussi_dimanche(essai)
    assert await _les_reservations(salle) == avant, r  # Alice intacte, aucune seconde
    assert r["faits"].get("transmise_a_l_equipe") is True, r  # un fait rendu au modèle : il dit le refus et la transmission
    assert "une réservation par appel" in str(r.get("a_faire")), r
    assert not (essai.fiche_de_l_appel.get(PORTE.CLE_TEXTES_DU_CODE) or {}).get("avant")  # le code ne dit rien
    assert len(_demandes_pour_l_equipe(essai)) == 1


async def test_67d_la_demande_transmise_porte_tous_les_details_dits(salle, monkeypatch):
    """Le jour, l'heure, le nombre de personnes, le nom ET le numéro sont écrits : l'équipe n'a rien à redemander (décision de Pierre 02/12 21 h 45)."""
    essai = await _alice_samedi(salle, monkeypatch)
    await _et_aussi_dimanche(essai)
    (demande,) = _demandes_pour_l_equipe(essai)
    objet = str(demande["objet"])
    assert all(m in objet for m in ("dimanche", "Bob", "2 personnes")) and ("20" in objet or "vingt" in objet), objet
    assert demande["numero"] == "+33612345678", demande


async def test_67e_sans_numero_la_demande_est_ecrite_mais_l_equipe_ne_rappelle_pas(salle, monkeypatch):
    """RI7 / INV-41 : « l'équipe vous rappelle » n'est dit que si un numéro accompagne la demande ; sans numéro, la demande reste écrite pour l'équipe, aucun fait de rappel."""
    essai = await _alice_samedi(salle, monkeypatch)
    monkeypatch.setattr(PORTE, "_numero_de_rappel", lambda ctx: None)
    r = await _et_aussi_dimanche(essai)
    assert len(_demandes_pour_l_equipe(essai)) == 1 and _demandes_pour_l_equipe(essai)[0]["numero"] is None
    assert "transmise_a_l_equipe" not in r["faits"], r["faits"]
    consigne = str(r.get("a_faire")).lower()
    assert "une réservation par appel" in consigne and "rappelle" not in consigne, consigne


async def test_67f_le_client_insiste_meme_refus_la_demande_n_est_transmise_qu_une_fois(salle, monkeypatch):
    essai = await _alice_samedi(salle, monkeypatch)
    avant = await _les_reservations(salle)
    premier = await _et_aussi_dimanche(essai)
    second = await _et_aussi_dimanche(essai, "Si, je veux aussi dimanche à vingt heures pour deux, au nom de Bob.")
    assert await _les_reservations(salle) == avant, second
    assert len(_demandes_pour_l_equipe(essai)) == 1, _demandes_pour_l_equipe(essai)
    assert second["faits"].get("transmise_a_l_equipe") is True and second["statut"] == premier["statut"], (premier, second)
    assert "une réservation par appel" in str(second.get("a_faire")), second


async def test_67g_temoin_plutot_dimanche_sans_la_case_reste_un_deplacement(salle, monkeypatch):
    """Case 13 de 02-reservation, comportement gardé : sans ``en_plus_de_la_premiere``, « plutôt dimanche » déplace la réservation ; rien n'est transmis."""
    essai = await _alice_samedi(salle, monkeypatch)
    r = await essai.tour("plutôt dimanche à vingt heures pour deux", personnes=2, jour="dimanche", heure="vingt heures")
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    lignes = await _les_reservations(salle)
    assert len(lignes) == 1 and lignes[0]["couverts"] == 2 and lignes[0]["prenom"] == "Alice", lignes
    assert "transmise_a_l_equipe" not in r["faits"] and not _demandes_pour_l_equipe(essai), r["faits"]


async def test_67b_apres_une_annulation_dans_l_appel_la_nouvelle_reservation_se_prend(salle, monkeypatch):
    """R-2 (02/12, case 17) : Client « Une table pour quatre samedi à vingt heures. » / « J'annule. » / « Plutôt dimanche pour deux, au nom de Bob. » : la nouvelle est prise (relecture, « oui »),
    une seule vivante ; plus de refus ni de transmission à l'équipe (Pierre F / E30 défait)."""
    from api.services.apres_appel import rappels

    essai = EssaiReservation(salle, monkeypatch)
    r = await essai.tour(MOTS, personnes=4, jour="samedi", heure="vingt heures", nom="Alice")
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    r = await essai.tour("j'annule", annuler_une_reservation_enregistree=True)
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["statut"] == "ANNULEE", r
    r = await essai.tour("et plutôt dimanche à vingt heures pour deux au nom de Bob", personnes=2, jour="dimanche", heure="vingt heures", nom="Bob")
    assert r["question"]["type"] == "recapitulatif", r  # la nouvelle réservation passe par la relecture, comme toute réservation
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["statut"] == "ENREGISTREE" and await essai.nombre_de_reservations() == 2, r
    assert "transmise_a_l_equipe" not in r["faits"] and not any(rappels.origine(x) == rappels.ORIGINE_RESERVATION for x in essai.fiche_de_l_appel.get(rappels.CLE_RAPPEL) or []), r["faits"]
    assert not (essai.fiche_de_l_appel.get(PORTE.CLE_TEXTES_DU_CODE) or {}).get("avant")


