"""[.mark] Vente additionnelle, lot 2 (lot 4 du moteur, L4-7) : compléter (offre, formule, boisson, accompagnement, supplément).

Fiche ``labo-agent-vocal/plans/moteur-trois-modules/vente-additionnelle-fiche.md`` § 5 (E11 à E19, E27 à E30) ; tables F13 (« compléter », supplément, choix
obligatoires, allergie, prix demandé), INV-55 (jamais de prix, jamais après une allergie). Par la vraie porte et la vraie source, sans modèle ; la carte d'essai
est celle de Casa Italia (horloge : jeudi midi), complétée dans le test seulement (rôle ``principal`` des burgers, une catégorie d'accompagnements), jamais
modifiée sur disque.

| Test | Exigence |
|---|---|
| ``test_ordre_des_complements`` | E11 (D9 : offre, formule, boisson, accompagnement, supplément) |
| ``test_formule_seulement_si_moins_chere`` | E12 (C12) |
| ``test_formule_acceptee_remplace_la_ligne`` | E13 (C12) |
| ``test_boisson_oui_seul_garde_la_question`` | E14 (C13) |
| ``test_supplement_une_ou_plusieurs_cibles`` | E15 (D5, C15) |
| ``test_rien_propose_sans_vrai_trou`` | E16 (D3) |
| ``test_jamais_propose_l_impossible`` | E17 |
| ``test_allergie_connue_aucune_proposition`` | E18 (C9, P15) |
| ``test_aucun_prix_dans_la_proposition_vue_par_le_modele`` | E19 (D6, C18) |
| ``test_prix_d_une_idee_egal_au_chiffrage`` | E27 (C27) |
| ``test_formule_jamais_sur_ligne_modifiee`` | E28 (C28) |
| ``test_offre_a_l_heure_voulue`` | E29 (C29) |
| ``test_idees_sans_le_refuse_du_conseil_et_meilleure_vente_d_abord`` | E30 (C26, C4) |
"""

from __future__ import annotations

import copy
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from api.services.actions_communes import conversation as CONV
from api.services.actions_communes import journal_du_dit as J
from api.services.actions_communes.enveloppe_legere import pour_le_modele
from api.services.commande import moteur
from api.services.commande.etat_pour_le_modele import texte as etat_du_modele
from api.tests.mark.banc_a.commun import carte_de
from api.tests.mark.partie_1 import aides_de_la_commande as AC

PARIS = ZoneInfo("Europe/Paris")
JEUDI_10H = datetime(2026, 11, 12, 10, 0, tzinfo=PARIS)
MIDI = datetime(2026, 11, 12, 12, 0, tzinfo=PARIS)
MARGHERITA_MEGA = {"article": "margherita", "quantite": 1, "variante": "Mega"}  # la Mega n'entre dans aucune formule (Menu Entreprise : la Normale)
ORANGINA = {"article": "orangina", "quantite": 1}
BOISSONS_DANS_L_ORDRE = ["Coca-Cola", "Coca-Cola Zéro", "Orangina", "Fanta Orange", "Fanta Citron", "Schweppes"]


def _q(e) -> dict:
    return CONV.question_de(e.p) or {}


def _produit(ref: str, nom: str, categorie: str, prix: int, code: str, **plus) -> dict:
    return {"id": ref, "nom": nom, "categorie_id": categorie, "description": None, "ingredients": [], "allergenes": [],
            "tva_par_mode": {"sur_place": 10000, "emporter": 10000, "livraison": 10000}, "etoile": False,
            "declinaisons": [{"id": f"{ref}-U", "nom": "Unique", "code_caisse": code, "prix": prix, "disponibilite": None}], "groupes": [], **plus}


