-- =====================================================================
--  Descente de la 069 (clôture du moteur, lot 3, DS-2). Idempotente, rejouable sur une base dont les tables du module sont déjà descendues.
--  L'allergie écrite sur une alerte d'une autre raison qu'``allergie_non_transmise`` est EFFACÉE (le code d'avant ne l'écrit pas : la clé de la 068 la compterait) ; leur nombre
--  est dit (``RAISE NOTICE``). L'empreinte redevient celle de la 067 (toute allergie) et la clé « une par cause » celle de la 068. Aucune LIGNE n'est supprimée (une seule ligne
--  par cause existait) ; seule l'allergie de ces alertes est perdue (faible F42 du lot 3).
-- =====================================================================
SET search_path = mark;

DO $$
DECLARE
    effacees integer;
BEGIN
    IF to_regclass('mark.resto_alerte') IS NULL THEN
        RETURN;
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'mark' AND table_name = 'resto_alerte' AND column_name = 'allergie_empreinte'
               AND generation_expression ILIKE '%allergie_non_transmise%') THEN
        UPDATE mark.resto_alerte SET allergie = NULL WHERE raison <> 'allergie_non_transmise' AND allergie IS NOT NULL;
        GET DIAGNOSTICS effacees = ROW_COUNT;
        RAISE NOTICE 'descente 069 : % alerte(s) d''une autre raison qu''allergie_non_transmise perdent leur allergie (aucune ligne supprimée)', effacees;
        ALTER TABLE mark.resto_alerte DROP CONSTRAINT IF EXISTS resto_alerte_une_par_cause;
        ALTER TABLE mark.resto_alerte DROP COLUMN allergie_empreinte;
        ALTER TABLE mark.resto_alerte ADD COLUMN allergie_empreinte text GENERATED ALWAYS AS (md5(lower(btrim(allergie)))) STORED;
        ALTER TABLE mark.resto_alerte ADD CONSTRAINT resto_alerte_une_par_cause UNIQUE NULLS NOT DISTINCT (numero, raison, appel_id, allergie_empreinte, telephone, accord);
    END IF;
END $$;

DELETE FROM schema_version WHERE version = 69;
