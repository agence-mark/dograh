/**
 * [.mark] Lot propreté : les champs posés par le gabarit d'agent (`cible`, `description_demande`, `pose_par`) ne sont jamais
 * saisis à l'écran ; l'enregistrement d'un outil de passage ou de transfert doit pourtant les renvoyer tels quels
 * (`definitionAvec` garde la config d'origine). Sans ce test, une définition qui les efface restait verte.
 */
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { FournisseurLangue } from "../langue/langue";
import { FenetreOutil } from "./FenetreOutil";

const base = { description: "x", icon: null, icon_color: null, status: "active", created_at: "2026-11-01T10:00:00Z", updated_at: null };
const PASSAGE = {
    ...base, id: 8, tool_uuid: "u-passage", name: "passer_a", category: "transfer_agent",
    definition: { schema_version: 1, type: "transfer_agent", config: { workflow_id: 12, cible: "reservation", description_demande: "Passer à la réservation" } },
};
const TRANSFERT = {
    ...base, id: 9, tool_uuid: "u-transfert", name: "Passer_a_l_accueil", category: "transfer_call",
    definition: { schema_version: 1, type: "transfer_call", config: { destination: "+33100000000", timeout: 30, pose_par: "gabarit:restauration" } },
};

const m = vi.hoisted(() => ({ maj: vi.fn() }));
vi.mock("@/client/sdk.gen", async (importOriginal) =>
    (await import("../sdk-factice")).sdkFactice(await importOriginal(), {
        updateToolApiV1ToolsToolUuidPut: m.maj,
        statistiquesDUnOutilApiV1ToolsToolUuidStatistiquesGet: () =>
            Promise.resolve({ data: { executions: 0, reussies: 0, echecs: 0, reussite: null, duree_mediane_ms: null, jours: 30, page: 0, par_page: 25, total_executions: 0, dernieres_executions: [], agents: [] } }),
        getCatalogueApiV1ConnecteursCatalogueGet: () => Promise.resolve({ data: [] }),
        getConnexionsApiV1ConnecteursConnexionsGet: () => Promise.resolve({ data: { nango_configure: false, connexions: [] } }),
        listCredentialsApiV1CredentialsGet: () => Promise.resolve({ data: [] }),
    }),
);
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/lib/auth", () => ({ useAuth: () => ({ user: { id: 1 }, loading: false }) }));
vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }), useSearchParams: () => new URLSearchParams() }));
Element.prototype.scrollIntoView = vi.fn();
Element.prototype.hasPointerCapture = vi.fn(() => false);

afterEach(() => {
    cleanup();
    vi.clearAllMocks();
});

async function renommerEtEnregistrer(outil: typeof PASSAGE | typeof TRANSFERT) {
    m.maj.mockResolvedValue({ data: outil });
    render(
        <FournisseurLangue>
            <FenetreOutil outil={outil as never} fermer={vi.fn()} apresEcriture={vi.fn()} />
        </FournisseurLangue>,
    );
    fireEvent.change(screen.getByRole("textbox", { name: "Nom" }), { target: { value: "nouveau_nom" } });
    fireEvent.click(screen.getByRole("button", { name: "Enregistrer" }));
    await waitFor(() => expect(m.maj).toHaveBeenCalledTimes(1));
    return m.maj.mock.calls[0][0].body;
}

describe("[.mark] les champs du gabarit survivent à l'enregistrement", () => {
    it("un outil de passage garde `cible` et `description_demande`", async () => {
        const corps = await renommerEtEnregistrer(PASSAGE);
        expect(corps.name).toBe("nouveau_nom");
        expect(corps.definition.config).toMatchObject({ workflow_id: 12, cible: "reservation", description_demande: "Passer à la réservation" });
    });

    it("un outil de transfert d'appel garde `pose_par`", async () => {
        const corps = await renommerEtEnregistrer(TRANSFERT);
        expect(corps.name).toBe("nouveau_nom");
        expect(corps.definition.config).toMatchObject({ destination: "+33100000000", pose_par: "gabarit:restauration" });
    });
});