def _carte(sans_menu_du_midi: bool = False) -> dict:
    """Casa Italia et ses rôles, plus (décor du test) : les burgers en plat ``principal``, une rubrique d'accompagnements (frites). ``sans_menu_du_midi`` : sans le
    Menu Entreprise (pizza et boisson), pour juger le supplément et le silence sans formule (C12 la propose aussi sur la boisson : R-G de L4-7)."""
    carte = copy.deepcopy(carte_de("casa-italia"))
    if sans_menu_du_midi:
        carte["formules"] = [f for f in carte["formules"] if f["nom"] != "Menu Entreprise"]
    for c in carte["categories"]:
        if c["id"] == "burgers":
            c["role"] = "principal"
    carte["categories"].append({"id": "accompagnements", "nom": "Accompagnements", "ordre": 30, "portee": "etablissement", "parent_id": None, "role": "accompagnement"})
    carte["produits"].append(_produit("P-ACC-FRITES", "Frites", "accompagnements", 300, "ACC-FRITES"))
    return carte


def _boisson(carte: dict, nom: str) -> dict:
    return next(p for p in carte["produits"] if p["nom"] == nom)


async def _sans_vente(essai_de, carte: dict | None = None):
    """La porte sans question de vente (réglage de l'agent éteint) : les articles entrent, les trous se lisent ensuite à la source."""
    e = await essai_de(carte=carte if carte is not None else _carte())
    e.ctx.configurations = {"commande_vente_en_plus": False}
    await AC.a_emporter(e)
    return e


async def _avec_vente(essai_de, carte: dict | None = None):
    e = await essai_de(carte=carte if carte is not None else _carte())
    await AC.a_emporter(e)
    return e


async def _trous(e, quand: str = "article", servi_le: datetime | None = None) -> list[dict]:
    chiffre = await moteur.chiffrer_le_panier(e.source, e.p, moteur.Reglages())
    return await e.source.trous_de_vente(e.p["mode"], chiffre.faits["lignes"], quand, servi_le=servi_le)


def _gestes(trous: list[dict]) -> list[str]:
    return [t["geste"] for t in trous]


def _idees(e) -> list[str]:
    return [i["nom"] for i in (e.p.get("proposition_en_plus") or {}).get("idees") or []]


async def _offre(c, site: int, ref: str, achetes: list[str], offerts: list[str], **plus) -> None:
    from api.tests.mark.test_restauration_remises_classeur import _poser

    await _poser(c, site, ref, "x_achetes_y_offert", {"achetes": 1}, {"offerts": 1, "perimetre_offert": {"categories": offerts}}, {"categories": achetes}, **plus)


# --------------------------------------------------------------------------------------------------------------------------- E11, E12, E13 : l'ordre, la formule


async def test_ordre_des_complements(essai_de):
    """E11 (D9, C11) : Client « Un double burger. » : l'offre à portée d'abord (famille *proposer*), puis la formule moins chère, la boisson, l'accompagnement
    (un plat principal sans frites), le supplément ; la question posée est la première (l'offre)."""
    e = await essai_de(carte=_carte())
    await _offre(e.monde.c, e.monde.a, "BURGER-DESSERT", ["burgers"], ["desserts"])
    await AC.a_emporter(e)
    await e.tour("un double burger ketchup", ajouter=[{"article": "double burger", "quantite": 1, "supplements": ["Ketchup"]}])
    assert _q(e).get("type") == "proposition" and e.p["proposition_en_plus"]["geste"] == "offre", e.retours[-1]
    assert e.p["proposition_en_plus"]["famille"] == "proposer" and set(e.p["ventes"]) == {"proposer"}
    assert _gestes(await _trous(e)) == ["offre", "formule", "boisson", "accompagnement", "supplement"]
    # la famille « compléter » reste libre : l'offre refusée, l'article suivant ouvre la formule (une question par famille)
    await e.tour("non merci", reponse={"question_id": _q(e)["id"], "sens": "refuse"})
    await e.tour("et un cheeseburger ketchup", ajouter=[{"article": "cheeseburger", "quantite": 1, "supplements": ["Ketchup"]}])
    assert e.p["proposition_en_plus"]["geste"] == "formule" and set(e.p["ventes"]) == {"proposer", "completer"}, e.retours[-1]


