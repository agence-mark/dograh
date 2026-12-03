"""Barrière de l'heure (demande de Pierre, 02/12 23 h 10) : toutes les façons courantes de dire une heure et un nombre de personnes, seules et combinées.

Une ligne par phrase : l'heure attendue est dite (``valeur_dite_par_elle(..., "heure", ...)``), le nombre de personnes aussi (case ``nombre``) ;
puis des témoins : une heure ou un nombre JAMAIS dit reste refusé (« pour deux » n'est pas 20 h 02, « à deux » n'est pas 2 h).
La lecture est celle de ``forme.py``, partagée avec la commande.
"""

import pytest

from api.services.actions_communes.forme import CASE_D_UN_NOMBRE, valeur_dite_par_elle

# (phrase, heure dite "HH:MM" ou None, nombre de personnes dit ou None)
DITES = [
    ("vingt heures", "20:00", None),
    ("20 h", "20:00", None),
    ("20h", "20:00", None),
    ("20 h 30", "20:30", None),
    ("20h30", "20:30", None),
    ("vingt heures trente", "20:30", None),
    ("vingt heures et demie", "20:30", None),
    ("huit heures et demie du soir", "20:30", None),
    ("vingt heures et quart", "20:15", None),
    ("vingt et une heures moins le quart", "20:45", None),
    ("neuf heures moins le quart du soir", "20:45", None),
    ("vingt heures moins vingt", "19:40", None),
    ("midi", "12:00", None),
    ("midi et demi", "12:30", None),
    ("midi et quart", "12:15", None),
    ("minuit", "00:00", None),
    ("sept heures du soir", "19:00", None),
    ("pour deux", None, 2),
    ("à deux", None, 2),
    ("pour deux personnes", None, 2),
    ("nous serons quatre", None, 4),
    ("à vingt heures et demie pour deux", "20:30", 2),
    ("pour quatre à midi", "12:00", 4),
    ("à deux vers vingt heures", "20:00", 2),
    ("vingt heures, à deux", "20:00", 2),
    ("vingt heures pour quatre", "20:00", 4),
    ("pour deux à vingt heures trente", "20:30", 2),
    ("nous serons quatre à vingt heures et quart", "20:15", 4),
    ("huit heures et demie du soir, pour six personnes", "20:30", 6),
]

# (phrase, valeur jamais dite, case)
JAMAIS_DITES = [
    ("vingt heures, trente personnes", "20:30", "heure"),
    ("vingt heures pour trente personnes", "20:30", "heure"),
    ("pour deux", "20:02", "heure"),
    ("pour deux", "02:00", "heure"),
    ("vingt heures pour quatre", "20:04", "heure"),
    ("à deux", "02:00", "heure"),
    ("à deux", "14:00", "heure"),
    ("à vingt heures pour deux", "20:02", "heure"),
    ("à vingt heures et demie pour deux", "20:02", "heure"),
    ("à vingt heures et demie pour deux", "20:00", "heure"),
    ("pour quatre à midi", "04:00", "heure"),
    ("pour quatre à midi", "12:04", "heure"),
    ("vingt heures, à deux", "20:02", "heure"),
    ("vingt heures et quart", "20:00", "heure"),
    ("vingt heures et quart", "20:45", "heure"),
    ("vingt et une heures moins le quart", "21:45", "heure"),
    ("midi", "00:00", "heure"),
    ("minuit", "12:00", "heure"),
    ("vingt heures", "20:30", "heure"),
    ("vingt heures pour quatre", "2", CASE_D_UN_NOMBRE),
    ("vingt heures et demie", "30", CASE_D_UN_NOMBRE),
    ("pour deux", "4", CASE_D_UN_NOMBRE),
]


@pytest.mark.parametrize("phrase, heure, personnes", DITES, ids=[d[0] for d in DITES])
def test_l3_l_heure_et_le_nombre_dits_sont_dits(phrase, heure, personnes):
    if heure:
        assert valeur_dite_par_elle(heure, "heure", [phrase]), f"{heure} dite par « {phrase} »"
    if personnes:
        assert valeur_dite_par_elle(str(personnes), CASE_D_UN_NOMBRE, [phrase]), f"{personnes} personnes dites par « {phrase} »"


