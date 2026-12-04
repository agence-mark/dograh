"use client";

/**
 * [.mark] Module Restauration, lot 12 : les appels des écrans du fork (Entreprise › Carte, Livraison, Réglages restaurant) aux routes
 * ``api/routes/restauration_ecran.py`` et ``restauration_caisse.py``.
 *
 * Le client généré se régénère à la fusion par la fenêtre principale (un sous-agent ne commite jamais le client généré) : ce module
 * s'appuie sur le même client HTTP et se remplace alors par les fonctions générées. Les types sont ceux des schémas de
 * ``api/schemas/restauration_ecran.py``. Montants en centimes.
 */
import { client } from "@/client/client.gen";

const JSON_ENTETE = { "Content-Type": "application/json" };
const RACINE = "/api/v1/restauration";

/** Le client rend `{ data, error }` sans jamais lever : une réponse typée à la main. */
export type Reponse<T> = { data?: T; error?: unknown; response?: Response };
const lire = <T>(p: Promise<unknown>) => p as Promise<Reponse<T>>;

// --------------------------------------------------------------------------- le module

export interface EtablissementDuModule {
    id: number;
    nom: string;
    /** La clé de la fiche (Entreprise › Établissements) : le lien entre la fiche et le classeur. */
    cle?: string | null;
}
export interface ModuleRendu {
    actif: boolean;
    etablissements: EtablissementDuModule[];
}
export const lireLeModule = () => lire<ModuleRendu>(client.get({ url: `${RACINE}/module` }));
export const poserLeModule = (actif: boolean) =>
    lire<ModuleRendu>(client.put({ url: `${RACINE}/module`, body: { actif }, headers: JSON_ENTETE }));

// --------------------------------------------------------------------------- la carte

export type Portee = "enseigne" | "etablissement" | "exception";
export interface Surcouche {
    synonymes: string[];
    synonymes_a_relire: string[];
    etoile: boolean;
    lexique: string[];
    phrase: string | null;
    /** Le produit contient de l'alcool (surcouche) : un titre-restaurant ne le paie pas. */
    alcool?: boolean;
}
export interface Declinaison {
    id: string;
    nom: string;
    code_caisse: string | null;
    prix: number;
    prix_par_mode: Record<string, number> | null;
    vendable: boolean;
}
export interface Produit extends Surcouche {
    id: string;
    nom: string;
    description: string | null;
    categorie_id: string | null;
    ingredients: { nom: string; retirable?: boolean }[];
    /** `null` = inconnu, `[]` = aucun, sinon les codes parmi les 14. */
    allergenes: string[] | null;
    origine: string | null;
    tva_par_mode: Record<string, number>;
    declinaisons: Declinaison[];
    groupes: string[];
    source: string;
    maj_le?: string | null;
    portee: Portee;
}
export interface OptionDeGroupe {
    id: string;
    nom: string;
    code_caisse: string | null;
    prix: number;
    retirable: boolean;
}
export interface Groupe {
    id: string;
    nom: string;
    min: number;
    max: number;
    max_par_option: number;
    defaut: string[];
    role: "choix" | "supplement" | "moities";
    options: OptionDeGroupe[];
    portee: Portee;
}
export interface Formule {
    id: string;
    nom: string;
    code_caisse: string | null;
    prix: number;
    lignes: unknown;
    portee: Portee;
}
export interface Categorie extends Surcouche {
    id: string;
    nom: string;
    parent_id: string | null;
    ordre: number;
    portee: Portee;
}
export interface Rupture {
    code_caisse: string;
    disponible: boolean;
    stock: number | null;
    debut: string;
    fin: string | null;
    source: string;
}
export interface CarteRendue {
    version: number;
    categories: Categorie[];
    produits: Produit[];
    groupes: Groupe[];
    formules: Formule[];
    ruptures: Rupture[];
    derniere_maj: string | null;
    lecture_seule: boolean;
    prise: string;
}
export interface ImportRendu {
    ajoutes: number;
    changes: number;
    retires: number;
    conserves: number;
    sans_code_caisse: number;
    synonymes_proposes: number;
}

