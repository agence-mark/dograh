/**
 * [.mark] Lot 4, L4-3, reprise 3 (coordinateur, 04/12 16 h 1x ; P13, P10) : toute écriture de l'écran des réglages qui touche ce que montre le temps
 * d'attente (le chiffre, l'état d'un type) fait relire l'état du temps : le bouton et « Ce que l'agent annonce » montrent ce que l'agent dit.
 * Bouton 30, on enregistre 40 dans « Format et délais » : l'écran montre 40, et un clic − écrit 35 (jamais 25).
 * (L'écran s'affiche en anglais sous jsdom : les libellés cherchés sont les anglais.)
 * Et « Meilleure vente » refuse clairement une saisie hors de 1 à 4, sans la ramener en silence.
 */
import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { OngletReglagesRestaurant } from "./reglages-restaurant";

const lireLeTemps = vi.fn();
const ecrireLesReglages = vi.fn();
const poserLeTemps = vi.fn();
const avertissement = vi.fn();

vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: { id: 1 }, loading: false }) }));
vi.mock("./contexte", async (original) => ({
    ...(await original<typeof import("./contexte")>()),
    useModuleRestauration: () => ({
        etat: "pret", actif: true, etablissements: [{ id: 1, nom: "Casa", cle: "casa" }], etab: 1, poserEtab: () => undefined,
        relire: async () => undefined, poser: async () => true,
    }),
}));
vi.mock("../notifications", () => ({ notifier: { echec: vi.fn(), succes: vi.fn(), avertissement: (...a: unknown[]) => avertissement(...a), information: vi.fn() } }));
vi.mock("../notifications/echec-affiche", () => ({ echecAffiche: vi.fn() }));

const TYPE = { ouvert: true, pause_jusqu_a: null, fin_par_jour: {}, planifiee_permise: false, delai_minimal: 0, jours_a_l_avance: 0, annonce: "duree" };
function reglages(delai: number | null) {
    return {
        types: [
            { type: "emporter", ...TYPE, delai_annonce: delai }, { type: "livraison", ...TYPE, delai_annonce: null },
            { type: "sur_place", ...TYPE, delai_annonce: null }, { type: "reservation", ...TYPE, delai_annonce: null },
        ],
        reglage: {
            prefixe_numero_court: "", numero_mode: "aucun", prefixe_mixte: "MIX", notes_libres: true, titre_alcool_exclu: true, titre_sans_rendu: true,
            pause_caisse_pause_telephone: true, moyens_paiement: ["carte"], plafond_titre_restaurant: null, conservation_client_mois: 12, filet_retenue_min: 2,
            reprise_de_l_alerte_min: 5, quantite_max: 20, nombre_de_propositions: 3, tolerance_heure_voulue_min: 1, communes_livrees_max: 8,
            sms_au_restaurant: false, courriel_au_restaurant: false, meilleure_vente_semaines: 4,
        },
        fermetures: [], envoi_heure_changee: { texte: null, actif: false }, seuils: null, imprimante: null, horaires_fiche: {}, horaires_caisse: null,
        sources: [], prise: "portail", caisse_porte_l_etat: false,
    };
}
function temps(chiffre: number) {
    const ligne = (type: string, c: number | null) => ({
        type, ouvert: true, raison: null, pause_jusqu_a: null, chiffre: c, chiffre_de_la_caisse: false, format: "duree", delai_minutes: c,
        annonce: c === null ? null : { phrase: `dans ${c} minutes`, minutes: c }, par_zone: [],
    });
    return { types: [ligne("emporter", chiffre), ligne("livraison", null), ligne("sur_place", null), ligne("reservation", null)], lecture_seule: false, source_de_l_etat: "portail" };
}

