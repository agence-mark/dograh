-- =====================================================================
--  058 (chantier Partie 1, tranche 10B-c ; décisions C1 à C3 du coordinateur, 30/11) : changer ou annuler une commande retrouvée d'un autre appel.
--  ``remplace`` : la commande neuve (une ``retenue`` de l'appel qui change) porte le numéro de celle qu'elle remplace ; l'ancienne n'est annulée qu'après
--  l'envoi réussi de la neuve, à la fin de l'appel ou au filet. ``annulation_demandee_par`` : l'appel qui a reçu le « oui » d'une annulation d'une commande
--  d'un autre appel ; la marque est réglée à la fin de cet appel ou au filet, jamais pendant. Cinq réglages du module : les textes du ticket d'une commande
--  modifiée (la marque en tête de la note, le mot du remplacement devant le numéro remplacé (audit de Pierre, R4), le texte quand aucun article ne change, le mot
--  d'un ingrédient retiré ; audit 10B-c, M4), et l'interrupteur du changement d'un appel à l'autre. Additive, réversible, idempotente. Politiques du portail (057) intouchées.
-- =====================================================================
SET search_path = mark;

ALTER TABLE resto_commande ADD COLUMN IF NOT EXISTS remplace uuid NULL;
ALTER TABLE resto_commande ADD COLUMN IF NOT EXISTS annulation_demandee_par text NULL;  -- même type que ``appel_id``

-- Les lectures : la neuve qui remplace une commande (la recherche écarte la remplacée) ; les marques d'un appel (fin d'appel et filet).
CREATE INDEX IF NOT EXISTS resto_commande_remplace_idx ON resto_commande (site_id, remplace) WHERE remplace IS NOT NULL;
CREATE INDEX IF NOT EXISTS resto_commande_annulation_demandee_idx ON resto_commande (site_id, annulation_demandee_par) WHERE annulation_demandee_par IS NOT NULL;

ALTER TABLE resto_reglage ADD COLUMN IF NOT EXISTS marque_modification text NOT NULL DEFAULT 'MODIFICATION COMMANDE EN COURS';
ALTER TABLE resto_reglage ADD COLUMN IF NOT EXISTS changer_d_un_appel_a_l_autre boolean NOT NULL DEFAULT true;
ALTER TABLE resto_reglage ADD COLUMN IF NOT EXISTS aucun_article_change text NOT NULL DEFAULT 'aucun article changé';
ALTER TABLE resto_reglage ADD COLUMN IF NOT EXISTS mot_du_retrait text NOT NULL DEFAULT 'sans';
ALTER TABLE resto_reglage ADD COLUMN IF NOT EXISTS mot_du_remplacement text NOT NULL DEFAULT 'remplace';

INSERT INTO schema_version (version, description) VALUES
    (58, 'Module Restauration : une commande neuve remplace une commande retrouvée, annulation demandée par un autre appel, marque de la modification')
ON CONFLICT (version) DO NOTHING;
