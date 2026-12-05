-- =====================================================================
--  Descente de la 076 (lot 4 du moteur, L4-6 : la vente additionnelle tracée). À jouer EN PREMIER (avant 075…). Idempotente.
--  ⛔ SUPPRIME la trace des propositions de vente et le seuil réglé de la livraison offerte (les commandes ne sont pas touchées) : sauvegarder la base avant.
-- =====================================================================
SET search_path = mark;

DROP TABLE IF EXISTS resto_vente_proposee;

ALTER TABLE IF EXISTS resto_reglage DROP COLUMN IF EXISTS vente_seuil_gratuite_centimes;

DELETE FROM schema_version WHERE version = 76;
