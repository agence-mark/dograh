"""[.mark] Clôture du lot 4, relecteurs finaux, défaut 2 : Q-N16 (2) réserve la lecture de la rubrique à « sans allergie en jeu ».

Client : « Une allergie au gluten, qu'est-ce que vous me conseillez ? » (trois fois de suite) / Agent : deux plats sûrs, deux autres, puis « je ne peux pas le garantir » ;
avant, la troisième demande rendait ``tout_lire_possible`` (lire toute la rubrique, plats avec gluten compris).
"""

from __future__ import annotations

import pytest

from api.services.actions_communes import phrases_d_information as INFO
from api.services.commande import panier as P
from api.services.commande.moteur.socle import CLE_NOTES_DU_GREFFIER

from .test_co2_conseil import art, conseil, noms

ARTICLES = [art("a", "Classic", signalements=[{"code": "gluten"}])] + [art(str(i), f"Sans {i}") for i in range(4)]


@pytest.mark.parametrize("variante", ["en_case", "dite_plus_tot", "mot_inconnu"])
@pytest.mark.parametrize("demande", [3, 4])
async def test_une_allergie_en_jeu_ne_lit_jamais_la_rubrique(variante, demande):
    p = P.nouveau()
    cases = {"rubrique": "Burgers"}
    if variante == "en_case":
        cases["a_eviter"] = "gluten"
    elif variante == "mot_inconnu":
        cases["a_eviter"] = "kiwi"
    else:
        p[CLE_NOTES_DU_GREFFIER] = {"allergie": "gluten"}
    for _ in range(demande - 1):
        await conseil(ARTICLES, p, **cases)
    r = await conseil(ARTICLES, p, **cases)
    assert not r["faits"].get("tout_lire_possible"), r
    assert r["faits"].get("aucun_plat_permis") is True and r.get("a_faire") == INFO.CONSIGNE_NON_GARANTI and not noms(r), r


async def test_voisin_sans_allergie_la_troisieme_demande_lit_la_rubrique():
    p = P.nouveau()
    for _ in range(2):
        await conseil(ARTICLES, p, rubrique="Burgers")
    assert (await conseil(ARTICLES, p, rubrique="Burgers"))["faits"].get("tout_lire_possible") is True


# Audit n° 17 : tant qu'il reste des plats sûrs jamais proposés, la 3e demande avec une allergie les propose encore ; « non garanti » seulement quand il n'en reste plus.
PLATS_SURS = [art("a", "Classic", signalements=[{"code": "gluten"}])] + [art(str(i), f"Sans {i}") for i in range(8)]


@pytest.mark.parametrize("demande", [3, 4])
async def test_une_allergie_propose_encore_les_plats_surs_restants(demande):
    p = P.nouveau()
    cases = {"rubrique": "Burgers", "a_eviter": "gluten"}
    for _ in range(demande - 1):
        await conseil(PLATS_SURS, p, **cases)
    r = await conseil(PLATS_SURS, p, **cases)
    assert noms(r), r
    assert not r["faits"].get("tout_lire_possible") and not r["faits"].get("aucun_plat_permis"), r
    assert all(n != "Classic" for n in noms(r)), r
