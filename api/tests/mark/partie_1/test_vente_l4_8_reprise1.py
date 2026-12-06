"""[.mark] Vente additionnelle, fin (L4-8), reprise 1 après l'audit NON PRÊT du 05/12 : tests neufs.

| Test | Défaut |
|---|---|
| ``test_taille_acceptee_ne_touche_aucune_autre_ligne`` | grave : la nouvelle ligne se fond dans une ligne déjà à la grande taille ; le code prenait « la dernière ligne » |
| ``test_taille_acceptee_sans_boisson_garde_la_mega_nature`` | grave (même cas, sans la boisson : la Mega nature devenait jambon) |
| ``test_taille_dit_l_ecart_par_article_avec_la_quantite`` | moyen, Q-N19 : l'écart se dit par article, la quantité dans le fait, jamais un prix d'article |
| ``test_minimum_sans_boisson_a_la_carte_donne_deux_desserts`` | faible, Q-N17 (1) : sans boisson à la carte, deux desserts |
"""

from __future__ import annotations

from api.services.commande.etat_pour_le_modele import texte as etat_du_modele
from api.services.mots_dits import montant_en_lettres
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.test_vente_l3_fin_et_livraison import PIZZA, _carte, _fin, _geste, _trous_de_la_fin

JAMBON = {**PIZZA, "quantite": 3, "supplements": ["Jambon"]}
MEGA_NATURE = {"article": "margherita", "quantite": 1, "variante": "Mega"}
COCA = {"article": "coca-cola", "quantite": 1}


def _vue(e) -> list[tuple[str, int, tuple[str, ...]]]:
    return sorted((l["nom"], int(l["quantite"]), tuple(sorted(str(c.get("nom")).lower() for c in l.get("choix") or []))) for l in e.p["lignes"])


async def _accepter(essai_de, articles: list[dict]):
    e = await _fin(essai_de, articles, carte=_carte(taille=True))
    e.ctx.configurations = {}
    await e.tour("non c'est tout", c_est_tout=True)
    q = AC.question_posee(e)
    assert e.p["proposition_en_plus"]["geste"] == "taille", (e.retours[-1], _vue(e))
    await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    return e


async def test_taille_acceptee_ne_touche_aucune_autre_ligne(essai_de):
    """Client « Trois margheritas jambon, une Mega, un Coca. C'est tout. » / Agent « En Mega, six euros de plus par pizza ? » / Client « Oui. » : trois Mega
    jambon, la Mega nature reste nature, le Coca reste."""
    e = await _accepter(essai_de, [JAMBON, MEGA_NATURE, COCA])
    vue = _vue(e)
    assert ("Margherita Mega", 3, ("jambon",)) in vue and ("Margherita Mega", 1, ()) in vue and any(n.startswith("Coca") for n, _, _ in vue), vue
    assert len(vue) == 3, vue


async def test_taille_acceptee_sans_boisson_garde_la_mega_nature(essai_de):
    """Même cas sans le Coca : la Mega commandée nature reste nature."""
    e = await _accepter(essai_de, [JAMBON, MEGA_NATURE])
    assert _vue(e) == [("Margherita Mega", 1, ()), ("Margherita Mega", 3, ("jambon",))], _vue(e)


async def test_taille_dit_l_ecart_par_article_avec_la_quantite(essai_de):
    """Q-N19 : Client « Trois margheritas, c'est tout. » / Agent « En Mega, c'est six euros de plus par pizza ? » / Client « Elle coûte combien la Mega ? » : le modèle
    ne lit jamais l'écart comme le prix de la Mega (``proposition_a_poser`` porte l'écart par article et la quantité, pas ``prix``)."""
    e = await _fin(essai_de, [{**PIZZA, "quantite": 3}], carte=_carte(taille=True))
    e.ctx.configurations = {}
    await e.tour("non c'est tout", c_est_tout=True)
    q = AC.question_posee(e)
    ecart = e.p["proposition_en_plus"]["idees"][0]["prix"]
    vente = e.retours[-1]["resultats"][0]["faits"]["vente"]
    assert vente["quantite"] == 3 and vente["ecart_de_prix_dit"] == montant_en_lettres(ecart), vente
    assert "prix" not in q and q.get("ecart_par_article") == ecart and q.get("quantite") == 3, q
    etat = (etat_du_modele(e.fiche_de_l_appel) or "").split("Question en attente")[1].split("\n")[0]
    assert "son prix" not in etat and montant_en_lettres(ecart) in etat and "par article" in etat, etat