async def test_formule_seulement_si_moins_chere(essai_de):
    """E12 (C12) : le menu burger (9,90 €) contre le burger et la boisson la moins chère (eau, 1,50 €) : cheeseburger 6,50 € (8,00 €) : pas de formule ; double
    burger 8,90 € (10,40 €) : formule ; menu à 10,40 € (égal, pas strictement moins cher) : pas de formule."""
    e = await _sans_vente(essai_de)
    await e.tour("un cheeseburger ketchup", ajouter=[{"article": "cheeseburger", "quantite": 1, "supplements": ["Ketchup"]}])
    assert "formule" not in _gestes(await _trous(e))
    d = await _sans_vente(essai_de)
    await d.tour("un double burger ketchup", ajouter=[{"article": "double burger", "quantite": 1, "supplements": ["Ketchup"]}])
    [formule] = [t for t in await _trous(d) if t["geste"] == "formule"]
    assert [i["nom"] for i in formule["idees"]] == ["Menu burger"] and formule["cibles"] == [1], formule
    carte = _carte()
    next(f for f in carte["formules"] if f["nom"] == "Menu burger")["prix"] = 1040
    egal = await _sans_vente(essai_de, carte)
    await egal.tour("un double burger ketchup", ajouter=[{"article": "double burger", "quantite": 1, "supplements": ["Ketchup"]}])
    assert "formule" not in _gestes(await _trous(egal))


async def test_formule_acceptee_remplace_la_ligne(essai_de):
    """E13 (C12) : Client « Une margherita. » (normale, midi) / Agent « En menu avec une boisson ? » / Client « Oui. » : la ligne devient le Menu Entreprise avec la
    margherita déjà placée ; la boisson se pose par la question d'étape ; le total vaut le prix du menu (11,90 €). Si la formule n'est pas prise, rien n'est retiré."""
    e = await _avec_vente(essai_de)
    await AC.premier_article(e)
    q = _q(e)
    assert q.get("type") == "proposition" and q.get("article_propose") == "Menu Entreprise" and e.p["proposition_en_plus"]["geste"] == "formule", e.retours[-1]
    await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    assert [l["nom"] for l in e.p["lignes"]] == ["Menu Entreprise"], e.p["lignes"]
    assert _q(e).get("type") == "etape", (_q(e), e.retours[-1])
    await e.tour("un orangina", reponse={"question_id": _q(e)["id"], "valeurs": ["Orangina"]})  # une étape se répond dans valeurs (B4, M9)
    chiffre = await moteur.chiffrer_le_panier(e.source, e.p, moteur.Reglages())
    assert chiffre.faits["sous_total"] == 1190 and len(chiffre.faits["lignes"]) == 1, chiffre.faits
    assert e.p["ventes"]["completer"]["reponse"] == "oui" and e.p["ventes"]["completer"]["montant"] == 100, e.p["ventes"]  # 11,90 € - 10,90 € (C22)

    rate = await _avec_vente(essai_de)  # la formule ne se prend pas (son identifiant n'est plus à la carte) : la margherita reste
    await AC.premier_article(rate)
    rate.p["proposition_en_plus"]["idees"][0].update({"ref": "F-INCONNUE", "nom": "Formule inconnue"})
    await rate.tour("oui", reponse={"question_id": _q(rate)["id"], "sens": "accepte"})
    assert [l["nom"] for l in rate.p["lignes"]] == ["Margherita Normale"], rate.p["lignes"]


# --------------------------------------------------------------------------------------------------------------------------- E14 à E16 : boisson, supplément, silence


async def test_boisson_oui_seul_garde_la_question(essai_de):
    """E14 (C13) : Client « Une margherita mega. » / Agent « Une boisson avec ça ? » (trois idées) / Client « Oui. » : rien n'est ajouté, la question reste avec ses
    idées ; Client « Oui, un Orangina. » : ajouté, noté « oui » avec son prix."""
    e = await _avec_vente(essai_de)
    await e.tour("une margherita mega", ajouter=[MARGHERITA_MEGA])
    q = _q(e)
    assert q.get("type") == "proposition" and q.get("article_propose") is None and q.get("idees") == BOISSONS_DANS_L_ORDRE[:3], (q, e.retours[-1])
    r = await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    assert len(e.p["lignes"]) == 1 and _q(e).get("id") == q["id"] and _q(e).get("type") == "proposition", (e.p["lignes"], _q(e), r)
    assert e.p["ventes"]["completer"]["reponse"] is None
    await e.tour("oui, un orangina", reponse={"question_id": q["id"], "sens": "accepte", "valeurs": ["Orangina"]})
    assert sorted(l["nom"] for l in e.p["lignes"]) == ["Margherita Mega", "Orangina"] and _q(e).get("type") != "proposition", e.p["lignes"]
    assert (e.p["ventes"]["completer"]["reponse"], e.p["ventes"]["completer"]["montant"]) == ("oui", 200), e.p["ventes"]


