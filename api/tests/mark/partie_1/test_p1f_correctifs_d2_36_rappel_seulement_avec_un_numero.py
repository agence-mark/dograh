"""[.mark] Correctifs D2 (02/12), point 36 de l'audit de Pierre : ``_transmettre_la_demande_a_l_equipe`` rendait « transmise » même sans numéro écrit, donc le fait
``transmise_a_l_equipe`` et la consigne « l'équipe le rappelle » partaient à un appelant au numéro masqué : une promesse de rappel impossible à tenir.
Décision : le fait « rappel possible » n'existe que si un numéro est écrit ; sinon la demande reste écrite pour l'équipe (elle la voit) mais le code ne donne aucun fait de rappel.
Client « Vous me rappelez ? » (numéro masqué) : aucun fait de rappel ; le modèle dit de son côté « Je n'ai pas votre numéro, vous pouvez rappeler le restaurant ».

Lecteurs (``git grep transmise_a_l_equipe``) : ``porte._enveloppe`` (le fait) et la consigne de ``_refus_du_metier`` ; la liste des rappels (``CLE_RAPPEL``) lue par l'après-appel.
"""

from __future__ import annotations

from api.services.apres_appel.rappels import CLE_RAPPEL
from api.tests.mark import test_restauration_reservation as _RESA
from api.tests.mark.partie_1.porte_essai_reservation import EssaiReservation
from api.tests.mark.partie_1.test_l07_reservation import MOTS

salle = _RESA.salle


async def _annuler_puis_redemander(salle, monkeypatch, appelant):
    essai = EssaiReservation(salle, monkeypatch, appelant=appelant) if appelant else EssaiReservation(salle, monkeypatch, appelant=None)
    r = await essai.tour(MOTS, personnes=4, jour="samedi", heure="vingt heures", nom="Alice", **({"telephone": "0698765432"} if not appelant else {}))
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    r = await essai.tour("j'annule", annuler_une_reservation_enregistree=True)
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["statut"] == "ANNULEE", r
    return essai, await essai.tour("et plutôt dimanche à vingt heures pour deux au nom de Bob", personnes=2, jour="dimanche", heure="vingt heures", nom="Bob")


async def test_numero_masque_aucun_fait_de_rappel_et_aucune_promesse(salle, monkeypatch):
    essai, r = await _annuler_puis_redemander(salle, monkeypatch, None)
    consigne = str(r.get("a_faire")).lower()
    assert "transmise_a_l_equipe" not in r["faits"], r["faits"]
    for promesse in ("rappel", "transmis"):
        assert promesse not in consigne, (promesse, consigne)
    assert "une réservation par appel" in consigne, consigne


async def test_temoin_numero_ecrit_le_fait_de_rappel_est_rendu(salle, monkeypatch):
    essai, r = await _annuler_puis_redemander(salle, monkeypatch, "+33612345678")
    assert r["faits"].get("transmise_a_l_equipe") is True, r["faits"]
    assert "rappelle" in str(r.get("a_faire")).lower()
    assert any(x.get("numero") for x in essai.fiche_de_l_appel.get(CLE_RAPPEL) or [])
