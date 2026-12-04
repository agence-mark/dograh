-- =====================================================================
--  Descente de la 075 (lot 4 du moteur, L4-5, Q-N10 (c)). À jouer EN PREMIER (avant 074…). Idempotente, rejouable sur une base dont les tables du module
--  sont déjà descendues.
--  La 075 ne change que des valeurs : les délais d'avant (33, 600…) ne reviennent pas (la montée ne les garde pas ; le journal ``resto_journal`` les
--  montre). Le code d'avant lit sans peine un délai dans la règle : seule la version part.
-- =====================================================================
SET search_path = mark;

DELETE FROM schema_version WHERE version = 75;