async def test_supplement_une_ou_plusieurs_cibles(essai_de):
    """E15 (D5, C15) : la pizza et sa boisson : « Un supplément dessus ? » (trois idées) ; « Champignons. » : sur la pizza. Deux pizzas : « sur l'une des pizzas ? » ;
    « Mozzarella. » sans pizza nommée : la question reste avec les lignes possibles ; « Mozzarella sur la regina. » : sur la regina. Un supplément déjà choisi dans
    le groupe : rien de proposé."""
    e = await _avec_vente(essai_de, _carte(sans_menu_du_midi=True))
    await e.tour("une margherita mega et un orangina", ajouter=[MARGHERITA_MEGA, ORANGINA])
    q = _q(e)
    assert e.p["proposition_en_plus"]["geste"] == "supplement" and q.get("idees") == ["Mozzarella", "Jambon", "Champignons"], (q, e.retours[-1])
    assert e.p["proposition_en_plus"]["sur_l_une_des"] is False and _cles(e.retours[-1], "sur_l_une_des") == [False], e.retours[-1]
    await e.tour("oui, des champignons", reponse={"question_id": q["id"], "sens": "accepte", "valeurs": ["Champignons"]})
    pizza = next(l for l in e.p["lignes"] if l["nom"].startswith("Margherita"))
    assert [c.get("nom") for c in pizza["choix"] if isinstance(c, dict)] == ["Champignons"], pizza
    assert e.p["ventes"]["completer"]["reponse"] == "oui" and e.p["ventes"]["completer"]["montant"] == 100, e.p["ventes"]

    deux = await _avec_vente(essai_de, _carte(sans_menu_du_midi=True))
    await deux.tour("une margherita mega, une regina mega et un orangina", ajouter=[MARGHERITA_MEGA, {"article": "regina", "quantite": 1, "variante": "Mega"}, ORANGINA])
    q = _q(deux)
    assert deux.p["proposition_en_plus"]["sur_l_une_des"] is True and len(deux.p["proposition_en_plus"]["cibles"]) == 2, deux.p["proposition_en_plus"]
    r = await deux.tour("oui, mozzarella", reponse={"question_id": q["id"], "sens": "accepte", "valeurs": ["Mozzarella"]})
    assert _q(deux).get("id") == q["id"] and all(not l.get("choix") for l in deux.p["lignes"]), (_q(deux), deux.p["lignes"])
    assert [sorted(x) for x in _cles(r, "lignes_possibles")] == [["Margherita Mega", "Regina Mega"]], r
    await deux.tour("sur la regina", reponse={"question_id": q["id"], "sens": "accepte", "valeurs": ["Mozzarella", "Regina"]})
    regina = next(l for l in deux.p["lignes"] if l["nom"].startswith("Regina"))
    assert [c.get("nom") for c in regina["choix"] if isinstance(c, dict)] == ["Mozzarella"], deux.p["lignes"]

    deja = await _avec_vente(essai_de, _carte(sans_menu_du_midi=True))
    await deja.tour("une margherita mega jambon et un orangina", ajouter=[{**MARGHERITA_MEGA, "supplements": ["Jambon"]}, ORANGINA])
    assert _q(deja).get("type") != "proposition" and not deja.p.get("ventes"), deja.retours[-1]


async def test_rien_propose_sans_vrai_trou(essai_de):
    """E16 (D3) : Client « Une margherita mega avec du jambon et un Orangina. » : pas de formule (la Mega), la boisson est là, le supplément est pris : aucune
    question, aucune famille consommée, aucune trace."""
    e = await _avec_vente(essai_de, _carte(sans_menu_du_midi=True))
    await e.tour("une margherita mega jambon et un orangina", ajouter=[{**MARGHERITA_MEGA, "supplements": ["Jambon"]}, ORANGINA])
    assert _q(e).get("type") != "proposition" and not e.p.get("ventes") and "proposition_en_plus" not in e.p, e.retours[-1]
    assert await _trous(e) == []


