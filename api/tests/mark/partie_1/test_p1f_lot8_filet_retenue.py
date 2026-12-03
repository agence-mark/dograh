"""[.mark] Plan final Partie 1, lot 8b-1a (E11 ; § 17 « appel coupé après l'accord : elle part ») : le filet du rattrapage pour une commande « retenue » dont la fin
de l'appel n'a jamais été jouée (serveur redémarré pendant l'appel).

| Test | Ce qu'il prouve |
|---|---|
| appel terminé sans crochet | la ligne « retenue » part au passage suivant du rattrapage, une fois (rejoué : rien de plus) |
| appel encore en cours | elle ne part pas (son dernier « oui » est plus récent que le plus long appel : lot 8b-1b, T24) |
| lignes bloquées devant | plus de 50 « retenue » plus anciennes, d'appels encore en cours ou sans appel, ne bloquent jamais celle d'un appel terminé |
| délai réglé | le délai est un réglage du module (``filet_retenue_min``) : une ligne plus récente que lui attend, quel que soit l'état de l'appel |
"""

from __future__ import annotations

import pytest

from api.db.bases_clients.restauration_reglage import PAR_DEFAUT_DU_MODULE
from api.services.restauration.appel_et_memoire.memoire_de_l_appel import EtatDeLAppel
from api.services.restauration.caisse import rattrapage
from api.services.restauration.caisse.prises.prise import poser_prise_de_test
from api.tests.mark.partie_1 import combinaisons as C


async def _retenue(faire_monde, monkeypatch) -> C.Partie:
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await partie.recette("E16")  # « Oui, c'est bon. » … puis le serveur redémarre : la fin de l'appel n'est jamais jouée
    await partie.e.monde.c.execute("INSERT INTO mark.resto_liaison (site_id, prise) VALUES ($1, 'test') ON CONFLICT (site_id) DO NOTHING", partie.e.monde.a)
    return partie


async def _vieillir(partie: C.Partie, minutes: int) -> None:
    await partie.e.monde.c.execute("UPDATE mark.resto_commande SET maj_le = maj_le - make_interval(mins => $2), accord_donne_le = accord_donne_le - make_interval(mins => $2) WHERE appel_id = $1", str(partie.e.ctx.run_id), minutes)  # décor (clôture lot 1) : le filet lit l'âge de l'accord (063), on vieillit les deux horloges


async def _rattraper(partie: C.Partie, *, termine: bool) -> None:
    async def etats_des_appels(cles: list[str], organization_id: int) -> dict[str, EtatDeLAppel]:
        run = str(partie.e.ctx.run_id)  # seul l'appel de la partie est connu (à la voix) ; terminé ou non
        return {c: EtatDeLAppel(termine=termine, au_clavier=False) for c in cles if c == run}

    poser_prise_de_test(partie.e.source.prise)
    try:
        await rattrapage.rattrapage_des_envois(bases=[(7, partie.e.monde.base)], etats_des_appels=etats_des_appels)
    finally:
        poser_prise_de_test(None)


async def _statut(partie: C.Partie) -> str:
    return await partie.e.monde.c.fetchval("SELECT statut FROM mark.resto_commande WHERE appel_id = $1", str(partie.e.ctx.run_id))


async def test_un_appel_termine_sans_crochet_sa_commande_part_au_passage_suivant(faire_monde, monkeypatch):
    partie = await _retenue(faire_monde, monkeypatch)
    await _vieillir(partie, 60)
    await _rattraper(partie, termine=True)
    assert [str(r["numero"]) for r in partie.e.source.prise.recues] == [str(partie.p["enregistree"]["numero"])]
    assert await _statut(partie) not in ("retenue", "annulee")
    await _rattraper(partie, termine=True)
    assert len(partie.e.source.prise.recues) == 1


async def test_un_appel_encore_en_cours_sa_commande_ne_part_pas(faire_monde, monkeypatch):
    """Pierre 27/11 ~4 h (decisions-du-coordinateur.md:125) : un appel jamais noté terminé ne retient plus sa commande pour toujours ; « encore en cours » = son dernier
    « oui » est plus récent que le plus long appel à la voix (avant : une heure, aujourd'hui fini)."""
    partie = await _retenue(faire_monde, monkeypatch)
    await _vieillir(partie, 10)
    await _rattraper(partie, termine=False)
    assert partie.e.source.prise.recues == [] and await _statut(partie) == "retenue"


async def test_des_retenues_plus_anciennes_d_appels_en_cours_ou_sans_appel_ne_bloquent_pas_celle_d_un_appel_termine(faire_monde, monkeypatch):
    """Audit 8b-1a, R2 : 51 lignes d'appels encore en cours et 51 sans appel, toutes plus anciennes : la ligne de l'appel terminé part quand même."""
    partie = await _retenue(faire_monde, monkeypatch)
    await _vieillir(partie, 60)
    await partie.e.monde.c.execute(
        "INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, appel_id, maj_le, accord_donne_le) "  # décor (clôture lot 1) : l'heure de l'accord que « retenue » exige (063), alignée sur maj_le
        "SELECT gen_random_uuid(), 'B' || g, $1, 'emporter', 0, 'retenue', CASE WHEN g <= 51 THEN 'en-cours-' || g END, (SELECT maj_le FROM mark.resto_commande WHERE appel_id = $2) - interval '1 hour', (SELECT maj_le FROM mark.resto_commande WHERE appel_id = $2) - interval '1 hour' "
        "FROM generate_series(1, 102) g", partie.e.monde.a, str(partie.e.ctx.run_id),
    )
    await _rattraper(partie, termine=True)
    assert [str(r["numero"]) for r in partie.e.source.prise.recues] == [str(partie.p["enregistree"]["numero"])]
    assert await partie.e.monde.c.fetchval("SELECT count(*) FROM mark.resto_commande WHERE statut = 'retenue'") == 102   # les autres n'ont pas bougé


@pytest.mark.parametrize("reglage, age, part", [(None, 0, False), (30, 10, False), (30, 40, True)])
async def test_le_delai_du_filet_est_un_reglage_du_module(faire_monde, monkeypatch, reglage, age, part):
    assert isinstance(PAR_DEFAUT_DU_MODULE["filet_retenue_min"], int) and PAR_DEFAUT_DU_MODULE["filet_retenue_min"] > 0
    partie = await _retenue(faire_monde, monkeypatch)
    if reglage is not None:
        await partie.e.monde.c.execute("UPDATE mark.resto_reglage SET filet_retenue_min = $2 WHERE site_id = $1", partie.e.monde.a, reglage)
    await _vieillir(partie, age)
    await _rattraper(partie, termine=True)
    assert (len(partie.e.source.prise.recues) == 1) is part
