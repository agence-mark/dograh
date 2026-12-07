"""[.mark] Chantier Partie 1, lot 17 : le formulaire du restaurateur en trois niveaux (D10, D21, D22), prouvé complet.

* **A** : seul le NOM bloque la création (10B-f2, Evan, 30/11 : il sert de clé) ; les missions, l'adresse avec sa commune (code INSEE), les services ouverts et, en
  livraison, le minimum de chaque zone s'installent « à compléter » ; la commune et le service ouvert refusent la MISE EN LIGNE (porte de publication) ;
* **B** ne bloque pas la création ; son absence est signalée au fork et au portail, et **bloque la publication** par un test obligatoire
  généré (``tests_generes.py``, D56 : aucun contrôle neuf) ; les missions cochées décident ce qui est requis ;
* **C** n'est jamais bloquant ; l'agent dit qu'il ne peut pas le confirmer.

**Prouvé complet** : ``INVENTAIRE`` range chaque colonne de chaque table de configuration lue par le module (commande, réservation,
établissement, zones, caisse) en A, B ou C, ou la dit hors du formulaire avec sa raison (identifiant, état vivant, donnée générée) ; les tables
d'exploitation (écrites par les appels) sont dites telles. Le test d'inventaire lit le schéma réel de la base du client et le code des modules :
une colonne ou une table nouvelle que personne n'a rangée le fait échouer.
"""

from __future__ import annotations

import re

from api.services.actions_communes.moyens_de_paiement import MOYENS_DU_FORMULAIRE
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

MISSIONS = ("prise_de_commande", "prise_de_reservation", "suivi_reclamation_message", "transfert_d_appel", "renseignements")
SERVICES = ("emporter", "livraison", "sur_place")
ALLERGENES = ("renseignes", "renvoyer_vers_le_restaurant")
# Les moyens du module (``schemas/restauration_ecran.MoyenDePaiement``) que le restaurateur coche ; « en ligne » ne se dit pas au téléphone.
MOYENS = MOYENS_DU_FORMULAIRE
INSEE = re.compile(r"^(\d{5}|2[AB]\d{3})$")

# Les valeurs par défaut du niveau C (jamais bloquant). Le prénom par défaut est à trancher par Evan (a-trancher.md, lot 17).
PAR_DEFAUT: dict[str, Any] = {"prenom_assistante": "Léa", "type_d_etablissement": "un restaurant", "style": "chaleureux", "lieu_des_tables": "salle"}

A, B, C = "A", "B", "C"


@dataclass(frozen=True)
class Donnee:
    cle: str
    niveau: str
    libelle: str
    si_missions: tuple[str, ...] = ()  # requise seulement si l'une de ces missions est cochée (B)
    si_services: tuple[str, ...] = ()  # requise seulement si l'un de ces services est ouvert


