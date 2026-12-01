"""[.mark] Correctifs C1 (01/12), points 2 et 14 de l'audit complet de Pierre : à la fin, ce qui a été dit au client et n'est pas parti alerte ou part (piège 37, porte C1-b).

Client « Un gâteau aux noix. » / « Oui. » / « Au fait, je suis allergique aux noix. » (la porte n'est pas rappelée) / raccroche / avant : le ticket part sans l'allergie, personne n'est
prévenu / après : la note qui part porte « Allergie : noix » (ou, si la note ne peut être complétée, le restaurant est alerté). Même chose sur une commande reprise qu'un ajout a réécrite.

| Test | Ce qu'il prouve |
|---|---|
| ``test_allergie_dite_apres_le_oui_part_dans_la_note`` | commande simple : la note envoyée porte l'allergie |
| ``test_allergie_dite_apres_le_oui_sur_une_reprise_part_dans_la_note`` | commande reprise réécrite par un ajout : idem |
| ``test_temoin_sans_allergie_la_commande_part_comme_avant`` | aucune allergie : même note qu'avant, aucune alerte |
| ``test_l_allergie_deja_dans_la_note_n_est_pas_redite`` | l'allergie dite avant le « oui » : une fois au ticket, aucune alerte |
"""

from __future__ import annotations

from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.aides_briques import brique
from api.tests.mark.partie_1.test_p1f_lot10b_c_audit_fable import _alertes
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import REGINA, premiere_commande, retrouver, second_appel


async def _simple(essai_de):
    e = await brique(essai_de, "INF6")
    await e.tour("un gâteau aux noix", ajouter=[{"article": "gâteau aux noix", "quantite": 1}])
    await AC.refuser_la_proposition(e)
    await AC.jusqu_a_l_enregistrement(e, prenom="Léa", telephone="0612345678")
    return e


async def test_allergie_dite_apres_le_oui_part_dans_la_note(essai_de, monkeypatch):
    alertes = _alertes(monkeypatch)
    e = await _simple(essai_de)
    e.fiche_de_l_appel["allergie"] = "noix"
    await e.finir_l_appel()
    envoyees = e.source.prise.recues
    assert len(envoyees) == 1, envoyees
    assert "noix" in str(envoyees[0]["note"]) or any("noix" in t for _, t in alertes), (envoyees, alertes)


async def test_allergie_dite_apres_le_oui_sur_une_reprise_part_dans_la_note(essai_de, monkeypatch):
    alertes = _alertes(monkeypatch)
    e1, _ancienne, _court = await premiere_commande(essai_de)
    avant = len(e1.source.prise.recues)
    e2 = await second_appel(e1)
    await retrouver(e2)
    await e2.tour("et une regina normale en plus", ajouter=[REGINA])
    e2.fiche_de_l_appel["allergie"] = "noix"
    await e2.finir_l_appel()
    envoyees = e2.source.prise.recues[avant:]
    assert len(envoyees) == 1, envoyees
    assert "Allergie : noix" in str(envoyees[0]["note"]) or any("noix" in t for _, t in alertes), (envoyees, alertes)


async def test_temoin_sans_allergie_la_commande_part_comme_avant(essai_de, monkeypatch):
    alertes = _alertes(monkeypatch)
    e = await _simple(essai_de)
    await e.finir_l_appel()
    envoyees = e.source.prise.recues
    assert len(envoyees) == 1 and envoyees[0]["note"] is None and not alertes, (envoyees, alertes)


async def test_l_allergie_deja_dans_la_note_n_est_pas_redite(essai_de, monkeypatch):
    """Témoin : l'allergie dite AVANT le « oui » est déjà au ticket : la note part une fois avec elle, sans alerte."""
    alertes = _alertes(monkeypatch)
    e = await brique(essai_de, "INF6")

    async def rattraper(_delai):
        e.fiche_de_l_appel["allergie"] = "noix"
        return True

    e.ctx.rattraper = rattraper
    await e.tour("un gâteau aux noix", ajouter=[{"article": "gâteau aux noix", "quantite": 1}])
    await AC.refuser_la_proposition(e)
    await AC.jusqu_a_l_enregistrement(e, prenom="Léa", telephone="0612345678")
    await e.finir_l_appel()
    note = str(e.source.prise.recues[0]["note"])
    assert note.count("Allergie : noix") == 1 and not alertes, (note, alertes)
