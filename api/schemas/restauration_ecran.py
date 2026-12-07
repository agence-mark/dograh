"""[.mark] Module Restauration, lot 12 : les corps et les réponses des routes des écrans du fork (Entreprise › Carte, Livraison, Réglages restaurant).

Des routes du FORK seulement (le portail écrit directement dans la base du restaurant, contrat portail ↔ fork § 1) : elles ne figurent pas dans
``contrat_portail_fork.json``. Aucun texte de caisse ; montants en centimes ; corps fermés (``extra="forbid"``).
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

TypeDeCommande = Literal["emporter", "livraison", "sur_place", "reservation"]
MoyenDePaiement = Literal["carte", "especes", "titre_restaurant", "cheque", "en_ligne", "carte_livraison"]
Annonce = Literal["heure_fixe", "tranche", "duree"]


class EtablissementDuModule(BaseModel):
    id: int
    nom: str
    cle: str | None = Field(default=None, description="La clé de la fiche de l'établissement (celle de « Entreprise › Établissements ») : le lien entre la fiche et le classeur.")


class ModuleRendu(BaseModel):
    actif: bool = Field(description="Le module Restauration est allumé pour cette organisation.")
    etablissements: list[EtablissementDuModule] = Field(description="Les établissements de la base du client (le sélecteur des onglets du module).")


class ModuleDemande(BaseModel):
    model_config = ConfigDict(extra="forbid")

    actif: bool


# --------------------------------------------------------------------------- la carte


class CarteRendue(BaseModel):
    """La carte au format commun, exceptions appliquées, chaque objet avec sa ``portee`` ; plus les ruptures, la source et la dernière mise à jour."""

    version: int
    categories: list[dict[str, Any]]
    produits: list[dict[str, Any]]
    groupes: list[dict[str, Any]]
    formules: list[dict[str, Any]]
    ruptures: list[dict[str, Any]]
    derniere_maj: datetime | None = None
    lecture_seule: bool = Field(description="La caisse porte la carte (la prise la lit) : elle se tient dans la caisse, pas ici.")
    prise: str


class EtoileDemandee(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ref: str = Field(min_length=1, max_length=120)
    etoile: bool


Allergene = Literal[
    "gluten", "crustaces", "oeufs", "poissons", "arachides", "soja", "lait", "fruits_a_coque",
    "celeri", "moutarde", "sesame", "sulfites", "lupin", "mollusques",
]


class IngredientDemande(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nom: str = Field(min_length=1, max_length=80)
    retirable: bool = False


class ProduitDemande(BaseModel):
    """Ingrédients et allergènes d'un produit. Un champ absent reste intact ; ``allergenes`` vide ``null`` = inconnu, ``[]`` = aucun allergène."""

    model_config = ConfigDict(extra="forbid")

    ref: str = Field(min_length=1, max_length=120)
    ingredients: list[IngredientDemande] | None = Field(default=None, max_length=60)
    allergenes: list[Allergene] | None = None
    alcool: bool | None = Field(default=None, description="Le produit contient de l'alcool (un titre-restaurant ne le paie pas).")

    @model_validator(mode="after")
    def _pas_de_null_sur_une_colonne_non_nulle(self):
        """Même famille qu'EnvoiChange (coordinateur 04/12 03 h 26) : ``alcool`` est NOT NULL ; ``allergenes`` garde son ``null`` (« inconnu »), ``ingredients`` aussi (liste vidée)."""
        _refuser_les_null(self, frozenset({"allergenes", "ingredients"}))
        return self


class SynonymesDemandes(BaseModel):
    """La liste des synonymes d'un produit, REMPLACÉE ; elle est active tout de suite (au plus 10, 80 caractères chacun)."""

    model_config = ConfigDict(extra="forbid")

    ref: str = Field(min_length=1, max_length=120)
    synonymes: list[str] = Field(max_length=10)


class SynonymesRelus(BaseModel):
    model_config = ConfigDict(extra="forbid")

    ref: str = Field(min_length=1, max_length=120)
    synonymes: list[str] | None = Field(default=None, max_length=10, description="Corrigés ; absents : les propositions telles quelles.")


class ImportDemande(BaseModel):
    """``caisse`` : relit la carte de la prise de l'établissement. ``fichier`` : la carte au format commun (``carte``), rangée selon la portée."""

    model_config = ConfigDict(extra="forbid")

    source: Literal["caisse", "fichier"]
    carte: dict[str, Any] | None = Field(default=None, description="La carte au format commun (``source`` = ``fichier``).")


