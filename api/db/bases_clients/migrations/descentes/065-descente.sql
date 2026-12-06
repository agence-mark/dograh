-- =====================================================================
--  Descente de la 065 (clôture du moteur, lot 3, V-7). Idempotente, rejouable sur une base dont les tables du module sont déjà descendues.
-- =====================================================================
SET search_path = mark;

ALTER TABLE IF EXISTS resto_regle_reservation DROP COLUMN IF EXISTS passer_d_abord_par_une_personne;

DELETE FROM schema_version WHERE version = 65;
