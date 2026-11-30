-- =====================================================================
--  Descente de la 060 (chantier Partie 1, tranche 10B-c, reprise 5). Idempotente, rejouable sur une base dont les tables du module sont déjà descendues.
--  La colonne ``offerte`` est retirée ; la note « offert » reste écrite sur ces lignes : rien n'est perdu.
-- =====================================================================
SET search_path = mark;

ALTER TABLE IF EXISTS resto_commande_ligne DROP COLUMN IF EXISTS offerte;

DELETE FROM schema_version WHERE version = 60;