@pytest.mark.parametrize("phrase, valeur, case", JAMAIS_DITES, ids=[f"{p} -> {v}" for p, v, _ in JAMAIS_DITES])
def test_l3_une_heure_ou_un_nombre_jamais_dit_reste_refuse(phrase, valeur, case):
    assert not valeur_dite_par_elle(valeur, case, [phrase]), f"{valeur} ({case}) ne vaut pas « {phrase} »"


# Sens des heures dites (decisions-du-coordinateur.md, 02/12 23 h 38) : « matin » fixe une heure avant midi ; « soir », « après-midi » une heure du soir ;
# de 13 à 23 (ou 0, minuit) l'heure reste exacte ; de 1 à 12 sans précision elle vaut les deux moitiés ; « dans une heure » ne donne aucune heure.
# (phrase, heure dite "HH:MM")
SENS_DITES = [
    ("huit heures du matin", "08:00"),
    ("pour huit heures du matin", "08:00"),
    ("neuf heures du soir", "21:00"),
    ("vers huit heures et demie ce soir", "20:30"),
    ("à dix-neuf heures", "19:00"),
    ("13 h", "13:00"),
    ("deux heures de l'après-midi", "14:00"),
    ("huit heures", "08:00"),
    ("huit heures", "20:00"),
    ("à une heure", "13:00"),
    ("à une heure", "01:00"),
]

# (phrase, heure jamais dite "HH:MM")
SENS_JAMAIS_DITES = [
    ("huit heures du matin", "20:00"),
    ("pour huit heures du matin", "20:00"),
    ("neuf heures du soir", "09:00"),
    ("vers huit heures et demie ce soir", "08:30"),
    ("à dix-neuf heures", "07:00"),
    ("13 h", "01:00"),
    ("deux heures de l'après-midi", "02:00"),
    ("deux heures de l'après-midi", "12:00"),
    ("dans une heure", "13:00"),
    ("dans une heure", "01:00"),
    ("dans deux heures", "14:00"),
    ("dans deux heures", "02:00"),
]


@pytest.mark.parametrize("phrase, heure", SENS_DITES, ids=[f"{p} -> {h}" for p, h in SENS_DITES])
def test_l3_le_sens_du_matin_et_du_soir_garde_l_heure_dite(phrase, heure):
    assert valeur_dite_par_elle(heure, "heure", [phrase]), f"{heure} dite par « {phrase} »"


@pytest.mark.parametrize("phrase, heure", SENS_JAMAIS_DITES, ids=[f"{p} -> {h}" for p, h in SENS_JAMAIS_DITES])
def test_l3_le_sens_du_matin_et_du_soir_refuse_l_autre_moitie_du_jour(phrase, heure):
    assert not valeur_dite_par_elle(heure, "heure", [phrase]), f"{heure} ne vaut pas « {phrase} »"


# La lecture des heures ne s'applique qu'à la case de l'heure (même décision) : une adresse ou une consigne qui contient « midi » vérifie tous ses chiffres.
# Côté commande : la barrière de la commande (``valeur_pas_dans_ses_mots``, ses cases libres par défaut), heure de retrait comprise.
# (case, valeur écrite par l'agent, paroles, acceptée)
COMMANDE = [
    ("adresse", "14 rue du Midi", "Livrez au douze rue du Midi.", False),
    ("adresse", "12 rue du Midi", "Livrez au douze rue du Midi.", True),
    ("consigne_livreur", "code 4521 avant midi", "code 1234, sonnez avant midi", False),
    ("consigne_livreur", "code 1234 sonnez avant midi", "code 1234, sonnez avant midi", True),
    ("heure", "20:00", "Pour huit heures du matin.", False),
    ("heure", "08:00", "Pour huit heures du matin.", True),
]


@pytest.mark.parametrize("case, valeur, parole, acceptee", COMMANDE, ids=[f"{c}: {v}" for c, v, _, _ in COMMANDE])
def test_l3_commande_la_lecture_des_heures_ne_vaut_que_pour_la_case_de_l_heure(case, valeur, parole, acceptee):
    from api.services.actions_communes.barrieres import valeur_pas_dans_ses_mots

    refus = valeur_pas_dans_ses_mots({case: valeur}, [parole])
    assert (refus is None) is acceptee, f"{case} « {valeur} » pour « {parole} » : refus {refus}"


