// [.mark] Lot 4, L4-3, reprise 2 (coordinateur, 04/12 14 h 5x) : le bouton du chiffre (TA-13) et la section « Format et délais ».
import { describe, expect, it } from "vitest";

import { chiffreApresUnClic, chiffreValide } from "./chiffre-du-bouton";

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

describe("la section « Format et délais » : les bornes du bouton, sans arrondi silencieux", () => {
    it("accepte 5 à 240 par pas de 5, refuse le reste", () => {
        for (const v of [5, 25, 240]) expect(chiffreValide(v)).toBe(true);
        for (const v of [0, 3, 22, 245, 600, Number.NaN]) expect(chiffreValide(v)).toBe(false);
    });
});
