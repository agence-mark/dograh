"""[.mark] Correctifs C1 (01/12), point 5 de l'audit complet de Pierre : un fait de réussite ne sort qu'une fois toute la fiche jouée et rien de défait (piège 35).

Client (sa commande d'hier, la margherita) « Ajoutez une regina, je suis allergique aux noix. » / avant : le retour dit « changement noté » (``changement_note``) ET l'allergie rouvre la
commande, la neuve est annulée : le modèle annonce un changement qui n'existe pas / après : jamais ``changement_note`` quand la neuve n'est pas ``retenue`` à la fin de la fiche ; le fait de
l'allergie reste, le modèle demande le nouvel accord. Témoin : sans allergie, ``changement_note`` et la neuve ``retenue``.
"""

from __future__ import annotations

from api.services.commande.moteur.socle import CLE_NOTES_DU_GREFFIER
from api.tests.mark.partie_1.test_p1f_lot10b_c_audit_fable import _alertes
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import REGINA, faits_du_changement, lignes_de_l_appel, premiere_commande, retrouver, second_appel, un_fait


def _operations(retour) -> list[str]:
    return [x.get("operation") for x in retour.get("resultats", [])]


async def test_jamais_changement_note_quand_l_allergie_defait_la_neuve(essai_de, monkeypatch):
    _alertes(monkeypatch)
    e1, _ancienne, _court = await premiere_commande(essai_de)
    e2 = await second_appel(e1)

    async def rattraper(_delai):
        e2.p[CLE_NOTES_DU_GREFFIER] = {"allergie": "noix"}
        e2.fiche_de_l_appel["allergie"] = "noix"
        return True

    await retrouver(e2)
    e2.ctx.rattraper = rattraper
    r = await e2.tour("ajoutez une regina normale, allergique aux noix", ajouter=[REGINA])
    statuts = [l["statut"] for l in await lignes_de_l_appel(e2)]
    assert "allergie" in _operations(r), r
    assert "retenue" not in statuts, statuts  # la neuve est bien défaite
    assert un_fait(r, "changement_note") is not True and "changer_la_commande_enregistree" not in _operations(r), _operations(r)


async def test_temoin_sans_allergie_le_changement_est_note_et_la_neuve_retenue(essai_de, monkeypatch):
    _alertes(monkeypatch)
    e1, _ancienne, _court = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await retrouver(e2)
    r = await e2.tour("ajoutez une regina normale", ajouter=[REGINA])
    assert faits_du_changement(r).get("changement_note") is True, r
    assert [l["statut"] for l in await lignes_de_l_appel(e2)] == ["retenue"]
