"""Appel d'essai 666 (07/12, Casa sur le chantier) : trois défauts vus sur le vrai moteur."""
from api.services.actions_communes import parole as PAROLE
from api.services.actions_communes import barriere_des_chiffres as BC
from api.services.commande import porte


def test_la_question_du_numero_affiche_a_sa_consigne():
    a_faire = porte._a_faire_de_la_fiche([], [], {"id": "Q-4", "type": "numero_affiche"})
    assert a_faire == porte.A_FAIRE_DU_NUMERO_AFFICHE
    assert "numéro d'où elle appelle" in a_faire and "reponse accepte" in a_faire and "case telephone" in a_faire


def test_une_phrase_jetee_sur_une_question_nee_n_est_pas_redite():
    etat = PAROLE.EtatDuTour(tour="t")
    PAROLE.jeter(etat, "Souhaitez-vous une boisson pour accompagner vos pizzas ?")
    etat.question_donnee = "Q-2"
    assert PAROLE.jetee(etat, "Souhaitez-vous une boisson pour accompagner vos pizzas ?")
    assert not PAROLE.jetee(etat, "Un dessert, une mousse au chocolat ou un flan ?")


def test_sans_question_nee_la_phrase_redite_reste_dite():
    etat = PAROLE.EtatDuTour(tour="t")
    PAROLE.jeter(etat, "C'est noté pour vos deux regina.")
    assert not PAROLE.jetee(etat, "C'est noté pour vos deux regina.")


def test_le_rappel_du_chiffre_ne_dit_plus_que_rien_n_est_change():
    assert "rien n'est changé" not in BC.RAPPEL_DU_CHIFFRE
    assert "Ce que ta fiche a fait reste fait" in BC.RAPPEL_DU_CHIFFRE
