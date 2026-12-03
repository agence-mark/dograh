"""[.mark] Réaudit R7 (F3) : l'allergie dite est translittérée en GSM-7 AVANT la coupe : le SMS reste codé en GSM-7 (160 signes, puis 153 par partie au-delà ; jamais 70 en UCS-2), décision R7."""
import pytest
from api.services.apres_appel import sms as SMS
from api.tests.mark.partie_1.test_p1f_correctifs_d1_24_sms_de_secours_numero_en_tete import QUATRE_LIGNES, _texte
from api.tests.mark.partie_1.test_p1f_lot10b_d_alerte import _alerter, commande_d_essai, _echelle
from api.services.restauration.envois_et_sms.secours import allergie_du_sms


@pytest.mark.parametrize("dite", ["œufs, crustacés, fruits à coque, céleri, moutarde, lupin, mollusques, sésame",
                                  "allergique aux œufs", "intolérant au gluten et aux crustacés"])
async def test_allergie_francaise_reelle_reste_en_gsm7(monkeypatch, dite):
    vu = _echelle(monkeypatch, commande_d_essai(lignes=QUATRE_LIGNES))
    await _alerter(vu, "accord_retire", allergie=dite)
    modele, fiche, _ = vu["sms"][0]
    texte = _texte(modele, fiche)
    n, enc = SMS.parties(texte)
    assert enc == "gsm7" and n == (1 if len(texte) <= 160 else -(-len(texte) // 153)), (enc, n, texte)  # en GSM-7 : 160 signes, 153 par partie au-delà (jamais 70 en UCS-2)


def test_coupe_proprietes():
    from api.services.apres_appel.sms import vers_gsm7

    import random
    random.seed(1)
    mots = ["arachides", "noix", "de", "cajou", "gluten", "œufs", "lactose", "x"*45, "a", ",", ", "]
    for _ in range(3000):
        t = " ".join(random.choice(mots) for _ in range(random.randint(1, 14)))
        r = allergie_du_sms(t)
        assert len(r) <= 40, (t, r)
        if len(vers_gsm7(t)) > 40:  # R7 : la longueur se juge après la translittération (« œ » devient « oe »)
            assert r.endswith(", voir ticket"), (t, r)
            assert r != ", voir ticket", (t, r)  # une coupe vide perd toute l'allergie
        else:
            assert r == vers_gsm7(t)  # R7 : la lettre hors GSM-7 est translittérée, le reste reste tel quel


def test_translitteration_gsm7_table_fermee_puis_repli():
    from api.services.apres_appel.sms import vers_gsm7

    assert vers_gsm7("œufs Œuf æ Æ ê â î ô û ë ï") == "oeufs OEuf ae AE e a i o u e i"
    assert vers_gsm7("noix, éè") == "noix, éè"  # déjà en GSM-7 : inchangé
    assert vers_gsm7("ŝ") == "s" and vers_gsm7("日") == "?"  # repli par NFKD, puis « ? »
    assert all(vers_gsm7(c) for c in "œŒêâîôûëï")
