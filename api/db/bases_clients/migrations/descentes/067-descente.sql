-- =====================================================================
--  Descente de la 067 (clôture du moteur, lot 3, DS-3). Idempotente, rejouable sur une base dont les tables du module sont déjà descendues.
--  La clé d'avant est unique par (commande, raison, appel) : les marques d'allergie en plus d'une même cause sont réduites à la plus ancienne (les autres allergies de l'appel
--  ne seront plus tenues pour « déjà signalées »), puis les colonnes ``allergie`` et ``allergie_empreinte`` partent.
-- =====================================================================
SET search_path = mark;

DO $$
BEGIN
    IF to_regclass('mark.resto_alerte') IS NULL THEN
        RETURN;
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'mark' AND table_name = 'resto_alerte' AND column_name = 'allergie') THEN
        DELETE FROM mark.resto_alerte a USING mark.resto_alerte b
            WHERE a.numero = b.numero AND a.raison = b.raison AND a.appel_id IS NOT DISTINCT FROM b.appel_id AND a.id <> b.id AND (a.le, a.id) > (b.le, b.id);
        ALTER TABLE mark.resto_alerte DROP CONSTRAINT IF EXISTS resto_alerte_une_par_cause;
        ALTER TABLE mark.resto_alerte DROP COLUMN IF EXISTS allergie_empreinte;
        ALTER TABLE mark.resto_alerte DROP CONSTRAINT IF EXISTS resto_alerte_allergie_check;
        ALTER TABLE mark.resto_alerte DROP COLUMN allergie;
    END IF;
    ALTER TABLE mark.resto_alerte DROP CONSTRAINT IF EXISTS resto_alerte_une_par_cause;
    ALTER TABLE mark.resto_alerte ADD CONSTRAINT resto_alerte_une_par_cause UNIQUE NULLS NOT DISTINCT (numero, raison, appel_id);
END $$;

DELETE FROM schema_version WHERE version = 67;