class ImportRendu(BaseModel):
    ajoutes: int = 0
    changes: int = 0
    retires: int = 0
    conserves: int = 0
    sans_code_caisse: int = 0
    sans_role: int = 0
    synonymes_proposes: int = 0


class OkRendu(BaseModel):
    ok: bool


class AllergenesValidation(BaseModel):
    """Lot 15 (D22) : une personne valide les allergènes d'un produit ou d'une option. Sans liste, la suggestion en attente est validée telle quelle."""

    model_config = ConfigDict(extra="forbid")

    objet: Literal["produit", "option"] = "produit"
    allergenes: list[Allergene] | None = Field(default=None, max_length=14)


class AllergenePropose(BaseModel):
    objet: Literal["produit", "option"]
    ref: str
    nom: str
    allergenes: list[Allergene]


class IngredientAPreciser(BaseModel):
    objet: Literal["produit", "option"]
    ref: str
    nom: str
    ingredients: list[str]


class EcartAllergenes(BaseModel):
    objet: Literal["produit", "option"]
    ref: str
    nom: str | None
    nature: Literal["different", "caisse_seule", "ici_seulement"]
    ici: list[Allergene] | None
    caisse: list[Allergene] | None
    suggestion: list[Allergene] | None


class EcartsRendus(BaseModel):
    """Ce que « Vérifier depuis ma caisse » rend : les écarts à trancher par une personne (rien n'est écrit)."""

    ecarts: list[EcartAllergenes]


class SuggestionRendue(BaseModel):
    """Ce que la suggestion a posé : jamais affirmé (``proposes``), les ingrédients composés à préciser, et ce qu'une personne avait déjà écrit (non touché)."""

    proposes: list[AllergenePropose]
    a_preciser: list[IngredientAPreciser]
    deja_ecrits: int


# --------------------------------------------------------------------------- la livraison


class ZoneDite(BaseModel):
    id: int | None = None
    nom: str = Field(min_length=1, max_length=80)
    forme: Literal["communes", "rayon"]
    cercle_km: float | None = Field(default=None, gt=0, le=200, description="Le cercle du schéma ; pour une zone par rayons, c'est le rayon.")
    communes: list[str] = Field(default_factory=list, max_length=400, description="Codes INSEE (zone par communes).")
    exclues: list[str] = Field(default_factory=list, max_length=400, description="Codes INSEE refusés : jamais livrés, même dans la zone.")
    frais: int | None = Field(default=None, ge=0, le=100_000, description="Centimes ; vide : inconnu (jamais 0 par défaut), un 0 saisi est « gratuit » (DC-1).")
    minimum: int | None = Field(default=None, ge=0, le=1_000_000, description="Centimes ; vide : inconnu (jamais 0 par défaut), un 0 saisi est « pas de minimum » (DC-1).")
    gratuite_des: int | None = Field(default=None, ge=0, le=1_000_000)
    delai: int | None = Field(default=None, ge=0, le=240, description="Minutes annoncées pour cette zone : de 5 à 240 par pas de 5 (la règle du bouton) ; vide ou 0 : non renseigné (jamais écrit 0).")

    @field_validator("delai")
    @classmethod
    def _delai_du_bouton(cls, delai: int | None) -> int | None:
        """Plan du lot 4 § 2 bis (coordinateur 04/12 14 h 30 ; P10, piège 38) : l'écran Livraison suit la règle du bouton (``restauration_temps.chiffre_saisi``) ; 600, 3, 33 : 422."""
        from api.db.bases_clients.restauration_temps import chiffre_saisi

        chiffre_saisi(delai)  # ``ValueError`` hors bornes : refusé par le schéma
        return delai


class ZoneRendue(BaseModel):
    """Une zone telle que la base la porte. Audit 1 de L4-5 (moyen, coordinateur 04/12 22 h 58) : la règle d'ENTRÉE (``ZoneDite`` : délai du bouton, bornes, longueurs) ne
    s'applique jamais au rendu ; le portail écrit directement dans la base, une zone ancienne à 33 ou 600 se lit (sinon l'écran Livraison fait 500 et le restaurateur ne
    peut ni voir ni corriger ses zones). Mêmes champs que ``ZoneDite``, sans ses contrôles."""

    id: int
    nom: str
    forme: Literal["communes", "rayon"]
    cercle_km: float | None = Field(default=None, description="Le cercle du schéma ; pour une zone par rayons, c'est le rayon.")
    communes: list[str] = Field(default_factory=list, description="Codes INSEE (zone par communes).")
    exclues: list[str] = Field(default_factory=list, description="Codes INSEE refusés : jamais livrés, même dans la zone.")
    frais: int | None = Field(default=None, description="Centimes ; vide : inconnu (jamais 0 par défaut), un 0 saisi est « gratuit » (DC-1).")
    minimum: int | None = Field(default=None, description="Centimes ; vide : inconnu (jamais 0 par défaut), un 0 saisi est « pas de minimum » (DC-1).")
    gratuite_des: int | None = None
    delai: int | None = Field(default=None, description="Minutes annoncées pour cette zone, telles qu'en base ; vide : non renseigné (jamais 0).")
    rayon_km: float | None = None
    ordre: int = 0