async def test_minimum_sans_boisson_a_la_carte_donne_deux_desserts(essai_de):
    """Q-N17 (1) : Client « Une margherita en livraison (minimum 25 €). » / Agent « Il manque quinze euros : un tiramisu ou une panna cotta ? » (la carte n'a pas de boisson)."""
    carte = _carte()
    sans = {c["id"] for c in carte["categories"] if c.get("role") == "boisson"}
    assert sans, "le décor : la carte a des boissons"
    for c in carte["categories"]:
        if c["id"] in sans:
            c["role"] = "autre"  # décor : les produits restent à la carte, mais aucun n'a le rôle boisson
    e = await _fin(essai_de, [PIZZA], carte=carte)
    trou = _geste(await _trous_de_la_fin(e, {"minimum": 2500, "sous_total": 1090}), "minimum")
    assert trou is not None and len(trou["idees"]) == 2, trou
    assert len({i["ref"] for i in trou["idees"]}) == 2, trou


async def test_taille_acceptee_ne_recopie_pas_l_offerte_de_la_mega_d_avant(essai_de):
    """Faible L4-8 (audit 2) : Client « Trois margheritas, une Mega (offerte). C'est tout. » / Agent « En Mega, six euros de plus par pizza ? » / Client « Oui. » : la
    part née de la taille n'est pas une pizza offerte, seule la Mega d'avant l'est encore (une ligne, une pièce)."""
    e = await _fin(essai_de, [{**PIZZA, "quantite": 3}, MEGA_NATURE], carte=_carte(taille=True))
    e.ctx.configurations = {}
    for l in e.p["lignes"]:
        if l["nom"] == "Margherita Mega":
            l["offerte_dite"] = True
    await e.tour("non c'est tout", c_est_tout=True)
    q = AC.question_posee(e)
    await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    assert sum(int(l["quantite"]) for l in e.p["lignes"] if l.get("offerte_dite")) == 1, [(l["nom"], l["quantite"], l.get("offerte_dite")) for l in e.p["lignes"]]


def test_la_consigne_de_l_ecart_s_accorde_pour_un_seul_article():
    """Faible L4-8 (audit 2) : la consigne au modèle dit « pour 1 article » et non « pour 1 articles » (accord ; aucune phrase au client, Q-N4 intacte). Lue sur la
    question telle que la porte la range (``ecart_par_article``, ``quantite``), la carte d'essai ne proposant la taille qu'à plusieurs pizzas."""
    from api.services.commande.etat_pour_le_modele import _question

    q = {"id": "Q-1", "type": "proposition", "article_propose": "Margherita Mega", "ecart_par_article": 600, "quantite": 1}
    assert "pour 1 article," in _question(q) and "1 articles" not in _question(q), _question(q)
    assert "pour 3 articles," in _question({**q, "quantite": 3})


async def test_taille_acceptee_garde_l_offerte_dite_de_la_ligne_d_avant(essai_de):
    """Faible L4-8 (relecture finale) : Client « Trois margheritas dont une offerte. C'est tout. » (vraie remise « deux pizzas, la troisième offerte ») / Agent « En Mega,
    deux euros de plus par pizza ? » / Client « Oui. » : la ligne née de la taille garde « offerte » (le cadeau reste dit au client) ; la remise se recalcule par le panier."""
    from api.tests.mark.test_restauration_remises_classeur import _poser

    e = await _fin(essai_de, [{**PIZZA, "quantite": 3}], carte=_carte(taille=True))
    await _poser(e.monde.c, e.monde.a, "DEUX-UNE-PIZZA", "x_achetes_y_offert", {"achetes": 2}, {"offerts": 1, "perimetre_offert": {"categories": ["pizzas-tomate"]}},
                 {"categories": ["pizzas-tomate"]})
    e.ctx.configurations = {}
    [ligne] = e.p["lignes"]
    ligne["offerte_dite"] = True  # dite offerte au client, comme l'offre acceptée la pose
    await e.tour("non c'est tout", c_est_tout=True)
    q = AC.question_posee(e)
    assert e.p["proposition_en_plus"]["geste"] == "taille", e.retours[-1]
    await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    assert [(l["nom"], l["quantite"], bool(l.get("offerte_dite"))) for l in e.p["lignes"]] == [("Margherita Mega", 3, True)], e.p["lignes"]
