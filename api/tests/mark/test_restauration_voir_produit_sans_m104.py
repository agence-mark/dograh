"""[.mark] M104 (appel 2591) : « vous avez des pizzas sans gluten ? », « un plat sans lactose ? », « quelque chose de végétarien ? ».

``voir_produit`` cherchait un article nommé « pizzas sans gluten » : introuvable, « je ne peux pas vous le confirmer ». Le moteur cherche
désormais dans la carte ce qui est SANS une chose, d'après la donnée seulement.

| Test | Ce qu'il prouve |
|---|---|
| sans dans une catégorie | seuls les articles dont la donnée prouve l'absence sont nommés ; les autres, « je ne peux pas le garantir » |
| tous en contiennent | les faits disent que tous en contiennent (``sans`` vide, ``contiennent``) : jamais un « sans » |
| donnée absente | jamais un faux « sans » : les faits disent ``inconnus`` et la consigne « ne peut pas le garantir » est donnée au modèle |
| choix obligatoire inconnu | un article dont un choix obligatoire est sans donnée n'est jamais « sans » |
| toute la carte | ``produit`` vide et ``a_eviter`` : la carte entière, seuls les « sûrs » nommés |
| régime | « végétarien » ne se déduit d'aucune donnée : réponse honnête, aucun article nommé |
| un article précis | « la Regina sans gluten » reste la question sur UN article (comme avant) |

Lot 7b-A, ligne 82 (fiche 7b) : le code ne propose plus la phrase « je ne peux pas vous garantir » ; la suggestion est vide, les faits (``sans``, ``contiennent``,
``inconnus``, ``renseigne``) et la consigne ``a_faire`` donnent au modèle de quoi la dire. L'assertion « jamais dit sans » reste.

Réécrit au lot 9b (décisions-du-coordinateur.md, 29/11, lot 9 : cases de la lecture ; fiche du lot 9, l.121-129) : la question passe par les cases, plus par un texte
découpé. « pizzas sans gluten » = ``a_eviter="gluten"`` et ``rubrique`` (une catégorie de la carte, son nom exact) ; un régime = la case ``regime`` ; « la Regina sans
gluten » = ``article="Regina"``, ``a_eviter="gluten"``. Les attentes sur les faits (sûrs nommés, inconnus, jamais « sans ») sont les mêmes.
"""

from __future__ import annotations

from api.services.actions_communes import phrases_d_information as INFO
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401
from api.tests.mark.test_restauration_classeur_commande import commerce  # noqa: F401
from api.services.restauration.carte_et_allergenes import voir_un_article as VOIR

PIZZAS = ("pizzas-tomate", "pizzas-creme", "pizzas-eccellenza")
TOMATE = "Pizzas base tomate"  # la rubrique de la Margherita et de la Regina


async def _vu(commerce, allergenes_des_pizzas: str | None = None):
    from api.tests.mark.test_restauration_commande_finaliser import Appel

    if allergenes_des_pizzas is not None:
        await commerce.c.execute("UPDATE mark.resto_produit SET allergenes = $1::text[] WHERE categorie_ref = ANY($2)", allergenes_des_pizzas.split(","), list(PIZZAS))
    appel = Appel(commerce)
    return lambda produit, signale=None, **cases: VOIR.voir_produit(appel.source, appel.p, appel.regles, produit, signale, **cases)


async def test_pizzas_sans_gluten_nomme_seulement_celles_que_la_donnee_prouve(commerce):
    vu = await _vu(commerce, "gluten,lait")
    await commerce.c.execute("UPDATE mark.resto_produit SET allergenes = '{lait}' WHERE nom = 'Margherita'")
    await commerce.c.execute("UPDATE mark.resto_produit SET allergenes = NULL WHERE nom = 'Regina'")
    r = await vu(None, "gluten", rubrique=TOMATE)
    assert r.statut == "OK", r
    assert r.faits["recherche"] == "sans" and r.faits["code"] == "gluten" and r.faits["categories"] == [TOMATE]
    assert r.faits["sans"] == ["Margherita"] and r.faits["inconnus"] == 1
    assert r.suggestion == ""  # C7a : les articles sans gluten et ``inconnus`` sont des faits


async def test_toutes_en_contiennent_le_dit_sans_jamais_dire_sans(commerce):
    vu = await _vu(commerce, "gluten,lait")
    r = await vu(None, "gluten", rubrique=TOMATE)
    assert r.faits["sans"] == [] and r.faits["inconnus"] == 0 and r.faits["contiennent"] > 1
    assert r.suggestion == "" and "ne contient pas" not in r.suggestion  # ligne 82 : aucune phrase du code ; les faits disent que tous en contiennent


