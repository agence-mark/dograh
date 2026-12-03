"""[.mark] Correctifs D1 (02/12), point 24 de l'audit complet de Pierre : le numéro du client ouvre le SMS de secours.

Un SMS est coupé à 160 signes. Commande de quatre lignes, envoi raté : avant, « Client +336… » était en fin de texte et disparaissait ; après, le numéro est dans les 160 premiers signes.
Ex. le restaurant lit « Client +33611111111 : commande L12 NON transmise a la caisse (…) » et rappelle le client, même sur un SMS coupé.
"""

from __future__ import annotations

import pytest

from api.services.restauration.caisse import envoi_caisse as EC
from api.tests.mark.partie_1.test_p1f_lot10b_d_alerte import _alerter, commande_d_essai, _echelle

QUATRE_LIGNES = [{"nom": "Pizza Margherita grande", "quantite": 2}, {"nom": "Calzone viande hachée oignons", "quantite": 1},
                 {"nom": "Tiramisu maison au café", "quantite": 3}, {"nom": "Boisson gazeuse bouteille d'un litre et demi", "quantite": 2}]


def _texte(modele: str, fiche: dict) -> str:
    for cle, valeur in fiche.items():
        modele = modele.replace("{{" + cle + "}}", str(valeur))
    return modele


@pytest.mark.parametrize("raison, plus", [("la caisse ne répond pas", {}), ("refus de la caisse : stock", {}),
                                          ("restée nouvelle depuis 15 minutes", {"nouvelle_depuis_min": 15, "delai_min": 10})])
async def test_le_numero_du_client_est_dans_les_160_premiers_signes(monkeypatch, raison, plus):
    vu = _echelle(monkeypatch, commande_d_essai(lignes=QUATRE_LIGNES))
    await _alerter(vu, raison, **plus)
    modele, fiche, _cle = vu["sms"][0]
    texte = _texte(modele, fiche)
    assert len(texte) > 160, "le cas doit être celui d'un SMS coupé"
    assert "+33611111111" in texte[:160], texte


async def test_temoin_une_raison_de_la_table_garde_son_texte(monkeypatch):
    """Les textes de la table (10B-d) ouvraient déjà sur le client : inchangés."""
    vu = _echelle(monkeypatch, commande_d_essai(lignes=QUATRE_LIGNES))
    await _alerter(vu, "accord_retire")
    assert vu["sms"][0][0] == EC.TEXTES_D_ALERTE["accord_retire"].sms


async def test_avec_une_allergie_longue_le_numero_reste_dans_les_160_premiers_signes(monkeypatch):
    """Reprise de l'audit : la ligne « ALLERGIE … » ouvre le SMS ; une allergie dite très longue ne repousse pas le numéro du client après le 160e signe."""
    vu = _echelle(monkeypatch, commande_d_essai(lignes=QUATRE_LIGNES))
    await _alerter(vu, "accord_retire", allergie="arachides, noix, noisettes, fruits à coque, gluten, lactose, œufs, crustacés, " * 3)
    modele, fiche, _cle = vu["sms"][0]
    texte = _texte(modele, fiche)
    assert "+33611111111" in texte[:160], texte
