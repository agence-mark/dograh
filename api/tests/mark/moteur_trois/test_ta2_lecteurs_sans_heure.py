"""[.mark] Lot 4, L4-4 (fiche « temps d'attente et conseil », lot TA-2, geste 7 bis, T13b) : les lecteurs d'une commande SANS heure (``heure_annoncee`` NULL, V-6 d'Evan).

V-6 : un chiffre vide ne bloque pas la vente, la commande est prise sans heure (l'écriture est le lot L4-5). Ici, chaque lecteur de ``heure_annoncee`` sait la lire NULL :
jamais une heure inventée (Q4-3, tranchée par Pierre le 03/12 15 h 05), la ligne marquée « heure à confirmer » (P13).
Ex. Client « Une margherita à emporter. » … « Oui. » / Agent « C'est noté, le restaurant vous confirmera l'heure. » / SMS « … heure à confirmer par le restaurant. »

Le décor pose ``heure_annoncee = NULL`` (la colonne l'accepte, migration 026) : la commande sans heure n'est pas encore écrite par la porte avant L4-5.

| N° | Test | Ce qu'il prouve |
|---|---|---|
| T13b ticket | ``test_ticket_dit_heure_a_confirmer`` | le ticket dit « Heure à confirmer » en gras, jamais « Prête … à » ; témoin : une heure, « Prête » |
| T13b courriel | ``test_courriel_du_secours_dit_heure_a_confirmer`` | la fiche jointe au courriel de secours dit « à confirmer », jamais « dès que possible » (une promesse que personne n'a faite) |
| T13b caisse | ``test_caisse_ne_recoit_aucune_heure_prevue`` | le corps HubRise d'une commande sans heure n'a pas d'``expected_time`` (garde ; Q4-2 : voir le rapport) |
| T13b SMS | ``test_sms_de_confirmation_dit_heure_a_confirmer`` | le SMS « enregistrée » part avec « heure à confirmer » dans ``heure`` et ``quand``, aucun chiffre (Q4-3) |
| T13b SMS | ``test_sms_de_la_modification_dit_heure_a_confirmer`` | la neuve sans heure : le SMS « modifiée » part avec « heure à confirmer » (Q4-3 remplace C8 : plus de silence) |
| T13b écran | ``test_commande_de_l_appel_marquee`` | la commande lue pour l'appel porte ``heure_a_confirmer`` vrai ; témoin : avec une heure, faux |
| T13b flux | ``test_flux_commande_creee_marquee`` | ``commande.creee`` porte ``heure_a_confirmer`` vrai, accepté par le contrat du flux ; témoin : avec une heure, absent |
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from api.db.bases_clients import restauration_salle_ecran as salle_db
from api.services.restauration.appel_et_memoire import flux
from api.services.restauration.caisse import envoi_caisse as EC
from api.services.restauration.caisse.prises import hubrise_traduction as HT
from api.services.restauration.caisse.prises import ticket as TICKET
from api.services.restauration.envois_et_sms import sms_restauration as sms_resto
from api.services.restauration.envois_et_sms.sms_restauration import Envoi
from api.tests.mark.banc_a.commun import base_essai, base_prete, faire_monde  # noqa: F401
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.porte_essai import essai_de  # noqa: F401
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import changer, premiere_commande, second_appel

SANS_HEURE = {
    "numero": "11111111-2222-3333-4444-555555555555", "numero_court": "L12", "mode": "emporter", "heure_annoncee": None, "heure_voulue": None, "total": 1250, "note": None,
    "client": {"telephone": "+33611111111", "prenom": "Léa"}, "lignes": [{"nom": "Margherita", "quantite": 1, "code_caisse": "MAR", "prix_unitaire": 1250}],
}
VINGT_HEURES = datetime(2026, 11, 12, 20, 0, tzinfo=ZoneInfo("Europe/Paris"))
ENREGISTREE = "commande_enregistree"


@pytest.fixture
def sorties(monkeypatch):
    """Les SMS demandés et les événements du flux, recueillis (aucun tiers, aucun Redis)."""
    vus: dict[str, list] = {"sms": [], "flux": []}

    async def faux_sms(organization_id, destinataire, modele, fiche, cle_unique):
        if cle_unique in {e["cle"] for e in vus["sms"]}:
            return Envoi.DEJA_FAIT
        vus["sms"].append({"a": destinataire, "modele": modele, "fiche": fiche, "cle": cle_unique})
        return Envoi.PARTI

    async def emettre(organization_id, etablissement_id, type_, donnees):
        vus["flux"].append((type_, donnees))

    monkeypatch.setattr(sms_resto, "envoyer_un_sms", faux_sms)
    monkeypatch.setattr(flux, "emettre", emettre)
    return vus


async def _allumer(e, declencheur: str) -> None:
    await e.monde.c.execute("INSERT INTO mark.resto_envoi (site_id, type, declencheur, texte, actif) VALUES ($1, 'sms', $2, $3, true)", e.monde.a, declencheur,
                            "Merci {{prenom}}, {{numero_court}} : {{heure}}")


async def _sans_heure(e) -> None:
    await e.monde.c.execute("UPDATE mark.resto_commande SET heure_annoncee = NULL WHERE appel_id = $1", str(e.ctx.run_id))


def _sans_chiffre_et_a_confirmer(valeur: object) -> bool:
    return isinstance(valeur, str) and "heure à confirmer" in valeur and not re.search(r"\d", valeur)


# --------------------------------------------------------------------------- ticket, courriel, caisse (sans base)


def test_ticket_dit_heure_a_confirmer():
    lignes = TICKET.lignes_du_ticket(SANS_HEURE)
    assert ("gras", "Heure à confirmer") in lignes, lignes
    assert not any(texte.startswith("Prête") for _, texte in lignes), lignes
    temoin = TICKET.lignes_du_ticket({**SANS_HEURE, "heure_annoncee": VINGT_HEURES})
    assert ("gras", "Prête 12/11 à 20:00") in temoin and not any("à confirmer" in texte for _, texte in temoin), temoin


def test_courriel_du_secours_dit_heure_a_confirmer():
    _, corps = EC.texte_du_secours(SANS_HEURE, "la caisse ne répond pas")
    assert "Heure annoncée : à confirmer" in corps and "dès que possible" not in corps, corps


def test_caisse_ne_recoit_aucune_heure_prevue():
    assert "expected_time" not in HT.commande_vers_hubrise(SANS_HEURE)
    assert "expected_time" not in HT.commande_vers_hubrise({**SANS_HEURE, "heure_voulue": None})


# --------------------------------------------------------------------------- SMS, écran, flux (vraie porte, vraie base)


async def test_sms_de_confirmation_dit_heure_a_confirmer(essai_de, sorties):  # noqa: F811
    e, _ = await AC.jusqu_a_la_confirmation(essai_de)
    await _allumer(e, ENREGISTREE)
    await _sans_heure(e)
    await e.finir_l_appel()
    (sms,) = sorties["sms"]
    assert _sans_chiffre_et_a_confirmer(sms["fiche"]["heure"]) and _sans_chiffre_et_a_confirmer(sms["fiche"]["quand"]), sms


async def test_sms_de_la_modification_dit_heure_a_confirmer(essai_de, sorties):  # noqa: F811
    e1, _, _ = await premiere_commande(essai_de)
    await _allumer(e1, ENREGISTREE)
    sorties["sms"].clear()
    e2 = await second_appel(e1)
    await changer(e2)
    await _sans_heure(e2)
    await e2.finir_l_appel()
    modifiees = [s for s in sorties["sms"] if s["cle"] and not s["cle"].endswith(":annulee")]
    assert len(modifiees) == 1, sorties["sms"]
    assert _sans_chiffre_et_a_confirmer(modifiees[0]["fiche"]["heure"]), modifiees


async def test_commande_de_l_appel_marquee(essai_de, sorties):  # noqa: F811
    e, _ = await AC.jusqu_a_la_confirmation(essai_de)
    temoin = await salle_db.commandes_de_l_appel(e.monde.c, e.monde.a, str(e.ctx.run_id))
    assert temoin[0]["heure_annoncee"] is not None and temoin[0]["heure_a_confirmer"] is False, temoin
    await _sans_heure(e)
    (lue,) = await salle_db.commandes_de_l_appel(e.monde.c, e.monde.a, str(e.ctx.run_id))
    assert lue["heure_annoncee"] is None and lue["heure_a_confirmer"] is True, lue
    from api.schemas.restauration_salle import CommandeDeLAppel

    assert CommandeDeLAppel.model_validate(lue).heure_a_confirmer is True


async def test_flux_commande_creee_marquee(essai_de, sorties):  # noqa: F811
    e, _ = await AC.jusqu_a_la_confirmation(essai_de)
    await _sans_heure(e)
    await e.finir_l_appel()
    (creee,) = [d for t, d in sorties["flux"] if t == "commande.creee"]
    assert creee["heure_annoncee"] is None and creee.get("heure_a_confirmer") is True, creee
    assert flux.verifier("commande.creee", creee)["heure_a_confirmer"] is True
    avec_heure = {"numero": str(uuid.uuid4()), "numero_court": "L1", "mode": "emporter", "heure_annoncee": VINGT_HEURES, "total": 1000}
    assert "heure_a_confirmer" not in flux.verifier("commande.creee", avec_heure)


async def test_l_ecran_de_salle_lit_la_regle_commune_de_l_heure_a_confirmer(essai_de, sorties, monkeypatch):  # noqa: F811
    """L4-5 (faible du rendu) : la condition « sans heure » n'a qu'une définition (``qui_prevenir.heure_a_confirmer``), lue par le flux, l'alerte ET l'écran de salle : si la règle
    change, la ligne de l'appel la suit (pas de copie en couche base). Vu rouge quand l'écran garde sa propre copie."""
    from api.services.restauration.caisse import qui_prevenir

    e, _ = await AC.jusqu_a_la_confirmation(essai_de)
    monkeypatch.setattr(qui_prevenir, "heure_a_confirmer", lambda commande: True)
    (lue,) = await salle_db.commandes_de_l_appel(e.monde.c, e.monde.a, str(e.ctx.run_id))
    assert lue["heure_annoncee"] is not None and lue["heure_a_confirmer"] is True, lue
