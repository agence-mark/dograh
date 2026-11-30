"""[.mark] Prix au poids, dit seulement sur demande (décision d'Evan, 30/11 00 h 55 ; fiche ``prix-au-poids-sur-demande-fiche``).

Avant : Client « 500 grammes de jambon. » / Agent « Ça fera 520 grammes, 8 euros 30. ».
Après : Agent « Ce sera plutôt 520 grammes, ça vous va ? » ; puis Client « C'est combien ? » / Agent « 8 euros 30. ».

Le code lit le poids, l'arrondit, chiffre ; le prix de la ligne reste un FAIT (``prix_au_poids``) et se lit aussi dans l'état de l'appel, « à dire seulement si elle le demande ».
Il n'exige rien : ni le prix, ni l'arrondi, ni la question (consigne seule). Sur la vraie source et la vraie porte, sans modèle.
P1, P2 et P8 changent le comportement (vus rouges sur la tête de départ) ; P3 à P7 et P9 sont des caractérisations : ce qui ne doit pas bouger.
"""

from __future__ import annotations

from types import SimpleNamespace

from api.services.actions_communes import parole as PAROLE
from api.services.commande import contrat, etat_pour_le_modele as ETAT, porte
from api.services.workflow import parole_de_la_fiche as PF
from api.tests.mark.partie_1.aides_briques import brique

# Les noms d'articles de la carte de test : la consigne n'en cite aucun (refus n° 13)
ARTICLES_DE_LA_CARTE = ("houmous", "taboulé", "pita", "mozzarella", "jambon")


async def _au_poids(essai_de, parole: str, article: str, quantite: int, poids: str):
    e = await brique(essai_de, "QTE1")
    _, objets = await e.source.charger_pour_l_appel()
    e.fiche_de_l_appel[contrat.CLE_DES_OBJETS] = objets
    r = await e.tour(parole, ajouter=[{"article": article, "quantite": quantite, "poids": poids}])
    return e, r


def _jugee(e, retour, phrase: str):
    """La phrase du modèle après la fiche : un fait à dire fait repasser le modèle ; sa phrase est jugée au second passage (``None`` : dite telle quelle)."""
    d = PF.decider_apres_la_fiche(e.fiche_de_l_appel, retour, {"a_dire": "C'est noté."})
    assert d.mode == PAROLE.SECOND_PASSAGE, d
    return PF.VerificateurDeLaFiche(SimpleNamespace(_gathered_context=e.fiche_de_l_appel)).controler(phrase)


def test_p1_la_consigne_dit_le_poids_sans_le_prix():
    consigne = porte.A_FAIRE_DU_PRIX_AU_POIDS
    assert "le poids" in consigne and "faits.prix_au_poids" in consigne, consigne
    assert "sans son prix" in consigne and "seulement si elle le demande" in consigne, consigne
    assert "le prix de la ligne" not in consigne, consigne


def test_p2_la_consigne_dit_l_arrondi_et_la_question():
    consigne = porte.A_FAIRE_DU_PRIX_AU_POIDS
    assert "arrondi_a" in consigne and "si ça lui va" in consigne, consigne
    assert not [nom for nom in ARTICLES_DE_LA_CARTE if nom in consigne.lower()], consigne  # refus n° 13 : aucun nom d'article en dur


async def test_p3_le_prix_reste_un_fait(essai_de):
    e, r = await _au_poids(essai_de, "trois cents grammes de houmous", "houmous", 1, "trois cents grammes")
    assert [(x["grammes"], x["prix"]) for x in r["faits"]["prix_au_poids"]] == [(300, 540)], r["faits"]


async def test_p4_poids_et_arrondi_sans_prix_passent(essai_de):
    e, r = await _au_poids(essai_de, "deux cent trente grammes de taboulé", "taboulé", 1, "deux cent trente grammes")
    assert [x.get("arrondi_a") for x in r["faits"]["prix_au_poids"]] == [250], r["faits"]
    assert _jugee(e, r, "Ce sera plutôt deux cent cinquante grammes de taboulé, ça vous va ?") is None  # rien retenu : aucune barrière à retoucher


async def test_p5_ni_prix_ni_question_ne_sont_exiges(essai_de):
    e, r = await _au_poids(essai_de, "deux cent trente grammes de taboulé", "taboulé", 1, "deux cent trente grammes")
    assert _jugee(e, r, "Ce sera plutôt deux cent cinquante grammes de taboulé.") is None  # la question est affaire de consigne, jamais de barrière


async def test_p6_le_prix_dit_sur_demande_est_verifie(essai_de):
    e, r = await _au_poids(essai_de, "trois cents grammes de houmous", "houmous", 1, "trois cents grammes")
    assert _jugee(e, r, "Trois cents grammes de houmous, ça fait cinq euros quarante.") is None
    retenue = _jugee(e, r, "Trois cents grammes de houmous, ça fait neuf euros.")
    assert retenue is not None and retenue.raison == PAROLE.CHIFFRE, retenue


async def test_p8_l_etat_donne_le_prix_de_la_ligne_au_poids(essai_de):
    """Décision d'Evan, 30/11 : « c'est combien ? » le tour suivant doit trouver le prix juste de la ligne dans l'état, sans compter sur le retour d'outil d'avant."""
    e, _ = await _au_poids(essai_de, "trois cents grammes de houmous", "houmous", 1, "trois cents grammes")
    etat = ETAT.ligne_de_l_appel(e.fiche_de_l_appel)
    assert "300 grammes" in etat and "prix de la ligne : cinq euros quarante, à dire seulement si elle le demande" in etat, etat
    e, _ = await _au_poids(essai_de, "deux fois trois cents grammes de houmous", "houmous", 2, "trois cents grammes")
    etat = ETAT.ligne_de_l_appel(e.fiche_de_l_appel)
    assert "300 grammes" in etat and "prix de la ligne : dix euros quatre-vingts, à dire seulement si elle le demande" in etat, etat  # le total de la ligne, pas d'une portion


async def test_p9_une_ligne_sans_poids_ne_change_pas_dans_l_etat(essai_de):
    e = await brique(essai_de, "QTE1")
    await e.tour("une pita", ajouter=[{"article": "pita", "quantite": 1}])
    ligne = e.fiche_de_l_appel[ETAT.P.CLE]["lignes"][-1]
    assert "poids_g" not in ligne and ETAT._libelle_de_la_ligne(ligne) == ligne["nom"], ligne  # le libellé d'avant : le nom, rien d'autre


def test_p7_les_consignes_voisines_ne_bougent_pas():
    assert porte.A_FAIRE_DE_LA_REMISE == "dis-lui avec tes mots la remise que son code lui donne, avec son montant (faits.remises_a_dire)"
    assert porte.A_FAIRE_DE_LA_REGLE == "dis-lui avec tes mots la règle de la ligne ou de l'article (faits.regle_de_la_ligne, faits.regles_a_dire)"
    assert porte.A_FAIRE_DU_MINIMUM == "dis-lui avec tes mots le minimum de la livraison et ce qui manque (faits.minimum_de_la_commande), puis demande-lui ce qu'elle veut faire"
