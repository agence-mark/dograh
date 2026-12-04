-- =====================================================================
--  071 (clôture du moteur, lot 3, A-2 : 03-envoi-et-alertes § A et § B, INV-10) : les alertes graves impriment un ticket en cuisine dès qu'une imprimante est liée.
--  ``resto_ticket`` garde UN ticket par commande (la commande elle-même) : l'allergie dite au rappel, sur une commande déjà en caisse, ne réimprime jamais la commande
--  (deux préparations) ; elle sort un ticket d'ALERTE, court, qui dit l'allergie et la commande. ``resto_ticket_alerte`` en est le journal :
--  - une ligne par alerte (``alerte_id`` est la clé : jamais deux tickets pour une alerte, l'alerte redite n'en crée pas un second) ;
--  - créée seulement quand une imprimante est liée à l'établissement (le code le vérifie : jamais de ticket sans imprimante) ;
--  - le même cycle que ``resto_ticket`` (en file, récupéré, imprimé, erreur ; tentatives ; remis en file par la surveillance quand la confirmation se perd).
--  Lue par le portail (état d'impression), comme ``resto_ticket`` ; écrite par le fork seul. Additive et idempotente, descente ``descentes/071-descente.sql``.
-- =====================================================================
SET search_path = mark;

CREATE TABLE IF NOT EXISTS resto_ticket_alerte (
    alerte_id    bigint PRIMARY KEY REFERENCES resto_alerte(id) ON DELETE CASCADE,
    site_id      bigint NOT NULL REFERENCES site(id) ON DELETE CASCADE,
    statut       text NOT NULL DEFAULT 'en_file' CHECK (statut IN ('en_file', 'recupere', 'imprime', 'erreur')),
    code         text CHECK (code IS NULL OR char_length(code) <= 40),
    tentatives   integer NOT NULL DEFAULT 0 CHECK (tentatives >= 0),
    recupere_le  timestamptz,
    imprime_le   timestamptz,
    cree_le      timestamptz NOT NULL DEFAULT now(),
    maj_le       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS resto_ticket_alerte_file_idx ON resto_ticket_alerte (site_id, statut);

DROP TRIGGER IF EXISTS resto_ticket_alerte_maj_le ON resto_ticket_alerte;
CREATE TRIGGER resto_ticket_alerte_maj_le BEFORE UPDATE ON resto_ticket_alerte FOR EACH ROW EXECUTE FUNCTION resto_maj_le();

DO $$
BEGIN
    PERFORM resto_droits('resto_ticket_alerte', 'lecture');
END $$;

INSERT INTO schema_version (version, description) VALUES
    (71, 'Module Restauration : le ticket en cuisine des alertes graves (allergie dite au rappel), une fois par alerte, seulement avec une imprimante liée (A-2)')
ON CONFLICT (version) DO NOTHING;
