"""[.mark] Une seule voix, lot B : corrections de la relecture indépendante (allergie de la case sans greffier, fin d'appel, souffle, fiche d'après l'appel).

Chaque test est de COMPORTEMENT : débrancher la fonction qu'il nomme le met au rouge.
"""

from __future__ import annotations

import pytest

from api.services.commande import panier as P
from api.services.commande import etape as ETAPE
from api.services.restauration.caisse.envoi_a_la_fin import allergie_non_transmise


def _fiche_reprise_case_seule(dite: str) -> dict:
    p = P.nouveau()
    p["etape"] = ETAPE.ENREGISTREE
    p["enregistree"] = {"numero": "L1", "numero_court": "T1", "remplace": "L1", "ou_en_est": "pas_encore_partie"}
    p[ETAPE.CLE_ALLERGIE_DE_LA_REPRISE] = "lait"
    p["allergie"] = dite  # la case de la fiche, gabarit sans greffier : aucune note du greffier
    return {P.CLE: p}


def test_c1_commande_reprise_allergie_de_la_case_seule_alerte_le_restaurant():
    assert allergie_non_transmise(_fiche_reprise_case_seule("noix")) == ("L1", "noix")


def test_c1_temoin_la_case_deja_sur_la_commande_n_alerte_pas():
    assert allergie_non_transmise(_fiche_reprise_case_seule("lait")) is None


async def test_c1_le_filet_voit_aussi_la_case_allergie(monkeypatch):
    from datetime import datetime, timezone

    from api.db import db_client
    from api.services.restauration.appel_et_memoire import memoire_de_l_appel as M

    maintenant = datetime.now(timezone.utc)
    demandes = []

    async def lecture(*, organization_id, depuis, cle_de_la_fiche, cle_de_la_valeur):
        demandes.append(cle_de_la_valeur)
        return [(7, True, "twilio", maintenant, "noix")] if cle_de_la_valeur == "allergie" else []

    async def etats(ids, organization_id):
        return {i: object() for i in ids}

    monkeypatch.setattr(db_client, "get_workflow_runs_with_context_value", lecture)
    monkeypatch.setattr(M, "etats_des_appels_en_base", etats)
    fiches = await M.fiches_aux_notes_en_base(1, maintenant)
    assert fiches and [f.appel_id for f in fiches] == ["7"], (fiches, demandes)


def _reglages(mode: str):
    from api.services.workflow import fiche_au_fil_de_leau as F
    from api.tests.mark.test_clavier_porte_la_fiche import FICHE

    reglages = F.ReglagesFiche.depuis({**FICHE, F.CLE_MODE: mode})
    assert reglages is not None
    return F, reglages


def test_c2_fin_d_appel_la_consigne_et_l_entete_ne_parlent_pas_de_greffier():
    F, r = _reglages("fin_d_appel")
    consigne, entete = F.consigne_du_mode(r), F.entete_etat(r)
    assert consigne and entete
    for texte in (consigne, entete):
        assert "greffier" not in texte.lower() and "écoute" not in texte.lower(), texte
    assert "code" in consigne and "fin de l'appel" in entete


def test_c2_temoin_le_mode_greffier_garde_ses_textes():
    F, r = _reglages("greffier")
    assert "greffier" in F.consigne_du_mode(r) and "greffier" in F.entete_etat(r)


def test_c2_fin_d_appel_rien_n_attend_une_confirmation_du_greffier(monkeypatch):
    F, fin = _reglages("fin_d_appel")
    _, greffier = _reglages("greffier")
    monkeypatch.setattr(F, "_a_confirmer_depuis_peu", lambda *a, **k: True)
    assert F.confirmation_en_attente(greffier, {}) is True  # témoin : le greffier attend bien sa confirmation
    assert F.confirmation_en_attente(fin, {}) is False
    assert F.delai_des_notes(fin) == F.DELAI_DES_NOTES_EN_COURS and F.delai_des_notes(greffier) == F.DELAI_DU_GREFFIER


def test_c6_le_segment_nie_seul_est_retire():
    from api.services.restauration.carte_et_allergenes.signalements import signalement_d_allergie as sig

    assert sig("je ne suis pas allergique mais ma fille est allergique aux noix") == ["fruits_a_coque"]
    assert sig("je ne suis pas allergique aux noix mais allergique au lait") == ["lait"]
    assert sig("je ne suis pas allergique") is None
    assert sig("pas d'allergie aux noix") is None
