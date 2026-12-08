"""[.mark] Le contrat de la commande : la forme de la fiche à cases et ses cases selon l'état et la carte (chantier Partie 1, lot 2 ; E26, D48).

Les TEXTES (noms, descriptions, structure de chaque case) ne sont pas écrits ici : ils sont lus dans les textes versés du gabarit
(``gabarits/restauration/textes/<modèle>/contrats/<n>.json``). Ce module tient
les RÈGLES, chacune une fonction nommée et testée (reprises de ``banc-b13/commande_b13.py`` ``cases_ouvertes`` et ``props_v6``,
``appel_b13.py`` ``outils``, ``formule_b13.py`` ``forme_fiche``, ``briques_b13.py`` ``cases_de_la_carte``) :

- ``annuler_la_commande`` visible seulement quand une commande est commencée et pas enregistrée, ``annuler_une_commande_enregistree`` seulement
  après l'enregistrement (jamais les deux : ``cases_d_annulation``) ;
- moyen de paiement, billet, téléphone, second numéro, prénom seulement quand le récapitulatif est en attente ou accepté (``cases_de_fin_ouvertes``) ; le billet
  seulement en espèces, ou le récapitulatif en attente (``billet_visible``) ;
- changer, retirer, vider seulement quand il y a des lignes (``cases_des_lignes``) ;
- ``reponse`` seulement quand une question attend, OBLIGATOIRE quand elle était déjà posée à la personne, cachée quand le code l'a créée dans ce
  tour (``reponse_selon_la_question``) ; une question d'étape cache ``sens`` et rend ``valeurs`` requise (``forme_de_la_question_d_etape``) ;
- les cases des briques n'existent que si la carte en a l'objet (``cases_de_la_carte``).

Le mode, le moyen de paiement et la variante sont des listes fermées construites au décroché (``liste_du_contexte``), « autre » compris.
Aucun mot de métier dans les règles : les libellés viennent de la carte et de l'établissement.
"""

from __future__ import annotations

from api.services.actions_communes import conversation as CONV
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Any

from api.services.actions_communes.schema_des_cases import parametre_de_la_case, schema_complet
from api.services.commande import etape as ETAPE
from api.services.commande import panier as P
from api.services.gabarits.restauration.textes import outil, variantes
from api.services.integrations.connectors.catalogue import Parametre

# Les listes fermées construites au décroché, lues dans le contexte de l'appel (``Parametre.liste_du_contexte``) ; chacune finit par « autre » (E27).
LISTE_DES_MODES = "commande_modes"
LISTE_DES_MOYENS = "commande_moyens"
LISTE_DES_VARIANTES = "commande_variantes"
LISTE_DES_RUBRIQUES = "commande_rubriques"
LISTE_DES_REGIMES = "commande_regimes"
AUTRE = "autre"
LISTES = {"mode_de_retrait": LISTE_DES_MODES, "moyen_de_paiement": LISTE_DES_MOYENS, "moyen_reste": LISTE_DES_MOYENS, "ajouter[].variante": LISTE_DES_VARIANTES,
          "changer_quantite[].variante": LISTE_DES_VARIANTES,
          "lire.rubrique": LISTE_DES_RUBRIQUES, "lire.regime": LISTE_DES_REGIMES}

