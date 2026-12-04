// [.mark] Lot 4, L4-3 (TA-13, D2 d'Evan) : le chiffre du bouton du temps d'attente. Les bornes sont celles du serveur
// (``restauration_temps.CHIFFRE_MIN_MINUTES``, ``CHIFFRE_MAX_MINUTES``, ``PAS_DU_BOUTON``) : un clic = 5 minutes.

export const CHIFFRE_MIN = 5;
export const CHIFFRE_MAX = 240;
export const PAS = 5;

/** Un chiffre que le serveur accepte : un entier de 5 à 240, multiple de 5 (la section « Format et délais » refuse le reste, sans arrondir). */
export const chiffreValide = (v: number) => Number.isInteger(v) && v >= CHIFFRE_MIN && v <= CHIFFRE_MAX && v % PAS === 0;

/** Le chiffre après un clic (``sens`` : +1 ou -1). Un chiffre ancien hors du pas (33) va au multiple de 5 suivant dans le sens du clic (35 ou 30),
 *  jamais un refus ; borné de 5 à 240. Sans chiffre : le clic + donne le minimum, le clic - ne fait rien (``null``). */
export function chiffreApresUnClic(courant: number | null, sens: 1 | -1): number | null {
    if (courant === null) return sens > 0 ? CHIFFRE_MIN : null;
    const suivant = sens > 0 ? Math.floor(courant / PAS) * PAS + PAS : Math.ceil(courant / PAS) * PAS - PAS;
    return Math.min(CHIFFRE_MAX, Math.max(CHIFFRE_MIN, suivant));
}
