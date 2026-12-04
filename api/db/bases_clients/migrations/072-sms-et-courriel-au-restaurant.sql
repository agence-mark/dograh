-- =====================================================================
--  072 (clôture du moteur, lot 3, P14 : 00-principes, 03-envoi-et-alertes § A et § F, INV-23) : le restaurant suit l'agent par le portail ; SMS et courriel au restaurant
--  sont des moyens EN PLUS, éteints par défaut, allumés par chaque site selon ses préférences (Evan et Pierre, 02/12).
--  - ``sms_au_restaurant`` : les alertes partent aussi par SMS aux personnes de l'équipe marquées « destinataire par défaut » ;
--  - ``courriel_au_restaurant`` : les alertes partent aussi par courriel aux adresses de notification de l'organisation.
--  Le portail est toujours écrit, le ticket en cuisine des alertes graves sort toujours (imprimante liée, A-2), .mark reçoit toujours ses pannes (A-3) : rien de cela ne
--  dépend de ces réglages. Le SMS au CLIENT a ses propres interrupteurs (CMD-14), hors d'ici.
--  ⚠ Changement de comportement : un restaurant existant ne reçoit plus ni SMS ni courriel d'alerte tant qu'il ne les allume pas (décision du coordinateur, 04/12 04 h 04 :
--  à la mise en ligne, les allumer chez ceux qui en dépendent aujourd'hui).
--  Additive et idempotente, descente ``descentes/072-descente.sql``. (071 est prise par A-2.)
-- =====================================================================
SET search_path = mark;

ALTER TABLE resto_reglage ADD COLUMN IF NOT EXISTS sms_au_restaurant boolean NOT NULL DEFAULT false;
ALTER TABLE resto_reglage ADD COLUMN IF NOT EXISTS courriel_au_restaurant boolean NOT NULL DEFAULT false;

INSERT INTO schema_version (version, description) VALUES
    (72, 'Module Restauration : SMS et courriel d''alerte au restaurant derrière deux réglages du site, éteints par défaut (P14)')
ON CONFLICT (version) DO NOTHING;
