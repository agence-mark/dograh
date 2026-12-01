-- =====================================================================
--  Descente de la 061 (chantier Partie 1, correctifs C2, point 29). Idempotente, rejouable sur une base dont les tables du module sont déjà descendues.
--  La base d'avant ne connaît pas NULL : les délais inconnus redeviennent 0, qui y voulait déjà dire « non saisi ».
-- =====================================================================
SET search_path = mark;

ALTER TABLE IF EXISTS resto_zone DROP CONSTRAINT IF EXISTS resto_zone_delai_connu;
DO $$ BEGIN IF to_regclass('mark.resto_zone') IS NOT NULL THEN UPDATE mark.resto_zone SET delai = 0 WHERE delai IS NULL; END IF; END $$;
ALTER TABLE IF EXISTS resto_zone ALTER COLUMN delai SET DEFAULT 0;
ALTER TABLE IF EXISTS resto_zone ALTER COLUMN delai SET NOT NULL;
ALTER TABLE IF EXISTS resto_zone DROP CONSTRAINT IF EXISTS resto_zone_delai_check;
ALTER TABLE IF EXISTS resto_zone ADD CONSTRAINT resto_zone_delai_check CHECK (delai >= 0);

DELETE FROM schema_version WHERE version = 61;
