-- =====================================================================
--  063 (chantier Partie 1, réaudit R1 et R2) : deux colonnes, en ajout seulement.
--  ``accord_donne_le`` : l'ÂGE de l'accord du client sur la ligne (le « oui », chaque changement qu'il veut). Le filet le lit pour savoir depuis quand une ``retenue`` attend.
--  ``maj_le`` redevient la seule date de la dernière écriture (une marque d'alerte l'avance, sans fausser l'âge de l'accord). Les ``retenue`` existantes partent de leur ``maj_le``.
--  ``alerte_reprise_le`` (commande et ticket) : posée avec la marque d'une alerte, effacée quand l'alerte est confirmée partie ; si elle est passée et qu'elle reste, un autre
--  passage du filet rejoue l'alerte (un processus arrêté entre la marque et l'alerte ne la perd plus). Additive, réversible, idempotente.
-- =====================================================================
SET search_path = mark;

ALTER TABLE resto_commande ADD COLUMN IF NOT EXISTS accord_donne_le timestamptz;
ALTER TABLE resto_commande ADD COLUMN IF NOT EXISTS alerte_reprise_le timestamptz;
ALTER TABLE resto_ticket ADD COLUMN IF NOT EXISTS alerte_reprise_le timestamptz;

-- Le déclencheur ``resto_maj_le`` avancerait ``maj_le`` de toutes les lignes : il est suspendu le temps de l'initialisation.
ALTER TABLE resto_commande DISABLE TRIGGER resto_commande_maj_le;
UPDATE resto_commande SET accord_donne_le = maj_le WHERE statut = 'retenue' AND accord_donne_le IS NULL;
ALTER TABLE resto_commande ENABLE TRIGGER resto_commande_maj_le;

INSERT INTO schema_version (version, description) VALUES
    (63, 'Module Restauration : âge de l''accord du client et heure de reprise d''une alerte')
ON CONFLICT (version) DO NOTHING;
