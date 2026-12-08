"""[.mark] Une seule voix, lot E : la lecture sûre de la parole (E1 à E3, E5, E7, E8, E10, E13) : fonctions pures, sans base.

Plan : Labo-agent-vocal/plans/une-seule-voix/lot-e/2026-12-08-plan-lot-e-lecture-sure.md. Cas recopiés de ``lot-e/essais/``.
Rouges sur ``6dcb55c2a`` (E7 excepté : garde de non-régression, vert avant et après) : le module ``contexte_de_la_parole`` n'existe pas, les dates, heures, allergies et ``decouper`` lisent
encore une phrase niée, corrigée ou demandée comme dite. Les imports sont dans les tests : chaque exigence est rouge ou verte seule.
"""

from __future__ import annotations

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pytest

LOCAL = datetime(2026, 12, 8, 11, 0, tzinfo=ZoneInfo("Europe/Paris"))

# --------------------------------------------------------------------------- E1 : l'étiquette d'une mention

CAS_ETIQUETTE = [
("une regina","regina","dit"),
("pas de regina","regina","annule"),
("peut-être une regina","regina","hesite"),
("vous avez des regina ?","regina","question"),
("est-ce que vous avez la regina","regina","question"),
("une regina mais pas de calzone","regina","dit"),
("une regina mais pas de calzone","calzone","annule"),
("pas de problème, une regina","regina","dit"),
("à Chantilly, pas à Senlis","Chantilly","dit"),
("à Chantilly, pas à Senlis","Senlis","annule"),
("Senlis non pardon Chantilly","Senlis","annule"),
("Senlis non pardon Chantilly","Chantilly","dit"),
("deux regina, non pardon trois","regina","annule"),
("pas 20h, 21h","20h","annule"),
("pas 20h, 21h","21h","dit"),
("21h, pas 20h","21h","dit"),
("pas avant 20h","20h","dit"),
("20h non pardon 21h","20h","annule"),
("je crois samedi","samedi","hesite"),
("samedi je crois","samedi","hesite"),
("sauf samedi","samedi","annule"),
("non, une regina","regina","dit"),
("je veux plus de margherita","margherita","annule"),
("c'est ouvert samedi ?","samedi","question"),
("une calzone, finalement une regina","calzone","annule"),
("une calzone, finalement une regina","regina","dit"),
("une regina et une calzone","calzone","dit"),
("enlevez la regina","regina","annule"),
("une regina, non","regina","dit"),
]


@pytest.mark.parametrize("phrase, mention, attendu", CAS_ETIQUETTE)
def test_e1_etiquette(phrase, mention, attendu):
    from api.services import contexte_de_la_parole as c

    plat = c._plat(phrase)
    i = plat.find(c._plat(mention))
    assert i >= 0, (phrase, mention)
    assert c.etiquette(phrase, i, i + len(mention)) == attendu


# --------------------------------------------------------------------------- E2 : le jour (nié, corrigé, alternative)

D, T = date, time
CAS_JOUR = [("samedi",("RETENU",D(2026,12,12))),("pas samedi, dimanche",("RETENU",D(2026,12,13))),("samedi non pardon dimanche",("RETENU",D(2026,12,13))),
("dimanche, pas samedi",("RETENU",D(2026,12,13))),("vendredi ou samedi",("AMBIGU",None)),("finalement jeudi",("RETENU",D(2026,12,10))),
("pas ce samedi, l'autre",("INTROUVABLE",None)),("demain",("RETENU",D(2026,12,9))),("samedi 12 décembre",("RETENU",D(2026,12,12))),
("c'est ouvert samedi ?",("RETENU",D(2026,12,12))),("samedi mais pas à 20h, plutôt 21h",("RETENU",D(2026,12,12))),("2026-12-12",("INTROUVABLE",None))]


@pytest.mark.parametrize("phrase, attendu", CAS_JOUR)
def test_e2_date(phrase, attendu):
    from api.db.bases_clients.dates_futures import resoudre_une_date

    statut, jour = attendu
    r = resoudre_une_date(phrase, LOCAL)
    assert r.statut == statut, (phrase, r)
    if jour:
        assert r.jour == jour, (phrase, r)