CASES_DE_FIN = ("moyen_de_paiement", "rendu_sur", "part", "moyen_reste", "telephone", "second_numero", "prenom")  # C2 bis : le règlement partagé (part, moyen_reste) s'ouvre avec le moyen
CASES_DES_LIGNES = ("changer_quantite", "retirer_article", "vider_le_panier")
CASES_QUI_CHANGENT_LA_COMMANDE = ("ajouter", *CASES_DES_LIGNES, "mode_de_retrait", "adresse", "commune", "heure")  # DC5 : rien de cela n'entre dans une commande annulée
CASES_DES_BRIQUES = {  # chemin -> l'objet de la carte qui l'ouvre (B9 § 1 bis)
    "ajouter[].composition": "choix", "changer_quantite[].composition": "choix", "ajouter[].poids": "poids", "ajouter[].personnes": "personnes",
    "code_de_remise": "code_de_remise", "reduction_annoncee": "code_de_remise",
}
TYPE_RECAPITULATIF = "relecture"
TYPE_PROPOSITION = "proposition"
TYPE_ETAPE = "etape"
CASE_PRESSE = "presse"  # L4-6 (V1-presse) : version 7 ; elle se dit pressée ou refuse sèchement une proposition : le code coupe toute vente de l'appel (décision 11 d'Evan, V-1)
CASE_CONFIRME = "confirme"  # T80 : version 7 ; le client a confirmé l'annulation ou le vidage du panier en cours (``annuler_la_commande``, ``vider_le_panier``), après la question que le modèle lui a posée
CLE_VERSION_A_RELIRE = "version_d_avant_a_relire"  # CMD-11 : dans le panier, ce que la base avait reçu avant le dernier changement de la commande enregistrée (remis au « non » à « c'est bon ? »)
CLE_ANNULATION_A_CONFIRMER = "annulation_a_confirmer_lignes"  # T80 : dans le panier : le nombre de lignes, leur signature et le tour du refus de la porte (effacé au premier changement du panier ou quand une autre case est jouée)
CASES_A_CONFIRMER = ("vider_le_panier", "annuler_la_commande")  # T80 : les deux gestes qui défont un panier qui a des lignes ; une seule porte (``porte._refuse_faute_de_confirmation``)
TYPE_QUELLE_COMMANDE = "quelle_commande"  # Pierre 1 : plusieurs commandes du même téléphone ; la réponse (numéro, contenu) passe par la case de recherche, jamais par ``reponse``


# --------------------------------------------------------------------------- la vue de l'état


@dataclass(frozen=True)
class VueDeLaCommande:
    """Ce que les règles des cases lisent de l'état de l'appel : jamais le panier entier, seulement ces faits."""

    mode: str | None = None
    lignes: int = 0
    moyen: str | None = None
    question: dict | None = None  # {"type": ..., "posee": bool}
    relecture_acceptee: bool = False
    enregistree: bool = False
    annulee: bool = False
    ligne_de_formule: bool = False
    objets_de_la_carte: dict[str, bool] = field(default_factory=dict)
    commande_visee: bool = False  # une commande déjà passée a été retrouvée dans cet appel (tranche 10B-b)
    annulation_demandee: bool = False  # cet appel a demandé l'annulation d'une commande d'un autre appel (10B-c, audit de Pierre, point 12)
    visee_prete: bool = False  # la commande retrouvée dans cet appel est prête (10B-d, audit : elle ne se change ni ne s'annule, mais la demande se dit et se note : les cases du changement et de l'annulation restent montrées)
    vente_ouverte: bool = True  # L4-6 : la vente de l'appel n'est ni coupée ni le client pressé (la case ``presse`` se montre)
    reprise_gardee: bool = False  # une allergie a retiré l'accord d'une commande d'un autre appel reprise ici : elle reste la commande visée (10B-c, audit de Pierre, R1)

    @classmethod
    def depuis_un_dict(cls, d: dict[str, Any]) -> VueDeLaCommande:
        return cls(**{k: d[k] for k in cls.__dataclass_fields__ if k in d})


