-- =====================================================================
--  Descente de la 071 (clôture du moteur, lot 3, A-2). Idempotente, rejouable sur une base dont les tables du module sont déjà descendues.
--  Le journal des tickets d'alerte part (un ticket d'alerte pas encore imprimé est perdu : l'alerte reste au portail et par ses autres canaux).
-- =====================================================================
SET search_path = mark;

DROP TABLE IF EXISTS resto_ticket_alerte;

DELETE FROM schema_version WHERE version = 71;
