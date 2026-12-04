-- =====================================================================
--  074 (lot 4 du moteur, L4-3, lot TA-3 de la fiche du temps d'attente) : le retrait des anciens ajouts au temps annoncé.
--  V-5 (Evan, 02/12) : « le bouton seul compte ». Ce que l'équipe voit sur le bouton est ce que le client entend : le chiffre du type
--  (``resto_reglage_type.delai_annonce``) ou de la zone (``resto_zone.delai``), et rien ne s'y ajoute. Les anciens ajouts disparaissent :
--  - la durée ajoutée d'un type, jusqu'à une heure (``resto_reglage_type.minutes_ajoutees``, ``ajout_jusqu_a``, 026) ;
--  - celle d'une zone de livraison (``resto_zone.minutes_ajoutees``, ``ajout_jusqu_a``, 045) ;
--  - les soirs toujours chargés (table ``resto_temps_recurrent``, 030).
--  Plus aucun lecteur ni écrivain dans le code (inventaire du lot TA-3) : garder une donnée qu'on ne lit plus, c'est garder un mensonge à l'écran (P13).
--  Aucune donnée à garder : un ajout en cours est une consigne du soir, pas une donnée (V-5). Le journal (``resto_journal``) garde l'historique.
--  Idempotente, descente ``descentes/074-descente.sql`` (recrée colonnes et table vides, mêmes types, défauts et contraintes qu'à l'origine).
-- =====================================================================
SET search_path = mark;

DROP TABLE IF EXISTS resto_temps_recurrent;

ALTER TABLE resto_reglage_type DROP COLUMN IF EXISTS ajout_jusqu_a;
ALTER TABLE resto_reglage_type DROP COLUMN IF EXISTS minutes_ajoutees;

ALTER TABLE resto_zone DROP COLUMN IF EXISTS ajout_jusqu_a;
ALTER TABLE resto_zone DROP COLUMN IF EXISTS minutes_ajoutees;

-- Le chiffre du bouton (``delai_annonce``) : un 0 déjà enregistré (la 026 accepte ``>= 0``) veut dire « non renseigné » ; il devient NULL, et la base
-- refuse 0 désormais (piège 38, TA-8, décision du coordinateur du 04/12 16 h 1x, comme ``resto_zone.delai`` à la 061). Un restaurant qui avait 0
-- entend « le restaurant vous confirmera l'heure », jamais « dans zéro minute ».
UPDATE resto_reglage_type SET delai_annonce = NULL WHERE delai_annonce = 0;
ALTER TABLE resto_reglage_type DROP CONSTRAINT IF EXISTS resto_reglage_type_delai_annonce_check;
ALTER TABLE resto_reglage_type ADD CONSTRAINT resto_reglage_type_delai_annonce_check CHECK (delai_annonce IS NULL OR delai_annonce > 0);

INSERT INTO schema_version (version, description) VALUES
    (74, 'Module Restauration : retrait des anciens ajouts au temps annoncé (durée ajoutée du type et de la zone, soirs toujours chargés), V-5')
ON CONFLICT (version) DO NOTHING;