CLE_DES_OBJETS = "commande_objets_de_la_carte"
CLE_DU_TOUR = "tour_de_la_personne"
CLE_COMMANDE_VISEE = "commande_visee"  # dans la fiche de l'appel (jamais dans le panier) : ``{numero_court, numero}`` de la commande retrouvée par ``retrouver_une_commande_enregistree``
# 10B-d : ce que la personne a demandé et que personne n'a réglé dans l'appel (dans la fiche de l'appel, jamais dans le panier) : ``{raison, etablissement_id, numero?, demande?}`` ; ``raison`` :
# ``prete_changement_demande`` | ``prete_annulation_demandee`` (commande prête), ``introuvable``, ``panne_de_base``. La fin de l'appel en alerte l'établissement si aucun transfert n'a décroché.
CLE_DEMANDE_NON_REGLEE = "demande_non_reglee"
CLE_TRANSFERT_PROPOSE = "transfert_propose"  # DS-4 (reprise) : la marque, dans la note, de la porte qui a donné « transfert possible » pour cette demande ; le renvoi raté la consomme (comme V-7)
# 10B-d (A1) : la commande PRÊTE retrouvée dans cet appel, ``{numero, numero_court, etablissement_id, telephone}`` (dans la fiche de l'appel). Contrairement à ``CLE_COMMANDE_VISEE`` elle n'est jamais
# relâchée par « laissez » : une allergie dite pendant l'appel arrive à la cuisine même quand la demande est retirée.
CLE_PRETE_RETROUVEE = "prete_retrouvee"
CLE_ESSAIS_DE_RETROUVER = "retrouver_essais"  # dans la fiche de l'appel : combien de recherches d'une commande déjà passée n'ont rien retrouvé (la base qui tombe ne compte pas)
CLE_DEPARTAGES_DE_RETROUVER = "retrouver_departages"  # dans la fiche de l'appel : combien de fois le code a demandé la donnée qui départage deux commandes concordantes (DS-9, compteur à part des essais)
DEPARTAGES_MAX = 2  # DS-9 (décision du coordinateur, 03/12) : deux demandes au plus, puis la suite d'« introuvable »
CLE_RETROUVEE_NON_RECHARGEE = "commande_retrouvee_non_rechargee"  # dans la fiche de l'appel : le numéro d'une commande retrouvée dont le rechargement a échoué (base coupée) ; tant qu'elle est là, le panier ne s'ouvre pas à côté
CASE_RETROUVER = "retrouver_une_commande_enregistree"
CASE_GARDER = "garder_la_commande"  # 10B-c (audit de Pierre, point 12) : « finalement, gardez-la », offerte seulement tant que la demande d'annulation tient


def la_visee_est_prete(fiche_de_l_appel: dict[str, Any]) -> bool:
    visee = fiche_de_l_appel.get(CLE_COMMANDE_VISEE)
    return isinstance(visee, dict) and visee.get("ou_en_est") == "prete"


def question_posee(question: dict | None, tour: int) -> bool:
    """Une question attend ET elle était déjà là quand la personne a parlé (B8 point 1) : née à un tour d'avant celui de la personne."""
    if not question:
        return False
    nee = question.get("nee_au_tour")
    return True if nee is None else int(nee) < int(tour)


def vue_de_l_appel(fiche: dict) -> VueDeLaCommande:
    """La vue de l'état d'après la fiche de l'appel : le panier (``commande_panier``), le tour de la personne, les objets de la carte chargée."""
    p = P.du_dossier(fiche) if isinstance(fiche, dict) else P.nouveau()
    q = CONV.question_de(p)
    moyen = P.moyen_du_paiement(p)  # C3 : la clé que ``regler`` écrit
    return VueDeLaCommande(
        mode=p.get("mode"),
        lignes=len(p.get("lignes") or []),
        moyen=moyen,
        question=({"type": q.get("type"), "posee": question_posee(q, (fiche or {}).get(CLE_DU_TOUR, 0))} if isinstance(q, dict) else None),
        relecture_acceptee=ETAPE.accord(p),
        enregistree=bool(p.get("enregistree")),
        annulee=bool(p.get("annulee")),
        ligne_de_formule=any(l.get("formule_id") or l.get("etapes") for l in p.get("lignes") or []),
        objets_de_la_carte=dict((fiche or {}).get(CLE_DES_OBJETS) or {}),
        commande_visee=bool((fiche or {}).get(CLE_COMMANDE_VISEE)),
        visee_prete=la_visee_est_prete(fiche or {}),
        annulation_demandee=bool(p.get(ETAPE.CLE_ANNULATION_DEMANDEE)),
        reprise_gardee=ETAPE.reprise_gardee(p) is not None,
        # L4-6 : coupée ou client pressé, la case ``presse`` n'a plus d'objet ; la vente éteinte par le réglage de l'agent n'est pas dans la fiche : la case reste
        # montrée et la porte l'ignore (fiche de la vente, § 6, geste 11)
        vente_ouverte=not (p.get("vente_coupee") or p.get("presse")),
    )


# --------------------------------------------------------------------------- le schéma complet, lu dans les textes versés


CASE_ALLERGIE = "allergie"
CASE_ALLERGIE_DECLAREE = {"type": "string", "description": "Allergie ou régime dit par la personne, mot pour mot."}


