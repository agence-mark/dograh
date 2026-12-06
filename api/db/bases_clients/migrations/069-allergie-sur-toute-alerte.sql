-- =====================================================================
--  069 (clôture du moteur, lot 3, DS-2 / INV-12, P6) : « toute alerte d'une commande qui porte une allergie porte cette allergie », au portail aussi.
--  ``resto_alerte.allergie`` (067) ne servait qu'à la marque d'une allergie dite au rappel (``allergie_non_transmise``) et son empreinte comptait dans la clé « une par cause ».
--  Toute alerte d'une commande à allergie l'écrit désormais (``restauration_liaison.ecrire_l_alerte_au_portail``) : l'empreinte ne compte plus que pour
--  ``allergie_non_transmise`` (une marque par allergie, DS-3, inchangé) ; pour les autres raisons elle est vide, la clé reste une par cause (la marque posée sans allergie
--  par ``marquer_puis_alerter`` est reprise par l'alerte qui y écrit l'allergie, jamais une seconde ligne). Aucune donnée réécrite (les autres raisons n'avaient pas d'allergie).
--  Idempotente, descente ``descentes/069-descente.sql``.
-- =====================================================================
SET search_path = mark;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'mark' AND table_name = 'resto_alerte' AND column_name = 'allergie_empreinte'
                   AND generation_expression ILIKE '%allergie_non_transmise%') THEN
        ALTER TABLE mark.resto_alerte DROP CONSTRAINT IF EXISTS resto_alerte_une_par_cause;
        ALTER TABLE mark.resto_alerte DROP COLUMN IF EXISTS allergie_empreinte;
        ALTER TABLE mark.resto_alerte ADD COLUMN allergie_empreinte text
            GENERATED ALWAYS AS (CASE WHEN raison = 'allergie_non_transmise' THEN md5(lower(btrim(allergie))) END) STORED;
        ALTER TABLE mark.resto_alerte ADD CONSTRAINT resto_alerte_une_par_cause UNIQUE NULLS NOT DISTINCT (numero, raison, appel_id, allergie_empreinte, telephone, accord);
    END IF;
END $$;

INSERT INTO schema_version (version, description) VALUES
    (69, 'Module Restauration : toute alerte d''une commande à allergie porte l''allergie au portail (resto_alerte.allergie), l''empreinte ne compte que pour allergie_non_transmise')
ON CONFLICT (version) DO NOTHING;
