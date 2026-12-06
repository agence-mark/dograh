-- =====================================================================
--  078 (lot propreté P1, Q-N27) : un index sur ``resto_vente_proposee (proposee_le)``. La purge de nuit efface par date seule (90 jours, tous sites) ;
--  l'index existant (site_id, proposee_le) ne sert pas à un filtre sans site. Additive, idempotente. Descente ``descentes/078-descente.sql``.
-- =====================================================================
SET search_path = mark;

CREATE INDEX IF NOT EXISTS resto_vente_proposee_date_idx ON resto_vente_proposee (proposee_le);

INSERT INTO schema_version (version, description) VALUES
    (78, 'Module Restauration : index sur la date des ventes proposées, pour la purge à 90 jours (Q-N27)')
ON CONFLICT (version) DO NOTHING;
