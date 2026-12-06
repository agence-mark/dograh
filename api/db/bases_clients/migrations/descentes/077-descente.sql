-- =====================================================================
--  Descente de la 077 (lot 4 du moteur, R-EV7). À jouer EN PREMIER (avant 076…). Idempotente. Retire les deux contraintes de la règle des délais ; les valeurs
--  ne changent pas. Les contraintes plus anciennes (061, 074 : délai > 0) restent.
-- =====================================================================
SET search_path = mark;

ALTER TABLE IF EXISTS resto_zone DROP CONSTRAINT IF EXISTS resto_zone_delai_regle;
ALTER TABLE IF EXISTS resto_reglage_type DROP CONSTRAINT IF EXISTS resto_reglage_type_delai_annonce_regle;

DELETE FROM schema_version WHERE version = 77;
