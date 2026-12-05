"""[.mark] Clôture du moteur, lot 3, écart 9 (DC-2, RE-9, INV-51), première tranche : la quantité maximale d'un article et le nombre de propositions sont des RÉGLAGES DU SITE.

Décision du coordinateur « DC-2/RE-9, où vont les chiffres » (03/12 0 h 47) : un chiffre du métier est un réglage du site (``resto_reglage``), sa valeur par défaut est
celle d'avant (20 et 3) : le comportement ne change tant que personne ne règle.

Exemple : Client « Onze pizzas margherita. » / le restaurant a réglé 10 au plus par article : Agent « Je ne peux pas en prendre plus de dix à la fois ».
Sans réglage, la limite reste vingt (« vingt et une » refusé comme avant).
"""

from __future__ import annotations

import pytest

from api.db.bases_clients import restauration_en_plus
from api.db.bases_clients.restauration_ecran import ecrire_les_reglages, reglages_pour_l_ecran
from api.db.bases_clients.restauration_reglage import PAR_DEFAUT_DU_MODULE
from api.services.actions_communes.plafonds import plafond_d_operations
from api.services.commande import porte
from api.services.commande.moteur import Reglages, articles
from api.tests.mark.commande_sur_la_fiche import article as A
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401
from api.tests.mark.test_restauration_classeur_commande import commerce  # noqa: F401
from api.tests.mark.test_restauration_commande_panier import Appel


@pytest.fixture
async def appel(commerce):  # noqa: F811
    a = Appel(commerce)
    await a.mode()
    return a


async def _regler(commerce, **valeurs):  # noqa: F811
    await ecrire_les_reglages(commerce.c, commerce.a, {"reglage": valeurs}, "essai")


# --------------------------------------------------------------------------- la quantité maximale

def test_les_defauts_sont_ceux_d_avant():
    champs = Reglages()
    assert (champs.quantite_max, champs.nombre_de_propositions) == (20, 3)
    assert (PAR_DEFAUT_DU_MODULE["quantite_max"], PAR_DEFAUT_DU_MODULE["nombre_de_propositions"]) == (20, 3)


async def test_sans_reglage_vingt_et_une_pizzas_sont_refusees_et_vingt_passent(commerce):  # noqa: F811
    refus = Appel(commerce)
    await refus.mode()
    r = await refus.ajouter(A("margherita", 21, "Normale"))
    assert r.statut == "ARGUMENT_INVALIDE" and r.faits["quantite_max"] == 20, r
    ok = Appel(commerce)
    await ok.mode()
    assert (await ok.ajouter(A("margherita", 20, "Normale"))).statut == "OK"


async def test_une_quantite_maximale_reglee_a_dix_refuse_onze_pizzas(commerce):  # noqa: F811
    a = Appel(commerce, quantite_max=10)
    await a.mode()
    r = await a.ajouter(A("margherita", 11, "Normale"))
    assert r.statut == "ARGUMENT_INVALIDE" and r.faits["quantite_max"] == 10, r
    b = Appel(commerce, quantite_max=10)
    await b.mode()
    assert (await b.ajouter(A("margherita", 10, "Normale"))).statut == "OK"
    # la correction d'une ligne obéit au même plafond
    r = await b.modifier(ligne="1", quantite=11)
    assert r.statut == "ARGUMENT_INVALIDE" and r.faits["quantite_max"] == 10, r


def test_le_plafond_de_la_fiche_prend_la_quantite_maximale_reglee():
    fiche = {"ajouter": [{"article": "margherita", "quantite": 11}]}
    assert plafond_d_operations(fiche) is None  # 20 par défaut
    assert plafond_d_operations(fiche, qte_max=10)["raison"] == "plafond_d_operations"


async def test_le_reglage_du_site_est_lu_pour_l_appel(commerce):  # noqa: F811
    assert await commerce_source(commerce).reglages_du_metier() == {"quantite_max": 20, "nombre_de_propositions": 3}
    await _regler(commerce, quantite_max=10, nombre_de_propositions=2)
    assert await commerce_source(commerce).reglages_du_metier() == {"quantite_max": 10, "nombre_de_propositions": 2}


