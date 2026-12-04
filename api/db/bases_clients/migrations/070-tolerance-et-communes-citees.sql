-- =====================================================================
--  070 (clôture du moteur, lot 3, écart 9 : DC-2, INV-51, deuxième tranche) : deux chiffres du métier, écrits en dur dans le code, deviennent des réglages du
--  restaurant (décision du coordinateur « DC-2/RE-9, où vont les chiffres » : métier -> réglage du site ; bloc « DC-2 tranche 2 » du 04/12).
--  - ``tolerance_heure_voulue_min`` : jusqu'à combien de minutes après maintenant une heure voulue vaut « tout de suite » (au-delà : une commande pour plus tard ;
--    1 jusqu'ici, ``restauration_commande.creneau_refuse``) ;
--  - ``communes_livrees_max`` : combien de communes livrées l'agent reçoit au plus quand l'adresse est hors zone (8 jusqu'ici, ``restauration_zone._livrees``).
--  Les défauts sont les valeurs d'avant : tant que personne ne règle, rien ne change (P11). Additive et idempotente, descente ``descentes/070-descente.sql``.
--  (069 est prise par DS-2, sur une autre branche.)
-- =====================================================================
SET search_path = mark;

ALTER TABLE resto_reglage ADD COLUMN IF NOT EXISTS tolerance_heure_voulue_min integer NOT NULL DEFAULT 1 CHECK (tolerance_heure_voulue_min BETWEEN 1 AND 15);
ALTER TABLE resto_reglage ADD COLUMN IF NOT EXISTS communes_livrees_max integer NOT NULL DEFAULT 8 CHECK (communes_livrees_max BETWEEN 1 AND 20);

INSERT INTO schema_version (version, description) VALUES
    (70, 'Module Restauration : la tolérance de l''heure voulue et le nombre de communes livrées citées deviennent des réglages du restaurant (DC-2)')
ON CONFLICT (version) DO NOTHING;
