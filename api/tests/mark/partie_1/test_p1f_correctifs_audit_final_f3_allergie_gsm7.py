"""[.mark] Audit final, défaut F3 (02/12) : l'allergie coupée dans le SMS de secours ne met jamais le SMS en UCS-2 (le « … » est hors GSM-7) : elle est coupée à la dernière virgule et finit
par « voir ticket ». Une allergie courte reste entière."""

from __future__ import annotations

from api.services.restauration.caisse import envoi_caisse as EC
from api.tests.mark.partie_1.test_p1f_correctifs_d1_24_sms_de_secours_numero_en_tete import QUATRE_LIGNES, _texte
from api.tests.mark.partie_1.test_p1f_lot10b_d_alerte import _alerter, commande_d_essai, _echelle

# Alphabet de base GSM 03.38 (sans extension) : un signe hors de cette liste fait passer le SMS en UCS-2 (70 signes par SMS au lieu de 160)
GSM7 = set("@£$¥èéùìòÇ\nØø\rÅåΔ_ΦΓΛΩΠΨΣΘΞÆæßÉ !\"#¤%&'()*+,-./0123456789:;<=>?¡ABCDEFGHIJKLMNOPQRSTUVWXYZÄÖÑÜ§¿abcdefghijklmnopqrstuvwxyzäöñüà")
LONGUE = "arachides, noix de cajou, noisettes, amandes, pistaches, gluten, lactose, oeufs, crustaces, poisson, soja, celeri, moutarde, sesame, lupin, mollusques"


async def test_une_allergie_de_120_signes_donne_un_sms_en_gsm7_et_un_renvoi_au_ticket(monkeypatch):
    assert len(LONGUE) >= 120
    vu = _echelle(monkeypatch, commande_d_essai(lignes=QUATRE_LIGNES))
    await _alerter(vu, "accord_retire", allergie=LONGUE)
    modele, fiche, _cle = vu["sms"][0]
    texte = _texte(modele, fiche)
    assert [c for c in texte if c not in GSM7] == [], texte
    assert "voir ticket" in fiche["allergie_dite"] and len(fiche["allergie_dite"]) <= 40, fiche["allergie_dite"]
    assert fiche["allergie_dite"].startswith("arachides, noix de cajou"), fiche["allergie_dite"]
    assert "+33611111111" in texte[:160], texte


async def test_une_allergie_courte_reste_entiere(monkeypatch):
    vu = _echelle(monkeypatch, commande_d_essai(lignes=QUATRE_LIGNES))
    await _alerter(vu, "accord_retire", allergie="arachides, noix")
    assert vu["sms"][0][1]["allergie_dite"] == "arachides, noix"


async def test_une_allergie_sans_virgule_est_coupee_a_un_mot_et_renvoie_au_ticket(monkeypatch):
    vu = _echelle(monkeypatch, commande_d_essai(lignes=QUATRE_LIGNES))
    await _alerter(vu, "accord_retire", allergie="allergie severe aux fruits a coque et aux legumineuses de toutes sortes")
    dite = vu["sms"][0][1]["allergie_dite"]
    assert dite.endswith("voir ticket") and len(dite) <= 40 and all(c in GSM7 for c in dite), dite
