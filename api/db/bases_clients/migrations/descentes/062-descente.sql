-- =====================================================================
--  Descente de la 062 (chantier Partie 1, correctifs D2, I5). Idempotente, rejouable sur une base dont les tables du module sont déjà descendues.
--  Le journal des envois non partis est une trace : il est retiré avec sa table.
-- =====================================================================
SET search_path = mark;

DROP TABLE IF EXISTS resto_envoi_echec;

DELETE FROM schema_version WHERE version = 62;