# --------------------------------------------------------------------------- E3 : l'heure (niée, corrigée, alternative, faux ami « pas avant »)

CAS_HEURE = [("vers 20h",("RETENU",T(20))),("pas 20h, 21h",("RETENU",T(21))),("20h non pardon 21h",("RETENU",T(21))),("21h, pas 20h",("RETENU",T(21))),
("19h30 ou 20h",("AMBIGU",None)),("plutôt 21h",("RETENU",T(21))),("pas avant 20h",("RETENU",T(20))),("samedi mais pas à 20h, plutôt 21h",("RETENU",T(21))),
("2026-11-17T19:00:00",("INTROUVABLE",None)),("19:30",("RETENU",T(19,30))),("sept heures",("AMBIGU",None)),("dans deux heures",("INTROUVABLE",None)),
("midi et demi",("RETENU",T(12,30))),("20h ou 20h",("RETENU",T(20)))]


@pytest.mark.parametrize("phrase, attendu", CAS_HEURE)
def test_e3_heure(phrase, attendu):
    from api.db.bases_clients.dates_futures import resoudre_l_heure

    statut, heure = attendu
    r = resoudre_l_heure(phrase)
    assert r.statut == statut, (phrase, r)
    if heure:
        assert r.heure == heure, (phrase, r)


# --------------------------------------------------------------------------- E4, E5 : l'allergie (négation, contraste, question, signalement fort)

CAS_ALLERGIE = [
("je suis pas allergique au gluten mais au lait",["lait"]),
("pas allergique aux noix par contre au lait si",["lait"]),
("je suis plus allergique au lait",None),
("je ne suis plus allergique au lait",None),
("je n'ai jamais été allergique",None),
("vous avez la liste des allergies ?",None),
("est-ce que vous gérez les allergies",None),
("vous avez quoi sans gluten je suis allergique",["gluten"]),
("vous avez des plats sans gluten ? je suis allergique",["gluten"]),
("allergique au beurre",["lait"]),
("je suis allergique aux noix de saint-jacques",["mollusques"]),
("allergique au beurre de cacahuète",["arachides"]),
("je suis allergique au gluten mais pas au lait",["gluten"]),
("je suis allergique au gluten, au lait aussi",["gluten","lait"]),
("le gluten, j'y suis allergique",["gluten"]),
("pas d'allergie, une regina avec du fromage",["lait"]),  # lot R3, D-15 : « fromage » est hors du complément nié, la famille est dite (fausse alerte acceptée)
("pas d'allergie, je suis juste intolérant au lactose",["lait"]),
("je crois que je suis allergique au gluten",["gluten"]),
("mon fils est allergique à l'arachide",["arachides"]),
("je ne suis pas allergique",None),
("aucune allergie",None),
("non, pas d'allergie",None),
("je ne suis pas allergique mais ma fille est allergique aux noix",["fruits_a_coque"]),
("je ne suis pas allergique aux noix mais allergique au lait",["lait"]),
("pas d'allergie aux noix",None),
("une pizza au fromage",None),
("je ne supporte pas le lait",["lait"]),
("je suis allergique aux noix",["fruits_a_coque"]),
("je suis allergique",[]),
("pas allergique au gluten, ni au lait",None),
("allergique au gluten et aux noix de coco",["gluten","non_precisee"]),  # lot R3, D-16 : « coco » est hors des quatorze, il donne « non précisée »
("je suis allergique au gluten et au lait",["gluten","lait"]),
]


@pytest.mark.parametrize("phrase, attendu", CAS_ALLERGIE)
def test_e5_allergie(phrase, attendu):
    from api.services.restauration.carte_et_allergenes.signalements import signalement_d_allergie

    assert signalement_d_allergie(phrase) == attendu, phrase


# --------------------------------------------------------------------------- E7 : une phrase ordinaire donne le même résultat qu'avant le lot

