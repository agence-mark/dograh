-- =====================================================================
--  066 (clôture du moteur, lot 3, écart 9 : DC-2, RE-9, INV-51, première tranche) : deux chiffres du métier de la commande, écrits en dur dans le code, deviennent des
--  réglages du restaurant (décision du coordinateur du 03/12, « où vont les chiffres » : métier -> réglage du site).
--  - ``quantite_max`` : la quantité maximale d'un article sur une ligne (20 jusqu'ici) ;
--  - ``nombre_de_propositions`` : combien d'articles l'agent propose au plus (les plus proches d'un mot pas trouvé, les choix d'une vente en plus : 3 jusqu'ici).
--  Les défauts sont les valeurs d'avant : tant que personne ne règle, rien ne change. Additive et idempotente, descente ``descentes/066-descente.sql``.
--  (Numéros consécutifs exigés par les tests : 066 ; si une autre branche prend aussi 066, le coordinateur renumérote.)
-- =====================================================================
SET search_path = mark;

ALTER TABLE resto_reglage ADD COLUMN IF NOT EXISTS quantite_max integer NOT NULL DEFAULT 20 CHECK (quantite_max BETWEEN 1 AND 99);
ALTER TABLE resto_reglage ADD COLUMN IF NOT EXISTS nombre_de_propositions integer NOT NULL DEFAULT 3 CHECK (nombre_de_propositions BETWEEN 1 AND 5);

INSERT INTO schema_version (version, description) VALUES
    (66, 'Module Restauration : la quantité maximale d''un article et le nombre de propositions deviennent des réglages du restaurant (DC-2, RE-9)')
ON CONFLICT (version) DO NOTHING;
