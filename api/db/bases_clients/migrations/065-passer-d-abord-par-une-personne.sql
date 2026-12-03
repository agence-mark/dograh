-- =====================================================================
--  065 (clôture du moteur, lot 3, V-7 ; remplace RE-5, D129 d'Evan) : plus de refus « groupe trop grand ». Le réglage nouveau de la salle : « passer d'abord par une personne »
--  pour un grand groupe (plus que ``couverts_max_groupe``, le seuil déjà réglé). ÉTEINT par défaut : il y a la place, l'agent réserve ; pas de place, transfert au numéro réglé
--  (``site.numero_transfert``). Allumé : transfert d'abord ; personne ne répond, l'agent reprend l'appel et prend la réservation.
--  Additive et idempotente, descente ``descentes/065-descente.sql``. La table porte déjà ses droits et sa sécurité par ligne (028) : une colonne n'y change rien.
-- =====================================================================
SET search_path = mark;

ALTER TABLE resto_regle_reservation ADD COLUMN IF NOT EXISTS passer_d_abord_par_une_personne boolean NOT NULL DEFAULT false;

INSERT INTO schema_version (version, description) VALUES
    (65, 'Module Restauration : le réglage « passer d''abord par une personne » pour un grand groupe (éteint par défaut), V-7')
ON CONFLICT (version) DO NOTHING;
