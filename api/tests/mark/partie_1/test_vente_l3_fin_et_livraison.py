"""[.mark] Vente additionnelle, lot 3 (lot 4 du moteur, L4-8) : la fin (minimum de commande, gratuité de la livraison, taille au-dessus, dessert).

Fiche ``labo-agent-vocal/plans/moteur-trois-modules/vente-additionnelle-fiche.md`` § 6 (lot 3) et § 5 (E21 à E26) ; tables F13 (fin, gratuité C1, minimum C20, groupe C17).
Écart accepté Q-N14 (``99-a-valider.md``) : la proposition de dessert à « c'est tout » est déjà codée en L4-7 ; ce lot garde le minimum, la gratuité et la taille.

| Test | Exigence |
|---|---|
| ``test_manque_pour_la_gratuite_brique`` | E21 (C1, piège 6 : calculé une fois, dans la brique) |
| ``test_chiffrage_pose_le_manque_seulement_s_il_manque`` | E21 (piège 8 : clé absente, jamais 0) |
| ``test_gratuite_proche_dite_seulement_dans_ses_trois_conditions`` | E21 (C1, C18 : le manque est un fait en lettres ; seuil = le réglage) |
| ``test_minimum_porte_les_idees_a_combler`` | E22 (C20) |
| ``test_fin_deux_idees_meilleure_vente_d_abord_ou_silence`` | E23 (C3, C4, C16) |
| ``test_taille_au_dessus_seulement_a_plusieurs`` | E24 (C17) |
"""

from __future__ import annotations

import copy

import pytest

from api.db.bases_clients import restauration_en_plus as EN_PLUS
from api.services.commande import moteur
from api.services.commande.briques.livraison_offerte import manque_pour_la_gratuite
from api.services.mots_dits import montant_en_lettres
from api.tests.mark.banc_a.commun import carte_de
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.test_commande_kebab_sa52 import kebab  # noqa: F401

PIZZA = {"article": "margherita", "quantite": 1, "variante": "Normale"}


def test_manque_pour_la_gratuite_brique():
    """E21 : seuil 25 €, frais 3 €, panier 23 € : il manque 2 €. Seuil atteint, frais nuls ou non saisis, pas de seuil : rien (``None``, jamais 0)."""
    zone = {"frais": 300, "gratuite_des": 2500}
    assert manque_pour_la_gratuite(zone, 2300) == 200
    assert manque_pour_la_gratuite(zone, 2500) is None and manque_pour_la_gratuite(zone, 3000) is None
    assert manque_pour_la_gratuite({"frais": 0, "gratuite_des": 2500}, 100) is None
    assert manque_pour_la_gratuite({"frais": None, "gratuite_des": 2500}, 100) is None
    assert manque_pour_la_gratuite({"frais": 300, "gratuite_des": None}, 100) is None


@pytest.mark.parametrize("frais, ecart, attendu", [(300, 200, 200), (300, 600, 600), (0, 200, None), (None, 200, None), (300, 0, None), (300, -100, None)])
async def test_chiffrage_pose_le_manque_seulement_s_il_manque(kebab, frais, ecart, attendu):  # noqa: F811
    """E21 (pièges 6 et 8) : le chiffrage lit le manque de la brique ; la clé ``manque_livraison_offerte`` n'existe que si quelque chose manque.
    Client « Un tiramisu en livraison. » (seuil de gratuité à ``ecart`` du sous-total) : le fait dit ce qu'il reste, ou n'existe pas."""
    a, _ = await _livraison(kebab, frais=frais, gratuite_des=None)
    assert (await a.ajouter("tiramisu")).statut == "OK"
    sous_total = (await moteur.chiffrer_le_panier(a.source, a.p, a.regles)).faits["sous_total"]
    await kebab.c.execute("UPDATE mark.resto_zone SET gratuite_des = $2 WHERE site_id = $1", kebab.a, sous_total + ecart)
    faits = (await moteur.chiffrer_le_panier(a.source, a.p, a.regles)).faits
    assert faits.get("manque_livraison_offerte") == attendu, faits
    assert ("manque_livraison_offerte" in faits) == (attendu is not None)  # jamais 0 posé


