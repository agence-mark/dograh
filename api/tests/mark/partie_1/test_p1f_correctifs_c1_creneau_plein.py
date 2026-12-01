"""[.mark] Correctifs C1 (01/12), point 10 de l'audit complet de Pierre : un créneau refusé sur une commande enregistrée ne touche à rien.

Client (commande pour 19 h, enregistrée) « Finalement, pour 20 h. » ; le créneau de 20 h est plein / avant : l'heure demandée est retirée du panier, le panier a « changé », la commande est
réécrite SANS heure (« dès que possible ») et le retour porte à la fois ``creneau_plein`` et ``ENREGISTREE`` / après : la base garde 19 h, rien n'est réécrit, aucun ``ENREGISTREE`` ; le fait
``creneau_plein`` reste. Témoin : créneau libre, 20 h est écrite.
"""

from __future__ import annotations

from datetime import timedelta

from api.db.bases_clients import restauration_commande as RC
from api.db.bases_clients import restauration_temps as RT
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import lignes_de_l_appel


async def _pour_dix_neuf_heures(essai_de):
    e, _ = await AC.jusqu_a_la_confirmation(essai_de)
    await e.tour("finalement pour dix-neuf heures", heure="dix-neuf heures")
    avant = (await lignes_de_l_appel(e))[0]
    assert avant["heure_voulue"] is not None and avant["statut"] == "retenue", avant
    return e, avant


def _creneau_plein(monkeypatch) -> None:
    async def plein(_c, _site, _mode, heure, *_a, **_k):
        return heure + timedelta(minutes=30)

    monkeypatch.setattr(RT, "creneau_complet", plein)
    monkeypatch.setattr(RC, "creneau_complet", plein, raising=False)


async def test_creneau_plein_sur_une_commande_enregistree_garde_l_heure_d_avant(essai_de, monkeypatch):
    e, avant = await _pour_dix_neuf_heures(essai_de)
    _creneau_plein(monkeypatch)
    r = await e.tour("finalement pour vingt heures", heure="vingt heures")
    operations = {x.get("operation"): x for x in r["resultats"]}
    assert operations["informations"]["faits"]["raison"] == "creneau_plein", r
    assert operations.get("changer_la_commande_enregistree", {}).get("statut_du_module") != "ENREGISTREE", r
    apres = (await lignes_de_l_appel(e))[0]
    assert apres["heure_voulue"] == avant["heure_voulue"] and apres["heure_annoncee"] == avant["heure_annoncee"], (avant, apres)
    assert apres["maj_le"] == avant["maj_le"], "rien n'est réécrit"
    assert e.p.get("heure_voulue") == "2026-11-12T19:00:00+01:00", e.p.get("heure_voulue")


async def test_temoin_creneau_libre_la_nouvelle_heure_est_ecrite(essai_de):
    e, avant = await _pour_dix_neuf_heures(essai_de)
    await e.tour("finalement pour vingt heures", heure="vingt heures")
    apres = (await lignes_de_l_appel(e))[0]
    assert apres["heure_voulue"] is not None and apres["heure_voulue"] != avant["heure_voulue"], (avant, apres)
