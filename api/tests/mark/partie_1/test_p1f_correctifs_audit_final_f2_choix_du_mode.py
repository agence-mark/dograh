"""[.mark] Audit final, défaut F2 (02/12) : le choix du mode est pris dans ``mode_et_adresse``, à partir des faits que lui passe ``changement`` ; aucun autre module du moteur ne décide
de garder ni de reprendre le mode voulu (la clé « mode en attente » n'y est lue ni écrite ailleurs)."""

from __future__ import annotations

from pathlib import Path

MOTEUR = Path(__file__).resolve().parents[3] / "services" / "commande" / "moteur"


def test_inventaire_seul_mode_et_adresse_decide_du_mode_en_attente():
    ailleurs = [f.name for f in sorted(MOTEUR.glob("*.py")) if f.name != "mode_et_adresse.py" and "CLE_MODE_EN_ATTENTE" in f.read_text(encoding="utf-8")]
    assert ailleurs == [], ailleurs


def test_les_deux_gestes_du_mode_en_attente_sont_dans_mode_et_adresse():
    from api.services.commande.moteur import mode_et_adresse

    assert callable(mode_et_adresse.garder_le_mode_voulu) and callable(mode_et_adresse.reprendre_le_mode_en_attente)


def test_garder_puis_reprendre_le_mode_voulu_sert_une_seule_fois():
    from api.services.commande.moteur.mode_et_adresse import garder_le_mode_voulu, reprendre_le_mode_en_attente

    p: dict = {"mode": "livraison"}
    garder_le_mode_voulu(p, voulu="livraison", mode_d_avant="emporter", numero="N1")
    p["adresse"] = {"voie": "1 rue X"}
    p["mode"] = "emporter"
    reprendre_le_mode_en_attente(p, mode_d_avant="emporter", adresse_d_avant=None, numero="N1")
    assert p["mode"] == "livraison"
    p["mode"] = "emporter"
    reprendre_le_mode_en_attente(p, mode_d_avant="emporter", adresse_d_avant=None, numero="N1")
    assert p["mode"] == "emporter"  # servi une fois


def test_une_autre_commande_ou_aucune_adresse_nouvelle_ne_reprend_rien():
    from api.services.commande.moteur.mode_et_adresse import garder_le_mode_voulu, reprendre_le_mode_en_attente

    p: dict = {"mode": "emporter", "adresse": {"voie": "1 rue X"}}
    garder_le_mode_voulu(p, voulu="livraison", mode_d_avant="emporter", numero="N1")
    reprendre_le_mode_en_attente(p, mode_d_avant="emporter", adresse_d_avant={"voie": "1 rue X"}, numero="N1")  # adresse pas nouvelle
    assert p["mode"] == "emporter"
    garder_le_mode_voulu(p, voulu="livraison", mode_d_avant="emporter", numero="N1")
    reprendre_le_mode_en_attente(p, mode_d_avant="emporter", adresse_d_avant=None, numero="N2")  # une autre commande
    assert p["mode"] == "emporter"
