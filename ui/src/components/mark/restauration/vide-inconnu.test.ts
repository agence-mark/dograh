// DC-1 (P8, « vide = inconnu, jamais 0 ») : l'écran Livraison garde un champ vide vide ; un 0 tapé reste un vrai 0.
import { describe, expect, it } from "vitest";

import { centimes, centimesOuVide, saisieDeCentimes } from "./commun";

describe("un champ vide reste vide", () => {
    it("un champ laissé vide ou blanc s'enregistre null, jamais 0", () => {
        expect(centimesOuVide("")).toBeNull();
        expect(centimesOuVide("   ")).toBeNull();
    });
    it("un 0 tapé reste un vrai 0 (gratuit), des frais saisis restent saisis", () => {
        expect(centimesOuVide("0")).toBe(0);
        expect(centimesOuVide("3")).toBe(300);
        expect(centimesOuVide("2,5")).toBe(250);
    });
    it("rouvrir une valeur non saisie ne la change pas en 0", () => {
        expect(saisieDeCentimes(null)).toBe("");
        expect(saisieDeCentimes(0)).toBe("0");
        expect(saisieDeCentimes(300)).toBe("3");
        expect(centimes("")).toBe(0); // l'ancienne fonction rend 0 pour un vide : l'écran ne s'en sert plus pour frais et minimum
    });
});
