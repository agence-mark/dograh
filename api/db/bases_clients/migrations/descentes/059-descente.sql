-- =====================================================================
--  Descente de la 059 (chantier Partie 1, tranche 10B-c, reprise 5). Idempotente, et rejouable sur une base dont les tables du module sont déjà descendues.
--  La colonne des appels déjà alertés est retirée ; aucune commande supprimée.
-- =====================================================================
SET search_path = mark;

ALTER TABLE IF EXISTS resto_commande DROP COLUMN IF EXISTS allergies_alertees_par;

DELETE FROM schema_version WHERE version = 59;
