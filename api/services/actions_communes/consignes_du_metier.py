"""[.mark] Mécanisme commun : les consignes au modèle qui nomment l'établissement, fournies par le module du métier (R-EV5, lot propreté).

Le commun (réservation, transfert) ne connaît aucun mot de métier : il sait seulement QUELLE consigne il faut (une clé de la liste fermée ``CLES``) et la demande ici. Le texte vient du module
du métier, qui s'inscrit au démarrage de chaque processus qui joue des appels (``enregistrer_consignes``, branché par ``restauration/crochets.inscrire``), comme ``socle.enregistrer_metier``
pour la commande. Sans module inscrit (un essai du commun seul), la consigne est la version NEUTRE ci-dessous : même sens, « l'établissement » à la place du nom du métier.

Client « On sera vingt-cinq samedi. » / transfert raté / le modèle reçoit « personne n'est disponible au restaurant… » : le mot vient du module restauration, jamais d'ici.
"""

from __future__ import annotations

from collections.abc import Mapping

from loguru import logger

# La liste fermée : une clé par consigne, chacune lue par un seul endroit du commun (réservation/lire.py ou le transfert raté).
A_FAIRE_DU_TRANSFERT = "a_faire_du_transfert"
A_FAIRE_SANS_PLACE_AVEC_TRANSFERT = "a_faire_sans_place_avec_transfert"
A_FAIRE_SANS_PLACE_SANS_TRANSFERT = "a_faire_sans_place_sans_transfert"
A_FAIRE_AUTRE_HORAIRE_PUIS_TRANSFERT = "a_faire_autre_horaire_puis_transfert"
A_FAIRE_AUTRE_HORAIRE_PUIS_MESSAGE = "a_faire_autre_horaire_puis_message"
A_FAIRE_DE_LA_DEMANDE_A_RAPPELER = "a_faire_de_la_demande_a_rappeler"
ECHEC_TRANSFERT_GRAND_GROUPE = "consigne_echec_transfert_grand_groupe"
ECHEC_TRANSFERT_GRAND_GROUPE_DEJA_DIT = "consigne_echec_transfert_grand_groupe_deja_dit"
ECHEC_TRANSFERT_DEMANDE_NOTEE = "consigne_echec_transfert_demande_notee"
ECHEC_TRANSFERT_DEMANDE_NOTEE_DEJA_DIT = "consigne_echec_transfert_demande_notee_deja_dit"
# Les trois consignes de la porte de la commande (services/commande/porte.py), P5 bis : un fait que le modèle dit avec ses mots, et la demande sur une commande déjà prête.
A_FAIRE_FRAIS_INCONNUS = "a_faire_frais_inconnus"
A_FAIRE_MINIMUM_INCONNU = "a_faire_minimum_inconnu"
A_FAIRE_COMMANDE_PRETE_DEMANDE_NOTEE = "a_faire_commande_prete_demande_notee"

