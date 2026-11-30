-- =====================================================================
--  Descente de la 058 (chantier Partie 1, tranche 10B-c). Idempotente, et rejouable sur une base dont les tables du module sont déjà descendues.
--  Les deux index, les deux colonnes de la commande et les cinq réglages retirés ; aucune commande supprimée.
-- =====================================================================
SET search_path = mark;

DROP INDEX IF EXISTS resto_commande_remplace_idx;
DROP INDEX IF EXISTS resto_commande_annulation_demandee_idx;
ALTER TABLE IF EXISTS resto_commande DROP COLUMN IF EXISTS remplace;
ALTER TABLE IF EXISTS resto_commande DROP COLUMN IF EXISTS annulation_demandee_par;
ALTER TABLE IF EXISTS resto_reglage DROP COLUMN IF EXISTS marque_modification;
ALTER TABLE IF EXISTS resto_reglage DROP COLUMN IF EXISTS changer_d_un_appel_a_l_autre;
ALTER TABLE IF EXISTS resto_reglage DROP COLUMN IF EXISTS aucun_article_change;
ALTER TABLE IF EXISTS resto_reglage DROP COLUMN IF EXISTS mot_du_retrait;
ALTER TABLE IF EXISTS resto_reglage DROP COLUMN IF EXISTS mot_du_remplacement;

DELETE FROM schema_version WHERE version = 58;
