"""Appel d'essai 667 (07/12) : l'étape de la commande offre ``passer_a`` ; elle reçoit l'état de l'appel ET l'état de sa commande (panier, total,
ce qui manque), jamais l'un à la place de l'autre (décision d'Evan du 25/11 : le total est toujours donné au modèle). L'accueil, sans connecteur,
reçoit l'état de l'appel seul."""

from types import SimpleNamespace

from api.services.commande import panier as P
from api.services.commande.etat_pour_le_modele import ENTETE as ENTETE_COMMANDE
from api.services.workflow import etat_des_connecteurs as EC


def _fiche():
    p = P.nouveau()
    p.update(mode="emporter", lignes=[{"n": 1, "quantite": 2, "nom": "Reine", "variante": "Normale", "prix": 1290}])
    return {P.CLE: p}


def _outils(*noms):
    return [{"type": "function", "function": {"name": n}} for n in noms]


def test_l_etape_de_la_commande_recoit_l_appel_et_sa_commande():
    moteur = SimpleNamespace(_gathered_context=_fiche(), _call_context_vars={}, **{EC.ATTRIBUT: {"fiche": "commande"}})
    etat = EC.texte_de_l_etat(moteur, _outils("passer_a", "fiche", "lire"))
    assert etat.splitlines()[0] == EC.ENTETE_DE_L_APPEL, etat
    assert ENTETE_COMMANDE in etat, etat
    assert etat.index(EC.ENTETE_DE_L_APPEL) < etat.index(ENTETE_COMMANDE)


def test_l_accueil_recoit_l_appel_seul():
    moteur = SimpleNamespace(_gathered_context=_fiche(), _call_context_vars={})
    etat = EC.texte_de_l_etat(moteur, _outils("passer_a"))
    assert etat.splitlines()[0] == EC.ENTETE_DE_L_APPEL and ENTETE_COMMANDE not in etat, etat
