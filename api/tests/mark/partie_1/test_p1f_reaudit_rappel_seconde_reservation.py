"""[.mark] Réaudit R8 : le numéro dicté pour la seconde réservation passe devant celui de la première."""
from types import SimpleNamespace
from api.services.reservation import porte


def test_le_numero_dicte_pour_la_seconde_reservation_passe_devant_celui_de_la_premiere():
    ctx = SimpleNamespace(appel={}, etat={"numero_de_rappel": "+33611111111", "brouillon": {"telephone_dit": "0622222222"}})
    r = porte._numero_de_rappel(ctx)
    assert r == "+33622222222", r