DONNEES: dict[str, Donnee] = {
    d.cle: d
    for d in (
        # A : la création
        Donnee("missions", A, "Les missions de l'agent"),
        Donnee("nom_etablissement", A, "Le nom de l'établissement"),
        Donnee("adresse", A, "L'adresse, avec sa commune"),
        Donnee("services", A, "Les services ouverts"),
        Donnee("zones.minimum", A, "Le minimum de commande de chaque zone", si_services=("livraison",)),
        # B : la publication
        Donnee("horaires", B, "Les horaires par service"),
        Donnee("temps_de_preparation", B, "Le temps de préparation par service", si_missions=("prise_de_commande",)),
        Donnee("zones.frais_et_delai", B, "Les frais et le délai de chaque zone", si_services=("livraison",)),
        Donnee("carte", B, "La carte", si_missions=("prise_de_commande",)),
        Donnee("moyens_paiement", B, "Les moyens de paiement acceptés", si_missions=("prise_de_commande",)),
        Donnee("transfert", B, "Le numéro ou la règle de passage à une personne", si_missions=("transfert_d_appel",)),
        Donnee("reservation.capacite", B, "La capacité", si_missions=("prise_de_reservation",)),
        Donnee("reservation.duree", B, "La durée d'une table", si_missions=("prise_de_reservation",)),
        Donnee("reservation.creneaux", B, "Les créneaux de réservation", si_missions=("prise_de_reservation",)),
        Donnee("allergenes", B, "Les allergènes, ou « renvoyer les questions d'allergie vers le restaurant »", si_missions=("prise_de_commande",)),
        # C : jamais bloquant (§ 2 bis du plan, et ce que les lots 15 et 16 et le lot des manques ont ajouté)
        Donnee("prenom_assistante", C, "Le prénom de l'assistante"),
        Donnee("type_d_etablissement", C, "Le type d'établissement (« une pizzeria »)"),
        Donnee("style", C, "Le style de l'agent (liste fermée)"),
        Donnee("lieu_des_tables", C, "Où l'on mange (salle, terrasse)"),
        Donnee("minimum_general", C, "Le minimum de commande hors zone"),
        Donnee("gratuite_livraison", C, "La gratuité de la livraison"),
        Donnee("zones.details", C, "Les communes exclues d'une zone"),
        Donnee("carte.details", C, "Ingrédients, régimes, descriptions, formules, menus"),
        Donnee("offres", C, "Offres, ventes en plus et remises"),
        Donnee("precommande", C, "La précommande"),
        Donnee("minutes_en_plus", C, "La capacité par quart d'heure, et la fin du service ce soir"),  # V-5 : plus de soirs chargés (retirés par la 074)
        Donnee("titres_et_alcool", C, "Plafond des titres-restaurant, alcool"),
        Donnee("tva", C, "La TVA"),
        Donnee("consigne_allergie", C, "La consigne d'allergie du restaurant, le halal"),
        Donnee("reservation.plan", C, "Salles, tables et règles fines de la réservation"),
        Donnee("caisse", C, "La caisse et ses seuils"),
        Donnee("numeros_et_annonces", C, "Téléphone, second numéro, annonces de fermeture et de pause, fuseau, fermetures datées"),
        Donnee("reglages_du_module", C, "Numéro court, notes libres, pause avec la caisse, sources, moitiés"),
    )
}


def _hors(raison: str) -> tuple[str, str]:
    return ("-", raison)


ID = _hors("identifiant technique")
VIVANT = _hors("état vivant, tenu par le code et l'écran du jour")
DATE = _hors("date d'écriture")
GENERE = _hors("écrit par le code (installation, lexique, synchronisation)")

