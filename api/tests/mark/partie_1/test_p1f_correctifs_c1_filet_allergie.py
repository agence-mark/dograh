"""[.mark] Correctifs C1 (01/12), B1 de l'audit rejoué : le filet du rattrapage reçoit l'allergie que le greffier a notée dans la fiche de l'appel, pas seulement le panier.

Client « Un gâteau aux noix. » / « Oui. » / « Au fait, je suis allergique aux noix. » (seulement dans la fiche de l'appel) / raccroche, la fin d'appel tombe en panne, l'appel n'est jamais
noté terminé par la fin d'appel : le filet passe / avant : la commande part sans l'allergie et sans alerte / après : la note qui part la porte (ou le restaurant est alerté).

| Test | Ce qu'il prouve |
|---|---|
| ``test_allergie_seulement_dans_la_fiche_le_filet_la_porte`` | la note envoyée par le filet porte l'allergie, ou une alerte part |
| ``test_temoin_sans_allergie_le_filet_envoie_comme_avant`` | aucune allergie : note vide, aucune alerte |

L'inventaire (le filet donne la fiche entière à la porte) est dans ``test_p1f_correctifs_c1_fin_d_appel.py``.
"""

from __future__ import annotations

from api.db import db_client
from api.tests.mark.partie_1.test_p1f_t37b_filet_lit_la_fiche_finale import _enregistree, _fin_d_appel_en_panne, _la_base_principale, _le_filet, _lignes


def _la_fiche_a_l_allergie(monkeypatch, e, valeur: str | None) -> None:
    """La base principale rend aussi ``gathered_context["allergie"]`` de l'appel (la fiche du greffier), pour l'organisation de l'appel."""

    async def valeurs(run_ids, *, organization_id=None, cle=None):
        return [(i, valeur) for i in run_ids if valeur and i == int(e.ctx.run_id)]

    monkeypatch.setattr(db_client, "get_workflow_runs_valeurs_de_la_fiche", valeurs, raising=False)


async def test_allergie_seulement_dans_la_fiche_le_filet_la_porte(essai_de, monkeypatch):
    e, numero = await _enregistree(essai_de)
    e.fiche_de_l_appel["allergie"] = "noix"
    await _fin_d_appel_en_panne(e, monkeypatch)
    assert await _lignes(e) == [(numero, "retenue")], await _lignes(e)
    _la_base_principale(monkeypatch, e, e.fiche_de_l_appel)
    _la_fiche_a_l_allergie(monkeypatch, e, "noix")
    alertes: list = []
    await _le_filet(e, alertes)
    envoyees = e.source.prise.recues
    assert len(envoyees) == 1, (envoyees, alertes)
    assert "noix" in str(envoyees[0]["note"]) or any("noix" in t for _, t in alertes), (envoyees, alertes)


async def test_temoin_sans_allergie_le_filet_envoie_comme_avant(essai_de, monkeypatch):
    e, numero = await _enregistree(essai_de)
    await _fin_d_appel_en_panne(e, monkeypatch)
    _la_base_principale(monkeypatch, e, e.fiche_de_l_appel)
    _la_fiche_a_l_allergie(monkeypatch, e, None)
    alertes: list = []
    await _le_filet(e, alertes)
    envoyees = e.source.prise.recues
    assert len(envoyees) == 1 and envoyees[0]["note"] is None and not alertes, (envoyees, alertes)