class CommuneTrouvee(BaseModel):
    insee: str
    nom: str
    code_postal: str | None = None
    km: float
    zone_id: int | None = None
    refusee: bool = False


class LivraisonRendue(BaseModel):
    centre_connu: bool = Field(description="Faux : la commune de l'établissement n'est pas connue, aucune commune ne peut être cherchée.")
    commune: str | None = None
    zones: list[ZoneRendue]
    communes: list[CommuneTrouvee]


class ZonesDemandees(BaseModel):
    """L'ensemble des zones de l'établissement (au plus 5), dans l'ordre des cercles. Une zone avec son ``id`` est mise à jour, sans ``id`` créée,
    une zone absente est retirée."""

    model_config = ConfigDict(extra="forbid")

    zones: list[ZoneDite] = Field(max_length=5)


# --------------------------------------------------------------------------- les réglages


def _refuser_les_null(modele: BaseModel, nullables: frozenset[str] = frozenset()) -> None:
    """Un champ absent ne change rien ; un ``null`` EXPLICITE écrirait NULL dans une colonne NOT NULL (erreur 500) : refusé en 422 avant toute écriture. ``nullables`` :
    les seuls champs dont la colonne accepte NULL (écart 9 tranche 1 pour ``ReglageChange`` ; F58, clôture lot 3, pour les autres schémas de l'écran)."""
    nuls = sorted(n for n in modele.model_fields_set if n not in nullables and getattr(modele, n) is None)
    if nuls:
        raise ValueError(f"null is not allowed for: {', '.join(nuls)}")


class TypeReglage(BaseModel):
    type: TypeDeCommande
    ouvert: bool = True
    pause_jusqu_a: datetime | None = None
    fin_par_jour: dict[str, str] = Field(default_factory=dict, description="Heure de fin par jour (``1`` = lundi) : ``{\"1\": \"22:00\"}``.")
    planifiee_permise: bool = False
    delai_minimal: int = 0
    jours_a_l_avance: int = 0
    delai_annonce: int | None = None
    annonce: Annonce = "duree"


class TypeChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: TypeDeCommande
    ouvert: bool | None = None
    fin_par_jour: dict[str, str] | None = None
    planifiee_permise: bool | None = None
    delai_minimal: int | None = Field(default=None, ge=0, le=1440)
    jours_a_l_avance: int | None = Field(default=None, ge=0, le=365)
    annonce: Annonce | None = None

    @model_validator(mode="after")
    def _pas_de_null_sur_une_colonne_non_nulle(self):
        """F58 : aucun champ de ce schéma n'est nullable. ``delai_annonce`` n'y est plus (décision du coordinateur du 04/12 16 h 4x, V-5 et P10) : le chiffre
        n'a qu'un écrivain, le bouton du temps d'attente (``PUT …/temps``) ; envoyé ici, c'est un champ inconnu (422)."""
        _refuser_les_null(self)
        return self


NumeroMode = Literal["aucun", "moyen", "type"]
HEURE = r"^([01][0-9]|2[0-3]):[0-5][0-9]$"


