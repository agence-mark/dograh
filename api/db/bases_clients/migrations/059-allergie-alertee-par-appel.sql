-- =====================================================================
--  059 (chantier Partie 1, tranche 10B-c, reprise 5 ; second audit de Pierre, point 2) : l'alerte « allergie dite au rappel, non transmise à la cuisine » part UNE fois par
--  appel et par commande, que ce soit la fin de l'appel ou le filet (un appel coupé sans fin) qui la joue. ``allergies_alertees_par`` garde les appels déjà alertés
--  pour la commande ; la seule requête qui y ajoute un appel dit s'il était déjà là. En ajout seulement. Idempotente.
-- =====================================================================
SET search_path = mark;

ALTER TABLE resto_commande ADD COLUMN IF NOT EXISTS allergies_alertees_par text[] NOT NULL DEFAULT '{}';

INSERT INTO schema_version (version, description) VALUES
    (59, 'Module Restauration : les appels déjà alertés d''une allergie dite au rappel sur une commande déjà partie')
ON CONFLICT (version) DO NOTHING;