const E = (id: number) => `${RACINE}/etablissements/${id}`;

export const lireLaCarte = (etab: number) => lire<CarteRendue>(client.get({ url: `${E(etab)}/carte` }));
export const poserEtoile = (etab: number, ref: string, etoile: boolean) =>
    lire<{ ok: boolean }>(client.put({ url: `${E(etab)}/carte/etoile`, body: { ref, etoile }, headers: JSON_ENTETE }));
export const poserLesSynonymes = (etab: number, ref: string, synonymes: string[]) =>
    lire<{ ok: boolean }>(client.put({ url: `${E(etab)}/carte/synonymes`, body: { ref, synonymes }, headers: JSON_ENTETE }));
/** Ingrédients et allergènes (surcouche quand la caisse porte le produit). Un champ absent reste intact ; `allergenes: null` = inconnu, `[]` = aucun. */
export interface ProduitEcrit {
    ingredients?: { nom: string; retirable: boolean }[];
    allergenes?: string[] | null;
    alcool?: boolean;
}
export const ecrireLeProduit = (etab: number, ref: string, champs: ProduitEcrit) =>
    lire<{ ok: boolean }>(client.put({ url: `${E(etab)}/carte/produit`, body: { ref, ...champs }, headers: JSON_ENTETE }));
export const validerLesSynonymes = (etab: number, ref: string, synonymes?: string[]) =>
    lire<{ ok: boolean }>(client.post({ url: `${E(etab)}/carte/synonymes/relus`, body: { ref, synonymes }, headers: JSON_ENTETE }));
export const importerLaCarte = (etab: number, source: "caisse" | "fichier", carte?: Record<string, unknown>) =>
    lire<ImportRendu>(client.post({ url: `${E(etab)}/carte/import`, body: { source, carte }, headers: JSON_ENTETE }));
/** Scan W46 (lot 20) : la photo d'une carte (base64) devient une PROPOSITION de carte au format commun ; rien n'est écrit, la personne la relit puis l'importe. */
export const lireUnePhotoDeLaCarte = (etab: number, image: string, type_image: string) =>
    lire<{ carte: Record<string, unknown> & { produits?: { nom: string }[] }; lus: number; ecartes: number }>(
        client.post({ url: `${E(etab)}/carte/photo`, body: { image, type_image }, headers: JSON_ENTETE }),
    );
/** Une rupture passe par la route de la caisse (elle la pousse à la prise si elle sait la poser). */
export const poserUneRupture = (etab: number, code_caisse: string, disponible: boolean, fin?: string | null) =>
    lire<{ ok: boolean; poussee_a_la_caisse: boolean }>(
        client.post({ url: `${E(etab)}/ruptures`, body: { code_caisse, disponible, fin: fin ?? null }, headers: JSON_ENTETE }),
    );

// --------------------------------------------------------------------------- la livraison

export interface Zone {
    id: number | null;
    nom: string;
    forme: "communes" | "rayon";
    cercle_km: number | null;
    communes: string[];
    exclues: string[];
    frais: number | null; // DC-1 : vide = non saisi (inconnu), jamais 0
    minimum: number | null;
    gratuite_des: number | null;
    delai: number | null;
}
export interface CommuneTrouvee {
    insee: string;
    nom: string;
    code_postal: string | null;
    km: number;
    zone_id: number | null;
    refusee: boolean;
}
export interface LivraisonRendue {
    centre_connu: boolean;
    commune: string | null;
    zones: (Zone & { id: number })[];
    communes: CommuneTrouvee[];
}
export const lireLaLivraison = (etab: number, rayon_km: number) =>
    lire<LivraisonRendue>(client.get({ url: `${E(etab)}/livraison`, query: { rayon_km } }));
export const ecrireLesZones = (etab: number, zones: Zone[], rayon_km: number) =>
    lire<LivraisonRendue>(client.put({ url: `${E(etab)}/livraison/zones`, query: { rayon_km }, body: { zones }, headers: JSON_ENTETE }));