def schema_complet_de_la_fiche(version: str | None = None, gabarit_version: int | None = None) -> dict[str, Any]:
    """Toutes les cases de la fiche de la commande avec leur texte de base : l'union des rendus de la version finale sur toutes les cartes et
    tous les états (une case n'y paraît que dans les états où elle a un objet). Les textes qui changent avec l'état sont dans ``variantes``.
    Lecture commune à la réservation (lot 7) : ``actions_communes/schema_des_cases.py``. T49 : ``gabarit_version`` est la version du gabarit du
    nœud (``None`` : la courante)."""
    complet = dict(schema_complet("commande", version, gabarit_version))
    if gabarit_version is None or gabarit_version >= 10:  # T49 : un nœud d'une version plus ancienne ne voit pas une case que son prompt n'explique pas
        complet.setdefault(CASE_ALLERGIE, CASE_ALLERGIE_DECLAREE)  # V10 (1t.3) : une seule voix, le modèle écrit l'allergie dans la fiche au tour où elle est dite (plus de greffier)
    return complet


def _parametre(nom: str, s: dict[str, Any], chemin: str) -> Parametre:
    return parametre_de_la_case(nom, s, chemin, LISTES)


@lru_cache(maxsize=16)
def parametres_de_la_fiche(version: str | None = None, gabarit_version: int | None = None) -> tuple[Parametre, ...]:
    """Les cases de la fiche, déclarées comme ``Parametre`` : toutes facultatives sauf ``a_dire`` (``reponse`` le devient selon l'état). Calculées
    une fois par version (T49 : aucun coût par tour)."""
    complet = schema_complet_de_la_fiche(version, gabarit_version)
    sortie = []
    for nom, s in complet.items():
        p = _parametre(nom, s, nom)
        if nom == "a_dire":
            p = replace(p, obligatoire=True)
        sortie.append(p)
    return tuple(sortie)


def _base_de_l_outil(nom_outil: str, gabarit_version: int | None = None) -> dict[str, Any]:
    return outil("commande", nom_outil, gabarit_version=gabarit_version)


def description_de(nom_outil: str, gabarit_version: int | None = None) -> str:
    return _base_de_l_outil(nom_outil, gabarit_version)["description"]


@lru_cache(maxsize=16)
def parametres_de_la_lecture(gabarit_version: int | None = None) -> tuple[Parametre, ...]:
    s = _base_de_l_outil("lire", gabarit_version)["parameters"]
    requis = set(s.get("required") or ())
    return tuple(replace(_parametre(k, v, "lire." + k), obligatoire=k in requis) for k, v in s["properties"].items())


# --------------------------------------------------------------------------- les règles des cases, chacune nommée


@lru_cache(maxsize=16)
def tous_les_chemins(gabarit_version: int | None = None) -> frozenset[str]:
    from api.services.workflow.cases_selon_l_etat import chemins_du_schema

    return frozenset(chemins_du_schema(schema_complet_de_la_fiche(gabarit_version=gabarit_version)))


def fiche_selon_la_version(gabarit_version: int | None) -> tuple[str, tuple[Parametre, ...]]:
    """Pour l'action (``Action.selon_la_version``, T49) : la description et les cases de la fiche de cette version du gabarit."""
    return description_de("fiche", gabarit_version), parametres_de_la_fiche(gabarit_version=gabarit_version)


def lecture_selon_la_version(gabarit_version: int | None) -> tuple[str, tuple[Parametre, ...]]:
    """Pour l'action ``lire`` : sa description et ses cases dans cette version du gabarit."""
    return description_de("lire", gabarit_version), parametres_de_la_lecture(gabarit_version)


def recapitulatif_en_attente(vue: VueDeLaCommande) -> bool:
    return bool(vue.question and vue.question.get("type") == TYPE_RECAPITULATIF)


def cases_de_fin_ouvertes(vue: VueDeLaCommande) -> bool:
    """Moyen, billet, téléphone, prénom : seulement quand le récapitulatif est en attente ou accepté (E26, B4)."""
    return vue.relecture_acceptee or recapitulatif_en_attente(vue)


def billet_visible(vue: VueDeLaCommande) -> bool:
    """Le billet (``rendu_sur``) : en espèces, ou tant que le récapitulatif attend (le moyen se dit dans la même phrase)."""
    return vue.moyen == "especes" or recapitulatif_en_attente(vue)


