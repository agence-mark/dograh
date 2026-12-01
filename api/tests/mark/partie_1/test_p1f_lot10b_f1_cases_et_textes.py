"""[.mark] Plan final Partie 1, tranche 10B-f1 : le contrat et les textes du gabarit restauration en version 7.

Sans modèle. Le code donne les faits et bloque ; aucune phrase n'est composée par le code vers la voix.

| N° | Exigence | Test |
|---|---|---|
| X4 | jamais les deux cases d'annulation ensemble, quel que soit l'état de la vue (la commande prête visée garde l'annulation d'une commande enregistrée) | ``test_jamais_les_deux_annulations`` |
| 10B-d | ``garder_la_commande`` décrit tous ses usages (annulation, « laissez », commande à part), sans phrase à dire | ``test_garder_la_commande_decrit_ses_usages`` |
| X19 | ``garantie = non`` : le texte de la commande dit de transmettre, jamais « c'est modifié » | ``test_pas_de_fait_accompli_sans_garantie`` |
| n° 3 | la commande traite tout ce qui touche une commande d'un appel précédent ; le service ne garde que « où en est » | ``test_routage_d_un_appel_precedent`` |
| base | ``6.json`` identique à la base ``d1f216197`` | ``test_version_6_inchangee`` |
"""

from __future__ import annotations

import hashlib
import itertools
import json

from api.services.commande import contrat as K
from api.services.gabarits import gabarit as G
from api.services.gabarits.restauration import textes as TX

ANNULER_EN_COURS, ANNULER_ENREGISTREE = "annuler_la_commande", "annuler_une_commande_enregistree"


def _contrat(n: int) -> dict:
    return json.loads((TX.DOSSIER / TX.TEMOIN / "contrats" / f"{n}.json").read_text(encoding="utf-8"))


def _toutes_les_vues():
    """Le jeu complet : chaque booléen de la vue, mode et lignes compris."""
    for mode, lignes, enregistree, annulee, visee, demandee, prete, gardee in itertools.product(
        (None, "emporter"), (0, 1), (False, True), (False, True), (False, True), (False, True), (False, True), (False, True)
    ):
        yield K.VueDeLaCommande(mode=mode, lignes=lignes, enregistree=enregistree, annulee=annulee, commande_visee=visee,
                                annulation_demandee=demandee, visee_prete=prete, reprise_gardee=gardee)


def test_jamais_les_deux_annulations():
    """X4 : au plus une case d'annulation, par la fonction des cases et par la visibilité (``cases_cachees``), que « retrouver » soit offerte ou non."""
    vues = 0
    for vue, offerte in itertools.product(_toutes_les_vues(), (True, False)):
        vues += 1
        assert len(K.cases_d_annulation(vue, offerte)) <= 1, (vue, offerte)
        visibles = {ANNULER_EN_COURS, ANNULER_ENREGISTREE} - K.cases_cachees(vue, offerte)
        assert len(visibles) <= 1, (vue, offerte)
    assert vues == 2 * 2 ** 7 * 2
    prete_avec_panier = K.VueDeLaCommande(mode="emporter", lignes=1, commande_visee=True, visee_prete=True)
    assert K.cases_d_annulation(prete_avec_panier) == {ANNULER_ENREGISTREE}  # la commande prête visée gagne : la porte note la demande et alerte


def test_jamais_les_deux_annulations_par_la_fiche_de_l_appel():
    """X4 : le chemin que lit le connecteur (``cases_visibles``, depuis la fiche de l'appel) : une commande prête retrouvée et un panier commencé ne montrent qu'une annulation."""
    from api.services.commande import panier as P

    fiche = {K.CLE_COMMANDE_VISEE: {"numero_court": "12", "ou_en_est": "prete"}}
    p = P.du_dossier(fiche)
    p["mode"], p["lignes"] = "emporter", [{"ref": "x"}]
    visibles = K.cases_visibles(fiche, 7)
    assert ANNULER_ENREGISTREE in visibles and ANNULER_EN_COURS not in visibles
    assert "vider_le_panier" in visibles  # le panier se vide par sa propre case
