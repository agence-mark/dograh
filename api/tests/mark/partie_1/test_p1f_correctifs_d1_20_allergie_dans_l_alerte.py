"""[.mark] Correctifs D1 (02/12), point 20 de l'audit complet de Pierre : l'allergie suit l'alerte « devenue prête » et « changée par un autre appel ».

Ex. Client « Ajoutez une regina, et je suis allergique aux arachides » alors que la commande est déjà prête en cuisine.
Avant : le restaurant lit « changement non passé » sans l'allergie ; après : l'allergie est dans le message (SMS en tête, courriel).
"""

from __future__ import annotations

import ast
import pathlib
import uuid

import pytest

from api.services.restauration.caisse import envoi_a_la_fin as FIN
from api.services.restauration.caisse.prises.capacites import Relecture
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import alertes_de_la_raison, changer, lignes_de_l_appel, premiere_commande, second_appel
from api.tests.mark.partie_1.test_p1f_lot10b_c_fin_et_filet import _alertes
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")


async def _devenue_prete(essai_de, monkeypatch, note: str | None) -> list[str]:
    alertes = _alertes(monkeypatch)
    e1, _ancienne, court = await premiere_commande(essai_de)
    e2 = await second_appel(e1)

    async def relue_prete(numero, ref_fournisseur=None):
        return Relecture("prete", ref_fournisseur or f"T-{str(numero)[:8]}", False)

    await changer(e2)
    e2.source.prise.faire_relire = relue_prete
    if note:
        neuve = (await lignes_de_l_appel(e2))[0]
        await e2.monde.c.execute("UPDATE mark.resto_commande SET note = $2 WHERE numero = $1", uuid.UUID(str(neuve["numero"])), note)
    await e2.finir_l_appel()
    return alertes_de_la_raison(alertes, FIN.RAISON_PRETE_CHANGEE, court)


async def test_prete_changee_dit_l_allergie(essai_de, monkeypatch):
    textes = await _devenue_prete(essai_de, monkeypatch, "Allergie : arachides")
    assert textes and all("Allergie dite : arachides" in t for t in textes), textes  # la ligne que seul le paramètre de l alerte écrit (la note jointe ne la porte pas)


async def test_temoin_prete_changee_sans_allergie_n_en_invente_pas(essai_de, monkeypatch):
    textes = await _devenue_prete(essai_de, monkeypatch, None)
    assert textes and not any("Allergie dite" in t for t in textes), textes


@pytest.mark.parametrize("raison", ["RAISON_PRETE_CHANGEE", "RAISON_CHANGEE_PAR_UN_AUTRE"])
def test_inventaire_les_deux_alertes_passent_l_allergie(raison):
    """Chaque appel de ``alerter`` de ces deux raisons porte ``allergie=``."""
    source = pathlib.Path(FIN.__file__).read_text(encoding="utf-8")
    appels = [
        n for n in ast.walk(ast.parse(source))
        if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "alerter" and any(isinstance(a, ast.Name) and a.id == raison for a in n.args)
    ]
    assert appels, raison
    assert all(any(k.arg == "allergie" for k in a.keywords) for a in appels), raison