def commerce_source(commerce):  # noqa: F811
    return Appel(commerce).source


async def test_les_regles_de_l_appel_prennent_le_reglage_du_site(commerce):  # noqa: F811
    await _regler(commerce, quantite_max=10, nombre_de_propositions=2)
    a = Appel(commerce)
    regles = await porte.regles_avec_le_site(a.regles, a.source)
    assert (regles.quantite_max, regles.nombre_de_propositions) == (10, 2)
    # un autre réglage de l'agent n'est pas touché
    assert regles.mentions_de_remise == a.regles.mentions_de_remise


async def test_une_source_sans_reglage_de_site_laisse_les_regles_telles_quelles():
    regles = Reglages(quantite_max=7)

    class SansSite:  # une source qui n'a pas de site (un catalogue d'essai)
        pass

    assert await porte.regles_avec_le_site(regles, SansSite()) is regles


async def test_l_ecran_rend_et_ecrit_les_deux_reglages(commerce):  # noqa: F811
    lu = (await reglages_pour_l_ecran(commerce.c, commerce.a))["reglage"]
    assert (lu["quantite_max"], lu["nombre_de_propositions"]) == (20, 3)
    await _regler(commerce, quantite_max=12, nombre_de_propositions=4)
    lu = (await reglages_pour_l_ecran(commerce.c, commerce.a))["reglage"]
    assert (lu["quantite_max"], lu["nombre_de_propositions"]) == (12, 4)


# --------------------------------------------------------------------------- le nombre de propositions

async def test_les_plus_proches_d_un_article_introuvable_sont_au_nombre_regle(commerce):  # noqa: F811
    for regle, attendu in ((None, 3), (2, 2)):
        a = Appel(commerce, **({"nombre_de_propositions": regle} if regle else {}))
        await a.mode()
        r = await a.ajouter(A("marg", 1, "Normale"))
        assert r.statut == "INTROUVABLE" and len(r.faits["plus_proches"]) == attendu, (regle, r.faits)


async def test_les_plus_proches_d_une_option_hors_carte_sont_au_nombre_regle(commerce, monkeypatch):  # noqa: F811
    def trois_proches(elements, texte):
        return {"statut": "INTROUVABLE", "candidats": [{"id": e.id} for e in elements]}

    monkeypatch.setattr(articles, "_chercher_dans", trois_proches)
    for regle, attendu in ((None, 3), (1, 1)):
        a = Appel(commerce, **({"nombre_de_propositions": regle} if regle else {}))
        await a.mode()
        r = await a.ajouter(A("margherita", 1, "Normale", supplements=["mozza"]))
        assert r.statut == "HORS_CARTE" and len(r.faits["plus_proches"]) == attendu, (regle, r.faits)


async def test_les_choix_d_une_proposition_en_plus_sont_au_nombre_regle(commerce):  # noqa: F811
    # Règle 2, Q4-4 (Pierre 03/12) et L4-7 (fiche de la vente additionnelle, lot 2) : ``proposition_en_plus`` (un article et ses ``choix``) n'existe plus ;
    # les idées de la boisson (``trous_de_vente``) lisent le réglage ``nombre_de_propositions`` : même exigence, sur la seule source des trous
    a = Appel(commerce)
    await a.mode()
    await a.ajouter(A("regina", 1, "Normale"))
    lignes = a.p["lignes"]

    async def idees_de_la_boisson() -> list:
        trous = await restauration_en_plus.trous_de_vente(commerce.c, commerce.a, "emporter", lignes, quand="article", avec_offre=False)
        return next((t["idees"] for t in trous if t["geste"] == "boisson"), [])

    avant = await idees_de_la_boisson()
    assert avant and len(avant) <= 3, avant
    if len(avant) < 2:
        pytest.skip("le catalogue d'essai ne propose pas deux options")
    await _regler(commerce, nombre_de_propositions=1)
    apres = await idees_de_la_boisson()
    assert len(apres) == 1, apres
