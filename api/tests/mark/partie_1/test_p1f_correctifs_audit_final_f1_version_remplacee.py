"""[.mark] Audit final, défaut F1 (02/12) : la version d'avant, restée « retenue » quand la neuve part, est annulée SANS alerte ; l'alerte « accord retiré » ne part que si l'appel
finit sans aucune ligne accordée.

Les sens d'une ligne « retenue » non accordée à la fin d'un appel (R-B) :
1. la version d'avant, remplacée par la neuve qui part (fenêtre du changement) : annulée en silence ;
2. l'accord retiré (allergie dite après le « oui ») : l'appel finit sans ligne accordée, le restaurant est alerté UNE fois ;
3. l'annulation voulue par le client et pas aboutie : même issue que 2 (aucune ligne accordée).
"""

from __future__ import annotations

from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.aides_briques import brique
from api.tests.mark.partie_1.test_p1f_correctifs_c1_accord_retire import _accord_retire


def _alertes_recues(monkeypatch) -> list[tuple[str, str]]:
    from api.services.apres_appel import notification

    vues: list[tuple[str, str]] = []

    async def notifier(_organisation, sujet, texte, *, portee: str = "tous"):  # A-3 : le secours dit sa portée (décor)
        vues.append((sujet, texte))
        return ["restaurant@essai.test"]

    monkeypatch.setattr(notification, "notifier", notifier)
    return vues


async def test_changer_puis_raccrocher_la_neuve_part_l_ancienne_est_annulee_sans_alerte(essai_de, monkeypatch):
    alertes = _alertes_recues(monkeypatch)
    e = await brique(essai_de, "INF6")
    await e.tour("un gâteau aux noix", ajouter=[{"article": "gâteau aux noix", "quantite": 1}])
    await AC.refuser_la_proposition(e)
    await AC.jusqu_a_l_enregistrement(e, prenom="Léa", telephone="0612345678")
    ancienne = await e.monde.c.fetchval(
        "INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, appel_id, accord_donne_le) "
        "VALUES (gen_random_uuid(), 'X1', $1, 'emporter', 0, 'retenue', $2, now()) RETURNING numero::text", e.monde.a, str(e.ctx.run_id))
    await e.finir_l_appel()
    assert len(e.source.prise.recues) == 1, e.source.prise.recues
    assert await e.monde.c.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1::uuid", ancienne) == "annulee"
    assert alertes == [], alertes


async def test_retirer_son_accord_puis_raccrocher_alerte_une_seule_fois(essai_de, monkeypatch):
    alertes = _alertes_recues(monkeypatch)
    e = await _accord_retire(essai_de)
    await e.finir_l_appel()
    await e.finir_l_appel()
    assert e.source.prise.recues == []
    assert len(alertes) == 1 and "accord" in alertes[0][0].lower(), alertes
