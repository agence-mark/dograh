-- =====================================================================
--  060 (chantier Partie 1, tranche 10B-c, reprise 5 ; second audit de Pierre, point 7) : « article offert par une remise » devient une DONNÉE de la ligne
--  (``offerte``), plus un mot dans sa note libre : une note « offert » dite par le client ne fait plus passer sa pizza pour un article offert. La note « offert »
--  reste écrite pour l'affichage. Les lignes déjà écrites avec cette note sont marquées offertes (c'était leur seul signe). En ajout seulement. Idempotente.
-- =====================================================================
SET search_path = mark;

ALTER TABLE resto_commande_ligne ADD COLUMN IF NOT EXISTS offerte boolean NOT NULL DEFAULT false;
UPDATE resto_commande_ligne SET offerte = true WHERE note = 'offert' AND NOT offerte;

INSERT INTO schema_version (version, description) VALUES
    (60, 'Module Restauration : la ligne offerte par une remise est une donnée de la ligne, plus un mot de sa note')
ON CONFLICT (version) DO NOTHING;
