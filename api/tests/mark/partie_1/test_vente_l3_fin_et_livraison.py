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
| ``test_minimum_par_finaliser_porte_les_idees_et_consomme_la_fin`` (et deux voisins) | E22 (C20, pièges 13) |
| ``test_minimum_comble_le_montant_se_calcule_a_l_enregistrement`` | E26 |
| ``test_offre_a_portee_remplace_la_fin`` | E25 (C11) |
| ``test_taille_acceptee_remplace_la_ligne_et_dit_l_ecart`` | E24, Q-N17 (2) |
"""

from __future__ import annotations

import copy

import pytest

from api.db.bases_clients import restauration_en_plus as EN_PLUS
from api.services.commande import moteur
from api.services.commande.moteur.proposition import proposer_un_article_en_plus
from api.services.commande.moteur.socle import CLE_NOTES_DU_GREFFIER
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


# --------------------------------------------------------------------------------------------------------------------------- E22, E24, E25, E26 : le parcours entier


def _appelant(e) -> moteur.Appelant:
    """L'appelant de l'essai : l'identifiant de l'appel est celui que la porte donne (``run_id``), celui que l'enregistrement relit pour lier la vente."""
    return moteur.Appelant(telephone_affiche="+33612345678", appel_id=str(e.ctx.run_id))


async def _en_livraison_sous_le_minimum(essai_de):
    """Décor : Casa Italia, livraison à Chantilly, minimum 50 €, une margherita au panier, la vente éteinte le temps des articles (aucune question en route)."""
    e = await essai_de(carte=_carte(), minimum=5000)
    e.ctx.configurations = {"commande_vente_en_plus": False}
    await e.tour("en livraison au 9 avenue du Bouteiller à Chantilly", mode_de_retrait="livraison", commune="Chantilly", adresse="9 avenue du Bouteiller")
    await e.tour("une margherita normale", ajouter=[PIZZA])
    return e


async def test_minimum_par_finaliser_porte_les_idees_et_consomme_la_fin(essai_de):
    """E22 (C20, piège 13) : Client « Une margherita en livraison. C'est tout. » (minimum 50 €) / Agent « Il vous manque trente-neuf euros dix : un Coca et un
    flan ? ». ``finaliser`` rend toujours ``MINIMUM_NON_ATTEINT`` ; ses faits gagnent ``idees_pour_combler`` (deux au plus, la boisson d'abord, aucun prix, aucune phrase)
    et les faits d'avant restent ; la famille *proposer* est consommée, la proposition tracée, aucune question ouverte ; la seconde fois, rien de plus."""
    e = await _en_livraison_sous_le_minimum(essai_de)
    r = await moteur.finaliser(e.source, e.p, moteur.Reglages(), _appelant(e))
    assert r.statut == "MINIMUM_NON_ATTEINT" and r.faits["minimum"] == 5000, r
    idees = r.faits["idees_pour_combler"]
    assert len(idees) == 2 and all(set(i) == {"nom", "phrase", "du_moment"} for i in idees), idees  # des faits : jamais de prix, jamais de phrase du code
    noms_des_boissons = {p["nom"] for p in _carte()["produits"] if p["categorie_id"] == "boissons"}
    assert idees[0]["nom"] in noms_des_boissons and idees[1]["nom"] not in noms_des_boissons, idees  # la boisson d'abord, puis un dessert
    assert e.p["ventes"]["proposer"]["geste"] == "minimum" and not e.p.get("proposition_en_plus")
    [trace] = [v for v in await e.monde.c.fetch("SELECT geste, sous_total_avant FROM mark.resto_vente_proposee WHERE site_id = $1", e.monde.a)]
    assert (trace["geste"], trace["sous_total_avant"]) == ("minimum", 1090), dict(trace)
    suite = await moteur.finaliser(e.source, e.p, moteur.Reglages(), _appelant(e))
    assert suite.statut == "MINIMUM_NON_ATTEINT" and "idees_pour_combler" not in suite.faits, suite  # une question par famille et par appel


async def test_minimum_sans_la_table_de_trace_garde_les_idees(essai_de, monkeypatch):
    """E22 (piège 13) : la trace en panne (table absente) ne défait jamais la réponse : les idées sont rendues quand même."""
    e = await _en_livraison_sous_le_minimum(essai_de)

    async def panne(*_a, **_k):
        raise RuntimeError("relation absente")

    monkeypatch.setattr(e.source, "noter_une_vente_proposee", panne)
    r = await moteur.finaliser(e.source, e.p, moteur.Reglages(), _appelant(e))
    assert r.statut == "MINIMUM_NON_ATTEINT" and len(r.faits["idees_pour_combler"]) == 2, r


