"""[.mark] Correctifs C2 (01/12), point 29 de l'audit complet de Pierre : une zone sans délai écrivait ``NULL`` dans une colonne ``NOT NULL`` (migration client 061, décision C2-b).

Inconnu = ``NULL``, jamais 0 (piège 38). Un délai de zone absent est lu « non renseigné » par TOUS ses lecteurs : l'annonce (``annonce_pour``), le panier chiffré (``chiffrer_panier``), la fiche du temps
(``temps_par_type``), l'écran des zones. Jamais dit comme un fait. Témoin : une zone qui a son délai le garde.

Lecteurs inventoriés (``git grep``) : ``restauration_temps`` (annonce_pour, temps_par_type), ``restauration_commande`` (chiffrer_panier), ``restauration_zone`` (_zone_dite), ``restauration_ecran`` (_zone_ecran,
ecrire_les_zones), ``restauration_formulaire`` (écriture), schémas ``ZoneDite`` / ``ZoneRendue`` (écran) et ``delai_zone`` (faits du panier, fiche du temps).
"""

from __future__ import annotations

from api.db.bases_clients import restauration_ecran as ECRAN
from api.db.bases_clients import restauration_formulaire as FORMULAIRE
from api.db.bases_clients import restauration_commande as RC
from api.db.bases_clients.restauration_temps import annonce_pour, temps_par_type
from api.db.bases_clients import connexion as schema
from api.tests.mark.partie_1.aides_briques import descendre_jusqu_a
from api.tests.mark import test_base_client as BASE
from api.tests.mark.test_restauration_classeur_carte import JEUDI_MIDI
from api.tests.mark import test_restauration_classeur_commande as CLASSEUR


base_essai, base_prete, commerce = BASE.base_essai, BASE.base_prete, CLASSEUR.commerce


async def _sans_delai(commerce, nom: str = "Senlis") -> int:
    await commerce.c.execute("UPDATE mark.resto_zone SET delai = NULL WHERE id = $1", commerce.zones[nom])
    return commerce.zones[nom]


async def test_une_zone_du_formulaire_avec_son_minimum_seul_est_ecrite_sans_delai(commerce):
    await FORMULAIRE._ecrire_les_services(commerce.c, commerce.a, {"zones": [{"nom": "Nouvelle", "minimum": 1500}]})
    ligne = await commerce.c.fetchrow("SELECT minimum, delai FROM mark.resto_zone WHERE site_id = $1 AND nom = 'Nouvelle'", commerce.a)
    assert ligne["minimum"] == 1500 and ligne["delai"] is None, dict(ligne)


async def test_une_zone_du_formulaire_avec_son_delai_le_garde(commerce):
    await FORMULAIRE._ecrire_les_services(commerce.c, commerce.a, {"zones": [{"nom": "Datee", "minimum": 1500, "delai": 25}]})
    assert await commerce.c.fetchval("SELECT delai FROM mark.resto_zone WHERE site_id = $1 AND nom = 'Datee'", commerce.a) == 25


async def test_l_annonce_ne_dit_pas_un_delai_de_zone_inconnu_comme_un_fait(commerce):
    zone = await _sans_delai(commerce)
    a = await annonce_pour(commerce.c, commerce.a, "livraison", JEUDI_MIDI, zone)
    # Règle 2, TA-9 et V-6 (fiche du temps d'attente) : le délai de la zone se rend sous un seul nom, ``delai_minutes`` (``delai_zone`` retiré du retour d'``annonce_pour``),
    # et un délai vide n'annonce rien (``delai_renseigne`` faux) ; vérification de remplacement : ``moteur_trois/test_ta2_annonce_manuelle.py::test_sans_chiffre_zone``
    assert (a["delai_minutes"], a["delai_renseigne"], a["annonce"]) == (None, False, None), a
    temoin = await annonce_pour(commerce.c, commerce.a, "livraison", JEUDI_MIDI, commerce.zones["Proches"])
    assert temoin["delai_minutes"] == 40 and temoin["annonce"].minutes == 40


