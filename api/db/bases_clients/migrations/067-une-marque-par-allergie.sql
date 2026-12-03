-- =====================================================================
--  067 (clôture du moteur, lot 3, DS-3 / INV-11) : « chaque allergie nouvelle sur une même commande part ». La marque d'une alerte d'allergie (``allergie_non_transmise``) était unique par
--  (commande, raison, appel) : une seconde allergie dite dans le même appel était tue par la première. Elle porte maintenant l'allergie qu'elle a dite (``resto_alerte.allergie``, les
--  éléments NOUVEAUX que l'alerte a dits, en minuscules) et la clé unique la compte : une marque par allergie, par appel et par commande. Les autres raisons n'ont pas d'allergie
--  (NULL) : leur clé ne change pas (``NULLS NOT DISTINCT``). Les marques déjà posées gardent NULL (l'allergie qu'elles ont dite n'a jamais été écrite) : le code les tient pour « une
--  allergie de cet appel déjà signalée, texte inconnu ». Idempotente, descente ``descentes/067-descente.sql``.
-- =====================================================================
SET search_path = mark;

ALTER TABLE resto_alerte ADD COLUMN IF NOT EXISTS allergie text CHECK (allergie IS NULL OR (btrim(allergie) <> '' AND char_length(allergie) <= 300));
ALTER TABLE resto_alerte DROP CONSTRAINT IF EXISTS resto_alerte_une_par_cause;
ALTER TABLE resto_alerte ADD CONSTRAINT resto_alerte_une_par_cause UNIQUE NULLS NOT DISTINCT (numero, raison, appel_id, allergie);

INSERT INTO schema_version (version, description) VALUES
    (67, 'Module Restauration : une marque d''alerte par allergie (resto_alerte.allergie dans la clé unique), la seconde allergie d''un appel part aussi')
ON CONFLICT (version) DO NOTHING;