async def test_minimum_sans_idee_quand_la_vente_est_eteinte_ou_apres_allergie(essai_de):
    """E22 (C9, V-1) : vente éteinte, ou allergie connue : aucune idée, le minimum reste dit comme avant."""
    e = await _en_livraison_sous_le_minimum(essai_de)
    eteinte = await moteur.finaliser(e.source, e.p, moteur.Reglages(vente_en_plus=False), _appelant(e))
    assert eteinte.statut == "MINIMUM_NON_ATTEINT" and "idees_pour_combler" not in eteinte.faits and not e.p.get("ventes"), eteinte
    e.p[CLE_NOTES_DU_GREFFIER] = {"allergie": "arachides"}  # l'allergie que le greffier a notée
    allergique = await moteur.finaliser(e.source, e.p, moteur.Reglages(), _appelant(e))
    assert allergique.statut == "MINIMUM_NON_ATTEINT" and "idees_pour_combler" not in allergique.faits, allergique


async def test_minimum_comble_le_montant_se_calcule_a_l_enregistrement(essai_de):
    """E26 : Client « Une margherita en livraison (minimum 50 €). » / Agent « Il vous manque trente-neuf euros dix : un Coca et une mousse ? » / Client « Ajoute
    quatre margheritas de plus. » : à l'enregistrement, la question du minimum prend sa réponse au sous-total de la commande : « oui », 54,50 - 10,90 = 43,60 €
    ajoutés (lus au chiffrage, jamais recalculés à la main)."""
    e = await _en_livraison_sous_le_minimum(essai_de)
    assert (await moteur.finaliser(e.source, e.p, moteur.Reglages(), _appelant(e))).faits["idees_pour_combler"]
    await e.tour("quatre de plus", ajouter=[{**PIZZA, "quantite": 4}])
    e.ctx.configurations = {}
    await AC.jusqu_a_l_enregistrement(e)
    [vente] = [dict(v) for v in await e.monde.c.fetch("SELECT geste, reponse, montant_ajoute, commande_numero FROM mark.resto_vente_proposee WHERE site_id = $1", e.monde.a)]
    assert (vente["geste"], vente["reponse"], vente["montant_ajoute"]) == ("minimum", "oui", 5450 - 1090) and vente["commande_numero"] is not None, vente


async def test_offre_a_portee_remplace_la_fin(essai_de):
    """E25 (C11) : Client « Un double burger. » / Agent « Avec un burger acheté, un dessert offert : ça vous dit ? » ; l'offre est de la famille *proposer* : à
    « c'est tout », aucun dessert ne suit (une question par famille et par appel). Le décor de l'offre est celui de ``test_ordre_des_complements``."""
    from api.tests.mark.partie_1.test_vente_l2_completer import _carte as carte_burgers, _offre

    e = await essai_de(carte=carte_burgers())
    await _offre(e.monde.c, e.monde.a, "BURGER-DESSERT", ["burgers"], ["desserts"])
    await AC.a_emporter(e)
    await e.tour("un double burger ketchup", ajouter=[{"article": "double burger", "quantite": 1, "supplements": ["Ketchup"]}])
    assert e.p["proposition_en_plus"]["geste"] == "offre" and set(e.p["ventes"]) == {"proposer"}, e.retours[-1]
    chiffre = await moteur.chiffrer_le_panier(e.source, e.p, moteur.Reglages())
    trous = await e.source.trous_de_vente(e.p["mode"], chiffre.faits["lignes"], "fin", faits_du_chiffre=chiffre.faits)
    assert "fin" in [t["geste"] for t in trous]  # le dessert existe comme trou...
    assert await proposer_un_article_en_plus(e.source, e.p, moteur.Reglages(), chiffre, appel_id="l48-offre") is None  # ...mais la famille est prise : rien ne suit


async def test_taille_acceptee_remplace_la_ligne_et_dit_l_ecart(essai_de):
    """E24, Q-N17 (2) : Client « Trois margheritas normales. C'est tout. » / Agent « En Mega, c'est deux euros de plus par pizza ? » (l'écart de prix, jamais le prix
    entier, en fait ``ecart_de_prix_dit``) / Client « Oui. » : la ligne est REMPLACÉE (trois Mega), jamais un article de plus."""
    e = await _fin(essai_de, [{**PIZZA, "quantite": 3}], carte=_carte(taille=True))
    e.ctx.configurations = {}  # la vente rallumée pour la fin
    await e.tour("non c'est tout", c_est_tout=True)
    q = AC.question_posee(e)
    vente = e.retours[-1]["resultats"][0]["faits"]["vente"]
    assert q.get("type") == "proposition" and vente["geste"] == "taille" and vente["famille"] == "proposer", e.retours[-1]
    ecart = e.p["proposition_en_plus"]["idees"][0]["prix"]
    assert 0 < ecart < 1000 and vente["ecart_de_prix_dit"] == montant_en_lettres(ecart), (ecart, vente)  # l'écart, pas le prix de la Mega
    await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    assert [(l["nom"], l["quantite"]) for l in e.p["lignes"]] == [("Margherita Mega", 3)], e.p["lignes"]
    assert e.p["ventes"]["proposer"]["reponse"] == "oui" and e.p["ventes"]["proposer"]["montant"] == 3 * ecart, e.p["ventes"]