async def test_jamais_propose_l_impossible(essai_de):
    """E17 : jamais un alcool (même rangé avec les boissons), une rupture, un produit ou une déclinaison hors de sa plage à ce moment, une rubrique
    ``jamais_propose`` ou sans rôle."""
    from api.db.bases_clients.restauration_carte import poser_rupture

    carte = _carte()
    soir = {"jours": [1, 2, 3, 4, 5, 6, 7], "heures": [["19:00", "22:00"]]}
    _boisson(carte, "Coca-Cola")["disponibilite"] = soir  # le produit hors de sa plage
    _boisson(carte, "Coca-Cola Zéro")["declinaisons"][0]["disponibilite"] = soir  # sa seule déclinaison hors de sa plage
    rang = carte["produits"].index(_boisson(carte, "Coca-Cola"))
    carte["produits"].insert(rang, _produit("P-PANACHE", "Panaché", "boissons", 150, "BOI-PANACHE", alcool=True))
    carte["categories"].append({"id": "sans-role", "nom": "Limonades", "ordre": 40, "portee": "etablissement", "parent_id": None})
    carte["produits"].insert(0, _produit("P-LIMONADE", "Limonade", "sans-role", 100, "BOI-LIMONADE"))
    e = await essai_de(carte=carte)
    assert (await poser_rupture(e.monde.c, e.monde.a, "BOI-ORANGINA-33-CL", False, None, "portail")).statut == "OK"
    await AC.a_emporter(e)
    await e.tour("une margherita mega", ajouter=[MARGHERITA_MEGA])
    assert _idees(e) == ["Fanta Orange", "Fanta Citron", "Schweppes"], (_idees(e), e.retours[-1])


async def test_allergie_connue_aucune_proposition(essai_de):
    """E18 (C9, P15) : Client « Une margherita mega, et attention, allergie aux noix. » : aucune proposition dans l'appel ; la source n'en rend aucune non plus."""
    from api.db.bases_clients import restauration_en_plus as EP

    e = await _avec_vente(essai_de)
    e.fiche_de_l_appel["allergie"] = "noix"  # le greffier l'a notée dans la fiche de l'appel, pendant ce tour
    await e.tour("une margherita mega, et attention, allergie aux noix", ajouter=[MARGHERITA_MEGA])
    assert _q(e).get("type") != "proposition" and not e.p.get("ventes"), e.retours[-1]
    await e.tour("et un orangina", ajouter=[ORANGINA])
    assert _q(e).get("type") != "proposition" and not e.p.get("ventes"), e.retours[-1]
    lignes = (await moteur.chiffrer_le_panier(e.source, e.p, moteur.Reglages())).faits["lignes"]
    assert await EP.trous_de_vente(e.monde.c, e.monde.a, "emporter", lignes, quand="article", allergie_connue=True) == []


def _cles(valeur, cle: str) -> list:
    if isinstance(valeur, dict):
        return [v for k, v in valeur.items() if k == cle] + [x for v in valeur.values() for x in _cles(v, cle)]
    if isinstance(valeur, list):
        return [x for v in valeur for x in _cles(v, cle)]
    return []


async def test_aucun_prix_dans_la_proposition_vue_par_le_modele(essai_de):
    """E19 (D6, C18) : plusieurs idées (« Une boisson avec ça ? ») : aucun prix dans ce que le modèle lit (ni la vente, ni la question, ni l'état) ; une idée
    unique (le menu) : son prix reste un fait de la question (``proposition_a_poser``), dit seulement si la personne le demande."""
    e = await _avec_vente(essai_de)
    retour = await e.tour("une margherita mega", ajouter=[MARGHERITA_MEGA])
    vu = pour_le_modele(retour)
    assert _cles(vu, "vente") and not _cles(_cles(vu, "vente"), "prix") and "proposition_a_poser" not in vu["faits"], vu
    assert not _cles(_cles(vu, "question"), "prix") and "prix" not in _q(e), _q(e)
    etat = etat_du_modele(e.fiche_de_l_appel) or ""
    assert "Coca-Cola ; Coca-Cola Zéro ; Orangina" in etat and "prix" not in etat.split("Question en attente")[1].split("\n")[0], etat

    unique = await _avec_vente(essai_de)
    retour = await AC.premier_article(unique)
    assert retour["faits"]["proposition_a_poser"] == {"article": "Menu Entreprise", "prix": 1190}, retour["faits"]
    assert not _cles(_cles(pour_le_modele(retour), "vente"), "prix")


