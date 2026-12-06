-- =====================================================================
--  063 (clôture du moteur, lot 1, 02/12) : une donnée = un sens (P10, R-B ; tables CMD-3, CMD-6, CMD-9, CMD-10, CMD-16).
--  - ``maj_le`` redevient la seule heure de dernière écriture (déclencheur ``resto_maj_le``). Ses trois autres sens ont leur colonne :
--    ``accord_donne_le`` (âge de l'accord, lu par le filet), ``dernier_essai_le`` (essais d'envoi espacés), ``annulation_demandee_le`` (âge d'une demande d'annulation).
--  - ``accord_retire_le`` ne dit plus qu'une allergie après le « oui » ; une annulation confirmée par le client a sa marque, ``annulee_par_le_client_le`` (aucune alerte).
--  - ``cause_annulation`` : pourquoi une commande est ``annulee``, liste fermée, vide = inconnue (les annulées d'avant la 063).
--  - ``resto_alerte`` : une ligne par alerte posée (commande, raison, appel), au plus une par cause ; remplace ``filet_alerte_le`` (une marque pour quatre alertes),
--    ``annulation_alertee_le``, ``alerte_nouvelle_le`` et ``allergies_alertees_par``. Les marques d'avant y sont recopiées (une ancienne marque partagée couvre toutes
--    les causes qu'elle pouvait porter : rien n'est réalerté). Serveur seul pour l'instant ; le portail la lira avec A-1.
--  Idempotente, descente ``descentes/063-descente.sql``.
-- =====================================================================
SET search_path = mark;

ALTER TABLE resto_commande ADD COLUMN IF NOT EXISTS accord_donne_le timestamptz;
ALTER TABLE resto_commande ADD COLUMN IF NOT EXISTS dernier_essai_le timestamptz;
ALTER TABLE resto_commande ADD COLUMN IF NOT EXISTS annulation_demandee_le timestamptz;
ALTER TABLE resto_commande ADD COLUMN IF NOT EXISTS annulee_par_le_client_le timestamptz;
ALTER TABLE resto_commande ADD COLUMN IF NOT EXISTS cause_annulation text;
ALTER TABLE resto_commande DROP CONSTRAINT IF EXISTS resto_commande_cause_annulation_check;
ALTER TABLE resto_commande ADD CONSTRAINT resto_commande_cause_annulation_check CHECK (
    cause_annulation IS NULL OR (statut = 'annulee' AND cause_annulation IN ('client', 'remplacee', 'allergie', 'caisse', 'portail', 'changement_non_fait')));
-- la cause n'existe que sur une commande annulée : écrite par ``changer_statut`` (vers ``annulee``), effacée par la réouverture au nouveau « oui »

-- les horloges d'avant, reprises de ``maj_le`` (leur seule source jusqu'ici)
UPDATE resto_commande SET accord_donne_le = maj_le WHERE accord_donne_le IS NULL AND statut = 'retenue';
UPDATE resto_commande SET dernier_essai_le = maj_le WHERE dernier_essai_le IS NULL AND statut IN ('nouvelle', 'envoyee') AND cree_par <> 'caisse';
UPDATE resto_commande SET annulation_demandee_le = maj_le WHERE annulation_demandee_le IS NULL AND annulation_demandee_par IS NOT NULL;

