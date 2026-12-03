-- =====================================================================
--  Descente de la 064 (clôture du moteur, lot 3, DC-1). Idempotente, rejouable sur une base dont les tables du module sont déjà descendues.
--  La base d'avant ne connaît pas NULL : les frais et minimums inconnus redeviennent 0 (leur défaut d'avant), puis NOT NULL DEFAULT 0 est remis.
-- =====================================================================
SET search_path = mark;

DO $$
BEGIN
    IF to_regclass('mark.resto_zone') IS NOT NULL THEN
        UPDATE mark.resto_zone SET frais = 0 WHERE frais IS NULL;
        UPDATE mark.resto_zone SET minimum = 0 WHERE minimum IS NULL;
    END IF;
END $$;
ALTER TABLE IF EXISTS resto_zone ALTER COLUMN frais SET DEFAULT 0;
ALTER TABLE IF EXISTS resto_zone ALTER COLUMN frais SET NOT NULL;
ALTER TABLE IF EXISTS resto_zone ALTER COLUMN minimum SET DEFAULT 0;
ALTER TABLE IF EXISTS resto_zone ALTER COLUMN minimum SET NOT NULL;

ALTER TABLE IF EXISTS resto_commande DROP COLUMN IF EXISTS frais_inconnus;

DELETE FROM schema_version WHERE version = 64;