# --------------------------------------------------------------------------------------------------------------------------- E27 à E30


async def test_prix_d_une_idee_egal_au_chiffrage(essai_de):
    """E27 (C27) : le Coca consigné (2 € + 0,20 €) : l'idée vaut 2,20 €, le prix que le chiffrage trouve à la ligne née ; un produit dont le choix obligatoire n'a
    que des options payantes n'est jamais une idée."""
    carte = _carte()
    _boisson(carte, "Coca-Cola")["frais"] = [{"nom": "Consigne", "prix": 20}]
    carte["groupes"].append({"id": "G-SMOOTHIE", "nom": "Fruit", "min": 1, "max": 1, "max_par_option": 1, "defaut": [], "parent_option_id": None, "role": "choix",
                             "options": [{"id": "G-SM-F", "groupe_id": "G-SMOOTHIE", "nom": "Fraise", "code_caisse": "SM-F", "prix": 50, "par_defaut": False, "retirable": False},
                                         {"id": "G-SM-M", "groupe_id": "G-SMOOTHIE", "nom": "Mangue", "code_caisse": "SM-M", "prix": 80, "par_defaut": False, "retirable": False}]})
    carte["produits"].insert(0, _produit("P-SMOOTHIE", "Smoothie", "boissons", 300, "BOI-SMOOTHIE", groupes=["G-SMOOTHIE"]))
    e = await _avec_vente(essai_de, carte)
    await e.tour("une margherita mega", ajouter=[MARGHERITA_MEGA])
    idees = e.p["proposition_en_plus"]["idees"]
    assert [i["nom"] for i in idees] == BOISSONS_DANS_L_ORDRE[:3] and idees[0]["prix"] == 220, idees
    await e.tour("oui, un coca-cola", reponse={"question_id": _q(e)["id"], "sens": "accepte", "valeurs": ["Coca-Cola"]})
    lignes = (await moteur.chiffrer_le_panier(e.source, e.p, moteur.Reglages())).faits["lignes"]
    assert [l["prix_unitaire"] for l in lignes if l["nom"].startswith("Coca-Cola")] == [220] and e.p["ventes"]["completer"]["montant"] == 220, (lignes, e.p["ventes"])


async def test_formule_jamais_sur_ligne_modifiee(essai_de):
    """E28 (C28) : Client « Une margherita sans olives. » ou « avec du jambon » (payant) : la formule le perdrait ou l'ignorerait : jamais proposée."""
    for article in ({"article": "margherita", "quantite": 1, "variante": "Normale", "sans": ["olives"]},
                    {"article": "margherita", "quantite": 1, "variante": "Normale", "supplements": ["Jambon"]}):
        e = await _sans_vente(essai_de)
        await e.tour("une margherita", ajouter=[article])
        assert len(e.p["lignes"]) == 1 and "formule" not in _gestes(await _trous(e)), (article, e.p["lignes"])
    temoin = await _sans_vente(essai_de)  # la même margherita sans changement : la formule est proposée
    await temoin.tour("une margherita normale", ajouter=[{"article": "margherita", "quantite": 1, "variante": "Normale"}])
    assert "formule" in _gestes(await _trous(temoin))