# Valeurs relevées sur ``6dcb55c2a`` (avant le lot), instant fixe : 08/12/2026 11 h, Paris. Écrites en dur : jamais recalculées.
DATES_ORDINAIRES = [
    ('demain', ('RETENU', date(2026, 12, 9), (date(2026, 12, 9),))),
    ('après-demain', ('RETENU', date(2026, 12, 10), (date(2026, 12, 10),))),
    ('samedi', ('RETENU', date(2026, 12, 12), (date(2026, 12, 12),))),
    ('dimanche prochain', ('AMBIGU', None, (date(2026, 12, 13), date(2026, 12, 20)))),
    ('mardi', ('AMBIGU', None, (date(2026, 12, 8), date(2026, 12, 15)))),
    ('mercredi', ('RETENU', date(2026, 12, 9), (date(2026, 12, 9),))),
    ('jeudi soir', ('RETENU', date(2026, 12, 10), (date(2026, 12, 10),))),
    ('vendredi 11 décembre', ('RETENU', date(2026, 12, 11), (date(2026, 12, 11),))),
    ('le 24 décembre', ('RETENU', date(2026, 12, 24), (date(2026, 12, 24),))),
    ('le vingt-quatre décembre', ('RETENU', date(2026, 12, 24), (date(2026, 12, 24),))),
    ('lundi quinze', ('AMBIGU', None, (date(2026, 12, 15),))),
    ('ce soir', ('RETENU', date(2026, 12, 8), (date(2026, 12, 8),))),
    ("aujourd'hui", ('RETENU', date(2026, 12, 8), (date(2026, 12, 8),))),
    ('dans trois jours', ('RETENU', date(2026, 12, 11), (date(2026, 12, 11),))),
    ('dans une semaine', ('RETENU', date(2026, 12, 15), (date(2026, 12, 15),))),
    ('le 3 janvier', ('RETENU', date(2027, 1, 3), (date(2027, 1, 3),))),
    ('mardi dix-sept novembre', ('AMBIGU', None, (date(2026, 12, 8), date(2026, 12, 15), date(2027, 11, 17)))),
    ('samedi prochain', ('AMBIGU', None, (date(2026, 12, 12), date(2026, 12, 19)))),
    ('ce week-end', ('AMBIGU', None, (date(2026, 12, 12), date(2026, 12, 13)))),
    ('demain soir à 20 h', ('RETENU', date(2026, 12, 9), (date(2026, 12, 9),))),
    ('pour vendredi', ('RETENU', date(2026, 12, 11), (date(2026, 12, 11),))),
    ('le premier janvier', ('RETENU', date(2027, 1, 1), (date(2027, 1, 1),))),
    ('mercredi 9', ('RETENU', date(2026, 12, 9), (date(2026, 12, 9),))),
    ('semaine prochaine', ('INTROUVABLE', None, ())),
    ('hier', ('INTROUVABLE', None, ())),
    ('dimanche 13 décembre', ('RETENU', date(2026, 12, 13), (date(2026, 12, 13),))),
    ('jeudi 10', ('RETENU', date(2026, 12, 10), (date(2026, 12, 10),))),
    ('le 12', ('RETENU', date(2026, 12, 12), (date(2026, 12, 12),))),
    ('le 15 décembre à 19 h', ('RETENU', date(2026, 12, 15), (date(2026, 12, 15),))),
    ('samedi soir', ('RETENU', date(2026, 12, 12), (date(2026, 12, 12),))),
    ('lundi prochain', ('AMBIGU', None, (date(2026, 12, 14), date(2026, 12, 21)))),
    ('fin décembre', ('INTROUVABLE', None, ())),
]
HEURES_ORDINAIRES = [
    ('20h', ('RETENU', time(20, 0), (time(20, 0),))),
    ('19 h 30', ('RETENU', time(19, 30), (time(19, 30),))),
    ('sept heures et demie du soir', ('RETENU', time(19, 30), (time(19, 30),))),
    ('midi', ('RETENU', time(12, 0), (time(12, 0),))),
    ('minuit', ('RETENU', time(0, 0), (time(0, 0),))),
    ('20 heures moins le quart', ('RETENU', time(19, 45), (time(19, 45),))),
    ('huit heures', ('AMBIGU', None, (time(8, 0), time(20, 0)))),
    ('vingt heures', ('RETENU', time(20, 0), (time(20, 0),))),
    ('dix-neuf heures trente', ('RETENU', time(19, 30), (time(19, 30),))),
    ('12h30', ('RETENU', time(12, 30), (time(12, 30),))),
    ('8h du matin', ('RETENU', time(8, 0), (time(8, 0),))),
    ("trois heures de l'après-midi", ('RETENU', time(15, 0), (time(15, 0),))),
    ('dans deux heures', ('INTROUVABLE', None, ())),
    ('demain soir', ('INTROUVABLE', None, ())),
    ('18:45', ('RETENU', time(18, 45), (time(18, 45),))),
    ('21 h', ('RETENU', time(21, 0), (time(21, 0),))),
    ('à 19h', ('RETENU', time(19, 0), (time(19, 0),))),
    ('vers 20 h 15', ('RETENU', time(20, 15), (time(20, 15),))),
    ('quatorze heures', ('RETENU', time(14, 0), (time(14, 0),))),
    ('midi et demi', ('RETENU', time(12, 30), (time(12, 30),))),
    ('6 heures du soir', ('RETENU', time(18, 0), (time(18, 0),))),
    ('22h', ('RETENU', time(22, 0), (time(22, 0),))),
    ('neuf heures du soir', ('RETENU', time(21, 0), (time(21, 0),))),
    ('onze heures', ('AMBIGU', None, (time(11, 0), time(23, 0)))),
    ('14h30', ('RETENU', time(14, 30), (time(14, 30),))),
    ('samedi à 20h', ('RETENU', time(20, 0), (time(20, 0),))),
    ('pour 19h45', ('RETENU', time(19, 45), (time(19, 45),))),
    ('dix heures et quart', ('AMBIGU', None, (time(10, 15), time(22, 15)))),
    ('deux heures', ('INTROUVABLE', None, ())),
    ('16h', ('RETENU', time(16, 0), (time(16, 0),))),
    ('sept heures', ('AMBIGU', None, (time(7, 0), time(19, 0)))),
    ('la veille', ('INTROUVABLE', None, ())),
]


