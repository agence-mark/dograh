-- =====================================================================
--  Descente de la 054 (chantier Partie 1, lot 8b-1a). À jouer AVANT la descente de la 053. Idempotente, et rejouable sur une base dont les tables
--  du module sont déjà descendues.
--  Une ligne ``retenue`` est ANNULÉE (D2-34) : jamais repassée ``nouvelle``, le rattrapage l'enverrait en caisse alors que son appel n'a peut-être jamais
--  accordé le « oui » ; la ligne reste en base, lisible, et ne part pas. Puis la contrainte d'avant la 054 est remise, ses deux index et le délai du filet retirés.
-- =====================================================================
SET search_path = mark;

DO $$
BEGIN
    IF to_regclass('mark.resto_commande') IS NOT NULL THEN
        -- D2-P4 : comme toute annulation, la retenue sort du compte du client (``nb_commandes``) et de sa « dernière commande » (la précédente tenue, sinon aucune). Avant le
        -- changement de statut : une retenue déjà annulée n'est plus comptée une seconde fois (la descente se rejoue sans effet double).
        IF to_regclass('mark.resto_client') IS NOT NULL THEN
            UPDATE mark.resto_client k SET nb_commandes = GREATEST(k.nb_commandes - r.n, 0), maj_le = now()
            FROM (SELECT site_id, telephone, count(*) AS n FROM mark.resto_commande WHERE statut = 'retenue' AND telephone IS NOT NULL GROUP BY site_id, telephone) r
            WHERE k.site_id = r.site_id AND k.telephone = r.telephone;
            UPDATE mark.resto_client k SET
                derniere_commande_id = (SELECT c.numero FROM mark.resto_commande c WHERE c.site_id = k.site_id AND c.telephone = k.telephone
                                        AND c.statut NOT IN ('annulee', 'refusee', 'retenue') ORDER BY c.cree_le DESC LIMIT 1),
                derniere_commande_le = (SELECT c.cree_le FROM mark.resto_commande c WHERE c.site_id = k.site_id AND c.telephone = k.telephone
                                        AND c.statut NOT IN ('annulee', 'refusee', 'retenue') ORDER BY c.cree_le DESC LIMIT 1)
            WHERE k.derniere_commande_id IN (SELECT numero FROM mark.resto_commande WHERE statut = 'retenue');
        END IF;
        UPDATE mark.resto_commande SET statut = 'annulee' WHERE statut = 'retenue';
        ALTER TABLE mark.resto_commande DROP CONSTRAINT IF EXISTS resto_commande_statut_check;
        ALTER TABLE mark.resto_commande ADD CONSTRAINT resto_commande_statut_check CHECK (statut IN (
            'nouvelle', 'envoyee', 'recue', 'acceptee', 'en_preparation', 'prete', 'terminee',
            'refusee', 'annulee', 'echec'));
    END IF;
END $$;
DROP INDEX IF EXISTS resto_commande_retenue_idx;
DROP INDEX IF EXISTS resto_commande_appel_idx;
ALTER TABLE IF EXISTS resto_reglage DROP COLUMN IF EXISTS filet_retenue_min;

DELETE FROM schema_version WHERE version = 54;