def test_l3_reservation_huit_heures_du_matin_refuse_vingt_heures():
    from api.services.actions_communes.barrieres import valeur_pas_dans_ses_mots
    from api.services.reservation.porte import CASES_LIBRES

    assert valeur_pas_dans_ses_mots({"heure": "20:00"}, ["Pour huit heures du matin."], cases=CASES_LIBRES) is not None
    assert valeur_pas_dans_ses_mots({"heure": "08:00"}, ["Pour huit heures du matin."], cases=CASES_LIBRES) is None


# Cas fins de la lecture des heures (decisions-du-coordinateur.md, 02/12 23 h 51) : « midi » avec « ce soir » se contredit ; « douze heures du matin / du soir » est ambigu ;
# la précision matin / soir se lit dans toute la parole, virgule comprise ; « nuit », « matinée » = matin, « soirée » = soir ; « d'ici une heure » = « dans une heure ».
# (phrase, heure dite "HH:MM") : les témoins verts, l'heure juste reste acceptée
CAS_FINS_DITES = [
    ("ce soir vers huit heures", "20:00"),
    ("Ce soir, vers huit heures", "20:00"),
    ("deux heures de l'après-midi", "14:00"),
    ("midi et demi", "12:30"),
    ("vers midi et demi", "12:30"),
    ("deux heures de la nuit", "02:00"),
    ("huit heures dans la matinée", "08:00"),
    ("huit heures dans la soirée", "20:00"),
]

# (phrase, heure jamais dite "HH:MM")
CAS_FINS_JAMAIS_DITES = [
    ("vers midi et demi ce soir", "12:30"),
    ("midi ce soir", "12:00"),
    ("douze heures du matin", "12:00"),
    ("douze heures du matin", "00:00"),
    ("douze heures du soir", "12:00"),
    ("douze heures du soir", "00:00"),
    ("Ce soir, vers huit heures", "08:00"),
    ("Deux heures… de la nuit", "14:00"),
    ("huit heures dans la matinée", "20:00"),
    ("huit heures dans la soirée", "08:00"),
    ("d'ici une heure", "13:00"),
    ("d'ici une heure", "01:00"),
]


@pytest.mark.parametrize("phrase, heure", CAS_FINS_DITES, ids=[f"{p} -> {h}" for p, h in CAS_FINS_DITES])
def test_l3_cas_fins_l_heure_juste_reste_acceptee(phrase, heure):
    assert valeur_dite_par_elle(heure, "heure", [phrase]), f"{heure} dite par « {phrase} »"


@pytest.mark.parametrize("phrase, heure", CAS_FINS_JAMAIS_DITES, ids=[f"{p} -> {h}" for p, h in CAS_FINS_JAMAIS_DITES])
def test_l3_cas_fins_l_heure_contradictoire_ou_ambigue_est_refusee(phrase, heure):
    assert not valeur_dite_par_elle(heure, "heure", [phrase]), f"{heure} ne vaut pas « {phrase} »"