# table -> colonne -> (niveau, clé de la donnée) ou ("-", raison)
INVENTAIRE: dict[str, dict[str, tuple[str, str]]] = {
    "site": {
        "id": ID, "entreprise_id": ID, "cle": ID, "ordre": ID, "actif": GENERE, "numero_appele": _hors("téléphonie, posée à la mise en service"),
        "nom": (A, "nom_etablissement"), "adresse": (A, "adresse"), "adresse_cp": (A, "adresse"), "adresse_insee": (A, "adresse"),
        "adresse_commune": (A, "adresse"), "adresse_voie": (A, "adresse"), "horaires_texte": (B, "horaires"),
        "numero_transfert": (B, "transfert"), "telephone": (C, "numeros_et_annonces"), "second_numero": (C, "numeros_et_annonces"),
        "fuseau": (C, "numeros_et_annonces"), "annonce_fermeture": (C, "numeros_et_annonces"), "annonce_pause": (C, "numeros_et_annonces"),
        "termes_lexique": GENERE, "etat_force": VIVANT, "etat_force_jusqu_a": VIVANT,
    },
    "horaire": {"id": ID, "site_id": ID, "jour": (B, "horaires"), "ouverture": (B, "horaires"), "fermeture": (B, "horaires")},
    "fermeture": {"id": ID, "site_id": ID, "du": (C, "numeros_et_annonces"), "au": (C, "numeros_et_annonces"), "motif": (C, "numeros_et_annonces")},
    "resto_reglage": {
        "site_id": ID, "maj_le": DATE, "module_actif": GENERE, "moyens_paiement": (B, "moyens_paiement"),
        "allergies_renvoyees_au_restaurant": (B, "allergenes"), "plafond_titre_restaurant": (C, "titres_et_alcool"),
        "titre_alcool_exclu": (C, "titres_et_alcool"), "titre_sans_rendu": (C, "titres_et_alcool"), "consigne_allergie": (C, "consigne_allergie"),
        "halal_restaurant": (C, "consigne_allergie"), "conservation_client_mois": (C, "reglages_du_module"), "prefixe_numero_court": (C, "reglages_du_module"),
        "numero_mode": (C, "reglages_du_module"), "prefixe_mixte": (C, "reglages_du_module"), "notes_libres": (C, "reglages_du_module"),
        "pause_caisse_pause_telephone": (C, "reglages_du_module"), "sources": (C, "reglages_du_module"), "moities_prix": (C, "reglages_du_module"),
        "filet_retenue_min": (C, "reglages_du_module"), "reprise_de_l_alerte_min": (C, "reglages_du_module"),
        "quantite_max": (C, "reglages_du_module"), "nombre_de_propositions": (C, "reglages_du_module"),  # migration 066 (DC-2, RE-9)
        "tolerance_heure_voulue_min": (C, "reglages_du_module"), "communes_livrees_max": (C, "reglages_du_module"),  # migration 070 (DC-2, deuxième tranche)
        "sms_au_restaurant": (C, "reglages_du_module"), "courriel_au_restaurant": (C, "reglages_du_module"),  # migration 072 (P14)
        "meilleure_vente_semaines": (C, "reglages_du_module"),  # migration 073 (L4-2, D3 du conseil)
        "vente_seuil_gratuite_centimes": (C, "reglages_du_module"),  # migration 076 (L4-6, C1 de la vente : le seuil « il manque peu » de la livraison offerte)
        # Tranche 10B-c (migration 058) : les textes du ticket d'une commande modifiée, le changement d'un appel à l'autre
        "marque_modification": (C, "reglages_du_module"), "aucun_article_change": (C, "reglages_du_module"), "mot_du_retrait": (C, "reglages_du_module"),
        "changer_d_un_appel_a_l_autre": (C, "reglages_du_module"), "mot_du_remplacement": (C, "reglages_du_module"),
    },
    "resto_reglage_type": {
        "site_id": ID, "maj_le": DATE, "type": (A, "services"), "ouvert": (A, "services"), "delai_minimal": (B, "temps_de_preparation"),
        "delai_annonce": (B, "temps_de_preparation"), "planifiee_permise": (C, "precommande"), "jours_a_l_avance": (C, "precommande"),
        "fin_par_jour": (C, "precommande"), "annonce": (C, "precommande"), "capacite_quart_heure": (C, "minutes_en_plus"),
        "pause_jusqu_a": VIVANT, "fin_aujourd_hui_a": VIVANT,  # V-5 (Evan, 02/12) : la durée ajoutée du type et son « jusqu'à », retirées par la 074
    },
    "resto_zone": {
        "id": ID, "site_id": ID, "ordre": ID, "maj_le": DATE, "couleur": _hors("couleur de l'écran"), "nom": (A, "zones.minimum"),
        "forme": (A, "zones.minimum"), "communes": (A, "zones.minimum"), "rayon_km": (A, "zones.minimum"), "cercle_km": (A, "zones.minimum"),
        "minimum": (A, "zones.minimum"), "frais": (B, "zones.frais_et_delai"), "delai": (B, "zones.frais_et_delai"), "exclues": (C, "zones.details"),
        "gratuite_des": (C, "gratuite_livraison"),  # V-5 : les minutes ajoutées de la zone et la table des soirs chargés, retirées par la 074
    },
    "resto_service": {
        "id": ID, "site_id": ID, "maj_le": DATE, "nom": (B, "reservation.creneaux"), "jours": (B, "reservation.creneaux"),
        "debut": (B, "reservation.creneaux"), "fin": (B, "reservation.creneaux"), "pas_minutes": (B, "reservation.creneaux"),
    },
    "resto_regle_reservation": {
        "site_id": ID, "maj_le": DATE, "couverts_simultanes": (B, "reservation.capacite"), "delai_minimal": (C, "reservation.plan"),
        "jours_a_l_avance": (C, "reservation.plan"), "couverts_max_groupe": (C, "reservation.plan"), "couverts_max_creneau": (C, "reservation.plan"),
        "passer_d_abord_par_une_personne": (C, "reservation.plan"),
    },
    "resto_duree_groupe": {
        "id": ID, "site_id": ID, "maj_le": DATE, "couverts_min": (B, "reservation.duree"), "couverts_max": (B, "reservation.duree"),
        "duree_minutes": (B, "reservation.duree"),
    },
    "resto_salle": {"id": ID, "site_id": ID, "ordre": ID, "maj_le": DATE, "nom": (C, "reservation.plan"), "plan": (C, "reservation.plan")},
    "resto_table": {
        "id": ID, "site_id": ID, "maj_le": DATE, "salle_id": (C, "reservation.plan"), "nom": (C, "reservation.plan"), "couverts_min": (C, "reservation.plan"),
        "couverts_max": (C, "reservation.plan"), "x": (C, "reservation.plan"), "y": (C, "reservation.plan"), "assemblable_avec": (C, "reservation.plan"),
        "actif": (C, "reservation.plan"),
    },
    "resto_liaison": {
        "site_id": ID, "maj_le": DATE, "prise": (C, "caisse"), "point_de_vente": (C, "caisse"), "mode_passif": (C, "caisse"),
        "alerte_sans_reponse_min": (C, "caisse"), "releve_messages_min": (C, "caisse"), "etat": VIVANT, "derniere_erreur": VIVANT,
        "derniere_synchro": VIVANT, "derniere_releve": VIVANT, "avertissements": VIVANT,
    },
    # La carte : B si la prise de commande est cochée (son cœur : articles, prix, choix) ; le reste en C ; les allergènes en B (D22).
    "resto_categorie": {
        "id": ID, "site_id": ID, "portee": ID, "source": GENERE, "maj_le": DATE, "ordre": (C, "carte.details"), "ref": (B, "carte"), "nom": (B, "carte"),
        "parent_ref": (C, "carte.details"), "masque": (C, "carte.details"), "role": (C, "offres"), "inclus": (C, "carte.details"),
        "disponibilite": (C, "carte.details"),
    },
    "resto_produit": {
        "id": ID, "site_id": ID, "portee": ID, "source": GENERE, "maj_le": DATE, "ordre": (C, "carte.details"), "ref": (B, "carte"), "nom": (B, "carte"),
        "categorie_ref": (B, "carte"), "groupes_refs": (B, "carte"), "numero": (C, "carte.details"), "description": (C, "carte.details"),
        "ingredients": (C, "carte.details"), "allergenes": (B, "allergenes"), "allergenes_etat": (B, "allergenes"), "allergenes_source": (B, "allergenes"),
        "regimes": (C, "carte.details"), "epice": (C, "carte.details"), "nutrition": (C, "carte.details"), "origine": (C, "carte.details"),
        "tva_par_mode": (C, "tva"), "masque": (C, "carte.details"), "disponibilite": (C, "carte.details"), "modes": (C, "carte.details"),
        "alcool": (C, "titres_et_alcool"), "degre": (C, "titres_et_alcool"), "frais": (C, "carte.details"), "max_par_commande": (C, "carte.details"),
        "delai_minimal_heures": (C, "carte.details"), "personnes_min": (C, "carte.details"), "unite": (C, "carte.details"),
        "prix_par_unite": (C, "carte.details"), "arrondi": (C, "carte.details"), "lot_de_vente": (C, "carte.details"),
    },
    "resto_declinaison": {
        "id": ID, "site_id": ID, "portee": ID, "source": GENERE, "maj_le": DATE, "ordre": (C, "carte.details"), "ref": (B, "carte"),
        "produit_ref": (B, "carte"), "nom": (B, "carte"), "code_caisse": (B, "carte"), "prix": (B, "carte"), "prix_par_mode": (C, "carte.details"),
        "disponibilite": (C, "carte.details"), "masque": (C, "carte.details"), "type": (C, "carte.details"), "libelle_question": (C, "carte.details"),
        "quotas": (C, "carte.details"),
    },
    "resto_groupe_choix": {
        "id": ID, "site_id": ID, "portee": ID, "source": GENERE, "maj_le": DATE, "ordre": (C, "carte.details"), "ref": (B, "carte"), "nom": (B, "carte"),
        "min": (B, "carte"), "max": (B, "carte"), "max_par_option": (C, "carte.details"), "defaut_refs": (C, "carte.details"),
        "parent_option_ref": (C, "carte.details"), "role": (C, "carte.details"), "masque": (C, "carte.details"), "inclus": (C, "carte.details"),
        "prix_au_dela": (C, "carte.details"), "si_option": (C, "carte.details"),
    },
    "resto_option": {
        "id": ID, "site_id": ID, "portee": ID, "source": GENERE, "maj_le": DATE, "ordre": (C, "carte.details"), "ref": (B, "carte"),
        "groupe_ref": (B, "carte"), "nom": (B, "carte"), "code_caisse": (B, "carte"), "prix": (B, "carte"), "par_defaut": (C, "carte.details"),
        "retirable": (C, "carte.details"), "masque": (C, "carte.details"), "prix_par_declinaison": (C, "carte.details"), "prix_retrait": (C, "carte.details"),
        "disponibilite": (C, "carte.details"), "modes": (C, "carte.details"), "prix_par_mode": (C, "carte.details"), "allergenes": (B, "allergenes"),
        "allergenes_etat": (B, "allergenes"), "allergenes_source": (B, "allergenes"),
    },
    "resto_formule": {
        "id": ID, "site_id": ID, "portee": ID, "source": GENERE, "maj_le": DATE, "ref": (C, "carte.details"), "nom": (C, "carte.details"),
        "code_caisse": (C, "carte.details"), "prix": (C, "carte.details"), "categorie_ref": (C, "carte.details"), "lignes": (C, "carte.details"),
        "supplement": (C, "carte.details"), "disponibilite": (C, "carte.details"), "masque": (C, "carte.details"), "numero": (C, "carte.details"),
        "modes": (C, "carte.details"), "age_max": (C, "carte.details"), "public": (C, "carte.details"), "personnes": (C, "carte.details"),
        "tailles": (C, "carte.details"), "par_lot": (C, "carte.details"),
    },
    "resto_surcouche": {
        "id": ID, "site_id": ID, "maj_le": DATE, "objet": ID, "ref": ID, "lexique": GENERE, "produit_source": GENERE, "produit_maj_le": DATE,
        "synonymes": (C, "carte.details"), "synonymes_a_relire": (C, "carte.details"), "etoile": (C, "offres"), "phrase": (C, "carte.details"),
        "ingredients": (C, "carte.details"), "allergenes_ecrits": (B, "allergenes"), "allergenes": (B, "allergenes"), "alcool": (C, "titres_et_alcool"),
        "genre": (C, "carte.details"), "nom_commun": (C, "carte.details"), "du_moment": (C, "offres"), "texte_du_jour": (C, "offres"),
        "role": (C, "offres"), "inclus": (C, "carte.details"),
    },
    "resto_remise": {
        "id": ID, "site_id": ID, "maj_le": DATE, "source": GENERE, "ref": (C, "offres"), "nom": (C, "offres"), "mecanisme": (C, "offres"),
        "declencheur": (C, "offres"), "effet": (C, "offres"), "perimetre": (C, "offres"), "cumul": (C, "offres"), "limite": (C, "offres"),
        "phrase": (C, "offres"), "moment": (C, "offres"), "debut": (C, "offres"), "fin": (C, "offres"), "etat": (C, "offres"),
        "ref_caisse": (C, "offres"), "code": (C, "offres"),
    },
}