async def _livraison(kebab, *, frais, gratuite_des):  # noqa: F811
    from api.tests.mark.partie_1.test_cloture_l3_dc1_inconnu import _livraison_prete

    return await _livraison_prete(kebab, frais=frais, gratuite_des=gratuite_des)


# --------------------------------------------------------------------------------------------------------------------------- les trous de la fin


def _carte(taille: bool = False) -> dict:
    """Casa Italia et ses rôles ; les pizzas sont des plats ``principal`` ; ``taille`` : leurs déclinaisons sont des tailles (décor du test seulement)."""
    carte = copy.deepcopy(carte_de("casa-italia"))
    for c in carte["categories"]:
        if c["id"].startswith("pizzas-"):
            c["role"] = "principal"
    if taille:
        for p in carte["produits"]:
            for d in p["declinaisons"]:
                if p["categorie_id"].startswith("pizzas-") and len(p["declinaisons"]) > 1:
                    d["type"] = "taille"
    return carte


async def _fin(essai_de, articles: list[dict], *, seuil: int | None = None, carte: dict | None = None):
    e = await essai_de(carte=carte if carte is not None else _carte())
    if seuil is not None:
        await e.monde.c.execute("UPDATE mark.resto_reglage SET vente_seuil_gratuite_centimes = $2 WHERE site_id = $1", e.monde.a, seuil)
    e.ctx.configurations = {"commande_vente_en_plus": False}
    await AC.a_emporter(e)
    await e.tour("les articles", ajouter=articles)
    return e


async def _trous_de_la_fin(e, faits: dict | None = None) -> list[dict]:
    chiffre = await moteur.chiffrer_le_panier(e.source, e.p, moteur.Reglages())
    return await EN_PLUS.trous_de_vente(e.source.c, e.source.lieu.etablissement_id, e.p["mode"], chiffre.faits["lignes"], quand="fin",
                                        faits_du_chiffre={**chiffre.faits, **(faits or {})})


def _geste(trous: list[dict], geste: str) -> dict | None:
    return next((t for t in trous if t["geste"] == geste), None)


@pytest.mark.parametrize("manque, seuil, dit", [(200, None, True), (600, None, False), (600, 1000, True), (0, None, False)])
async def test_gratuite_proche_dite_seulement_dans_ses_trois_conditions(essai_de, manque, seuil, dit):
    """E21 (C1, C18) : il manque 2 € pour la livraison offerte (réglage du restaurant : 5 €) : l'idée est posée et le manque est un fait en lettres ; 6 € : non
    (dessert ordinaire) ; 6 € avec un réglage à 10 € : oui. Client « Une margherita en livraison. » / Agent « Plus que deux euros pour la livraison offerte : un tiramisu ? »."""
    e = await _fin(essai_de, [PIZZA], seuil=seuil)
    faits = {"manque_livraison_offerte": manque} if manque else {}
    trou = _geste(await _trous_de_la_fin(e, faits), "livraison_offerte")
    assert (trou is not None) == dit, trou
    if dit:
        assert trou["famille"] == "proposer" and 1 <= len(trou["idees"]) <= 2
        assert trou["faits"] == {"manque_pour_la_livraison_offerte_dit": montant_en_lettres(manque)}
    # frais nuls ou seuil absent : le chiffrage n'a posé aucun manque, donc aucun trou
    assert _geste(await _trous_de_la_fin(e), "livraison_offerte") is None


