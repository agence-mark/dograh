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


def test_inventaire_tout_chemin_de_fin_passe_par_la_porte_de_ce_qui_n_est_pas_parti():
    """C1-b, piège 37 : la fin de l'appel et le filet envoient une ligne ``retenue`` par ``envoyer_la_commande_retenue`` seulement, qui joue ``dire_ce_qui_n_est_pas_parti`` avant l'accord ;
    chaque appel de cette fonction dans le code passe la fiche (``fiche=``), sinon la porte n'a rien à lire."""
    import re
    from pathlib import Path

    racine = Path(__file__).resolve().parents[3]
    appels, sans_fiche = 0, []
    for fichier in (racine / "services").rglob("*.py"):
        texte = fichier.read_text(encoding="utf-8")
        for m in re.finditer(r"envoyer_la_commande_retenue\(([^)]*(?:\([^)]*\)[^)]*)*)\)", texte):
            if m.group(1).lstrip().startswith("c:") or "async def" in texte[max(0, m.start() - 12):m.start()]:
                continue
            appels += 1
            if "fiche=" not in m.group(1):
                sans_fiche.append(fichier.name)
    assert appels >= 2 and not sans_fiche, (appels, sans_fiche)
    corps = (racine / "services/restauration/caisse/envoi_a_la_fin.py").read_text(encoding="utf-8")
    assert corps.index("await dire_ce_qui_n_est_pas_parti(") < corps.index("await accorder_la_retenue(c, etablissement_id, numero")
    filet = (racine / "services/restauration/caisse/rattrapage.py").read_text(encoding="utf-8")  # B1 : le filet donne à la porte la fiche ENTIÈRE (panier et allergie du greffier), jamais le panier seul
    assert "fiche=_fiche_de_l_etat(etat)" in filet and "{P.CLE: etat.commande} if etat.commande is not None else None)" not in filet
    corps_de_la_fiche = filet[filet.index("def _fiche_de_l_etat"):filet.index("def appel_fini")]
    assert "CLE_ALLERGIE_DE_LA_FICHE: etat.allergie" in corps_de_la_fiche and "P.CLE: etat.commande" in corps_de_la_fiche
