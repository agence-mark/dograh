-- =====================================================================
--  076 : la vente additionnelle tracée (lot 4 du moteur, L4-6 ; fiche ``vente-additionnelle-fiche.md`` § 4.4, C1, C19, C22 ; F13 « toute proposition
--  enregistrée », INV-55 ; décision « Mesure » d'Evan du 30/11). La fiche disait 066 : le numéro était pris, 076 est le premier libre.
--
--  ``resto_vente_proposee`` : une ligne par question de vente posée par l'agent (famille ``completer`` ou ``proposer``), avec ce qui a été proposé
--  (``proposee`` : ``[{ref, nom}]``), le sous-total avant la question, la réponse (``oui``, ``non``, ``autre_article`` ; vide : pas encore de réponse)
--  et le montant ajouté (vide sans réponse, 0 pour un non ou un article offert : jamais 0 pour « pas de réponse »). ``appel_id`` : l'appel qui l'a posée ;
--  l'index unique (site, appel, famille) garantit en base la décision 1 d'Evan : une question par famille et par appel. ``commande_numero`` : la commande
--  enregistrée de l'appel (posé à l'enregistrement ; il survit à la purge de la commande : le lien se vide, la ligne reste).
--  Heures posées par la couche d'accès (source d'heure de l'organisation) : aucun défaut SQL. Aucune donnée personnelle : ni téléphone, ni nom.
--  Le fork l'écrit, le portail la lit (RLS par établissement, comme ``resto_remise_offre``).
--
--  ``resto_reglage.vente_seuil_gratuite_centimes`` (C1, P11) : le seuil « il manque peu » de la livraison offerte, réglage du restaurant, 100 à 5000,
--  défaut 500 ; lu par la fin de la vente (L4-8).
--  Additive et idempotente ; descente ``descentes/076-descente.sql``.
-- =====================================================================
SET search_path = mark;

CREATE TABLE IF NOT EXISTS resto_vente_proposee (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    site_id          bigint NOT NULL REFERENCES site(id) ON DELETE CASCADE,
    appel_id         text CHECK (appel_id IS NULL OR btrim(appel_id) <> ''),
    famille          text NOT NULL CHECK (famille IN ('completer', 'proposer')),
    geste            text NOT NULL CHECK (btrim(geste) <> ''),
    proposee         jsonb NOT NULL,          -- [{ref, nom}] : ce qui a été proposé
    sous_total_avant integer NOT NULL CHECK (sous_total_avant >= 0),
    proposee_le      timestamptz NOT NULL,
    reponse          text CHECK (reponse IS NULL OR reponse IN ('oui', 'non', 'autre_article')),
    repondue_le      timestamptz,
    montant_ajoute   integer CHECK (montant_ajoute IS NULL OR montant_ajoute >= 0),  -- NULL : pas de réponse ; 0 : non ou offert
    commande_numero  uuid REFERENCES resto_commande(numero) ON DELETE SET NULL,
    CONSTRAINT resto_vente_proposee_ordre CHECK (repondue_le IS NULL OR repondue_le >= proposee_le)
);
-- Une question par famille et par appel (décision 1 d'Evan), quand l'appel est connu.
CREATE UNIQUE INDEX IF NOT EXISTS resto_vente_proposee_appel_idx ON resto_vente_proposee (site_id, appel_id, famille) WHERE appel_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS resto_vente_proposee_site_idx ON resto_vente_proposee (site_id, proposee_le);

DO $$
BEGIN
    -- Le fork l'écrit (l'agent propose, la commande lie) ; le portail la lit seulement.
    PERFORM resto_droits('resto_vente_proposee', 'lecture');
END $$;

-- C1 : le seuil « il manque peu » de la livraison offerte, réglage du restaurant (P11), jamais NULL.
ALTER TABLE resto_reglage ADD COLUMN IF NOT EXISTS vente_seuil_gratuite_centimes integer NOT NULL DEFAULT 500
    CHECK (vente_seuil_gratuite_centimes BETWEEN 100 AND 5000);

INSERT INTO schema_version (version, description) VALUES
    (76, 'Vente additionnelle : chaque proposition dite par l''agent, sa réponse et le montant ajouté (mesure, décision d''Evan 30/11) ; seuil de la livraison offerte')
ON CONFLICT (version) DO NOTHING;