async def test_le_panier_chiffre_rend_le_delai_de_zone_non_renseigne(commerce):
    zone = await _sans_delai(commerce)
    r = await RC.chiffrer_panier(commerce.c, commerce.a, "livraison", [{"code_caisse": "PIZ-MARGHERITA-NORMALE", "quantite": 2}], zone, JEUDI_MIDI)
    assert r.statut == "OK" and r.faits["delai_zone"] is None, r
    temoin = await RC.chiffrer_panier(commerce.c, commerce.a, "livraison", [{"code_caisse": "PIZ-MARGHERITA-NORMALE", "quantite": 2}], commerce.zones["Proches"], JEUDI_MIDI)
    assert temoin.statut == "OK" and temoin.faits["delai_zone"] == 40, temoin


async def test_la_fiche_du_temps_dit_non_renseigne_pour_une_zone_sans_delai(commerce):
    zone = await _sans_delai(commerce)
    fiche = await temps_par_type(commerce.c, commerce.a, JEUDI_MIDI)
    par_zone = {z["zone_id"]: z for t in fiche["types"] for z in t["par_zone"]}
    assert par_zone[zone]["delai_zone"] is None
    assert par_zone[commerce.zones["Proches"]]["delai_zone"] == 40


async def test_l_ecran_des_zones_ecrit_et_lit_un_delai_vide_comme_non_renseigne(commerce):
    zone = {"nom": "Ecran", "forme": "communes", "communes": ["60612"], "cercle_km": None, "exclues": [], "frais": 0, "minimum": 1000, "gratuite_des": None, "delai": None}
    await ECRAN.ecrire_les_zones(commerce.c, commerce.a, [zone], "essai")
    assert await commerce.c.fetchval("SELECT delai FROM mark.resto_zone WHERE site_id = $1 AND nom = 'Ecran'", commerce.a) is None
    ligne = await commerce.c.fetchrow("SELECT * FROM mark.resto_zone WHERE site_id = $1 AND nom = 'Ecran'", commerce.a)
    assert ECRAN._zone_ecran(ligne)["delai"] is None


async def test_migration_061_reversible_une_seule_tete(base_prete):
    c = await schema.connecter_proprietaire(base_prete)
    try:
        assert await c.fetchval("SELECT max(version) FROM mark.schema_version") >= 61
        assert await c.fetchval("SELECT 1 FROM mark.schema_version WHERE version = 61") == 1
        assert await c.fetchval("SELECT is_nullable FROM information_schema.columns WHERE table_schema = 'mark' AND table_name = 'resto_zone' AND column_name = 'delai'") == "YES"
        await c.execute("INSERT INTO mark.entreprise (raison_sociale) VALUES ('E')")
        site = await c.fetchval("INSERT INTO mark.site (entreprise_id, cle, nom) SELECT id, 'a', 'A' FROM mark.entreprise LIMIT 1 RETURNING id")
        await c.execute("INSERT INTO mark.resto_zone (site_id, nom, forme, communes, delai) VALUES ($1, 'Inconnue', 'communes', '{x}', NULL)", site)
        for _ in range(2):  # la descente se rejoue
            await descendre_jusqu_a(c, 61)
        assert await c.fetchval("SELECT 1 FROM mark.schema_version WHERE version = 61") is None
        assert await c.fetchval("SELECT is_nullable FROM information_schema.columns WHERE table_schema = 'mark' AND table_name = 'resto_zone' AND column_name = 'delai'") == "NO"
        assert await c.fetchval("SELECT delai FROM mark.resto_zone WHERE nom = 'Inconnue'") == 0  # la base d'avant ne connaît pas NULL : 0 y était déjà « non saisi »
        assert 61 in await schema.appliquer_migrations(c)
        assert await c.fetchval("SELECT delai FROM mark.resto_zone WHERE nom = 'Inconnue'") is None  # remontée : le 0 d'avant redevient inconnu
        assert await c.fetchval("SELECT count(*) FROM mark.schema_version WHERE version = 61") == 1
        assert [m.version for m in schema.migrations()].count(61) == 1 and max(m.version for m in schema.migrations()) >= 61  # D2-I5 : la 062 est venue après ; la tête reste unique (comptée au-dessus), elle n'est plus la 061
    finally:
        await c.close()
