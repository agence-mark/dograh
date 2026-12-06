"""[.mark] Correctifs D1 (02/12), point 26 de l'audit complet de Pierre : l'allergie ouvre le ticket de l'imprimante, en gras, avant la première ligne d'article.

Client « Une regina, je suis allergique aux arachides. » : avant, l'allergie était dans « Note : » après le total ; après, une ligne en gras « ALLERGIE : arachides » en tête.
"""

from __future__ import annotations

from api.services.restauration.caisse.prises import ticket as T

BASE = {"numero": "11111111-2222-3333-4444-555555555555", "numero_court": "L12", "mode": "emporter", "heure_annoncee": None, "total": 1250,
        "client": {"telephone": "+33611111111", "prenom": "Léa"}, "lignes": [{"nom": "Regina", "quantite": 1}, {"nom": "Tiramisu", "quantite": 2}]}


def test_l_allergie_est_en_gras_avant_le_premier_article():
    lignes = T.lignes_du_ticket({**BASE, "note": "Allergie : arachides ; sans oignon"})
    rang_allergie = next(i for i, (style, texte) in enumerate(lignes) if "ALLERGIE" in texte.upper() and "arachides" in texte)
    rang_article = next(i for i, (_, texte) in enumerate(lignes) if texte.startswith("1 x Regina"))
    assert lignes[rang_allergie][0] == "gras" and rang_allergie < rang_article, lignes
    assert "[bold: on]" in T.en_markup(lignes).decode() and "arachides" in T.en_markup(lignes).decode().split("1 x Regina")[0]
    assert "sans oignon" in T.en_texte(lignes).decode(), "le reste de la note reste au ticket"


def test_temoin_sans_allergie_le_ticket_est_inchange():
    lignes = T.lignes_du_ticket({**BASE, "note": "sans oignon"})
    assert not any("ALLERGIE" in texte.upper() for _, texte in lignes)
    assert ("texte", "Note : sans oignon") in lignes
    assert not any("ALLERGIE" in texte.upper() for _, texte in T.lignes_du_ticket({**BASE, "note": None}))