# Quatrième audit de la réservation, suites (decisions-du-coordinateur.md, 03/12 01 h 50) : (a) « matin / soir » vaut pour toutes les heures de la parole sauf une heure qui porte sa propre
# précision ; (d) un délai (« dans les deux heures », « il y a deux heures »…) n'est pas une heure, « places » et « tables » comptent des personnes ; (e) « midi » d'un autre jour que ce soir.
SUITES_4_DITES = [
    ("Ce soir, pas à sept heures, plutôt à huit heures.", "20:00"),
    ("Ce soir, vers huit heures ou huit heures et demie", "20:30"),
    ("Ce soir, vers huit heures ou huit heures et demie", "20:00"),
    ("huit heures du matin ou neuf heures du soir", "08:00"),
    ("huit heures du matin ou neuf heures du soir", "21:00"),
    ("vingt heures trois places", "20:00"),
    ("vingt heures, trois tables", "20:00"),
    ("à deux heures", "14:00"),
    ("Ce soir c'est complet ? Alors demain midi.", "12:00"),
    ("samedi midi", "12:00"),
    ("Ce soir, vers huit heures", "20:00"),
]
SUITES_4_JAMAIS_DITES = [
    ("Ce soir, pas à sept heures, plutôt à huit heures.", "08:00"),
    ("Ce soir, vers huit heures ou huit heures et demie", "08:30"),
    ("huit heures du matin ou neuf heures du soir", "09:00"),
    ("vingt heures trois places", "20:03"),
    ("vingt heures, trois tables", "20:03"),
    ("dans les deux heures", "02:00"),
    ("dans les deux heures", "14:00"),
    ("d'ici à deux heures", "02:00"),
    ("d'ici à deux heures", "14:00"),
    ("dans environ deux heures", "14:00"),
    ("dans environ deux heures", "02:00"),
    ("en deux heures", "14:00"),
    ("en deux heures", "02:00"),
    ("il y a deux heures", "14:00"),
    ("il y a deux heures", "02:00"),
    ("vers midi et demi ce soir", "12:30"),
    ("midi ce soir", "12:00"),
]


@pytest.mark.parametrize("phrase, heure", SUITES_4_DITES, ids=[f"{p} -> {h}" for p, h in SUITES_4_DITES])
def test_l3_suites_audit_4_l_heure_dite_est_acceptee(phrase, heure):
    assert valeur_dite_par_elle(heure, "heure", [phrase]), f"{heure} dite par « {phrase} »"


@pytest.mark.parametrize("phrase, heure", SUITES_4_JAMAIS_DITES, ids=[f"{p} -> {h}" for p, h in SUITES_4_JAMAIS_DITES])
def test_l3_suites_audit_4_l_heure_jamais_dite_est_refusee(phrase, heure):
    assert not valeur_dite_par_elle(heure, "heure", [phrase]), f"{heure} ne vaut pas « {phrase} »"


# Cinquième audit de la réservation, suites (decisions-du-coordinateur.md, 03/12 02 h 11) : (g) « en plus » n'est pas un délai ; (j) « midi » ne se contredit avec « soir » que s'ils visent le
# même jour (un « soir » nié ou d'un autre jour ne compte pas) ; « places » et « tables » comptent des personnes, avec ou sans virgule.
SUITES_5_DITES = [
    ("Et en plus à vingt heures pour deux", "20:00"),
    ("Et en plus à vingt heures", "20:00"),
    ("Pas ce soir, plutôt ce midi", "12:00"),
    ("aujourd'hui midi", "12:00"),
    ("Ce soir c'est complet ? Alors demain midi.", "12:00"),
    ("vingt heures, trois places", "20:00"),
    ("vingt heures trois tables", "20:00"),
]
SUITES_5_JAMAIS_DITES = [
    ("Et en plus à vingt heures pour deux", "20:02"),
    ("Samedi soir vers midi", "12:00"),
    ("Samedi soir vers midi", "00:00"),
    ("vers midi et demi ce soir", "12:30"),
    ("midi ce soir", "12:00"),
    ("dans deux heures", "14:00"),
    ("en deux heures", "14:00"),
    ("vingt heures, trois places", "20:03"),
    ("vingt heures trois places", "20:03"),
    ("vingt heures, trois tables", "20:03"),
    ("vingt heures trois tables", "20:03"),
]


@pytest.mark.parametrize("phrase, heure", SUITES_5_DITES, ids=[f"{p} -> {h}" for p, h in SUITES_5_DITES])
def test_l3_suites_audit_5_l_heure_dite_est_acceptee(phrase, heure):
    assert valeur_dite_par_elle(heure, "heure", [phrase]), f"{heure} dite par « {phrase} »"


@pytest.mark.parametrize("phrase, heure", SUITES_5_JAMAIS_DITES, ids=[f"{p} -> {h}" for p, h in SUITES_5_JAMAIS_DITES])
def test_l3_suites_audit_5_l_heure_jamais_dite_est_refusee(phrase, heure):
    assert not valeur_dite_par_elle(heure, "heure", [phrase]), f"{heure} ne vaut pas « {phrase} »"