vi.mock("./donnees", async (original) => ({
    ...(await original<typeof import("./donnees")>()),
    lireLesReglages: async () => ({ data: reglages(30), error: undefined }),
    lireLeTemps: () => lireLeTemps(),
    ecrireLesReglages: (...a: unknown[]) => ecrireLesReglages(...a),
    poserLeTemps: (...a: unknown[]) => poserLeTemps(...a),
    lireLHistorique: async () => ({ data: { lignes: [], suite: null }, error: undefined }),
}));
vi.mock("./donnees-salle", async (original) => ({
    ...(await original<typeof import("./donnees-salle")>()),
    lireLesEnvois: async () => ({ data: [], error: undefined }),
}));

async function ouvrir(partie: RegExp) {
    await act(async () => { render(<OngletReglagesRestaurant />); });
    const onglet = await screen.findByRole("button", { name: partie });
    await act(async () => { fireEvent.click(onglet); });
}

describe("l'écran des réglages relit le temps après une écriture qui le touche", () => {
    beforeEach(() => {
        let chiffre = 30;
        lireLeTemps.mockImplementation(async () => ({ data: temps(chiffre), error: undefined }));
        ecrireLesReglages.mockImplementation(async (_e: number, changes: { types?: { type: string; delai_annonce?: number | null }[] }) => {
            const emporter = changes.types?.find((x) => x.type === "emporter");
            if (emporter && typeof emporter.delai_annonce === "number") chiffre = emporter.delai_annonce;
            return { data: reglages(chiffre), error: undefined };
        });
        poserLeTemps.mockImplementation(async (_e: number, corps: { minutes?: number }) => {
            if (corps.minutes !== undefined) chiffre = corps.minutes;
            return { data: temps(chiffre), error: undefined };
        });
    });
    afterEach(() => { cleanup(); vi.clearAllMocks(); });

    it("« Format et délais » à 40 : le bouton montre 40 et un clic − écrit 35", async () => {
        await ouvrir(/^Waiting time$/);
        expect(screen.getByText("30 min")).toBeTruthy();
        fireEvent.change(screen.getByLabelText("Time Pickup"), { target: { value: "40" } });
        await act(async () => { fireEvent.click(screen.getByRole("button", { name: /Save format and times/ })); });
        expect(screen.getByText("40 min")).toBeTruthy();
        await act(async () => { fireEvent.click(screen.getByRole("button", { name: /Minus 5 minutes · Pickup/ })); });
        expect(poserLeTemps).toHaveBeenCalledWith(1, { type: "emporter", minutes: 35 });
    });

    it("reprise 4 (V-5, P10 : le bouton seul écrit le chiffre) : clic +, autre onglet, retour, « Enregistrer le format » : le chiffre reste 35", async () => {
        await ouvrir(/^Waiting time$/);
        await act(async () => { fireEvent.click(screen.getByRole("button", { name: /Plus 5 minutes · Pickup/ })); });
        expect(poserLeTemps).toHaveBeenCalledWith(1, { type: "emporter", minutes: 35 });
        await act(async () => { fireEvent.click(screen.getByRole("button", { name: /^Orders$/ })); });
        await act(async () => { fireEvent.click(screen.getByRole("button", { name: /^Waiting time$/ })); });
        await act(async () => { fireEvent.click(screen.getByRole("button", { name: /Save format/ })); });
        for (const [, changes] of ecrireLesReglages.mock.calls as [number, { types?: Record<string, unknown>[] }][]) {
            for (const t of changes.types ?? []) expect("delai_annonce" in t).toBe(false);  // « Format et délais » n'écrit jamais le chiffre
        }
        expect(screen.getAllByText("35 min").length).toBeGreaterThan(0);
    });

    it("« Meilleure vente » hors de 1 à 4 : refus clair, rien n'est écrit, la saisie n'est pas ramenée en silence", async () => {
        await ouvrir(/^Orders$/);
        const champ = screen.getByLabelText("Best seller counted over") as HTMLInputElement;
        fireEvent.change(champ, { target: { value: "7" } });
        expect(champ.value).toBe("7");
        await act(async () => { fireEvent.click(screen.getAllByRole("button", { name: /^Save$/ }).at(-1)!); });
        expect(avertissement).toHaveBeenCalled();
        expect(ecrireLesReglages).not.toHaveBeenCalled();
    });
});
