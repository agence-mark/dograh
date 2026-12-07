"""[.mark] Lot 4, faible Q4-1 (audit 1 de L4-5 ; ``etat.md`` « Faibles du lot 4 ») : l'alerte « heure à confirmer » dont l'écriture au portail échoue.

Q4-1 (Pierre, 03/12 15 h 05) : une commande prise sans heure est dite au PORTAIL seul, ni SMS ni courriel. Décision du coordinateur du 04/12 08 h 49 (P6, A-3) et R-G du
04/12 08 h 53 (« comme avant P14 » se lit canal par canal) : un portail en échec est une panne de notre code : .mark reçoit un courriel, une fois ; l'alerte n'ayant ni
SMS ni courriel au restaurant, aucun SMS ne part. Avant : rien ne partait, personne n'était prévenu.

Exemple : Client « Une margherita à emporter. » (bouton vide) … « Oui. » / Agent « C'est noté, le restaurant vous confirmera l'heure. » ; l'écriture au portail lève
(bogue) → .mark reçoit « heure à confirmer, écriture au portail impossible » ; aucun SMS au restaurant.

| Test | Ce qu'il prouve |
|---|---|
| ``test_portail_en_echec_mark_prevenu_une_fois`` | portail qui lève : un courriel à .mark seul (portée ``mark``), rien au restaurant ; fin rejouée : pas de second courriel |
| ``test_portail_qui_ecrit_rien_a_mark`` | témoin : portail qui écrit, aucun courriel (Q4-1 : portail seul) |
"""

from __future__ import annotations

import uuid

import pytest

from api.services.apres_appel import notification
from api.services.restauration.caisse import envoi_caisse as EC
from api.tests.mark.banc_a.commun import faire_monde  # noqa: F401
from api.tests.mark.moteur_trois.test_ta2_faits_du_delai import (
    _alertes,
    _jusqu_a_l_enregistrement,
)
from api.tests.mark.partie_1.porte_essai import essai_de  # noqa: F401
from api.tests.mark.partie_1.test_cloture_l3_portail_en_echec import (
    _Canaux,
    _portail_qui_leve,
)
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401


def _courriels(monkeypatch) -> list[tuple[str, str, str]]:
    envoyes: list[tuple[str, str, str]] = []

    async def notifier(_organisation, sujet, texte, *, portee: str):
        envoyes.append((sujet, texte, portee))
        return ["quelqu-un@essai.test"]

    monkeypatch.setattr(notification, "notifier", notifier)
    return envoyes


async def _sans_heure_jusqu_a_l_enregistrement(e) -> str:
    await e.monde.c.execute("UPDATE mark.resto_reglage_type SET delai_annonce = NULL WHERE site_id = $1 AND type = 'emporter'", e.monde.a)
    await _jusqu_a_l_enregistrement(e)
    return e.p["enregistree"]["numero"]


@pytest.mark.parametrize("erreur", [RuntimeError("bogue de .mark"), ConnectionResetError("coupure brève")], ids=["bogue", "coupure"])
async def test_portail_en_echec_mark_prevenu_une_fois(essai_de, monkeypatch, erreur):  # noqa: F811
    canaux = _Canaux(monkeypatch)
    courriels = _courriels(monkeypatch)
    e = await essai_de("casa-italia")
    numero = await _sans_heure_jusqu_a_l_enregistrement(e)
    _portail_qui_leve(monkeypatch, erreur)
    await e.finir_l_appel()
    assert await e.monde.c.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1", uuid.UUID(numero)) != "retenue"
    assert await _alertes(e) == [], "décor : le portail n'a rien écrit"
    # P3 (note du 04/12 § 2a, Q-N1, décision d'Evan du 05/12) : .mark ne reçoit plus le texte du restaurant (donc plus LIGNE_DU_PORTAIL_EN_ECHEC) mais un envoi court ; on le reconnaît à son sujet.
    de_la_panne = [(sujet, texte, portee) for sujet, texte, portee in courriels if "écriture au portail impossible" in sujet]
    assert [portee for _, _, portee in de_la_panne] == ["mark"], courriels  # .mark seul : l'alerte n'avait aucun courriel au restaurant (canal par canal, 04/12 08 h 53)
    assert "heure à confirmer" in de_la_panne[0][0], de_la_panne
    assert canaux.sms == [], canaux.sms  # aucun SMS au restaurant (Q4-1 : ni SMS ni courriel)
    await e.finir_l_appel()  # rejouée : une fois
    assert "Détail au portail" in de_la_panne[0][1] and "Commande T1" in de_la_panne[0][1], de_la_panne  # envoi court de .mark (§ 2a)
    assert EC.LIGNE_DU_PORTAIL_EN_ECHEC not in de_la_panne[0][1], de_la_panne  # .mark ne reçoit pas le texte du restaurant
    assert len([1 for sujet, _, _ in courriels if "écriture au portail impossible" in sujet]) == 1, courriels


async def test_portail_qui_ecrit_rien_a_mark(essai_de, monkeypatch):  # noqa: F811
    """Témoin (vert avant et après) : le portail écrit l'alerte, aucun courriel ne part (Q4-1, portail seul)."""
    canaux = _Canaux(monkeypatch)
    courriels = _courriels(monkeypatch)
    e = await essai_de("casa-italia")
    numero = await _sans_heure_jusqu_a_l_enregistrement(e)
    await e.finir_l_appel()
    assert [r for r, n in await _alertes(e) if n == numero] == ["heure_a_confirmer"]
    assert [c for c in courriels if EC.LIGNE_DU_PORTAIL_EN_ECHEC in c[1] or "heure à confirmer" in c[0]] == [], courriels
    assert canaux.sms == [], canaux.sms