class ReglageDuModule(BaseModel):
    prefixe_numero_court: str = ""
    numero_mode: NumeroMode = "aucun"
    prefixe_mixte: str = "MIX"
    notes_libres: bool = True
    titre_alcool_exclu: bool = True
    titre_sans_rendu: bool = True
    pause_caisse_pause_telephone: bool = Field(default=True, description="Quand la caisse passe en pause, l'agent du téléphone se met en pause aussi.")
    moyens_paiement: list[MoyenDePaiement] = Field(default_factory=list)
    plafond_titre_restaurant: int | None = None
    conservation_client_mois: int = 12
    filet_retenue_min: int = Field(
        default=2,
        description="Minutes après le dernier « oui » avant que le filet reprenne une commande dont la fin d'appel n'a pas été jouée. Elle ne part qu'une fois l'appel fini "
                    "(noté terminé ou, à la voix, plus long que la durée maximale d'un appel) ; une commande qui ne peut pas partir alerte le restaurant une fois.")
    reprise_de_l_alerte_min: int = Field(
        default=5,
        description="Minutes après lesquelles une alerte au restaurant, marquée mais jamais confirmée partie (le serveur s'est arrêté pendant l'envoi), est reprise et dite une fois.")
    quantite_max: int = Field(default=20, description="La quantité maximale d'un même article sur une ligne de commande (au-delà, l'agent refuse et le dit).")
    nombre_de_propositions: int = Field(default=3, description="Combien d'articles l'agent propose au plus : les plus proches d'un mot pas trouvé, les choix d'une vente en plus.")
    tolerance_heure_voulue_min: int = Field(
        default=1, description="Jusqu'à combien de minutes après maintenant une heure demandée vaut « tout de suite » ; au-delà, c'est une commande pour plus tard.")
    communes_livrees_max: int = Field(default=8, description="Combien de communes livrées l'agent peut citer au plus quand l'adresse est hors de la zone de livraison.")
    sms_au_restaurant: bool = Field(
        default=False, description="Les alertes au restaurant partent aussi par SMS aux personnes de l'équipe marquées destinataires. Éteint par défaut : le portail montre toujours tout.")
    courriel_au_restaurant: bool = Field(
        default=False, description="Les alertes au restaurant partent aussi par courriel aux adresses de notification. Éteint par défaut : le portail montre toujours tout.")
    meilleure_vente_semaines: int = Field(
        default=4, description="Sur combien de semaines de ventes la meilleure vente de chaque catégorie se calcule (conseil au client qui hésite, D3 d'Evan ; 1 à 4, Q-N7).")


class ReglageChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prefixe_numero_court: str | None = Field(default=None, pattern=r"^[A-Z0-9]{0,4}$")
    numero_mode: NumeroMode | None = None
    prefixe_mixte: str | None = Field(default=None, pattern=r"^[A-Z0-9]{0,4}$")
    notes_libres: bool | None = None
    titre_alcool_exclu: bool | None = None
    titre_sans_rendu: bool | None = None
    pause_caisse_pause_telephone: bool | None = None
    sources: dict[Literal["carte", "ruptures", "etat", "horaires"], Literal["caisse", "ici"]] | None = Field(
        default=None, description="Source par objet : ``ici`` = tenu à cet endroit, ``caisse`` = lu chez la caisse. Fusionné avec ce qui existe.")
    moyens_paiement: list[MoyenDePaiement] | None = Field(default=None, max_length=5)
    plafond_titre_restaurant: int | None = Field(default=None, ge=0, le=1_000_000)
    conservation_client_mois: int | None = Field(default=None, ge=1, le=36)
    filet_retenue_min: int | None = Field(default=None, ge=1, le=120)  # les bornes de la migration 054
    reprise_de_l_alerte_min: int | None = Field(default=None, ge=1, le=120)  # les bornes de la migration 063 (clôture lot 3, R2)
    quantite_max: int | None = Field(default=None, ge=1, le=99)  # les bornes de la migration 066 (clôture lot 3, DC-2)
    nombre_de_propositions: int | None = Field(default=None, ge=1, le=5)  # idem (RE-9)
    tolerance_heure_voulue_min: int | None = Field(default=None, ge=1, le=15)  # les bornes de la migration 070 (clôture lot 3, DC-2, deuxième tranche)
    communes_livrees_max: int | None = Field(default=None, ge=1, le=20)  # idem
    sms_au_restaurant: bool | None = None  # clôture lot 3, P14 (migration 072) : éteint par défaut ; un null explicite est refusé (422), comme au lot 6
    courriel_au_restaurant: bool | None = None  # idem
    meilleure_vente_semaines: int | None = Field(default=None, ge=1, le=4)  # les bornes de la migration 073 (L4-2 ; Q-N7 tranchée par Pierre le 04/12) ; hors bornes : 422, jamais 500

    @model_validator(mode="after")
    def _pas_de_null_sur_une_colonne_non_nulle(self):
        """Un champ absent ne change rien ; un ``null`` EXPLICITE écrirait NULL dans une colonne NOT NULL (erreur 500). Seul ``plafond_titre_restaurant`` est nullable (« aucun plafond »)."""
        _refuser_les_null(self, frozenset({"plafond_titre_restaurant"}))
        return self


class EnvoiHeureChangee(BaseModel):
    texte: str | None = None
    actif: bool = False


class EnvoiChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    texte: str | None = Field(default=None, min_length=1, max_length=480)
    actif: bool | None = None

    @model_validator(mode="after")
    def _pas_de_null_sur_une_colonne_non_nulle(self):
        """Coordinateur 04/12 03 h 26 (EnvoiChange, même règle que l'écart 9) : ``texte`` et ``actif`` sont NOT NULL dans ``resto_envoi`` ; un ``null`` est un 422."""
        _refuser_les_null(self)
        return self


