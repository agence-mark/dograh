"""[.mark] Lot propreté P5 (R-EV5) : les consignes sorties du commun disent EXACTEMENT les mêmes mots qu'avant (rien ne change pour le client).

Les treize textes ci-dessous sont recopiés tels que ``reservation/lire.py`` et ``actions_communes/transfert.py`` les portaient avant la sortie (commit a50724703). Le module restauration doit les
rendre mot pour mot ; le commun seul, sans module, rend une version neutre qui ne dit jamais « restaurant ».

Client « On sera vingt-cinq samedi. » / transfert raté / Agent (modèle) reçoit « Le transfert n'a pas abouti : personne n'est disponible au restaurant. Dis-le à l'appelant… ».
"""

from __future__ import annotations

import pytest

from api.services.actions_communes import consignes_du_metier as C
from api.services.reservation.lire import a_faire_du_refus
from api.services.restauration.consignes_des_appels import TEXTES

AVANT = {
    "a_faire_du_transfert": "dis-lui que pour un groupe de cette taille tu lui passes le restaurant, puis passe-le avec l'outil de transfert ; tu ne réserves rien toi-même avant",
    "a_faire_sans_place_avec_transfert": "dis-lui qu'il n'y a pas de place pour un groupe de cette taille à cette heure et que tu lui passes le restaurant, puis passe-le avec l'outil de transfert",
    "a_faire_sans_place_sans_transfert": "dis-lui qu'il n'y a pas de place pour un groupe de cette taille à cette heure, que tu ne peux pas lui passer le restaurant, et propose de laisser un message à l'équipe",
    "a_faire_autre_horaire_puis_transfert": "dis-lui qu'il n'y a plus de place à cette heure et propose-lui l'horaire libre le plus proche des faits ; s'il refuse, dis-lui que tu lui passes le restaurant, puis passe-le avec l'outil de transfert",
    "a_faire_autre_horaire_puis_message": "dis-lui qu'il n'y a plus de place à cette heure et propose-lui l'horaire libre le plus proche des faits ; s'il refuse, dis-lui que tu ne peux pas lui passer le restaurant et propose de laisser un message à l'équipe",
    "a_faire_de_la_demande_a_rappeler": "personne n'est disponible au restaurant et tu l'as déjà dit à l'appelant : ne le redis pas ; dis-lui que tu notes sa demande et que le restaurant le rappelle ; tu ne réserves rien toi-même",
    "consigne_echec_transfert_grand_groupe": "Le transfert n'a pas abouti : personne n'est disponible au restaurant. Dis-le à l'appelant, puis reprends sa demande avec l'outil de réservation, avec ce qu'il t'a déjà dit, et suis sa consigne ; ne lui promets aucune réservation avant sa réponse.",
    "consigne_echec_transfert_grand_groupe_deja_dit": "Le transfert n'a pas abouti : personne n'est disponible au restaurant, et l'appelant en a déjà été informé. Ne le redis pas ; reprends sa demande avec l'outil de réservation, avec ce qu'il t'a déjà dit, et suis sa consigne ; ne lui promets aucune réservation avant sa réponse.",
    "consigne_echec_transfert_demande_notee": "Le transfert n'a pas abouti : personne n'est disponible au restaurant. Dis-le à l'appelant ; sa demande est notée et le restaurant en sera prévenu ; ne promets rien de plus (ni heure, ni suite précise).",
    "consigne_echec_transfert_demande_notee_deja_dit": "Le transfert n'a pas abouti : personne n'est disponible au restaurant, et l'appelant en a déjà été informé. Ne le redis pas ; sa demande est notée et le restaurant en sera prévenu ; ne promets rien de plus (ni heure, ni suite précise).",
    # Les trois consignes de services/commande/porte.py (P5 bis), telles que 707bc42df les portait :
    "a_faire_frais_inconnus": "dis-lui avec tes mots que les frais de livraison lui seront confirmés par le restaurant : ne dis jamais qu'ils sont gratuits ni qu'il n'y en a pas, et ne donne aucun montant de frais ; tu lui dis le total comme l'état te le donne, hors frais, avant de lui demander si c'est bon",  # une seule voix (T5, gabarit 10)
    "a_faire_minimum_inconnu": "si le client te demande le minimum de commande, dis-lui avec tes mots que le restaurant le lui confirmera : ne dis jamais qu'il n'y en a pas, et n'en donne aucun montant",
    "a_faire_commande_prete_demande_notee": "la commande qu'elle a retrouvée est prête : rien n'est ajouté, changé ni annulé, sa demande est notée pour le restaurant ; dis-lui avec tes mots où elle en est, puis ce que le fait transfert permet ; si elle veut une commande à part, ou dit de laisser, pose garder_la_commande (avec ses articles pour la commande à part)",
}


