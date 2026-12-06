"""[.mark] Clôture lot 3, A-3 suite (03-envoi-et-alertes § A et B, INV-24 ; 99-a-valider A-3 ; décision du coordinateur du 03/12, bloc « A-3 suite, choix du coordinateur »).

1. Une allergie qui n'a pas pu être lue ou écrite parce que la base est illisible est une PANNE : l'alerte part au restaurant ET à .mark.
2. Une alerte sans organisation : un essai (la fonction reçoit ``None``) = journal seulement, aucun courriel ni SMS, et la marque n'est PAS défaite (pas de rejeu sans fin) ;
   une vraie fin d'appel sans organisation = panne de notre code : .mark prévenu, UNE fois.
3. La raison ``echouee_tenue_par_la_caisse`` a son texte dans ``TEXTES_D_ALERTE`` (décision « suite CMD-12 rendue »).

Ex. Client « Mon fils est allergique aux noix. » / la base ne répond pas / le restaurant reçoit « allergie non transmise », et .mark aussi.
"""

from __future__ import annotations

from typing import Any

import pytest

from api.services.apres_appel import notification
from api.services.restauration.caisse import demande_non_reglee as DNR
from api.services.restauration.caisse import envoi_caisse as EC


def _notifier_qui_note(monkeypatch) -> list[tuple[Any, str]]:
    appels: list[tuple[Any, str]] = []

    async def notifier(organisation, _sujet, _texte, *, portee: str):
        appels.append((organisation, portee))
        return ["quelqu-un@essai.test"] if (organisation is not None or portee == "mark") else []

    monkeypatch.setattr(notification, "notifier", notifier)
    return appels


def _cle_en_memoire(monkeypatch) -> set[str]:
    prises: set[str] = set()

    async def une_fois(cle):
        if cle in prises:
            return False
        prises.add(cle)
        return True

    async def oublier(cle):
        prises.discard(cle)

    monkeypatch.setattr(DNR, "une_seule_fois", une_fois)
    monkeypatch.setattr(DNR, "oublier_une_fois", oublier)
    return prises


@pytest.mark.asyncio
async def test_allergie_sans_base_est_une_panne_de_mark():
    vues: list[str] = []

    async def secours(_organisation, _sujet, _texte):
        vues.append(EC._PORTEE_DU_SECOURS.get())
        return ["x@essai.test"]

    assert await EC.alerter_l_allergie_sans_base(7, secours, court="L12", allergie="noix", telephone="+33611111111")
    assert vues == ["organisation", "mark"], vues  # le restaurant ET .mark ; P3 (lot propreté, note du 04/12 § 2a, Q-N1 ; décision d'Evan du 05/12) : le restaurant lit son courriel complet (portée « organisation »), .mark reçoit un envoi court à part (portée « mark »)


@pytest.mark.asyncio
async def test_fin_d_appel_allergie_base_illisible_part_au_restaurant_et_a_mark(monkeypatch):
    """Client « Mon fils est allergique aux noix. » / la base ne répond pas : le courriel part au restaurant ET à .mark."""
    appels = _notifier_qui_note(monkeypatch)
    _cle_en_memoire(monkeypatch)

    async def pas_de_base(*_a, **_k):
        return None

    monkeypatch.setattr(DNR, "_se_connecter", pas_de_base)
    fiche = {DNR.contrat.CLE_PRETE_RETROUVEE: {"numero": "n-1", "numero_court": "L12", "telephone": "+33611111111", "etablissement_id": 1}, "allergie": "noix"}
    await DNR.alerter_la_demande_non_reglee(7, "appel-1", fiche)
    assert appels == [(7, "organisation"), (7, "mark")], appels  # P3 (lot propreté, note du 04/12 § 2a, Q-N1 ; décision d'Evan du 05/12) : le restaurant lit son courriel complet (portée « organisation »), .mark reçoit un envoi court à part (portée « mark »)


@pytest.mark.asyncio
async def test_alerte_du_restaurant_sans_organisation_reste_au_journal(monkeypatch):
    appels = _notifier_qui_note(monkeypatch)
    rendu = await EC.secours_par_defaut(None, "Commande L12 : à voir", "texte")
    assert appels == [], appels  # ni courriel ni .mark pour un essai
    assert rendu, "le journal compte comme dit : la marque n'est pas défaite"


@pytest.mark.asyncio
async def test_une_panne_de_mark_sans_organisation_part_quand_meme_a_mark(monkeypatch):
    appels = _notifier_qui_note(monkeypatch)
    await EC.secours_par_defaut(None, "panne", "texte")  # portée « organisation » : journal
    with EC.portee_du_secours("mark"):
        await EC.secours_par_defaut(None, "panne", "texte")
    assert appels == [(None, "mark")], appels  # une panne de .mark reste dite à .mark, même sans organisation ; P3 ter (Q-N1) : portée « mark » écrite en clair, plus de « tous »


@pytest.mark.asyncio
async def test_sans_organisation_deux_passages_une_seule_alerte(monkeypatch):
    appels = _notifier_qui_note(monkeypatch)
    etat = {"marque": False, "alertes": 0, "defaites": 0}

    async def marque() -> bool:
        if etat["marque"]:
            return False
        etat["marque"] = True
        return True

    async def alerte() -> bool:
        etat["alertes"] += 1
        return await EC.alerter_sans_commande(None, None, None, "introuvable", EC.secours_par_defaut, telephone="+33611111111", cle="")

    async def defaire() -> None:
        etat["marque"] = False
        etat["defaites"] += 1

    async def confirmer() -> None:
        return None

    class _Connexion:
        def transaction(self):
            class _T:
                async def __aenter__(self_):
                    return None

                async def __aexit__(self_, *_):
                    return False

            return _T()

    premier = await EC.marquer_puis_alerter(_Connexion(), marque, alerte, quoi="essai", defaire=defaire, confirmer=confirmer)
    second = await EC.marquer_puis_alerter(_Connexion(), marque, alerte, quoi="essai", defaire=defaire, confirmer=confirmer)
    assert (premier, second) == (EC.PARTI, EC.DEJA)
    assert etat == {"marque": True, "alertes": 1, "defaites": 0}, etat
    assert not [a for a in appels if a[1] in ("tous", "organisation")], appels  # aucun courriel au restaurant


@pytest.mark.asyncio
async def test_vraie_fin_d_appel_sans_organisation_previent_mark_une_fois(monkeypatch):
    appels = _notifier_qui_note(monkeypatch)
    _cle_en_memoire(monkeypatch)
    fiche = {DNR.contrat.CLE_DEMANDE_NON_REGLEE: {"raison": "introuvable", "telephone": "+33611111111", "le": None}}
    await DNR.alerter_la_demande_non_reglee(None, "appel-sans-organisation-1", fiche)
    await DNR.alerter_la_demande_non_reglee(None, "appel-sans-organisation-1", fiche)
    assert appels == [(None, "mark")], appels  # .mark seul, une fois


def test_la_raison_echouee_tenue_par_la_caisse_a_son_texte():
    entree = EC.TEXTES_D_ALERTE.get("echouee_tenue_par_la_caisse")
    assert entree is not None and not entree.ticket
    sujet, corps = EC.texte_du_secours({"numero": "abcdef123456", "numero_court": "L12", "client": {"telephone": "+33611111111"}, "lignes": [], "mode": "retrait",
                                        "heure_annoncee": None, "total": 1000}, "echouee_tenue_par_la_caisse")
    assert "L12" in sujet and "deux fois" in corps, (sujet, corps)
