"""[.mark] Les consignes au modèle de la restauration qui nomment le restaurant : transfert d'un grand groupe, rappel, échec du transfert (R-EV5, lot propreté).

Sorties du mécanisme commun (``reservation/lire.py``, ``actions_communes/transfert.py``, ``commande/porte.py``) : ce vocabulaire est celui du métier. Le commun les demande par clé
(``actions_communes/consignes_du_metier.consigne``) ; ``restauration/crochets.inscrire`` les lui donne au démarrage. Textes inchangés, mot pour mot.
"""

from __future__ import annotations

from api.services.actions_communes import consignes_du_metier as C

# V-7 (remplace RE-5 : plus de refus « groupe trop grand »), puis C7 B9 : la suite d'un grand groupe, la même partout où le moteur la rend (lecture des places, geste de réserver).
TEXTES: dict[str, str] = {
    C.A_FAIRE_DU_TRANSFERT: ("dis-lui que pour un groupe de cette taille tu lui passes le restaurant, puis passe-le avec l'outil de transfert ; "
                             "tu ne réserves rien toi-même avant"),
    C.A_FAIRE_SANS_PLACE_AVEC_TRANSFERT: ("dis-lui qu'il n'y a pas de place pour un groupe de cette taille à cette heure et que tu lui passes le restaurant, "
                                          "puis passe-le avec l'outil de transfert"),
    C.A_FAIRE_SANS_PLACE_SANS_TRANSFERT: ("dis-lui qu'il n'y a pas de place pour un groupe de cette taille à cette heure, que tu ne peux pas lui passer le restaurant, "
                                          "et propose de laisser un message à l'équipe"),
    # V-7 (2), Pierre 03/12 : pas de place à l'heure demandée : l'horaire libre le plus proche est proposé d'abord ; le transfert seulement si le client refuse.
    C.A_FAIRE_AUTRE_HORAIRE_PUIS_TRANSFERT: ("dis-lui qu'il n'y a plus de place à cette heure et propose-lui l'horaire libre le plus proche des faits ; "
                                             "s'il refuse, dis-lui que tu lui passes le restaurant, puis passe-le avec l'outil de transfert"),
    C.A_FAIRE_AUTRE_HORAIRE_PUIS_MESSAGE: ("dis-lui qu'il n'y a plus de place à cette heure et propose-lui l'horaire libre le plus proche des faits ; "
                                           "s'il refuse, dis-lui que tu ne peux pas lui passer le restaurant et propose de laisser un message à l'équipe"),
    # Après un transfert d'abord raté, la réservation ne peut pas se prendre : la demande à rappeler est écrite et c'est elle que le modèle dit. L'échec a déjà été dit par la consigne
    # de l'outil de transfert : il n'est pas redit.
    C.A_FAIRE_DE_LA_DEMANDE_A_RAPPELER: ("personne n'est disponible au restaurant et tu l'as déjà dit à l'appelant : ne le redis pas ; dis-lui que tu notes sa demande et que le restaurant "
                                         "le rappelle ; tu ne réserves rien toi-même"),
    # V-7 (audit, 03/12 (a)) : ce que le modèle entend quand le transfert d'un grand groupe n'a pas abouti : UNE consigne, jamais « prends la demande pour un rappel » ; l'outil de
    # réservation dit la suite. Second audit V-7 (3) : la variante « déjà dit » ne redit pas l'échec (la phrase réglable « le transfert échoue » l'a dit).
    C.ECHEC_TRANSFERT_GRAND_GROUPE: (
        "Le transfert n'a pas abouti : personne n'est disponible au restaurant. Dis-le à l'appelant, puis reprends sa demande avec l'outil de réservation, avec ce qu'il t'a déjà dit, "
        "et suis sa consigne ; ne lui promets aucune réservation avant sa réponse."
    ),
    C.ECHEC_TRANSFERT_GRAND_GROUPE_DEJA_DIT: (
        "Le transfert n'a pas abouti : personne n'est disponible au restaurant, et l'appelant en a déjà été informé. Ne le redis pas ; reprends sa demande avec l'outil de réservation, "
        "avec ce qu'il t'a déjà dit, et suis sa consigne ; ne lui promets aucune réservation avant sa réponse."
    ),
    # DS-4 (P7) : le renvoi raté pour une demande NON RÉGLÉE déjà notée : le restaurant est alerté à la fin de l'appel ; ni demande à rappeler en plus, ni promesse de rappel.
    C.ECHEC_TRANSFERT_DEMANDE_NOTEE: (
        "Le transfert n'a pas abouti : personne n'est disponible au restaurant. Dis-le à l'appelant ; sa demande est notée et le restaurant en sera prévenu ; ne promets rien de plus (ni heure, ni suite précise)."
    ),
    C.ECHEC_TRANSFERT_DEMANDE_NOTEE_DEJA_DIT: (
        "Le transfert n'a pas abouti : personne n'est disponible au restaurant, et l'appelant en a déjà été informé. Ne le redis pas ; sa demande est notée et le restaurant en sera prévenu ; ne promets rien de plus (ni heure, ni suite précise)."
    ),
    # P5 bis : les trois consignes de la porte de la commande (``commande/porte.py``), un fait que le modèle dit avec ses mots, et la demande sur une commande prête.
    C.A_FAIRE_FRAIS_INCONNUS: (
        "dis-lui avec tes mots que les frais de livraison lui seront confirmés par le restaurant (le code dit lui-même la mention des frais dans la phrase du total et du rendu de monnaie : ne la redis pas) : ne dis jamais qu'ils sont gratuits ni qu'il n'y en a pas, et ne donne aucun montant de frais"
    ),
    C.A_FAIRE_MINIMUM_INCONNU: (
        "si le client te demande le minimum de commande, dis-lui avec tes mots que le restaurant le lui confirmera : ne dis jamais qu'il n'y en a pas, et n'en donne aucun montant"
    ),
    C.A_FAIRE_COMMANDE_PRETE_DEMANDE_NOTEE: (
        "la commande qu'elle a retrouvée est prête : rien n'est ajouté, changé ni annulé, sa demande est notée pour le restaurant ; dis-lui avec tes mots où elle en est, puis ce que le fait transfert permet ; si elle veut une commande à part, ou dit de laisser, pose garder_la_commande (avec ses articles pour la commande à part)"
    ),
}