@pytest.mark.parametrize("phrase, attendu", DATES_ORDINAIRES)
def test_e7_dates_sans_changement(phrase, attendu):
    from api.db.bases_clients.dates_futures import resoudre_une_date

    r = resoudre_une_date(phrase, LOCAL)
    assert (r.statut, r.jour, tuple(r.candidats)) == attendu, phrase


@pytest.mark.parametrize("phrase, attendu", HEURES_ORDINAIRES)
def test_e7_heures_sans_changement(phrase, attendu):
    from api.db.bases_clients.dates_futures import resoudre_l_heure

    r = resoudre_l_heure(phrase)
    assert (r.statut, r.heure, tuple(r.candidats)) == attendu, phrase


# --------------------------------------------------------------------------- E8 : les faux amis des allergènes (E-D8)

def test_e8_faux_amis():
    from api.services.restauration.carte_et_allergenes.signalements import codes_dits

    assert codes_dits("noix de saint-jacques")[0] == ["mollusques"]
    assert codes_dits("beurre de cacahuète")[0] == ["arachides"]
    assert codes_dits("beurre")[0] == ["lait"]
    assert codes_dits("noix de coco")[0] == []


# --------------------------------------------------------------------------- E10 : « plus » ne coupe pas après un verbe, coupe quand il ajoute

def test_e10_plus():
    from api.services.commande.lecture import decouper

    assert len(decouper("je veux plus de margherita")) == 1
    assert len(decouper("une regina plus une calzone")) == 2


# --------------------------------------------------------------------------- E13 : Gemma sait lire la ligne du souffle (§ 13)

def test_e13_la_consigne_lit_la_ligne_du_souffle():
    from api.services.gabarits.restauration.textes.banc import prompt

    texte = prompt("commande")
    assert "hésite : A ou B" in texte
    assert "D'après ce que le code a lu" in texte
