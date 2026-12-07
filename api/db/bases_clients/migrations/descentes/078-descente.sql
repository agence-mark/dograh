-- =====================================================================
--  Descente de la 078. À jouer EN PREMIER (avant 077…). Idempotente. Retire les deux colonnes de la surcouche ; les catégories gardent leurs propres colonnes.
-- =====================================================================
SET search_path = mark;

ALTER TABLE IF EXISTS resto_surcouche DROP COLUMN IF EXISTS role;
ALTER TABLE IF EXISTS resto_surcouche DROP COLUMN IF EXISTS inclus;

DELETE FROM schema_version WHERE version = 78;
