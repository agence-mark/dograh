-- =====================================================================
--  078 : le rôle et le « servi avec » d'une catégorie rangés aussi en SURCOUCHE (``resto_surcouche``, objet 'categorie').
--  Une catégorie supprimée par la caisse (puis remise avec le même ref) perdait ``role`` et ``inclus`` : ils vivaient dans la ligne, que la recopie retire.
--  La surcouche n'est jamais supprimée par un import : elle les garde, et la lecture de la carte la fait passer devant la colonne de la catégorie.
--  ``NULL`` = non dit. Reprise : ce que les catégories portent déjà y est copié (sans écraser ce que la surcouche dit). Idempotente.
--  Descente ``descentes/078-descente.sql`` (retire les deux colonnes).
-- =====================================================================
SET search_path = mark;

ALTER TABLE resto_surcouche ADD COLUMN IF NOT EXISTS role text
    CHECK (role IS NULL OR role IN ('principal', 'boisson', 'dessert', 'accompagnement', 'jamais_propose', 'autre'));
ALTER TABLE resto_surcouche ADD COLUMN IF NOT EXISTS inclus text[];

INSERT INTO resto_surcouche (site_id, objet, ref, role, inclus)
SELECT site_id, 'categorie', ref, role, CASE WHEN cardinality(inclus) > 0 THEN inclus END
FROM resto_categorie
WHERE site_id IS NOT NULL AND (role IS NOT NULL OR cardinality(inclus) > 0)
ON CONFLICT (site_id, objet, ref) DO UPDATE
    SET role = coalesce(resto_surcouche.role, EXCLUDED.role), inclus = coalesce(resto_surcouche.inclus, EXCLUDED.inclus);

INSERT INTO schema_version (version, description) VALUES
    (78, 'Module Restauration : le rôle et le « servi avec » d''une catégorie aussi en surcouche (survivent à une suppression par la caisse)')
ON CONFLICT (version) DO NOTHING;