# Écrites par les appels et la caisse, jamais par le restaurateur : aucune n'est une donnée du formulaire.
TABLES_D_EXPLOITATION: dict[str, str] = {
    "resto_commande": "les commandes enregistrées par les appels",
    "resto_commande_ligne": "les lignes des commandes enregistrées",
    "resto_client": "les clients reconnus par les appels",
    "resto_reservation": "les réservations enregistrées par les appels",
    "resto_compteur_jour": "le compteur des numéros du jour",
    "resto_version_carte": "la version de la carte, tenue par le code",
    "resto_rupture": "les ruptures du jour (état vivant, caisse ou écran)",
    "resto_plan_soir": "le plan des tables du soir (écran du jour)",
    "resto_remise_offre": "les offres dites pendant les appels",
    "resto_alerte": "une ligne par alerte, écrite par le serveur seul (migration 063)",
    "resto_vente_proposee": "les propositions de vente en plus dites pendant les appels (migration 076, L4-6)",
}

# Les modules dont le test d'inventaire lit le code (les cinq de la fiche, et ceux à qui ils confient leurs requêtes).
MODULES_LUS = (
    "api/db/bases_clients/restauration_carte.py",
    "api/db/bases_clients/restauration_zone.py",
    "api/db/bases_clients/restauration_reglage.py",
    "api/services/restauration/source_commande.py",
    "api/services/restauration/source_reservation.py",
    "api/db/bases_clients/restauration_commande.py",
    "api/db/bases_clients/restauration_reservation.py",
    "api/db/bases_clients/restauration_temps.py",
)


