-- =====================================================================
--  073 (lot 4 du moteur, L4-2 « MV » ; conseil au client qui hésite, D1 et D3 d'Evan du 30/11, CO-6 du coordinateur) : la durée de ventes avant la
--  meilleure vente calculée. ``meilleure_vente_semaines`` : la meilleure vente de chaque catégorie se compte sur les N dernières semaines, et n'existe qu'une
--  fois que la première commande du site a plus de N semaines. Entier de 1 à 4, 4 par défaut, jamais NULL (piège 8).
--  Borné à 4 (Q-N7, décision du coordinateur du 04/12 « purge à 30 jours ») : la purge de nuit ne garde le détail des commandes que 30 jours
--  (``JOURS_DE_CONSERVATION``) ; au-delà de 4 semaines, la fenêtre serait toujours vide.
--  Aucune table neuve : la meilleure vente se calcule (``restauration_ventes.py``), elle ne se stocke pas. La colonne hérite de la politique de
--  ``resto_reglage`` (025) ; aucun rôle neuf ne lit.
--  Additive et idempotente, descente ``descentes/073-descente.sql``.
-- =====================================================================
SET search_path = mark;

ALTER TABLE resto_reglage ADD COLUMN IF NOT EXISTS meilleure_vente_semaines integer NOT NULL DEFAULT 4
    CHECK (meilleure_vente_semaines BETWEEN 1 AND 4);

INSERT INTO schema_version (version, description) VALUES
    (73, 'Module Restauration : la durée de ventes avant la meilleure vente calculée (conseil, D3)')
ON CONFLICT (version) DO NOTHING;