@pytest.fixture(autouse=True)
def _commun_remis_a_neuf():
    """P5 bis : sauvegarde l'état d'avant et le remet tel quel (jamais ``TEXTES`` en dur : cela masquerait pour les tests suivants une inscription débranchée)."""
    avant, averti = dict(C._DU_METIER), C._AVERTI
    yield
    C._DU_METIER.clear()
    C._DU_METIER.update(avant)
    C._AVERTI = averti


def test_le_module_restauration_rend_les_textes_d_avant_mot_pour_mot():
    assert set(TEXTES) == set(AVANT) == set(C.CLES)
    for cle, texte in AVANT.items():
        assert TEXTES[cle] == texte, cle


def test_apres_l_inscription_le_commun_rend_les_textes_d_avant():
    C.enregistrer_consignes(TEXTES)
    for cle, texte in AVANT.items():
        assert C.consigne(cle) == texte, cle
    assert a_faire_du_refus({"detail": "transfert_d_abord"}) == AVANT["a_faire_du_transfert"]
    assert a_faire_du_refus({"detail": "grand_groupe_sans_place", "transfert": "possible"}) == AVANT["a_faire_sans_place_avec_transfert"]
    assert a_faire_du_refus({"detail": "grand_groupe_sans_place", "transfert": "impossible"}) == AVANT["a_faire_sans_place_sans_transfert"]
    assert a_faire_du_refus({"detail": "complet", "grand_groupe": True, "transfert": "possible"}) == AVANT["a_faire_autre_horaire_puis_transfert"]
    assert a_faire_du_refus({"detail": "complet", "grand_groupe": True, "transfert": "impossible"}) == AVANT["a_faire_autre_horaire_puis_message"]


def test_sans_module_le_commun_rend_le_neutre_sans_mot_du_metier():
    C.enregistrer_consignes()
    for cle in C.CLES:
        assert "restaurant" not in C.consigne(cle).lower() and C.consigne(cle) == C.NEUTRES[cle], cle
    assert a_faire_du_refus({"detail": "transfert_d_abord"}) == C.NEUTRES["a_faire_du_transfert"]


def test_une_cle_inconnue_est_refusee():
    with pytest.raises(ValueError):
        C.enregistrer_consignes({"a_faire_inventee": "x"})


def test_le_demarrage_du_module_restauration_donne_les_consignes_au_commun():
    from api.services.restauration import crochets

    C.enregistrer_consignes()
    crochets.inscrire()
    assert C.consigne("a_faire_du_transfert") == AVANT["a_faire_du_transfert"]


def test_les_consignes_des_faits_de_la_commande_sont_celles_d_avant_apres_l_inscription():
    """P5 bis : ``porte.A_FAIRE_DES_FAITS`` lit le module du métier À LA DEMANDE (jamais figé à l'import, avant l'inscription)."""
    from api.services.commande import porte

    C.enregistrer_consignes(TEXTES)
    assert porte.A_FAIRE_DES_FAITS["frais_inconnus"] == AVANT["a_faire_frais_inconnus"]
    assert porte.A_FAIRE_DES_FAITS["minimum_inconnu"] == AVANT["a_faire_minimum_inconnu"]
    C.enregistrer_consignes()
    assert "restaurant" not in porte.A_FAIRE_DES_FAITS["frais_inconnus"].lower() and "restaurant" not in porte.A_FAIRE_DES_FAITS["minimum_inconnu"].lower()


async def test_la_demande_sur_une_commande_prete_dit_la_consigne_d_avant(essai_de):
    """Commande prête retrouvée, ajout demandé : le refus porte la consigne d'avant, mot pour mot, venue du module restauration (P5 bis)."""
    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import REGINA, dans_le_retour, retrouver
    from api.tests.mark.partie_1.test_p1f_lot10b_d_prete import NUMERO_DU_RESTAURANT, _prete

    C.enregistrer_consignes(TEXTES)
    e, _, _ = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    await retrouver(e)
    r = await e.tour("et une regina normale en plus", ajouter=[REGINA])
    assert AVANT["a_faire_commande_prete_demande_notee"] in dans_le_retour(r), r
