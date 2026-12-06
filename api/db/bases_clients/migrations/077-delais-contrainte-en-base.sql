-- =====================================================================
--  077 (lot 4 du moteur, faible de L4-5 ; ``99-a-valider.md`` R-EV7, reco appliquée dans le lot propreté) : la règle des délais tenue par la BASE.
--  La règle (TA-13, plan du lot 4 § 2 bis) : un chiffre de 5 à 240 minutes, par pas de 5, ou vide (NULL = « non renseigné », jamais 0, piège 38).
--  Elle n'était tenue qu'à l'entrée (bouton, écran Livraison, installation) et ramenée une fois sur l'existant par la 075 ; le portail écrit directement en
--  base et pouvait y remettre 33. Une contrainte ``CHECK`` sur ``resto_zone.delai`` et ``resto_reglage_type.delai_annonce`` : la base refuse tout autre chiffre.
--  Client « C'est long ? » / Agent « Environ trente-cinq minutes. », jamais « trente-trois ».
--  Avant de poser la contrainte, la même remise en règle que la 075 (au multiple de 5 au-dessus, vide au-delà de 240, 0 vide) passe sur ce qu'une écriture
--  directe a pu y remettre depuis (sans quoi la contrainte ne se poserait pas) ; chaque valeur changée est au journal du module (auteur ``migration:077``).
--  Idempotente. Descente ``descentes/077-descente.sql`` (retire les deux contraintes ; les valeurs ne changent pas).
-- =====================================================================
SET search_path = mark;

SELECT set_config('mark.auteur', 'migration:077', false), set_config('mark.source', 'migration', false);

UPDATE resto_zone SET delai = NULL WHERE delai IS NOT NULL AND (delai <= 0 OR delai > 240);
UPDATE resto_zone SET delai = ((delai + 4) / 5) * 5 WHERE delai IS NOT NULL AND delai % 5 <> 0;
UPDATE resto_reglage_type SET delai_annonce = NULL WHERE delai_annonce IS NOT NULL AND (delai_annonce <= 0 OR delai_annonce > 240);
UPDATE resto_reglage_type SET delai_annonce = ((delai_annonce + 4) / 5) * 5 WHERE delai_annonce IS NOT NULL AND delai_annonce % 5 <> 0;

SELECT set_config('mark.auteur', '', false), set_config('mark.source', '', false);

ALTER TABLE resto_zone DROP CONSTRAINT IF EXISTS resto_zone_delai_regle;
ALTER TABLE resto_zone ADD CONSTRAINT resto_zone_delai_regle CHECK (delai IS NULL OR (delai BETWEEN 5 AND 240 AND delai % 5 = 0));

ALTER TABLE resto_reglage_type DROP CONSTRAINT IF EXISTS resto_reglage_type_delai_annonce_regle;
ALTER TABLE resto_reglage_type ADD CONSTRAINT resto_reglage_type_delai_annonce_regle CHECK (delai_annonce IS NULL OR (delai_annonce BETWEEN 5 AND 240 AND delai_annonce % 5 = 0));

INSERT INTO schema_version (version, description) VALUES
    (77, 'Module Restauration : la règle des délais (5 à 240 par pas de 5, ou vide) tenue par la base (CHECK), R-EV7')
ON CONFLICT (version) DO NOTHING;
