"""Appel d'essai 665 (07/12) : la question du numéro qui s'affiche dit au modèle de quoi elle parle, sans jamais montrer le numéro."""
from api.services.commande.etat_pour_le_modele import _question


def test_la_question_du_numero_affiche_dit_son_objet():
    ligne = _question({"id": "Q-4", "type": "numero_affiche", "texte": "", "reponses": ["accepte", "refuse", "autre"]})
    assert "le numéro d'où elle appelle" in ligne
    assert "accepte (ce numéro-là)" in ligne
    assert "case telephone" in ligne


def test_le_numero_lui_meme_n_y_est_jamais():
    ligne = _question({"id": "Q-4", "type": "numero_affiche", "texte": "", "telephone_affiche": "+33600000417"})
    assert "0417" not in ligne and "417" not in ligne