async def test_minimum_porte_les_idees_a_combler(essai_de):
    """E22 (C20) : sous le minimum de la zone, deux idées au plus, une boisson puis un dessert (rôles absents du panier) ; famille *proposer*, geste ``minimum`` ;
    boisson déjà au panier : seulement des desserts ; au-dessus du minimum : aucun trou. Client « Une margherita en livraison (minimum 25 €). » /
    Agent « Il vous manque quinze euros pour la livraison : un Coca et un tiramisu ? »"""
    e = await _fin(essai_de, [PIZZA])
    sous_minimum = {"minimum": 2500, "sous_total": 1090}
    trou = _geste(await _trous_de_la_fin(e, sous_minimum), "minimum")
    assert trou is not None and trou["famille"] == "proposer" and trou["quand"] == "fin", trou
    assert len(trou["idees"]) == 2 and trou["idees"][0]["code"].startswith("BOI"), trou  # la boisson d'abord, puis le dessert
    assert _geste(await _trous_de_la_fin(e, {"minimum": 1000, "sous_total": 1090}), "minimum") is None
    avec_boisson = await _fin(essai_de, [PIZZA, {"article": "coca-cola", "quantite": 1}])
    trou = _geste(await _trous_de_la_fin(avec_boisson, sous_minimum), "minimum")
    assert trou is not None and len(trou["idees"]) <= 2
    assert not {i["ref"] for i in trou["idees"]} & {l.get("produit_id") for l in avec_boisson.p["lignes"]}  # une idée absente du panier


async def test_fin_deux_idees_meilleure_vente_d_abord_ou_silence(essai_de):
    """E23 (C3, C4, C16) : deux idées de dessert à « c'est tout » ; avec le manque de gratuité, la gratuité passe avant le dessert (ORDRE_FIN) ; un dessert déjà
    au panier : silence. Client « Une margherita. C'est tout. » / Agent « Un dessert avec ça ? » ; avec un tiramisu : récapitulatif direct."""
    e = await _fin(essai_de, [PIZZA])
    trous = await _trous_de_la_fin(e)
    assert [t["geste"] for t in trous] == ["fin"] and len(trous[0]["idees"]) == 2
    avec_manque = await _trous_de_la_fin(e, {"manque_livraison_offerte": 200})
    assert [t["geste"] for t in avec_manque] == ["livraison_offerte", "fin"]
    d = await _fin(essai_de, [PIZZA, {"article": "flan savary nature", "quantite": 1}])
    assert await _trous_de_la_fin(d) == []
    # la gratuité proche, dessert déjà pris : l'idée devient une boisson (l'exception du dessert, C3)
    plus = _geste(await _trous_de_la_fin(d, {"manque_livraison_offerte": 200}), "livraison_offerte")
    assert plus is not None and plus["idees"] and all(i["code"].startswith("BOI") for i in plus["idees"]), plus


async def test_taille_au_dessus_seulement_a_plusieurs(essai_de):
    """E24 (C17) : trois plats principaux ou plus au panier et une ligne qui a une taille au-dessus (même type, vendable, plus chère, rang suivant) : une idée,
    avant le dessert. À deux : non. Déjà à la plus grande taille : non. Client « Trois margheritas normales. » / Agent « En Mega pour le même prix de groupe ? »"""
    e = await _fin(essai_de, [{**PIZZA, "quantite": 3}], carte=_carte(taille=True))
    trou = _geste(await _trous_de_la_fin(e), "taille")
    assert trou is not None and trou["famille"] == "proposer" and [i["nom"] for i in trou["idees"]] == ["Margherita Mega"] and trou["cibles"] == [1], trou
    assert [t["geste"] for t in await _trous_de_la_fin(e)] == ["taille", "fin"]
    deux = await _fin(essai_de, [{**PIZZA, "quantite": 2}], carte=_carte(taille=True))
    assert _geste(await _trous_de_la_fin(deux), "taille") is None
    grande = await _fin(essai_de, [{**PIZZA, "quantite": 3, "variante": "Mega"}], carte=_carte(taille=True))
    assert _geste(await _trous_de_la_fin(grande), "taille") is None
