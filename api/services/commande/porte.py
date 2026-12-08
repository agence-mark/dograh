"""[.mark] La porte d'entrée de la commande (chantier Partie 1) : ce que le connecteur ``commande`` exécute.

- ``lire`` (lot 2, E16) : la lecture, qui n'écrit jamais rien (``services/commande/lire.py``) ;
- ``fiche`` : la fiche à cases, exécutée case par case dans l'ordre du banc (lot 3, ``executer_la_fiche``).

La source (le catalogue) est ouverte une fois par appel d'outil, comme avant ; une panne du catalogue ne lève pas : ``INDISPONIBLE`` au journal (R1).
"""

from __future__ import annotations

import asyncio
import copy
import time
from collections.abc import Iterable
from dataclasses import dataclass, field, is_dataclass, replace
from types import SimpleNamespace
from typing import Any

from loguru import logger

from api.db.bases_clients.recherche_liste_moteur import norme_de_recherche
from api.db.bases_clients.horloge import horloge
from api.db.bases_clients.restauration_commun import PANNES_DE_BASE
from api.schemas.apres_appel import numero_e164
from api.schemas.workflow_configurations import DEFAULT_COMMANDE_FOIS_AVANT_LA_SORTIE
from api.services.actions_communes import issues as ISSUES
from api.services.actions_communes import phrases_d_information as INFO
from api.services.actions_communes import conversation as CONV
from api.services.actions_communes.moyens_de_paiement import MOYEN_DE_BASE_SELON_LA_FICHE
from api.services.commande.moteur.enregistrement import CLE_NUMERO_PROPOSE
from api.services.commande.moteur.reglement import numero_retenu
from api.services.actions_communes import barrieres as B
from api.services.actions_communes import consignes as C
from api.services.actions_communes import consignes_du_metier as CM
from api.services.actions_communes import du as DU
from api.services.actions_communes import journal_du_dit as J
from api.services.actions_communes import porte_commune as PC
from api.services.actions_communes.arguments import en_json
from api.services.actions_communes.cases_liees import cases_ecartees
from api.services.actions_communes.enveloppe import QUESTIONS_DITES_PAR_LE_CODE, Enveloppe
from api.services.actions_communes import parole as PAROLE
from api.services.actions_communes.parole import CLE_TEXTES_DU_CODE  # lot 7 : la même clé pour la commande et la réservation
from api.services.actions_communes.idempotence import case_deja_faite, cle_d_idempotence, cle_de_la_case, deja_executee, noter_les_cases, oublier_la_cle
from api.services.actions_communes.plafonds import plafond_d_operations
from api.services.actions_communes.repli import STATUTS_QUI_REFUSENT, poser_le_fait_bloquant, statut_qui_refuse
from api.services.actions_communes.resultat import avec_le_fait_du_numero_affiche, phrase_du_code
from api.services.actions_communes.types import ConsigneLivreur
from api.services.actions_communes.forme import valeur_dite_par_elle
from api.services.apres_appel.rappels import CLE_RAPPEL, ORIGINE_COMMANDE
from api.services.actions_communes.transfert import transfert_de_l_appel as _transfert_de_l_appel  # V-7 : la même règle pour la réservation (une seule porte du transfert)
from api.services.commande import contrat, etat_pour_le_modele, moteur
from api.services.commande.note import reunir_les_allergies
from api.services.commande.moteur.socle import prealable_du_metier
from api.services.commande.moteur.socle import CLE_STATUT_LU
from api.services.commande.moteur.changement import CLE_HEURE_REVENUE, CLE_NUMERO_REFUSE, noter_l_allergie_de_la_ligne_retiree, reprendre_la_commande_visee
from api.services.commande.moteur.lecture import CLE_NUMERO_RETROUVE
from api.services.commande.briques import formule_a_etapes, ligne_de_formule_limitee
from api.services.commande.briques import formule as FO
from api.services.commande import etape as ETAPE
from api.services.mots_dits import montant_en_lettres
from api.services.phrases.catalogue import CONFIRMATION_REGLEE, NUMERO_DE_COMMANDE_CHANGE, RENDU_DE_MONNAIE, TOTAL_APRES_CHANGEMENT, TOTAL_APRES_CORRECTION
from api.services.commande import panier as P
from api.services.actions_communes import registre_des_questions as RC
from api.services.commande import registre as RQ
from api.services.commande import source as registre_des_sources
from api.services.commande.lire import lire
from api.services.commande.phrases_du_manque import Manque
from api.services.commande.phrases_du_manque import valeur_du_manque
from api.services.commande.reglages import reglages_de_la_commande
from api.services.commande.resultat import (
    Resultat,
    phrase_du_numero_retenu,
    question_apres_enregistrement,
    question_du_numero_dicte,
)
from api.services.commande.source import Source
from api.services.integrations.connectors.outil import nom_vu
from api.services.restauration.mesures import mesures as mesures_du_module

RELECTURE_PAS_ENTENDUE = "relecture_pas_entendue"  # fait : le « oui » ne vaut pas accord, la relecture reste posée (lu par ``registre._ferme``)
SOURCE_DE_L_OUTIL = "source"  # clé du réglage de l'outil qui nomme sa source ; vide : ``classeur`` (reprise de ``action.py``)


def ouvrir_la_source(ctx: Any):
    """La source de l'outil (son réglage ``source``, à défaut le classeur) ouverte pour UN geste, avec les réglages de recherche de l'agent : lue par la
    porte de la commande et par celle du service (``porte_du_service``, qui n'importe pas la restauration)."""
    from api.services.restauration.carte_et_allergenes.recherche_reglages import reglages_de_la_recherche

    return registre_des_sources.ouvrir((ctx.reglages or {}).get(SOURCE_DE_L_OUTIL), ctx, reglages_de_recherche=reglages_de_la_recherche(ctx.configurations))


def regles_de_la_commande(ctx: Any):
    regles = reglages_de_la_commande(ctx.configurations)
    if regles is not None and is_dataclass(regles):
        regles = replace(regles, question_apres_enregistrement=question_apres_enregistrement(ctx),
                         question_numero_dicte=question_du_numero_dicte(ctx))
    return regles


async def regles_avec_le_site(regles: Any, source: Any) -> Any:
    """DC-2, RE-9 (clôture lot 3, écart 9) : les chiffres du métier réglés par le restaurant (``quantite_max``, ``nombre_de_propositions``) posés sur les règles de l'appel. UNE lecture
    par geste (la ligne de réglage est gardée pour l'appel, jamais une requête par article). Une source sans site (``reglages_du_metier`` absent : un catalogue d'essai) laisse les règles telles quelles."""
    lire = getattr(source, "reglages_du_metier", None)
    if regles is None or lire is None or not is_dataclass(regles):
        return regles
    return replace(regles, **await lire())


# --------------------------------------------------------------------------- la fiche de la commande (lot 3)

# L'ordre d'exécution des cases (``banc-b5/contrat_b5.py`` ``fiche_vers_items``, aux noms de la version finale ; vérifié contre le guichet de
# ``banc-b13/commande_b13.py`` ``executer_fiche``) : vider et annuler, réponse, retraits, changements, ajouts, informations, c'est tout.
ORDRE_DES_CASES = (
    "vider_le_panier", "annuler_la_commande", contrat.CASE_RETROUVER, "annuler_une_commande_enregistree", contrat.CASE_GARDER,
    # L4-6 (geste 12) : ``presse`` avant la réponse : « non non, juste ça » coupe la vente dans le même tour (la fin n'en pose plus)
    contrat.CASE_PRESSE, "reponse", "retirer_article", "changer_quantite", "ajouter",
    "mode_de_retrait", "adresse", "commune", "consigne_livreur", "heure", *contrat.CASES_DE_FIN, "note_generale", contrat.CASE_ALLERGIE,  # les cases de fin viennent du contrat, dans son ordre
    "code_de_remise", "reduction_annoncee", "c_est_tout",
)
INFORMATIONS = ORDRE_DES_CASES[ORDRE_DES_CASES.index("mode_de_retrait"):ORDRE_DES_CASES.index("c_est_tout")]
METIER_DU_FAIT_BLOQUANT = "commande"  # la case du fait bloquant de la fiche est partagée avec la réservation : chaque porte n'écrit et ne retire que la sienne
CLE_DES_PAROLES = "paroles_de_la_personne"
CLE_DIT_PAR_LE_CODE = "dit_par_le_code"
TYPES_DE_QUESTION = {"CHOIX_OBLIGATOIRE": "variante", "AMBIGU": "ambiguite"}
MANQUES_DE_QUESTION = {"relecture": "relecture", "vente_en_plus": "proposition", "heure_proposee": "heure_proposee",  # aparté d'Evan (20/11)
                       "confirmer_numero": "numero_affiche", "confirmer_numero_dicte": RQ.TYPE_DU_NUMERO_DICTE}  # DC10  # C7 (lot 19 bis) : le numéro qui s'affiche est une question numérotée, sa réponse la cite
MANQUES_REFUSES_DE_QUESTION = {"heure_voulue": "heure_proposee"}  # lot 7b, ligne 12 : une heure refusée reste un manque, donc la question qui passe avant la relecture (``registre.ORDRE``)
# Lot 6, élément 1 (b) (B7 point 2, K4 du banc ``contrat_b4.texte_du_code``) : ce que le code dit lui-même, mot pour mot, au retour de la fiche ;
# rangé dans la fiche de l'appel pour la couche de parole, JAMAIS dans le retour montré au modèle (B10 point 4).
#   avant   : le récapitulatif, la confirmation de l'enregistrement : dit, et le tour s'arrête là ;
#   suffixe : une phrase réglée (le total de la relecture, le rendu, M108) : dite juste après la phrase du modèle (C6) ; plus aucun prix (C6 n° 11 : des faits que le modèle dit).
STATUT_MINIMUM = "MINIMUM_NON_ATTEINT"
A_FAIRE_DU_MINIMUM = "dis-lui avec tes mots le minimum de la livraison et ce qui manque (faits.minimum_de_la_commande), puis demande-lui ce qu'elle veut faire"
A_FAIRE_DE_L_HEURE = "demande-lui avec tes mots ce qui manque de l'heure voulue (faits.heure_a_dire : le jour et l'heure, ou l'heure de la réouverture)"
A_FAIRE_DU_PRIX_AU_POIDS = ("dis-lui avec tes mots le poids de la ligne au poids (faits.prix_au_poids), sans son prix : tu le dis seulement si elle le demande ; "
                           "s'il y a un arrondi (arrondi_a), dis-le et demande-lui si ça lui va")  # C6 n° 11 (QTE1), décision d'Evan 30/11 : le prix sur demande
A_FAIRE_DE_LA_REMISE = "dis-lui avec tes mots la remise que son code lui donne, avec son montant (faits.remises_a_dire)"  # C6 n° 11 (OFF3)
A_FAIRE_DE_LA_REGLE = "dis-lui avec tes mots la règle de la ligne ou de l'article (faits.regle_de_la_ligne, faits.regles_a_dire)"
A_FAIRE_DES_REFUS_A_DIRE = "dis-lui avec tes mots les refus de la fiche, avec leurs chiffres et leurs lieux (faits.refus_de_la_fiche)"
A_FAIRE_DE_QUELLE_COMMANDE = ("plusieurs commandes de ce numéro (leurs numéros, heures et contenus sont dans les faits du retour) : demande-lui laquelle avec tes mots, puis refais la case "
                              "retrouver_une_commande_enregistree avec ce qu'elle dit (le numéro de commande, ou un article dit par elle) ; rien n'est changé avant")
A_FAIRE_DE_L_ANNULATION_DU_PANIER = ("le panier a des lignes (le fait lignes de ce refus) : rien n'est annulé, vidé ni changé par cette fiche ; demande-lui avec tes mots si c'est bien la commande en cours qu'elle veut annuler ou vider ; "
                                     "sa confirmation, tu repasses la même fiche avec confirme")
A_FAIRE_DE_L_ANNULATION = "demande-lui avec tes mots si elle est sûre de vouloir annuler sa commande, en disant le montant (faits.annulation_a_confirmer) ; rien n'est annulé avant son « oui »"
A_FAIRE_DE_LA_COMMANDE_PERDUE = ("sa commande n'a pas été confirmée par la cuisine : dis-le-lui, et propose-lui de laisser un message à l'équipe pour qu'elle la rappelle ; "
                                 "si elle dit oui, laisser_un_message avec l'objet")
A_FAIRE_DE_LA_RELECTURE = (  # C6 : le modèle relit avec ses mots ; le numéro noté (n° 10), le total et la question sont dits par le code juste après sa phrase
    "relis-lui sa commande avec tes mots d'après les faits du retour (les articles, le mode, l'heure, les offerts, ou seulement ce qui a changé), sans le total, sans numéro de téléphone et sans question : "
    "le code dit le numéro noté s'il y en a un, le total, et pose la question juste après ta phrase"
)
# Appel d'essai 666 (07/12) : la question du numéro qui s'affiche arrivait sans consigne (type seul) : le modèle demandait de dicter le numéro et classait
# « celui d'où j'appelle » en « autre ». Une consigne au modèle, jamais le numéro lui-même (M110).
A_FAIRE_DU_NUMERO_AFFICHE = (
    "propose-lui avec tes mots de garder pour sa commande le numéro d'où elle appelle, sans dire ce numéro ; « oui », « celui-là » ou « celui d'où j'appelle » : "
    "reponse accepte ; elle n'en veut pas : reponse refuse ; elle dit un autre numéro : reponse autre, et ce numéro dans la case telephone"
)
A_FAIRE_DE_LA_CONFIRMATION = (  # C6 n° 5 et 10 : le modèle confirme avec ses mots ; le numéro noté, le rendu de monnaie et la question sont dits par le code après sa phrase
    "dis-lui avec tes mots que sa commande est enregistrée et quand elle sera prête ou livrée (l'heure quand_dit et le délai delai_minutes du résultat, avec « environ » quand le délai "
    "est donné : une estimation, jamais une promesse), sans prix, sans numéro de téléphone et sans question : "
    "le code dit le numéro noté s'il y en a un, le rendu de monnaie et la question juste après ta phrase"
)
# Faible 3 de l'audit 1 de L4-5 (coordinateur 04/12 22 h 58 ; V-6) : sans heure (aucun ``quand_dit``), la confirmation ne demande pas de dire quand elle sera prête ;
# ce qui se dit de l'heure est la consigne du fait ``delai_renseigne`` faux (``CONSIGNE_DELAI_INCONNU``)
A_FAIRE_DE_LA_CONFIRMATION_SANS_HEURE = (
    "dis-lui avec tes mots que sa commande est enregistrée, sans prix, sans numéro de téléphone et sans question : "
    "le code dit le numéro noté s'il y en a un, le rendu de monnaie et la question juste après ta phrase"
)
# Faible L4-5 (audit 2) : une commande changée vers un mode sans chiffre, sans question « c'est bon ? » née dans ce tour : elle est CHANGÉE, pas « enregistrée » (la consigne de la première confirmation)
A_FAIRE_DU_CHANGEMENT_SANS_HEURE = (
    "dis-lui avec tes mots que sa commande est changée, sans prix, sans numéro de téléphone et sans question : "
    "le code dit le numéro noté s'il y en a un, le rendu de monnaie et la question juste après ta phrase"
)
# Décision du coordinateur 06/12 (point 3) : une commande changée AVEC heure, sans question née dans ce tour, est CHANGÉE aussi (comme sans heure) ; l'heure reste dite
A_FAIRE_DE_L_HEURE_CHANGEE = (
    "dis-lui avec tes mots que sa commande est changée et quand elle sera prête ou livrée (l'heure quand_dit et le délai delai_minutes du résultat, avec « environ » quand le délai "
    "est donné : une estimation, jamais une promesse), sans prix, sans numéro de téléphone et sans question : "
    "le code dit le numéro noté s'il y en a un, le rendu de monnaie et la question juste après ta phrase"
)
A_FAIRE_DU_CHANGEMENT = (  # C6 n° 6 : le modèle dit que la commande enregistrée est changée ; le nouveau total et la question sont dits par le code juste après sa phrase
    "dis-lui avec tes mots que sa commande est changée, sans prix et sans question : le code dit le nouveau total et la question juste après ta phrase"
)
# CMD-11 (second audit, coordinateur 03/12 13 h 12) : le changement est déjà écrit et la question « c'est bon ? » attend. Quand le total change (ou le numéro), le code dit le nouveau
# total et la question après la phrase du modèle (``A_FAIRE_DU_CHANGEMENT``, motif ``total_apres_correction``) ; sinon (RC3 : rien de ce qui se dit n'a changé, ou l'heure seule) aucune
# phrase réglée de la liste fermée ne porte « c'est bon ? » sans total : le modèle pose la question, sans prix (question R-G rendue au coordinateur).
A_FAIRE_DU_CHANGEMENT_A_RELIRE = "dis-lui avec tes mots que sa commande est changée, sans prix, puis demande-lui si c'est bon : si elle dit non, la commande reste comme avant"
A_FAIRE_DE_L_HEURE_CHANGEE_A_RELIRE = (
    "dis-lui avec tes mots que sa commande est changée et quand elle sera prête ou livrée (quand_dit du résultat, à dire tel quel), sans prix et sans numéro de téléphone, "
    "puis demande-lui si c'est bon : si elle dit non, la commande reste comme avant")
A_FAIRE_DE_LA_QUESTION_DU_CHANGEMENT = (  # Q-N4 : la question du changement reposée, par le modèle, avec ses mots
    "demande-lui avec tes mots si sa commande changée lui convient, sans prix : si elle dit non, la commande reste comme avant")
A_FAIRE_DE_LA_QUESTION_DU_TOTAL_CHANGE = (  # F7 (coordinateur 04/12 02 h 14) : reposée après un changement du total, le modèle la pose avec ses mots et dit le nouveau total (exigé)
    "demande-lui avec tes mots si sa commande changée lui convient, en disant son nouveau total (faits.changement_a_confirmer.total) : si elle dit non, la commande reste comme avant")
A_FAIRE_DE_LA_QUESTION_DE_L_HEURE_CHANGEE = (  # F7 : reposée après un changement de l'heure, elle redit l'heure, comme au tour du changement
    "demande-lui avec tes mots si sa commande changée lui convient, en disant quand elle sera prête ou livrée (faits.changement_a_confirmer.quand_dit, à dire tel quel), sans prix : "
    "si elle dit non, la commande reste comme avant")
# F7 : ce qui a rendu la question du changement ENTENDUE au tour de sa naissance (la phrase réglée du code qui la pose, ou les valeurs exigées de la phrase du modèle), gardé à la question
# du registre ; reposée (Q-N4), elle se dit avec les mêmes valeurs : le client accepte un total ou une heure entendus
CLE_CE_QUI_S_ENTEND = "ce_qui_s_entend"
# F10 (G15+G24, déjà avant E18) : la commande enregistrée passe en livraison sans adresse : rien ne change, l'adresse se demande
A_FAIRE_DE_L_ADRESSE_DU_CHANGEMENT = "demande-lui avec tes mots l'adresse de la livraison (le numéro, la rue et la commune) : sa commande ne change pas avant"
A_SANS_LE_NUMERO_DE_COMMANDE = "sans numéro de commande : le code dit le nouveau numéro juste après ta phrase"  # 8b-2 : le numéro change, il n'est entendu qu'une fois
A_FAIRE_AVANT_LE_NUMERO_DICTE = (  # C6 n° 12 : DC10, le modèle dit ce que la fiche a fait ; la relecture du numéro dicté et sa question sont dites par le code après sa phrase
    "dis-lui avec tes mots ce que sa fiche a fait, sans numéro de téléphone et sans question : le code relit le numéro dicté et pose la question juste après ta phrase"
)
A_FAIRE_DE_L_ANNULATION_FAITE = "dis-lui avec tes mots que sa commande est annulée, sans prix"  # C6 n° 7 : DC4, second temps
A_FAIRE_DE_L_ANNULATION_EN_COURS = "dis-lui avec tes mots que la commande n'est pas passée : rien n'est enregistré"  # C6 n° 7 : la commande en cours annulée

class _FaitsDuModele(dict):
    """P5 bis (R-EV5) : ``A_FAIRE_DES_FAITS`` dont deux consignes nomment l'établissement : elles se lisent AU MOMENT de la demande dans ``consignes_du_metier`` (le module du métier les y inscrit
    au démarrage, après l'import de ce fichier). Le texte rangé dans le dictionnaire est le neutre ; ``[]`` rend celui du métier. Les autres faits restent des textes fixes."""

    _DU_METIER = {"frais_inconnus": CM.A_FAIRE_FRAIS_INCONNUS, "minimum_inconnu": CM.A_FAIRE_MINIMUM_INCONNU}

    def __getitem__(self, fait: str) -> str:
        cle = self._DU_METIER.get(fait)
        return CM.consigne(cle) if cle else super().__getitem__(fait)

    def get(self, fait: str, defaut: Any = None) -> Any:
        return self[fait] if fait in self else defaut

    def values(self):  # noqa: D102 -- les lectures en bloc passent aussi par ``__getitem__`` : jamais le neutre rangé
        return [self[fait] for fait in self]

    def items(self):  # noqa: D102
        return [(fait, self[fait]) for fait in self]

    def __iter__(self):  # force ``dict(...)`` à passer par ``keys()`` et ``__getitem__`` (sinon CPython copie le stockage brut)
        return super().__iter__()


A_FAIRE_DES_FAITS = _FaitsDuModele({  # second audit de Pierre (point 14) : un fait de 10B-c que le modèle dit avec ses mots ; le code ne dit rien lui-même
    "annulation_retiree": "dis-lui avec tes mots que sa commande est gardée : l'annulation est retirée",
    "annulation_deja_demandee": "dis-lui avec tes mots que l'annulation de cette commande a déjà été demandée : rien de plus à faire de sa part",
    "remise_ne_s_applique_plus": "dis-lui avec tes mots que la remise citée ne s'applique plus à sa commande changée ; le nouveau total est dit par le code",
    "heure_annoncee_passee": "dis-lui avec tes mots que l'heure annoncée pour sa commande est déjà passée",  # coordinateur 03/12 23 h 05 bis : le fait seul, sans question
    "frais_inconnus": CM.NEUTRES[CM.A_FAIRE_FRAIS_INCONNUS],
    "minimum_inconnu": CM.NEUTRES[CM.A_FAIRE_MINIMUM_INCONNU],
    # V-6 (Evan, 02/12 ; remplace DC-1 ``heure_sans_le_delai`` et I2 ``heure_sans_le_trajet``) : le chiffre est vide, la commande est prise sans heure ; dit quand le fait est FAUX
    "delai_renseigne": INFO.CONSIGNE_DELAI_INCONNU,
    "changement_annule": "dis-lui avec tes mots que le changement est annulé : sa commande reste comme avant",
    # 23 h 05 bis : le fait seul ; Q-N10 (a), Pierre 04/12 22 h 58 : en citant les plats gardés (F16), avec ses mots
    "version_d_avant_reste": "dis-lui avec tes mots que sa commande reste comme avant (la version d'avant est gardée), en citant les plats gardés (faits.articles_gardes), sans prix",
    CLE_HEURE_REVENUE: "dis-lui avec tes mots quand sa commande sera prête ou livrée, comme avant (faits.heure_revenue, à dire tel quel)",  # F13 (Q-N6) : l'heure qui revient au « non »
    "version_d_avant_non_remise": "dis-lui avec tes mots que la commande d'avant n'a pas pu être remise : la version changée reste",  # 23 h 05 bis : le fait seul
    "commande_rechargee": "dis-lui avec tes mots que sa commande ne peut plus être rechargée : ne dis pas qu'elle peut encore changer",
})
# Coordinateur 03/12 23 h 05 bis (4e refus du juge E18 : on simplifie) : ces faits disent seulement le fait ; la seule question du tour est celle de l'outil (« c'est bon ? »,
# la confirmation, la taille…), sinon le modèle enchaîne avec ses mots (Q-N4)
# Coordinateur 03/12 22 h 58 : ce que le « non » a fait se dit AVANT ce que la même fiche change ensuite (« Je garde votre margherita… et j'ajoute une regina, 24,70 €, c'est bon ? »)
FAITS_DITS_D_ABORD = ("version_d_avant_reste", CLE_HEURE_REVENUE, "version_d_avant_non_remise")
FAITS_DITS_QUAND_FAUX = frozenset({"commande_rechargee", "delai_renseigne"})  # leur fait est « faux » : la commande n'a pas pu être rechargée ; le délai est vide (V-6)
A_FAIRE_DE_LA_QUESTION = "puis pose la question, dans une même phrase naturelle"  # la question née dans ce tour se pose quel que soit le refus dit avant


def _seuil_de_sortie(ctx: Any) -> int:
    """M6 : le nombre de fois avant la sortie, réglé par le restaurant (les réglages de la commande de l'appel) ; sans réglages : le défaut du schéma."""
    return getattr(getattr(ctx, "regles", None), "fois_avant_la_sortie", None) or DEFAULT_COMMANDE_FOIS_AVANT_LA_SORTIE


def _consigne_du_journal(etape: str) -> tuple[int, str]:
    """La consigne que le journal de ce qui est dit donne pour un refus redit (l'issue, puis la sortie), avec son rang ; ``(RESTE, "")`` quand il n'en donne pas."""
    return (C.SORTIE if etape == J.SORTIE else C.ISSUE, J.consigne(etape) or "")


def faits_du_minimum(p: dict[str, Any]) -> dict[str, Any] | None:
    """Les faits du minimum de la livraison : ``{commune, minimum, manque}`` (centimes) et les mêmes montants en lettres (``minimum_dit``, ``manque_dit`` : F3, C7, la copie du modèle
    retire les centimes), lus dans l'ÉTAT du panier à la fin de la fiche (minimum de sa zone et chiffrage retenus,
    ``etat_pour_le_modele.retenir``), pas dans la dernière opération (une proposition peut la suivre). ``None`` : pas en livraison, pas de lignes, minimum atteint ou inconnu."""
    from api.services.commande.etat_pour_le_modele import CLE_CONNU, _commune, cle_du_chiffrage

    if p.get("mode") != "livraison" or not p.get("zone") or not p.get("lignes") or p.get("enregistree") or p.get("annulee"):
        return None
    connu = p.get(CLE_CONNU) or {}
    zone_id = (p.get("zone") or {}).get("id")
    minimum = (connu.get("minimums") or {}).get(str(zone_id))
    chiffrage = connu.get("chiffrage") or {}
    commune = _commune(p)
    if not minimum or not commune or chiffrage.get("cle") != cle_du_chiffrage(p.get("mode"), P.pour_le_chiffrage(p), zone_id):
        return None
    sous_total = chiffrage.get("sous_total")
    if not isinstance(sous_total, int) or sous_total >= int(minimum):
        return None
    manque = int(minimum) - sous_total
    return {"commune": commune, "minimum": int(minimum), "manque": manque, "minimum_dit": montant_en_lettres(int(minimum)), "manque_dit": montant_en_lettres(manque)}


def poser_le_minimum(ctx: Any, p: dict[str, Any], retour: dict[str, Any]) -> DU.Du | None:
    """Après la fiche et ce que la source a retenu : sous le minimum de la zone, le retour porte les faits du minimum (``minimum_de_la_commande``) et le modèle les dit avec ses mots ;
    rend l'élément de ``Du`` (ce que le modèle doit dire). ⛔ Ne lève jamais."""
    try:
        faits = faits_du_minimum(p)
        if not faits or not isinstance(getattr(ctx, "fiche", None), dict) or not isinstance(retour.get("faits"), dict):
            return None
        # B3 (M5, H6 : le minimum dit trois fois) : le journal de ce qui est dit ; la clé est le fait (un autre montant manquant est un autre fait).
        # Le minimum reste vrai d'une fiche à l'autre : déjà dit, il ne se redit pas ; seule « c'est tout » refusée par lui compte comme un échec
        cle = f"minimum {faits['commune']} {faits['minimum']} {faits['manque']}"
        bute = any(isinstance(r, dict) and r.get("statut_du_module") == STATUT_MINIMUM for r in retour.get("resultats") or [])
        if J.deja_dit(p, cle) and not bute:
            return None
        etape = J.fait_redit(p, cle, ctx.fiche.get(contrat.CLE_DU_TOUR), _seuil_de_sortie(ctx))
        if etape == J.DEJA_DANS_CE_TOUR:
            return None
        if etape != J.PREMIERE:
            return DU.Du(consignes=(_consigne_du_journal(etape),))
        retour["faits"]["minimum_de_la_commande"] = faits
        return DU.Du(consignes=((C.REFUS_A_DIRE, A_FAIRE_DU_MINIMUM),))
    except Exception:  # noqa: BLE001
        logger.exception("[.mark] commande : les faits du minimum n'ont pas pu être posés")
    return None


def fait_de_la_confirmation(dernier: Resultat) -> dict[str, Any]:
    """Ce que dit la confirmation d'une commande enregistrée, en faits : livrée ou prête (M121 : une livraison dit son arrivée) et l'heure (``quand_dit``) ; le journal la garde pour savoir
    si un changement redit quelque chose (RC3), jamais une phrase."""
    faits = dernier.faits or {}
    return {"fait": "enregistree", "livree": faits.get("mode") == "livraison", "quand_dit": faits.get("quand_dit")}


