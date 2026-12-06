"""[.mark] Lot 10B-a (X13) : chaque fiche de caisse déclare ses deux capacités neuves, et le reste des fiches ne bouge pas.

| Test | Ce qu'il prouve |
|---|---|
| ``test_capacites_des_fiches_connues`` | chaque fiche dit ``lignes_ajoutees`` et ``note_de_commande`` ; une fiche qui les oublie casse à la construction |
| ``test_capacites_egales_a_la_base`` | tous les AUTRES champs des fiches sont ceux du commit de départ ; la lecture « relire une commande » suit la fiche |
"""

from __future__ import annotations

import dataclasses

import pytest

from api.services.restauration.caisse.prises import fiches
from api.services.restauration.caisse.prises.capacites import Capacites

NOUVELLES = {"lignes_ajoutees", "note_de_commande"}

ATTENDU_DES_DEUX = {
    "hubrise": (False, True),  # 316 : HubRise accepte, aucune caisse réelle prouvée ; 312 : la note de la commande
    "imprimante": (False, False),
    "portail": (True, True),  # la version change sur place
    "test": (False, True),  # suit HubRise
}


def test_capacites_des_fiches_connues():
    assert set(fiches.FICHES) == set(ATTENDU_DES_DEUX)
    for nom, (lignes, note) in ATTENDU_DES_DEUX.items():
        fiche = fiches.FICHES[nom]
        assert (fiche.lignes_ajoutees, fiche.note_de_commande) == (lignes, note), nom
    assert fiches.TEST_SANS_ACCEPTEE.lignes_ajoutees is False and fiches.TEST_SANS_ACCEPTEE.note_de_commande is True
    # Aucune valeur par défaut : une fiche qui oublie une des deux ne se construit pas.
    base = {k: v for k, v in dataclasses.asdict(fiches.HUBRISE).items() if k not in NOUVELLES}
    with pytest.raises(TypeError):
        Capacites(**base)
    with pytest.raises(TypeError):
        Capacites(**base, lignes_ajoutees=False)
    with pytest.raises(TypeError):
        Capacites(**base, note_de_commande=False)
    Capacites(**base, lignes_ajoutees=False, note_de_commande=False)


_ETAPES_COMPLETES = frozenset({"recue", "acceptee", "en_preparation", "prete", "terminee", "refusee", "annulee"})

BASE = {
    "hubrise": dict(
        carte="lue", carte_notifiee=True, ruptures="lues", ruptures_posees_par_nous=True, etat_restaurant="lu_et_envoye", temps_preparation=True, horaires=True,
        commande_non_payee=True, controle_avant_creation=False, annulation=True, etapes=_ETAPES_COMPLETES, anti_doublon="chercher_avant_renvoi",
        notifications="signees", clients_lus=True, remises_lues=True,
        represente=frozenset({"retrait", "formules", "tva_par_mode", "allergenes", "plusieurs_paiements"}),
        limites=(
            "500 requêtes par minute, 2 500 par heure, 10 000 par jour", "lecture des commandes : 10 par minute",
            "réponse à un message en moins de 20 secondes", "compte gratuit : 5 commandes par mois",
        ),
        adresses_permises=("https://api.hubrise.com/v1", "https://manager.hubrise.com"),
    ),
    "imprimante": dict(
        carte="non", carte_notifiee=False, ruptures="non", ruptures_posees_par_nous=False, etat_restaurant="non", temps_preparation=False, horaires=False,
        commande_non_payee=True, controle_avant_creation=False, annulation=False, etapes=frozenset({"recue", "imprimee"}), anti_doublon="notre_table",
        notifications="interrogation", clients_lus=False, remises_lues=False,
        represente=frozenset({"imbrication", "retrait", "formules", "allergenes", "plusieurs_paiements", "second_telephone"}),
        limites=("la confirmation de l'impression peut se perdre (repli prévu)", "statuts papier et capot"), adresses_permises=(),
    ),
    "portail": dict(
        carte="lue", carte_notifiee=False, ruptures="lues", ruptures_posees_par_nous=True, etat_restaurant="lu", temps_preparation=True, horaires=True,
        commande_non_payee=True, controle_avant_creation=False, annulation=True, etapes=_ETAPES_COMPLETES, anti_doublon="notre_table",
        notifications="aucune", clients_lus=True, remises_lues=True,
        represente=frozenset({"imbrication", "retrait", "formules", "tva_par_mode", "allergenes", "horaires_carte", "plusieurs_paiements", "second_telephone"}),
        limites=(), adresses_permises=(),
    ),
}
BASE["test"] = {**BASE["hubrise"], "adresses_permises": (), "limites": ()}


@pytest.mark.parametrize("nom", ["hubrise", "imprimante", "portail", "test"])
def test_capacites_egales_a_la_base(nom):
    fiche = fiches.FICHES[nom]
    reste = {k: v for k, v in dataclasses.asdict(fiche).items() if k not in NOUVELLES}
    assert reste == BASE[nom]
    # La lecture « relire une commande » se lit sur la fiche, jamais sur le nom de la caisse.
    assert fiche.relit_une_commande is (nom in ("hubrise", "test"))
    ouverte = dataclasses.replace(fiches.IMPRIMANTE, anti_doublon="chercher_avant_renvoi", etapes=frozenset({"recue", "prete"}))
    assert ouverte.relit_une_commande is True
    sans_prete = dataclasses.replace(fiches.HUBRISE, etapes=fiches.HUBRISE.etapes - {"prete"})
    assert sans_prete.relit_une_commande is False
    assert dataclasses.replace(fiches.HUBRISE, anti_doublon="notre_table").relit_une_commande is False
