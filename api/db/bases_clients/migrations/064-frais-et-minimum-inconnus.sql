-- =====================================================================
--  064 (clôture du moteur, lot 3, DC-1 / RE-1, INV-6 ; principe P8 « vide = inconnu, jamais 0 ») : les frais de livraison et le minimum de commande d'une zone peuvent être
--  INCONNUS. Inconnu = NULL : les deux colonnes étaient NOT NULL DEFAULT 0, une zone créée sans les dire valait « livraison gratuite, pas de minimum », que l'agent aurait dit.
--  (Le délai de la zone est déjà nullable depuis la 061.) Les 0 déjà en base NE SONT PAS réécrits : on ne sait pas s'ils disent « gratuit » ou « non saisi » (question à Pierre,
--  Q-N2) ; seule la contrainte et le défaut changent. ``resto_commande.frais`` (le montant facturé d'une commande, qui tient ``total = sous-total + frais - remises``) reste NOT NULL.
--  Idempotente, descente ``descentes/064-descente.sql``.
-- =====================================================================
SET search_path = mark;

ALTER TABLE resto_zone ALTER COLUMN frais DROP DEFAULT;
ALTER TABLE resto_zone ALTER COLUMN frais DROP NOT NULL;
ALTER TABLE resto_zone ALTER COLUMN minimum DROP DEFAULT;
ALTER TABLE resto_zone ALTER COLUMN minimum DROP NOT NULL;

-- Une commande dont les frais étaient inconnus à l'enregistrement le GARDE (ticket et caisse disent « à confirmer », jamais « 0 € ») ; ``frais`` reste 0 dans le total.
ALTER TABLE resto_commande ADD COLUMN IF NOT EXISTS frais_inconnus BOOLEAN NOT NULL DEFAULT false;

INSERT INTO schema_version (version, description) VALUES
    (64, 'Module Restauration : les frais et le minimum d''une zone de livraison peuvent être inconnus (NULL), jamais 0 par défaut')
ON CONFLICT (version) DO NOTHING;
