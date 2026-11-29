-- =====================================================================
--  057 (chantier Partie 1, tranche « retenue » ; décision d'Evan du 30/11) : une commande ``retenue`` (acceptée par le client, en attente de la fin de l'appel)
--  est invisible au portail. Le rôle du portail ne lit ni la commande, ni ses lignes, ni ce que le journal en dit. Les politiques du fork (``*_autres`` : le
--  serveur de confiance, le filet, la fin d'appel, le rattrapage) ne bougent pas. Le portail reste en lecture seule. Additive, réversible, idempotente.
--
--  T51 : la ventilation des ventes par taux (``resto_ventilation_commandes``, 033) n'est pas versée par la purge pour une ``retenue`` bloquée : même règle que le
--  chiffre d'affaires. La liste des statuts hors vente gagne ``retenue``, le reste de la fonction est celui de la 033.
-- =====================================================================
SET search_path = mark;

-- La commande : le portail lit celles de ses établissements, sauf une ``retenue``.
DROP POLICY IF EXISTS resto_commande_portail ON resto_commande;
CREATE POLICY resto_commande_portail ON resto_commande FOR SELECT
    USING (portail_voit_site(site_id, current_user) AND statut <> 'retenue');

-- Ses lignes : la condition est écrite en clair (jamais « NOT EXISTS … retenue », toujours vrai pour un rôle qui ne verrait pas la commande).
DROP POLICY IF EXISTS resto_commande_ligne_portail ON resto_commande_ligne;
CREATE POLICY resto_commande_ligne_portail ON resto_commande_ligne FOR SELECT
    USING (portail_voit_site(site_id, current_user)
           AND EXISTS (SELECT 1 FROM resto_commande k WHERE k.numero = resto_commande_ligne.numero AND k.statut <> 'retenue'));

-- Le journal des changements : aucune ligne d'une commande dont l'avant ou l'après est ``retenue``.
DROP POLICY IF EXISTS resto_journal_portail ON resto_journal;
CREATE POLICY resto_journal_portail ON resto_journal FOR SELECT
    USING (portail_voit_lieu_ou_entreprise(site_id, current_user)
           AND NOT (objet = 'resto_commande'
                    AND 'retenue' IN (coalesce(avant ->> 'statut', ''), coalesce(apres ->> 'statut', ''))));

-- T51 : la ventilation, à l'identique de la 033, ``retenue`` en plus dans les statuts hors vente.
CREATE OR REPLACE FUNCTION resto_ventilation_commandes(p_site bigint DEFAULT NULL, p_avant timestamptz DEFAULT NULL)
RETURNS TABLE (site_id bigint, jour date, mode text, taux integer, ttc integer)
LANGUAGE sql STABLE SET search_path = mark AS $$
    WITH c AS (
        SELECT k.numero, k.site_id, k.mode, k.frais, k.taux_tva_frais, k.remises, (k.cree_le AT TIME ZONE s.fuseau)::date AS jour
        FROM resto_commande k JOIN site s ON s.id = k.site_id
        WHERE (p_site IS NULL OR k.site_id = p_site) AND (p_avant IS NULL OR k.cree_le < p_avant)
          AND k.statut NOT IN ('annulee', 'refusee', 'echec', 'retenue')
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

INSERT INTO schema_version (version, description) VALUES
    (57, 'Module Restauration : la commande retenue est invisible au portail (commande, lignes, journal) et hors de la ventilation des ventes')
ON CONFLICT (version) DO NOTHING;