async def test_une_donnee_absente_n_est_jamais_sans(commerce):
    vu = await _vu(commerce)  # les pizzas de la carte d'essai n'ont aucune donnée d'allergènes
    r = await vu(None, "gluten", rubrique=TOMATE)
    assert r.faits["sans"] == [] and r.faits["inconnus"] > 0
    assert r.suggestion == "" and r.faits["a_faire"] == INFO.CONSIGNE_NON_GARANTI, r  # ligne 82 : le fait et la consigne, pas la phrase
    assert "INTROUVABLE" != r.statut and "ne contient pas" not in r.suggestion


async def test_un_choix_obligatoire_sans_donnee_n_est_jamais_sans(commerce):
    vu = await _vu(commerce)
    await commerce.c.execute("UPDATE mark.resto_produit SET allergenes = '{oeufs,lait}' WHERE ref = 'P-DESSERTS-TIRAMISU'")
    r = await vu(None, "gluten", rubrique="Desserts")
    assert "Tiramisu" not in r.faits["sans"] and r.faits["inconnus"] >= 1, r


async def test_toute_la_carte_quand_rien_n_est_nomme(commerce):
    vu = await _vu(commerce, "gluten,lait")
    r = await vu(None, "lactose")
    assert r.statut == "OK" and r.faits["code"] == "lait" and r.faits["categories"] == []
    assert r.faits["sans"], r  # les boissons de la carte d'essai portent leur donnée
    assert not any(n in r.faits["sans"] for n in ("Margherita", "Regina"))
    assert r.suggestion == ""
    # « un plat sans lactose » : « plat » n'est aucune rubrique de cette carte, le modèle choisit « autre » : la carte entière, et le fait le dit
    autre = await vu(None, "lactose", rubrique="autre")
    assert autre.faits["sans"] == r.faits["sans"] and autre.faits["rubrique_inconnue"] is True


async def test_un_regime_ne_se_deduit_jamais(commerce):
    vu = await _vu(commerce, "gluten,lait")
    for cases in ({"regime": "végétarien"}, {"regime": "végétarien", "rubrique": TOMATE}, {"regime": "halal"}):
        r = await vu(None, **cases)
        assert r.statut == "OK" and r.faits["renseigne"] is False and "sans" not in r.faits, r
        assert r.suggestion == "" and r.faits["a_faire"] == INFO.CONSIGNE_NON_GARANTI, r  # ligne 82 : jamais déduit, jamais une phrase du code


async def test_un_article_precis_reste_la_question_sur_un_article(commerce):
    vu = await _vu(commerce)
    r = await vu("Regina", "gluten")
    assert r.statut == "OK" and "recherche" not in r.faits and r.faits["article"] == "Regina", r
    assert r.faits["signalement"] == "inconnu"


def test_l_etat_d_un_article():
    from api.services.restauration.carte_et_allergenes.voir_un_article import _etat_sans

    gluten = [{"code": "gluten"}]
    assert _etat_sans({"signalements": None}, "gluten") == "inconnu"
    assert _etat_sans({"signalements": gluten}, "gluten") == "contient"
    assert _etat_sans({"signalements": []}, "gluten") == "sur"
    # un choix obligatoire : toutes ses options contiennent la chose = contient ; UNE en contient (le client peut devoir la prendre) = selon_le_choix, jamais « sans » (A3, lot 19 bis,
    # `1369e763` : le test d'avant disait « une option sûre suffit », ce que le chantier a changé volontairement) ; aucune ne la porte et une est inconnue = inconnu
    sure = {"nom": "Riz", "signalements": [], "signalements_du_nom": []}
    nommee = {"nom": "Blé", "signalements": None, "signalements_du_nom": ["gluten"]}
    inconnue = {"nom": "Sauce", "signalements": None, "signalements_du_nom": []}
    assert _etat_sans({"signalements": [], "obligatoires": [[sure, nommee]]}, "gluten") == "selon_le_choix"
    assert _etat_sans({"signalements": [], "obligatoires": [[nommee]]}, "gluten") == "contient"
    assert _etat_sans({"signalements": [], "obligatoires": [[inconnue, nommee]]}, "gluten") == "selon_le_choix"
    assert _etat_sans({"signalements": [], "obligatoires": [[sure, inconnue]]}, "gluten") == "inconnu"
    assert _etat_sans({"signalements": [], "obligatoires": [[sure]]}, "gluten") == "sur"


def test_les_regimes_reconnus():
    from api.services.restauration.carte_et_allergenes.signalements import regime_dit

    assert regime_dit("vous avez des pizzas végétariennes") == "végétarien"
    assert regime_dit("un plat vegan") == "végétalien"
    assert regime_dit("c'est halal ?") == "halal"
    assert regime_dit("une pizza sans viande") == "sans viande"
    assert regime_dit("une pizza au porc") is None  # sans « sans », ce n'est pas un régime
