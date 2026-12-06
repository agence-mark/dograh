-- =====================================================================
--  061 (chantier Partie 1, correctifs C2, point 29 de l'audit complet de Pierre) : le délai d'une zone de livraison peut être INCONNU. Inconnu = NULL, jamais 0 :
--  la colonne était NOT NULL DEFAULT 0, l'écran et l'installation écrivaient 0 pour « non saisi », et 0 se lisait « zéro minute » (ou plantait quand l'écriture envoyait NULL).
--  Le zéro n'a pas de sens pour un délai de zone : les 0 d'avant (« non saisi », seul sens qu'ils avaient) deviennent NULL, et la règle est ``delai IS NULL OR delai > 0``.
--  Idempotente (la contrainte est retirée avant d'être reposée).
-- =====================================================================
SET search_path = mark;

ALTER TABLE resto_zone ALTER COLUMN delai DROP NOT NULL;
ALTER TABLE resto_zone ALTER COLUMN delai DROP DEFAULT;
ALTER TABLE resto_zone DROP CONSTRAINT IF EXISTS resto_zone_delai_check;
UPDATE resto_zone SET delai = NULL WHERE delai = 0;
ALTER TABLE resto_zone DROP CONSTRAINT IF EXISTS resto_zone_delai_connu;
ALTER TABLE resto_zone ADD CONSTRAINT resto_zone_delai_connu CHECK (delai IS NULL OR delai > 0);

INSERT INTO schema_version (version, description) VALUES
    (61, 'Module Restauration : le délai d''une zone de livraison peut être inconnu (NULL), jamais 0')
ON CONFLICT (version) DO NOTHING;
