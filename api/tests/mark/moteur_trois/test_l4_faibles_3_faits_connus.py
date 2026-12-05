"""[.mark] Lot 4, faibles 3, suite (coordinateur 05/12 07 h, Q-N13 appliquée en attendant Pierre) : une autre heure (ou un autre compte de personnes)
dans la relecture exigée ne la contredit QUE si elle n'est pas une valeur connue des faits du tour (``valeurs_des_faits``) ; la valeur exigée reste dite.

| Test | Ce qu'il prouve |
|---|---|
| ``test_une_valeur_des_faits_ne_contredit_pas`` | l'ancienne heure d'un changement, la fermeture, l'ancien compte, connus des faits : la relecture passe |
| ``test_une_valeur_hors_des_faits_contredit_toujours`` | une heure qu'aucun fait ne porte reste retenue ; un fait n'excuse jamais l'heure exigée absente (« à 19h45 » face à dix-neuf heures) |
"""

from __future__ import annotations

import pytest

from api.services.actions_communes.barriere_des_chiffres import porte_les_chiffres

COMMANDE = {"quand": "dix-neuf heures"}


@pytest.mark.parametrize(
    ("phrase", "attendus", "faits"),
    [
        ("Je passe votre retrait de dix-neuf heures à dix-neuf heures trente, c'est bon ?", {"quand": "dix-neuf heures trente"}, [{"quand_dit": "dix-neuf heures"}]),
        ("Prête à dix-neuf heures ; nous fermons à vingt-deux heures.", COMMANDE, [{"fermeture": "vingt-deux heures"}]),
        ("Votre table passe de quatre personnes à six personnes, à vingt heures, c'est bon ?", {"personnes": "6", "heure": "vingt heures"}, [{"personnes": 4}]),
        ("Je passe votre table de 20h à 21h, c'est bon ?", {"heure": "vingt et une heures"}, [{"heure_dite": "vingt heures"}]),
    ],
)
def test_une_valeur_des_faits_ne_contredit_pas(phrase, attendus, faits):
    assert porte_les_chiffres(phrase, attendus, faits=faits)


@pytest.mark.parametrize(
    ("phrase", "attendus", "faits"),
    [
        ("Prête à dix-neuf heures, ou vers 19h30.", COMMANDE, [{"fermeture": "vingt-deux heures"}]),
        ("Pour quatre personnes à 19h45, je confirme ?", {"personnes": "4", "heure": "dix-neuf heures"}, [{"heure_voulue": "19h45"}]),
        ("Prête à vingt-deux heures.", COMMANDE, [{"fermeture": "vingt-deux heures"}]),
        ("Pour six personnes à dix-neuf heures ?", {"personnes": "4", "heure": "dix-neuf heures"}, [{"fermeture": "vingt-deux heures"}]),
    ],
)
def test_une_valeur_hors_des_faits_contredit_toujours(phrase, attendus, faits):
    assert not porte_les_chiffres(phrase, attendus, faits=faits)
