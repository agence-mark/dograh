// [.mark] Lot 4, L4-3, reprise 2 (coordinateur, 04/12 14 h 5x) : le bouton du chiffre (TA-13) et la section « Format et délais ».
import { describe, expect, it } from "vitest";

import { chiffreApresUnClic, delaiDeZoneSaisi } from "./chiffre-du-bouton";

describe("le bouton du chiffre", () => {
    it("un clic ajoute ou retire 5 minutes", () => {
        expect(chiffreApresUnClic(30, 1)).toBe(35);
        expect(chiffreApresUnClic(30, -1)).toBe(25);
    });
    it("un chiffre ancien hors du pas va au multiple de 5 suivant dans le sens du clic, jamais un refus", () => {
        expect(chiffreApresUnClic(33, 1)).toBe(35);
        expect(chiffreApresUnClic(33, -1)).toBe(30);
        expect(chiffreApresUnClic(55, 1)).toBe(60);
    });
    it("reste dans les bornes ; sans chiffre, le premier clic + donne le minimum, le clic - ne fait rien", () => {
        expect(chiffreApresUnClic(240, 1)).toBe(240);
        expect(chiffreApresUnClic(5, -1)).toBe(5);
        expect(chiffreApresUnClic(3, -1)).toBe(5);
        expect(chiffreApresUnClic(null, 1)).toBe(5);
        expect(chiffreApresUnClic(null, -1)).toBeNull();
    });
});
// Décision du coordinateur (04/12 16 h 4x, V-5, P10) : « Format et délais » n'écrit plus le chiffre ; ses bornes (chiffreValide) sont retirées avec lui.

// Lot 4, L4-5 (plan du lot 4, § 2 bis ; coordinateur 04/12 14 h 30, P10, piège 38) : le délai d'une zone saisi à l'écran Livraison suit la règle du bouton.

describe("le délai d'une zone à l'écran Livraison", () => {
    it("vide ou 0 : non renseigné (null), jamais 0", () => {
        expect(delaiDeZoneSaisi("")).toEqual({ valide: true, delai: null });
        expect(delaiDeZoneSaisi("  ")).toEqual({ valide: true, delai: null });
        expect(delaiDeZoneSaisi("0")).toEqual({ valide: true, delai: null });
    });
    it("de 5 à 240 par pas de 5 : accepté", () => {
        expect(delaiDeZoneSaisi("5")).toEqual({ valide: true, delai: 5 });
        expect(delaiDeZoneSaisi("35")).toEqual({ valide: true, delai: 35 });
        expect(delaiDeZoneSaisi("240")).toEqual({ valide: true, delai: 240 });
    });
    it("hors bornes ou hors du pas : refusé, rien n'est envoyé", () => {
        for (const mauvais of ["600", "245", "3", "33", "-5", "abc", "12.5"]) {
            expect(delaiDeZoneSaisi(mauvais).valide).toBe(false);
        }
    });
});
