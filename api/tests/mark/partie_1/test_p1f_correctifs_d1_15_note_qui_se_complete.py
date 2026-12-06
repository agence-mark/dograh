"""[.mark] Correctifs D1 (02/12), point 15 de l'audit complet de Pierre : la note de la commande se complète, elle n'est jamais remplacée.

Ex. Client « Sonnez à l'interphone. » puis, plus tard, « Et pas de couverts en plastique. » : le ticket porte les deux. Dite deux fois, la même note n'est écrite qu'une fois (``deja_dit``).
"""

from __future__ import annotations

from api.tests.mark.partie_1 import aides_de_la_commande as AC


async def _prete(essai_de):
    e = await essai_de("casa-italia")
    await AC.a_emporter(e)
    await AC.premier_article(e)
    return e


async def test_deux_notes_dans_l_appel_sont_gardees_toutes_les_deux(essai_de):
    e = await _prete(essai_de)
    await e.tour("sonnez à l'interphone", note_generale="Sonnez à l'interphone")
    await e.tour("et pas de couverts en plastique", note_generale="Pas de couverts en plastique")
    note = e.p.get("note") or ""
    assert "interphone" in note and "plastique" in note, note


async def test_temoin_la_meme_note_redite_n_est_ecrite_qu_une_fois(essai_de):
    e = await _prete(essai_de)
    await e.tour("sonnez à l'interphone", note_generale="Sonnez à l'interphone")
    await e.tour("oui sonnez à l'interphone", note_generale="Sonnez à l'interphone")
    assert (e.p.get("note") or "").lower().count("interphone") == 1, e.p.get("note")


async def test_une_note_coupee_a_200_caracteres_le_dit_au_modele(essai_de):
    """Reprise de l'audit : une note qui dépasse 200 caractères est coupée ; le fait ``note_coupee`` le rend au modèle (il le dit, le code ne parle pas)."""
    e = await _prete(essai_de)
    retour = await e.tour("une longue consigne", note_generale="Sonnez deux fois à l'interphone du fond " * 8)
    assert len(e.p["note"]) == 200 and "note_coupee" in str(retour), (len(e.p["note"]), retour)


async def test_temoin_une_note_courte_n_est_pas_coupee(essai_de):
    e = await _prete(essai_de)
    retour = await e.tour("sonnez", note_generale="Sonnez à l'interphone")
    assert "note_coupee" not in str(retour), retour
