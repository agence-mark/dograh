"""[.mark] Correctifs C2 (01/12), I1 de l'audit C2 : le code de remise et la lecture des offres se jugent à l'heure voulue, comme le chiffrage et l'écriture (``moment_de_la_commande``).

Happy hour à code ``HAPPY10`` de 18 h à 19 h. Client (appelle à 18 h 30) « Pour 20 h 30, j'ai le code HAPPY10 » : le code est connu mais hors de son créneau à l'heure voulue : fait ``hors_creneau``,
rien n'est posé, jamais « accepté » (avant : accepté à 18 h 30, puis la remise n'était pas chiffrée à 20 h 30). Témoin : « tout de suite » à 18 h 30 : le code est accepté.
La lecture « qu'est-ce que vous avez » suit la même heure : à 20 h 30, l'offre de 18 h-19 h n'est pas annoncée.
"""

from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

from api.db.bases_clients import horloge
from api.services.commande import moteur
from api.services.restauration.appel_et_memoire.appel import Lieu
from api.services.restauration.caisse.prises.prise_essai import PriseTest
from api.services.restauration.source_commande import SourceClasseur
from api.tests.mark import test_base_client as BASE
from api.tests.mark import test_restauration_classeur_commande as CLASSEUR

base_essai, base_prete, commerce = BASE.base_essai, BASE.base_prete, CLASSEUR.commerce

PARIS = ZoneInfo("Europe/Paris")
JEUDI_18H30 = datetime(2026, 11, 12, 18, 30, tzinfo=PARIS)
JEUDI_20H30 = JEUDI_18H30.replace(hour=20)


async def _source_avec_happy_hour_a_code(commerce) -> SourceClasseur:
    await commerce.c.execute(
        "INSERT INTO mark.resto_remise (site_id, ref, nom, mecanisme, declencheur, effet, perimetre, etat, cumul, moment, code) "
        "VALUES ($1, 'HAPPYC', 'Happy hour à code', 'pourcentage', '{}'::jsonb, '{\"pourcentage\": 10}'::jsonb, '{}'::jsonb, 'active', 'exclusive', $2::jsonb, 'HAPPY10')",
        commerce.a, json.dumps({"heures": [["18:00", "19:00"]]}))
    await commerce.c.execute(
        "INSERT INTO mark.resto_remise (site_id, ref, nom, mecanisme, declencheur, effet, perimetre, etat, cumul, moment) "
        "VALUES ($1, 'HAPPYV', 'Happy hour visible', 'pourcentage', '{}'::jsonb, '{\"pourcentage\": 5}'::jsonb, '{}'::jsonb, 'active', 'exclusive', $2::jsonb)",
        commerce.a, json.dumps({"heures": [["18:00", "19:00"]]}))
    return SourceClasseur(commerce.c, Lieu(commerce.base, commerce.a, 1), nom_prise="test", prise=PriseTest())


async def _dit(source, voulue: datetime | None):
    p = {"lignes": [], "mode": None, **({"heure_voulue": voulue} if voulue else {})}
    r = await moteur.poser_le_code_de_remise(source, p, None, "HAPPY10", False)
    return p, r


async def test_code_du_happy_hour_pour_20h30_appele_a_18h30_est_hors_creneau_jamais_accepte(commerce):
    source = await _source_avec_happy_hour_a_code(commerce)
    with horloge.remplacer(commerce.base, JEUDI_18H30):
        p, r = await _dit(source, JEUDI_20H30)
    assert r is not None and r.faits.get("raison") == "hors_creneau", r
    assert not p.get("codes_dits") and not p.get("remises_du_code"), p  # rien de posé : le code n'est pas « accepté »


async def test_temoin_code_pour_tout_de_suite_a_18h30_est_accepte(commerce):
    source = await _source_avec_happy_hour_a_code(commerce)
    with horloge.remplacer(commerce.base, JEUDI_18H30):
        p, r = await _dit(source, None)
    assert r is not None and r.faits.get("code") == "HAPPY10" and p["codes_dits"] == ["HAPPY10"], r


async def test_les_offres_dites_sont_celles_de_l_heure_voulue(commerce):
    source = await _source_avec_happy_hour_a_code(commerce)
    with horloge.remplacer(commerce.base, JEUDI_18H30):
        a_20h30 = await source.remises_en_cours(servi_le=JEUDI_20H30)
        tout_de_suite = await source.remises_en_cours()
    assert [r["ref"] for r in a_20h30] == [] and [r["ref"] for r in tout_de_suite] == ["HAPPYV"], (a_20h30, tout_de_suite)
