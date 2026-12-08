"""[.mark] Lot 7b-C6, reprise R2, réécrit au geste 1.6 du chantier une seule voix (B2) : l'ancienne règle « une lecture n'admet que son prix » est remplacée. Gemma dit tout :
la lecture donne son total, son sous-total, le prix de ses lignes, et ces valeurs passent la barrière des chiffres ; une autre valeur est retenue. Vraie porte, sans modèle.
"""

from __future__ import annotations

from api.services.actions_communes import parole as PAROLE
from api.services.actions_communes.barriere_des_chiffres import chiffre_dans_la_phrase


def test_une_lecture_admet_son_total_son_sous_total_et_le_prix_de_ses_lignes():
    """Une seule voix (B2, geste 1.6) : l'ancienne règle « seul le prix est admis » est remplacée : Gemma dit tout, la lecture donne ses valeurs, une autre est retenue."""
    fiche = {PAROLE.CLE_DU_TOUR: 1}
    PAROLE.admettre_les_valeurs(fiche, {"prix": {"montant": 800, "a_partir_de": False}, "total": 3270, "sous_total": 2970, "lignes": [{"prix_unitaire": 990}]})
    admis = PAROLE.etat_du_tour(fiche).faits_du_refus
    for dite in ("Le tacos coûte huit euros.", "Ça fait trente-deux euros soixante-dix.", "Sans les frais, vingt-neuf euros soixante-dix.", "La margherita est à neuf euros quatre-vingt-dix."):
        assert not chiffre_dans_la_phrase(dite, faits=admis), dite
    assert chiffre_dans_la_phrase("Ça fait trente-cinq euros.", faits=admis)


def test_voisin_une_lecture_sans_valeur_n_admet_rien():
    fiche = {PAROLE.CLE_DU_TOUR: 1}
    PAROLE.admettre_les_valeurs(fiche, {"sujet": "panier"})
    assert chiffre_dans_la_phrase("Ça fait trente-deux euros soixante-dix.", faits=PAROLE.etat_du_tour(fiche).faits_du_refus)
