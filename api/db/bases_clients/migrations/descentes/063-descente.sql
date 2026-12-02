-- =====================================================================
--  Descente de la 063 (chantier Partie 1, réaudit R1 et R2). Idempotente, rejouable sur une base dont les tables du module sont déjà descendues.
-- =====================================================================
SET search_path = mark;

ALTER TABLE IF EXISTS resto_ticket DROP COLUMN IF EXISTS alerte_reprise_le;
ALTER TABLE IF EXISTS resto_commande DROP COLUMN IF EXISTS alerte_reprise_le;
ALTER TABLE IF EXISTS resto_commande DROP COLUMN IF EXISTS accord_donne_le;

DELETE FROM schema_version WHERE version = 63;
