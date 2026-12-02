"""[.mark] Correctifs D1 (02/12), C2-I1b de l'audit C2 : un code de remise dit AVANT l'heure voulue recule quand l'heure est prise (fait ``remise_ne_s_applique_plus``).

Happy hour à code HAPPY10, de 18 h à 19 h. Client (appelle à 18 h 30) « J'ai le code HAPPY10 », puis « finalement pour 20 h 30 ».
Avant : le code reste accepté, la remise n'est plus chiffrée à 20 h 30 et rien ne le dit ; après : le fait ``remise_ne_s_applique_plus`` nomme la remise, le modèle le dit,
et le total dit est le total écrit. Témoin : l'heure donnée dans le créneau (18 h 45) ne change rien.
"""

from __future__ import annotations

import json
from datetime import datetime
from zoneinfo import ZoneInfo

from api.db.bases_clients import horloge
from api.services.commande import contrat as K
from api.tests.mark.partie_1 import aides_de_la_commande as AC

PARIS = ZoneInfo("Europe/Paris")
JEUDI_18H30 = datetime(2026, 11, 12, 18, 30, tzinfo=PARIS)


async def _monde_avec_le_code(e):
    await e.monde.c.execute(
        "INSERT INTO mark.resto_remise (site_id, ref, nom, mecanisme, declencheur, effet, perimetre, etat, cumul, moment, code) "
        "VALUES ($1, 'HAPPYC', 'Happy hour à code', 'pourcentage', '{}'::jsonb, '{\"pourcentage\": 10}'::jsonb, '{}'::jsonb, 'active', 'exclusive', $2::jsonb, 'HAPPY10')",
        e.monde.a, json.dumps({"heures": [["18:00", "19:00"]]}))
    await e.charger()  # un code de remise ouvre sa case : les objets de la carte sont relus avec la remise
    e.fiche_de_l_appel[K.CLE_DES_OBJETS] = (await e.source.charger_pour_l_appel())[1]
    await AC.a_emporter(e)
    await e.tour("une margherita", ajouter=[{"article": "margherita", "quantite": 1}])
    r = await e.tour("j'ai le code HAPPY10", code_de_remise="HAPPY10")
    assert e.p.get("codes_dits") == ["HAPPY10"], r


def _faits(retour: dict) -> str:
    return json.dumps(retour, ensure_ascii=False, default=str)


async def test_le_code_recule_quand_l_heure_voulue_sort_de_son_creneau(essai_de):
    e = await essai_de("briques/OFF3")
    with horloge.remplacer(e.monde.base, JEUDI_18H30):
        await _monde_avec_le_code(e)
        r = await e.tour("finalement pour vingt heures trente", heure="20h30")
    assert "remise_ne_s_applique_plus" in _faits(r) and "Happy hour à code" in _faits(r), r


async def test_temoin_l_heure_dans_le_creneau_ne_fait_rien_tomber(essai_de):
    e = await essai_de("briques/OFF3")
    with horloge.remplacer(e.monde.base, JEUDI_18H30):
        await _monde_avec_le_code(e)
        r = await e.tour("pour dix-huit heures quarante-cinq", heure="18h45")
    assert "remise_ne_s_applique_plus" not in _faits(r), r
