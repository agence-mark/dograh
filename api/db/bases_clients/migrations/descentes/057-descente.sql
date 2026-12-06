-- =====================================================================
--  Descente de la 057 (chantier Partie 1, tranche « retenue »). Idempotente, et rejouable sur une base dont les tables du module sont déjà descendues.
--  Les droits du portail redeviennent ceux des 026 et 028 (lecture seule, sans filtre de statut) ; la ventilation redevient celle de la 033.
-- =====================================================================
SET search_path = mark;

DO $$
BEGIN
    IF to_regclass('mark.resto_commande') IS NOT NULL THEN
        PERFORM mark.resto_droits('resto_commande', 'lecture');
    END IF;
    IF to_regclass('mark.resto_commande_ligne') IS NOT NULL THEN
        PERFORM mark.resto_droits('resto_commande_ligne', 'lecture');
    END IF;
    IF to_regclass('mark.resto_journal') IS NOT NULL THEN
        PERFORM mark.resto_droits('resto_journal', 'lecture', true);
    END IF;
END $$;

-- La ventilation de la 033, au mot près.
DO $do$
BEGIN
    IF to_regclass('mark.resto_commande') IS NOT NULL THEN
CREATE OR REPLACE FUNCTION resto_ventilation_commandes(p_site bigint DEFAULT NULL, p_avant timestamptz DEFAULT NULL)
RETURNS TABLE (site_id bigint, jour date, mode text, taux integer, ttc integer)
LANGUAGE sql STABLE SET search_path = mark AS $$
    WITH c AS (
        SELECT k.numero, k.site_id, k.mode, k.frais, k.taux_tva_frais, k.remises, (k.cree_le AT TIME ZONE s.fuseau)::date AS jour
        FROM resto_commande k JOIN site s ON s.id = k.site_id
        WHERE (p_site IS NULL OR k.site_id = p_site) AND (p_avant IS NULL OR k.cree_le < p_avant)
          AND k.statut NOT IN ('annulee', 'refusee', 'echec')
    ), parts AS (
        SELECT c.site_id, c.jour, c.mode, coalesce(l.taux_tva, -1) AS taux, sum(l.prix_unitaire * l.quantite)::bigint AS ttc
        FROM c JOIN resto_commande_ligne l ON l.numero = c.numero GROUP BY c.site_id, c.jour, c.mode, coalesce(l.taux_tva, -1)
        UNION ALL
        SELECT c.site_id, c.jour, c.mode, coalesce(c.taux_tva_frais, -1), c.frais::bigint FROM c WHERE c.frais <> 0
        UNION ALL
        SELECT c.site_id, c.jour, c.mode, coalesce((r ->> 'taux_tva')::int, -1), -(r ->> 'montant')::bigint
        FROM c CROSS JOIN LATERAL jsonb_array_elements(c.remises) r
    )
    SELECT p.site_id, p.jour, p.mode, p.taux, sum(p.ttc)::int FROM parts p GROUP BY p.site_id, p.jour, p.mode, p.taux HAVING sum(p.ttc) <> 0
$$;
    END IF;
END $do$;

DELETE FROM schema_version WHERE version = 57;
