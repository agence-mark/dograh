"""[.mark] Clôture du moteur, lot 2 (R-F) : des enchaînements tirés au hasard (graine fixe), tous les invariants lisibles en base contrôlés après CHAQUE pas.

Un appel de l'essai joue une suite de pas : ajouter un article, enregistrer (jusqu'au « oui »), dire une allergie, annuler (avec son « oui »), annuler pendant une panne
de la base, puis la fin de l'appel, parfois rejouée. Après chaque pas : ``invariants_moteur.tous_les_controles``. Les invariants que le lot 3 doit encore rendre tenus
(``ECARTS_CONNUS``) sont écartés nommément : chacun a son test rouge dans ``test_cloture_l2_invariants.py``, et ce test-ci cherche les AUTRES croisements.
Un échec donne la graine et la suite des pas : le cas se rejoue tel quel.
"""

from __future__ import annotations

import random

import pytest

from api.db.bases_clients import restauration_liaison as liaison_db
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1 import invariants_moteur as INV
from api.tests.mark.partie_1.aides_briques import brique
from api.tests.mark.partie_1.test_p1f_correctifs_audit_final_f1_version_remplacee import _alertes_recues
from api.tests.mark.partie_1.test_p1f_t37_annulation_base_en_panne import _demander_l_annulation

GRAINE = 20261202
SUITES = 10
PAS_PAR_SUITE = 6
PAS = ("ajouter", "enregistrer", "allergie", "annuler", "annuler_en_panne", "raccrocher_et_rejouer")
# Invariants non tenus, écartés ici, chacun vu rouge dans test_cloture_l2_invariants.py (lot 3 : les retirer de cette liste en les rendant tenus)
ECARTS_CONNUS = ()  # INV-22b tenu au lot 3 (CMD-5, R3/R4) : la liste des écarts est vide (INV-4 tenu au lot 3 : CMD-2 suspendre, CMD-17 ligne neuve qui remplace l'annulée)


# Version longue (Pierre, 02/12, rattrapage du lot 2 au début du lot 3) : plusieurs centaines de suites, graines variées, suites plus longues ; hors de la liste rapide
GRAINES_LONGUES = (1, 7, 42, 20261202, 987654)
SUITES_LONGUES = 80
PAS_PAR_SUITE_LONGUE = 9


def _suites(graine: int = GRAINE, nombre: int = SUITES, longueur: int = PAS_PAR_SUITE) -> list[list[str]]:
    hasard = random.Random(graine)
    return [[hasard.choice(PAS) for _ in range(longueur)] for _ in range(nombre)]


async def _ajouter(e, _monkeypatch) -> None:
    await e.tour("un gâteau aux noix", ajouter=[{"article": "gâteau aux noix", "quantite": 1}])
    await AC.refuser_la_proposition(e)


async def _enregistrer(e, _monkeypatch) -> None:
    if not (e.p.get("lignes") or []):
        await _ajouter(e, _monkeypatch)
    if e.p.get("enregistree"):
        # Client « C'est tout. » sur une commande déjà enregistrée et inchangée : le moteur répond « déjà fait », sans relecture ; le pas s'arrête là
        # (version longue du 02/12 : 58 suites tombaient sur ce cas, la préparation s'adapte, règle 1)
        r = await e.tour("non merci, c'est tout", c_est_tout=True)
        if r.get("raison") == "deja_fait":
            return
    await AC.jusqu_a_l_enregistrement(e, prenom="Léa", telephone="0612345678")


async def _allergie(e, _monkeypatch) -> None:
    async def rattraper(delai: float) -> bool:
        e.fiche_de_l_appel["allergie"] = "noix"
        return True

    e.ctx.rattraper = rattraper
    await e.tour("ah, et mon fils est allergique aux noix", note_generale="allergique aux noix")


async def _annuler(e, _monkeypatch) -> None:
    q = await _demander_l_annulation(e)
    if q and q.get("id"):
        await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})


async def _annuler_en_panne(e, monkeypatch) -> None:
    """Le « oui » à l'annulation pendant que la base lève (``ConnectionError``) sur la marque ; la base revient ensuite."""
    q = await _demander_l_annulation(e)
    if not (q and q.get("id")):
        return
    original = liaison_db.marquer_l_accord_retire

    async def en_panne(*args, **kwargs):
        raise ConnectionError("base en panne (essai)")

    monkeypatch.setattr(liaison_db, "marquer_l_accord_retire", en_panne)
    try:
        await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    finally:
        monkeypatch.setattr(liaison_db, "marquer_l_accord_retire", original)


async def _raccrocher_et_rejouer(e, _monkeypatch) -> None:
    await e.finir_l_appel()
    await e.finir_l_appel()  # la fin rejouée (le filet, un rejeu du serveur) : rien de plus


GESTES = {"ajouter": _ajouter, "enregistrer": _enregistrer, "allergie": _allergie, "annuler": _annuler, "annuler_en_panne": _annuler_en_panne,
          "raccrocher_et_rejouer": _raccrocher_et_rejouer}


async def _jouer(essai_de, monkeypatch, suite: list[str], etiquette: str) -> None:
    _alertes_recues(monkeypatch)
    e = await brique(essai_de, "INF6")
    finis: list[str] = []
    joues: list[str] = []
    for pas in suite:
        if finis:
            break  # l'appel est fini : la suite s'arrête là
        joues.append(pas)
        await GESTES[pas](e, monkeypatch)
        if pas == "raccrocher_et_rejouer":
            finis.append(str(e.ctx.run_id))
        ecarts = await INV.tous_les_controles(e.monde.c, appels_finis=finis, recues=e.source.prise.recues, sauf=ECARTS_CONNUS)
        assert ecarts == [], f"{etiquette} : {joues} -> {ecarts}"
    if not finis:
        await e.finir_l_appel()
        joues.append("fin")
        ecarts = await INV.tous_les_controles(e.monde.c, appels_finis=[str(e.ctx.run_id)], recues=e.source.prise.recues, sauf=ECARTS_CONNUS)
        assert ecarts == [], f"{etiquette} : {joues} -> {ecarts}"


@pytest.mark.parametrize("rang", range(SUITES))
async def test_enchainements_au_hasard_tous_les_invariants_tiennent_apres_chaque_pas(essai_de, monkeypatch, rang):
    await _jouer(essai_de, monkeypatch, _suites()[rang], f"graine {GRAINE}, suite {rang}")


@pytest.mark.combinaisons_longues
@pytest.mark.parametrize("graine", GRAINES_LONGUES)
@pytest.mark.parametrize("rang", range(SUITES_LONGUES))
async def test_enchainements_au_hasard_version_longue(essai_de, monkeypatch, graine, rang):
    """400 suites de 9 pas (5 graines x 80) : mêmes contrôles après chaque pas. Lancée à part (``-m combinaisons_longues``), jamais dans la liste rapide."""
    await _jouer(essai_de, monkeypatch, _suites(graine, SUITES_LONGUES, PAS_PAR_SUITE_LONGUE)[rang], f"graine {graine}, suite longue {rang}")


def test_temoin_les_suites_couvrent_chaque_pas():
    """Témoin : la graine fixe tire chaque pas au moins une fois (sinon un pas n'est jamais éprouvé)."""
    tires = {p for s in _suites() for p in s}
    assert tires == set(PAS), set(PAS) - tires
