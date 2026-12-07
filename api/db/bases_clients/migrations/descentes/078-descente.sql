-- =====================================================================
--  Descente de la 078 (lot propreté P1). À jouer EN PREMIER (avant 077…). Idempotente. Retire l'index de la purge ; aucune donnée touchée.
-- =====================================================================
SET search_path = mark;

DROP INDEX IF EXISTS resto_vente_proposee_date_idx;

DELETE FROM schema_version WHERE version = 78;