def niveau_de(cle: str) -> str:
    return DONNEES[cle].niveau


# --------------------------------------------------------------------------- le contrôle d'un formulaire


@dataclass
class Controle:
    a_manquer: list[str] = field(default_factory=list)  # le nom manque : la création est refusée (il sert de clé de l'établissement)
    # 10B-f2 (Evan, 30/11 : « un trou vide ne bloque jamais ») : les autres données A manquantes s'installent « à compléter » ; seules la commune et le service ouvert
    # (``mise_en_ligne_refusee``, une partie de ``a_completer``) refusent la MISE EN LIGNE, par la porte de publication.
    a_completer: list[str] = field(default_factory=list)  # données A (hors nom) absentes ou fausses : signalées, jamais bloquantes à l'installation
    mise_en_ligne_refusee: list[str] = field(default_factory=list)  # ce qui refuse la mise en ligne (``adresse`` : la commune ; ``services`` ; ``horaires``, 10B-f2 D2)
    zones_sans_minimum: list[str] = field(default_factory=list)  # 10B-f2 (D3) : « zone X : minimum à compléter », une par zone
    b_manquer: list[str] = field(default_factory=list)  # données B requises absentes : signalées « à compléter », jamais bloquantes
    erreurs: dict[str, str] = field(default_factory=dict)  # D2-28 : champ -> code, refusé à la saisie (le numéro de transfert invalide) ; refuse la création
    signalements: list[str] = field(default_factory=list)  # ce qui n'est pas compris (une règle inconnue) : signalé, jamais bloquant

    @property
    def creation_permise(self) -> bool:
        return not self.a_manquer and not self.erreurs


