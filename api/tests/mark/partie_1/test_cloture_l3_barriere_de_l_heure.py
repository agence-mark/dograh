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