-- (CMD-3) la marque « accord retiré » posée par une annulation du client (``demander_l_annulation`` : la neuve ``retenue`` d'un appel qui a demandé l'annulation de la
-- commande qu'elle remplace) passe à ``annulee_par_le_client_le`` ; une marque d'allergie (aucune demande d'annulation de cet appel) reste ``accord_retire_le``
UPDATE resto_commande n SET annulee_par_le_client_le = n.accord_retire_le, accord_retire_le = NULL
    WHERE n.accord_retire_le IS NOT NULL AND n.statut = 'retenue' AND n.remplace IS NOT NULL
      AND EXISTS (SELECT 1 FROM resto_commande r WHERE r.numero = n.remplace AND r.annulation_demandee_par IS NOT DISTINCT FROM n.appel_id AND r.annulation_demandee_par IS NOT NULL);

-- chaque horloge est obligatoire là où elle sert (pas de repli dans le code) ; une commande créée par la caisse n'est jamais renvoyée par nous : pas d'horloge d'essai
ALTER TABLE resto_commande DROP CONSTRAINT IF EXISTS resto_commande_accord_donne_check;
ALTER TABLE resto_commande ADD CONSTRAINT resto_commande_accord_donne_check CHECK (statut <> 'retenue' OR accord_donne_le IS NOT NULL);
ALTER TABLE resto_commande DROP CONSTRAINT IF EXISTS resto_commande_dernier_essai_check;
ALTER TABLE resto_commande ADD CONSTRAINT resto_commande_dernier_essai_check CHECK (statut NOT IN ('nouvelle', 'envoyee') OR cree_par = 'caisse' OR dernier_essai_le IS NOT NULL);
ALTER TABLE resto_commande DROP CONSTRAINT IF EXISTS resto_commande_annulation_demandee_check;
ALTER TABLE resto_commande ADD CONSTRAINT resto_commande_annulation_demandee_check CHECK (annulation_demandee_par IS NULL OR annulation_demandee_le IS NOT NULL);

CREATE TABLE IF NOT EXISTS resto_alerte (
    id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    site_id  bigint NOT NULL REFERENCES site(id) ON DELETE CASCADE,
    numero   uuid NOT NULL REFERENCES resto_commande(numero) ON DELETE CASCADE,
    raison   text NOT NULL CHECK (btrim(raison) <> '' AND char_length(raison) <= 100),
    appel_id text CHECK (appel_id IS NULL OR char_length(appel_id) <= 200),
    le       timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT resto_alerte_une_par_cause UNIQUE NULLS NOT DISTINCT (numero, raison, appel_id)
);
CREATE INDEX IF NOT EXISTS resto_alerte_site_idx ON resto_alerte (site_id, le DESC);
-- le fork lit et écrit (RLS : tout sauf le portail) ; le portail n'a aucun droit tant que A-1 n'est pas codé (lot 3)
DO $$ BEGIN PERFORM resto_droits('resto_alerte', 'aucun'); END $$;

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_schema = 'mark' AND table_name = 'resto_commande' AND column_name = 'filet_alerte_le') THEN
        INSERT INTO resto_alerte (site_id, numero, raison, le)
            SELECT k.site_id, k.numero, r.raison, k.filet_alerte_le FROM resto_commande k
            CROSS JOIN LATERAL unnest(CASE WHEN k.statut = 'retenue' THEN ARRAY['filet', 'accord_retire']
                                           ELSE ARRAY['accord_retire', 'prete_annulee', 'retirer_l_ancien_ticket'] END) AS r(raison)
            WHERE k.filet_alerte_le IS NOT NULL
        ON CONFLICT DO NOTHING;
        INSERT INTO resto_alerte (site_id, numero, raison, le)
            SELECT site_id, numero, 'annulation_perdue', annulation_alertee_le FROM resto_commande WHERE annulation_alertee_le IS NOT NULL
        ON CONFLICT DO NOTHING;
        INSERT INTO resto_alerte (site_id, numero, raison, le)
            SELECT site_id, numero, 'restee_nouvelle', alerte_nouvelle_le FROM resto_commande WHERE alerte_nouvelle_le IS NOT NULL
        ON CONFLICT DO NOTHING;
        INSERT INTO resto_alerte (site_id, numero, raison, appel_id, le)
            SELECT k.site_id, k.numero, 'allergie_non_transmise', a.appel, k.maj_le FROM resto_commande k CROSS JOIN LATERAL unnest(k.allergies_alertees_par) AS a(appel)
        ON CONFLICT DO NOTHING;
    END IF;
END $$;

-- les index qui lisaient les anciennes marques ou ``maj_le`` comme horloge
DROP INDEX IF EXISTS resto_commande_retenue_idx;
CREATE INDEX IF NOT EXISTS resto_commande_retenue_idx ON resto_commande (site_id, accord_donne_le, numero) WHERE statut = 'retenue' AND appel_id IS NOT NULL;
DROP INDEX IF EXISTS resto_commande_envoyee_idx;
CREATE INDEX IF NOT EXISTS resto_commande_envoyee_idx ON resto_commande (site_id, envoyee_le) WHERE statut = 'envoyee';
DROP INDEX IF EXISTS resto_commande_annulation_idx;
CREATE INDEX IF NOT EXISTS resto_commande_annulation_idx ON resto_commande (site_id, annulation_a_dire_le) WHERE annulation_a_dire_le IS NOT NULL;

ALTER TABLE resto_commande DROP COLUMN IF EXISTS filet_alerte_le;
ALTER TABLE resto_commande DROP COLUMN IF EXISTS annulation_alertee_le;
ALTER TABLE resto_commande DROP COLUMN IF EXISTS alerte_nouvelle_le;
ALTER TABLE resto_commande DROP COLUMN IF EXISTS allergies_alertees_par;

-- Clôture lot 3, R2 du réaudit : une marque d'alerte attend sa confirmation. ``reprendre_le`` : l'heure à partir de laquelle un autre passage reprend une alerte
-- marquée mais jamais confirmée (le processus s'est arrêté entre la marque et l'envoi) ; vide : l'alerte est partie (les marques recopiées ci-dessus sont parties).
-- Le délai est un réglage du restaurant (Pierre, 02/12 : 5 minutes par défaut).
ALTER TABLE resto_alerte ADD COLUMN IF NOT EXISTS reprendre_le timestamptz;
ALTER TABLE resto_ticket ADD COLUMN IF NOT EXISTS alerte_reprendre_le timestamptz;
ALTER TABLE resto_reglage ADD COLUMN IF NOT EXISTS reprise_de_l_alerte_min integer NOT NULL DEFAULT 5 CHECK (reprise_de_l_alerte_min BETWEEN 1 AND 120);

INSERT INTO schema_version (version, description) VALUES
    (63, 'Module Restauration : une colonne par sens (âge de l''accord, essais, demande d''annulation, annulation par le client, cause), une ligne par alerte (resto_alerte)')
ON CONFLICT (version) DO NOTHING;
