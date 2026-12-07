"""[.mark] Lot propreté P5 bis (audit de P5) : le repli neutre des consignes ne se fait plus en silence.

1. Sans métier inscrit, ``consigne()`` garde le texte neutre MAIS écrit, une fois par processus, un avertissement « aucun métier inscrit » au journal (sans donnée).
2. ``enregistrer_consignes`` refuse un texte vide : une inscription cassée est une erreur, pas un retour discret au neutre.

Client « On sera vingt-cinq samedi. » / transfert raté / le module restauration n'a pas été inscrit dans ce processus : le journal le dit une fois (avant : l'agent disait « l'établissement » sans que personne le sache).
"""

from __future__ import annotations

import pytest
from loguru import logger

from api.services.actions_communes import consignes_du_metier as C


@pytest.fixture(autouse=True)
def _etat_d_avant_remis():
    """Sauvegarde l'état d'avant (textes inscrits et drapeau de l'avertissement) et le remet : un cas ne masque jamais une inscription débranchée pour les suivants."""
    textes = dict(C._DU_METIER)
    averti = getattr(C, "_AVERTI", False)
    yield
    C._DU_METIER.clear()
    C._DU_METIER.update(textes)
    C._AVERTI = averti


def _avertissements(monkeypatch) -> list[str]:
    """Les messages WARNING que loguru écrit pendant le test (le drapeau « une fois » est remis à neuf)."""
    monkeypatch.setattr(C, "_AVERTI", False, raising=False)
    messages: list[str] = []
    ident = logger.add(lambda m: messages.append(m.record["message"]) if m.record["level"].name == "WARNING" else None, level="WARNING")
    monkeypatch.setattr(C, "_ident_du_test", ident, raising=False)
    return messages


def test_sans_metier_inscrit_le_neutre_est_rendu_et_le_journal_le_dit_une_fois(monkeypatch):
    messages = _avertissements(monkeypatch)
    try:
        C.enregistrer_consignes()
        premiere = C.consigne(C.A_FAIRE_DU_TRANSFERT)
        seconde = C.consigne(C.ECHEC_TRANSFERT_GRAND_GROUPE)
    finally:
        logger.remove(C._ident_du_test)
    assert premiere == C.NEUTRES[C.A_FAIRE_DU_TRANSFERT] and seconde == C.NEUTRES[C.ECHEC_TRANSFERT_GRAND_GROUPE]
    assert len([m for m in messages if "aucun métier inscrit" in m]) == 1, messages
    assert all(C.NEUTRES[c] not in m for c in C.CLES for m in messages), "le journal ne porte aucun texte de consigne"


def test_avec_un_metier_inscrit_le_journal_reste_silencieux(monkeypatch):
    messages = _avertissements(monkeypatch)
    try:
        C.enregistrer_consignes({C.A_FAIRE_DU_TRANSFERT: "texte du métier"})
        assert C.consigne(C.A_FAIRE_DU_TRANSFERT) == "texte du métier"
    finally:
        logger.remove(C._ident_du_test)
    assert not [m for m in messages if "aucun métier inscrit" in m], messages


@pytest.mark.parametrize("vide", ["", "   ", "\n"])
def test_un_texte_vide_est_refuse_et_l_etat_reste(vide):
    C.enregistrer_consignes({C.A_FAIRE_DU_TRANSFERT: "texte du métier"})
    with pytest.raises(ValueError):
        C.enregistrer_consignes({C.A_FAIRE_DU_TRANSFERT: vide, C.A_FAIRE_DE_LA_DEMANDE_A_RAPPELER: "autre texte"})
    assert C.consigne(C.A_FAIRE_DU_TRANSFERT) == "texte du métier"  # refusée en bloc : rien n'a été écrasé
