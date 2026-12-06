-- =====================================================================
--  Descente de la 073 (lot 4 du moteur, L4-2, D3 du conseil). Idempotente, rejouable sur une base dont les tables du module sont déjà descendues.
--  Le réglage part : le code d'avant ne calcule aucune meilleure vente.
-- =====================================================================
SET search_path = mark;

ALTER TABLE IF EXISTS resto_reglage DROP COLUMN IF EXISTS meilleure_vente_semaines;

DELETE FROM schema_version WHERE version = 73;