def numero_de_transfert(brut: Any) -> str | None:
    """D2-28 : le numéro de transfert normalisé (espaces, points, tirets retirés ; ``0033`` et le ``0`` national ramenés à ``+33``) puis validé par le MÊME schéma que
    l'établissement (le champ ``numero_transfert`` de ``schemas.etablissements.Etablissement``). Rend ``None`` si rien n'est écrit ; lève ``ValueError`` si le numéro est invalide après normalisation."""
    from pydantic import ValidationError

    from api.schemas.etablissements import Etablissement

    texte = re.sub(r"[\s.\-()]", "", re.sub(r"\(0\)", "", str(brut or "")))
    if re.fullmatch(r"00[1-9]\d+", texte):
        texte = "+" + texte[2:]  # R2 : « 0033 » vaut « +33 » AVANT le contrôle de l'indicatif français
    if texte.startswith("+330"):  # I3 : « +33 (0)4… » et « +33 04… » : le 0 national ne suit pas l'indicatif
        texte = "+33" + texte[4:]
    if texte.startswith("+33") and not re.fullmatch(r"\+33[1-9]\d{8}", texte):
        raise ValueError(f"numero_invalide: {texte}")  # un numéro français a neuf chiffres après +33
    if re.fullmatch(r"0[1-9]\d{8}", texte):
        texte = "+33" + texte[1:]
    if not texte:
        return None
    try:
        return Etablissement(id="formulaire", nom="formulaire", numero_transfert=texte).numero_transfert
    except ValidationError as erreur:
        raise ValueError(f"numero_invalide: {texte}") from erreur


def normaliser_le_transfert(sortie: dict[str, Any]) -> None:
    transfert = sortie.get("transfert")
    if not isinstance(transfert, Mapping) or not _texte(transfert.get("numero")):
        return
    try:
        sortie["transfert"] = {**transfert, "numero": numero_de_transfert(transfert["numero"])}
    except ValueError:
        pass  # laissé tel quel : ``controler`` le refuse, par champ


def completer(formulaire: Mapping[str, Any]) -> dict[str, Any]:
    """Le formulaire avec les valeurs par défaut du niveau C (rien d'écrit par-dessus ce qui est dit) ; le numéro de transfert, normalisé (D2-28)."""
    sortie = {**PAR_DEFAUT, **{k: v for k, v in dict(formulaire).items() if v is not None}}
    normaliser_le_transfert(sortie)
    return sortie


