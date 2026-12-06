-- =====================================================================
--  062 (chantier Partie 1, correctifs D2, I5 de l'audit) : le journal des envois (SMS) qui ne sont pas partis. Un SMS de réservation part en tâche à part, hors du délai de
--  l'outil : s'il est coupé à son délai ou refusé par le fournisseur, personne ne le voyait qu'au journal du serveur. Une ligne par échec : l'établissement, le déclencheur, la
--  cause (un code : ``delai``, ``fournisseur`` ou ``erreur``), la clé de l'action ; ni numéro de téléphone ni texte du SMS. Le portail lit les lignes de ses établissements
--  (jamais celles d'un autre), il n'écrit pas. Additive, réversible, idempotente.
-- =====================================================================
SET search_path = mark;

CREATE TABLE IF NOT EXISTS resto_envoi_echec (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    site_id     bigint NOT NULL REFERENCES site(id) ON DELETE CASCADE,
    declencheur text NOT NULL CHECK (btrim(declencheur) <> ''),
    cause       text NOT NULL CHECK (cause IN ('delai', 'fournisseur', 'erreur')),
    cle         text CHECK (cle IS NULL OR char_length(cle) <= 200),
    le          timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS resto_envoi_echec_site_idx ON resto_envoi_echec (site_id, le DESC);

DO $$ BEGIN PERFORM resto_droits('resto_envoi_echec', 'lecture'); END $$;

INSERT INTO schema_version (version, description) VALUES
    (62, 'Module Restauration : journal des envois (SMS) non partis, lu par le portail')
ON CONFLICT (version) DO NOTHING;
