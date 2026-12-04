-- =====================================================================
--  Descente de la 074 (lot 4 du moteur, L4-3, V-5). À jouer EN PREMIER (avant 073…). Idempotente, rejouable sur une base dont les tables du module
--  sont déjà descendues (``IF EXISTS``).
--  Recrée, VIDES, ce que la 074 a retiré, avec les mêmes types, défauts et contraintes qu'à l'origine :
--  - ``resto_reglage_type.minutes_ajoutees`` et ``ajout_jusqu_a`` (026) ;
--  - ``resto_zone.minutes_ajoutees`` et ``ajout_jusqu_a`` (045) ;
--  - la table ``resto_temps_recurrent`` (030), son index, ses déclencheurs et ses droits.
--  Les valeurs retirées par la montée ne reviennent pas (V-5 : un ajout en cours est une consigne du soir, pas une donnée).
-- =====================================================================
SET search_path = mark;

ALTER TABLE IF EXISTS resto_reglage_type ADD COLUMN IF NOT EXISTS minutes_ajoutees integer NOT NULL DEFAULT 0 CHECK (minutes_ajoutees >= 0);
ALTER TABLE IF EXISTS resto_reglage_type ADD COLUMN IF NOT EXISTS ajout_jusqu_a timestamptz;

ALTER TABLE IF EXISTS resto_zone ADD COLUMN IF NOT EXISTS minutes_ajoutees integer NOT NULL DEFAULT 0 CHECK (minutes_ajoutees BETWEEN 0 AND 240);
ALTER TABLE IF EXISTS resto_zone ADD COLUMN IF NOT EXISTS ajout_jusqu_a timestamptz;

-- La contrainte d'origine du chiffre (026 : ``>= 0``). Les 0 passés à NULL par la montée restent NULL (« non renseigné ») : rien ne les distingue d'un
-- chiffre jamais saisi, et un 0 ne veut jamais dire autre chose (piège 38).
ALTER TABLE IF EXISTS resto_reglage_type DROP CONSTRAINT IF EXISTS resto_reglage_type_delai_annonce_check;
ALTER TABLE IF EXISTS resto_reglage_type ADD CONSTRAINT resto_reglage_type_delai_annonce_check CHECK (delai_annonce IS NULL OR delai_annonce >= 0);

-- La table des soirs toujours chargés, telle que la 030 l'a créée (seulement si la base porte encore le module : ``site`` et les fonctions de la 025).
DO $$
BEGIN
    IF to_regclass('mark.site') IS NULL OR to_regprocedure('mark.resto_droits(text, text, boolean)') IS NULL THEN
        RETURN;
    END IF;
    CREATE TABLE IF NOT EXISTS resto_temps_recurrent (
        id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        site_id         bigint NOT NULL REFERENCES site(id) ON DELETE CASCADE,
        type            text NOT NULL CHECK (type IN ('emporter', 'livraison', 'sur_place')),
        jours           smallint[] NOT NULL CHECK (cardinality(jours) BETWEEN 1 AND 7 AND jours <@ ARRAY[1, 2, 3, 4, 5, 6, 7]::smallint[]),
        debut           time NOT NULL,
        fin             time NOT NULL,
        minutes_ajoutees integer NOT NULL CHECK (minutes_ajoutees BETWEEN 1 AND 240),
        maj_le          timestamptz NOT NULL DEFAULT now(),
        CONSTRAINT resto_temps_recurrent_plage CHECK (fin > debut)
    );
    CREATE INDEX IF NOT EXISTS resto_temps_recurrent_site_idx ON resto_temps_recurrent (site_id, type);
    DROP TRIGGER IF EXISTS resto_temps_recurrent_maj_le ON resto_temps_recurrent;
    CREATE TRIGGER resto_temps_recurrent_maj_le BEFORE UPDATE ON resto_temps_recurrent FOR EACH ROW EXECUTE FUNCTION resto_maj_le();
    DROP TRIGGER IF EXISTS resto_temps_recurrent_journal ON resto_temps_recurrent;
    CREATE TRIGGER resto_temps_recurrent_journal AFTER INSERT OR UPDATE OR DELETE ON resto_temps_recurrent FOR EACH ROW EXECUTE FUNCTION resto_journaliser();
    PERFORM resto_droits('resto_temps_recurrent', 'ecriture');
END $$;

DELETE FROM schema_version WHERE version = 74;