async def test_taille_acceptee_garde_les_supplements_et_la_quantite(essai_de):
    """E24, décision du coordinateur (05/12) : la taille acceptée remplace la ligne EN GARDANT ses suppléments et sa quantité. Client « Trois margheritas avec supplément
    jambon, c'est tout. » / Agent « En Mega, c'est deux euros de plus par pizza ? » / Client « Oui. » : trois Mega margherita avec jambon, jamais le jambon perdu."""
    e = await _fin(essai_de, [{**PIZZA, "quantite": 3, "supplements": ["Jambon"]}], carte=_carte(taille=True))
    avant = [l["choix"] for l in e.p["lignes"]]
    assert avant and any("jambon" in str(c).lower() for c in avant[0]), avant  # le décor : le jambon est bien sur la ligne
    e.ctx.configurations = {}
    await e.tour("non c'est tout", c_est_tout=True)
    q = AC.question_posee(e)
    assert e.p["proposition_en_plus"]["geste"] == "taille", e.retours[-1]
    await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    [ligne] = e.p["lignes"]
    assert (ligne["nom"], ligne["quantite"]) == ("Margherita Mega", 3), e.p["lignes"]
    assert any("jambon" in str(c).lower() for c in ligne["choix"]), ligne  # les suppléments gardés


async def test_minimum_non_comble_ne_lie_aucun_montant(essai_de):
    """E26, cas « non » : Client « Une margherita en livraison. » / Agent « Il vous manque trente-neuf euros dix : un Coca et un flan ? » / Client « Non, juste une
    margherita de plus. » : le panier reste sous le minimum, le minimum est redit sans nouvelle idée, et la trace ne porte ni montant ni commande (rien n'est lié)."""
    e = await _en_livraison_sous_le_minimum(essai_de)
    assert (await moteur.finaliser(e.source, e.p, moteur.Reglages(), _appelant(e))).faits["idees_pour_combler"]
    await e.tour("juste une de plus", ajouter=[PIZZA])
    suite = await moteur.finaliser(e.source, e.p, moteur.Reglages(), _appelant(e))
    assert suite.statut == "MINIMUM_NON_ATTEINT" and "idees_pour_combler" not in suite.faits, suite
    [vente] = [dict(v) for v in await e.monde.c.fetch("SELECT geste, reponse, montant_ajoute, commande_numero FROM mark.resto_vente_proposee WHERE site_id = $1", e.monde.a)]
    assert vente["geste"] == "minimum" and vente["montant_ajoute"] in (None, 0) and vente["commande_numero"] is None and vente["reponse"] != "oui", vente


def _sans_supplement_en_mega(carte: dict) -> dict:
    """Décor : la Mega de la margherita ne prend aucun supplément (le quota de son groupe de suppléments y est de zéro)."""
    for p in carte["produits"]:
        if p["nom"] == "Margherita":
            for d in p["declinaisons"]:
                if d["nom"] == "Mega":
                    d["quotas"] = {g: {"min": 0, "max": 0} for g in p["groupes"]}
    return carte


async def test_taille_pas_proposee_si_le_supplement_n_existe_pas_a_cette_taille(essai_de):
    """E24, décision du coordinateur (05/12) : Client « Trois margheritas avec jambon, c'est tout. » (la Mega n'a pas de supplément) / Agent : ne propose PAS la Mega
    (un « oui » qui ne change rien n'existe pas). Sans supplément, la Mega se propose toujours."""
    seule = await _fin(essai_de, [{**PIZZA, "quantite": 3, "supplements": ["Jambon"]}], carte=_sans_supplement_en_mega(_carte(taille=True)))
    assert _geste(await _trous_de_la_fin(seule), "taille") is None, await _trous_de_la_fin(seule)
    sans = await _fin(essai_de, [{**PIZZA, "quantite": 3}], carte=_sans_supplement_en_mega(_carte(taille=True)))
    assert _geste(await _trous_de_la_fin(sans), "taille") is not None  # sans supplément, la Mega se propose toujours


async def test_minimum_comble_par_une_idee_note_oui_dans_l_appel(essai_de):
    """INV-55 (L4-8) : Client « Une margherita en livraison. » / Agent « Il vous manque trente-neuf euros dix : un Coca et un flan ? » / Client « Oui, un Coca. » : l'article
    cité par les idées est pris, la réponse de la vente est « oui » dans l'appel et dans la trace, le montant celui du Coca (lu au chiffrage)."""
    e = await _en_livraison_sous_le_minimum(essai_de)
    idees = (await moteur.finaliser(e.source, e.p, moteur.Reglages(), _appelant(e))).faits["idees_pour_combler"]
    assert e.p["ventes"]["proposer"]["reponse"] is None
    await e.tour("oui, un coca", ajouter=[{"article": idees[0]["nom"], "quantite": 1}])
    await moteur.finaliser(e.source, e.p, moteur.Reglages(), _appelant(e))
    vente = e.p["ventes"]["proposer"]
    assert vente["reponse"] == "oui" and vente["montant"] > 0, vente
    [trace] = [dict(v) for v in await e.monde.c.fetch("SELECT reponse, montant_ajoute FROM mark.resto_vente_proposee WHERE site_id = $1", e.monde.a)]
    assert trace["reponse"] == "oui" and trace["montant_ajoute"] == vente["montant"], trace

