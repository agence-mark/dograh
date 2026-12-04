-- =====================================================================
--  Descente de la 072 (clôture du moteur, lot 3, P14). Idempotente, rejouable sur une base dont les tables du module sont déjà descendues.
--  Les deux réglages partent : le code d'avant envoie SMS et courriel dès qu'un destinataire existe.
-- =====================================================================
SET search_path = mark;

ALTER TABLE IF EXISTS resto_reglage DROP COLUMN IF EXISTS sms_au_restaurant;
ALTER TABLE IF EXISTS resto_reglage DROP COLUMN IF EXISTS courriel_au_restaurant;

DELETE FROM schema_version WHERE version = 72;
