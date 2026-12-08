"""[.mark] Lot 7b-C4, canal 3 : la question que voit le modèle n'a de texte que si le code la dit lui-même (liste fermée), jamais la phrase de secours."""

from __future__ import annotations

from api.services.actions_communes import enveloppe as E
from api.services.commande import registre as RQ

# Réécrit (V1, T10) : le code ne dit plus aucune question ; la liste fermée est vide, tous les types arrivent à Gemma sans texte.


def test_aucun_type_n_est_dit_par_le_code():
    assert E.QUESTIONS_DITES_PAR_LE_CODE == frozenset()


def test_aucune_question_ne_garde_son_texte_pour_le_modele():
    for type_ in (RQ.TYPE_DU_NUMERO_DICTE, "relecture", "variante", "ambiguite", "choix", "heure_proposee", RQ.TYPE_ANNULATION, "proposition", "etape", "plusieurs_choix"):
        assert E.Question("Q-1", type_, "Quelle taille ?").vers_json()["texte"] == "", type_


def test_la_fermeture_deja_dite_est_un_fait_simple_pour_le_modele():
    """Correctif d'audit C1 : une fois la fermeture dite (journal ``J``), le modèle reçoit ``fermeture_dite`` (un booléen) et la redit plus ; avant, rien.
    C7 B2 (T2, décision d'Evan 20-21/11 « annoncer la fermeture dès le début ») : aux tours SUIVANTS seulement, jamais au tour qui l'apprend."""
    from api.services.actions_communes import conversation as CONV
    from api.services.actions_communes import journal_du_dit as J
    from api.services.commande import porte

    from api.services.commande import panier as P

    p = P.nouveau()
    assert "fermeture_dite" not in porte._faits_de_la_fiche(p, False, None, (), (), None)
    assert J.une_fois(p, J.FERMETURE, 1)
    CONV.de(p)[J.TOUR_DE_L_APPEL] = 2
    assert porte._faits_de_la_fiche(p, False, None, (), (), None)["fermeture_dite"] is True