@pytest.mark.parametrize("faire_monde", [JEUDI_10H], indirect=True)
async def test_offre_a_l_heure_voulue(essai_de):
    """E29 (C29) : appel à 10 h pour une commande de midi, offre « une pizza achetée, une boisson offerte » du midi (11 h 30 à 14 h) : jugée à l'heure voulue,
    elle est à portée ; pour tout de suite (10 h), non."""
    e = await essai_de(carte=_carte())
    await _offre(e.monde.c, e.monde.a, "MIDI", ["pizzas-tomate"], ["boissons"], moment={"jours": [1, 2, 3, 4, 5, 6, 7], "heures": [["11:30", "14:00"]]})
    lignes = [{"code_caisse": "PIZ-MARGHERITA-MEGA", "nom": "Margherita Mega", "prix_unitaire": 1690, "quantite": 1, "choix": [], "retires": [],
               "produit_id": "P-PIZZAS-TOMATE-MARGHE", "categorie_id": "pizzas-tomate", "formule_id": None}]
    a_midi = await e.source.trous_de_vente("emporter", lignes, "article", servi_le=MIDI)
    tout_de_suite = await e.source.trous_de_vente("emporter", lignes, "article")
    assert "offre" in _gestes(a_midi) and "offre" not in _gestes(tout_de_suite), (a_midi, tout_de_suite)


async def test_idees_sans_le_refuse_du_conseil_et_meilleure_vente_d_abord(essai_de):
    """E30 (C26, C4) : le Coca conseillé puis refusé (sa clé au journal) n'est jamais une idée ; la meilleure vente calculée de la rubrique passe devant le cœur
    du restaurateur, qui passe devant l'ordre de la carte."""
    conseil = await _avec_vente(essai_de)
    J.noter(conseil.p, J.cle_du_conseil("P-BOISSONS-COCA-COLA"))
    await conseil.tour("une margherita mega", ajouter=[MARGHERITA_MEGA])
    assert _idees(conseil) == ["Coca-Cola Zéro", "Orangina", "Fanta Orange"], _idees(conseil)

    from api.tests.mark.moteur_trois.test_co1_meilleures_ventes import poser

    e = await essai_de(carte=_carte())
    await poser(e.monde.c, e.monde.a, timedelta(weeks=6), [("PIZ-MARGHERITA-NORMALE", 1)])  # l'historique dépasse les 4 semaines du réglage
    await poser(e.monde.c, e.monde.a, timedelta(weeks=1), [("BOI-FANTA-CITRON-33-CL", 5), ("BOI-SCHWEPPES-33-CL", 2)])
    await e.monde.c.execute("UPDATE mark.resto_surcouche SET etoile = true WHERE site_id = $1 AND objet = 'produit' AND ref = 'P-BOISSONS-ORANGINA'", e.monde.a)  # le cœur
    assert await e.monde.c.fetchval("SELECT count(*) FROM mark.resto_surcouche WHERE site_id = $1 AND ref = 'P-BOISSONS-ORANGINA' AND etoile", e.monde.a) == 1
    await AC.a_emporter(e)
    await e.tour("une margherita mega", ajouter=[MARGHERITA_MEGA])
    assert _idees(e) == ["Fanta Citron", "Orangina", "Coca-Cola"], _idees(e)


def test_trous_de_vente_seule_source_des_trous():
    """Piège 2 du lot 2 (geste 13 du lot 1 étendu) : ``trous_de_vente`` est la seule source des trous ; ``proposer_en_plus`` et ``proposition_en_plus(`` (l'ancienne
    fonction d'un article) n'existent plus nulle part dans ``services`` ni ``db`` ; le moteur commun ne lit les trous que par la source."""
    import re
    from pathlib import Path

    api = Path(__file__).resolve().parents[3]
    morts, lecteurs = [], set()
    for dossier in ("services", "db"):
        for f in (api / dossier).rglob("*.py"):
            texte = f.read_text(encoding="utf-8")
            nom = f.relative_to(api).as_posix()
            if re.search(r"proposer_en_plus|def proposition_en_plus|\.proposition_en_plus\(", texte):
                morts.append(nom)
            if re.search(r"trous_de_vente\(", texte):
                lecteurs.add(nom)
    assert not morts, morts
    assert lecteurs == {"db/bases_clients/restauration_en_plus.py", "services/restauration/source_commande.py", "services/commande/source.py",
                        "services/commande/moteur/proposition.py"}, sorted(lecteurs)