class Seuils(BaseModel):
    alerte_sans_reponse_min: int = 3
    releve_messages_min: int = 5


class SeuilsChanges(BaseModel):
    model_config = ConfigDict(extra="forbid")

    alerte_sans_reponse_min: int | None = Field(default=None, ge=1, le=120)
    releve_messages_min: int | None = Field(default=None, ge=1, le=120)

    @model_validator(mode="after")
    def _pas_de_null_sur_une_colonne_non_nulle(self):
        """F58 : les deux colonnes de ``resto_liaison`` sont NOT NULL."""
        _refuser_les_null(self)
        return self


class ImprimanteReglage(BaseModel):
    mode_planifiee: Literal["differe", "immediat"]
    minutes_avant: int


class ImprimanteChangee(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode_planifiee: Literal["differe", "immediat"] | None = None
    minutes_avant: int | None = Field(default=None, ge=0, le=240)

    @model_validator(mode="after")
    def _pas_de_null_sur_une_colonne_non_nulle(self):
        """F58 : les deux colonnes de ``resto_imprimante`` sont NOT NULL."""
        _refuser_les_null(self)
        return self


class FermetureExceptionnelle(BaseModel):
    """Un jour de fermeture ou plusieurs (début et fin INCLUS, heure locale) : l'agent dit que le restaurant est fermé."""

    model_config = ConfigDict(extra="forbid")

    id: int | None = None
    du: date
    au: date
    motif: str | None = Field(default=None, max_length=120)

    @model_validator(mode="after")
    def _ordre(self):
        if self.au < self.du:
            raise ValueError("au must not be before du")
        return self


class FermetureRendue(BaseModel):
    """Une fermeture telle que la base la porte (``_fermetures_a_venir``). Famille du moyen de l'audit 1 de L4-5 : le rendu n'hérite pas des contrôles d'entrée de
    ``FermetureExceptionnelle`` (motif de 120 au plus, fin après le début) ; la colonne ``motif`` est libre, une fermeture écrite ailleurs se lit."""

    id: int | None = None
    du: date
    au: date
    motif: str | None = None


class SourceDeObjet(BaseModel):
    objet: Literal["carte", "ruptures", "etat", "horaires", "remises", "clients"]
    reglable: bool = Field(default=False, description="Le restaurant peut choisir de le tenir ici alors que la caisse le porte.")
    mode: Literal["caisse", "ici"] = Field(description="``caisse`` : la prise branchée porte cet objet (lecture seule ici) ; ``ici`` : tenu à cet endroit.")
    prise_sait: bool = Field(description="La fiche de capacités de la prise sait lire cet objet.")


class ReglagesRendus(BaseModel):
    types: list[TypeReglage]
    reglage: ReglageDuModule
    fermetures: list[FermetureRendue] = Field(default_factory=list, description="Les fermetures exceptionnelles en cours ou à venir.")
    envoi_heure_changee: EnvoiHeureChangee
    seuils: Seuils | None = Field(default=None, description="Vide : aucune caisse n'est reliée.")
    imprimante: ImprimanteReglage | None = None
    horaires_fiche: dict[str, list[dict[str, str]]] = Field(default_factory=dict, description="Par jour anglais : ``[{from, to}]``.")
    horaires_caisse: dict[str, Any] | None = None
    sources: list[SourceDeObjet]
    prise: str
    caisse_porte_l_etat: bool


class ReglagesChanges(BaseModel):
    model_config = ConfigDict(extra="forbid")

    types: list[TypeChange] | None = Field(default=None, max_length=4)
    reglage: ReglageChange | None = None
    fermetures: list[FermetureExceptionnelle] | None = Field(default=None, max_length=60, description="Remplace la liste des fermetures en cours ou à venir (absente : intacte).")
    envoi_heure_changee: EnvoiChange | None = None
    seuils: SeuilsChanges | None = None
    imprimante: ImprimanteChangee | None = None


class LigneDHistorique(BaseModel):
    id: int
    objet: str
    objet_dit: str
    ligne_id: str
    operation: Literal["insert", "update", "delete"]
    avant: str | None = None
    apres: str | None = None
    source: str
    auteur: str
    le: datetime


class HistoriqueRendu(BaseModel):
    lignes: list[LigneDHistorique]
    suite: int | None = Field(default=None, description="Identifiant à passer en ``avant`` pour la page suivante ; vide : c'est la fin.")