def _textes_de_la_confirmation(p: dict[str, Any], dernier: Resultat, question_apres: str | None, phrase_du_rendu: str | None, phrase_du_numero: str | None = None,
                               phrase_de_confirmation: str | None = None) -> dict[str, Any]:
    """C6 n° 5 (décision d'Evan 25/11 9 h 30 ; P4) : la confirmation est dite par le MODÈLE, l'heure exigée de sa phrase (``chiffres_exiges``) ; le code dit ensuite, dans cet ordre, le rendu
    de monnaie (motif réglé) puis la question M108, seulement si aucune question n'attend ; C6 n° 10 : un numéro dicté et retenu dans ce geste (``phrase_du_numero``) passe avant le rendu (sinon le modèle la pose). ``fait_accompli`` : les faits de la confirmation
    (``fait_de_la_confirmation``), gardés au journal du dit seulement (jamais dits à la voix, même relance ratée : reprise R1 de C6). PE-2 (Q4) : ``confirmation_reglee`` est la phrase réglée de
    secours « C'est enregistré. » : la table la garde à part de ``suffixe`` et ne la dit que si la relance du modèle échoue, avant la suite ; jamais quand le modèle a parlé."""
    apres = (question_apres or "").strip() if CONV.question_de(p) is None else ""
    quand = (dernier.faits or {}).get("quand_dit")
    return {"suffixe": " ".join(x for x in (phrase_du_numero, phrase_du_rendu, apres) if x), "chiffres_exiges": {"quand": str(quand)} if quand else {},
            "fait_accompli": fait_de_la_confirmation(dernier), "a_faire": A_FAIRE_DE_LA_CONFIRMATION if quand else A_FAIRE_DE_LA_CONFIRMATION_SANS_HEURE,
            "confirmation_reglee": phrase_de_confirmation or ""}


def _textes_du_changement(p: dict[str, Any], question_apres: str | None, phrase_du_changement: str | None, montant: bool) -> dict[str, Any]:
    """C6 n° 6 (décision d'Evan 25/11 9 h 30) : la commande enregistrée est changée ; le MODÈLE le dit, le code dit ensuite le nouveau total (motif réglé ``total_apres_changement``, quand
    le total a changé : ``montant``) puis la question M108, seulement si aucune question n'attend. ``fait_accompli`` : le nouveau total en faits, gardé au journal du dit seulement (jamais dit à la voix : reprise R1 de C6)."""
    apres = (question_apres or "").strip() if CONV.question_de(p) is None else ""
    total = (p.get("enregistree") or {}).get("total") if montant else None
    return {"suffixe": " ".join(x for x in ((phrase_du_changement if montant else None), apres) if x), "chiffres_exiges": {},
            "fait_accompli": {"fait": "changee", "total": total}, "a_faire": A_FAIRE_DU_CHANGEMENT}


def _a_relire(textes: dict[str, Any], relu: bool, a_faire: str) -> dict[str, Any]:
    """CMD-11 : un changement sans nouveau total à dire (RC3, ou l'heure seule) dont la question « c'est bon ? » naît dans ce tour : aucune phrase réglée ne la porte sans total, le
    modèle la pose (``a_faire``), le reste de ce que le code dit (l'heure exigée, le numéro) ne change pas."""
    return {**textes, "a_faire": a_faire} if relu else textes


def _avec_le_nouveau_numero(textes: dict[str, Any], phrase_du_numero_de_commande: str | None) -> dict[str, Any]:
    """Reprise R1 de 8b-1b : le numéro de commande a changé avec le changement (son préfixe suit le mode) ; sa phrase réglée passe en tête de la suite du code, après la phrase du modèle."""
    if not phrase_du_numero_de_commande:
        return textes
    return {**textes, "suffixe": " ".join(x for x in (phrase_du_numero_de_commande, textes.get("suffixe")) if x), "a_faire_du_numero": A_SANS_LE_NUMERO_DE_COMMANDE}  # une consigne de plus, jamais collée à l'autre


def _avec_l_adresse(textes: dict[str, Any], dernier: Resultat) -> dict[str, Any]:
    """Lot 8b-1b (E-2) : l'adresse d'une commande enregistrée a changé : elle entre dans les faits du changement et le modèle doit la dire (``chiffres_exiges`` ; sa voie,
    « 3 rue de Paris ») ; aucun nouvel accord n'est demandé."""
    adresse = (dernier.faits or {}).get("adresse")
    if not adresse:
        return textes
    return {**textes, "fait_accompli": {**(textes.get("fait_accompli") or {}), "adresse": adresse}, "chiffres_exiges": {**(textes.get("chiffres_exiges") or {}), "adresse": adresse}}


def textes_du_code(p: dict[str, Any], dernier: Resultat | None, nee: dict[str, Any] | None, refus: list[dict], deja_enregistree: bool = False,
                   total_d_avant: Any = None, question_apres: str | None = None, phrase_du_total: str | None = None, phrase_du_rendu: str | None = None,
                   phrase_du_changement: str | None = None, phrase_du_numero: str | None = None, phrase_de_confirmation: str | None = None,
                   phrase_du_numero_de_commande: str | None = None, phrase_du_changement_relu: str | None = None) -> dict[str, Any]:
    """Les phrases réglées que le code dit lui-même au retour de cette fiche (vide : aucune), toujours APRÈS la phrase du modèle (``suffixe`` ; C6 n° 12 : plus rien n'est dit avant
    elle), avec ce que le modèle doit dire (``a_faire``, ``chiffres_exiges``) et le fait accompli gardé au journal. La question réglée du numéro dicté (DC10, ``QUESTIONS_DITES_PAR_LE_CODE``)
    suit la phrase du modèle, seule question, à la fin (ordre de « C6 révisée », comme la question du numéro de la réservation). ``deja_enregistree`` : la commande l'était avant cette fiche (un changement se dit, ``remplace`` ; une réponse sans
    changement, non). C6 n° 5 et 6 (décision d'Evan 25/11 9 h 30) : la confirmation et le changement sont dits par le MODÈLE ; le code dit après sa phrase le rendu, le nouveau
    total et la question M108. RC1 (contrôle long, lot 3) : UNE seule question dans le tour : une question du registre en attente (l'annulation demandée, un doute, une taille)
    est posée par le modèle, et M108 ne s'y ajoute pas.
    ``phrase_du_total`` (C6) : la phrase réglée du total de la relecture, que le code dit après la phrase du modèle (elle porte la question) ; ``suffixe``.
    ``phrase_du_rendu`` (C6 n° 5) : la phrase réglée du rendu de monnaie, dite après la confirmation du modèle (``_textes_de_la_confirmation``) ; ``phrase_du_changement`` (C6 n° 6) : celle
    du nouveau total d'une commande enregistrée puis changée (``_textes_du_changement``). ``phrase_du_numero`` (C6 n° 10) : la phrase réglée du numéro dicté et retenu (motif
    ``numero_retenu``), dite après la phrase du modèle et avant la suite du code (le total, le rendu, M108) ; seule une suite du code la porte (sans suite, la question du modèle finit le tour).
    ``phrase_du_numero_de_commande`` (reprise R1 de 8b-1b) : le nouveau numéro d'une commande changée dont le numéro a changé, en tête de la suite du changement.
    ``phrase_du_changement_relu`` (CMD-11, coordinateur 03/12 13 h 12) : le nouveau total ET la question « c'est bon ? » (motif ``total_apres_correction``), dits par le code quand la
    question du changement naît dans ce tour, à la place du nouveau total suivi de M108."""
    textes: dict[str, str] = {}
    if dernier is None:
        return textes

    enregistree = dernier.statut in STATUTS_ENREGISTRES
    if enregistree and dernier.faits.get("remplace"):
        # B2 (M3, TF2) : changée après l'être : le modèle le dit, le code dit le nouveau total ; rien de ce qui se dit n'a changé, sans le total (RC3) ; l'heure a changé : la confirmation.
        # CMD-11 (second audit) : la question « c'est bon ? » née de ce changement remplace M108, sur chacune de ces branches (``_a_relire``)
        relu = nee is not None and nee.get("type") == RQ.TYPE_CHANGEMENT_A_RELIRE
        if (p.get("enregistree") or {}).get("total") != total_d_avant or (relu and phrase_du_numero_de_commande):
            textes_du_changement = _textes_du_changement(p, question_apres, phrase_du_changement_relu if relu else phrase_du_changement, montant=True)
        elif fait_de_la_confirmation(dernier) == J.fait_accompli(p):
            textes_du_changement = _a_relire(_textes_du_changement(p, question_apres, phrase_du_changement, montant=False), relu, A_FAIRE_DU_CHANGEMENT_A_RELIRE)
        else:
            # F5 (RC3) : le total n'a pas changé, le rendu de monnaie non plus : il n'est pas redit ; dit par le code après la question que le modèle pose, il la faisait tomber
            # Faible 3 (famille, V-6) : la nouvelle heure est vide (mode sans chiffre) : la question « c'est bon ? » se pose sans demander l'heure
            textes_du_changement = _a_relire(_textes_de_la_confirmation(p, dernier, question_apres, None if relu else phrase_du_rendu, phrase_du_numero, phrase_de_confirmation), relu,
                                             A_FAIRE_DE_L_HEURE_CHANGEE_A_RELIRE if (dernier.faits or {}).get("quand_dit") else A_FAIRE_DU_CHANGEMENT_A_RELIRE)
            if not relu:
                textes_du_changement = {**textes_du_changement, "a_faire": A_FAIRE_DE_L_HEURE_CHANGEE if (dernier.faits or {}).get("quand_dit") else A_FAIRE_DU_CHANGEMENT_SANS_HEURE}  # la commande est changée, pas « enregistrée »
        return _avec_l_adresse(_avec_le_nouveau_numero(textes_du_changement, phrase_du_numero_de_commande), dernier)
    if enregistree and not deja_enregistree:
        return _textes_de_la_confirmation(p, dernier, question_apres, phrase_du_rendu, phrase_du_numero, phrase_de_confirmation)
    # C6 n° 7 (décision d'Evan 25/11 9 h 30) : l'annulation est dite par le modèle, DC4 garde ses deux temps ; le code ne dit rien après sa phrase
    if dernier.faits.get("commande_annulee"):
        return {"suffixe": "", "chiffres_exiges": {}, "fait_accompli": {"fait": "annulee"}, "a_faire": A_FAIRE_DE_L_ANNULATION_FAITE}
    if dernier.faits.get("annulee"):
        return {"suffixe": "", "chiffres_exiges": {}, "fait_accompli": {"fait": "annulee_en_cours"}, "a_faire": A_FAIRE_DE_L_ANNULATION_EN_COURS}
    heure_revenue = {"chiffres_exiges": {"quand": str(dernier.faits[CLE_HEURE_REVENUE])}} if dernier.faits.get(CLE_HEURE_REVENUE) and nee is None else {}  # F13 : exigée
    if dernier.faits.get(CLE_NUMERO_REFUSE) and phrase_du_numero_de_commande:
        # CMD-11 reprise 3 (moyen 2) : le « non », ou le retour à la commande d'origine, ramène un autre numéro : le code dit sa phrase
        return {**_avec_le_nouveau_numero({}, phrase_du_numero_de_commande), **heure_revenue}
    if heure_revenue:
        return {"suffixe": "", **heure_revenue}
    if nee is not None and nee.get("type") == RQ.TYPE_CHANGEMENT_A_RELIRE:
        # Q-N4 (Pierre 03/12 14 h 56) : la question du changement reposée hors du tour du changement (son « oui » n'a pas valu, ou elle revient après un « non » à l'annulation) :
        # le modèle la pose avec ses mots ; sa phrase doit poser une question (la clé vide, comme DC4). F7 (coordinateur 04/12 02 h 14 : filet, pas de rail) : le code exige de SA
        # phrase les valeurs qui l'ont rendue entendue à sa naissance (``CLE_CE_QUI_S_ENTEND`` : le nouveau total, ou l'heure) ; sans elles, la parole le relance
        entendue = nee.get(CLE_CE_QUI_S_ENTEND) if isinstance(nee.get(CLE_CE_QUI_S_ENTEND), dict) else {}
        exiges = dict(entendue.get("exiges") or {})
        a_faire = (A_FAIRE_DE_LA_QUESTION_DU_TOTAL_CHANGE if exiges.get("montant") else A_FAIRE_DE_LA_QUESTION_DE_L_HEURE_CHANGEE if exiges.get("quand")
                   else A_FAIRE_DE_LA_QUESTION_DU_CHANGEMENT)
        return {"suffixe": "", "chiffres_exiges": exiges, "a_faire": a_faire}
    if nee is not None and nee.get("type") == RQ.TYPE_ANNULATION:
        montant = RQ.montant_enregistre_dit(p)  # DC4, premier temps : la question du modèle doit dire le montant d'aujourd'hui ; faux ou absent, il est relancé
        return {"suffixe": "", "chiffres_exiges": {"montant": montant} if montant else {}}
    if nee is not None and nee.get("type") in QUESTIONS_DITES_PAR_LE_CODE and nee.get("texte"):
        # n° 12 (ordre de « C6 révisée ») : la question réglée du numéro dicté (DC10) suit la phrase du modèle, seule question, à la fin (comme à la réservation)
        return {"suffixe": str(nee["texte"]), "chiffres_exiges": {}, "a_faire": A_FAIRE_AVANT_LE_NUMERO_DICTE}
    if nee is not None and nee.get("type") == "proposition" and nee.get("prix") and not nee.get("offerte") and not refus:
        # décision d'Evan 30/11 : le modèle pose la proposition sans son prix (un fait, dit si on le lui demande) ; la clé reste, vide, pour que sa phrase pose la question (R2, même ligne que DC4)
        return {"suffixe": "", "chiffres_exiges": {}}
    elif nee is not None and nee.get("type") == "relecture" and phrase_du_total:
        textes["suffixe"] = " ".join(x for x in (phrase_du_numero, phrase_du_total) if x)
    return textes


def ordre_des_cases(fiche: dict[str, Any]) -> list[str]:
    """Les cases remplies de la fiche, dans l'ordre du code (jamais celui du modèle)."""
    ordre = [c for c in ORDRE_DES_CASES if fiche.get(c) not in (None, "", [], False)]
    if contrat.CASE_RETROUVER in ordre and "vider_le_panier" in ordre:
        # R1 : « vider » dit avec la recherche d'une commande se joue APRÈS elle : le panier à vider est celui qu'elle reprend (ou, sur une prête, la demande est refusée et notée)
        ordre.remove("vider_le_panier")
        ordre.insert(ordre.index(contrat.CASE_RETROUVER) + 1, "vider_le_panier")
    return ordre


def _schema_de_la_fiche(ctx: Any) -> dict[str, Any]:
    from api.services.integrations.connectors.actions.commande import COMMANDE
    from api.services.integrations.connectors.catalogue import version_de_l_appel
    from api.services.integrations.connectors.outil import _propriete

    appel = getattr(ctx, "appel", None) or {}
    _, parametres = COMMANDE.action("fiche").selon_la_version(version_de_l_appel(appel))  # T49 : les cases de la version du nœud, celles que le modèle a reçues
    return {p.nom: _propriete(p, appel) for p in parametres}


def _cases_montrees(ctx: Any) -> list[str] | None:
    from api.services.workflow.cases_selon_l_etat import CLE_DES_CASES_MONTREES

    montrees = (getattr(ctx, "fiche", None) or {}).get(CLE_DES_CASES_MONTREES) or {}
    for nom in ("fiche", nom_vu(getattr(ctx, "fiche", None), "fiche")):
        if isinstance(montrees.get(nom), list):
            return montrees[nom]
    return None


def _objet_du_choix(r: Resultat) -> dict[str, str]:
    """L'objet d'une question de choix (variante, étape de formule) : le groupe, son identifiant et la ligne dont elle parle ; jamais son texte."""
    objet: dict[str, str] = {}
    de_la_base = "groupe" in (r.faits or {})
    question_du_moteur = (r.faits or {}).get("question") if isinstance((r.faits or {}).get("question"), dict) else {}
    groupe = (r.faits or {}).get("nom") if de_la_base else question_du_moteur.get("nom")
    if groupe:
        objet["groupe"] = str(groupe)  # C7 B3 : le choix à faire (le groupe de la base, la question de la carte), son objet au registre et dans la relance, jamais son texte
        groupe_id = r.faits["groupe"] if de_la_base else question_du_moteur.get("groupe")
        if groupe_id:
            # l'identifiant du groupe (de la base, ou de la question du moteur : mineur de l'audit C7) : deux groupes de même nom (la sauce du burger, celle du wrap) restent
            # deux questions ; jamais montré au modèle
            objet["groupe_id"] = str(groupe_id)
    if (r.faits or {}).get("article"):
        objet["article_en_question"] = str(r.faits["article"])  # RC9 : la ligne dont parle la question (son objet au registre)
    return objet


def _choix_proposes(r: Resultat, type_: str) -> list[str] | None:
    """Les choix que pose la question : les candidats d'un doute, ou (T41) les tailles d'une question ``variante`` (``options`` de la question du moteur), que le « oui » sans
    mot ne choisit pas entre elles (``_repondre_a_un_choix``) ; ``None`` quand la question n'en propose pas."""
    faits = r.faits or {}
    if type_ == contrat.TYPE_QUELLE_COMMANDE:
        return [str(c["numero_court"]) for c in faits.get("candidats") or [] if isinstance(c, dict) and c.get("numero_court")]
    if isinstance(faits.get("candidats"), list):
        return [str(c) for c in faits["candidats"]][:4]
    options = (faits.get("question") or {}).get("options")
    return [str(o) for o in options] if type_ == "variante" and isinstance(options, list) else None


def _type_de_la_question(r: Resultat) -> str | None:
    """Le type de la question qu'un retour du moteur ouvre (``None`` : aucune)."""
    type_ = TYPES_DE_QUESTION.get(r.statut) or MANQUES_DE_QUESTION.get(r.manque or "") or (MANQUES_REFUSES_DE_QUESTION.get(r.manque or "") if statut_qui_refuse(r.statut) else None)
    if r.statut == "AMBIGU" and (r.faits or {}).get("trouvee_par"):
        return contrat.TYPE_QUELLE_COMMANDE  # Pierre 1 : plusieurs commandes retrouvées, et non un article en doute : la case de recherche reste offerte
    if r.statut == "CHOIX_OBLIGATOIRE" and ((r.faits or {}).get("question") or {}).get("type") == formule_a_etapes.TYPE_DE_LA_QUESTION:
        return formule_a_etapes.TYPE_DE_LA_QUESTION  # FOR2 : une étape de formule à choisir ouvre une question d'étape (sa réponse dans valeurs)
    return type_


