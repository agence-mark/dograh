"""[.mark] Tranche des correctifs A, T85 : deux réécritures des textes d'un agent en même temps ne se défont pas.

Une réécriture lit la base du client, puis écrit le brouillon. Si une seconde passe entre les deux (une fiche enregistrée pendant qu'un service est changé), la plus lente
écrivait en dernier d'après une base déjà périmée : le prompt disait l'ancienne commune. Les réécritures d'une même organisation se font l'une après l'autre."""

from __future__ import annotations

import asyncio

from api.services.gabarits import actualisation as A
from api.tests.mark.partie_1.test_p1f_lot10b_f2_valeurs_vivantes import _brouillon_dit, _completer_dans_la_base, _installer_au_nom_seul
from api.tests.mark.test_base_client import base_essai  # noqa: F401


async def _changer_de_commune(base: str, commune: str) -> None:
    from api.db.bases_clients import connexion as schema

    c = await schema.connecter(base)
    try:
        await c.execute("UPDATE mark.site SET adresse_commune = $1", commune)
    finally:
        await c.close()


async def test_deux_reecritures_en_meme_temps_gardent_la_derniere_valeur_de_la_base(db_session, base_essai, monkeypatch):  # noqa: F811
    from api.db.bases_clients import restauration_formulaire as RF

    cas, wid = await _installer_au_nom_seul(db_session, base_essai)
    await _completer_dans_la_base(base_essai)  # commune : Creil
    reelle = RF.faits_des_textes
    lu, reprendre, appels = asyncio.Event(), asyncio.Event(), []

    async def retenue(connexion, etablissement_id):
        faits = await reelle(connexion, etablissement_id)
        appels.append(1)
        if len(appels) == 1:  # la première réécriture a lu « Creil » et attend avant d'écrire
            lu.set()
            await reprendre.wait()
        return faits

    monkeypatch.setattr(RF, "faits_des_textes", retenue)
    premiere = asyncio.create_task(A.actualiser_les_textes(cas.org))
    await asyncio.wait_for(lu.wait(), 20)
    await _changer_de_commune(base_essai, "Senlis")
    seconde = asyncio.create_task(A.actualiser_les_textes(cas.org))
    fini, _ = await asyncio.wait({seconde}, timeout=1.5)
    assert not fini, "la seconde réécriture n'a pas attendu la première"
    reprendre.set()
    await asyncio.wait_for(asyncio.gather(premiere, seconde), 60)
    dit = await _brouillon_dit(wid)
    assert "Senlis" in dit and "Creil" not in dit, [ligne for ligne in dit.splitlines() if "Creil" in ligne or "Senlis" in ligne][:3]
    # La suite : la réécriture d'après vient d'une base à jour, pas d'une « retouche à la main » inventée par le croisement des deux
    await _changer_de_commune(base_essai, "Chantilly")
    await A.actualiser_les_textes(cas.org)
    dit = await _brouillon_dit(wid)
    assert "Chantilly" in dit and "Senlis" not in dit, [ligne for ligne in dit.splitlines() if "Senlis" in ligne or "Chantilly" in ligne][:3]


async def test_une_annulation_de_l_appelant_reste_une_annulation():
    """T86 : ``_sans_lever`` ne lève jamais une erreur de la réécriture, mais l'annulation de l'appelant (fin de requête, arrêt) la traverse, et la coroutine est bien arrêtée."""
    arretee = asyncio.Event()

    async def longue():
        try:
            await asyncio.sleep(30)
        finally:
            arretee.set()

    tache = asyncio.create_task(A._sans_lever(longue(), "essai"))
    await asyncio.sleep(0.05)
    tache.cancel()
    try:
        await tache
        raise AssertionError("l'annulation a été avalée")
    except asyncio.CancelledError:
        pass
    assert arretee.is_set()

    async def casse():
        raise RuntimeError("panne")

    assert await A._sans_lever(casse(), "essai") is None  # une erreur ordinaire reste, elle, sans effet pour l'appelant