def erreurs_de_saisie(f: Mapping[str, Any]) -> dict[str, str]:
    """D2-28 : ce qui est refusé à la saisie, par champ (``{"transfert.numero": "numero_invalide"}``) ; l'écran l'écrit sous le champ."""
    transfert = f.get("transfert")
    if isinstance(transfert, Mapping) and _texte(transfert.get("numero")):
        try:
            numero_de_transfert(transfert["numero"])
        except ValueError:
            return {"transfert.numero": "numero_invalide"}
    return _delais_hors_bornes(f)


def _delais_hors_bornes(f: Mapping[str, Any]) -> dict[str, str]:
    """Plan du lot 4 § 2 bis (coordinateur 04/12 14 h 30 ; P10, piège 38) : un délai saisi (temps de préparation d'un service, délai d'une zone) suit la règle du bouton
    (``restauration_temps.chiffre_saisi`` : vide ou 0 = non renseigné ; sinon 5 à 240 par pas de 5) ; tout autre est refusé à la saisie, jamais installé (600, 3, 33)."""
    from api.db.bases_clients.restauration_temps import chiffre_saisi

    saisis: list[tuple[str, Any]] = []
    preparation = f.get("temps_de_preparation")
    if isinstance(preparation, Mapping):
        saisis += [(f"temps_de_preparation.{type_}", v) for type_, v in preparation.items() if isinstance(v, int)]
    saisis += [(f"zones.{rang}.delai", z.get("delai")) for rang, z in enumerate(f.get("zones") or []) if isinstance(z, Mapping) and z.get("delai") is not None]
    erreurs: dict[str, str] = {}
    for champ, valeur in saisis:
        try:
            chiffre_saisi(valeur)
        except ValueError:
            erreurs[champ] = "chiffre_hors_bornes"
    return erreurs


def requise(d: Donnee, missions: set[str], services: set[str]) -> bool:
    if d.si_missions and not (missions & set(d.si_missions)):
        return False
    return not (d.si_services and not (services & set(d.si_services)))


def _texte(v: Any) -> bool:
    return isinstance(v, str) and bool(v.strip())


def _a(f: Mapping[str, Any], faits: Mapping[str, Any]) -> tuple[list[str], list[str], list[str]]:
    """(le nom manquant : refuse la création, les données A à compléter, ce qui refuse la mise en ligne). ``faits`` : ce que la base porte déjà (commune, services
    saisis à l'écran après l'installation) ; quand elle le dit, elle fait foi comme pour B."""
    manque: list[str] = []
    refus: list[str] = []
    missions = f.get("missions")
    if not isinstance(missions, list) or not missions or any(m not in MISSIONS for m in missions):
        manque.append("missions")
    adresse = f.get("adresse") if isinstance(f.get("adresse"), Mapping) else {}
    commune = faits["adresse"] if "adresse" in faits else _texte(adresse.get("commune"))
    if not commune:
        refus.append("adresse")
    if not (_texte(adresse.get("commune")) and INSEE.match(str(adresse.get("insee") or "")) and _texte(adresse.get("voie"))) and not (commune and "adresse" in faits):
        manque.append("adresse")
    services = f.get("services")
    ouverts = faits["services"] if "services" in faits else (isinstance(services, list) and bool(services))
    if not ouverts:
        refus.append("services")
    if not ((isinstance(services, list) and services and all(s in SERVICES for s in services)) or ("services" in faits and ouverts)):
        manque.append("services")
    if not _b_present("horaires", f, faits):
        refus.append("horaires")  # 10B-f2 (D2) : sans horaires l'agent ne peut pas dire qu'on est ouvert ; installé, jamais mis en ligne
    if isinstance(services, list) and "livraison" in services:
        zones = f.get("zones") or []
        if not zones or any(not _texte(z.get("nom")) or not isinstance(z.get("minimum"), int) or z["minimum"] < 0 for z in zones if isinstance(z, Mapping)):
            manque.append("zones.minimum")
        if zones_sans_minimum(f, faits):
            refus.append("zones.minimum")  # 10B-f2 (D3) : une zone dont le minimum manque n'est jamais mise en ligne
    return ([] if _texte(f.get("nom_etablissement")) else ["nom_etablissement"]), manque, refus


