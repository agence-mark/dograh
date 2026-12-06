-- =====================================================================
--  075 (lot 4 du moteur, L4-5, reprise 1 ; Q-N10 (c) tranchée par Pierre le 04/12 22 h 58, précisée à 23 h) : les délais déjà en base ramenés dans la
--  règle du bouton. La règle (TA-13, plan du lot 4 § 2 bis) : un chiffre de 5 à 240 minutes, par pas de 5, ou vide (NULL = « non renseigné », jamais 0, piège 38).
--  Avant le lot 4, l'écran Livraison acceptait 0 à 600 et l'installation tout entier : des zones à 33 ou 600 peuvent être en base, l'écran les montre
--  mais refuse de les réenregistrer tant qu'elles ne sont pas corrigées. Cette migration les corrige une fois :
--  - un délai au-dessus de 240 devient vide (l'agent dit « le restaurant vous confirmera l'heure ») ;
--  - un délai hors du pas de 5 monte au multiple de 5 au-dessus (33 → 35, 238 → 240 ; jamais vers le bas : on n'annonce pas plus tôt) ;
--  - un 0 devient vide (déjà interdit par la 061 et la 074, gardé ici par sûreté).
--  Mêmes règles pour ``resto_zone.delai`` (la zone porte le chiffre de la livraison, TA-14) et ``resto_reglage_type.delai_annonce`` (le chiffre d'un type).
--  Le compte rendu (Pierre, 04/12 23 h : prévenir les restaurants dont une zone a changé ; aucun envoi automatique) : chaque valeur changée est écrite au
--  journal du module (``resto_journal``, comme toute écriture), avec l'auteur ``migration:075`` et la source ``migration`` : établissement (``site_id``),
--  zone ou type (``ligne_id``), ancienne et nouvelle valeur (``avant``, ``apres``) ; le restaurateur la voit aussi dans l'historique de son écran. Requête :
--    SELECT site_id, objet, ligne_id, avant ->> 'nom', avant ->> 'delai', apres ->> 'delai', avant ->> 'delai_annonce', apres ->> 'delai_annonce'
--    FROM mark.resto_journal WHERE auteur = 'migration:075' ORDER BY site_id, objet, ligne_id;
--  Chaque zone et chaque type changés sont aussi dits à la montée (``RAISE NOTICE``, comme la descente de la 069 ; faible du lot 4 : le type aussi).
--  Aucune contrainte neuve : la règle reste à l'entrée (bouton, écran, installation).
--  Idempotente (une valeur dans la règle n'est pas touchée), descente ``descentes/075-descente.sql`` (sans retour des valeurs).
-- =====================================================================
SET search_path = mark;

SELECT set_config('mark.auteur', 'migration:075', false), set_config('mark.source', 'migration', false);

DO $$
DECLARE z record; t record;
BEGIN
    FOR z IN
        SELECT r.id, r.site_id, s.nom AS etablissement, r.nom, r.delai AS ancien,
               CASE WHEN r.delai <= 0 OR r.delai > 240 THEN NULL ELSE ((r.delai + 4) / 5) * 5 END AS nouveau
        FROM resto_zone r JOIN site s ON s.id = r.site_id
        WHERE r.delai IS NOT NULL AND (r.delai <= 0 OR r.delai > 240 OR r.delai % 5 <> 0)
        ORDER BY r.site_id, r.id
    LOOP
        RAISE NOTICE 'migration 075 : établissement % (%), zone % (%) : délai % devient %', z.site_id, z.etablissement, z.id, z.nom, z.ancien, coalesce(z.nouveau::text, 'vide');
    END LOOP;
    FOR t IN
        SELECT r.site_id, s.nom AS etablissement, r.type, r.delai_annonce AS ancien,
               CASE WHEN r.delai_annonce <= 0 OR r.delai_annonce > 240 THEN NULL ELSE ((r.delai_annonce + 4) / 5) * 5 END AS nouveau
        FROM resto_reglage_type r JOIN site s ON s.id = r.site_id
        WHERE r.delai_annonce IS NOT NULL AND (r.delai_annonce <= 0 OR r.delai_annonce > 240 OR r.delai_annonce % 5 <> 0)
        ORDER BY r.site_id, r.type
    LOOP
        RAISE NOTICE 'migration 075 : établissement % (%), type % : délai % devient %', t.site_id, t.etablissement, t.type, t.ancien, coalesce(t.nouveau::text, 'vide');
    END LOOP;
END $$;

UPDATE resto_zone SET delai = NULL WHERE delai IS NOT NULL AND (delai <= 0 OR delai > 240);
UPDATE resto_zone SET delai = ((delai + 4) / 5) * 5 WHERE delai IS NOT NULL AND delai % 5 <> 0;

UPDATE resto_reglage_type SET delai_annonce = NULL WHERE delai_annonce IS NOT NULL AND (delai_annonce <= 0 OR delai_annonce > 240);
UPDATE resto_reglage_type SET delai_annonce = ((delai_annonce + 4) / 5) * 5 WHERE delai_annonce IS NOT NULL AND delai_annonce % 5 <> 0;

SELECT set_config('mark.auteur', '', false), set_config('mark.source', '', false);

INSERT INTO schema_version (version, description) VALUES
    (75, 'Module Restauration : les délais déjà en base ramenés dans la règle du bouton (5 à 240 par pas de 5, sinon vide), Q-N10 (c)')
ON CONFLICT (version) DO NOTHING;