// --------------------------------------------------------------------------- les réglages

export type TypeDeCommande = "emporter" | "livraison" | "sur_place" | "reservation";
export type FormatAnnonce = "heure_fixe" | "tranche" | "duree";
export interface TypeReglage {
    type: TypeDeCommande;
    ouvert: boolean;
    pause_jusqu_a: string | null;
    fin_par_jour: Record<string, string>;
    planifiee_permise: boolean;
    delai_minimal: number;
    jours_a_l_avance: number;
    delai_annonce: number | null;
    annonce: FormatAnnonce;
}
export type MoyenDePaiement = "carte" | "especes" | "titre_restaurant" | "cheque" | "en_ligne" | "carte_livraison";
export interface ReglageDuModule {
    prefixe_numero_court: string;
    numero_mode: "aucun" | "moyen" | "type";
    prefixe_mixte: string;
    notes_libres: boolean;
    titre_alcool_exclu: boolean;
    titre_sans_rendu: boolean;
    pause_caisse_pause_telephone: boolean;
    moyens_paiement: MoyenDePaiement[];
    plafond_titre_restaurant: number | null;
    conservation_client_mois: number;
    /** Minutes après le dernier « oui » avant que le filet reprenne une commande dont la fin d'appel n'a pas été jouée (1 à 120). */
    filet_retenue_min: number;
    /** Minutes après lesquelles une alerte au restaurant jamais confirmée partie (serveur arrêté pendant l'envoi) est reprise (1 à 120). */
    reprise_de_l_alerte_min: number;
    /** La quantité maximale d'un même article sur une ligne de commande (1 à 99). */
    quantite_max: number;
    /** Combien d'articles l'agent propose au plus : les plus proches d'un mot pas trouvé, les choix d'une vente en plus (1 à 5). */
    nombre_de_propositions: number;
    /** Jusqu'à combien de minutes après maintenant une heure demandée vaut « tout de suite » ; au-delà, une commande pour plus tard (1 à 15). */
    tolerance_heure_voulue_min: number;
    /** Combien de communes livrées l'agent peut citer au plus quand l'adresse est hors de la zone de livraison (1 à 20). */
    communes_livrees_max: number;
    /** P14 : les alertes au restaurant partent aussi par SMS aux destinataires de l'équipe (éteint par défaut ; le portail montre toujours tout). */
    sms_au_restaurant: boolean;
    /** P14 : les alertes au restaurant partent aussi par courriel aux adresses de notification (éteint par défaut). */
    courriel_au_restaurant: boolean;
    /** Lot 4 (L4-3, Q-N7) : sur combien de semaines de ventes la meilleure vente de chaque catégorie se calcule (1 à 4, défaut 4). */
    meilleure_vente_semaines: number;
}
export type ObjetReglable = "carte" | "ruptures" | "etat" | "horaires";
export interface SourceDeObjet {
    objet: ObjetReglable | "remises" | "clients";
    mode: "caisse" | "ici";
    prise_sait: boolean;
    /** Le restaurant peut choisir de le tenir ici alors que la caisse le porte. */
    reglable: boolean;
}
/** Un jour de fermeture ou plusieurs (début et fin INCLUS, heure locale de l'établissement). */
export interface FermetureExceptionnelle {
    id?: number | null;
    du: string;
    au: string;
    motif?: string | null;
}
export interface ReglagesRendus {
    types: TypeReglage[];
    reglage: ReglageDuModule;
    fermetures: FermetureExceptionnelle[];
    envoi_heure_changee: { texte: string | null; actif: boolean };
    seuils: { alerte_sans_reponse_min: number; releve_messages_min: number } | null;
    imprimante: { mode_planifiee: "differe" | "immediat"; minutes_avant: number } | null;
    horaires_fiche: Record<string, { from: string; to: string }[]>;
    horaires_caisse: Record<string, unknown> | null;
    sources: SourceDeObjet[];
    prise: string;
    caisse_porte_l_etat: boolean;
}
export type ReglagesChanges = Partial<{
    types: Partial<TypeReglage> & { type: TypeDeCommande }[];
    reglage: Partial<ReglageDuModule> & { sources?: Partial<Record<ObjetReglable, "caisse" | "ici">> };
    fermetures: FermetureExceptionnelle[];
    envoi_heure_changee: { texte?: string; actif?: boolean };
    seuils: Partial<{ alerte_sans_reponse_min: number; releve_messages_min: number }>;
    imprimante: Partial<{ mode_planifiee: "differe" | "immediat"; minutes_avant: number }>;
}>;
export const lireLesReglages = (etab: number) => lire<ReglagesRendus>(client.get({ url: `${E(etab)}/reglages` }));
export const ecrireLesReglages = (etab: number, changes: ReglagesChanges) =>
    lire<ReglagesRendus>(client.put({ url: `${E(etab)}/reglages`, body: changes, headers: JSON_ENTETE }));