def cases_d_annulation(vue: VueDeLaCommande, retrouver_offerte: bool = True) -> set[str]:
    """Les cases d'annulation qui ont un objet : jamais les deux d'un même objet ensemble (méthode § 3, règle 2). 10B-c (C4) : l'annulation d'une commande enregistrée
    se montre aussi tant que retrouver une commande d'un autre appel est offerte (``retrouver_offerte`` : la case est dans cette version du gabarit), pour « retrouvez ma
    commande et annulez-la » dans une fiche. Audit de Pierre (R1) : une commande d'un autre appel reprise ici, dont une allergie a retiré l'accord, reste une commande
    enregistrée (celle de la caisse) : son annulation est celle d'une commande enregistrée, jamais un panier vidé qui la laisserait partir."""
    en_cours = bool((vue.lignes or vue.mode) and not vue.enregistree and not vue.annulee and not vue.reprise_gardee and not vue.visee_prete)  # X4 : la commande prête visée garde l'annulation d'une commande enregistrée ; le panier se vide par vider_le_panier
    enregistree = bool(vue.enregistree and not vue.annulee) or vue.reprise_gardee or (retrouver_offerte and not retrouver_cachee(vue)) or vue.visee_prete  # prête : la demande d'annulation se dit, la porte la note et alerte, rien n'est annulé
    return ({"annuler_la_commande"} if en_cours else set()) | ({"annuler_une_commande_enregistree"} if enregistree else set())


def reponse_selon_la_question(vue: VueDeLaCommande) -> str:
    """« absente » sans question ou pour une question née dans ce tour ; « obligatoire » pour une question déjà posée (B8 point 1)."""
    if not vue.question or not vue.question.get("posee") or vue.question.get("type") == TYPE_QUELLE_COMMANDE:
        return "absente"
    return "obligatoire"


def cases_de_la_carte(vue: VueDeLaCommande) -> set[str]:
    """Les cases des briques que la carte chargée n'a pas : à cacher (B9 § 1 bis)."""
    objets = vue.objets_de_la_carte or {}
    return {chemin for chemin, objet in CASES_DES_BRIQUES.items() if not objets.get(objet)}


def retrouver_cachee(vue: VueDeLaCommande) -> bool:
    """``retrouver_une_commande_enregistree`` (la fiche, version 7) sert à reprendre une commande d'un appel d'avant : cachée dès qu'une commande est commencée, enregistrée ou visée,
    ou qu'une question attend (sauf « quelle commande » : sa réponse passe par cette case, Pierre 1). La case du même nom de l'étape « service » n'est pas concernée (elle a sa propre fiche). 10B-e : aussi cachée quand l'établissement a ÉTEINT
    « changer d'un appel à l'autre » (``objets_de_la_carte["retrouver"]`` faux, dit par ``charger_pour_l_appel`` ; une vue sans la clé, banc et rendus compris, est inchangée)."""
    return bool(vue.lignes or vue.mode or vue.enregistree or vue.commande_visee or (vue.question and vue.question.get("type") != TYPE_QUELLE_COMMANDE) or (vue.objets_de_la_carte or {}).get("retrouver") is False)


def cases_cachees(vue: VueDeLaCommande, retrouver_offerte: bool = True) -> set[str]:
    cachees = set(cases_de_la_carte(vue))
    if retrouver_cachee(vue):
        cachees.add(CASE_RETROUVER)
    if not vue.annulation_demandee and not vue.visee_prete:  # prête : « laissez » et « une commande à part » relâchent la commande visée (10B-d, audit)
        cachees.add(CASE_GARDER)
    if not cases_de_fin_ouvertes(vue):
        cachees |= set(CASES_DE_FIN)
    elif not billet_visible(vue):
        cachees.add("rendu_sur")
    if not vue.lignes and not vue.visee_prete:  # prête : le client peut vouloir « enlever le tiramisu », le panier ne la charge pas ; la porte refuse et note
        cachees |= set(CASES_DES_LIGNES)
    cachees |= {"annuler_la_commande", "annuler_une_commande_enregistree"} - cases_d_annulation(vue, retrouver_offerte)
    if {"annuler_la_commande", "vider_le_panier"} <= cachees:
        cachees.add(CASE_CONFIRME)  # T80 : la confirmation se montre avec l'annulation ou le vidage du panier en cours ; la porte ne la lit que devant un panier qui a des lignes
    if not vue.lignes or not vue.vente_ouverte or vue.enregistree or vue.commande_visee:
        # L4-6 (C6, C8) : elle n'a de sens qu'avec des lignes, tant que la vente est ouverte : jamais dans ``vide`` (budget de caractères), ni sur une commande enregistrée ou
        # reprise d'un autre appel (aucune vente n'y est posée, C8 ; « Non non, juste ça. » après le « oui » ne changerait rien)
        cachees.add(CASE_PRESSE)
    if reponse_selon_la_question(vue) == "absente":
        cachees.add("reponse")
    elif vue.question and vue.question.get("type") == TYPE_ETAPE:
        cachees.add("reponse.sens")
    return cachees


