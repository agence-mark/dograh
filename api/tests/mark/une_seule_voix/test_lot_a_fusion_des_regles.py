"""[.mark] Une seule voix, lot A, geste 1.9 : l'installation des réglages du gabarit ne piétine pas les règles de phrases de l'agent (T2)."""

from __future__ import annotations

from api.services.gabarits.installation import _fondre_les_regles

IMPASSE = {"motif": "impasse", "portee": "groupe", "active": False}


def test_la_regle_du_gabarit_remplace_celle_de_meme_cle_et_les_autres_restent_dans_leur_ordre():
    de_l_agent = [{"motif": "attente", "portee": "groupe", "active": True}, {"motif": "impasse", "portee": "groupe", "active": True}, {"motif": "silence", "portee": "etape", "etape": "commande"}]
    fondues = _fondre_les_regles(de_l_agent, [IMPASSE, {"motif": "impasse_repetee", "portee": "groupe", "active": False}])
    assert [r["motif"] for r in fondues] == ["attente", "impasse", "silence", "impasse_repetee"]
    assert fondues[1] == IMPASSE


def test_sans_regle_propre_le_gabarit_pose_les_siennes():
    assert _fondre_les_regles(None, [IMPASSE]) == [IMPASSE]