export interface LigneDHistorique {
    id: number;
    objet: string;
    objet_dit: string;
    ligne_id: string;
    operation: "insert" | "update" | "delete";
    avant: string | null;
    apres: string | null;
    source: string;
    auteur: string;
    le: string;
}
export const lireLHistorique = (etab: number, avant?: number | null) =>
    lire<{ lignes: LigneDHistorique[]; suite: number | null }>(client.get({ url: `${E(etab)}/historique`, query: { limite: 30, ...(avant ? { avant } : {}) } }));

// --------------------------------------------------------------------------- la caisse (route du lot 9)

export interface CaisseRendue {
    prise: string;
    etat: "aucune" | "ok" | "erreur" | "rompue";
    derniere_erreur: string | null;
    derniere_synchro: string | null;
    point_de_vente: string | null;
    mode_passif: boolean;
    derniere_releve: string | null;
    avertissements: string[];
    etat_caisse: { mode: "normal" | "deborde" | "pause"; minutes_en_plus: number; reprise: string | null; temps_preparation: number | null } | null;
    capacites: Record<string, unknown>;
    /** Lot 13 (F8) : la fiche de chaque prise qui se branche, branchée ou non. */
    prises?: Record<string, Record<string, unknown>>;
}
export const lireLaCaisse = (etab: number) => lire<CaisseRendue>(client.get({ url: `${E(etab)}/caisse` }));

// --------------------------------------------------------------------------- le temps (route du lot 6)

export interface TempsRendu {
    types: {
        type: TypeDeCommande;
        ouvert: boolean;
        raison: string | null;
        pause_jusqu_a: string | null;
        /** TA-13 : le chiffre du bouton de ce type (``delai_annonce``), celui que le bouton change ; ``null`` : non renseigné (jamais 0). */
        chiffre: number | null;
        /** TA-4 : le chiffre de ce type vient de la caisse (état lu dans la caisse, temps de préparation porté) : le bouton est en lecture seule. */
        chiffre_de_la_caisse: boolean;
        format: FormatAnnonce;
        delai_minutes: number | null;
        annonce: { phrase: string; minutes: number | null } | null;
        par_zone: { zone_id: number; nom: string; delai_zone: number | null; annonce: { phrase: string; minutes: number | null } | null }[];
    }[];
    lecture_seule: boolean;
    source_de_l_etat: "caisse" | "portail";
}
export const lireLeTemps = (etab: number) => lire<TempsRendu>(client.get({ url: `${E(etab)}/temps` }));
export const poserLeTemps = (
    etab: number,
    /** TA-13 : ``minutes`` est LE CHIFFRE annoncé (5 à 240, pas de 5), d'un type ou de la zone ``zone_id`` ; absent : pas touché. */
    corps: { type: TypeDeCommande; minutes?: number; zone_id?: number; pause?: { minutes?: number } | null },
) => lire<TempsRendu>(client.put({ url: `${E(etab)}/temps`, body: corps, headers: JSON_ENTETE }));
