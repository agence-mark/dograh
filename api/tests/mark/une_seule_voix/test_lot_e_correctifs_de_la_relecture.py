"""[.mark] Une seule voix, correctifs de la relecture des lots C et D (G1, G2, M3, M5, P6).

Chaque test a été vu rouge sur la tête ``53d62ac93`` avant sa correction.
"""

from __future__ import annotations

import json
import logging
from types import SimpleNamespace

from api.services.actions_communes import parole as PAROLE
from api.services.mots_dits import numero_en_lettres
from api.services.workflow import parole_de_la_fiche as PF
from api.tests.mark.une_seule_voix.test_lot_d_barriere import _partie


# --------------------------------------------------------------------------- G1 : la phrase de Gemma n'entre jamais dans la fiche de l'appel (invariant : donnée personnelle, règle 4)

async def test_g1_la_retenue_ne_garde_ni_le_numero_ni_le_montant_de_la_phrase(monkeypatch, faire_monde, caplog):
    partie = await _partie(monkeypatch, faire_monde, ["mode:emporter", "margherita", "G24", "fin"], ["relu_par_carte"])
    numero = (partie.e.ctx.appel or {}).get("caller_number")
    paires = numero_en_lettres(numero).split(", ")
    paires[-1] = "quatre-vingt-dix-neuf" if paires[-1] != "quatre-vingt-dix-neuf" else "onze"
    faux = ", ".join(paires)
    phrase = f"Je note le {faux}, ça fait cinquante-sept euros quarante, c'est bien ça ?"
    premier = PF.decider_apres_la_fiche(partie.e.fiche_de_l_appel, partie.e.retours[-1], {})
    assert premier.mode == PAROLE.SECOND_PASSAGE, premier
    moteur = SimpleNamespace(_gathered_context=partie.e.fiche_de_l_appel)
    with caplog.at_level(logging.DEBUG):
        retenue = PF.VerificateurDeLaFiche(moteur).controler(phrase)
    assert retenue is not None, "la phrase est passée sans retenue"
    tracees = json.dumps(partie.e.fiche_de_l_appel.get("retenues_verite") or [], ensure_ascii=False)
    assert retenue.raison in tracees, "la retenue n'est pas tracée"
    for morceau in (paires[0], paires[-1], "cinquante-sept", "quarante"):
        assert morceau not in tracees, f"« {morceau} » est stocké dans la fiche"
        assert morceau not in caplog.text, f"« {morceau} » est journalisé"
    assert retenue.detail in ("", None) or phrase[:20] not in retenue.detail
