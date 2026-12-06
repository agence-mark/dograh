"""[.mark] Lot 4, faibles 3, suite 2 (coordinateur 05/12 07 h 20, Q-N13 appliquée en attendant Pierre) : par la vraie porte, sans modèle.

Une autre heure (ou un autre nombre de personnes) dans la phrase du modèle ne contredit la valeur exigée que si elle n'est pas un fait du tour. L'ancienne
valeur d'un changement entre dans les faits du changement ; les trois lecteurs de la relecture exigée (la table de la parole, la parole de la fiche, la
relecture entendue) reçoivent les faits du tour.

| Test | Ce qu'il prouve |
|---|---|
| ``test_commande_l_ancienne_heure_dite_avec_la_nouvelle_passe`` | Client « Plutôt dix-neuf heures trente. » / Agent « Je passe votre retrait de dix-neuf heures à dix-neuf heures trente, c'est bon ? » : dite, et le « oui » vaut |
| ``test_commande_une_heure_venue_d_aucun_fait_reste_retenue`` | la même phrase avec « vingt-deux heures » (aucun fait) : jamais dite |
| ``test_reservation_de_quatre_a_six_personnes_passe`` | Client « Finalement on sera six. » / Agent « Votre table passe de quatre personnes à six personnes, c'est bon ? » : dite |
| ``test_reservation_un_compte_venu_d_aucun_fait_reste_retenu`` | « de trois personnes à six personnes » (aucun fait ne porte trois) : jamais dite |
"""

from __future__ import annotations

from api.services.commande import contrat as K
from api.tests.mark import test_base_client as _BASE
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1 import aides_de_la_reservation as _RESA
from api.tests.mark.partie_1 import test_cloture_l3_cmd11_reprise3 as _CMD11
from api.tests.mark.partie_1 import test_p1f_lot7c6_relectures_de_la_reservation as _RELECTURES

base_essai, base_prete, salle = _BASE.base_essai, _BASE.base_prete, _RESA.salle  # les fixtures de la base et de la salle, reprises sans import nu


async def _a_dix_neuf_heures_puis_dix_neuf_heures_trente(essai_de):
    """Commande enregistrée, passée à dix-neuf heures (question entendue, « oui ») ; puis Client « Plutôt dix-neuf heures trente. » (rien ne part à la voix : la parole juge)."""
    e = await _CMD11._enregistree(essai_de)
    await e.tour("Plutôt pour dix-neuf heures.", heure="dix-neuf heures")
    q = _CMD11._question_du_changement(e.p)
    await e.tour("Oui.", reponse={"question_id": q["id"], "sens": "accepte"})
    assert AC.quand_dit(e).endswith("dix-neuf heures") and K.CLE_VERSION_A_RELIRE not in e.p, e.p.get("enregistree")
    e.voix = False
    r = await e.tour("Plutôt dix-neuf heures trente.", heure="dix-neuf heures trente")
    assert _CMD11._question_du_changement(e.p).get("id"), _CMD11._question(e.p)
    return e, r


async def test_commande_l_ancienne_heure_dite_avec_la_nouvelle_passe(essai_de):
    e, r = await _a_dix_neuf_heures_puis_dix_neuf_heures_trente(essai_de)
    phrase = "Je passe votre retrait de dix-neuf heures à dix-neuf heures trente, c'est bon ?"
    assert AC.dire_du_modele(e, r, phrase) == phrase
    q = _CMD11._question_du_changement(e.p)
    await e.tour("Oui.", reponse={"question_id": q["id"], "sens": "accepte"})
    assert K.CLE_VERSION_A_RELIRE not in e.p and not _CMD11._question_du_changement(e.p), (_CMD11._question(e.p), e.p.get(K.CLE_VERSION_A_RELIRE))


async def test_commande_une_heure_venue_d_aucun_fait_reste_retenue(essai_de):
    e, r = await _a_dix_neuf_heures_puis_dix_neuf_heures_trente(essai_de)
    phrase = "Je passe votre retrait de vingt-deux heures à dix-neuf heures trente, c'est bon ?"
    assert AC.dire_du_modele(e, r, phrase) != phrase


async def test_reservation_de_quatre_a_six_personnes_passe(salle, monkeypatch):
    essai = await _RELECTURES._reservee(salle, monkeypatch)
    r = await essai.tour("finalement on sera six", personnes=6)
    assert (r.get("question") or {}).get("type") == "recap_modif", r
    phrase = "Votre table passe de quatre personnes à six personnes, c'est bon ?"
    assert _RELECTURES._dire(essai, r, phrase) == phrase


async def test_reservation_un_compte_venu_d_aucun_fait_reste_retenu(salle, monkeypatch):
    essai = await _RELECTURES._reservee(salle, monkeypatch)
    r = await essai.tour("finalement on sera six", personnes=6)
    phrase = "Votre table passe de trois personnes à six personnes, c'est bon ?"
    assert _RELECTURES._dire(essai, r, phrase) != phrase
