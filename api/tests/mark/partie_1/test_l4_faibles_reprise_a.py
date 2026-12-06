"""[.mark] Faibles du lot 4, reprise A après l'audit NON PRÊT (06/12) : tests neufs.

Décision du coordinateur (06/12) : à nom égal, quand UNE seule ligne est payée, « enlevez le Coca » (et toute modification sans précision) vise la ligne PAYÉE ; le client garde son
article offert ; la remise se recalcule. Client « Oui, le Coca offert. … Et un autre Coca. … En fait, enlevez un Coca. » / Agent : retire le Coca payé, jamais « Lequel des deux Coca ? ».
Q-N21 : un appel ouvert avant le déploiement n'a pas ``derniere_lecture_jeton`` : l'ancienne condition (relecture entière posée, pas entendue) s'applique.
"""

from __future__ import annotations

from api.services.commande import moteur as _moteur
from api.services.commande.moteur import articles
from api.tests.mark.partie_1.test_cloture_l3_dc1_inconnu import _livraison_prete
from api.tests.mark.partie_1.test_l4_faibles_reglement import _relire
from api.tests.mark.test_commande_kebab_sa52 import Appel, kebab  # noqa: F401


def _coca(n: int, offerte: bool) -> dict:
    return {"n": n, "nom": "Coca-Cola", "choix": [], **({"offerte_dite": True} if offerte else {})}


async def test_a_nom_egal_une_seule_ligne_payee_la_ligne_trouvee_est_la_payee():
    """Panier : « Coca-Cola » offert (ligne 1) et « Coca-Cola » payé (ligne 2) ; le client dit « le Coca » : la ligne payée (2), jamais AMBIGU."""
    p = {"lignes": [_coca(1, True), _coca(2, False)]}
    ligne, refus = await articles._trouver_la_ligne(p, "coca")
    assert refus is None and ligne["n"] == 2, refus and refus.faits


async def test_a_nom_egal_deux_lignes_payees_reste_ambigu():
    p = {"lignes": [_coca(1, False), _coca(2, False)]}
    _, refus = await articles._trouver_la_ligne(p, "coca")
    assert refus is not None and refus.statut == "AMBIGU", refus


async def test_a_nom_egal_le_numero_dit_designe_toujours_la_ligne_offerte():
    p = {"lignes": [_coca(1, True), _coca(2, False)]}
    ligne, refus = await articles._trouver_la_ligne(p, "1")
    assert refus is None and ligne["n"] == 1


async def test_retirer_un_coca_retire_le_paye_et_garde_l_offert(kebab):
    """Bout en bout : l'offert reste, le payé part, jamais « Lequel des deux ? »."""
    a = await (Appel(kebab)).a_emporter()
    await a.ajouter("tiramisu")
    a.p["lignes"][0]["offerte_dite"] = True
    await a.ajouter("tiramisu")
    assert len(a.p["lignes"]) == 2, a.p["lignes"]
    r = await _moteur.retirer(a.source, a.p, a.regles, ligne="tiramisu")
    assert r.statut == "OK", (r.statut, r.faits)
    assert [bool(l.get("offerte_dite")) for l in a.p["lignes"]] == [True], a.p["lignes"]


def test_les_supplements_d_un_article_au_poids_lisent_la_ligne_payee_pas_l_offerte():
    """``_avec_les_supplements`` : la clé de lecture est celle de ``_fusionner`` (``offerte_dite`` comprise) : le prix de la portion posé sur la ligne PAYÉE est celui de sa ligne chiffrée."""
    from types import SimpleNamespace

    def prete(offerte: bool) -> dict:
        return {"code": "viande", "choix": [], "retires": [], "note": None, "poids_g": 300, "offerte_dite": offerte, "quantite": 1}

    offerte, payee = prete(True), prete(False)
    essai = {"lignes": [offerte, payee]}
    chiffre = SimpleNamespace(faits={"lignes": [{"prix_unitaire": 0}, {"prix_unitaire": 900}]})
    au_poids = {"prix": 0}
    ligne = {**payee}
    articles._avec_les_supplements(essai, chiffre, ligne, au_poids)  # la ligne ajoutée est une copie : retrouvée par sa clé
    assert payee.get("prix_du_poids") == 900 and "prix_du_poids" not in offerte, (offerte, payee)


async def test_q_n21_sans_le_jeton_une_relecture_entiere_pas_entendue_se_repose_entiere(kebab):
    """Appel ouvert avant le déploiement : pas de ``derniere_lecture_jeton``. La relecture entière posée n'a pas été entendue : la suivante est entière, pas l'écart."""
    a, _ = await _livraison_prete(kebab, frais=300)
    await a.ajouter("tiramisu")
    await _relire(a)
    a.p.pop("derniere_lecture_jeton")
    r = await _relire(a)
    assert "lignes" in r.faits and "ce_qui_a_change" not in r.faits, r.faits
