-- =====================================================================
--  Descente de la 063 (clôture du moteur, lot 1). Idempotente, rejouable sur une base dont les tables du module sont déjà descendues.
--  Les anciennes marques sont recréées depuis ``resto_alerte`` ; ``accord_retire_le`` reprend aussi la marque d'une annulation par le client (son sens d'avant) ;
--  ``maj_le`` reprend l'âge de l'accord des ``retenue`` (le filet d'avant le lit). La cause d'annulation, trace neuve, est perdue.
-- =====================================================================
SET search_path = mark;

DO $$
BEGIN
    IF to_regclass('mark.resto_commande') IS NULL THEN
        RETURN;
    END IF;
    ALTER TABLE resto_commande ADD COLUMN IF NOT EXISTS filet_alerte_le timestamptz;
    ALTER TABLE resto_commande ADD COLUMN IF NOT EXISTS annulation_alertee_le timestamptz;
    ALTER TABLE resto_commande ADD COLUMN IF NOT EXISTS alerte_nouvelle_le timestamptz;
    ALTER TABLE resto_commande ADD COLUMN IF NOT EXISTS allergies_alertees_par text[] NOT NULL DEFAULT '{}';
    IF to_regclass('mark.resto_alerte') IS NOT NULL THEN
        UPDATE resto_commande k SET filet_alerte_le = a.le FROM (
            SELECT numero, min(le) AS le FROM resto_alerte WHERE raison IN ('filet', 'accord_retire', 'prete_annulee', 'retirer_l_ancien_ticket') GROUP BY numero) a
            WHERE k.numero = a.numero AND k.filet_alerte_le IS NULL;
        UPDATE resto_commande k SET annulation_alertee_le = a.le FROM resto_alerte a WHERE a.numero = k.numero AND a.raison = 'annulation_perdue' AND k.annulation_alertee_le IS NULL;
        UPDATE resto_commande k SET alerte_nouvelle_le = a.le FROM resto_alerte a WHERE a.numero = k.numero AND a.raison = 'restee_nouvelle' AND k.alerte_nouvelle_le IS NULL;
        UPDATE resto_commande k SET allergies_alertees_par = a.appels FROM (
            SELECT numero, array_agg(appel_id ORDER BY le) AS appels FROM resto_alerte WHERE raison = 'allergie_non_transmise' AND appel_id IS NOT NULL GROUP BY numero) a
            WHERE k.numero = a.numero;
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'mark' AND table_name = 'resto_commande' AND column_name = 'annulee_par_le_client_le') THEN
        UPDATE resto_commande SET accord_retire_le = coalesce(accord_retire_le, annulee_par_le_client_le) WHERE annulee_par_le_client_le IS NOT NULL;
    END IF;
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'mark' AND table_name = 'resto_commande' AND column_name = 'accord_donne_le') THEN
        UPDATE resto_commande SET maj_le = accord_donne_le WHERE statut = 'retenue' AND accord_donne_le IS NOT NULL;
    END IF;

    DROP INDEX IF EXISTS resto_commande_retenue_idx;
    CREATE INDEX IF NOT EXISTS resto_commande_retenue_idx ON resto_commande (site_id, maj_le, numero)
        WHERE statut = 'retenue' AND appel_id IS NOT NULL AND filet_alerte_le IS NULL;
    DROP INDEX IF EXISTS resto_commande_envoyee_idx;
    CREATE INDEX IF NOT EXISTS resto_commande_envoyee_idx ON resto_commande (site_id, envoyee_le) WHERE statut = 'envoyee' AND alerte_nouvelle_le IS NULL;
    DROP INDEX IF EXISTS resto_commande_annulation_idx;
    CREATE INDEX IF NOT EXISTS resto_commande_annulation_idx ON resto_commande (site_id, annulation_a_dire_le)
        WHERE annulation_a_dire_le IS NOT NULL AND annulation_alertee_le IS NULL;

    ALTER TABLE resto_commande DROP CONSTRAINT IF EXISTS resto_commande_cause_annulation_check;
    ALTER TABLE resto_commande DROP CONSTRAINT IF EXISTS resto_commande_accord_donne_check;
    ALTER TABLE resto_commande DROP CONSTRAINT IF EXISTS resto_commande_dernier_essai_check;
    ALTER TABLE resto_commande DROP CONSTRAINT IF EXISTS resto_commande_annulation_demandee_check;
    ALTER TABLE resto_commande DROP COLUMN IF EXISTS cause_annulation;
    ALTER TABLE resto_commande DROP COLUMN IF EXISTS annulee_par_le_client_le;
    ALTER TABLE resto_commande DROP COLUMN IF EXISTS annulation_demandee_le;
    ALTER TABLE resto_commande DROP COLUMN IF EXISTS dernier_essai_le;
    ALTER TABLE resto_commande DROP COLUMN IF EXISTS accord_donne_le;
END $$;

ALTER TABLE IF EXISTS resto_ticket DROP COLUMN IF EXISTS alerte_reprendre_le;
ALTER TABLE IF EXISTS resto_reglage DROP COLUMN IF EXISTS reprise_de_l_alerte_min;

DROP TABLE IF EXISTS resto_alerte;

DELETE FROM schema_version WHERE version = 63;
