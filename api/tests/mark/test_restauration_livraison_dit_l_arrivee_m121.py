"""[.mark] M121 : en livraison, l'enregistrement disait « elle sera prête dans trente et une minutes ». L'heure annoncée d'une livraison
compte le délai de la zone EN ENTIER (E-42) : c'est l'heure à laquelle elle ARRIVE. Le code le dit ; à emporter, « prête » reste."""

from __future__ import annotations

from datetime import timedelta

from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401
from api.tests.mark.test_restauration_classeur_carte import JEUDI_MIDI
from api.tests.mark.test_restauration_classeur_commande import brouillon, commerce, enregistrer  # noqa: F401


async def test_une_livraison_dit_quand_elle_arrive(commerce):
    b = brouillon(mode="livraison", adresse={"commune": "Senlis"}, zone_id=commerce.zones["Senlis"], paiement={"moyens": [{"moyen": "carte", "montant": 2680}]})
    r = await enregistrer(commerce, b)
    assert r.statut == "ENREGISTREE" and r.faits["heure_annoncee"] == JEUDI_MIDI + timedelta(minutes=30), r
    assert (r.suggestion, r.faits["mode"], r.faits["quand_dit"]) == ("", "livraison", "douze heures trente")  # règle 2, TA-9 et TA-12 (D5 d'Evan, INV-50) : ``quand_dit`` est l'heure arrondie (``heure_dite``), plus la phrase « dans … minutes » ; vérification de remplacement : ``moteur_trois/test_ta2_faits_du_delai.py::test_enregistree``


async def test_a_emporter_elle_reste_prete(commerce):
    r = await enregistrer(commerce, brouillon())
    assert (r.suggestion, r.faits["mode"], r.faits["quand_dit"]) == ("", "emporter", "douze heures vingt")  # règle 2, TA-9 et TA-12 (D5 d'Evan, INV-50) : ``quand_dit`` est l'heure arrondie (``heure_dite``), plus la phrase « dans … minutes » ; vérification de remplacement : ``moteur_trois/test_ta2_faits_du_delai.py::test_enregistree``
