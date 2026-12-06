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


def _description(contrat: dict, etape: str, case: str) -> str:
    cases = next(o for o in contrat["etapes"][etape]["outils"] if "fiche" in o["function"]["name"] or case in o["function"]["parameters"]["properties"])
    return cases["function"]["parameters"]["properties"][case]["description"]


def test_garder_la_commande_decrit_ses_usages():
    """La description couvre l'annulation, « laissez » et la commande à part ; elle ne dit pas ce que la commande devient et ne porte aucune phrase à dire."""
    d = _description(_contrat(7), "commande", "garder_la_commande").lower()
    assert "annul" in d and "laissez" in d and "à part" in d
    assert "prête" in d
    assert not any(g in d for g in ("«", "»", '"'))  # aucune phrase entre guillemets : rien à dire, la case décrit seulement ce que la personne veut
    assert "modifiée" not in d and "annulée" not in d


def test_pas_de_fait_accompli_sans_garantie():
    """X19 : sans garantie, le fait ``garantie`` vaut ``non`` (``changement.py``) et le texte de la commande le dit : le changement est transmis au restaurant, jamais dit fait. Le texte ne porte aucune phrase à dire."""
    texte = G.charger().textes["commande"]
    lignes = [l for l in texte.splitlines() if "garantie" in l]
    assert len(lignes) == 1, lignes
    ligne = lignes[0]
    assert "non" in ligne and "transmets" in ligne and "restaurant" in ligne and "jamais" in ligne and "modifié" in ligne
    assert "«" not in ligne and "»" not in ligne


def test_la_commande_dit_comment_traiter_une_commande_d_un_appel_precedent():
    """n° 3 : la consigne de la commande nomme les cases et les faits de la reprise : retrouver, annuler une commande enregistrée, garder, transfert, commande prête."""
    texte = G.charger().textes["commande"]
    for mot in ("retrouver_une_commande_enregistree", "annuler_une_commande_enregistree", "garder_la_commande", "transferer_au_restaurant", "prête"):
        assert mot in texte, mot


def test_routage_d_un_appel_precedent():
    """n° 3 : la commande traite tout ce qui touche une commande d'un appel précédent ; le service ne garde que « où en est » ; l'accueil et la sortie de la commande disent la même chose."""
    g = G.charger()
    service = g.textes["service"]
    assert "plus possible" not in service and "changer une commande" not in service
    assert "où en est une commande d'un appel précédent" in service
    assert "changer" in g.passages["commande"] and "annuler" in g.passages["commande"] and "appel précédent" in g.passages["commande"]
    assert "changer" not in g.passages["service"] and "annuler" not in g.passages["service"] and "où en est" in g.passages["service"]
    from api.tests.mark.partie_1.aides_accueil import texte_complet

    for nom in ("accueil", "accueil_repris"):
        t = texte_complet(nom)  # D2-31 : rendu avec toutes les missions (le gabarit brut a des lignes d'étape en trous) ; mêmes phrases attendues
        assert "changer ou annuler une commande d'un appel précédent" in t and "où en est une commande d'un appel précédent" in t, nom
    assert "la sortie rendre_la_main" in service  # test_p1f_lot5_gabarit : le texte du service garde sa sortie
    sortie = next(o for o in _contrat(7)["etapes"]["commande"]["outils"] if o["function"]["name"] == "rendre_la_main")["function"]["description"]
    assert "appel précédent" not in sortie.split("quand la case pour la retrouver n'est pas là")[0].split("un message")[0]  # la commande traite ce cas ; elle ne le rend que si la case est cachée (F1, test_p1f_lot10b_f1_corrections)
    assert "quand la case pour la retrouver n'est pas là" in sortie


def test_version_6_inchangee():
    """base : ``6.json`` est celui de la base ``d1f216197`` (sha256 après fins de ligne LF : le poste Windows écrit CRLF)."""
    octets = (TX.DOSSIER / TX.TEMOIN / "contrats" / "6.json").read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(octets).hexdigest() == "6c6e1c47b5cbe24b66a27ae7783517d82abe18387544ee6300dd26c34f80d324"
