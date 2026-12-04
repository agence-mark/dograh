"""[.mark] Clôture lot 3 : la suite tirée rouge du 04/12 sur dc74f834c, rejouée seule (profondeur 1 de chaque pas, rapide).

E16 → G19 · G22 · G24 · G31 : après G31 (la fiche du « non » rejouée dans le tour), RC4 disait « un « non » à « c'est bon ? » : le retour ne porte pas le fait
« version_d_avant_reste » ». Même outillage que ``test_suites_tirees`` (``C.jouer`` à heure fixe ``C.OUVERTURE``), même juge.
"""

from __future__ import annotations

import dataclasses

from api.tests.mark.partie_1 import combinaisons as C


async def test_e16_g19_g22_g24_g31_rc4(faire_monde, monkeypatch):
    monde = await faire_monde("casa-italia")
    with C.horloge.remplacer(monde.base, C.OUVERTURE):
        r = await C.jouer(monde, monkeypatch, "E16", ("G19", "G22", "G24", "G31"))
    assert r.atteint, "E16 non atteint"
    assert not [f for f in r.fautes if f[1] == "RC4"], r.fautes


def test_rc4_le_non_a_c_est_bon_vise_la_question_posee_vu_rouge(monkeypatch):
    """Vérification qui remplace (règle 2) : ``_non_a_c_est_bon`` exige désormais que le « non » vise la question « c'est bon ? » posée (B1 ; coordinateur 03/12 15 h 08 :
    une réponse à une question périmée est refusée). Un « non » à Q-4 sans le fait ``version_d_avant_reste`` reste rouge ; le même « non » portant l'identifiant d'une
    autre question (Q-5, l'annulation close) n'est pas jugé comme un « non » à « c'est bon ? »."""
    from api.tests.mark.partie_1.test_combinaisons_regles import _non_au_changement

    monkeypatch.setattr(C, "question", lambda p: next(iter((C.CONV.de(p).get("questions_ouvertes") or {}).values()), {}))
    vise = _non_au_changement({}, None)
    assert C._non_a_c_est_bon(vise)
    assert any("version_d_avant_reste" in d for _, d in C.rc4(vise)), C.rc4(vise)
    perime = dataclasses.replace(vise, fiche={"reponse": {"question_id": "Q-5", "sens": "refuse"}})
    assert not C._non_a_c_est_bon(perime)
    assert not any("version_d_avant_reste" in d for _, d in C.rc4(perime)), C.rc4(perime)
