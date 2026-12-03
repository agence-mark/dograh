-- =====================================================================
--  Descente de la 070 (clôture du moteur, lot 3, écart 9, deuxième tranche). Idempotente, rejouable sur une base dont les tables du module sont déjà descendues.
-- =====================================================================
SET search_path = mark;

ALTER TABLE IF EXISTS resto_reglage DROP COLUMN IF EXISTS tolerance_heure_voulue_min;
ALTER TABLE IF EXISTS resto_reglage DROP COLUMN IF EXISTS communes_livrees_max;

DELETE FROM schema_version WHERE version = 70;