NEUTRES: dict[str, str] = {
    A_FAIRE_DU_TRANSFERT: "dis-lui que pour un groupe de cette taille tu le passes à l'établissement, puis passe-le avec l'outil de transfert ; tu ne réserves rien toi-même avant",
    A_FAIRE_SANS_PLACE_AVEC_TRANSFERT: ("dis-lui qu'il n'y a pas de place pour un groupe de cette taille à cette heure et que tu le passes à l'établissement, "
                                        "puis passe-le avec l'outil de transfert"),
    A_FAIRE_SANS_PLACE_SANS_TRANSFERT: ("dis-lui qu'il n'y a pas de place pour un groupe de cette taille à cette heure, que tu ne peux pas le passer à l'établissement, "
                                        "et propose de laisser un message à l'équipe"),
    A_FAIRE_AUTRE_HORAIRE_PUIS_TRANSFERT: ("dis-lui qu'il n'y a plus de place à cette heure et propose-lui l'horaire libre le plus proche des faits ; "
                                           "s'il refuse, dis-lui que tu le passes à l'établissement, puis passe-le avec l'outil de transfert"),
    A_FAIRE_AUTRE_HORAIRE_PUIS_MESSAGE: ("dis-lui qu'il n'y a plus de place à cette heure et propose-lui l'horaire libre le plus proche des faits ; "
                                         "s'il refuse, dis-lui que tu ne peux pas le passer à l'établissement et propose de laisser un message à l'équipe"),
    A_FAIRE_DE_LA_DEMANDE_A_RAPPELER: ("personne n'est disponible à l'établissement et tu l'as déjà dit à l'appelant : ne le redis pas ; dis-lui que tu notes sa demande et que "
                                       "l'établissement le rappelle ; tu ne réserves rien toi-même"),
    ECHEC_TRANSFERT_GRAND_GROUPE: ("Le transfert n'a pas abouti : personne n'est disponible à l'établissement. Dis-le à l'appelant, puis reprends sa demande avec l'outil de réservation, "
                                   "avec ce qu'il t'a déjà dit, et suis sa consigne ; ne lui promets aucune réservation avant sa réponse."),
    ECHEC_TRANSFERT_GRAND_GROUPE_DEJA_DIT: ("Le transfert n'a pas abouti : personne n'est disponible à l'établissement, et l'appelant en a déjà été informé. Ne le redis pas ; reprends sa demande "
                                            "avec l'outil de réservation, avec ce qu'il t'a déjà dit, et suis sa consigne ; ne lui promets aucune réservation avant sa réponse."),
    ECHEC_TRANSFERT_DEMANDE_NOTEE: ("Le transfert n'a pas abouti : personne n'est disponible à l'établissement. Dis-le à l'appelant ; sa demande est notée et l'établissement en sera prévenu ; "
                                    "ne promets rien de plus (ni heure, ni suite précise)."),
    ECHEC_TRANSFERT_DEMANDE_NOTEE_DEJA_DIT: ("Le transfert n'a pas abouti : personne n'est disponible à l'établissement, et l'appelant en a déjà été informé. Ne le redis pas ; sa demande est notée "
                                             "et l'établissement en sera prévenu ; ne promets rien de plus (ni heure, ni suite précise)."),
    A_FAIRE_FRAIS_INCONNUS: ("dis-lui avec tes mots que les frais de livraison lui seront confirmés par l'établissement (le code dit lui-même la mention des frais dans la phrase du total "
                             "et du rendu de monnaie : ne la redis pas) : ne dis jamais qu'ils sont gratuits ni qu'il n'y en a pas, et ne donne aucun montant de frais"),
    A_FAIRE_MINIMUM_INCONNU: ("si le client te demande le minimum de commande, dis-lui avec tes mots que l'établissement le lui confirmera : ne dis jamais qu'il n'y en a pas, "
                              "et n'en donne aucun montant"),
    A_FAIRE_COMMANDE_PRETE_DEMANDE_NOTEE: ("la commande qu'elle a retrouvée est prête : rien n'est ajouté, changé ni annulé, sa demande est notée pour l'établissement ; "
                                           "dis-lui avec tes mots où elle en est, puis ce que le fait transfert permet ; si elle veut une commande à part, ou dit de laisser, "
                                           "pose garder_la_commande (avec ses articles pour la commande à part)"),
}
CLES = tuple(NEUTRES)

_DU_METIER: dict[str, str] = {}
_AVERTI = False  # l'avertissement « aucun métier inscrit » n'est écrit qu'une fois par processus


def enregistrer_consignes(textes: Mapping[str, str] | None = None) -> None:
    """La SEULE écriture : le module du métier donne ses textes au démarrage (jamais par un effet d'import). Une clé hors de ``CLES`` est refusée, et un texte vide aussi (une inscription
    cassée est une erreur, pas un retour discret au neutre) ; refusée en bloc : rien n'est écrasé. Sans argument : plus aucun métier (le neutre)."""
    inconnues = set(textes or ()) - set(CLES)
    if inconnues:
        raise ValueError(f"Unknown consigne keys: {sorted(inconnues)}")
    vides = sorted(cle for cle, texte in (textes or {}).items() if not (texte or "").strip())
    if vides:
        raise ValueError(f"Empty consigne texts: {vides}")
    _DU_METIER.clear()
    _DU_METIER.update(textes or {})


def consigne(cle: str) -> str:
    """Le texte de la consigne ``cle`` : celui du module du métier s'il en a donné un, sinon le neutre (et, une fois par processus, le journal dit qu'aucun métier n'est inscrit)."""
    global _AVERTI
    if not _DU_METIER and not _AVERTI:
        _AVERTI = True
        logger.warning("consignes_du_metier : aucun métier inscrit dans ce processus, les consignes au modèle sont les textes neutres")
    return _DU_METIER.get(cle) or NEUTRES[cle]
