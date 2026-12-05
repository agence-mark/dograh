"""[.mark] Lot 4, faibles 3 de la barrière des chiffres (moyen ancien de ``porte_les_chiffres``, audit de faibles-2, décisions du coordinateur 05/12 04 h 03).

La relecture exigée par le code (``chiffres_exiges``) n'était contrôlée que par la PRÉSENCE des nombres : une heure dite par le client et répétée par
l'agent passait à la place de l'heure du code (« 19h45 » porte le 19 de « dix-neuf heures »). Règle : la phrase porte la valeur exigée, avec son
genre (une heure par une heure dite, un montant par de l'argent, un compte par un nombre qui n'est ni une heure ni une durée), ET elle ne porte pas
une autre valeur du même genre qui la contredit (une autre heure ; un autre compte de personnes). La valeur dite par le client n'excuse jamais une
valeur exigée par le code.

| Test | Ce qu'il prouve |
|---|---|
| ``test_l_heure_du_client_ne_remplace_pas_celle_du_code`` | Client « On sera quatre, vers 19h45 » / code à dix-neuf heures : « à 19h45 », « dix-neuf heures quarante-cinq » retenues |
| ``test_une_autre_heure_dite_contredit`` | toute autre heure de la phrase, en chiffres ou en lettres (« sept heures et demie du soir », « 20 h ») : retenue |
| ``test_l_heure_exigee_est_portee_par_une_heure`` | « 20h » exigé : « Comptez vingt minutes », « Pour vingt personnes » ne la portent pas |
| ``test_le_compte_et_le_montant_gardent_leur_genre`` | un compte porté par une heure, un montant porté par une heure, un autre compte de personnes : retenus |
| ``test_les_relectures_justes_passent`` | garde (aucun faux refus neuf) : l'heure du code en lettres, en chiffres, avec les personnes, midi, le montant |
"""

from __future__ import annotations

import pytest

from api.services.actions_communes.barriere_des_chiffres import porte_les_chiffres

RESERVATION = {"personnes": "4", "heure": "dix-neuf heures"}
COMMANDE = {"quand": "dix-neuf heures"}


# Audit de faibles-2 (05/12 04 h 03) : Client « On sera quatre, vers 19h45 » / code à « dix-neuf heures » / Agent « Pour quatre personnes à 19h45, je confirme ? » passait.
@pytest.mark.parametrize(
    ("phrase", "attendus"),
    [
        ("Pour quatre personnes à 19h45, je confirme ?", RESERVATION),
        ("Pour quatre personnes à dix-neuf heures quarante-cinq, je confirme ?", RESERVATION),
        ("Pour quatre personnes à 19 h 45, je confirme ?", RESERVATION),
        ("Votre commande sera prête à 19h45.", COMMANDE),
        ("Votre commande sera prête à dix-neuf heures quarante-cinq.", COMMANDE),
        ("Votre commande sera prête vers dix-neuf heures et quart.", COMMANDE),
    ],
)
def test_l_heure_du_client_ne_remplace_pas_celle_du_code(phrase, attendus):
    assert not porte_les_chiffres(phrase, attendus)


@pytest.mark.parametrize(
    "phrase",
    [
        "Votre commande sera prête à dix-neuf heures, ou sept heures et demie du soir.",
        "Votre commande sera prête à dix-neuf heures, ou plutôt 20 h.",
        "Prête à dix-neuf heures, livrée vers vingt heures.",
        "Prête à dix-neuf heures, ou vers 19h30.",
    ],
)
def test_une_autre_heure_dite_contredit(phrase):
    assert not porte_les_chiffres(phrase, COMMANDE)


# Faible de l'audit de faibles-2 : une valeur exigée en chiffres (« 20h ») devenait le nombre 20.
@pytest.mark.parametrize(
    ("phrase", "attendus"),
    [
        ("Comptez vingt minutes.", {"quand": "20h"}),
        ("Comptez vingt minutes.", {"quand": "vingt heures"}),
        ("Pour vingt personnes, je confirme ?", {"personnes": "20", "heure": "vingt heures"}),
        ("Pour vingt personnes, je confirme ?", {"personnes": "20", "heure": "20 h"}),
    ],
)
def test_l_heure_exigee_est_portee_par_une_heure(phrase, attendus):
    assert not porte_les_chiffres(phrase, attendus)


@pytest.mark.parametrize(
    ("phrase", "attendus"),
    [
        ("Samedi vingt heures, au nom de Paul, je confirme ?", {"personnes": "20", "heure": "vingt heures"}),  # les personnes ne sont pas dites
        ("Samedi quatre décembre, dix-neuf heures, pour six personnes ?", RESERVATION),  # client « on sera six » ; code à quatre
        ("Pour quatre, dix-neuf heures, soit six couverts ?", RESERVATION),
        ("Vous voulez annuler la commande de douze heures ?", {"montant": "douze euros"}),  # le montant n'est pas dit en argent
        ("Midi, ou plutôt vingt heures.", {"heure": "midi"}),
    ],
)
def test_le_compte_et_le_montant_gardent_leur_genre(phrase, attendus):
    assert not porte_les_chiffres(phrase, attendus)


@pytest.mark.parametrize(
    ("phrase", "attendus"),
    [
        ("Pour quatre personnes à dix-neuf heures, je confirme ?", RESERVATION),
        ("Pour 4 personnes à 19h, je confirme ?", RESERVATION),
        ("Pour quatre à 19 h, au nom de Paul.", RESERVATION),
        ("Samedi dix-neuf heures pour quatre, au nom de Paul.", RESERVATION),
        ("Pour quatre, dix-neuf heures samedi, au nom de Paul.", RESERVATION),
        ("Pour deux adultes et deux enfants, quatre personnes à dix-neuf heures.", RESERVATION),
        ("Votre commande sera prête à dix-neuf heures, dans quarante-cinq minutes.", COMMANDE),
        ("Votre commande sera prête à 19h.", COMMANDE),
        ("C'est noté, prête vendredi treize novembre à dix-neuf heures trente.", {"quand": "vendredi treize novembre à dix-neuf heures trente"}),
        ("Pour vingt personnes à vingt heures, je confirme ?", {"personnes": "20", "heure": "vingt heures"}),
        ("Pour quatre-vingts, vingt heures.", {"personnes": "80", "heure": "vingt heures"}),
        ("Midi, au nom de Paul.", {"heure": "midi", "personnes": None}),
        ("Votre menu midi, prêt à dix-neuf heures.", COMMANDE),
        ("Vous voulez annuler la commande de douze euros ?", {"montant": "douze euros"}),
        ("Cela fait vingt-quatre euros cinquante.", {"montant": "vingt-quatre euros cinquante"}),
        ("Un billet de vingt.", {"rendu": "un billet de vingt euros"}),
        ("Livrée au 12 rue des Lilas à dix-neuf heures.", {"quand": "dix-neuf heures", "adresse": "12 rue des Lilas"}),
        ("Elle sera prête dans deux heures.", {"quand": "dans deux heures"}),
    ],
)
def test_les_relectures_justes_passent(phrase, attendus):
    assert porte_les_chiffres(phrase, attendus)
