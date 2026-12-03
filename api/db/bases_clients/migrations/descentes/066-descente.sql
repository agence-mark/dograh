-- =====================================================================
--  Descente de la 066 (clôture du moteur, lot 3, écart 9). Idempotente, rejouable sur une base dont les tables du module sont déjà descendues.
-- =====================================================================
SET search_path = mark;

ALTER TABLE IF EXISTS resto_reglage DROP COLUMN IF EXISTS quantite_max;
ALTER TABLE IF EXISTS resto_reglage DROP COLUMN IF EXISTS nombre_de_propositions;

DELETE FROM schema_version WHERE version = 66;
