-- =====================================================================
--  068 (clôture du moteur, lot 3, A-1 / INV-23, INV-10) : toute alerte arrive d'abord au portail, rattachée à l'appel (03-envoi-et-alertes § 0, § A, § F).
--  - ``resto_alerte`` est lue par le portail, établissement par établissement (RLS : ``resto_droits('resto_alerte', 'lecture')``, une politique par rôle,
--    ``REVOKE ... FROM PUBLIC``) ; il pose « vu » (``vu_le``) sur les alertes de ses établissements, rien d'autre (GRANT UPDATE sur la seule colonne, sa politique à lui).
--  - Une alerte sans commande (``introuvable``, ``panne_de_base`` : le client n'a pas retrouvé la sienne) : ``numero`` vide, le téléphone du client dans ``telephone``.
--    Chaque ligne est rattachée à quelque chose (03 § A : l'appel, sinon la commande, sinon le téléphone). La clé « une par cause » compte le téléphone.
--  - ``detail`` : ce que la raison seule ne dit pas (le motif d'un refus de la caisse, les deux totaux d'un écart), 500 signes au plus.
--  - ``courriel`` : ce que le courriel de l'alerte a donné (``parti``, ``rate`` ; vide : pas encore tenté). Décision du coordinateur (03/12, R-G de la fiche 6) : une alerte
--    écrite au portail est « partie », même si courriel et SMS tombent ; le courriel raté se lit au portail.
--  - ``appel_id`` : l'appel qui a causé l'alerte ; une marque d'avant sans appel prend celui de sa commande (le code écrit désormais l'appel de la commande quand l'appelant
--    n'en donne pas d'autre). Index par appel (la ligne de l'appel au portail lit ses alertes).
--  - ``resto_commande.derniere_alerte_avant_le_oui`` : décision du coordinateur (03/12 21 h 33, INV-23, P3) : un nouveau « oui » n'efface plus les alertes du filet et
--    « accord retiré » (la ligne du portail reste, avec son « vu ») ; il note ici la plus haute alerte de la ligne posée avant lui : le filet ne compte plus que les alertes
--    d'après (``restauration_liaison.commandes_retenues_a_reprendre``) et relit la commande réaccordée.
--  - ``accord`` (décision du coordinateur, 03/12 23 h 05, INV-23 + CMD-9) : une alerte par cause, par commande, par appel ET par accord : une alerte posée après un nouveau
--    « oui » s'écrit en nouvelle ligne (``accord`` = la ``derniere_alerte_avant_le_oui`` de sa commande à sa pose), l'ancienne garde son « vu ». Dans la clé « une par cause ».
--  Idempotente, descente ``descentes/068-descente.sql``.
-- =====================================================================
SET search_path = mark;

ALTER TABLE resto_alerte ADD COLUMN IF NOT EXISTS vu_le timestamptz;
ALTER TABLE resto_alerte ADD COLUMN IF NOT EXISTS telephone text;
ALTER TABLE resto_alerte DROP CONSTRAINT IF EXISTS resto_alerte_telephone_check;
ALTER TABLE resto_alerte ADD CONSTRAINT resto_alerte_telephone_check CHECK (telephone IS NULL OR (btrim(telephone) <> '' AND char_length(telephone) <= 40));
ALTER TABLE resto_alerte ADD COLUMN IF NOT EXISTS detail text;
ALTER TABLE resto_alerte DROP CONSTRAINT IF EXISTS resto_alerte_detail_check;
ALTER TABLE resto_alerte ADD CONSTRAINT resto_alerte_detail_check CHECK (detail IS NULL OR char_length(detail) <= 500);
ALTER TABLE resto_alerte ADD COLUMN IF NOT EXISTS courriel text;
ALTER TABLE resto_alerte DROP CONSTRAINT IF EXISTS resto_alerte_courriel_check;
ALTER TABLE resto_alerte ADD CONSTRAINT resto_alerte_courriel_check CHECK (courriel IS NULL OR courriel IN ('parti', 'rate'));

ALTER TABLE resto_commande ADD COLUMN IF NOT EXISTS derniere_alerte_avant_le_oui bigint;
-- décision du 03/12 23 h 05 : l'accord de l'alerte (la marque ``derniere_alerte_avant_le_oui`` de sa commande à sa pose ; 0 : avant tout nouveau « oui », ou sans commande)
ALTER TABLE resto_alerte ADD COLUMN IF NOT EXISTS accord bigint NOT NULL DEFAULT 0;

ALTER TABLE resto_alerte ALTER COLUMN numero DROP NOT NULL;
ALTER TABLE resto_alerte DROP CONSTRAINT IF EXISTS resto_alerte_rattachee_check;
ALTER TABLE resto_alerte ADD CONSTRAINT resto_alerte_rattachee_check CHECK (numero IS NOT NULL OR appel_id IS NOT NULL OR telephone IS NOT NULL);

-- l'appel de la commande, pour les marques posées sans appel (le code les cherche désormais par cet appel) ; jamais une seconde ligne de la même cause.
-- Décision du coordinateur (03/12 21 h 11) : une alerte née d'une annulation prend l'appel qui a demandé l'annulation quand il existe (la règle de
-- ``restauration_liaison._appel_par_defaut``, la même ici)
UPDATE resto_alerte a SET appel_id = d.appel FROM (
        -- R-G 2 du 03/12 22 h 13 : l'annulation perdue et « retirez l'ancien ticket » d'une ancienne version prennent ensuite l'appel de la neuve qui la remplace
        SELECT b.id, coalesce(
                   CASE WHEN b.raison IN ('annulation_perdue', 'prete_annulee', 'annulee_retirer_le_ticket') THEN k.annulation_demandee_par END,
                   CASE WHEN b.raison IN ('annulation_perdue', 'retirer_l_ancien_ticket') THEN
                       (SELECT n.appel_id FROM resto_commande n WHERE n.site_id = k.site_id AND n.remplace = k.numero AND n.appel_id IS NOT NULL
                        ORDER BY n.statut IN ('annulee', 'refusee', 'echec'), n.cree_le DESC LIMIT 1) END,
                   k.appel_id) AS appel
        FROM resto_alerte b JOIN resto_commande k ON k.numero = b.numero WHERE b.appel_id IS NULL) d
    WHERE a.id = d.id AND d.appel IS NOT NULL
      AND NOT EXISTS (SELECT 1 FROM resto_alerte b WHERE b.numero = a.numero AND b.raison = a.raison AND b.appel_id = d.appel
                      AND b.allergie_empreinte IS NOT DISTINCT FROM a.allergie_empreinte AND b.accord = a.accord);

ALTER TABLE resto_alerte DROP CONSTRAINT IF EXISTS resto_alerte_une_par_cause;
ALTER TABLE resto_alerte ADD CONSTRAINT resto_alerte_une_par_cause UNIQUE NULLS NOT DISTINCT (numero, raison, appel_id, allergie_empreinte, telephone, accord);
CREATE INDEX IF NOT EXISTS resto_alerte_appel_idx ON resto_alerte (site_id, appel_id) WHERE appel_id IS NOT NULL;

-- les droits : le fork lit et écrit ; le portail lit les alertes de ses établissements et y pose « vu » ; PUBLIC rien
DO $$
DECLARE
    portail text := current_database() || '_portail';
BEGIN
    PERFORM resto_droits('resto_alerte', 'lecture');
    EXECUTE format('GRANT UPDATE (vu_le) ON resto_alerte TO %I', portail);
    DROP POLICY IF EXISTS resto_alerte_portail_vu ON resto_alerte;
    CREATE POLICY resto_alerte_portail_vu ON resto_alerte FOR UPDATE
        USING (portail_voit_site(site_id, current_user)) WITH CHECK (portail_voit_site(site_id, current_user));
END $$;

INSERT INTO schema_version (version, description) VALUES
    (68, 'Module Restauration : toute alerte au portail (resto_alerte lue par établissement, vu_le, alerte sans commande avec le téléphone, état du courriel, index par appel)')
ON CONFLICT (version) DO NOTHING;
