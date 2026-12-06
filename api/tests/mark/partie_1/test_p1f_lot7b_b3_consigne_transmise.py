"""[.mark] Lot 7b-B, second passage, ligne 67, repris par R-2 (02/12) : la consigne au modèle ne parle plus de transmission après une annulation dans l'appel, puisque la nouvelle réservation se prend.

Client « Annulez samedi, réservez-moi dimanche ». Avant R-2 : la demande était transmise à l'équipe, qui rappelle. Maintenant : l'agent prend la nouvelle réservation (relecture puis « oui »).
"""

from __future__ import annotations

from api.tests.mark import test_restauration_reservation as _RESA
from api.tests.mark.partie_1.porte_essai_reservation import EssaiReservation
from api.tests.mark.partie_1.test_l07_reservation import MOTS

salle = _RESA.salle


async def _annuler_puis_redemander(salle, monkeypatch):
    essai = EssaiReservation(salle, monkeypatch)
    r = await essai.tour(MOTS, personnes=4, jour="samedi", heure="vingt heures", nom="Alice")
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    r = await essai.tour("j'annule", annuler_une_reservation_enregistree=True)
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["statut"] == "ANNULEE", r
    return await essai.tour("et plutôt dimanche à vingt heures pour deux au nom de Bob", personnes=2, jour="dimanche", heure="vingt heures", nom="Bob")


async def test_apres_l_annulation_la_consigne_ne_parle_plus_de_transmission(salle, monkeypatch):
    """R-2 (02/12, 02-reservation case 17), attendu changé : avant, la consigne disait « transmise, l'équipe rappelle » (ou rien si non transmise) ; la nouvelle réservation se prend maintenant dans l'appel :
    ni consigne « une réservation par appel », ni promesse de rappel, ni passage à l'équipe."""
    r = await _annuler_puis_redemander(salle, monkeypatch)
    consigne = str(r.get("a_faire")).lower()
    assert "transmise_a_l_equipe" not in r["faits"], r["faits"]
    assert "une réservation par appel" not in consigne, consigne
    for promesse in ("équipe", "passe", "transmis", "rappel"):
        assert promesse not in consigne, (promesse, consigne)