def _question_de(r: Resultat, numero: int, tour: int, p_de_la_question: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """La question que pose un retour du moteur, numérotée par le code (E5) ; ``None`` quand le retour ne pose rien."""
    type_ = _type_de_la_question(r)
    if type_ is None:
        return None
    # C7 B3 : le modèle pose la question avec ses mots (Evan 25/11 8 h 45) ; seule une question que le code dit lui-même (M108) garde son texte
    q = {"id": f"Q-{numero}", "type": type_, "texte": r.suggestion if type_ in QUESTIONS_DITES_PAR_LE_CODE else "", "nee_au_tour": tour}
    cachee = p_de_la_question.get("proposition_en_plus") if isinstance(p_de_la_question, dict) else None
    if type_ == "proposition" and isinstance(cachee, dict):
        q.update(_objet_de_la_proposition(cachee))
    if type_ == "relecture" and isinstance(p_de_la_question, dict):
        q["jeton"] = (p_de_la_question.get("relecture") or {}).get("jeton")  # C6 : l'identité de la relecture, dont le texte n'est plus au registre (le modèle la dit)
    if type_ == moteur.TYPE_DE_LA_QUESTION_DU_NUMERO and isinstance(p_de_la_question, dict):
        q["jeton"] = jeton_du_numero_affiche(p_de_la_question)  # Q-N6 : la question du numéro qui s'affiche doit être entendue avant que son « oui » vaille
    choix = _choix_proposes(r, type_)
    if choix is not None:
        q["choix"] = choix
    if type_ in ("variante", formule_a_etapes.TYPE_DE_LA_QUESTION):
        q.update(_objet_du_choix(r))
    if type_ == "heure_proposee" and (r.faits or {}).get("heure_proposee"):
        q["heure"] = str(r.faits["heure_proposee"])  # l'heure de la réouverture proposée, posée au « oui »
        if (r.faits or {}).get("heure_proposee_dite"):
            q["heure_dite"] = str(r.faits["heure_proposee_dite"])  # la même heure en mots : seule celle-ci est montrée au modèle
    if type_ == "ambiguite" and isinstance((r.faits or {}).get(moteur.CLE_CANDIDATS), list):
        q[moteur.CLE_CANDIDATS] = r.faits[moteur.CLE_CANDIDATS]  # B5 (N1), n° 55
    if type_ == "ambiguite" and isinstance((r.faits or {}).get(CLE_ARTICLE_DIT), dict):
        q[CLE_ARTICLE_DIT] = r.faits[CLE_ARTICLE_DIT]
        if (r.faits or {}).get(moteur.CLE_OPTION_DITE):
            q[moteur.CLE_OPTION_DITE] = str(r.faits[moteur.CLE_OPTION_DITE])  # T1
    return q


def _objet_de_la_proposition(cachee: dict[str, Any]) -> dict[str, Any]:
    """L4-7 (geste 9) : ce que la question de vente porte : son geste, les noms de ses idées ; l'article proposé quand il n'y a qu'une idée (``None`` sinon) ; son prix
    seulement pour une idée unique et non offerte (un fait donné au modèle, dit seulement si on le lui demande, décision d'Evan 30/11 ; C18)."""
    idees = [i for i in cachee.get("idees") or [] if isinstance(i, dict)]
    unique = idees[0] if len(idees) == 1 else None
    offerte = bool(unique and unique.get("offerte"))
    objet = {"geste": cachee.get("geste"), "idees": [str(i.get("nom")) for i in idees], "article_propose": unique.get("nom") if unique else None,
             "offerte": offerte, "offre": (cachee.get("offre") or {}).get("nom") if offerte else None}
    if unique is not None and not offerte and cachee.get("geste") == "taille":
        objet["ecart_par_article"], objet["quantite"] = unique.get("prix"), int(unique.get("quantite") or 1)  # Q-N19 : l'écart par article et la quantité, jamais « prix » (le modèle le lirait comme le prix de la Mega)
    elif unique is not None and not offerte:
        objet["prix"] = unique.get("prix")
    return objet


def _faits_gardes() -> tuple[str, ...]:
    """Ce que le modèle ne voit jamais d'un résultat."""
    return ("panier", CLE_ARTICLE_DIT, moteur.CLE_OPTION_DITE, moteur.CLE_CANDIDATS, CLE_STATUT_LU, CLE_NUMERO_RETROUVE, CLE_NUMERO_REFUSE)


def faits_publics_de_la_commande(r: Resultat) -> dict[str, Any]:
    return PC.faits_publics(r, _faits_gardes())


def faits_vus_par_le_modele(r: Resultat) -> dict[str, Any]:
    """Les faits d'un refus tels que le modèle les reçoit : ils portent tout ce qu'il doit dire (le code n'écrit plus aucun texte de secours, lot 7b-C7)."""
    return faits_publics_de_la_commande(r)


def _resultat_public(operation: str, r: Resultat) -> dict[str, Any]:
    return PC.resultat_public(operation, r, _faits_gardes())


def _refus_pour_le_modele(r: Resultat) -> dict[str, Any]:
    """Un refus de la fiche donné au modèle comme un fait : ce que le module refuse (l'article dit, les plus proches…), sans phrase : le modèle le dit avec ses mots d'après les faits ;
    le module n'écrit plus de texte de secours (lot 7b-C7) : chaque information est un fait."""
    return {"statut_du_module": r.statut, "manque": r.manque, "faits": faits_publics_de_la_commande(r)}


async def _fermer_la_proposition_sans_oui(source: Source, p: dict[str, Any], appelant: moteur.Appelant, ex: Execution | None) -> Resultat:
    """DC3 et L4-6 (geste 9) : la question de vente fermée sans « oui », notée « non » ; la famille est lue AVANT de la retirer. L4-7 (C21) : la même fiche prend
    d'autres articles : la réponse est notée par l'ajout (``autre_article``), jamais « non » d'abord."""
    famille = moteur.famille_en_attente(p)
    p.pop("proposition_en_plus", None)
    if ex is not None and ex.vente_a_noter_par_l_ajout:
        ex.famille_de_la_vente = famille
    else:
        await moteur.repondre_non(source, p, famille, appelant.appel_id)
    return Resultat("OK", {"rien_ajoute": True, "proposition_fermee": True}, "")


async def repondre_a_la_question(source: Source, p: dict[str, Any], regles: moteur.Reglages, appelant: moteur.Appelant, question: dict, sens: str | None,
                                 valeurs: list[str] | None, ex: Execution) -> Resultat:
    """La réponse rangée par son identifiant (E5) et sa case fermée (E6), selon le type de la question ; le corps des règles est réécrit au lot 4."""
    texte = ", ".join(str(v) for v in valeurs or [] if str(v).strip()) or None
    if question["type"] == "relecture":
        if sens == "accepte":
            if not moteur.relecture_entendue(p):
                # C6 : la phrase du total n'a pas été dite (relance échouée, « pas compris », coupure) : ce « oui » ne vaut pas accord ; la relecture se repose
                return Resultat("OK", {"recapitulatif": "pas_entendue", RELECTURE_PAS_ENTENDUE: True}, "")
            ETAPE.transition(p, ETAPE.ACCORD_DONNE)
            return Resultat("OK", {"recapitulatif": "accepte"}, "")
        ETAPE.transition(p, ETAPE.ACCORD_RETIRE)
        # B1 (C3 a) : « autre » à la relecture ne la ferme pas, elle reste posée.
        # B4 (M4, C3, RC1 E11 → G24) : « non » non plus : fermée, plus rien n'était demandé (cases de fin cachées, rien qui manque) ; elle reste
        # posée et le modèle demande ce qu'elle veut changer (comme la réservation)
        faits = {"recapitulatif": sens or "autre"}
        if sens == "refuse":
            faits["a_faire"] = "demande-lui ce qu'elle veut changer"
        return Resultat("OK", faits, "")
    if question["type"] == RQ.TYPE_DU_NUMERO_DICTE:
        if sens == "accepte" and not PAROLE.total_dit(p, jeton_du_numero_dicte(p)):
            # F15 (Q-N6) : la relecture du dernier numéro dicté n'a pas été entendue : ce « oui » ne le garde pas ; la fin de la fiche la redonne, le code la redit
            return Resultat("OK", {RQ.QUESTION_PAS_ENTENDUE: True}, "")
        return moteur.repondre_au_numero_dicte(p, sens, appelant)  # DC10
    if question["type"] == moteur.TYPE_DE_LA_QUESTION_DU_NUMERO:
        if sens == "accepte" and not PAROLE.total_dit(p, question.get("jeton")):
            # Q-N6 (Pierre 04/12 10 h 19), même règle que le numéro dicté (F15) : la question « je note le numéro qui s'affiche ? » n'a pas été entendue : ce « oui » ne garde
            # pas le numéro ; la fin de la fiche la repose (le numéro manque toujours), le modèle la redit
            return Resultat("OK", {RQ.QUESTION_PAS_ENTENDUE: True}, "")
        return moteur.repondre_au_numero_affiche(p, sens, appelant)  # C7 : la seule voie par laquelle le numéro qui s'affiche est gardé ou refusé
    if question["type"] == contrat.TYPE_QUELLE_COMMANDE:
        return Resultat("OK", {"rien_ajoute": True}, "")  # Pierre 1 : rien à répondre ici, la case de recherche porte la réponse
    if question["type"] in RQ.QUESTIONS_A_ENTENDRE and sens == "accepte" and not PAROLE.total_dit(p, question.get("jeton")):
        # Q-N4 (Pierre 03/12 14 h 56 ; coordinateur 15 h 08) : la question n'a pas été entendue depuis le dernier changement (rien n'est parti à la voix, relance ratée, question périmée) :
        # ce « oui » ne vaut pas ; la question reste et elle est reposée dans ce tour (``_question_a_reposer``)
        return Resultat("OK", {RQ.QUESTION_PAS_ENTENDUE: True}, "")
    if question["type"] == RQ.TYPE_CHANGEMENT_A_RELIRE:
        if sens == "refuse":
            return await moteur.revenir_a_la_version_d_avant(source, p, regles, appelant)  # CMD-11 : « non » : la version d'avant est remise en base et dans le panier
        if sens == "accepte":
            p.pop(contrat.CLE_VERSION_A_RELIRE, None)  # « oui » : la version écrite devient la référence
        # second audit (coordinateur 03/12 13 h 12) : « autre » (une fiche vide, un autre changement) n'est ni un « oui » ni un « non » : la question reste, la référence aussi
        return Resultat("OK", {"rien_ajoute": True}, "")
    if question["type"] == RQ.TYPE_ANNULATION:
        if sens == "accepte":
            return await moteur.annuler_commande_enregistree(source, p, regles, appelant.appel_id)  # DC4, second temps : annulée, puis confirmée par le code
        if sens == "refuse":
            return Resultat("OK", {"annulation_abandonnee": True}, "")  # seul un « non » dit abandonne ; la commande reste enregistrée
        # Pierre 7 : « autre » (une fiche sans réponse, un mauvais numéro écartés, « euh attendez ») n'abandonne rien : la question reste posée
        return Resultat("OK", {"rien_ajoute": True}, "")
    if question["type"] == "proposition":
        if sens == "autre" or (sens == "refuse" and ex is not None and ex.vente_a_noter_par_l_ajout):
            # audit 1 de L4-7 (fiche, lot 2, geste 8) : « Non, plutôt un Orangina » (« non » et un ajout dans la même fiche) se note comme « autre » : par l'ajout
            # DC3 (Evan, 22/11) : une proposition se ferme au premier « non » ou au premier tour sans « oui » ; elle ne revient pas (rien n'est ajouté)
            # L4-6 (geste 9) : fermée sans « oui », elle est notée « non » (montant 0) dans l'état de la vente et dans la trace ; la famille est lue AVANT de la retirer.
            # L4-7 (C21) : la même fiche prend un autre article : la réponse sera notée par l'ajout (« autre_article »), jamais « non » d'abord
            return await _fermer_la_proposition_sans_oui(source, p, appelant, ex)
        return await moteur.repondre_a_la_proposition(source, p, regles, appelant, sens, variante=texte, valeurs=valeurs)
    if question["type"] == formule_a_etapes.TYPE_DE_LA_QUESTION:
        return await repondre_a_l_etape(source, p, regles, question, valeurs)
    if question["type"] == "heure_proposee":
        return await _repondre_a_l_heure_proposee(source, p, regles, appelant, question, sens, texte, ex)
    if sens == "refuse" and not texte:
        return Resultat("OK", {"rien_ajoute": True}, "")
    article_dit = question.get(CLE_ARTICLE_DIT) if question["type"] == "ambiguite" else None
    if isinstance(article_dit, dict):
        return await _repondre_a_l_hesitation(source, p, regles, question, article_dit, sens, texte)
    return await _repondre_a_un_choix(source, p, regles, question, sens, texte)


def _article_avec_l_option_choisie(article_dit: dict[str, Any], option_dite: str, choisie: str) -> dict[str, Any]:
    """T1 : l'article dit, l'option en doute (« perles ») remplacée par celle que la personne a choisie (« Perles de tapioca ») ; sans mot à remplacer, elle est ajoutée aux choix."""
    voulue = norme_de_recherche(option_dite)

    def remplacer(liste: list[Any]) -> tuple[list[Any], bool]:
        sortie = [choisie if voulue and voulue in norme_de_recherche(str(x)) else x for x in liste]
        return sortie, sortie != liste

    composition, c1 = remplacer(list(article_dit.get("composition") or []))
    supplements, c2 = remplacer(list(article_dit.get("supplements") or []))
    if not (c1 or c2):
        composition = [*composition, choisie]
    return {**article_dit, "composition": composition, "supplements": supplements}


async def _repondre_a_l_hesitation(source: Source, p: dict[str, Any], regles: moteur.Reglages, question: dict, article_dit: dict, sens: str | None,
                                   texte: str | None) -> Resultat:
    """D24 (note de Pierre du 20/11, point 2 ; appel 2670) : la réponse à « Vous voulez dire : X ? » ajoute l'article choisi avec ce qui avait été dit
    (quantité, choix, retraits). « oui » seul ne vaut que s'il n'y a qu'un candidat ; un nom dit est cherché à son tour ; sinon la question reste posée.
    Le code ne devine jamais entre plusieurs candidats. Lot 19 bis : T1 (l'hésitation sur une OPTION range l'option choisie sur l'article dit), T2 (un texte qui ne
    nomme aucun candidat n'est un article que si la carte le trouve : « oui » écrit n'est jamais un article), T4 (ce qui était dit avec le nom est rejoué)."""
    choix = [str(c) for c in question.get("choix") or []]
    option_dite = question.get(moteur.CLE_OPTION_DITE)
    nom = None
    if texte:
        # B5 (N1) : un seul juge de « quel article ce texte désigne » : le nom égal sous la norme de la recherche, sinon la recherche elle-même
        from api.db.bases_clients.recherche_liste import normaliser

        nom = next((c for c in choix if normaliser(c) == normaliser(texte)), None)
        if nom is None and not option_dite:
            trouve = await source.chercher(texte)  # un autre article de la carte, nommé : la carte le confirme, jamais un mot de la réponse
            nom = texte if trouve.statut == "RETENU" else None
    elif sens == "accepte" and len(choix) == 1:
        nom = choix[0]
    if nom is None:
        return Resultat("OK", {"rien_ajoute": True}, "")
    if option_dite:
        return await ajouter_un_article(source, p, regles, _article_avec_l_option_choisie(article_dit, str(option_dite), nom))
    # B5 (N1, D03) : ce que la personne a glissé dans le nom n'est jamais deviné par le code (la liste des mots de liaison est retirée) : l'article
    # choisi est ajouté avec ce que le modèle a rangé dans ses cases (composition, suppléments), par son identifiant quand il est un candidat
    ref = next((c.get("id") for c in reversed(question.get(moteur.CLE_CANDIDATS) or []) if isinstance(c, dict) and c.get("libelle") == nom), None)
    return await ajouter_un_article(source, p, regles, {**article_dit, "article": nom, **({moteur.CLE_REF_CHOISIE: ref} if ref else {})})


async def _repondre_a_l_heure_proposee(source: Source, p: dict[str, Any], regles: moteur.Reglages, appelant: moteur.Appelant, question: dict,
                                       sens: str | None, texte: str | None, ex: Execution) -> Resultat:
    """Aparté d'Evan (20/11) : « Je vous la prépare pour dix-huit heures ? ». « oui » pose l'heure proposée ; une autre heure dite est posée à sa place ;
    « non » sans heure : on demande laquelle. L'heure posée, la commande va à sa relecture (comme après « c'est tout »)."""
    heure = texte or (question.get("heure") if sens == "accepte" else None)
    if not heure and sens == "autre":
        return Resultat("OK", {"rien_ajoute": True}, "")  # file d'attente : « autre » (elle dit ses pizzas) garde la question posée
    if not heure:
        faits = {"heure_manquante": True}
        return Resultat("INCOMPLETE", faits, "", "heure_voulue")  # C7 B5 : le modèle redemande le jour et l'heure d'après le manque et ``heure_manquante``
    r = await moteur.poser_l_heure(source, p, str(heure))
    if r is not None:
        return r
    if not ETAPE.c_est_tout_dit(p):
        # Evan, 21/11 : proposée dès le début (fermé), l'heure posée, la commande se prend comme d'habitude ; la relecture ne vient qu'après « c'est tout »
        return Resultat("OK", {"heure_voulue": p.get("heure_voulue")}, "")
    return Resultat("OK", {"heure_voulue": p.get("heure_voulue")}, "")  # la commande va à sa relecture à la fin de la fiche (``_mener_a_la_fin_de_la_fiche``)


async def _repondre_a_un_choix(source: Source, p: dict[str, Any], regles: moteur.Reglages, question: dict, sens: str | None, texte: str | None) -> Resultat:
    """T41 : la réponse à une question qui propose des choix (taille, doute à candidats). Un choix nommé est pris ; un « oui » sans mot ne vaut le choix que
    s'il n'y en a qu'un ; entre plusieurs, rien n'est ajouté et le fait ``choix_manquant`` est rendu : la question reste posée, le modèle la repose."""
    choix = texte
    if not texte and sens == "accepte":
        proposes = question.get("choix") or []
        if len(proposes) > 1:
            return _choix_manquant(question)
        choix = proposes[0] if proposes else None
    return await moteur.repondre_a_un_choix(source, p, regles, choix=choix, sans=None, note=None, moities=None)


def _choix_manquant(question: dict) -> Resultat:
    """Le fait brut d'une réponse sans choix nommé à une question qui en propose plusieurs (étape, taille, candidats) : la question et ses choix ; le modèle la repose."""
    return Resultat("HORS_CARTE", {"raison": "choix_manquant", "question": question["id"], "choix": question.get("choix") or []}, "")


async def repondre_a_l_etape(source: Source, p: dict[str, Any], regles: moteur.Reglages, question: dict, valeurs: list[str] | None) -> Resultat:
    """FOR2 (B10) : la réponse à une question d'étape, dans ``valeurs`` : une seule valeur (``plusieurs_choix`` sinon, ``choix_manquant`` sans valeur), rangée sur
    l'étape de la question et sur elle seule ; la question reste posée sur un refus."""
    dites = [str(v).strip() for v in valeurs or [] if str(v).strip()]
    if not dites:
        return _choix_manquant(question)
    if len(dites) > 1:
        return Resultat("HORS_CARTE", {"raison": "plusieurs_choix", "question": question["id"], "valeurs": dites}, "")
    return await moteur.repondre_a_un_choix(source, p, regles, choix=dites[0], sans=None, note=None, moities=None)


CLE_ARTICLE_DIT = RQ.CLE_ARTICLE_DIT  # D24 : l'article de la fiche gardé avec une question d'hésitation
QUESTIONS_SUR_UN_ARTICLE = ("variante", "ambiguite", formule_a_etapes.TYPE_DE_LA_QUESTION)


async def _article_redit_pendant_son_doute(source: Source, regles: moteur.Reglages, fiche: dict[str, Any], question: dict | None) -> int | None:
    """Le rang de l'entrée d'``ajouter`` qui REDIT l'article en doute de la question ouverte, ou ``None``. Constaté sur la carte, jamais sur les mots : même ensemble de
    candidats que la question, et mêmes précisions (quantité, variante, choix) que l'article gardé avec elle ; une précision de plus en fait un autre article."""
    if not question or question.get("type") != "ambiguite" or not isinstance(question.get(CLE_ARTICLE_DIT), dict):
        return None
    dit = question[CLE_ARTICLE_DIT]
    choix = {str(c).casefold() for c in question.get("choix") or []}

    def _precisions(a: dict) -> dict:
        return {k: v for k, v in a.items() if k != "article" and v not in (None, "", [], {})}

    for rang, a in enumerate(fiche.get("ajouter") or []):
        if not isinstance(a, dict) or not str(a.get("article") or "").strip() or _precisions(a) != _precisions(dit):
            continue
        trouve = await moteur.chercher_l_article(source, str(a["article"]), regles)
        candidats = {str(c.get("libelle") if isinstance(c, dict) else c).casefold() for c in (trouve.faits or {}).get("candidats") or []}
        if trouve.statut != "RETENU" and candidats and candidats == choix:
            return rang
    return None


async def garde_article_deja_en_question(source: Source, p: dict[str, Any], regles: moteur.Reglages, fiche: dict[str, Any],
                                         question: dict | None, refs_en_attente: set) -> tuple[dict[str, Any] | None, set[int]]:
    """Lot 19, D01 (FOR10-B, OPT8-B, n7 de B12) : la fiche répond à la question ouverte sur un article ET remet ce même article dans ``ajouter`` :
    la réponse le complète déjà ; la case ``ajouter`` est refusée avec la raison, rien n'est ajouté deux fois. Critère sur l'état (la ligne en attente,
    les choix de la question), jamais sur les mots (D1) ; le code ne devine pas un second exemplaire, il se dit après avec sa quantité.
    Rend le refus et les RANGS des articles refusés de ``ajouter`` : les autres articles de la case entrent (RC2 : « oui » + une margherita en doute + une regina, la regina n'est jamais perdue)."""
    reponse = fiche.get("reponse")
    redit = await _article_redit_pendant_son_doute(source, regles, fiche, question) if p.get("mode") else None
    # une réponse DITE par le modèle (même « autre ») est le choix de ne pas répondre à la question et d'ajouter un autre article ; seule la fiche sans réponse
    # (``implicite``) repose le même article : le même doute n'ouvre jamais une seconde question (RC9), l'article n'entre pas deux fois
    if redit is not None and (not isinstance(reponse, dict) or reponse.get("implicite")):
        dit = question[CLE_ARTICLE_DIT]
        return B.refus("article_deja_en_question", ["ajouter"], article=str(dit.get("article")), question=question.get("id"),
                       a_faire=f"rien n'est ajouté de {dit.get('article')} : il est déjà en question ({question.get('id')}) ; attends sa réponse"), {redit}
    if not question or not isinstance(reponse, dict) or not p.get("mode"):
        return None, set()
    if question.get("type") not in QUESTIONS_SUR_UN_ARTICLE and question.get("type") != "proposition":
        return None, set()
    valeurs = [str(v).strip() for v in reponse.get("valeurs") or [] if str(v).strip()]
    if not valeurs and reponse.get("sens") != "accepte":
        return None, set()  # une réponse qui ne choisit rien (« autre ») ne complète rien : l'article nommé est un article de plus, jamais un doublon
    choix = [str(c).strip() for c in question.get("choix") or [] if str(c).strip()]
    # B4 (M6, point 2 ; C9, trace 515) : ce que la réponse complète est CONSTATÉ, jamais supposé : le choix qu'elle nomme (ou l'unique, sur un
    # « oui » sans mot) ; une réponse dont les mots ne nomment aucun choix ne complète rien, l'article remis n'est pas refusé
    nommes = {c.casefold() for c in choix if any(v.casefold() == c.casefold() for v in valeurs)}
    if not valeurs and len(choix) == 1:
        nommes = {choix[0].casefold()}  # T41 : un « oui » sans mot ne vaut un choix que s'il n'y en a qu'un
    proposes = [str(n).casefold() for n in (question.get("idees") or [question.get("article_propose")]) if n]  # L4-7 (geste 9) : chaque idée de la question
    premier: dict[str, Any] | None = None
    doubles: set[int] = set()
    for rang, a in enumerate(fiche.get("ajouter") or []):
        nom = str(a.get("article") or "").strip()
        trouve = await moteur.chercher_l_article(source, nom, regles) if nom else None
        article = await source.article(trouve.faits["retenu"], p["mode"]) if trouve is not None and trouve.statut == "RETENU" else None
        if article is None:
            continue
        nom_carte = str(article.get("nom") or "").casefold()
        double = ((question.get("type") == "proposition" and reponse.get("sens") == "accepte" and any(nom_carte.startswith(x) for x in proposes))
                  or (question.get("type") != "proposition" and article.get("id") in refs_en_attente)
                  or (question.get("type") == "ambiguite" and nom_carte in nommes))
        if double:  # B4 (M6, appel 530) : « oui » au Coca proposé ET un Coca dans ajouter : un seul Coca
            doubles.add(rang)
            premier = premier or B.refus("article_deja_en_question", ["ajouter"], article=article["nom"], question=question.get("id"),
                                         a_faire=f"rien n'est ajouté de {article['nom']} : ta réponse à {question.get('id')} le complète déjà ; "
                                                 "un second exemplaire se dit après, avec sa quantité")
    return premier, doubles


async def gardes_de_la_formule(source: Source, p: dict[str, Any], regles: moteur.Reglages, articles: list[dict[str, Any]]) -> dict[str, Any] | None:
    """B10 § 2 et B11 § 2 (point 6) : dans la MÊME fiche, un article qui est aussi le choix d'une étape d'une formule de la fiche (déjà rangé dans sa
    composition, ou d'une étape encore ouverte) n'est pas ajouté : refus de la fiche avec la raison et les deux choix ; le code ne devine pas. ``None`` : aucun conflit."""
    if not p.get("mode") or (len(articles) < 2 and not any(a.get("variante") for a in articles)):
        return None
    lus = []
    for a in articles:
        nom = str(a.get("article") or "").strip()
        trouve = await moteur.chercher_l_article(source, nom, regles) if nom else None
        article = await source.article(trouve.faits["retenu"], p["mode"]) if trouve is not None and trouve.statut == "RETENU" else None
        lus.append((a, nom, article))
    for a, _, article in lus:
        if article and article.get("formule") and a.get("variante") and FO.sans_declinaison(article):
            # conversations FOR12 du lot 11 : « Bouteille » mis en variante d'une formule qui n'a pas de taille ; refusé, jamais « Quelle taille : Menu partage ? »
            return B.refus("formule_sans_variante", ["ajouter"], article=article["nom"], variante=a["variante"],
                           a_faire="cette formule n'a ni taille ni nombre de personnes : refais la fiche sans variante, ce qu'elle a choisi va dans composition")
    formules = [(article, [*(a.get("composition") or []), *(a.get("supplements") or [])]) for a, _, article in lus if article and article.get("formule")]
    for a, nom, article in lus:
        if not nom or (article and article.get("formule")):
            continue
        for formule, mots in formules:
            refus = FO.article_deja_choix_de_la_formule(formule, mots, nom) or FO.article_aussi_choix_d_une_etape(formule, mots, nom)
            if refus is not None:
                return B.refus(refus.pop("raison"), ["ajouter"], **refus)
    return None


def poser_la_ligne_retiree(retour: dict[str, Any]) -> DU.Du | None:
    """Une ligne entière retirée de la commande est un fait qui engage (la parole ne dit pas « c'est fait » seule) : la porte le pose, d'après la case de SON contrat."""
    retraits = [r for r in retour.get("resultats") or [] if isinstance(r, dict) and r.get("operation") == "retirer_article"]
    if retraits and not any(r.get("statut_du_module") == "OK" for r in retraits):
        return None  # P8 (clôture lot 4) : chaque retrait de la fiche est refusé (une ligne qui n'existe plus : INTROUVABLE) : aucune ligne n'est retirée, le fait n'est pas posé
    return DU.Du(faits_qui_engagent=(DU.RETRAIT_D_UNE_LIGNE,)) if "retirer_article" in (retour.get("cases_executees") or []) else None


def poser_le_prix_du_poids(resultats: list[dict[str, Any]], retour: dict[str, Any]) -> DU.Du | None:
    """QTE1 (D33) : le prix d'un article au poids, le total de la ligne. C6 n° 11 (décision d'Evan 25/11 9 h 30, § 8 bis) : c'est un FAIT du retour (``prix_au_poids`` : article,
    grammes, arrondi, portions, prix en centimes) dont le modèle dit le poids et l'arrondi, et le prix seulement si elle le demande (décision d'Evan 30/11), vérifié par la barrière des chiffres ; rend l'élément de ``Du`` (sa consigne). ⛔ Ne lève jamais."""
    try:
        if not isinstance(retour.get("faits"), dict):
            return None
        a_dire = []
        for r in resultats:
            faits = r.get("faits") if isinstance(r, dict) else None
            if isinstance(faits, dict) and isinstance(faits.get("prix_de_la_ligne"), int):
                a_dire.append({"article": faits.get("ajoute"), "grammes": faits.get("grammes"), **({"arrondi_a": faits["arrondi_a"]} if "arrondi_a" in faits else {}),
                               "quantite": faits.get("quantite", 1), "prix": faits.pop("prix_de_la_ligne")})
        if not a_dire:
            return None
        retour["faits"]["prix_au_poids"] = a_dire
        return DU.Du(consignes=((C.REFUS_A_DIRE, A_FAIRE_DU_PRIX_AU_POIDS),))
    except Exception:  # noqa: BLE001
        logger.exception("[.mark] commande : le prix du poids n'a pas pu être posé")
    return None


async def poser_la_remise_du_code(ctx: Any, source: Any, p: dict[str, Any], regles: Any, retour: dict[str, Any]) -> DU.Du | None:
    """OFF3 (conversation OFF3-A, D33) : la remise à laquelle un code dit donne droit est dite une fois, au moment où elle s'applique au panier (le code dit d'abord, ou les articles
    d'abord). Sans cela la personne qui a dit son code n'entendait jamais que la remise était prise. C6 n° 11 (décision d'Evan 25/11 9 h 30, § 8 bis) : c'est un FAIT du retour
    (``remises_a_dire`` : nom, montant et ``montant_dit``, texte de l'offre) que le modèle dit avec ses mots, vérifié par la barrière des chiffres ; rend l'élément de ``Du`` (sa consigne). ⛔ Ne lève jamais."""
    try:
        if not p.get("remises_du_code") or p.get("enregistree") or p.get("annulee") or not isinstance(retour.get("faits"), dict):
            return None
        if not (p["lignes"] and p["mode"]) or P.a_completer(p):
            return None
        chiffre = await moteur.chiffrer_le_panier(source, p, regles)
        if chiffre.statut != "OK":
            return None
        nouvelles = [r for r in chiffre.faits.get("remises") or [] if r["ref"] in p["remises_du_code"] and J.une_fois(p, moteur.cle_de_la_remise(r["ref"]))]
        if not nouvelles:
            return None
        retour["faits"]["remises_a_dire"] = [moteur.remise_dite(r) for r in nouvelles]  # mineur de l'audit C7 : la forme de la remise lue, montant en lettres compris
        return DU.Du(consignes=((C.REFUS_A_DIRE, A_FAIRE_DE_LA_REMISE),))
    except Exception:  # noqa: BLE001
        logger.exception("[.mark] commande : la remise du code n'a pas pu être posée")
    return None


def poser_les_regles_de_l_article(resultats: list[dict[str, Any]], retour: dict[str, Any], p: dict[str, Any]) -> DU.Du | None:
    """FOR7, FOR9, FOR13 (conversations du lot 11) : la condition, le justificatif ou ce qui est servi avec un article ajouté sont des faits du retour (``regles_a_dire``) que le modèle
    dit avec ses mots, une seule fois par appel (le journal de ce qui est dit). ⛔ Ne lève jamais."""
    try:
        a_dire = [regle for r in resultats if isinstance(f := r.get("faits"), dict) and f.get("regle_a_dire") for regle in f.pop("regle_a_dire")]
        nouvelles = [x["fait"] for x in {r["id"]: r for r in a_dire}.values() if J.une_fois(p, f"regle:{x['id']}")]  # B3 (M5) : une fois par appel, au journal, par identifiant
        if not nouvelles or not isinstance(retour.get("faits"), dict):
            return None
        retour["faits"]["regles_a_dire"] = nouvelles
        return DU.Du(consignes=((C.REFUS_A_DIRE, A_FAIRE_DE_LA_REGLE),))
    except Exception:  # noqa: BLE001
        logger.exception("[.mark] commande : la règle de l'article n'a pas pu être posée")
    return None


def poser_la_regle_de_la_ligne(resultats: list[dict[str, Any]], retour: dict[str, Any]) -> DU.Du | None:
    """FOR3 (B11 point 2, D33) : un choix refusé hors d'une ligne limitée par un prix : la règle est un fait du retour (``regle_de_la_ligne``) que le modèle dit avec ses mots ; rend
    l'élément de ``Du``. ⛔ Ne lève jamais."""
    try:
        for r in resultats:
            faits = r.get("faits") or {}
            if faits.get("raison") == ligne_de_formule_limitee.RAISON and faits.get("regle_prix_max") and isinstance(retour.get("faits"), dict):
                formule = str(faits.get("article") or "")
                retour["faits"]["regle_de_la_ligne"] = ligne_de_formule_limitee.fait_de_la_regle(formule, str(faits.get("etape") or ""), int(faits["regle_prix_max"]))
                faits.pop("regle_prix_max", None)
                return DU.Du(consignes=((C.REFUS_A_DIRE, A_FAIRE_DE_LA_REGLE),))
    except Exception:  # noqa: BLE001
        logger.exception("[.mark] commande : la règle de la ligne n'a pas pu être posée")
    return None


async def ajouter_un_article(source: Source, p: dict[str, Any], regles: moteur.Reglages, article: dict[str, Any]) -> Resultat:
    """Un article de la case ``ajouter``, structuré (sans phrase à redécouper) : la cuisine le prend ou le met en attente du préalable."""
    return await moteur.ajouter_un_article(source, p, regles, article)


async def vente_en_plus_apres_le_premier_article(source: Source, p: dict[str, Any], regles: moteur.Reglages, r: Resultat, appel_id: str | None = None) -> Resultat | None:
    """Juste après un article pris, la proposition en plus de la cuisine (``moteur.proposer_un_article_en_plus``, famille ``completer`` : une fois par appel ;
    note de Pierre, méthode Domino's) : sa réponse laisse la commande continuer, jamais un saut vers la fin. ``appel_id`` : l'appel, pour la trace (L4-6)."""
    if r.statut != "OK":
        return None
    proposition = await moteur.proposer_un_article_en_plus(source, p, regles, tot=True, appel_id=appel_id)
    if proposition is None:
        return None
    if isinstance(p.get("proposition_en_plus"), dict):
        p["proposition_en_plus"]["tot"] = True  # n° 46 bis : faite juste après le premier article, elle porte son moment ; elle tombe avec elle
    return Resultat("OK", {**r.faits, **proposition.faits}, proposition.suggestion, "vente_en_plus")


async def poser_le_mode(source: Source, p: dict[str, Any], regles: moteur.Reglages, mode: str | None, adresse: str | None, commune: str | None) -> Resultat | None:
    """Le mode, l'adresse et la commune posés par la MÊME opération (S3) : jamais une adresse sans son mode, jamais l'adresse avalée ailleurs."""
    r = None
    if mode:
        r = await moteur.choisir_mode(source, p, regles, mode)
    if adresse and not commune:
        # la rue dite après la commune (« à Chantilly », puis « au 9 avenue du Bouteiller ») : la commune déjà posée reste celle de l'adresse
        commune = ((p.get("adresse") or {}).get("commune") if isinstance(p.get("adresse"), dict) else None) or p.get("commune_dite")
    if adresse or commune:
        r = await moteur.verifier_adresse(source, p, regles, adresse, commune)
    return r


# B1 (clôture) : les trois exceptions du lot 20 devant la barrière « réponse manquante » (numéro dicté, heure dite, changement pendant la relecture) sont
# retirées : une fiche sans ``reponse`` vaut « autre » pour la question posée, pour tous les types (``registre.reponse_implicite``).


async def executer_la_fiche(fiche_du_modele: dict[str, Any], contexte: Any) -> dict[str, Any]:
    """La fiche du modèle exécutée par le code, dans son ordre ; rend l'enveloppe (statut, résultats, question numérotée, refus et ``a_faire``).
    Lot 3 (mécanisme X) : LIRE la fiche, l'APPLIQUER case par case, la CONCLURE ; UN SEUL ``finaliser`` par fiche (C7), porté par ``Execution``, plus de variable de contexte."""
    ex = Execution()
    try:
        return await _executer_la_fiche(fiche_du_modele, contexte, ex)
    except Exception as erreur:
        erreur.cases_executees = list(ex.executees)  # RC13 : le gestionnaire d'erreurs de l'outil les dit au retour
        raise


RIEN_CHANGE = DU.RIEN_CHANGE


def seul_autre_chose_manque(p: dict[str, Any]) -> bool:
    """DC6 : la commande a ses articles, rien n'attend, et ce qui manque ensuite n'est que « autre chose, ou c'est tout » (avant la relecture)."""
    from api.services.commande import etat_pour_le_modele as E

    if CONV.question_de(p) is not None:
        return False
    return E.ce_qui_manque(p, p.get(E.CLE_CONNU) or {})[0] is Manque.AUTRE_CHOSE


def _relecture_a_relancer(p: dict[str, Any], question_avant: dict | None, avant: str, executees: list[str]) -> bool:
    """n° 8 : la relecture posée a cessé de valoir pendant la fiche (l'étape est passée de « à relire » à « en cours » et le panier n'est plus celui qu'elle a lu) :
    elle repart. Lu dans l'étape, plus décidé d'après une empreinte comparée à la fin de la boucle. 7c (RC10) : jamais derrière un article encore en doute (``RQ.question_en_doute`` :
    tant qu'elle vit, la commande ne se relit pas ; elle se refait à « c'est tout », comme ``_case_c_est_tout``)."""
    return ((question_avant or {}).get("type") == "relecture" and avant == ETAPE.A_RELIRE and ETAPE.courante(p) == ETAPE.EN_COURS
            and not CONV.question_de(p) and "c_est_tout" not in executees and bool(p.get("mode")) and bool(P.lignes_pretes(p)) and not RQ.question_en_doute(p))


def _accord_a_redonner(p: dict[str, Any], etat_avant: str) -> bool:
    """L'accord vaut (étape « accordée »), ou valait au début de la fiche et un changement du panier l'a retiré pendant elle (la relecture repart, sauf derrière un doute :
    elle se refait à « c'est tout »). Lu dans l'étape ; la commande finie n'a plus d'accord à redonner."""
    if ETAPE.finie(p):
        return False
    return ETAPE.accord(p) or (etat_avant == ETAPE.ACCORDEE and ETAPE.courante(p) == ETAPE.EN_COURS and not RQ.question_en_doute(p))


def _dire_c_est_tout(p: dict[str, Any], q: dict | None, executees: list[str]) -> bool:
    """n° 45 : « c'est tout » est dit mais la relecture attend l'heure proposée : l'étape le dit (plus un drapeau posé sur la question). Rend vrai : la question de l'heure est
    alors redonnée dans ce tour (7c : le modèle la repose)."""
    if q is not None and q.get("type") == "heure_proposee" and "c_est_tout" in executees and ETAPE.courante(p) in (ETAPE.EN_COURS, ETAPE.A_CLORE):
        ETAPE.transition(p, ETAPE.C_EST_TOUT_DIT)
        return True
    return False


@dataclass
class Execution:
    """Ce que UNE fiche a fait, porté explicitement de bout en bout (lot 3, mécanisme X).
    ``executees`` : les cases déjà exécutées ; si une case lâche (panne), le retour les DIT, le panier a pu changer, jamais en silence (RC13)."""

    executees: list[str] = field(default_factory=list)
    cle: str = ""  # D1-16 : la clé « déjà exécutée » de la fiche, posée dès qu'elle est retenue ; retirée si la fiche lève
    fiche: dict[str, Any] = field(default_factory=dict)  # D1-16 (G1) : la fiche lue et son tour, pour noter les cases déjà faites quand une autre lève
    tour: Any = None
    # L4-7 (C21) : la fiche répond sans « oui » à la question de vente ET prend des articles : la réponse est notée par l'ajout (« autre_article » ou « non »)
    vente_a_noter_par_l_ajout: bool = False
    famille_de_la_vente: str | None = None


@dataclass
class LaFiche:
    """La fiche LUE (ce qu'elle dit, ce que le code refuse, ce qui est déjà fait) puis APPLIQUÉE case par case, puis CONCLUE. Un seul objet, passé aux étapes."""

    ctx: Any
    ex: Execution
    fiche: dict[str, Any]
    tour: int = 0
    reponse: dict[str, Any] | None = None
    reponse_ecartee: dict | None = None
    case_ecartee: dict | None = None
    refus: list[dict] = field(default_factory=list)
    ecartees: set[str] = field(default_factory=set)
    deja_faites: set[str] = field(default_factory=set)
    question_avant: dict | None = None
    lignes_au_debut: dict = field(default_factory=dict)  # L4-7 (C10) : les quantités des lignes avant la fiche (``P.quantites``) ; la vente ne suit qu'un article pris dans cette fiche
    phase_d_avant: str = ""
    etat_avant: str = ""
    avant_enregistree: dict | None = None
    version_revenue: dict | None = None  # CMD-11, coordinateur 03/12 22 h 20 : le panier juste après le « non » de CETTE fiche (la version accordée, en base et au panier) ; un changement refusé ensuite y revient
    garde_en_question: dict | None = None
    d01: tuple[dict | None, set[int]] | None = None  # ``garde_article_deja_en_question`` calculée une fois dans ``_lire`` (T34 R1), relue par ``_lire_ce_qui_est_deja_pose``
    reponse_sans_objet: bool = False
    informations_faites: bool = False
    resultats: list[dict] = field(default_factory=list)
    bruts: list[Resultat] = field(default_factory=list)  # les résultats des opérations de la fiche, dans l'ordre : ``refusants_de_la_fiche`` et ``heures_a_dire`` les lisent
    dernier: Resultat | None = None
    fiche_qui_vide: bool = False  # T43 : le vidage ou l'annulation de cette fiche a vidé quelque chose (des lignes, des articles gardés, une commande enregistrée) ; l'annulation d'un panier déjà vide n'est pas un fait (M2 : « on vide et on annule » en est un)
    article_deja_note: list[dict[str, Any]] = field(default_factory=list)  # T36 : les articles redits, déjà au panier, que la fiche n'a pas ajoutés ; rendus au modèle (``faits.article_deja_note``)
    sous_condition: set[str] = field(default_factory=set)  # 10B-d (G2) : les cases des lignes lues parce que la fiche cherche une commande ; gardées si elle est PRÊTE, sinon écartées (``case_sans_objet``)
    cle_du_changement: str | None = None  # L4-0b : ce que la fiche DITE fait au panier (``_cle_du_changement``), rangé avec ``cle`` ; ``_fiche_redite`` le relit au tour d'après
    cle: str = ""  # la clé de la fiche DITE (``_cle_de_la_fiche``) : ``_case_ajouter`` la range quand un article est pris (``_ranger_l_article_redit`` aussi, T36), ``_fiche_redite`` la relit au tour d'après
    du_modele: dict[str, Any] = field(default_factory=dict)  # F61 : la fiche telle que le modèle l'a passée (sans les cases déjà reçues), pour noter ce qui est reçu avant une confirmation
    recues_avant: dict[str, Any] = field(default_factory=dict)  # F61 : les cases reçues au premier passage, retirées de la fiche repassée avec ``confirme`` (jamais rejouées)

    @property
    def source(self):
        return self.ctx.source

    @property
    def p(self) -> dict[str, Any]:
        return self.ctx.panier

    @property
    def regles(self):
        return self.ctx.regles

    @property
    def appelant(self):
        return moteur.Appelant(numero_e164((self.ctx.appel or {}).get("caller_number")), str(self.ctx.run_id) if getattr(self.ctx, "run_id", None) else None)


async def _executer_la_fiche(fiche_du_modele: dict[str, Any], contexte: Any, ex: Execution) -> dict[str, Any]:
    """Lire, appliquer, conclure ; puis ``constater`` ce que la personne vit de plus qu'avant (B2 : ce qui est dû, à la sortie de toute fiche)."""
    vu_avant = DU.ce_qui_se_voit(contexte.panier)
    retour = await _lire_appliquer_conclure(fiche_du_modele, contexte, ex)
    return DU.constater(retour, vu_avant, contexte.panier, valeur_du_manque, _seuil_de_sortie(contexte))


async def _lire_appliquer_conclure(fiche_du_modele: dict[str, Any], ctx: Any, ex: Execution) -> dict[str, Any]:
    p = ctx.panier
    CONV.de(p)["tour_de_l_appel"] = int((getattr(ctx, "fiche", None) or {}).get(contrat.CLE_DU_TOUR) or 0)  # lot 15 : l'allergie donnée au modèle dans un tour fini seulement lève le blocage
    if isinstance(getattr(ctx, "fiche", None), dict):
        ctx.fiche[CLE_TEXTES_DU_CODE] = {}  # ceux de la fiche d'avant ne sont jamais redits
        poser_le_fait_bloquant(ctx.fiche, None, METIER_DU_FAIT_BLOQUANT)
    try:
        return await _lire_puis_mener(fiche_du_modele, ctx, ex)
    except (Exception, asyncio.CancelledError):  # le délai de l'outil lève une annulation : même règle, relevée sans jamais être avalée
        _rendre_la_fiche_rejouable(p, ex)
        raise


def _rendre_la_fiche_rejouable(p: dict[str, Any], ex: Execution) -> None:
    """D1-16 : une fiche qui lève (ou que le délai coupe) n'est pas « déjà faite » : sa clé sort, rejouée dans le même tour elle s'exécute. G1 : les cases DÉJÀ appliquées avant la panne
    sont notées case par case (``noter_les_cases``), pour que le rejeu ne les refasse pas (l'article ne se double pas)."""
    if not ex.cle:
        return
    oublier_la_cle(p, ex.cle)
    faites = {c: ex.fiche[c] for c in ex.executees if c in ex.fiche}
    if faites:
        noter_les_cases(p, ex.tour, faites)


async def _lire_puis_mener(fiche_du_modele: dict[str, Any], ctx: Any, ex: Execution) -> dict[str, Any]:
    f = await _lire(fiche_du_modele, ctx, ex)
    if isinstance(f, dict):
        return f  # l'enveloppe d'un refus entier, ou d'une fiche déjà faite
    await _appliquer(f)
    await _conclure(f)
    return await _dire(f)


# --------------------------------------------------------------------------- 1. lire

def _ecarter_la_reponse_perimee(p: dict[str, Any], fiche: dict[str, Any], question: dict[str, Any] | None, deja: dict | None) -> tuple[dict[str, Any], dict | None]:
    """Q-N14 (R-G 1 de L4-7, appliquée en attendant Pierre) : une réponse dont l'identifiant n'est pas celui de la question en attente (une question qui n'est plus posée,
    la fiche redite) est écartée SEULE (B1), AVANT le contrôle de forme : sa sous-case qui n'a pas d'objet devant la question d'aujourd'hui (``sens`` devant une étape) ne
    fait plus refuser toute la fiche ; le reste est lu. Une réponse sans numéro, ou à un numéro jamais donné, n'est pas périmée : sa forme est jugée comme partout (RC15, même faute même traitement)."""
    if deja is not None or not isinstance(fiche.get("reponse"), dict) or not question or not RC.numero_deja_donne(p, fiche["reponse"].get("question_id")):
        return fiche, deja  # L4-rouges-3 : un numéro jamais donné (« Q-99 ») n'est pas périmé : sa forme est jugée (B4, M9), comme une réponse sans numéro
    perimee = RC.question_inconnue(fiche, question)
    if perimee is None:
        return fiche, deja
    RC.bruler_le_numero(p, fiche["reponse"].get("question_id"))  # Q1 (b) : le numéro d'une réponse refusée n'est jamais redonné
    return {k: v for k, v in fiche.items() if k != "reponse"}, perimee


async def _lire_les_cases(ctx: Any, p: dict[str, Any], regles: Any, source: Any, fiche: dict[str, Any]):
    """La fiche entière : lisible, cases montrées dans ce tour (D52), bons types, réponse attendue, bonne question. Rend ``(fiche, réponse écartée, case écartée,
    refus entier, cases des lignes lues sous condition)``."""
    entier = B.fiche_illisible(fiche)
    if entier is not None:
        return fiche, None, None, entier, set()
    fiche = {k: v for k, v in fiche.items() if v is not None}
    montrees = _cases_montrees(ctx)
    if montrees is None:
        return fiche, None, None, B.refus("cases_pas_ouvertes", ["*"], reste="les cases de ce tour ne sont pas connues"), set()
    sous_condition: set[str] = set()
    if contrat.CASE_RETROUVER in montrees and fiche.get(contrat.CASE_RETROUVER):
        # R1 : la recherche de la commande est dans cette fiche : si elle retrouve une PRÊTE, « enlevez le tiramisu » dit juste après est une demande sur elle (refusée et notée par la porte
        # des cases du panier, comme au tour 2), jamais une case « sans objet » écartée en silence parce que le panier d'avant la fiche n'a pas de lignes
        # 10B-d (G2) : seulement si la recherche la retrouve PRÊTE : ces cases ne sont lues qu'ici, écartées après la recherche sinon (``_ecarter_les_cases_sous_condition``)
        sous_condition = {c for c in contrat.CASES_DES_LIGNES if fiche.get(c) not in (None, "", [], False) and not any(m.split("[")[0].split(".")[0] == c for m in montrees)}
        montrees = [*montrees, *(c for c in contrat.tous_les_chemins() if c.split("[")[0].split(".")[0] in contrat.CASES_DES_LIGNES)]
    reponse_ecartee = None
    question = CONV.question_de(p)
    posee = contrat.question_posee(question, (ctx.fiche or {}).get(contrat.CLE_DU_TOUR, 0))
    non_a_autre_chose = False
    if isinstance(fiche.get("reponse"), dict) and "reponse" not in montrees:
        # B1 : une réponse quand aucune question n'est montrée (la question est close) : sa case seule est écartée, jamais le reste (conv5)
        # DC6 : un « non » SEUL (rien d'autre à faire dans la fiche que sa phrase) ; « Non, on recommence tout » porte une demande (conv6)
        # L4-6 : ``presse`` est un signal sur la vente, pas une demande : « Non non, juste ça. » à « autre chose ? » reste la fin de la prise de commande
        seul = not any(v not in (None, False, "", [], {}) for k, v in fiche.items() if k not in ("reponse", "a_dire", contrat.CASE_PRESSE))
        apres_une_proposition_fermee = RQ.fermee_sans_reponse_au_tour_d_avant(p, "proposition")
        # Pierre F (DC3 avec DC6) : un « non merci » juste après la fermeture d'une proposition (« hein ? ») répond à la proposition que le modèle redit, pas à « autre chose ? »
        non_a_autre_chose = fiche["reponse"].get("sens") == "refuse" and seul and seul_autre_chose_manque(p) and not apres_une_proposition_fermee
        reponse_ecartee = None if non_a_autre_chose else RC.question_inconnue(fiche, None)
        if reponse_ecartee is not None:
            RC.bruler_le_numero(p, fiche["reponse"].get("question_id"))  # Q1 (b) : le numéro d'une réponse refusée n'est jamais redonné
        fiche = {k: v for k, v in fiche.items() if k != "reponse"}
    fiche, reponse_ecartee = _ecarter_la_reponse_perimee(p, fiche, question, reponse_ecartee)
    fiche, case_ecartee, entier = B.ecarter_les_cases_sans_objet(fiche, montrees)  # B4 (M9 ; RC2 : l'article dit avec elle n'est plus perdu)
    if non_a_autre_chose and entier is None:
        fiche["c_est_tout"] = True  # DC6 (Evan, 22/11) : « Non merci » à « autre chose ? » (la question du modèle, pas du registre) = la fin de la prise de commande
    entier = entier or B.format(fiche, _schema_de_la_fiche(ctx), montrees) or B.sens_de_la_reponse(fiche)
    if entier is None:
        # B1 : une réponse à une autre question (ou sans question) n'écarte que sa case, jamais le reste de la fiche (RC2) ; la question posée
        # reçoit alors « autre », comme une fiche sans réponse (une seule règle pour tous les types)
        refusee_ici = RC.question_inconnue(fiche, question) if reponse_ecartee is None else None
        if refusee_ici is not None:
            RC.bruler_le_numero(p, fiche["reponse"].get("question_id"))  # Q1 (b)
        reponse_ecartee = reponse_ecartee or refusee_ici
        if reponse_ecartee is not None:
            fiche = {k: v for k, v in fiche.items() if k != "reponse"}
        fiche = RQ.reponse_implicite(fiche, question, posee)
    return fiche, reponse_ecartee, case_ecartee, entier, sous_condition


async def _refus_des_cases(f: LaFiche, refus: list[dict]) -> None:
    """Les barrières d'une case (D8 : le filet des cases liées vient après) : plafond, valeurs hors liste, commande déjà enregistrée, conflit sur une ligne,
    valeur pas dans ses mots, relecture pas acceptée."""
    fiche, p, ctx = f.fiche, f.p, f.ctx
    plafond = plafond_d_operations(fiche, qte_max=f.regles.quantite_max, lots=await moteur.lots_des_quantites_hautes(f.source, p, f.regles, fiche))
    if plafond is not None:
        refus.append(plafond)
    paroles = list((ctx.fiche or {}).get(CLE_DES_PAROLES) or [])
    dit = list((ctx.fiche or {}).get(CLE_DIT_PAR_LE_CODE) or [])
    for case, choix in (("mode_de_retrait", list(f.source.modes)), ("moyen_de_paiement", list(MOYEN_DE_BASE_SELON_LA_FICHE)), ("moyen_reste", list(MOYEN_DE_BASE_SELON_LA_FICHE))):
        if fiche.get(case) not in (None, ""):
            valeur, r = B.valeur_hors_liste(case, fiche[case], [*choix, contrat.AUTRE])
            if r is not None or valeur == contrat.AUTRE:
                refus.append(r or B.refus("valeur_hors_liste", [case], choix=choix))
            else:
                fiche[case] = valeur
    if p.get("enregistree") and fiche.get("c_est_tout") is True:
        refus.append(B.refus("deja_fait", ["c_est_tout"], reste="la commande de cet appel est déjà enregistrée"))
    visees = [str(n) for n in fiche.get("retirer_article") or []] + [str(c.get("ligne")) for c in fiche.get("changer_quantite") or [] if isinstance(c, dict)]
    doublees = sorted({v for v in visees if visees.count(v) > 1})
    if doublees:
        # B4 (M6, point 1 ; C8, DF8) : deux cases sur la même ligne (« enlevez-la, non mettez-en deux ») se lisent AVANT d'exécuter
        # l'une après l'autre, la seconde échouait (« Il n'y a encore rien dans la commande. ») ; les deux sont refusées, avec la question à poser
        refus.append(B.refus("conflit_sur_une_ligne", [c for c in ("retirer_article", "changer_quantite") if fiche.get(c)],
                             a_faire=f"rien n'est changé sur la ligne {', '.join(doublees)} : elle y a dit deux choses ; demande-lui ce qu'elle veut pour cette ligne"))
    fin_redite = [c for c in contrat.CASES_DE_FIN if fiche.get(c) not in (None, "") and not _fin_qui_change(p, c, fiche.get(c))]
    if ETAPE.courante(p) == RQ.ENREGISTREE and fin_redite:
        # B4 (M7, table « phase → cases ») : enregistrée, le règlement, le numéro et le prénom ne changent plus rien ; avant, notés en silence et
        # « C'est noté » dit (RC4, E16 → G19)
        refus.append(B.refus("deja_fait", fin_redite, reste="la commande de cet appel est déjà enregistrée"))
    refus.extend(r for r in (B.valeur_pas_dans_ses_mots(fiche, paroles, dit), _refus_de_la_recherche(fiche, ctx, paroles, dit)) if r is not None)
    accepte_ici = bool(f.reponse and f.reponse.get("sens") == "accepte" and (CONV.question_de(p) or {}).get("type") == "relecture")
    fin = B.recapitulatif_pas_accepte(fiche, contrat.CASES_DE_FIN, ETAPE.accord(p), accepte_ici)
    if fin is not None:
        refus.append(fin)


def _valeur_de_la_recherche_est_dite(champ: str, valeur: Any, paroles: list[str], dit: list[str]) -> bool:
    """Une valeur de la recherche d'une commande passée est dans ses mots : le téléphone par ses chiffres, le total et le numéro par leurs chiffres, le reste par ses mots."""
    if champ == "telephone":
        return valeur_dite_par_elle(valeur, "telephone", paroles)
    if champ == "total":
        return valeur_dite_par_elle(valeur, "nombre", paroles)
    if champ == "numero_de_commande":
        chiffres = "".join(c for c in str(valeur) if c.isdigit())
        return valeur_dite_par_elle(valeur, "prenom", paroles, dit) or bool(chiffres) and valeur_dite_par_elle(chiffres.lstrip("0") or "0", "nombre", paroles)
    if champ == "articles":
        return all(valeur_dite_par_elle(a, "prenom", paroles, dit) for a in valeur)
    return valeur_dite_par_elle(valeur, "prenom", paroles, dit)


def _refus_de_la_recherche(fiche: dict[str, Any], ctx: Any, paroles: list[str], dit: list[str]) -> dict | None:
    """``retrouver_une_commande_enregistree`` : chaque valeur est dans ses mots (jamais un prénom ou un numéro tiré du contexte) ; et la case est refusée une fois deux
    recherches sans résultat (``deja_demande`` : la suite est l'équipe, ce que le modèle dit d'après les faits de la seconde)."""
    demande = fiche.get(contrat.CASE_RETROUVER)
    if not isinstance(demande, dict):
        return None
    if int((ctx.fiche or {}).get(contrat.CLE_ESSAIS_DE_RETROUVER) or 0) >= ESSAIS_DE_RETROUVER:
        return B.refus("deja_demande", [contrat.CASE_RETROUVER], reste="deux recherches n'ont rien retrouvé : la case ne se rejoue plus dans cet appel")
    inventes = [c for c, v in demande.items() if v not in (None, "", []) and not _valeur_de_la_recherche_est_dite(c, v, paroles, dit)]
    if inventes:
        return B.refus("valeur_pas_dans_ses_mots", [contrat.CASE_RETROUVER], valeurs={c: "" for c in inventes}, reste="une valeur pour retrouver une commande se prend seulement si elle est dite")
    return None


def _fin_qui_change(p: dict[str, Any], case: str, valeur: Any) -> bool:
    """T18 (Pierre, 26/11 ~18 h), D1-12 : le prénom est une valeur de la commande en base, comme l'adresse : dit autrement après l'enregistrement, il la change (réécrite au tour
    même, partie à la fin) ; le même prénom redit ne change rien (``deja_fait``, comme avant). Le moyen, le billet et les numéros se traitent de même (point 12 de Pierre :
    « j'ai finalement un billet de 50 » après le « oui » ne se refuse plus)."""
    if ETAPE.courante(p) != RQ.ENREGISTREE:
        return False
    if case == P.CLE_DU_PRENOM:
        return moteur.prenom_retenu(str(valeur)) != P.prenom_de(p)
    if case == "moyen_de_paiement":
        return MOYEN_DE_BASE_SELON_LA_FICHE.get(valeur, valeur) != P.reglement_dit(p)["moyen_de_paiement"]
    if case == "rendu_sur":
        avant = P.reglement_dit(p)["rendu_sur"]
        try:
            return avant is None or float(valeur) != float(avant)
        except (TypeError, ValueError):
            return True
    if case == "part":
        avant = P.reglement_dit(p)["part"]
        try:
            return avant is None or float(valeur) != float(avant)
        except (TypeError, ValueError):
            return True
    if case == "moyen_reste":
        return MOYEN_DE_BASE_SELON_LA_FICHE.get(valeur, valeur) != P.reglement_dit(p)["moyen_reste"]
    if case in ("telephone", "second_numero"):
        retenu = numero_retenu(str(valeur))
        return retenu is not None and retenu != P.numeros_dits(p)[case]
    return False


async def _lire_ce_qui_est_deja_pose(f: LaFiche) -> None:
    """L'état d'AVANT la fiche (la question posée, le panier d'avant, l'étape) et ce que la fiche ne peut pas faire : une réponse déjà sans objet, un article déjà en question."""
    p, fiche, source, regles = f.p, f.fiche, f.source, f.regles
    f.question_avant = CONV.question_de(p)
    if f.question_avant is not None and RQ.objet(f.question_avant, p) not in (CONV.de(p).get(RQ.CLE_DES_QUESTIONS) or {}):
        RQ.ouvrir(p, f.question_avant)  # B1 : la question posée est au registre (un état d'avant le registre, ou posée hors de lui)
    f.avant_enregistree = copy.deepcopy(p) if moteur.commande_de_l_appel(p) is not None else None  # E10 : le panier d'avant, si le changement ne passe pas
    f.phase_d_avant = ETAPE.courante(p)  # n° 25 : la phase avant cette fiche (une commande déjà enregistrée : un changement se dit, une réponse non)
    CONV.poser_question(p, None if f.reponse else f.question_avant)
    f.etat_avant = ETAPE.courante(p)  # n° 8 et n° 45 : l'étape d'AVANT la fiche ; ce que la fiche change se lit dans l'étape d'après
    # D01 : calculée AVANT la réponse, tant que la ligne qu'elle complète est encore en attente
    f.garde_en_question, doubles = f.d01 if f.d01 is not None else await garde_article_deja_en_question(source, p, regles, fiche, f.question_avant,
                                                                                                         {l.get("ref") for l in P.a_completer(p)})
    if f.garde_en_question is not None and doubles and len(doubles) < len(fiche.get("ajouter") or []):
        # RC2 : seuls les articles déjà en question sont refusés ; les autres de la même case entrent
        f.refus.append(f.garde_en_question)
        f.fiche = {**fiche, "ajouter": [a for i, a in enumerate(fiche["ajouter"]) if i not in doubles]}
        f.garde_en_question = None
    # n° 42 : la question en attente portait sur le panier que cette même fiche vide ou annule : la réponse n'a plus d'objet. Lu dans la fiche, avant d'exécuter.
    # Coordinateur 03/12 22 h 20 : la réponse dite à « c'est bon ? » d'un changement passe d'abord (``_reponse_au_changement_d_abord``) : elle a toujours son objet
    f.reponse_sans_objet = bool(f.reponse and not _reponse_au_changement_d_abord(f) and "reponse" not in f.ecartees and "*" not in f.ecartees and any(
        f.fiche.get(c) not in (None, "", [], False) and c not in f.ecartees and c not in f.deja_faites for c in ("vider_le_panier", "annuler_la_commande")))
    if f.reponse_sans_objet:
        f.refus.append(B.refus("question_inconnue", ["reponse"], pour=True, reste="reponse : la question en attente a disparu avec le panier"))


def _reponse_au_changement_d_abord(f: LaFiche) -> bool:
    """CMD-11, coordinateur 03/12 22 h 20 : la fiche répond (une réponse dite, jamais celle que le registre pose) à « c'est bon ? » après le changement d'une commande enregistrée :
    sa réponse passe AVANT toute autre case (« Non, enlevez tout. » : le « non » est reçu, la version accordée revient en base, puis « vider » s'applique comme d'habitude)."""
    return (isinstance(f.reponse, dict) and not f.reponse.get("implicite") and (f.question_avant or {}).get("type") == RQ.TYPE_CHANGEMENT_A_RELIRE
            and "reponse" not in f.ecartees and "*" not in f.ecartees)


def _ordre_de_la_fiche(f: LaFiche) -> list[str]:
    """L'ordre du code (``ordre_des_cases``), la réponse à « c'est bon ? » d'un changement en tête (``_reponse_au_changement_d_abord``)."""
    ordre = ordre_des_cases(f.fiche)
    if "reponse" in ordre and _reponse_au_changement_d_abord(f):
        ordre = ["reponse", *(c for c in ordre if c != "reponse")]
    return ordre


def _cle_de_la_fiche(tour: Any, fiche: dict[str, Any]) -> str:
    """La clé d'idempotence de la fiche DITE : la réponse implicite (posée par le registre quand la fiche n'a pas répondu à la question en attente) n'est pas dite par le modèle,
    elle est hors de la clé ; sans cela la même fiche, redite quand une question est née entre-temps, ne serait pas reconnue."""
    dite = {k: v for k, v in fiche.items() if not (k == "reponse" and isinstance(v, dict) and v.get("implicite"))}
    return cle_d_idempotence(tour, "fiche", dite)


def _fiche_dite(du_modele: dict[str, Any], lue: dict[str, Any], reponse_ecartee: dict | None, case_ecartee: dict | None) -> dict[str, Any]:
    """T31 : la fiche telle que le modèle l'a DITE, pour « la même au tour d'avant » : la fiche lue, plus ce qui en a été écarté seul (une case pas montrée dans ce tour, B4 ; une
    réponse sans question, B1). Écartées, elles restent des mots de la personne : « encore une margherita, par carte, c'est Léa » n'est pas « une margherita ». La réponse écartée
    est marquée : celle qui visait la question du tour d'avant et ne vise plus rien n'est pas la même fiche (PE-1 R4)."""
    dite = dict(lue)
    for case in (case_ecartee or {}).get("cases") or []:
        if du_modele.get(case) is not None:
            dite[case] = du_modele[case]
    if reponse_ecartee is not None and isinstance(du_modele.get("reponse"), dict):
        dite["reponse"] = {**du_modele["reponse"], "ecartee": True}
    return dite


FICHES_GARDEES = 12  # L4-0b : trois clés par fiche qui change le panier (la fiche, sa case ``ajouter``, son changement, ``_cle_du_changement``), deux sinon
CLE_DES_FICHES_AJOUTEES = "fiches_ajoutees"  # les clés des fiches, et des cases ``ajouter`` du tour, dont un article a été pris (le tour d'avant en fait partie) ; un article refusé n'y entre pas
CASES_QUI_CHANGENT_LE_PANIER = tuple(c for c in ORDRE_DES_CASES[:ORDRE_DES_CASES.index("ajouter")] if c not in ("reponse", contrat.CASE_RETROUVER, contrat.CASE_PRESSE))  # L4-6 : ``presse`` ne touche pas au panier ; T34 : avec l'une d'elles, l'article redit n'est pas « le même » ; retrouver une commande passée ne touche pas au panier (X6)


CASES_QUI_SUIVENT_UNE_ANNULATION = tuple(c for c in ORDRE_DES_CASES if (c in contrat.CASES_QUI_CHANGENT_LA_COMMANDE or c in INFORMATIONS) and c != "vider_le_panier")  # T32 : ce qui, dit avec « annuler », la rend ambiguë


def _annulation_ou_suite(fiche_du_modele: dict[str, Any], fiche: dict[str, Any]) -> dict[str, Any] | None:
    """T32 (Evan, 29/11) : « Une regina, et annulez tout » : la fiche annule ET dit autre chose (un article, une valeur, une ligne changée, un règlement). On ne sait pas s'il garde la
    regina ou s'il annule : rien n'est exécuté, ni l'annulation ni les autres cases, aucun état ne bouge, et le fait brut (les cases en conflit) revient au modèle, qui demande au client.
    Les conflits se mesurent sur la fiche lue (cases sans objet déjà écartées), jamais sur ses mots ; l'annulation, sur la fiche du modèle : écartée parce que la commande est déjà
    enregistrée, elle a été DITE et l'ambiguïté reste. ``vider_le_panier``, la réponse et « c'est tout » ne sont pas un conflit. Rend l'enveloppe du refus, ou ``None``.
    10B-c (C4) : de même pour l'annulation d'une commande enregistrée (celle de cet appel ou la commande retrouvée) : « annulez ma commande et ajoutez un article »."""
    if fiche_du_modele.get("annuler_la_commande") is not True and fiche_du_modele.get("annuler_une_commande_enregistree") is not True:
        return None
    en_conflit = [c for c in CASES_QUI_SUIVENT_UNE_ANNULATION if fiche.get(c) not in (None, "", [], {}, False)]
    if not en_conflit:
        return None
    refus = B.refus("annulation_ou_suite", en_conflit, a_faire=(
        "rien n'est exécuté, ni l'annulation ni les cases de faits.cases : demande-lui avec tes mots ce qu'il veut, annuler la commande ou la suite, "
        "puis refais la fiche avec ce qu'il a choisi"))
    return Enveloppe("REJETEE", faits={"cases": en_conflit}, raison=refus["raison"], a_faire=refus["a_faire"],
                     plus={"refus": [refus], "cases_refusees": refus["cases"], "fiche_appliquee": False}).vers_json()


def _fiche_redite(p: dict[str, Any], tour: Any, fiche: dict[str, Any]) -> bool:
    """Une fiche qui AJOUTE et que le tour d'avant a déjà lue. Seule une fiche dont un article a été PRIS
    compte (``_ranger_la_fiche_ajoutee`` la range, ``_ranger_l_article_redit`` aussi) : le même article inconnu redit n'est pas « un de plus », il reste refusé comme avant (journal des
    refus, sortie). ``fiche`` : la fiche DITE (``_fiche_dite``, T31 : ses cases écartées seules comprises). T34 (Pierre, 27/11 10 h 49) : la comparaison se fait sur les ARTICLES SEULS
    (la case ``ajouter``), avec ou sans les autres cases (paiement, prénom, mode, réponse, « c'est tout ») : « une margherita, par carte » puis « une margherita » est la même fiche. La
    fiche qui change aussi le panier (vider, annuler, retirer, changer une ligne : « annulez tout, une regina à la place ») se compare sur ce qu'elle FAIT au panier
    (``_cle_du_changement`` : ses cases qui le changent et ses articles, L4-0b), avec ou sans les autres cases ; un remplacement n'est jamais pris pour une redite (coordinateur 04/12
    13 h 01). La fiche entière (sans ``confirme``, réponse du client à « vous êtes sûr ? », T80, L4-0) redite à l'identique est la même aussi : « On recommence tout, une regina »,
    confirmée, puis redite au tour suivant : le modèle demande « une deuxième regina, ou c'était la même ? »."""
    if not fiche.get("ajouter") or not isinstance(tour, int):
        return False
    ajoutees = CONV.de(p).get(CLE_DES_FICHES_AJOUTEES) or []
    articles_seuls = not any(fiche.get(c) not in (None, "", [], False) for c in CASES_QUI_CHANGENT_LE_PANIER)
    sans_confirme = {k: v for k, v in fiche.items() if k != contrat.CASE_CONFIRME}
    mot_pour_mot = any(_cle_de_la_fiche(tour - 1, f) in ajoutees for f in (sans_confirme, {**sans_confirme, contrat.CASE_CONFIRME: True}))
    if mot_pour_mot:
        return True
    return cle_de_la_case(tour - 1, "ajouter", fiche["ajouter"]) in ajoutees if articles_seuls else _cle_du_changement(tour - 1, fiche) in ajoutees


def _cle_du_changement(tour: Any, fiche: dict[str, Any]) -> str | None:
    """L4-0b (T34, Pierre 27/11 10 h 49 ; coordinateur 04/12 13 h 01) : ce que la fiche qui change le panier FAIT au panier (ses cases qui le changent et ses articles), sans les autres
    cases (paiement, prénom, mode, réponse, « c'est tout », ``confirme``). « Enlevez-la, une regina » puis « Enlevez-la, une regina, c'est tout » : le même changement redit, le modèle
    demande (jamais deux reginas) ; « Une regina » puis « Remplacez la margherita par une regina » : un autre changement (un remplacement n'est jamais une redite). ``None`` : la fiche ne
    change pas le panier, ou n'ajoute rien."""
    changement = {c: fiche[c] for c in CASES_QUI_CHANGENT_LE_PANIER if fiche.get(c) not in (None, "", [], False)}
    if not changement or not fiche.get("ajouter"):
        return None
    return cle_d_idempotence(tour, "changement_du_panier", {**changement, "ajouter": fiche["ajouter"]})


def _cases_non_prises(fiche: dict[str, Any]) -> list[str]:
    """Les cases dites en plus de l'article (leurs NOMS, jamais leurs valeurs) ; la réponse que le registre pose lui-même (``implicite``) n'est pas dite par le modèle."""
    return [c for c in ORDRE_DES_CASES if c != "ajouter" and fiche.get(c) not in (None, "", [], False)
            and not (c == "reponse" and isinstance(fiche.get(c), dict) and fiche[c].get("implicite"))]


def _info_neuve(fiche: dict[str, Any]) -> bool:
    """T36 (Evan, 29/11 20 h 55) : la fiche apporte une information neuve (paiement, prénom, numéro, adresse, heure…) : une case dite en plus de l'article, hors ``reponse`` et ``c_est_tout`` (Pierre 4) ;
    une réponse sans valeur neuve ne justifie pas de prendre l'article pour le même.
    L4-0 : une ligne changée (vider, annuler, retirer, changer une ligne) n'est pas une information (T36 : paiement, prénom, adresse, heure) : refaite, elle viserait le panier
    d'après (« mettez-en deux, et encore une margherita » redit : la ligne fusionnée à trois remise à deux, un article perdu). L4-0b (coordinateur 04/12 14 h 15, T36 et son sens
    inverse, Pierre 27/11 11 h 22, P12) : la fiche qui change le panier, redite avec une vraie information neuve (paiement, prénom…), se traite comme une fiche d'articles seuls :
    l'information est prise, le changement n'est pas refait (``_lire``), fait ``article_deja_note``, aucune question."""
    return any(c not in ("reponse", "c_est_tout", contrat.CASE_CONFIRME, *CASES_QUI_CHANGENT_LE_PANIER) for c in _cases_non_prises(fiche))  # Pierre 4 : « une autre margherita, c'est tout » n'apporte rien


def _articles_redits(fiche: dict[str, Any], completes: set[int] = frozenset()) -> list[dict[str, Any]]:
    """Les articles de la case ``ajouter`` (article, quantité) que le modèle redit, sauf les rangs que la réponse de la fiche complète déjà."""
    return [{"article": a.get("article"), "quantite": a.get("quantite", 1)} for i, a in enumerate(fiche["ajouter"]) if i not in completes and isinstance(a, dict)]


def _fiche_identique_au_tour_d_avant(p: dict[str, Any], tour: Any, fiche: dict[str, Any]) -> dict[str, Any] | None:
    """Q1/Q2 (c, Pierre 26/11) : la fiche redite (``_fiche_redite``) qui ne porte AUCUNE information neuve (l'article seul, ou avec une réponse) n'est ni ignorée (« un Coca... et un autre
    Coca » perdrait le second) ni ajoutée tout de suite : rien n'est appliqué, elle n'est PAS notée (le tour suivant, « un autre » la même, passe), et le fait (les articles lus dans la fiche)
    revient au modèle, qui demande au client si c'est un de plus ou le même. T36 : avec une information neuve, ``_lire`` la prend et n'ajoute rien (``_ranger_l_article_redit``), sans
    question. La fiche dont la réponse complète TOUS ses articles n'arrive pas ici (``_articles_completes_par_la_reponse``, T34 R1). Rend l'enveloppe du refus, ou ``None``."""
    if not _fiche_redite(p, tour, fiche) or _info_neuve(fiche):
        return None
    # T34 R2 : rien de la fiche n'est appliqué ; ses cases dites (ici la seule réponse) sont rendues au modèle, qui les remet dans la fiche refaite ; L4-0 : jamais une case qui change le
    # panier, déjà faite au tour d'avant (le même changement redit, ``_cle_du_changement``) : la remettre la referait sur le panier d'après
    non_prises = [c for c in _cases_non_prises(fiche) if c not in CASES_QUI_CHANGENT_LE_PANIER]
    refus = B.refus("fiche_identique_au_tour_d_avant", ["ajouter"], a_faire=(  # une consigne entière dans chaque cas, jamais deux collées (8b-2 R4)
        "rien n'est ajouté, ni l'article ni les autres cases de la fiche (faits.cases_non_prises) : demande-lui avec tes mots si c'est un de plus ou le même (faits.articles), "
        "et refais la fiche avec ces cases seules, sans l'article, tant que le client n'a pas répondu à « un de plus ou le même ? »" if non_prises else
        "rien n'est ajouté : demande-lui avec tes mots si c'est un de plus ou le même (faits.articles)"))
    faits: dict[str, Any] = {"articles": _articles_redits(fiche), **({"cases_non_prises": non_prises} if non_prises else {})}
    return Enveloppe("REJETEE", faits=faits, raison=refus["raison"], a_faire=refus["a_faire"],
                     plus={"refus": [refus], "cases_refusees": refus["cases"], "fiche_appliquee": False}).vers_json()


def _ranger_l_article_redit(p: dict[str, Any], tour: Any, cle: str, dite: dict[str, Any]) -> None:
    """T36 : l'article redit n'est pas ajouté, mais la fiche, sa case et son changement (L4-0b) sont « vus au tour N » : au tour d'après, la fiche recopiée encore (3e fois) est reconnue et
    n'entre pas en double (la fiche écartée n'étant pas rangée par ``_ranger_la_fiche_ajoutee``, ``_fiche_redite`` ne la retrouverait plus)."""
    ajoutees = CONV.de(p).setdefault(CLE_DES_FICHES_AJOUTEES, [])
    changement = _cle_du_changement(tour, dite)
    ajoutees.extend((cle, cle_de_la_case(tour, "ajouter", dite["ajouter"]), *([changement] if changement else [])))
    del ajoutees[:-FICHES_GARDEES]


def _articles_completes_par_la_reponse(p: dict[str, Any], fiche: dict[str, Any], doubles: set[int]) -> set[int]:
    """T34 R1 (audit du 27/11) : les rangs de ``ajouter`` que la réponse de la fiche COMPLÈTE vraiment, ceux que D01 refuse (``garde_article_deja_en_question``) : une réponse dite par
    le modèle (jamais ``implicite``), à la question posée sur un article (taille, options, étape), qui choisit quelque chose (des valeurs, ou ``accepte``). « Une regina. » / « Quelle
    taille ? » / la regina redite avec « normale » : la regina est complétée, rien n'entre deux fois. Une réponse ``autre`` sans valeur (« euh, je sais pas ») ne complète rien : vide.
    ``doubles`` : les rangs que D01 refuse, calculés une seule fois dans ``_lire``."""
    reponse, question = fiche.get("reponse"), CONV.question_de(p)
    if not fiche.get("ajouter") or not isinstance(reponse, dict) or reponse.get("implicite") or (question or {}).get("type") not in QUESTIONS_SUR_UN_ARTICLE:
        return set()
    return set(doubles)


async def _lire(fiche_du_modele: dict[str, Any], ctx: Any, ex: Execution) -> LaFiche | dict[str, Any]:
    """Lire la fiche : ce qu'elle dit, ce que le code en refuse, ce qui est déjà fait. Rien n'est exécuté. Rend le plan, ou l'enveloppe d'un refus entier."""
    p = ctx.panier
    tour = (ctx.fiche or {}).get(contrat.CLE_DU_TOUR, 0)
    fiche_du_modele, recues_avant = _sans_les_cases_deja_recues(p, fiche_du_modele, tour)
    fiche, reponse_ecartee, case_ecartee, entier, sous_condition = await _lire_les_cases(ctx, p, ctx.regles, ctx.source, fiche_du_modele)
    if entier is not None:
        return Enveloppe("REJETEE", raison=entier["raison"], a_faire=entier["a_faire"], plus={"refus": [entier], "cases_refusees": entier["cases"],
                                                                                              "fiche_appliquee": False}).vers_json()
    ambigue = _annulation_ou_suite(fiche_du_modele, fiche)  # T32 : AVANT « article déjà noté » et toute question : une fiche « annule + regina » redite n'est pas une fiche identique
    if ambigue is not None:
        return ambigue
    dite = _fiche_dite(fiche_du_modele, fiche, reponse_ecartee, case_ecartee)
    cle = _cle_de_la_fiche(tour, dite)
    # T31 R1 : la fiche refaite dans le même tour, sa case ``ajouter`` déjà faite, n'ajoute rien : pas de question (l'article vient d'être pris), le chemin normal la range
    refaite = bool(dite.get("ajouter")) and case_deja_faite(p, tour, "ajouter", dite["ajouter"])
    # T34 R1 : seule la fiche dont la réponse complète TOUS les articles redits est dispensée (la regina redite avec sa taille) ; un autre article redit à côté (la margherita
    # du tour d'avant) reste jugé sur les articles (T34) : la question, jamais un second exemplaire sans rien demander ; une réponse qui ne choisit rien ne dispense rien
    d01 = await garde_article_deja_en_question(ctx.source, p, ctx.regles, fiche, CONV.question_de(p), {l.get("ref") for l in P.a_completer(p)})
    completes = _articles_completes_par_la_reponse(p, fiche, d01[1])
    dispensee = bool(fiche.get("ajouter")) and len(completes) == len(fiche["ajouter"])
    en_double = not (refaite or dispensee)
    identique = _fiche_identique_au_tour_d_avant(p, tour, dite) if en_double else None
    if identique is not None:
        if completes and isinstance(identique.get("faits"), dict):
            # la regina que la réponse complète n'est pas « un de plus ou le même ? » : seuls les articles redits sans être complétés sont rendus au modèle
            identique["faits"]["articles"] = [{"article": a.get("article"), "quantite": a.get("quantite", 1)} for i, a in enumerate(fiche["ajouter"])
                                              if i not in completes and isinstance(a, dict)]
        return identique
    redits: list[dict[str, Any]] = []
    if en_double and _fiche_redite(p, tour, dite) and _info_neuve(dite):
        # T36 : l'information neuve est prise, l'article déjà au panier n'est pas ajouté une seconde fois et rien n'est demandé ; le fait ``article_deja_note`` le dit au modèle ;
        # L4-0b (coordinateur 04/12 14 h 15) : le changement du panier redit (vider, annuler, retirer, changer une ligne) n'est pas refait non plus
        redits = _articles_redits(dite, completes)
        _ranger_l_article_redit(p, tour, cle, dite)
        fiche = {k: v for k, v in fiche.items() if k != "ajouter" and k not in CASES_QUI_CHANGENT_LE_PANIER}
        d01 = (None, set())  # plus d'article dans la fiche : D01 n'a rien à garder
    ex.cle, ex.fiche, ex.tour = cle, fiche, tour
    if deja_executee(p, cle):  # rejouée à l'identique dans ce tour : rien ne change (E11)
        return Enveloppe("FAIT", faits={"deja_fait": True}, plus={"fiche_appliquee": False, "rien_ajoute": True}).vers_json()
    f = LaFiche(ctx=ctx, ex=ex, fiche=fiche, tour=tour, cle=cle, reponse_ecartee=reponse_ecartee, case_ecartee=case_ecartee,
                reponse=fiche.get("reponse") if isinstance(fiche.get("reponse"), dict) else None)
    f.d01 = d01
    f.lignes_au_debut = P.quantites(p)
    f.sous_condition = sous_condition
    f.du_modele, f.recues_avant = fiche_du_modele, recues_avant
    f.cle_du_changement = _cle_du_changement(tour, dite)
    f.article_deja_note = redits
    f.refus = [x for x in (reponse_ecartee, case_ecartee) if x is not None]
    await _refus_des_cases(f, f.refus)
    propres = [c for r in f.refus if r is not reponse_ecartee and r is not case_ecartee for c in r["cases"]]
    f.ecartees = cases_ecartees(propres)
    # B4 (M6, point 3) : une case déjà faite dans ce tour, à l'identique (la fiche refaite après un refus partiel), n'est pas refaite
    f.deja_faites = {c for c, v in f.fiche.items() if c not in f.ecartees and case_deja_faite(p, tour, c, v)}
    await _lire_ce_qui_est_deja_pose(f)
    return f


# --------------------------------------------------------------------------- 2. appliquer

async def _case_reponse(f: LaFiche) -> tuple[Resultat, str | None]:
    f.ex.vente_a_noter_par_l_ajout = (f.question_avant or {}).get("type") == "proposition" and bool(f.fiche.get("ajouter")) and "ajouter" not in f.ecartees
    r = await repondre_a_la_question(f.source, f.p, f.regles, f.appelant, f.question_avant or {}, f.reponse.get("sens"), f.reponse.get("valeurs"), f.ex)
    if (f.question_avant or {}).get("type") == RQ.TYPE_CHANGEMENT_A_RELIRE and (r.faits or {}).get("version_d_avant_reste") is True:
        f.version_revenue = copy.deepcopy(f.p)  # coordinateur 03/12 22 h 20 : le « non » a remis la version accordée ; un changement refusé dans la même fiche y revient
    if not RC.repondu(RQ.TABLE, f.p, f.question_avant, f.reponse.get("sens"), r, f.reponse.get("valeurs")):  # n° 7 : la table du métier dit si cette réponse ferme la question (son numéro reste à son objet)
        r = replace(r, faits={**(r.faits or {}), "question_gardee": True})  # ce que le modèle recevait avant 7a : la question reste posée ; tiré du registre, jamais posé par la réponse
    if (f.question_avant or {}).get("type") in ("variante", "ambiguite", formule_a_etapes.TYPE_DE_LA_QUESTION):
        # l'article complété par la réponse est pris : la vente en plus suit, comme après un ajout
        f.resultats.append(_resultat_public("reponse", r))
        proposition = await vente_en_plus_apres_le_premier_article(f.source, f.p, f.regles, r, f.appelant.appel_id)
        if proposition is None:
            f.dernier = r
            return r, None
        return proposition, "proposition"
    return r, "reponse"


def _garder_le_refus(f: LaFiche, r: Resultat) -> None:
    """Une case qui boucle sur plusieurs lignes (retirer, changer une quantité) : chaque refus est gardé, pas seulement le dernier, pour que ``refusants_de_la_fiche`` les dise tous."""
    if r.statut in STATUTS_QUI_REFUSENT:
        f.bruts.append(r)


async def _case_retirer(f: LaFiche) -> tuple[Resultat, None]:
    for n in f.fiche["retirer_article"]:
        r = await moteur.retirer(f.source, f.p, f.regles, ligne=str(n))
        f.resultats.append(_resultat_public("retirer_article", r))
        _garder_le_refus(f, r)
    f.dernier = r
    return r, None


async def _case_changer_quantite(f: LaFiche) -> tuple[Resultat, None]:
    for c in f.fiche["changer_quantite"]:
        choix = ", ".join([*(c.get("supplements") or []), *(c.get("composition") or [])]) or None
        variante = c.get("variante") if c.get("variante") not in (None, "", "autre") else None
        r = await moteur.modifier(f.source, f.p, f.regles, ligne=str(c.get("ligne")), quantite=c.get("quantite"), choix=choix, variante=variante,
                                  sans=", ".join(c.get("sans") or []) or None, note=c.get("precision_article"))
        f.resultats.append(_resultat_public("changer_quantite", r))
        _garder_le_refus(f, r)
    f.dernier = r
    return r, None


def _le_doute_est_leve_par_un_candidat(f: LaFiche, r: Resultat) -> bool:
    """Pierre 7 : la personne nomme un des candidats du doute, sans répondre à sa question : le doute est levé (« c'est tout » n'attend plus). Le candidat est reconnu par
    son identifiant (ceux que la question a gardés, ``moteur.CLE_CANDIDATS``), jamais par le début de son nom : « Napolitaine » n'est pas « Napoli » (n° 55)."""
    q = f.question_avant
    if not (r.statut == "OK" and q and q.get("type") == "ambiguite" and not (f.reponse and not f.reponse.get("implicite"))):
        return False
    candidats = {str(c.get("id")) for c in q.get(moteur.CLE_CANDIDATS) or [] if isinstance(c, dict)}
    return any(str(ligne.get("ref")) in candidats for ligne in f.p.get("lignes") or [] if ligne.get("nom") == (r.faits or {}).get("ajoute"))


def _ranger_la_fiche_ajoutee(f: LaFiche, articles: int) -> None:
    """Un article de cette fiche est PRIS (une ligne posée, sa taille encore à demander comprise) : la fiche compte pour « la même au tour d'après » (``_fiche_redite``).
    ``articles`` : les derniers résultats de ``f.bruts`` sont ceux des articles de la case. La case elle-même (sa clé dans le tour) est rangée aussi : la fiche refaite dans ce tour,
    sa case déjà faite, est la même au tour d'après (``_ranger_la_fiche_refaite``)."""
    if any(r.statut in ("OK", "CHOIX_OBLIGATOIRE") for r in f.bruts[-articles:]):
        ajoutees = CONV.de(f.p).setdefault(CLE_DES_FICHES_AJOUTEES, [])
        ajoutees.extend((f.cle, cle_de_la_case(f.tour, "ajouter", f.fiche["ajouter"]), *([f.cle_du_changement] if f.cle_du_changement else [])))
        del ajoutees[:-FICHES_GARDEES]


def _ranger_la_fiche_refaite(f: LaFiche) -> None:
    """Une fiche refaite dans le même tour après un refus partiel : sa case ``ajouter`` est déjà faite (``deja_faites``), ``_case_ajouter`` ne tourne pas ; si cette case a pris un article
    dans ce tour, la fiche refaite est rangée comme la première (le modèle la redit au tour d'après : un de plus ou le même ?)."""
    ajoutees = CONV.de(f.p).setdefault(CLE_DES_FICHES_AJOUTEES, [])
    if cle_de_la_case(f.tour, "ajouter", f.fiche["ajouter"]) in ajoutees and f.cle not in ajoutees:
        ajoutees.extend((f.cle, *([f.cle_du_changement] if f.cle_du_changement and f.cle_du_changement not in ajoutees else [])))


def _rouvrir_la_commande_annulee(p: dict[str, Any]) -> None:
    """8b-3 : annulée puis un article qui demande (« laquelle ? ») dans la même fiche : la commande continue, sa question ne tombe pas avec l'annulation."""
    if ETAPE.annulee(p):
        ETAPE.transition(p, ETAPE.PANIER_TOUCHE)


async def _avant_l_autre_article(f: LaFiche) -> tuple[str, int | None, dict] | None:
    """C21 : la question de vente fermée sans « oui » par cette fiche (sa famille gardée par la réponse) : le sous-total et les lignes d'avant l'ajout."""
    famille = f.ex.famille_de_la_vente
    if not famille:
        return None
    return famille, await moteur.sous_total_du_panier(f.source, f.p, f.regles), P.quantites(f.p)


async def _noter_l_autre_article(f: LaFiche, vente: tuple[str, int | None, dict] | None) -> None:
    """C21 : la réponse à la question de vente, notée par l'ajout : ``autre_article`` (le montant des lignes prises dans cette fiche) ou « non »."""
    if vente is None:
        return
    famille, avant, deja = vente
    f.ex.famille_de_la_vente = None
    pris = bool(P.lignes_prises_depuis(f.p, deja))  # audit 1 : une ligne neuve ou une ligne déjà là où l'article s'ajoute
    await moteur.repondre_par_l_ajout(f.source, f.p, f.regles, famille, avant, pris, f.appelant.appel_id)


async def _case_ajouter(f: LaFiche) -> tuple[Resultat, None] | None:
    """Les articles dits, un à un ; chaque article qui demande quelque chose ouvre sa question au registre (D25) ; l'état du panier après les ajouts (chiffrage, minimum de la
    zone) est le résultat du dernier ajout, comme ``moteur.ajouter`` le rend après sa phrase."""
    if f.garde_en_question is not None:
        f.refus.append(f.garde_en_question)  # D01 : la réponse de la même fiche complète déjà l'article remis dans ajouter
        return None
    garde_formule = await gardes_de_la_formule(f.source, f.p, f.regles, list(f.fiche["ajouter"]))
    if garde_formule is not None:
        f.refus.append(garde_formule)  # rien n'est ajouté de cette case : la fiche se refait selon ce qu'elle a dit
        return None
    publics: list[dict[str, Any]] = []
    premiere_demande: Resultat | None = None
    derniere_prise: Resultat | None = None
    place_de_la_prise = -1
    vente = await _avant_l_autre_article(f)
    for article in f.fiche["ajouter"]:
        r = await ajouter_un_article(f.source, f.p, f.regles, article)
        publics.append(_resultat_public("ajouter", r))
        if r.statut == "OK":
            derniere_prise, place_de_la_prise = r, len(publics) - 1
        f.bruts.append(r)  # chaque article est un résultat de la fiche : ses refus se lisent sur l'ensemble (``refusants_de_la_fiche``)
        if _le_doute_est_leve_par_un_candidat(f, r):
            RQ.fermer(f.p, f.question_avant)
        if r.statut == "AMBIGU":
            # D24 : l'article dit (quantité, choix) est gardé avec la question d'hésitation, pour que « oui » l'ajoute (jamais montré au modèle)
            r = Resultat(r.statut, {**(r.faits or {}), CLE_ARTICLE_DIT: dict(article)}, r.suggestion, r.manque)
        if r.statut in ("AMBIGU", "CHOIX_OBLIGATOIRE"):
            # D25 : chaque article qui demande ouvre SA question au registre, qui les pose l'une après l'autre : aucun n'est perdu
            RQ.ouvrir(f.p, _question_de(r, 0, f.tour, f.p))
            _rouvrir_la_commande_annulee(f.p)
            premiere_demande = premiere_demande or r
    # Le résultat de la fiche ne dépend pas de l'ordre des articles : le premier article qui demande est le fait de la fiche ; sinon, dès qu'un article est pris, c'est l'état du
    # panier après le dernier article PRIS (total, proposition), qu'un refus placé avant ou après ne recouvre pas ; les refus se lisent sur tous les résultats (``refusants_de_la_fiche``)
    r = premiere_demande or derniere_prise or r
    await _noter_l_autre_article(f, vente)
    _ranger_la_fiche_ajoutee(f, len(f.fiche["ajouter"]))
    if r.statut == "OK" and "garde" not in (r.faits or {}):
        etat = await moteur.etat_apres_ajout(f.source, f.p, f.regles, dict(r.faits or {}))
        r = Resultat(etat.statut, etat.faits, etat.suggestion, etat.manque)
        publics[place_de_la_prise] = _resultat_public("ajouter", r)  # le dernier article pris dit l'état du panier ; construit avant d'entrer dans la liste, jamais réécrit après coup
    f.resultats.extend(publics)
    proposition = await vente_en_plus_apres_le_premier_article(f.source, f.p, f.regles, r, f.appelant.appel_id)
    if proposition is not None:
        f.resultats.append(_resultat_public("proposition", proposition))
        r = proposition
    f.dernier = r
    return r, None


async def _case_c_est_tout(f: LaFiche) -> tuple[Resultat, str] | None:
    doute = RQ.question_en_doute(f.p)
    if doute:
        # RC10 : on finit ce qui est commencé avant de relire (ordre du registre) : « c'est tout » avec un article encore en doute ne marque pas la
        # relecture comme faite, sans qu'elle soit dite ; la question en doute reste la seule posée, la personne dit « c'est tout » après sa réponse
        f.refus.append(B.refus("a_finir_avant", ["c_est_tout"], question=doute.get("id_pose"),
                               pour=True, reste="c_est_tout : un article est encore en doute ; la question posée vient d'abord, la relecture après"))
        return None
    return Resultat("OK", {}, ""), None  # « c'est tout » est dit : la fin se mène une fois, à la fin de la fiche


async def _case_annuler_enregistree(f: LaFiche) -> tuple[Resultat, str]:
    if moteur.commande_visee_par_l_annulation(f.p) is not None:  # R1 : la commande gardée après une allergie aussi
        # DC4 (Evan, 22/11) : premier temps : la question de confirmation, posée par le modèle avec le montant (exigé de sa phrase, C6 n° 7) ; rien n'est annulé avant le « oui »
        RQ.demander_l_annulation(f.p)
        return Resultat("OK", {"confirmation_demandee": True}, ""), "annuler_une_commande_enregistree"
    return await moteur.annuler_commande_enregistree(f.source, f.p, f.regles, f.appelant.appel_id), "annuler_une_commande_enregistree"  # la raison du refus (introuvable)


ESSAIS_DE_RETROUVER = 2  # recherches sans résultat permises dans un appel : la première demande une donnée de plus, la seconde dit qu'il manque tout et ouvre le transfert


CASES_QUI_ANNULENT_LA_COMMANDE = frozenset({"annuler_une_commande_enregistree"})
CASES_D_UNE_DEMANDE_SUR_UNE_PRETE = frozenset(contrat.CASES_QUI_CHANGENT_LA_COMMANDE) | CASES_QUI_ANNULENT_LA_COMMANDE  # la seule liste des cases qui changent est celle du contrat
RAISONS_D_UNE_COMMANDE_PRETE = frozenset({"prete_changement_demande", "prete_annulation_demandee"})


def _la_visee_est_prete(fiche_de_l_appel: dict[str, Any]) -> bool:
    return contrat.la_visee_est_prete(fiche_de_l_appel)


def _noter_la_demande_non_reglee(f: LaFiche, raison: str, cases: Iterable[str] = ()) -> None:
    """10B-d (X10) : ce que la personne a demandé et que personne n'a réglé (commande prête, introuvable, base en panne) est noté dans la fiche de l'appel, jamais en base :
    la fin de l'appel en alerte le restaurant si aucun transfert n'a décroché. ``cases`` : les cases de la fiche refusées, dont ce qui était demandé est gardé (l'alerte dit
    la différence demandée). Le lieu servi est celui de la source ; le numéro long de la commande visée reste une donnée du code."""
    noter_la_demande_non_reglee(f.ctx, f.source, raison, {c: copy.deepcopy(f.fiche[c]) for c in cases if c in contrat.CASES_QUI_CHANGENT_LA_COMMANDE and c in f.fiche})


def noter_la_demande_non_reglee(ctx: Any, source: Any, raison: str, cases_demandees: dict[str, Any] | None = None) -> None:
    """La note de la demande non réglée, pour toute porte qui a la fiche de l'appel et la source (DS-4 : la porte du service note aussi une commande introuvable). Même écriture partout."""
    visee = ctx.fiche.get(contrat.CLE_COMMANDE_VISEE)
    lieu = source.lieu  # membre déclaré de la ``Source`` : jamais lu en silence comme ``None`` (R1)
    avant = ctx.fiche.get(contrat.CLE_DEMANDE_NON_REGLEE) or {}
    demande = {**(avant.get("demande") or {} if avant.get("raison") == raison else {}), **(cases_demandees or {})}
    ctx.fiche[contrat.CLE_DEMANDE_NON_REGLEE] = {
        "raison": raison,
        "le": horloge(getattr(ctx, "organization_id", None)).maintenant().isoformat(),  # DS-5 : l'heure de la DERNIÈRE fois notée ; seul un transfert décroché après elle fait taire l'alerte
        **({"etablissement_id": lieu.etablissement_id} if lieu is not None else {}),
        **({"telephone": telephone} if (telephone := contexte_appelant_affiche(ctx)) else {}),  # le téléphone du client : l'alerte d'une commande introuvable ne connaît que lui
        **({"numero": visee["numero"]} if isinstance(visee, dict) and raison in RAISONS_D_UNE_COMMANDE_PRETE else {}),
        **({"demande": demande} if demande else {}),
        **({contrat.CLE_TRANSFERT_PROPOSE: True} if _transfert_de_l_appel(ctx) == "possible" else {}),  # DS-4 (reprise) : la marque du renvoi pour CETTE demande (comme V-7), consommée par le renvoi raté
    }


def _noter_la_demande_sur_une_prete(f: LaFiche, cases: Iterable[str]) -> None:
    """La commande visée est prête et la fiche voulait la changer ou l'annuler : annulation si une des cases annule, sinon changement ; les autres cases (les informations)
    ne sont pas une demande."""
    cases = [c for c in cases if c in CASES_D_UNE_DEMANDE_SUR_UNE_PRETE]
    if cases and _la_visee_est_prete(f.ctx.fiche):
        annule = any(c in CASES_QUI_ANNULENT_LA_COMMANDE for c in cases)
        _noter_la_demande_non_reglee(f, "prete_annulation_demandee" if annule else "prete_changement_demande", cases)


def _laisser_la_prete_telle_quelle(f: LaFiche) -> Resultat:
    """10B-d (audit, D3) : « laissez, c'est bon » ou « une commande à part » : la commande prête retrouvée est laissée telle quelle. La visée est relâchée (le panier d'un appel qui
    n'a pas cette commande redevient celui d'une commande neuve : l'ajout suivant l'ouvre par le chemin ordinaire) et la demande notée sur elle tombe (aucune alerte). Rien n'est
    écrit en base : la commande prête n'a jamais été touchée. Même case que « gardez-la » de l'annulation demandée (``garder_la_commande``), offerte tant que la prête est visée."""
    fiche_de_l_appel = f.ctx.fiche
    fiche_de_l_appel.pop(contrat.CLE_COMMANDE_VISEE, None)
    if (fiche_de_l_appel.get(contrat.CLE_DEMANDE_NON_REGLEE) or {}).get("raison") in RAISONS_D_UNE_COMMANDE_PRETE:
        fiche_de_l_appel.pop(contrat.CLE_DEMANDE_NON_REGLEE)
    return Resultat("OK", {"commande_laissee_telle_quelle": True, "ou_en_est": "prete"}, "")


async def _case_garder(f: LaFiche) -> Resultat:
    """``garder_la_commande`` : sur une prête retrouvée, la laisser telle quelle ; sinon retirer la demande d'annulation (10B-c)."""
    if _la_visee_est_prete(f.ctx.fiche):
        return _laisser_la_prete_telle_quelle(f)
    r = await moteur.garder_la_commande(f.source, f.p, f.appelant.appel_id)
    if moteur.commande_de_l_appel(f.p) is not None:  # R2 : gardée, elle est rechargée ; un ajout dans la même fiche la change (comme après la recherche)
        f.avant_enregistree, f.phase_d_avant = copy.deepcopy(f.p), ETAPE.courante(f.p)
    return r


def _noter_la_prete_retrouvee(f: LaFiche, numero: str, numero_court: str, ou_en_est: str) -> None:
    """10B-d (A1) : la commande retrouvée est prête : son numéro est gardé dans la fiche de l'appel (sans jamais être relâché par « laissez ») pour qu'une allergie dite dans l'appel
    arrive à la cuisine. Une autre commande retrouvée ensuite, non prête, remplace cette note."""
    fiche_de_l_appel = f.ctx.fiche
    lieu = f.source.lieu
    if ou_en_est != "prete":
        fiche_de_l_appel.pop(contrat.CLE_PRETE_RETROUVEE, None)
        return
    fiche_de_l_appel[contrat.CLE_PRETE_RETROUVEE] = {
        "numero": numero, "numero_court": numero_court, **({"etablissement_id": lieu.etablissement_id} if lieu is not None else {}),
        **({"telephone": telephone} if (telephone := contexte_appelant_affiche(f.ctx)) else {}),
    }


async def _case_retrouver(f: LaFiche) -> tuple[Resultat, str]:
    """``retrouver_une_commande_enregistree`` (version 7) : la commande du jour d'un appel d'avant, par le numéro qui appelle ou par deux données. Retrouvée : elle est « visée »
    dans la fiche de l'appel (la case se cache) ; introuvable : la recherche est comptée ; base indisponible : rien n'est compté, rien n'est dit de faux.
    10B-c (E3) : retrouvée et encore modifiable, elle devient la commande de cet appel (``reprendre_la_commande_visee``) ; le panier d'avant la fiche est alors celui-là,
    pour qu'un ajout dit dans la même fiche soit un changement (« ajoutez un article à ma commande »)."""
    fiche_de_l_appel = f.ctx.fiche
    demande = {k: v for k, v in f.fiche[contrat.CASE_RETROUVER].items() if v not in (None, "", [])}
    essais = int(fiche_de_l_appel.get(contrat.CLE_ESSAIS_DE_RETROUVER) or 0)
    transfert_regle = _transfert_de_l_appel(f.ctx) == "possible"
    departages = int(fiche_de_l_appel.get(contrat.CLE_DEPARTAGES_DE_RETROUVER) or 0)
    r = await moteur.retrouver_commande(f.source, f.p, f.regles, f.appelant, demande=demande, essais=essais, transfert_regle=transfert_regle, departages=departages)
    if r.statut != "AMBIGU" and (f.question_avant or {}).get("type") == contrat.TYPE_QUELLE_COMMANDE:
        RQ.fermer(f.p, f.question_avant)  # Pierre 1 : la question « quelle commande » est close par la recherche qui y répond (retrouvée, introuvable ou base en panne)
    if r.statut == "OK":
        numero = str(r.faits[CLE_NUMERO_RETROUVE])
        # Audit de Pierre (point 7) : la commande n'est « visée » (la recherche se cache) qu'APRÈS son rechargement ; une panne au rechargement lève avant la clé, la
        # recherche reste offerte et un ajout au tour suivant n'ouvre jamais une commande neuve à côté
        try:
            reprise = await reprendre_la_commande_visee(f.source, f.p, numero, str(r.faits["ou_en_est"]), trouvee_par=r.faits.get("trouvee_par"))
        except PANNES_DE_BASE:
            # second audit de Pierre (petits rejoués) : retrouvée mais pas rechargée : le panier est vide, les cases du panier sont refusées jusqu'à une recherche qui réussit
            logger.error("[.mark] la commande retrouvée ne se recharge pas : base indisponible")
            fiche_de_l_appel[contrat.CLE_RETROUVEE_NON_RECHARGEE] = numero
            return Resultat("INDISPONIBLE", {"lecture_impossible": True, "commande_pas_rechargee": True}, ""), contrat.CASE_RETROUVER
        fiche_de_l_appel.pop(contrat.CLE_RETROUVEE_NON_RECHARGEE, None)
        fiche_de_l_appel.pop(contrat.CLE_DEMANDE_NON_REGLEE, None)  # retrouvée : ce qui n'était pas réglé (introuvable, base en panne) l'est
        fiche_de_l_appel[contrat.CLE_COMMANDE_VISEE] = {"numero_court": r.faits["commande"]["numero_court"], "numero": numero, "ou_en_est": r.faits["ou_en_est"]}
        _noter_la_prete_retrouvee(f, numero, str(r.faits["commande"]["numero_court"]), str(r.faits["ou_en_est"]))
        if reprise:
            f.avant_enregistree, f.phase_d_avant = copy.deepcopy(f.p), ETAPE.courante(f.p)
    elif r.statut == "AMBIGU" and r.faits.get("il_manque") == "une_donnee_qui_departage":
        fiche_de_l_appel[contrat.CLE_DEPARTAGES_DE_RETROUVER] = departages + 1  # DS-9 : la demande qui départage ne compte pas d'essai, son compteur est à part (borné)
    elif r.statut == "INTROUVABLE":
        fiche_de_l_appel[contrat.CLE_ESSAIS_DE_RETROUVER] = essais + 1
        if r.faits.get("il_manque") == "rien":
            _noter_la_demande_non_reglee(f, "introuvable")
    elif r.statut == "INDISPONIBLE":
        _noter_la_demande_non_reglee(f, "panne_de_base")
    return r, contrat.CASE_RETROUVER


def _refuse_faute_de_commande_modifiable(f: LaFiche, case: str) -> bool:
    """La porte unique d'une case qui changerait ou annulerait une commande que cet appel n'a pas : second audit de Pierre (petits), la commande retrouvée ne s'est pas rechargée
    (base en panne) ; 10B-d (C8), la commande retrouvée est PRÊTE (jamais ``finie`` : une commande ``pas_passee`` se refait). Refus ``commande_pas_modifiable``, jamais faite sur un panier
    vide qui deviendrait une commande neuve à côté d'une commande qui part ou qui est partie. Prête : la demande est notée et le refus porte les faits ``ou_en_est`` et
    ``transfert``. ``True`` : refusée."""
    fiche_de_l_appel = f.ctx.fiche
    if moteur.commande_de_l_appel(f.p) is not None:
        return False
    prete = _la_visee_est_prete(fiche_de_l_appel)
    if case in contrat.CASES_QUI_CHANGENT_LA_COMMANDE and fiche_de_l_appel.get(contrat.CLE_RETROUVEE_NON_RECHARGEE):
        f.refus.append(B.refus("commande_pas_modifiable", [case], a_faire=(
            "la commande qu'elle cherche est retrouvée mais ne se recharge pas (base indisponible) : rien n'est ajouté ni changé ; dis-lui avec tes mots que tu la rouvres, "
            "et refais la recherche")))
        return True
    if not (prete and case in CASES_D_UNE_DEMANDE_SUR_UNE_PRETE):
        return False
    _noter_la_demande_sur_une_prete(f, [case])
    f.refus.append(B.refus("commande_pas_modifiable", [case], ou_en_est="prete", transfert=_transfert_de_l_appel(f.ctx), a_faire=(
        CM.consigne(CM.A_FAIRE_COMMANDE_PRETE_DEMANDE_NOTEE))))
    return True


async def _case_du_panier(f: LaFiche, case: str) -> tuple[Resultat, str | None] | None:
    """Les cases qui changent les lignes du panier (``None`` : la case n'en est pas une, ou elle est refusée faute de commande rechargée)."""
    cases = {"retirer_article": _case_retirer, "changer_quantite": _case_changer_quantite, "ajouter": _case_ajouter, "c_est_tout": _case_c_est_tout}
    return await cases[case](f) if case in cases else None


async def _appliquer_la_case(f: LaFiche, case: str) -> tuple[Resultat, str | None] | None:
    """Une case, par son opération nommée. ``None`` : rien n'est exécuté. Sinon ``(résultat, opération)`` ; sans opération, la case a déjà rangé ses résultats."""
    if case in INFORMATIONS:
        if f.informations_faites:
            return None
        f.informations_faites = True
        return await _poser_les_informations(f), "informations"
    if case == "vider_le_panier":
        f.fiche_qui_vide = f.fiche_qui_vide or bool(f.p.get("lignes") or f.p.get("dits_en_attente"))
        r = await moteur.vider_commande(f.source, f.p, f.regles)
        RQ.tout_fermer(f.p)  # B1 : on recommence : les questions de la commande d'avant tombent avec elle (la proposition comprise)
        return r, case
    if case == "annuler_la_commande":
        f.fiche_qui_vide = f.fiche_qui_vide or bool(f.p.get("lignes") or f.p.get("dits_en_attente") or f.p.get("enregistree"))
        r = await annuler(f.source, f.p, f.regles)
        RQ.tout_fermer(f.p)
        return r, case
    if case == "annuler_une_commande_enregistree":
        return await _case_annuler_enregistree(f)
    if case == contrat.CASE_RETROUVER:
        return await _case_retrouver(f)
    if case == contrat.CASE_GARDER:
        return await _case_garder(f), case
    if case == "reponse":
        return None if f.reponse_sans_objet else await _case_reponse(f)
    if case == contrat.CASE_PRESSE:
        await _case_presse(f)
        return None
    return await _case_du_panier(f, case)


def _la_fiche_repond_a_la_proposition(f: LaFiche) -> bool:
    """La réponse de la fiche vise la proposition de vente posée (elle sera notée par la réponse elle-même : « oui » comme « non »)."""
    return (isinstance(f.reponse, dict) and (f.question_avant or {}).get("type") == contrat.TYPE_PROPOSITION and not f.reponse_sans_objet
            and "reponse" not in f.ecartees and "*" not in f.ecartees)


async def _case_presse(f: LaFiche) -> None:
    """L4-6 (geste 12 ; décision 11 d'Evan, V-1, C6) : elle se dit pressée ou refuse sèchement : plus aucune vente de l'appel (``moteur.couper_la_vente``), jamais
    défait. Une proposition qui attend sans réponse dans la fiche se ferme, notée « non » ; la réponse de la fiche, s'il y en a une, la note elle-même (jouée juste après).
    La vente éteinte par le réglage de l'agent : la case est ignorée (rien à couper)."""
    if f.fiche.get(contrat.CASE_PRESSE) is not True or not f.regles.vente_en_plus:
        return
    moteur.couper_la_vente(f.p)
    if _la_fiche_repond_a_la_proposition(f):
        return
    famille = moteur.famille_en_attente(f.p)
    if famille is not None:
        f.p.pop("proposition_en_plus", None)
        await moteur.repondre_non(f.source, f.p, famille, f.appelant.appel_id)


def heures_a_dire(f: LaFiche) -> list[Resultat]:
    """D33, D34 : l'heure voulue qui manque encore (fermé mais planifiable : « pour quel jour et à quelle heure ? ») est un fait de la fiche, que le modèle dit avec ses mots ;
    lu sur les résultats de la fiche (même quand une autre opération suit). Le refus d'une heure (créneau) est un refus comme un autre (``refusants_de_la_fiche``). Une question du
    registre déjà posée (la taille) passe avant : celle de l'heure n'est pas posée en plus, l'état la redonne au tour suivant (RC1)."""
    q = CONV.question_de(f.p)
    if q is not None and q["type"] != "heure_proposee":
        return []
    return [r for r in f.bruts if r.manque == "heure_voulue" and not statut_qui_refuse(r.statut) and r.statut not in ("RETENU", "OK")][:1]


def _signature_du_panier(p: dict[str, Any]) -> list[Any]:
    """T80 : ce qui fait « le même panier » entre la question et la confirmation : les lignes, leurs quantités, choix, retraits et notes (jamais la version : une information dite dans la
    même fiche la fait avancer sans toucher aux lignes)."""
    return [[l.get("n"), l.get("ref"), l.get("code"), l.get("quantite"), l.get("choix"), l.get("retires"), l.get("note")] for l in (*(p.get("lignes") or []), *(p.get("dits_en_attente") or []))]


def _refuse_faute_de_confirmation(f: LaFiche, case: str) -> bool:
    """T80, la porte unique qui défait le panier en cours : ``annuler_la_commande`` et ``vider_le_panier`` devant un panier qui a des lignes ne font rien au premier appel ; le refus
    ``confirmation_necessaire`` rend le fait ``lignes`` (le panier a N lignes, confirmation du client nécessaire) et le modèle demande au client. Le second appel porte ``confirme`` : il
    compte seulement si le refus du tour D'AVANT (le tour juste avant, jamais un plus ancien) l'a précédé devant le même panier (mêmes lignes : un ajout, un
    retrait ou une modification entre les deux l'efface) ; le modèle qui pose ``confirme`` dès le premier appel n'a rien demandé. Seulement quand la version du gabarit montre la case
    (la 6 ne la connaît pas). ``True`` : refusée."""
    if case not in contrat.CASES_A_CONFIRMER or contrat.CASE_CONFIRME not in (_cases_montrees(f.ctx) or ()):
        return False
    lignes = len(f.p.get("lignes") or []) + len(f.p.get("dits_en_attente") or [])
    if not lignes:
        return False
    avant = f.p.get(contrat.CLE_ANNULATION_A_CONFIRMER) or {}
    if (f.fiche.get(contrat.CASE_CONFIRME) is True and avant.get("lignes") == lignes and avant.get("panier") == _signature_du_panier(f.p)
            and int(avant.get("tour", f.tour)) == f.tour - 1):
        f.p.pop(contrat.CLE_ANNULATION_A_CONFIRMER, None)
        return False
    recues = {**f.recues_avant, **{c: f.du_modele[c] for c in f.ex.executees if c in f.du_modele}}  # F61 : reçues avant la question, jamais rejouées par la fiche confirmée
    f.p[contrat.CLE_ANNULATION_A_CONFIRMER] = {"lignes": lignes, "panier": _signature_du_panier(f.p), "tour": f.tour, **({"recues": recues} if recues else {})}
    suite = [c for c in _ordre_de_la_fiche(f) if c != case and c not in f.ecartees and c not in f.deja_faites and c not in f.ex.executees]  # la réponse déjà reçue n'est pas refusée
    f.ecartees |= set(suite)  # piège n° 35 : la fiche d'un vidage non confirmé est refusée EN ENTIER (« on recommence tout, c'est au 12 rue de la République ») : rien n'est écrit, aucun fait de réussite, la confirmation rejoue la fiche
    f.refus.append(B.refus("confirmation_necessaire", [case, *suite], lignes=lignes, a_faire=A_FAIRE_DE_L_ANNULATION_DU_PANIER))
    return True


def _sans_les_cases_deja_recues(p: dict[str, Any], fiche_du_modele: dict[str, Any], tour: Any) -> tuple[dict[str, Any], dict[str, Any]]:
    """F61 (coordinateur 04/12 02 h 55, CMD-11 « la réponse passe d'abord », 03/12 22 h 20) : la fiche repassée avec ``confirme`` au tour juste après le refus
    ``confirmation_necessaire`` porte encore les cases déjà reçues au premier passage (la réponse à « c'est bon ? », faite avant « vider » ou « annuler ») : elles ne sont pas
    rejouées (jamais « aucune question n'attend… rien n'est changé » après un « non » ou un « oui » déjà pris). Seules les mêmes valeurs sont retirées ; une case redite
    autrement se lit comme d'habitude. Rend ``(fiche sans elles, cases retirées)``."""
    avant = p.get(contrat.CLE_ANNULATION_A_CONFIRMER) or {}
    recues = avant.get("recues") or {}
    if fiche_du_modele.get(contrat.CASE_CONFIRME) is not True or not recues or int(avant.get("tour", tour)) != int(tour) - 1:
        return fiche_du_modele, {}
    attend = (CONV.question_de(p) or {}).get("id")  # une réponse dont la question attend encore (« autre » la garde) n'est pas « reçue » : elle se lit comme d'habitude
    retirees = {c: v for c, v in recues.items() if c in fiche_du_modele and fiche_du_modele[c] == v and not (c == "reponse" and isinstance(v, dict) and v.get("question_id") == attend)}
    return {k: v for k, v in fiche_du_modele.items() if k not in retirees}, retirees


def _case_passee(f: LaFiche, case: str) -> bool:
    """Une case qui ne s'exécute pas : écartée, déjà faite, ou refusée par la porte de la commande modifiable (le refus est rangé dans la fiche)."""
    return case in f.ecartees or "*" in f.ecartees or case in f.deja_faites or _refuse_faute_de_commande_modifiable(f, case) or _refuse_faute_de_confirmation(f, case)


def _ecarter_les_cases_sous_condition(f: LaFiche) -> None:
    """10B-d (G2) : la recherche est faite et la commande n'est pas PRÊTE (pas prête, introuvable, base en panne, ou recherche pas jouée) : les cases des lignes lues sous condition sont
    ``case_sans_objet`` comme avant R1 : rien n'est changé sur des lignes que personne n'a lues. Retrouvée prête, elles restent : la porte des cases du panier les refuse et les note."""
    cases, f.sous_condition = sorted(f.sous_condition), set()
    for c in cases:
        f.fiche.pop(c, None)
    f.ecartees |= set(cases)
    f.refus.append(B.refus_sans_objet(cases))


async def _appliquer(f: LaFiche) -> None:
    """Les cases dans l'ordre du code, chacune par son opération nommée."""
    if "ajouter" in f.deja_faites:
        _ranger_la_fiche_refaite(f)
    if f.sous_condition and (contrat.CASE_RETROUVER in f.ecartees or contrat.CASE_RETROUVER in f.deja_faites or contrat.CASE_RETROUVER not in f.fiche):
        _ecarter_les_cases_sous_condition(f)  # la recherche ne se joue pas dans cette fiche : rien ne dit que la commande est prête
    if await _appliquer_les_cases(f):
        return
    if f.ex.famille_de_la_vente:
        await _noter_l_autre_article(f, (f.ex.famille_de_la_vente, None, P.quantites(f.p)))  # C21 : l'ajout n'a pas joué : rien de pris, « non » (DC3)


async def _appliquer_les_cases(f: LaFiche) -> bool:
    """Chaque case, dans l'ordre ; ``True`` : la suite de la fiche est refusée (retrouver n'a rien repris)."""
    for case in _ordre_de_la_fiche(f):
        if _case_passee(f, case):
            continue
        sortie = await _appliquer_la_case(f, case)
        if sortie is None:
            continue
        r, operation = sortie
        if operation is not None:
            f.resultats.append(_resultat_public(operation, r))
            f.dernier = r
            f.bruts.append(r)
        f.ex.executees.append(case)
        if case not in contrat.CASES_A_CONFIRMER and (f.p.get(contrat.CLE_ANNULATION_A_CONFIRMER) or {}).get("tour") != f.tour:
            f.p.pop(contrat.CLE_ANNULATION_A_CONFIRMER, None)  # T80 : une autre case jouée après la question : le client a dit autre chose, la confirmation d'avant ne vaut plus
        if case == contrat.CASE_RETROUVER and f.sous_condition and not _retrouvee_prete(r):
            _ecarter_les_cases_sous_condition(f)
        if case == contrat.CASE_RETROUVER and moteur.commande_de_l_appel(f.p) is None and _refuser_la_suite_de_retrouver(f):
            return True
    return False


def _retrouvee_prete(r: Resultat) -> bool:
    """La recherche de cette fiche a retrouvé une commande PRÊTE (le fait du moteur, jamais une clé d'un tour d'avant)."""
    return r.statut == "OK" and (r.faits or {}).get("ou_en_est") == "prete"


def _refuser_la_suite_de_retrouver(f: LaFiche) -> bool:
    """10B-c (E7) : retrouver n'a rien repris dans le panier (commande prête, finie, introuvable, base en panne) : les cases qui suivent dans la même fiche (le panier,
    l'annulation, les informations) ne s'exécutent pas, jamais sur une commande neuve que la personne n'a pas demandée ; le refus ``commande_pas_modifiable`` les rend au
    modèle, avec les faits de la recherche. ``True`` : il reste des cases, elles sont refusées."""
    ordre = ordre_des_cases(f.fiche)
    restantes = [c for c in ordre[ordre.index(contrat.CASE_RETROUVER) + 1:] if c not in f.ecartees and c not in f.deja_faites]
    if not restantes:
        return False
    _noter_la_demande_sur_une_prete(f, restantes)
    f.refus.append(B.refus("commande_pas_modifiable", restantes, a_faire=(
        "rien n'est exécuté des cases refusées : la commande cherchée n'est pas reprise (faits de retrouver_une_commande_enregistree) ; "
        "dis-lui avec tes mots où elle en est, puis demande-lui ce qu'elle veut")))
    return True


# --------------------------------------------------------------------------- 3. conclure

async def _proposition_apres_les_cases(f: LaFiche) -> None:
    """Les articles gardés faute de mode ou d'adresse sont pris quand la même fiche les pose : la vente en plus suit ce premier article pris ; hors zone, le refus de
    la zone reste le fait de la fiche et la proposition porte la question (B12, conversation 2)."""
    dernier = f.dernier
    pris = bool(P.lignes_prises_depuis(f.p, f.lignes_au_debut))  # L4-7 (C10 ; audit 1 : une ligne déjà là où l'article s'ajoute compte aussi) : à la fin du tour où un article est pris, jamais après un « non merci » seul
    if (pris and dernier is not None and dernier.statut in ("OK", "RETENU", "HORS_ZONE") and not dernier.manque and not CONV.question_de(f.p) and "c_est_tout" not in f.ex.executees):
        proposition = await vente_en_plus_apres_le_premier_article(f.source, f.p, f.regles, Resultat("OK", {}, ""), f.appelant.appel_id)
        if proposition is not None:
            f.resultats.append(_resultat_public("proposition", proposition))
            RQ.ouvrir(f.p, _question_de(proposition, 0, f.tour, f.p))  # sa question est au registre : elle est posée, quel que soit le résultat qui reste celui de la fiche
            if dernier.statut != "HORS_ZONE":
                f.dernier = proposition  # hors zone, le refus reste le fait de la fiche (B12, conversation 2)


async def _changement_apres_l_enregistrement(f: LaFiche) -> None:
    # CMD-11, coordinateur 03/12 22 h 20 : un « non » de la même fiche a remis la version accordée : un changement incomplet ou refusé ensuite revient à ELLE, jamais au panier
    # d'avant la fiche (qui défaisait le « non » dans le panier, la base gardant la version accordée) ; après, panier, base et version accordée sont égaux
    p, avant = f.p, (f.version_revenue if f.version_revenue is not None else f.avant_enregistree)
    if (avant is None or moteur.commande_de_l_appel(p) is None or not P.commande_changee(p)
            or (P.a_completer(p) and moteur.manque_pour_remplacer(f.source, p) is None)):
        # une ligne qui attend sa réponse (sa taille) ne part pas : elle part avec sa réponse ; le panier redevenu la commande enregistrée ne change rien ; un panier vidé en diffère (RC8).
        # 7c (Pierre A2, B4 M2) : un manque (l'adresse d'une livraison) se constate d'abord, même quand une ligne attend : rien ne change, le panier redevient celui d'avant
        return
    # RC8 : tout retirer d'une commande enregistrée, c'est l'annuler (DC4, M2) : rien ne change, la confirmation est posée
    # E10, 8b-1b (E4, T13, T18) : la commande de cet appel, déjà enregistrée, a changé (lignes, mode, adresse, note, consigne, prénom) : sa ligne est réécrite en base (ou rien ne change, avec la raison)
    recue = copy.deepcopy(p.get("commande_enregistree"))  # CMD-11 : ce que la base a juste avant cette écriture (un « non » de la même fiche l'a déjà remise : jamais le panier d'avant la fiche)
    f.dernier = await moteur.changer_commande_enregistree(f.source, p, f.regles, f.appelant, avant)
    ecrite = f.dernier.statut in STATUTS_ENREGISTRES and bool(f.dernier.faits.get("remplace"))
    public = _resultat_public("changer_la_commande_enregistree", f.dernier)
    if ecrite and (moteur.commande_de_l_appel(avant) or {}).get("total") == (f.dernier.faits or {}).get("total"):
        # F4 (RC3) : le total n'a pas changé (l'heure seule, le prénom…) : il n'est pas dans les faits du modèle, qui le redirait ; le résultat brut le garde (portail, SMS)
        public = {**public, "faits": {k: v for k, v in (public.get("faits") or {}).items() if k != "total"}}
    f.resultats.append(public)
    if ecrite:
        _perimer_la_question_d_annulation(p)
    if f.dernier.statut == "INCOMPLETE" and f.dernier.manque == "articles":
        RQ.demander_l_annulation(p)  # B4 (M2) + DC4 : tout retirer d'une commande enregistrée, c'est l'annuler : rien n'a changé, la confirmation en deux temps est posée
    elif ecrite and moteur.retenir_la_version_d_avant(p, recue, question_ouverte=_changement_a_relire_ouvert(p)):
        # CMD-11 : écrit tout de suite ; « c'est bon ? » : un « non » remet la version accordée (en base et dans le panier). Second audit : déjà ouverte (un changement de plus sans
        # réponse), elle renaît dans ce tour : la nouvelle version se relit, la référence ne bouge pas. Reprise 3 (Q-N4) : une question NEUVE à chaque changement (jeton, numéro)
        RQ.ouvrir_le_changement(p, f.tour)
    if isinstance(p.get(contrat.CLE_VERSION_A_RELIRE), dict) and p[contrat.CLE_VERSION_A_RELIRE] == p.get("commande_enregistree"):
        # CMD-11 (famille) : le changement ramène la base à la version accordée (« non, finalement une seule », ou la commande d'un autre appel retrouvée telle quelle) : il n'y a
        # plus rien à confirmer, la question tombe avec sa garde (un « non » n'écrirait rien, ou écrirait une neuve identique)
        p.pop(contrat.CLE_VERSION_A_RELIRE)


def _perimer_la_question_d_annulation(p: dict[str, Any]) -> None:
    """F14 (Q-N6, appliquée en attendant Pierre ; même règle que Q-N4) : une nouvelle version de la commande enregistrée est écrite : la question de son annulation, posée avant, ne vaut
    plus (un « oui » qui la cite est refusé, ``question_inconnue``) ; le client redit « annulez » s'il le veut toujours."""
    for q in [q for q in (CONV.de(p).get(RQ.CLE_DES_QUESTIONS) or {}).values() if isinstance(q, dict) and q.get("type") == RQ.TYPE_ANNULATION]:
        RQ.fermer(p, q)


def _changement_a_relire_ouvert(p: dict[str, Any]) -> bool:
    """CMD-11 : la question « c'est bon ? » d'un changement est au registre, sans « oui » ni « non » (sa référence vaut encore)."""
    return any(isinstance(q, dict) and q.get("type") == RQ.TYPE_CHANGEMENT_A_RELIRE for q in (CONV.de(p).get(RQ.CLE_DES_QUESTIONS) or {}).values())


def _la_fin_est_due(f: LaFiche) -> str | None:
    """Décidé une fois, d'après l'étape et ce que la fiche a fait : la commande doit-elle être menée à sa fin ? Rend l'opération qui le dit au modèle, ou ``None``.
    « c'est tout » ; la relecture posée qui a cessé de valoir (B12, conversation 3) ; l'heure dite pendant « je vous la prépare pour … ? » (B1) ; l'accord qui valait
    et que la fiche a retiré, ou qui vaut avec un règlement, un numéro, un prénom ou une consigne dits (le code ne repose pas ce qui est accordé)."""
    p, ex = f.p, f.ex.executees
    if "c_est_tout" in ex or _relecture_a_relancer(p, f.question_avant, f.etat_avant, ex):
        return "c_est_tout"
    if (f.question_avant or {}).get("type") == "heure_proposee" and f.etat_avant in (ETAPE.A_CLORE, ETAPE.A_RELIRE) and p.get("heure_voulue"):  # A_RELIRE : l'heure refusée a laissé la relecture posée dessous (ligne 12)
        return "c_est_tout"
    ecartees = f.ecartees | f.deja_faites
    de_fin = any(f.fiche.get(k) not in (None, "") and k not in ecartees for k in (*contrat.CASES_DE_FIN, "consigne_livreur"))
    if de_fin and any(c in ex for c in INFORMATIONS) and ETAPE.accord(p) and not ETAPE.finie(p):
        return "enregistrer"
    if _accord_a_redonner(p, f.etat_avant) and "reponse" in ex and f.dernier is not None:
        return "enregistrer"
    return None


async def _rouvrir_pour_l_allergie(f: LaFiche) -> bool:
    """8b-3 R1 (décision d'Evan 24/11 17 h 45) : une allergie notée APRÈS le « oui » (commande enregistrée) retire l'accord : le blocage d'allergie du métier rend ses faits au modèle
    (la relecture repart, même numéro) ; sans nouvel accord, la fin de l'appel n'envoie rien (E3). ``True`` : la fiche s'arrête là."""
    if not ETAPE.enregistree(f.p) or not f.p.get("lignes"):
        return False
    attente = await prealable_du_metier(f.source, f.p, f.regles)
    if attente is None:
        return False
    f.dernier = attente
    f.resultats.append(_resultat_public("allergie", attente))
    f.bruts.append(attente)
    return True


async def _mener_a_la_fin_de_la_fiche(f: LaFiche) -> None:
    """UN SEUL ``finaliser`` par fiche (C7), appelé ici et nulle part ailleurs ; le résultat est celui de la fiche. S'il lâche, « c'est tout » n'est pas dit fait."""
    if await _rouvrir_pour_l_allergie(f):
        return
    operation = _la_fin_est_due(f)
    if operation is None:
        return
    try:
        f.dernier = await mener_a_la_fin(f.source, f.p, f.regles, f.appelant, confirmer=_accord_a_redonner(f.p, f.etat_avant))
    except Exception:
        if "c_est_tout" in f.ex.executees and operation == "c_est_tout":
            f.ex.executees.remove("c_est_tout")  # la panne dit les cases faites : celle-ci ne l'est pas (RC13)
        raise
    f.resultats.append(_resultat_public(operation, f.dernier))
    f.bruts.append(f.dernier)


async def _conclure(f: LaFiche) -> None:
    """Ce que la fiche appliquée laisse à faire : la vente en plus, la relecture qui repart, le changement d'une commande enregistrée, l'accord ; puis la question née de ce tour."""
    noter_les_cases(f.p, f.tour, {c: v for c, v in f.fiche.items() if c not in f.ecartees and c not in f.deja_faites and "*" not in f.ecartees})
    await _proposition_apres_les_cases(f)
    if await _rouvrir_pour_l_allergie(f):  # C1 (point 5, piège 35) : le préalable d'allergie se joue AVANT d'écrire un changement : jamais « changement noté » pour une neuve qu'il défait aussitôt
        return
    await _changement_apres_l_enregistrement(f)
    await _mener_a_la_fin_de_la_fiche(f)


def _relecture_a_reposer(f: LaFiche) -> bool:
    """Une fiche qui ne change rien (rien d'appliqué, rien de refusé : seule la réponse implicite du code) alors que la relecture née à un tour d'avant attend sans que sa phrase du total soit partie à la voix (``relecture_entendue`` :
    refus de la fiche à ce tour-là, relance ratée, coupure) : le code la redonne dans ce tour, comme ``_dire_c_est_tout`` redonne l'heure proposée. Jamais dans le tour où elle est née : sa phrase réglée suit alors la table de la parole."""
    q = f.question_avant
    rien_applique = bool(f.reponse and f.reponse.get("implicite")) and all(r.get("operation") == "reponse" for r in f.resultats)  # seule la réponse implicite du code : la fiche n'a rien dit d'autre
    return bool(q and q.get("type") == "relecture" and q.get("nee_au_tour") != f.tour and rien_applique and not f.refus and not moteur.relecture_entendue(f.p))


def _question_a_reposer(f: LaFiche) -> bool:
    """Q-N4 (Pierre 03/12 14 h 56) : la question du changement ou de l'annulation a reçu un « oui » qui ne vaut pas (``QUESTION_PAS_ENTENDUE``) : elle est reposée dans ce tour."""
    q = f.question_avant
    return bool(q and q.get("type") in RQ.QUESTIONS_A_ENTENDRE and any((r.faits or {}).get(RQ.QUESTION_PAS_ENTENDUE) for r in f.bruts))


def _poser_la_question(f: LaFiche) -> dict[str, Any] | None:
    """B1 : la question née de ce tour entre au registre ; UNE seule est posée, la première dont la condition est vraie (``registre.choisir``). Rend celle qui est née dans ce tour."""
    p, tour, dernier = f.p, f.tour, f.dernier
    q = _question_de(dernier, 0, tour, p) if dernier is not None else None
    if dernier is not None and dernier.statut in STATUTS_ENREGISTRES:
        f.ctx.enregistrement = dernier  # le résultat brut (dates comprises), lu par le flux du portail et le SMS
    redonnee = _dire_c_est_tout(p, q, f.ex.executees)
    if not RQ.est_deja_ouverte(p, q):
        RQ.ouvrir(p, q)  # celle d'un article en doute est déjà au registre, ouverte à l'article (D25)
    if redonnee:
        RQ.redonner(p, q, tour)  # 7c : « c'est tout » redonne l'heure proposée dans ce tour (n° 45), le modèle la repose
    for refus in (r for r in f.bruts if r.manque in MANQUES_REFUSES_DE_QUESTION and statut_qui_refuse(r.statut)):
        manque = _question_de(refus, 0, tour, p)  # ligne 12 : l'heure refusée est posée avant la relecture, le modèle dit le refus puis la demande
        if manque is not None and not RQ.est_deja_ouverte(p, manque):
            RQ.ouvrir(p, manque)
    if _relecture_a_reposer(f) or _question_a_reposer(f):
        # la relecture jamais entendue est redonnée dans ce tour : son total réglé suit la phrase du modèle (``_phrase_du_total``) ; Q-N4 : la question du changement ou de
        # l'annulation dont le « oui » n'a pas valu (jamais entendue) aussi : le modèle la repose
        RQ.redonner(p, f.question_avant, tour)
    attente = moteur.question_de_la_ligne_en_attente(p)
    posee = RQ.choisir(p, tour, [_question_de(attente, 0, tour, p)] if attente is not None else [])
    avant = f.question_avant
    # née dans ce tour : posée maintenant pour la première fois, ou reposée avec un autre objet (une relecture qui repart) ; dite par le code si c'est sa forme
    return posee if posee is not None and (not avant or CONV.identite_de_la_question(posee) != CONV.identite_de_la_question(avant) or posee.get("nee_au_tour") == tour) else None


CLE_RELECTURES_DU_TOTAL = "relectures_du_total"  # 7c : au journal du dit, le nombre de relectures dont le code a dit le total (le rang de sa variante)


def _phrase_du_total(ctx: Any, p: dict[str, Any], nee: dict[str, Any] | None) -> str | None:
    """C6 : la phrase réglée du total que le code dit après la relecture du modèle (motif ``total_relecture`` ou ``total_apres_correction``, ``{total}`` remplacé, rien d'autre) ;
    ``None`` sans relecture née dans ce tour. Elle tourne d'une relecture à l'autre (Q3 = A). Le jeton de la relecture est noté à l'état du tour : l'accord ne vaut que si cette phrase est DITE."""
    if nee is None or nee.get("type") != "relecture":
        return None
    relecture = p.get("relecture") or {}
    motif = relecture.get("motif_du_total")
    if not motif or relecture.get("total") is None:
        return None
    # 7c : le rang compte les relectures (une par tour), jamais la parité de la version du panier (un remplacement en ajoute deux : la même variante revenait)
    rang = J.noter(p, CLE_RELECTURES_DU_TOTAL, nee.get("nee_au_tour")) - 1
    phrase = phrase_du_code(ctx, motif, rang, total=montant_en_lettres(relecture["total"]), frais_inconnus=bool(relecture.get("frais_inconnus")))
    fiche = getattr(ctx, "fiche", None)
    if phrase and isinstance(fiche, dict):
        etat = PAROLE.etat_du_tour(fiche)
        etat.total_a_dire = {"jeton": relecture.get("jeton"), "texte": phrase}
        PAROLE.garder(fiche, etat)
    return phrase


def _phrase_du_rendu(ctx: Any, p: dict[str, Any], dernier: Resultat | None) -> str | None:
    """C6 n° 5 : la phrase réglée du rendu de monnaie (motif ``rendu_de_monnaie``, ``{billet}`` et ``{monnaie}`` en lettres, rien d'autre), lue sur les faits de l'enregistrement de ce tour ;
    ``None`` sans monnaie à rendre. Elle tourne d'une commande à l'autre (Q3 = A)."""
    rendu = (dernier.faits or {}).get("rendu") if dernier is not None and dernier.statut in STATUTS_ENREGISTRES else None
    if not isinstance(rendu, dict) or not rendu.get("monnaie"):
        return None
    return phrase_du_code(ctx, RENDU_DE_MONNAIE, int(p.get("version") or 0), frais_inconnus=bool((dernier.faits or {}).get("frais_inconnus")), billet=montant_en_lettres(int(rendu["billet"])), monnaie=montant_en_lettres(int(rendu["monnaie"])))


def _phrase_de_confirmation(ctx: Any, p: dict[str, Any]) -> str | None:
    """PE-2 (Q4) : la phrase réglée « C'est enregistré. » (motif ``confirmation_reglee``, aucune variable), la confirmation de secours de la commande enregistrée. Le motif est verrouillé : jamais éteint, seul son texte se règle."""
    return phrase_du_code(ctx, CONFIRMATION_REGLEE, int(p.get("version") or 0))


def _phrase_du_changement(ctx: Any, p: dict[str, Any], dernier: Resultat | None) -> str | None:
    """C6 n° 6 : la phrase réglée du nouveau total d'une commande enregistrée puis changée (motif ``total_apres_changement``, ``{total}`` en lettres, rien d'autre) ; ``None`` hors d'un
    changement, ou sans total connu. Elle tourne d'un changement à l'autre (Q3 = A)."""
    total = (p.get("enregistree") or {}).get("total")
    if dernier is None or dernier.statut not in STATUTS_ENREGISTRES or not dernier.faits.get("remplace") or total in (None, ""):
        return None
    return phrase_du_code(ctx, TOTAL_APRES_CHANGEMENT, int(p.get("version") or 0), frais_inconnus=bool(dernier.faits.get("frais_inconnus")), total=montant_en_lettres(int(total)))  # DC-1 : frais inconnus, le total est dit hors frais


def _phrase_du_changement_relu(ctx: Any, p: dict[str, Any], dernier: Resultat | None, nee: dict[str, Any] | None) -> str | None:
    """CMD-11 (coordinateur 03/12 13 h 12 : C6 n° 6, décision d'Evan 25/11 9 h 30, ``30-contrats.md``) : la question « c'est bon ? » d'un changement naît dans ce tour ; le CODE dit le
    nouveau total et la pose, comme la relecture d'une correction (motif ``total_apres_correction``, ``{total}`` en lettres, rien d'autre ; frais inconnus : hors frais) ; ``None`` sinon."""
    if nee is None or nee.get("type") != RQ.TYPE_CHANGEMENT_A_RELIRE or _phrase_du_changement(ctx, p, dernier) is None:
        return None
    total = int(p["enregistree"]["total"])
    return phrase_du_code(ctx, TOTAL_APRES_CORRECTION, int(p.get("version") or 0), frais_inconnus=bool(dernier.faits.get("frais_inconnus")), total=montant_en_lettres(total))


def _phrase_du_numero_de_commande(ctx: Any, p: dict[str, Any], dernier: Resultat | None) -> str | None:
    """Reprise R1 de 8b-1b : la phrase réglée du nouveau numéro de commande (motif ``numero_de_commande_change``, ``{numero}`` remplacé, rien d'autre), quand le changement de ce tour
    a changé le numéro court (``remplace`` : celui d'avant) ; ``None`` sinon. CMD-11 reprise 3 (moyen 2) : le « non » qui ramène un autre numéro (``CLE_NUMERO_REFUSE``) : la même
    phrase, avec le numéro qui revient."""
    if dernier is not None and dernier.faits.get(CLE_NUMERO_REFUSE) and dernier.faits.get("numero_court"):
        return phrase_du_code(ctx, NUMERO_DE_COMMANDE_CHANGE, int(p.get("version") or 0), numero=str(dernier.faits["numero_court"]))
    if dernier is None or dernier.statut not in STATUTS_ENREGISTRES or not dernier.faits.get("remplace"):
        return None
    numero = dernier.faits.get("numero_court")
    if not numero or numero == dernier.faits.get("remplace"):
        return None
    return phrase_du_code(ctx, NUMERO_DE_COMMANDE_CHANGE, int(p.get("version") or 0), numero=str(numero))


def jeton_du_numero_dicte(p: dict[str, Any]) -> str | None:
    """F15 (Q-N6, appliquée en attendant Pierre ; même règle que ``relecture_entendue``) : l'identité de la relecture du numéro dicté, le numéro lui-même : une nouvelle dictée est une
    nouvelle relecture, qui doit être entendue avant que son « oui » vaille. ``None`` sans numéro."""
    tel = (p.get("client") or {}).get("telephone")
    return f"{RQ.TYPE_DU_NUMERO_DICTE}:{tel}" if tel else None


def jeton_du_numero_affiche(p: dict[str, Any]) -> str:
    """Q-N6 (Pierre 04/12 10 h 19 ; même règle que ``jeton_du_numero_dicte``) : l'identité de la question du numéro qui s'affiche, une par proposition (``numero_propose`` du journal
    du dit : reproposé après un refus, c'est une nouvelle question, qui doit être entendue à son tour)."""
    return f"{moteur.TYPE_DE_LA_QUESTION_DU_NUMERO}:{J.fois(p, CLE_NUMERO_PROPOSE)}"


def _question_a_entendre(fiche: dict[str, Any], p: dict[str, Any], nee: dict[str, Any] | None, textes: dict[str, Any], *, quand_d_avant: str | None = None) -> None:
    """Q-N4 (Pierre 03/12 14 h 56 ; coordinateur 15 h 08) : la question du changement ou de l'annulation née (ou reposée) dans ce tour sera ENTENDUE quand ce qui part à la voix la
    porte : la phrase réglée du code qui la pose (le nouveau total et « c'est bon ? »), sinon la phrase du modèle qui pose une question (sa forme) et dit les valeurs exigées (l'heure,
    le montant). Noté à l'état du tour, comme la relecture (``parole.noter_le_total_dit``) ; un « oui » ne vaut que pour elle (``repondre_a_la_question``).
    F7 : à sa naissance, ce qui la rend entendue est gardé à la question du registre (``CLE_CE_QUI_S_ENTEND``) ; reposée, elle se redit avec (``textes_du_code``).
    Q-N14 (R-G 4 de L4-7) : à sa naissance, l'heure que le changement remplace (``quand_d_avant``) est gardée avec (``avant_le_changement``), rendue quand elle est reposée.
    F15 : la relecture du numéro dicté, que le code dit lui-même (DC10), est entendue quand sa phrase part à la voix (jeton : ``jeton_du_numero_dicte``)."""
    etat = PAROLE.etat_du_tour(fiche)
    if nee is not None and nee.get("type") == RQ.TYPE_DU_NUMERO_DICTE and nee.get("texte") and jeton_du_numero_dicte(p):
        etat.total_a_dire = {"jeton": jeton_du_numero_dicte(p), "texte": str(nee["texte"])}
        PAROLE.garder(fiche, etat)
        return
    if nee is None or nee.get("type") not in (*RQ.QUESTIONS_A_ENTENDRE, moteur.TYPE_DE_LA_QUESTION_DU_NUMERO) or not nee.get("jeton"):
        return  # Q-N6 : la question du numéro qui s'affiche, posée par le modèle avec ses mots, est entendue comme celles du changement et de l'annulation
    suffixe = str(textes.get("suffixe") or "")
    exiges = textes.get("chiffres_exiges") if isinstance(textes.get("chiffres_exiges"), dict) and textes.get("chiffres_exiges") else None
    etat.total_a_dire = ({"jeton": nee["jeton"], "texte": suffixe} if PAROLE.pose_une_question(suffixe)
                         else {"jeton": nee["jeton"], "texte": "", "exiges": exiges, "question": True})
    PAROLE.garder(fiche, etat)
    ouverte = (CONV.de(p).get(RQ.CLE_DES_QUESTIONS) or {}).get(nee.get("objet"))
    if nee.get("type") == RQ.TYPE_CHANGEMENT_A_RELIRE and isinstance(ouverte, dict) and CLE_CE_QUI_S_ENTEND not in ouverte:
        # la phrase réglée du code a dit le nouveau total : reposée, le modèle le redit (exigé) ; sinon les valeurs exigées de sa phrase (l'heure)
        montant = RQ.montant_enregistre_dit(p)
        ouverte[CLE_CE_QUI_S_ENTEND] = {"exiges": {"montant": montant} if PAROLE.pose_une_question(suffixe) and montant else dict(exiges or {})}
        _garder_l_heure_d_avant(ouverte[CLE_CE_QUI_S_ENTEND], quand_d_avant)


def _garder_l_heure_d_avant(entendue: dict[str, Any], quand_d_avant: str | None) -> None:
    """Q-N14 (R-G 4 de L4-7 ; Q-N13) : la question d'un changement d'heure garde l'heure d'avant, un fait que le modèle peut dire (« de … à … ») quand il la repose."""
    quand = entendue["exiges"].get("quand")
    if quand and quand_d_avant and quand_d_avant != quand:
        entendue[DU.CLE_AVANT_LE_CHANGEMENT] = {"quand_dit": quand_d_avant}


def _textes_de_la_fiche(f: LaFiche, nee: dict[str, Any] | None) -> list[tuple[int, str]]:
    """Ce que le code dit lui-même au retour de la fiche (rangé dans la fiche de l'appel : la relecture, la confirmation, le fait accompli) ; rend les consignes du retour avec leur rang.
    Un refus (hors zone, article inconnu, heure…) n'est jamais dit par le code : le modèle le dit d'après les faits (``refus_de_la_fiche``), le journal de ce qui est dit dit
    s'il l'a déjà entendu (une issue, puis la sortie)."""
    ctx, p, dernier, tour = f.ctx, f.p, f.dernier, f.tour
    annulation = next((r for r in reversed(f.bruts) if r.faits.get("annulee") or r.faits.get("commande_annulee")), None)
    if annulation is not None and (p.get("annulee") or (f.fiche_qui_vide and _panier_vide_apres_l_annulation(p))):
        # § 17 l.407 : annulée dans cette fiche et le panier finit vide (un mode ou « c'est tout » qui suit n'y change rien) : le fait dit est l'annulation, jamais le dernier geste.
        # T43 : un mode qui suit l'annulation d'un panier déjà vide (« je répète : annulez, en livraison ») : rien n'est annulé de neuf, l'annulation n'est pas redite (RC3)
        dernier = annulation
    avant = f.version_revenue if f.version_revenue is not None else f.avant_enregistree  # F8 : après un « non » de la même fiche, le total d'avant est celui de la version revenue
    textes = textes_du_code(p, dernier, nee, f.refus, deja_enregistree=f.phase_d_avant == RQ.ENREGISTREE,
                            total_d_avant=(moteur.commande_de_l_appel(avant) or {}).get("total") if avant else None,
                            question_apres=getattr(f.regles, "question_apres_enregistrement", None), phrase_du_total=_phrase_du_total(ctx, p, nee),
                            phrase_du_rendu=_phrase_du_rendu(ctx, p, dernier), phrase_du_changement=_phrase_du_changement(ctx, p, dernier),
                            phrase_du_numero=phrase_du_numero_retenu(ctx, dernier.faits if dernier is not None else None, int(p.get("version") or 0)),
                            phrase_de_confirmation=_phrase_de_confirmation(ctx, p), phrase_du_numero_de_commande=_phrase_du_numero_de_commande(ctx, p, dernier),
                            phrase_du_changement_relu=_phrase_du_changement_relu(ctx, p, dernier, nee))
    refusants = refusants_de_la_fiche(f)
    faits = consignes_des_faits([*f.bruts, *([f.dernier] if f.dernier is not None else [])])  # point 14 : un fait de 10B-c n'est jamais sans consigne
    textes_d_abord = {A_FAIRE_DES_FAITS[k] for k in FAITS_DITS_D_ABORD}
    # coordinateur 03/12 22 h 58 : « reste comme avant » d'abord, puis « changée » avec son total. F9 : au rang d'un fait à dire (``REFUS_A_DIRE``, comme le minimum ou la remise), il
    # passe aussi avant la question de l'annulation, du vidage ou d'un refus (``une_consigne`` range par rang) : « Je garde votre margherita. Vous voulez l'annuler ? »
    d_abord = [(C.REFUS_A_DIRE, texte) for _, texte in faits if texte in textes_d_abord]
    # F9 (coordinateur 04/12 02 h 14) : la sortie (« laisser un message à l'équipe ») remplace le rang « refus » ; la même consigne est aussi posée au dernier rang, que la sortie
    # garde : le client apprend toujours que sa commande reste comme avant (le doublon est retiré à l'assemblage, ``consignes.en_une_phrase``)
    d_abord += [(C.RESTE, texte) for _, texte in d_abord]
    consignes: list[tuple[int, str]] = list(d_abord)
    if heures_a_dire(f) and nee is None:
        consignes.append((C.QUESTION, A_FAIRE_DE_L_HEURE))
    if nee is None and any(r.statut == "INCOMPLETE" and r.manque == "adresse" and (r.faits or {}).get("raison") == "changement_incomplet" for r in f.bruts + [f.dernier] if r is not None):
        consignes.append((C.QUESTION, A_FAIRE_DE_L_ADRESSE_DU_CHANGEMENT))  # F10 : la livraison sans adresse d'une commande enregistrée : l'adresse se demande
    if textes.get("a_faire"):
        consignes.append((C.RESTE, str(textes["a_faire"])))  # C6 n° 5 et 6 : le modèle dit le fait accompli, le code la suite
    if textes.get("a_faire_du_numero"):
        consignes.append((C.RESTE, str(textes["a_faire_du_numero"])))  # 8b-2 : le numéro change, le code le dit après la phrase du modèle ; sa consigne est rangée à part, ``une_consigne`` les met dans l'ordre
    consignes.extend(x for x in faits if x[1] not in textes_d_abord)
    if refusants:  # C5 : le refus se lit sur les refusants, plus sur le texte de secours (une suggestion vide garde sa consigne)
        # Le refus se dit une fois comme un fait (B3, M5, C7, DF7) ; redit, le journal donne l'issue, puis la sortie. Une question née avec le refus se dit d'une seule voix avec lui.
        etape = J.fait_redit(p, " ".join(J.identite_du_refus(r) for r in refusants), tour, _seuil_de_sortie(ctx))
        if etape in (J.ISSUE, J.SORTIE) or (etape != J.PREMIERE and nee is None):
            consignes.append(_consigne_du_journal(etape))  # déjà dit : l'issue, puis la sortie (rien de plus dans le même tour)
        else:
            consignes.append((C.REFUS_A_DIRE, A_FAIRE_DES_REFUS_A_DIRE))
        if nee is not None and nee.get("type") not in QUESTIONS_DITES_PAR_LE_CODE:
            consignes.append((C.QUESTION, A_FAIRE_DE_LA_QUESTION))  # n° 12 : une question que le code dit (DC10) suit la phrase du modèle, il ne la pose pas
    ctx.fiche[CLE_TEXTES_DU_CODE] = textes
    _question_a_entendre(ctx.fiche, p, nee, textes, quand_d_avant=(moteur.commande_de_l_appel(avant) or {}).get("quand_dit") if avant else None)
    if textes.get("fait_accompli"):
        # C6 n° 5 : la confirmation dite par le modèle ; le journal en garde le fait (jamais redit par le code, R1). ⚠ Ordre : écrit ici, au retour de la fiche, AVANT que la parole
        # juge la phrase du modèle : ``parole_de_la_fiche._annulation_dite_ce_tour`` le relit (T43 R1 ; tenu par ``test_le_journal_du_tour_est_ecrit_avant_le_jugement``)
        J.dire_le_fait(p, textes["fait_accompli"], tour)
    poser_le_fait_bloquant(ctx.fiche, tour, METIER_DU_FAIT_BLOQUANT, [_refus_pour_le_modele(r) for r in refusants])
    return consignes


async def _dire(f: LaFiche) -> dict[str, Any]:
    """Le retour de la fiche : la question née de ce tour, ce que le code dit lui-même, l'enveloppe."""
    nee = _poser_la_question(f)
    consignes: list[tuple[int, str]] = []
    if isinstance(getattr(f.ctx, "fiche", None), dict):
        consignes = _textes_de_la_fiche(f, nee)
    retour = _enveloppe_de_la_fiche(f.p, f.resultats, f.ex.executees, f.refus, f.ecartees, f.dernier, nee, refusants_de_la_fiche(f), heures_a_dire(f))
    if consignes:
        DU.assembler(retour, DU.Du(consignes=tuple(consignes)))  # ce que le modèle doit dire, puis le reste : les consignes se combinent
    if f.article_deja_note:
        retour["faits"]["article_deja_note"] = f.article_deja_note  # T36 : un fait brut, jamais une phrase
    return retour


def consignes_des_faits(resultats: list[Resultat]) -> list[tuple[int, str]]:
    """Second audit de Pierre (point 14) : la consigne de chaque fait de ``A_FAIRE_DES_FAITS`` que ces résultats portent, une fois chacune, dans l'ordre des faits ; ceux de
    ``FAITS_DITS_D_ABORD`` en tête (coordinateur 03/12 22 h 58)."""
    consignes: list[tuple[int, str]] = []
    for fait in sorted(A_FAIRE_DES_FAITS, key=lambda x: x not in FAITS_DITS_D_ABORD):
        texte = A_FAIRE_DES_FAITS[fait]
        for r in resultats:
            valeur = r.faits.get(fait)
            a_dire = valeur is False if fait in FAITS_DITS_QUAND_FAUX else bool(valeur)
            if a_dire and (C.RESTE, texte) not in consignes:
                consignes.append((C.RESTE, texte))
    return consignes


def refusants_de_la_fiche(f: LaFiche) -> list[Resultat]:
    """TOUS les résultats de la fiche qui refusent (un article inconnu, la zone, l'heure…), lus sur l'ensemble des résultats : deux refus dans la même
    fiche sont dits tous les deux, et un refus n'est pas perdu parce qu'un autre résultat vient après. Le dernier résultat y est, s'il refuse et n'y est pas déjà."""
    tous = [*f.bruts, *([f.dernier] if f.dernier is not None and not any(f.dernier is r for r in f.bruts) else [])]
    vus: set[str] = set()
    refusants = []
    for r in tous:
        if r.statut in STATUTS_QUI_REFUSENT and J.identite_du_refus(r) not in vus:
            vus.add(J.identite_du_refus(r))
            refusants.append(r)
    return refusants


def _a_faire_de_la_proposition(q: dict[str, Any]) -> str:
    """D33 (B9 § 2 point 4 ; B10 § 1 point 4) : la proposition née dans ce tour est posée par le modèle, avec ses mots. L4-7 (geste 11) : une consigne générique, sans mot
    du métier : ce que donne ``faits.vente`` (ses idées, jamais leur prix). Décision d'Evan 30/11 : un prix se dit seulement si la personne le demande (une idée unique :
    ``faits.proposition_a_poser``). Une proposition offerte n'a pas de prix. Une consigne au modèle, jamais une phrase à la voix."""
    if q.get("offerte"):
        return "propose-lui en une question, avec tes mots, ce que donne faits.vente, offert"
    return "propose-lui en une question, avec tes mots, ce que donne faits.vente (ses idées, sans prix) : tu dis un prix seulement si elle le demande"


def _faits_de_la_fiche(p, bloquant, dernier, refusants, heures, nee) -> dict[str, Any]:
    """Les faits que la fiche rend au modèle : le panier, le refus du module, les refus de la fiche, l'heure qui manque, le montant d'une annulation à confirmer, le prix d'une
    proposition à poser."""
    faits: dict[str, Any] = {"panier": en_json(P.resume(p))}
    if J.dit_a_un_tour_d_avant(p, J.FERMETURE):
        faits["fermeture_dite"] = True  # 7b-C4 : un fait simple : déjà dite dans cet appel, le modèle ne la redit pas ; T2 (C7) : pas au tour qui l'apprend, il l'annonce
    if bloquant:
        faits["fait_bloquant"] = {"statut_du_module": dernier.statut, "manque": dernier.manque}
    elif refusants:
        faits["fait_bloquant"] = {"statut_du_module": refusants[0].statut, "manque": refusants[0].manque}
    if refusants:
        faits["refus_de_la_fiche"] = [_refus_pour_le_modele(r) for r in refusants]  # tous les refus de la fiche, avec la question ouverte du registre : le modèle dit les deux
    if heures:
        faits["heure_a_dire"] = [_refus_pour_le_modele(r) for r in heures]  # ce qui manque de l'heure voulue : le modèle le demande avec ses mots
    visee = moteur.commande_visee_par_l_annulation(p)  # R1 : la commande de l'appel, ou celle qu'une allergie a gardée
    if nee is not None and nee.get("type") == RQ.TYPE_ANNULATION and (visee or {}).get("total") is not None:
        faits["annulation_a_confirmer"] = {"montant": visee["total"]}  # DC4 (Q2 = A) : le modèle pose la question, le montant est un fait que la barrière des chiffres laisse passer
    a_confirmer = _changement_a_confirmer(p, nee)
    if a_confirmer:
        faits["changement_a_confirmer"] = a_confirmer
    if nee is not None and nee.get("type") == "proposition" and nee.get("ecart_par_article") and not nee.get("offerte"):
        faits["proposition_a_poser"] = {"article": nee.get("article_propose"), "ecart_par_article": nee["ecart_par_article"], "quantite": nee.get("quantite") or 1}  # Q-N19 : la taille au-dessus dit l'écart par article, jamais un prix d'article
    elif nee is not None and nee.get("type") == "proposition" and nee.get("prix") and not nee.get("offerte"):
        faits["proposition_a_poser"] = {"article": nee.get("article_propose"), "prix": nee["prix"]}  # le prix, en centimes : un fait que le modèle dit seulement si on le lui demande (décision d'Evan 30/11)
    return faits


def _changement_a_confirmer(p: dict[str, Any], nee: dict[str, Any] | None) -> dict[str, Any] | None:
    """F7 : la question du changement reposée redit ce qui la rend entendue : le nouveau total (comme DC4), ou l'heure (un fait que le modèle dit tel quel) ; Q-N14 (R-G 4 de L4-7) :
    avec l'heure d'avant, gardée à la naissance de la question (``avant_le_changement``)."""
    entendue = ((nee or {}).get(CLE_CE_QUI_S_ENTEND) or {}) if nee is not None and nee.get("type") == RQ.TYPE_CHANGEMENT_A_RELIRE else {}
    exiges = entendue.get("exiges", {})
    if exiges.get("montant") and (p.get("enregistree") or {}).get("total") is not None:
        return {"total": p["enregistree"]["total"]}
    if not exiges.get("quand"):
        return None
    if entendue.get(DU.CLE_AVANT_LE_CHANGEMENT):
        return {"quand_dit": exiges["quand"], DU.CLE_AVANT_LE_CHANGEMENT: dict(entendue[DU.CLE_AVANT_LE_CHANGEMENT])}
    return {"quand_dit": exiges["quand"]}


def _a_faire_de_la_fiche(refus, executees, nee) -> Any:
    """La consigne du tour (selon la question née, jamais quand la fiche a refusé)."""
    a_faire = B.a_faire_des_refus(refus, executees)
    if nee is not None and nee.get("type") == RQ.TYPE_ANNULATION and not refus:
        a_faire = A_FAIRE_DE_L_ANNULATION
    if nee is not None and nee.get("type") == contrat.TYPE_QUELLE_COMMANDE and not refus:
        a_faire = A_FAIRE_DE_QUELLE_COMMANDE
    if nee is not None and nee.get("type") == formule_a_etapes.TYPE_DE_LA_QUESTION and not refus:
        a_faire = formule_a_etapes.A_FAIRE
    if nee is not None and nee.get("type") == "proposition" and not refus:
        a_faire = _a_faire_de_la_proposition(nee)
    if nee is not None and nee.get("type") == "relecture" and not refus:
        a_faire = A_FAIRE_DE_LA_RELECTURE
    if nee is not None and nee.get("type") == "numero_affiche" and not refus:
        a_faire = A_FAIRE_DU_NUMERO_AFFICHE
    return a_faire


def _enveloppe_de_la_fiche(p, resultats, executees, refus, ecartees, dernier, nee=None, refusants=(), heures=()) -> dict[str, Any]:
    from api.services.actions_communes.enveloppe import Question

    q = CONV.question_de(p)
    question = None
    if isinstance(q, dict):
        reponses = formule_a_etapes.REPONSES if q["type"] == formule_a_etapes.TYPE_DE_LA_QUESTION else (("autre",) if q["type"] == contrat.TYPE_QUELLE_COMMANDE else None)  # FOR2 : son choix, dans valeurs (B10) ; Pierre 1 : pas de réponse, la case de recherche
        question = Question(q["id"], q["type"], q.get("texte") or "", *((reponses,) if reponses else ()))
    bloquant = (dernier is not None and (statut_qui_refuse(dernier.statut) or dernier.statut in ("INCOMPLETE", STATUT_MINIMUM))  # C2 : tout refus du module (liste d'exclusion)
                and dernier.manque not in ("relecture",))
    statut = "PARTIEL" if refus or bloquant or refusants else ("ENREGISTREE" if dernier is not None and dernier.statut in STATUTS_ENREGISTRES else ("ANNULEE" if p.get("annulee") else "FAIT"))
    if question is not None and statut == "FAIT" and q.get("type") in ("variante", "ambiguite", formule_a_etapes.TYPE_DE_LA_QUESTION, contrat.TYPE_QUELLE_COMMANDE):
        statut = "A_PRECISER"
    if question is not None and statut == "FAIT" and q.get("type") == "proposition" and (getattr(dernier, "faits", None) or {}).get("a_preciser"):
        statut = "A_PRECISER"  # Q-N22 : « oui » seul à plusieurs idées, rien n'est pris : le code dit « à préciser », jamais « fait »
    plus: dict[str, Any] = {"fiche_appliquee": bool(executees), "cases_executees": executees}
    if refus:
        plus["refus"] = refus
        plus["cases_refusees"] = sorted({c for r in refus for c in r["cases"]})
        plus["cases_non_executees_car_liees"] = sorted(ecartees - set(plus["cases_refusees"]) - {"*"})
    faits = _faits_de_la_fiche(p, bloquant, dernier, refusants, heures, nee)
    premier = refus[0] if refus else None
    a_faire = _a_faire_de_la_fiche(refus, executees, nee)
    return Enveloppe(statut, resultats=resultats, faits=faits, question=question, raison=premier["raison"] if premier else None,
                     a_faire=a_faire, plus=plus).vers_json()


async def _poser_les_informations(f: LaFiche) -> Resultat:
    """Les informations de la fiche : mode, adresse et commune ensemble (S3), consigne, heure, puis la fin (moyen, billet, téléphone, prénom)."""
    source, p, regles, fiche, ecartees = f.source, f.p, f.regles, f.fiche, f.ecartees | f.deja_faites
    garde = lambda k: fiche.get(k) if k not in ecartees else None
    r = await poser_le_mode(source, p, regles, garde("mode_de_retrait"), garde("adresse"), garde("commune"))
    if garde("consigne_livreur"):
        p["consigne_livreur"] = ConsigneLivreur(texte=str(fiche["consigne_livreur"]), source="modele").texte
    if garde("heure"):
        # E28 : l'heure est vérifiée dès qu'elle est posée, et à chaque correction (le créneau de l'heure résolue selon l'ouverture)
        avant = await moteur.remises_du_code_qui_s_appliquent(source, p, regles)  # C2-I1b : ce que le code de remise donnait à l'heure d'avant
        refus = await moteur.poser_l_heure(source, p, str(fiche["heure"]))
        r = refus or await moteur.remise_du_code_qui_tombe_a_l_heure(source, p, regles, avant) or r
    if garde("note_generale"):
        r = moteur.noter_la_commande(p, regles, str(fiche["note_generale"])) or r
    if garde(contrat.CASE_ALLERGIE):  # V10 (1t.3) : l'allergie dite, écrite par le modèle ; ``allergie_de_la_commande`` la lit avant la note du greffier
        p["allergie"] = reunir_les_allergies(p.get("allergie"), str(fiche[contrat.CASE_ALLERGIE])) or p.get("allergie")
    if garde("code_de_remise") or garde("reduction_annoncee"):  # lot 14 (OFF3) : le code dit est vérifié par le code
        r = await moteur.poser_le_code_de_remise(source, p, regles, garde("code_de_remise"), bool(garde("reduction_annoncee"))) or r
    fin = {k: garde(k) for k in contrat.CASES_DE_FIN if garde(k) not in (None, "")}
    if fin:
        P.vouloir_le_reglement(p, fin)
        r = moteur.noter_le_client(p, telephone=fin.get("telephone"), prenom=fin.get("prenom"), second_numero=fin.get("second_numero")) or r
    return r or Resultat("OK", {}, "")


async def mener_a_la_fin(source: Source, p: dict[str, Any], regles: moteur.Reglages, appelant: moteur.Appelant, confirmer: bool = False) -> Resultat:
    """La commande menée à sa fin (la relecture, puis l'enregistrement après son accord), un manque à la fois. Ne se confond pas avec ``moteur.poser_la_relecture``, qui fait la PHRASE de relecture (M7)."""
    voulu = p.get("reglement_voulu") or {}
    r = await moteur.finaliser(source, p, regles, appelant, confirmer=confirmer, moyen=voulu.get("moyen_de_paiement"), rendu_sur=voulu.get("rendu_sur"),
                               part=voulu.get("part"), moyen_reste=voulu.get("moyen_reste"))
    return r


async def annuler(source: Source, p: dict[str, Any], regles: moteur.Reglages) -> Resultat:
    """Elle ne veut plus de la commande en cours : rien n'est enregistré, aucun panier n'est laissé ouvert (A04, E9)."""
    await moteur.vider_commande(source, p, regles)
    ETAPE.transition(p, ETAPE.ANNULEE_EN_COURS)
    CONV.poser_question(p, None)
    return Resultat("OK", {"annulee": True})  # C6 n° 7 : le modèle le dit avec ses mots ; le journal en garde le fait


STATUTS_ENREGISTRES = ("ENREGISTREE", "TRANSMISE")


def _poser_l_issue_de_la_coupure(nom: str, p: dict[str, Any], ctx: Any) -> None:
    """Une fiche coupée par son délai : commande déjà écrite par cet appel (point 14), l'issue reste « enregistrée » et rien n'est joint à l'équipe (A2, pas de doublon) ;
    sinon la commande en cours part à l'équipe."""
    if nom == "fiche" and ETAPE.enregistree(p):
        if ETAPE.ecrite_par_cet_appel(p.get("enregistree")):  # point 14 : une commande d'un autre appel seulement reprise reste chez la caisse, rien à joindre
            poser_l_issue(ctx, "commande_enregistree")
    elif _joindre_la_commande_au_message_de_l_equipe(p, ctx):
        poser_l_issue(ctx, "message_a_transmettre")


def _joindre_la_commande_au_message_de_l_equipe(p: dict[str, Any], ctx: Any) -> bool:
    """W24 (A35, sain, déplacé tel quel de ``action.py``) : une panne en pleine commande ne perd rien. Le contenu de la commande en cours est écrit
    dans la fiche comme demande de rappel (l'après-appel en fait le message laissé à l'équipe), une seule entrée « commande » par appel, remplacée à
    chaque panne."""
    if not p["lignes"] or not isinstance(ctx.fiche, dict):
        return False
    entree = {
        "origine": ORIGINE_COMMANDE, "mode": "rappel", "numero": numero_e164((ctx.appel or {}).get("caller_number")) or numero_e164((p.get("client") or {}).get("telephone")) or None,
        "objet": moteur.contenu_dit(p), "souhait": None, "le": horloge(getattr(ctx, "organization_id", None)).maintenant().isoformat(),
    }
    liste = ctx.fiche.setdefault(CLE_RAPPEL, [])
    if not isinstance(liste, list):
        liste = ctx.fiche[CLE_RAPPEL] = []
    for i, ancienne in enumerate(liste):
        if isinstance(ancienne, dict) and ancienne.get("origine") == ORIGINE_COMMANDE:
            liste[i] = entree
            return bool(entree["numero"])  # D2-36 (I2) : sans numéro, la demande reste écrite pour l'équipe mais le rappel n'est pas un fait
    liste.append(entree)
    return bool(entree["numero"])


async def _dire_au_flux(source: Any, avant: int, p: dict[str, Any], enregistrement: Resultat | None, ctx: Any) -> None:
    """Ce que le portail montre en direct (reprise de ``action.py``) : le panier qui change, la commande créée. Jamais une panne de l'appel."""
    try:
        hook = source.apres_le_geste
        if enregistrement is not None:
            await hook("finaliser", avant, p, enregistrement, ctx)
        else:
            await hook("fiche", avant, p, Resultat("OK", {}, ""), ctx)
    except Exception as erreur:  # noqa: BLE001 -- R1 : au journal ; un flux qui ne part pas ne casse jamais l'appel, le portail relit la base
        logger.error(f"[.mark] commande : flux du direct non écrit : {type(erreur).__name__}")


def _mesurer(fiche_de_l_appel: Any, retour: dict[str, Any], mode: str | None) -> None:
    """Les mesures du module (W13), d'après le statut de chaque opération (le Dashboard les lit)."""
    for r in retour.get("resultats") or []:
        mesures_du_module.de_la_commande(fiche_de_l_appel, r.get("operation") or "fiche", {"statut": r.get("statut_du_module"), "faits": {**(r.get("faits") or {}), "mode": mode}})


def _prendre_les_notes_du_greffier(p: dict[str, Any], source: Any, fiche_de_l_appel: Any) -> None:
    """E15, E22 (lot 6) : ce que le greffier a noté dans la fiche de l'appel, sous les noms EXACTS que la source déclare (A12, jamais un préfixe),
    gardé dans le panier comme une proposition : la note de la commande le joint sans rien écraser, aucune case n'est posée par lui."""
    champs = source.champs_du_greffier.get("note") or ()
    if isinstance(fiche_de_l_appel, dict) and champs:
        notes = {c: str(fiche_de_l_appel[c]) for c in champs if isinstance(fiche_de_l_appel.get(c), str) and fiche_de_l_appel[c].strip()}
        if notes:  # rien noté : pas de clé (le filet ne relit que les fiches qui portent des notes)
            p[moteur.CLE_NOTES_DU_GREFFIER] = notes
        else:
            p.pop(moteur.CLE_NOTES_DU_GREFFIER, None)


async def _prendre_les_notes_et_l_allergie_de_la_ligne_retiree(p: dict[str, Any], source: Any, fiche_de_l_appel: Any) -> None:
    """Les notes du greffier (``_prendre_les_notes_du_greffier``) ; puis DS-2 (INV-12, R-G tranchée par le coordinateur, bloc DS-2) : tant que la ligne de cet appel reste retirée
    (accord retiré par une allergie, sans nouveau « oui »), chaque allergie nouvelle notée est écrite dans sa note (``changement.noter_l_allergie_de_la_ligne_retiree``) : le filet sans
    fiche la relit. Enregistrée, le retrait l'écrit (préalable de l'allergie) ; annulée : rien."""
    _prendre_les_notes_du_greffier(p, source, fiche_de_l_appel)
    if p.get(ETAPE.CLE_DE_LA_LIGNE_ANNULEE) and not ETAPE.enregistree(p) and not p.get("annulee"):
        await noter_l_allergie_de_la_ligne_retiree(source, p)


def _la_fiche_peut_enregistrer(p: dict[str, Any], arguments: dict[str, Any]) -> bool:
    """Lu AVANT d'exécuter (A1, 8b-3) : la fiche peut mener la commande à sa fin : « c'est tout », une réponse à la relecture posée, ou une case de fin (règlement, numéro, prénom,
    consigne) sur une commande qui a des lignes et n'est pas annulée ; enregistrée, toute fiche (l'allergie dite après le « oui »). Même condition que ``_la_fin_est_due``, sans l'exécution."""
    if not p.get("lignes") or ETAPE.annulee(p):
        return False
    if ETAPE.enregistree(p):
        return True  # une allergie dite après le « oui » rouvre la commande : le greffier est attendu avant de la lire (8b-3 R1)
    de_fin = isinstance(arguments.get("reponse"), dict) or any(arguments.get(k) not in (None, "") for k in (*contrat.CASES_DE_FIN, "consigne_livreur"))
    return arguments.get("c_est_tout") is True or (de_fin and ETAPE.courante(p) in (ETAPE.A_RELIRE, ETAPE.A_CLORE, ETAPE.ACCORDEE))


async def _attendre_le_greffier_avant_la_fin(p: dict[str, Any], arguments: dict[str, Any], ctx: Any) -> None:
    """A1 (8b-3, option A d'Evan) : une allergie dite avec le « oui » doit être notée avant que la commande s'enregistre : sur la SEULE fiche qui peut enregistrer, la passe du greffier
    est attendue (le délai du dernier tour, celui de la garde des actions). Au clavier ou sans greffier (``rattraper`` absent) : sans effet."""
    rattraper = getattr(ctx, "rattraper", None)
    if rattraper is None or not _la_fiche_peut_enregistrer(p, arguments):
        return
    from api.services.workflow.enveloppe_des_actions import (
        DELAI_DE_LA_PASSE_DU_DERNIER_TOUR,
    )

    await rattraper(DELAI_DE_LA_PASSE_DU_DERNIER_TOUR)  # ``Greffier.rattraper`` ne lève jamais


# Lot 6 (C10, complément de Pierre point 2) : l'issue de l'appel posée par l'opération qui la fait, au moment où elle la fait, jamais devinée par
# le classement de fin. Le code est celui que l'outil règle (``reglages.issues``), sinon le nom de l'issue elle-même.
ISSUES_DE_LA_COMMANDE = ("commande_enregistree", "commande_annulee", "message_a_transmettre", "commande_abandonnee")
REGLAGE_DES_ISSUES = ISSUES.REGLAGE_DES_ISSUES


code_de_l_issue = ISSUES.code_de_l_issue  # le mécanisme est commun aux métiers (G2)
poser_l_issue = ISSUES.poser_l_issue


CLE_ISSUES_REGLEES = "commande_issues_reglees"  # les codes réglés sur l'outil, gardés dans la fiche pour la fin de l'appel


def _commande_commencee(fiche_de_l_appel: dict[str, Any]) -> bool:
    p = fiche_de_l_appel.get(P.CLE)
    return isinstance(p, dict) and bool(p.get("lignes")) and not p.get("enregistree") and not p.get("annulee")


def issue_de_fin_d_appel(fiche_de_l_appel: Any) -> str | None:
    """L06-15 : l'appel finit avec une commande commencée, ni enregistrée ni annulée, et aucune issue posée : ``commande_abandonnee`` (son code réglé)."""
    return ISSUES.issue_de_fin_d_appel(fiche_de_l_appel, CLE_ISSUES_REGLEES, "commande_abandonnee", _commande_commencee)


def _panier_vide_apres_l_annulation(p: dict[str, Any]) -> bool:
    """Une annulation faite dans la fiche vaut jusqu'au bout si le panier finit vide : rien en cours, rien gardé de côté (R3 de l'audit 8b-2 ; un mode qui suit efface la marque « annulée » sans rouvrir de commande)."""
    return bool(p.get("annulee")) or not (p.get("lignes") or p.get("dits_en_attente") or _question_d_article_ouverte(p))


def _question_d_article_ouverte(p: dict[str, Any]) -> bool:
    """8b-3 : un article qui demande (doute, taille, étape de sa formule) tient la commande ouverte : un panier avec une question sur un article n'est pas vide."""
    return any(isinstance(q, dict) and q.get("type") in RQ.QUESTIONS_AVANT_LA_RELECTURE for q in (CONV.de(p).get(RQ.CLE_DES_QUESTIONS) or {}).values())


def _poser_l_issue_de_la_fiche(ctx: Any, p: dict[str, Any], avant: dict[str, Any], resultats: list[dict[str, Any]] | None = None) -> None:
    """Après la fiche : enregistrée, ou annulée (en cours ou enregistrée) dans CE geste, même si un mode ou un « c'est tout » qui suit a effacé la marque et que le panier finit vide."""
    annulee_dans_la_fiche = any((x.get("faits") or {}).get("annulee") or (x.get("faits") or {}).get("commande_annulee") for x in resultats or [])
    if any((x.get("faits") or {}).get("annulation_retiree") for x in resultats or []):  # « gardez-la » : l'annulation posée plus tôt n'est plus l'issue de l'appel
        ISSUES.retirer_l_issue_de_l_appel(getattr(ctx, "fiche", None), "commande_annulee")
        return
    if ETAPE.ecrite_par_cet_appel(p.get("enregistree")) and not ETAPE.ecrite_par_cet_appel(avant.get("enregistree")):  # point 14 : une commande seulement reprise n'est pas écrite
        poser_l_issue(ctx, "commande_enregistree")
    elif (annulee_dans_la_fiche and _panier_vide_apres_l_annulation(p)) or (p.get("annulee") and not avant.get("annulee")) or (p.get("numero_de_la_commande_annulee") and p.get("numero_de_la_commande_annulee") != avant.get("numero_de_la_commande_annulee")):
        poser_l_issue(ctx, "commande_annulee")


CLE_MESURES_DU_CODE = "mesures_du_code"  # lot 5 : le temps du code de chaque fiche, par tour (``partie_1/mesure_du_tour.py`` le lit)


def _noter_le_temps_du_code(ctx: Any, outil: str, debut: float) -> None:
    """Lot 5 (L05-12) : le temps de l'exécution de la fiche, base comprise, rangé dans la fiche de l'appel avec son tour. ⛔ Ne lève jamais."""
    try:
        if isinstance(ctx.fiche, dict):
            from api.services.workflow.fiche_au_fil_de_leau import CLE_TOUR

            ctx.fiche.setdefault(CLE_MESURES_DU_CODE, []).append(
                {"tour": ctx.fiche.get(CLE_TOUR), "outil": outil, "ms": round((time.perf_counter() - debut) * 1000, 1)}
            )  # ``tour_appelant`` : le numéro de tour du pipeline, celui des événements du direct que ``mesure_du_tour`` lit
    except Exception as erreur:  # noqa: BLE001
        logger.debug(f"[.mark] commande : temps du code non noté : {type(erreur).__name__}")


def contexte_appelant_affiche(ctx: Any) -> str | None:
    """Le numéro qui s'affiche pour cet appel (E.164), ``None`` s'il est masqué."""
    return numero_e164((ctx.appel or {}).get("caller_number")) or None


async def executer(action: Any, arguments: dict[str, Any], ctx: Any, delai_s: float) -> dict[str, Any]:
    debut = time.perf_counter()
    try:
        return await _executer(action, arguments, ctx)
    finally:
        _noter_le_temps_du_code(ctx, getattr(action, "nom", "?"), debut)


# La panne pendant la fiche : le modèle la dit avec ses mots (la consigne ``a_faire``, le fait ``transmise_a_l_equipe``) ; s'il se tait, le code le relance avec le fait
# (``INDISPONIBLE``, posé en fait bloquant du tour). Le code ne la dit jamais.
A_FAIRE_DE_LA_PANNE_TRANSMISE = ("le moteur est en panne : dis-lui avec tes mots que tu n'arrives pas à enregistrer sa commande pour le moment, "
                                 "qu'elle est transmise à l'équipe et que l'équipe la rappelle")
A_FAIRE_DE_LA_PANNE = "le moteur est en panne : dis-lui avec tes mots que tu n'arrives pas à faire cela pour le moment, sans promettre de rappel ni de transmission à l'équipe"


async def _executer(action: Any, arguments: dict[str, Any], ctx: Any) -> dict[str, Any]:
    regles = regles_de_la_commande(ctx)
    if regles is None:
        return Enveloppe("REJETEE", raison="rien_a_faire").vers_json()
    p = P.du_dossier(ctx.fiche)
    try:
        from api.services.commande import porte_du_service

        async with ouvrir_la_source(ctx) as source_ouverte:
            regles = await regles_avec_le_site(regles, source_ouverte)  # DC-2, RE-9 : les chiffres du métier réglés par le restaurant
            source = etat_pour_le_modele.SourceQuiRetient(source_ouverte)
            if action.nom in porte_du_service.OUTILS_DE_L_ACCUEIL:
                retour_de_l_accueil = await porte_du_service.executer_un_outil_de_l_accueil(action.nom, source, p, regles, dict(arguments or {}), ctx)
                PAROLE.admettre_les_valeurs(getattr(ctx, "fiche", None), {k: v for k, v in (retour_de_l_accueil.get("faits") or {}).items() if k in ("delai_minutes", "quand_dit")})  # clôture du lot 4 : le délai rendu est un fait admis
                return retour_de_l_accueil
            if action.nom == "lire":
                retour = await lire(source, p, regles, dict(arguments or {}), str(ctx.run_id) if getattr(ctx, "run_id", None) else None)
                # PRX5, C6 n° 11 : le prix lu (seul, jamais le total : R2) passe la barrière des chiffres dans ce tour ; le code ne le dit plus
                PAROLE.admettre_les_valeurs(getattr(ctx, "fiche", None), retour.get("faits"))
                return retour
            if action.nom == "fiche":
                await _attendre_le_greffier_avant_la_fin(p, dict(arguments or {}), ctx)
                await _prendre_les_notes_et_l_allergie_de_la_ligne_retiree(p, source, ctx.fiche)
                if isinstance(ctx.fiche, dict) and isinstance((ctx.reglages or {}).get(REGLAGE_DES_ISSUES), dict):
                    ctx.fiche[CLE_ISSUES_REGLEES] = dict(ctx.reglages[REGLAGE_DES_ISSUES])
                avant = p["version"]
                etat_d_avant = {k: p.get(k) for k in ("enregistree", "annulee", "numero_de_la_commande_annulee")}
                contexte = SimpleNamespace(source=source, panier=p, regles=regles, fiche=ctx.fiche, appel=ctx.appel, run_id=getattr(ctx, "run_id", None),
                                           enregistrement=None, configurations=getattr(ctx, "configurations", None))
                retour = await executer_la_fiche(dict(arguments or {}), contexte)
                etat_pour_le_modele.retenir(p, source)
                DU.assembler(retour, poser_le_minimum(ctx, p, retour), await moteur.faits_du_metier_a_donner(ctx, source, p, regles, retour),
                             poser_la_regle_de_la_ligne(retour.get("resultats") or [], retour), poser_les_regles_de_l_article(retour.get("resultats") or [], retour, p),
                             poser_le_prix_du_poids(retour.get("resultats") or [], retour), await poser_la_remise_du_code(ctx, source, p, regles, retour), poser_la_ligne_retiree(retour))
                _poser_l_issue_de_la_fiche(ctx, p, etat_d_avant, retour.get("resultats"))
                await _dire_au_flux(source, avant, p, contexte.enregistrement, ctx)
                _mesurer(ctx.fiche, retour, p.get("mode"))
                return avec_le_fait_du_numero_affiche(retour, contexte_appelant_affiche(ctx))
    except asyncio.CancelledError:
        # P7 (lot 19 bis) : la fiche coupée par son délai (``wait_for``) est une ANNULATION, jamais attrapée par ``except Exception`` : la commande en cours (pas encore enregistrée) est jointe au message de l'équipe
        # comme pour une panne (la phrase d'échec promet un rappel), puis l'annulation est propagée.
        logger.error(f"[.mark] commande {action.nom} coupée par son délai")
        _poser_l_issue_de_la_coupure(action.nom, p, ctx)
        raise
    except Exception as erreur:  # noqa: BLE001 -- R1 : au journal, l'appel continue, la commande en cours part à l'équipe (A35)
        logger.error(f"[.mark] commande {action.nom} en échec : {type(erreur).__name__}")
        if action.nom == "fiche" and ETAPE.enregistree(p):
            # A2 : l'erreur est tombée APRÈS l'écriture : la commande de cet appel est enregistrée (constat sur l'état), jamais redite « pas enregistrée » ni jointe en double au message de l'équipe ;
            # une commande d'un autre appel seulement reprise (point 14) est déjà chez la caisse ; un panier que la base n'a pas reçu (point 5) n'est pas « enregistré » : la panne est dite
            if ETAPE.ecrite_par_cet_appel(p.get("enregistree")) and not P.commande_changee(p):
                poser_l_issue(ctx, "commande_enregistree")  # son issue est posée (jamais une seconde fois écrasée) : sortie avant ``_poser_l_issue_de_la_fiche``
                return Enveloppe("FAIT", faits={"commande_enregistree": True, "numero": (p.get("enregistree") or {}).get("numero")}).vers_json()
            # second audit de Pierre (point 5) : le panier n'est pas celui qui a été écrit (une commande reprise, ou un changement que la base n'a pas reçu) : jamais « enregistrée »
        transmise = _joindre_la_commande_au_message_de_l_equipe(p, ctx)
        if transmise:
            poser_l_issue(ctx, "message_a_transmettre")
        faits_de_la_panne = {"indisponible": True, "transmise_a_l_equipe": transmise}
        a_faire = None
        if action.nom == "fiche" and isinstance(ctx.fiche, dict):
            # Le modèle dit la panne avec ses mots ; s'il se tait, le code le relance avec le fait (C5). Il ne promet un rappel que si
            # la commande a bien été jointe à l'équipe (le fait ``transmise_a_l_equipe``, la même consigne).
            poser_le_fait_bloquant(ctx.fiche, ctx.fiche.get(contrat.CLE_DU_TOUR), METIER_DU_FAIT_BLOQUANT,
                                   [{"statut_du_module": "INDISPONIBLE", "manque": None, "faits": faits_de_la_panne}])
            a_faire = A_FAIRE_DE_LA_PANNE_TRANSMISE if transmise else A_FAIRE_DE_LA_PANNE
        mesures_du_module.de_la_commande(ctx.fiche, action.nom, {"statut": "INDISPONIBLE", "faits": {}})
        faites = getattr(erreur, "cases_executees", None) if action.nom == "fiche" else None
        # RC13 : une case a lâché après d'autres : le panier a pu changer, le retour dit lesquelles sont faites (jamais un panier à moitié changé que personne ne décrit)
        plus = {"fiche_appliquee": bool(faites), "cases_executees": faites} if faites else {}
        return Enveloppe("REJETEE", raison="rien_a_faire", faits=faits_de_la_panne, a_faire=a_faire, plus=plus).vers_json()
    return Enveloppe("REJETEE", raison="operation_inconnue").vers_json()
