-- =====================================================================
--  Descente de la 068 (clôture du moteur, lot 3, A-1). Idempotente, rejouable sur une base dont les tables du module sont déjà descendues.
--  Le portail perd la lecture (droits « aucun » de la 063, son droit sur « vu » et sa politique retirés) ; les alertes sans commande (que la 063 ne sait pas tenir) partent ;
--  ``vu_le``, ``telephone``, ``detail``, ``courriel``, ``accord`` (la plus récente alerte de chaque clé d'avant reste), l'index par appel et la marque ``derniere_alerte_avant_le_oui`` partent ; la clé redevient celle de la 067. Les appels recopiés sur les marques d'avant restent (une marque de la
--  063 sait porter un appel) : une marque d'une raison sans appel dans le code d'avant que celui-ci ne retrouve plus est, au pire, redite une fois.
-- =====================================================================
SET search_path = mark;

DO $$
DECLARE
    portail text;
BEGIN
    IF to_regclass('mark.resto_alerte') IS NULL THEN
        RETURN;
    END IF;
    DROP POLICY IF EXISTS resto_alerte_portail_vu ON mark.resto_alerte;
    -- le rôle du portail qui a reçu les droits (une base copiée d'un modèle garde le nom de rôle du modèle : on lit les droits posés, pas le nom de la base)
    FOR portail IN SELECT DISTINCT pg_get_userbyid(a.grantee) FROM pg_class k CROSS JOIN LATERAL aclexplode(k.relacl) a
                   WHERE k.oid = 'mark.resto_alerte'::regclass AND pg_get_userbyid(a.grantee) LIKE '%\_portail' LOOP
        EXECUTE format('REVOKE ALL ON mark.resto_alerte FROM %I', portail);
    END LOOP;
    PERFORM mark.resto_droits('resto_alerte', 'aucun');
    DROP INDEX IF EXISTS mark.resto_alerte_appel_idx;
    -- le nouveau « oui » d'avant la 068 effaçait les alertes filet et accord_retire de la ligne : celles que la 068 a gardées (au plus la marque notée sur la commande)
    -- sont effacées comme le code d'avant l'aurait fait, sinon il ne relirait plus la commande réaccordée ; puis la marque part
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'mark' AND table_name = 'resto_commande' AND column_name = 'derniere_alerte_avant_le_oui') THEN
        DELETE FROM mark.resto_alerte a USING mark.resto_commande k
            WHERE k.numero = a.numero AND a.raison IN ('filet', 'accord_retire') AND a.id <= k.derniere_alerte_avant_le_oui;
        ALTER TABLE mark.resto_commande DROP COLUMN derniere_alerte_avant_le_oui;
    END IF;
    DELETE FROM mark.resto_alerte WHERE numero IS NULL;
    ALTER TABLE mark.resto_alerte DROP CONSTRAINT IF EXISTS resto_alerte_rattachee_check;
    ALTER TABLE mark.resto_alerte ALTER COLUMN numero SET NOT NULL;
    ALTER TABLE mark.resto_alerte DROP CONSTRAINT IF EXISTS resto_alerte_une_par_cause;
    -- l'accord (03/12 23 h 05) part : de deux alertes de la même cause d'accords différents, la clé d'avant n'en tient qu'une : la plus récente reste
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'mark' AND table_name = 'resto_alerte' AND column_name = 'accord') THEN
        DELETE FROM mark.resto_alerte a USING mark.resto_alerte b
            WHERE b.numero = a.numero AND b.raison = a.raison AND b.appel_id IS NOT DISTINCT FROM a.appel_id
              AND b.allergie_empreinte IS NOT DISTINCT FROM a.allergie_empreinte AND b.id > a.id;
        ALTER TABLE mark.resto_alerte DROP COLUMN accord;
    END IF;
    ALTER TABLE mark.resto_alerte DROP CONSTRAINT IF EXISTS resto_alerte_telephone_check;
    ALTER TABLE mark.resto_alerte DROP CONSTRAINT IF EXISTS resto_alerte_courriel_check;
    ALTER TABLE mark.resto_alerte DROP COLUMN IF EXISTS telephone;
    ALTER TABLE mark.resto_alerte DROP CONSTRAINT IF EXISTS resto_alerte_detail_check;
    ALTER TABLE mark.resto_alerte DROP COLUMN IF EXISTS detail;
    ALTER TABLE mark.resto_alerte DROP COLUMN IF EXISTS courriel;
    ALTER TABLE mark.resto_alerte DROP COLUMN IF EXISTS vu_le;
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'mark' AND table_name = 'resto_alerte' AND column_name = 'allergie_empreinte') THEN
        ALTER TABLE mark.resto_alerte ADD CONSTRAINT resto_alerte_une_par_cause UNIQUE NULLS NOT DISTINCT (numero, raison, appel_id, allergie_empreinte);
    ELSE
        ALTER TABLE mark.resto_alerte ADD CONSTRAINT resto_alerte_une_par_cause UNIQUE NULLS NOT DISTINCT (numero, raison, appel_id);
    END IF;
END $$;

DELETE FROM schema_version WHERE version = 68;
