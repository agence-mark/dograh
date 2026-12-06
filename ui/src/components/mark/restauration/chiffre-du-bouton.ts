// [.mark] Lot 4, L4-3 (TA-13, D2 d'Evan) : le chiffre du bouton du temps d'attente. Les bornes sont celles du serveur
// (``restauration_temps.CHIFFRE_MIN_MINUTES``, ``CHIFFRE_MAX_MINUTES``, ``PAS_DU_BOUTON``) : un clic = 5 minutes.

export const CHIFFRE_MIN = 5;
export const CHIFFRE_MAX = 240;
export const PAS = 5;

/** Le chiffre après un clic (``sens`` : +1 ou -1). Un chiffre ancien hors du pas (33) va au multiple de 5 suivant dans le sens du clic (35 ou 30),
 *  jamais un refus ; borné de 5 à 240. Sans chiffre : le clic + donne le minimum, le clic - ne fait rien (``null``). */
export function chiffreApresUnClic(courant: number | null, sens: 1 | -1): number | null {
    if (courant === null) return sens > 0 ? CHIFFRE_MIN : null;
    const suivant = sens > 0 ? Math.floor(courant / PAS) * PAS + PAS : Math.ceil(courant / PAS) * PAS - PAS;
    return Math.min(CHIFFRE_MAX, Math.max(CHIFFRE_MIN, suivant));
}

/** Lot 4, L4-5 (plan du lot 4, § 2 bis ; coordinateur 04/12 14 h 30, P10, piège 38) : le délai d'une zone saisi à l'écran Livraison suit la règle du bouton
 *  (``restauration_temps.chiffre_saisi``) : vide ou 0 = non renseigné (``null``, jamais 0) ; sinon un entier de 5 à 240, multiple de 5 ; tout autre est refusé. */
export function delaiDeZoneSaisi(texte: string): { valide: boolean; delai: number | null } {
    const net = texte.trim();
    if (net === "") return { valide: true, delai: null };
    if (!/^\d+$/.test(net)) return { valide: false, delai: null };
    const n = Number(net);
    if (n === 0) return { valide: true, delai: null };
    const valide = n >= CHIFFRE_MIN && n <= CHIFFRE_MAX && n % PAS === 0;
    return { valide, delai: valide ? n : null };
}