def cases_visibles_de_la_vue(vue: VueDeLaCommande, gabarit_version: int | None = None) -> frozenset[str]:
    chemins = tous_les_chemins(gabarit_version)
    cachees = cases_cachees(vue, retrouver_offerte=CASE_RETROUVER in chemins)
    return frozenset(c for c in chemins if not any(c == h or c.startswith((h + ".", h + "[]")) for h in cachees))


def forme_de_la_vue(vue: VueDeLaCommande, gabarit_version: int | None = None) -> dict[str, Any]:
    """Ce qui change avec l'état : les requis du premier niveau et de ``reponse``, les textes d'état (lus dans les variantes versées de la version
    ``gabarit_version`` du gabarit, ``None`` : la courante)."""
    v = variantes(gabarit_version=gabarit_version)
    descriptions: dict[str, str] = {}
    requises: dict[str, list[str]] = {}
    if reponse_selon_la_question(vue) == "obligatoire":
        requises[""] = ["reponse", "a_dire"]
        descriptions["reponse"] = v["reponse.obligatoire"]
        if vue.question.get("type") == TYPE_ETAPE:
            requises["reponse"] = ["question_id", "valeurs"]
            descriptions["reponse.valeurs"] = v["reponse.valeurs.etape"]
    if vue.question and vue.question.get("type") == TYPE_PROPOSITION:
        descriptions["c_est_tout"] = v["c_est_tout.proposition"]
    if vue.ligne_de_formule:
        descriptions["changer_quantite[].composition"] = v["changer_quantite[].composition.ligne_de_formule"]
    return {"requises": requises, "descriptions": descriptions}


def cases_visibles(fiche: dict, gabarit_version: int | None = None) -> frozenset[str]:
    """Pour le connecteur (``Connecteur.cases_visibles``) : les chemins des cases qui ont un objet maintenant, dans la version du gabarit du nœud."""
    return cases_visibles_de_la_vue(vue_de_l_appel(fiche), gabarit_version)


def forme_selon_l_etat(fiche: dict, gabarit_version: int | None = None) -> dict[str, Any]:
    return forme_de_la_vue(vue_de_l_appel(fiche), gabarit_version)


# --------------------------------------------------------------------------- les listes fermées, construites au décroché


def avec_autre(valeurs) -> list[str]:
    """Une liste fermée de valeurs connues, plus « autre » (E8, E27)."""
    sortie = [str(v) for v in valeurs if str(v) and str(v) != AUTRE]
    return sortie + [AUTRE]


def listes_du_contexte(modes_ouverts, moyens, variantes_de_la_carte, rubriques=(), regimes=()) -> dict[str, list[str]]:
    """Les listes fermées de la commande, à ranger dans le contexte de l'appel au décroché (le chargement de l'appel, lot 5) : modes, moyens, variantes de la fiche ;
    rubriques de la carte et régimes de la lecture (lot 9a). Le métier les donne : ce module ne sait ni la carte ni les régimes."""
    return {
        LISTE_DES_MODES: avec_autre(modes_ouverts), LISTE_DES_MOYENS: avec_autre(moyens), LISTE_DES_VARIANTES: avec_autre(variantes_de_la_carte),
        LISTE_DES_RUBRIQUES: avec_autre(rubriques), LISTE_DES_REGIMES: avec_autre(regimes),
    }