def zones_sans_minimum(f: Mapping[str, Any], faits: Mapping[str, Any]) -> list[str]:
    """10B-f2 (D3) : les zones du formulaire dont le minimum de commande manque et que la base ne porte pas encore (``faits["zones.ecrites"]`` : les noms des zones
    écrites, qui ne le sont qu'avec un minimum ; une zone complétée au portail y entre). Seulement si la livraison est ouverte. Jamais un « 0 » inventé."""
    services = f.get("services")
    if not isinstance(services, list) or "livraison" not in services:
        return []
    ecrites = set(faits.get("zones.ecrites") or ())
    return [
        str(z.get("nom") or "?").strip() or "?"
        for z in f.get("zones") or []
        if isinstance(z, Mapping) and not (isinstance(z.get("minimum"), int) and z["minimum"] >= 0 and _texte(z.get("nom"))) and str(z.get("nom") or "").strip() not in ecrites
    ]


def _b_present(cle: str, f: Mapping[str, Any], faits: Mapping[str, Any]) -> bool:
    """Une donnée B est présente dans le formulaire, ou déjà dans la base du client (``faits``, lus à l'installation)."""
    if cle in faits:  # lot 19 bis, S7 : quand la base dit la donnée présente ou absente, elle fait foi (saisie à l'écran, ou vidée), jamais le formulaire figé
        return bool(faits[cle])
    if cle == "horaires":
        h = f.get("horaires")  # par jour (1 = lundi) : [["11:00", "14:00"], ...]
        return isinstance(h, Mapping) and any(h.values())
    if cle == "temps_de_preparation":
        # Q-N10 (b), Pierre 04/12 22 h 58 : le chiffre de l'emporter ET du sur place ouverts ; la livraison ne regarde que ses zones (``zones.frais_et_delai``).
        # Un 0 saisi est vide (la règle du bouton, ``restauration_temps.chiffre_saisi``) : il manque.
        t = f.get("temps_de_preparation") or {}
        return isinstance(t, Mapping) and all(
            isinstance(t.get(s), int) and not isinstance(t.get(s), bool) and t[s] > 0 for s in set(f.get("services") or ()) & {"emporter", "sur_place"})
    if cle == "zones.frais_et_delai":
        zones = f.get("zones") or []
        return bool(zones) and all(isinstance(z.get("frais"), int) and isinstance(z.get("delai"), int) and z["delai"] > 0 for z in zones)  # R5 : 0 = non renseigné, pas complet
    if cle == "carte":
        return bool(f.get("carte"))
    if cle == "moyens_paiement":
        m = f.get("moyens_paiement")
        return isinstance(m, list) and bool(m) and all(x in MOYENS for x in m)
    if cle == "transfert":
        return _texte((f.get("transfert") or {}).get("numero"))
    if cle == "reservation.capacite":
        return isinstance((f.get("reservation") or {}).get("capacite"), int)
    if cle == "reservation.duree":
        return isinstance((f.get("reservation") or {}).get("duree_minutes"), int)
    if cle == "reservation.creneaux":
        return bool((f.get("reservation") or {}).get("creneaux"))
    if cle == "allergenes":
        return f.get("allergenes") in ALLERGENES
    return False


def controler(formulaire: Mapping[str, Any], faits: Mapping[str, Any] | None = None) -> Controle:
    """Le contrôle du formulaire : A (la création), B selon les missions et les services (la publication). ``faits`` : ce que la base du client
    porte déjà (une carte synchronisée, des horaires venus de la caisse) ; une donnée déjà là n'est jamais redemandée."""
    f = completer(formulaire)
    faits = faits or {}
    nom, a_completer, refus = _a(f, faits)
    controle = Controle(a_manquer=nom, a_completer=a_completer, mise_en_ligne_refusee=refus, zones_sans_minimum=zones_sans_minimum(f, faits), erreurs=erreurs_de_saisie(f))
    missions = set(f.get("missions") or ()) if isinstance(f.get("missions"), list) else set()
    services = set(f.get("services") or ()) if isinstance(f.get("services"), list) else set()
    for d in DONNEES.values():
        if d.niveau == B and requise(d, missions, services) and not _b_present(d.cle, f, faits):
            controle.b_manquer.append(d.cle)
    for regle in f.get("regles_inconnues") or []:
        controle.signalements.append(f"regle_inconnue:{str(regle)[:80]}")
    return controle
