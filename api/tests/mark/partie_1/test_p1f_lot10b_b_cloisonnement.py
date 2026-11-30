"""[.mark] Tranche 10B-b, X18 : la recherche d'une commande est cloisonnée par établissement, bornée et en UNE requête (vraie base).

| Test | Ce qu'il prouve |
|---|---|
| ``test_jamais_la_commande_d_un_autre_etablissement`` | numéro court, téléphone et prénom d'un autre établissement de la même base : jamais trouvés, ni par le numéro qui appelle, ni par concordance |
| ``test_une_seule_requete_de_lecture_et_bornee`` | les lignes viennent avec les commandes (pas de requête par commande) ; la lecture a une limite nommée |
| ``test_seul_le_jour_de_service_est_lu`` | hier n'est pas lu |
"""

from __future__ import annotations

from datetime import timedelta

from api.db.bases_clients import restauration_commande as RC
from api.tests.mark.partie_1 import test_p1f_lot10b_b_retrouver as _retrouver
from api.tests.mark.partie_1.test_p1f_lot10b_b_retrouver import AUTRE_TEL, TEL, poser, retrouver, source_de

base_essai, base_prete, commerce, monde = _retrouver.base_essai, _retrouver.base_prete, _retrouver.commerce, _retrouver.monde  # les fixtures du monde de la tranche, reprises telles quelles


async def test_jamais_la_commande_d_un_autre_etablissement(monde):
    await poser(monde, "L77", site=monde.b, tel=TEL, prenom="Karim")
    for affiche, demande in ((TEL, {}), (AUTRE_TEL, {"numero_de_commande": "L77", "telephone": TEL, "prenom": "Karim"})):
        r = await retrouver(monde, demande, affiche=affiche)
        assert r.statut == "INTROUVABLE" and "commande" not in r.faits and "candidats" not in r.faits, (affiche, r)
        assert "L77" not in str(r.faits)
    assert await RC.commandes_du_jour_de_service(monde.c, monde.a) == []
    assert [x["numero_court"] for x in await RC.commandes_du_jour_de_service(monde.c, monde.b)] == ["L77"]
    sans_ici = await source_de(monde).retrouver_par_concordance({"prenom": "Karim", "telephone": TEL}, telephone_affiche=TEL, exclure_appel=None)
    assert sans_ici.faits == {"du_numero_qui_appelle": [], "par_concordance": []}, sans_ici


class _Compteur:
    """Une connexion qui compte ses lectures de lignes (``fetch``) : le reste passe tel quel."""

    def __init__(self, c):
        self._c, self.lectures = c, 0

    async def fetch(self, *a, **k):
        self.lectures += 1
        return await self._c.fetch(*a, **k)

    def __getattr__(self, nom):
        return getattr(self._c, nom)


async def test_une_seule_requete_de_lecture_et_bornee(monde, monkeypatch):
    for i in range(3):
        await poser(monde, f"L{i}", lignes=(("Pizza Regina", 1), ("Tiramisu", 2)), il_y_a=timedelta(minutes=10 + i))
    c = _Compteur(monde.c)
    rows = await RC.commandes_du_jour_de_service(c, monde.a)
    assert c.lectures == 1 and len(rows) == 3
    assert all(len(x["lignes"]) == 2 for x in rows), rows  # les lignes de chaque commande sont jointes
    monkeypatch.setattr(RC, "LIMITE_DES_COMMANDES_DU_JOUR", 2)
    assert len(await RC.commandes_du_jour_de_service(monde.c, monde.a)) == 2  # la limite est lue à l'appel, la plus récente d'abord


async def test_seul_le_jour_de_service_est_lu(monde):
    await poser(monde, "L1", il_y_a=timedelta(hours=30))
    await poser(monde, "L2")
    assert [x["numero_court"] for x in await RC.commandes_du_jour_de_service(monde.c, monde.a)] == ["L2"]
