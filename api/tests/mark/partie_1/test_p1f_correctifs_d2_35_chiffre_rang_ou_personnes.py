"""[.mark] Correctifs D2 (02/12), point 35 de l'audit de Pierre : dans ``moteur.choisir_le_candidat``, un chiffre comptait toujours comme un RANG (« 3 » = la troisième) :
« celle de 3 personnes » désignait la troisième réservation de la liste, pas celle de trois personnes. Décision : un chiffre n'est un rang que SEUL (« la troisième », « 3 »,
« la 3 ») ; accompagné d'un mot de nombre de personnes, d'heure, de mois ou de jour, c'est une valeur.

Lecteurs de ``choisir_le_candidat`` (``git grep``) : la porte de la réservation (choix d'une réservation à modifier ou annuler) ; pas d'autre.
"""

from __future__ import annotations

import pytest

from api.services.reservation.moteur import choisir_le_candidat


def _c(numero: str, personnes: int, quand: str, jour: int, heure: int) -> dict:
    return {"numero": numero, "personnes": personnes, "quand_dit": quand, "prenom": "Dupont", "debut": f"2026-12-{jour:02d}T{heure:02d}:00:00"}


TROIS = [_c("A", 2, "samedi à 12 h", 5, 12), _c("B", 3, "dimanche à 19 h", 13, 19), _c("C", 6, "lundi à 20 h", 14, 20)]


def _numeros(valeurs) -> list[str]:
    return [c["numero"] for c in choisir_le_candidat(TROIS, valeurs)]


def test_celle_de_trois_personnes_est_le_nombre_de_personnes_pas_le_rang():
    assert _numeros(["celle de 3 personnes"]) == ["B"]  # la deuxième de la liste, trois personnes


@pytest.mark.parametrize("dit", ["la troisième", "3", "la 3", "troisieme"])
def test_temoin_un_chiffre_seul_ou_un_rang_en_mots_reste_un_rang(dit):
    assert _numeros([dit]) == ["C"]


def test_temoin_les_autres_choix_ne_changent_pas():
    assert _numeros(["la deuxième"]) == ["B"]
    assert _numeros(["la dernière"]) == ["C"]
    assert _numeros(["celle de 6 personnes"]) == ["C"]
