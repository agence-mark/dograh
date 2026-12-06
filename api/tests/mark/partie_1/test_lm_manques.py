"""[.mark] Chantier Partie 1, lot des manques (décision d'Evan du 19/11 soir, reçue de la séance Partie 2) : le délai annoncé par zone de livraison (E5)
et la fin du service pour aujourd'hui (E6), sans changer le contrat avec le modèle (E7). Lignes LM-01 à LM-07 du registre.

Chaque test a été vu rouge sur ``81081df3`` (sans la migration 045 ni ses règles).

V-5 (Evan, 02/12 ; fiche du temps d'attente, lot TA-3, L4-3) : les minutes ajoutées par zone (E5) sont retirées avec la règle (migration 074). LM-01 et
LM-02 (« + X min jusqu'à » de la zone, additionné au reste) sont supprimés avec elle (règle 2) ; LM-02 et LM-03 vérifient à la place le chiffre de la
zone, seul, et son écriture par la couche d'accès (TA-13) ; LM-07 voit les colonnes de la 045 jusqu'à la 073, retirées par la 074.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from api.db.bases_clients import restauration_carte as carte
from api.db.bases_clients import restauration_temps as temps
from api.db.bases_clients.instantane import instantane_de
from api.tests.mark.partie_1.aides_briques import descendre_jusqu_a

PARIS = ZoneInfo("Europe/Paris")
COLONNES_045 = [("resto_zone", "minutes_ajoutees"), ("resto_zone", "ajout_jusqu_a")]  # la 045 ; la 050 y met ``fin_aujourd_hui_a`` (K7) à la place de l'heure et du jour, retirés par la 053


def _geste(c) -> None:
    """Un nouveau geste : l'état vivant est relu (ce qu'un geste suivant de l'appel verrait)."""
    inst = instantane_de(c)
    if inst is not None:
        inst.nouveau_geste()


async def _zones(e) -> list[dict]:
    return [dict(r) for r in await e.monde.c.fetch("SELECT id, nom, delai FROM mark.resto_zone WHERE site_id = $1 ORDER BY ordre, id", e.monde.a)]


async def _dit(e, zone_id: int, moment: datetime) -> int:
    _geste(e.monde.c)
    return (await temps.annonce_pour(e.monde.c, e.monde.a, "livraison", moment, zone_id))["annonce"].minutes


# --------------------------------------------------------------------------- E5 : le chiffre de chaque zone de livraison (TA-13, V-5)


async def test_lm02_le_chiffre_de_zone_est_annonce_seul(essai_de):
    """LM-02 (V-5, règle 2 : remplace l'addition « zone + minutes de la zone + minutes du type + soir chargé ») : le délai dit d'une livraison est le chiffre
    de SA zone, seul ; une zone ne touche jamais une autre zone ni l'emporter."""
    e = await essai_de("casa-italia")
    senlis, chantilly = await _zones(e)
    assert (senlis["delai"], chantilly["delai"]) == (30, 50)
    midi = datetime(2026, 11, 12, 12, 0, tzinfo=PARIS)
    assert await _dit(e, chantilly["id"], midi) == 50
    assert await _dit(e, senlis["id"], midi) == 30
    _geste(e.monde.c)
    emporter = await temps.annonce_pour(e.monde.c, e.monde.a, "emporter", midi)
    assert "ajout_minutes" not in emporter, emporter


async def test_lm03_le_chiffre_de_zone_s_ecrit_par_la_couche_d_acces(essai_de):
    """LM-03 (TA-13, règle 2 : remplace l'écriture des minutes ajoutées de la zone) : le chiffre d'une zone s'écrit par la couche d'accès, borné comme le
    bouton du type (5 à 240, pas de 5), jamais sur la zone d'un autre établissement ; la puce du temps rend le chiffre de chaque zone et l'annonce le suit."""
    e = await essai_de("casa-italia")
    senlis, chantilly = await _zones(e)
    autre = await essai_de("kebab-demo")
    zone_d_un_autre = (await _zones(autre))[0]["id"]
    assert (await temps.ecrire_chiffre_de_la_zone(e.monde.c, e.monde.a, chantilly["id"], 80)).statut == "OK"
    assert (await temps.ecrire_chiffre_de_la_zone(e.monde.c, e.monde.a, chantilly["id"], 245)).statut == "ARGUMENT_INVALIDE"
    assert (await temps.ecrire_chiffre_de_la_zone(e.monde.c, e.monde.a, chantilly["id"], 82)).statut == "ARGUMENT_INVALIDE"
    assert (await temps.ecrire_chiffre_de_la_zone(e.monde.c, e.monde.a, zone_d_un_autre, 30)).statut == "INTROUVABLE"
    _geste(e.monde.c)
    puce = await temps.temps_par_type(e.monde.c, e.monde.a, datetime(2026, 11, 12, 12, 0, tzinfo=PARIS))
    par_zone = {z["zone_id"]: z for z in next(t for t in puce["types"] if t["type"] == "livraison")["par_zone"]}
    assert (par_zone[chantilly["id"]]["delai_zone"], par_zone[chantilly["id"]]["annonce"]["minutes"]) == (80, 80)
    assert (par_zone[senlis["id"]]["delai_zone"], par_zone[senlis["id"]]["annonce"]["minutes"]) == (30, 30)


# --------------------------------------------------------------------------- E6 : fin du service pour aujourd'hui


async def _vendredi_ouvert(e) -> None:
    """Le vendredi de 11 h à 23 h 30 dans les horaires, la fin de fond du vendredi à 22 h, pour l'emporter et la livraison."""
    await e.monde.c.execute("DELETE FROM mark.horaire WHERE site_id = $1 AND jour = 5", e.monde.a)
    await e.monde.c.execute("INSERT INTO mark.horaire (site_id, jour, ouverture, fermeture) VALUES ($1, 5, '11:00', '23:30')", e.monde.a)
    await e.monde.c.execute(
        "UPDATE mark.resto_reglage_type SET fin_par_jour = '{\"5\": \"22:00\"}' WHERE site_id = $1 AND type IN ('emporter', 'livraison')", e.monde.a
    )


async def _etat(e, type_: str, moment: datetime) -> dict:
    _geste(e.monde.c)
    return await carte.etat_combine(e.monde.c, e.monde.a, type_, moment)


async def test_lm04_fin_d_aujourd_hui_prime_et_s_efface_a_minuit(essai_de):
    """LM-04 (E6) : `fin_par_jour` du vendredi à 22 h, ce soir à 21 h 30 : une commande à 21 h 35 est refusée (`fin_du_jour`) ; le vendredi suivant,
    de nouveau 22 h (la fin d'aujourd'hui ne vaut que son jour de service, effacée seule à 06 h du lieu : lot 19 bis, K7)."""
    e = await essai_de("casa-italia")
    await _vendredi_ouvert(e)
    vendredi = datetime(2026, 11, 13, 21, 35, tzinfo=PARIS)
    assert (await _etat(e, "emporter", vendredi))["ouvert"] is True  # la règle de fond seule : 22 h
    await e.monde.c.execute(
        "UPDATE mark.resto_reglage_type SET fin_aujourd_hui_a = $2 WHERE site_id = $1 AND type = 'emporter'", e.monde.a, vendredi.replace(hour=21, minute=30)
    )
    refus = await _etat(e, "emporter", vendredi)
    assert (refus["ouvert"], refus["raison"]) == (False, "fin_du_jour"), refus
    assert (await _etat(e, "emporter", vendredi.replace(hour=21, minute=25)))["ouvert"] is True
    assert (await _etat(e, "livraison", vendredi))["ouvert"] is True  # par type : la livraison garde sa fin
    suivant = vendredi + timedelta(days=7)
    assert (await _etat(e, "emporter", suivant))["ouvert"] is True
    assert (await _etat(e, "emporter", suivant.replace(hour=22, minute=5)))["raison"] == "fin_du_jour"


async def test_lm05_le_plus_prudent_gagne(essai_de):
    """LM-05 (E6) : une fin d'aujourd'hui plus tard que la règle de fond ne la repousse pas (22 h reste) ; elle ferme avant les horaires ; en
    livraison, la raison est `livraison_terminee`."""
    e = await essai_de("casa-italia")
    await _vendredi_ouvert(e)
    vendredi = datetime(2026, 11, 13, 22, 5, tzinfo=PARIS)
    await e.monde.c.execute(
        "UPDATE mark.resto_reglage_type SET fin_aujourd_hui_a = $2 WHERE site_id = $1 AND type = 'emporter'", e.monde.a, vendredi.replace(hour=23, minute=0)
    )
    assert (await _etat(e, "emporter", vendredi))["raison"] == "fin_du_jour"
    await e.monde.c.execute("UPDATE mark.resto_reglage_type SET fin_par_jour = '{}' WHERE site_id = $1", e.monde.a)
    await e.monde.c.execute(
        "UPDATE mark.resto_reglage_type SET fin_aujourd_hui_a = $2 WHERE site_id = $1 AND type = 'livraison'", e.monde.a, vendredi.replace(hour=20, minute=0)
    )
    livraison = await _etat(e, "livraison", vendredi.replace(hour=20, minute=30))
    assert (livraison["ouvert"], livraison["raison"]) == (False, "livraison_terminee"), livraison  # avant la fermeture des horaires (23 h 30)


async def test_lm06_la_fin_d_aujourd_hui_s_ecrit_par_la_couche_d_acces(essai_de):
    """LM-06 (E6) : l'écriture pose l'heure ET le jour du lieu (celui de l'horloge de l'établissement) ; `None` la retire ; la puce la rend le jour même
    seulement ; jamais pour la réservation."""
    e = await essai_de("casa-italia")  # l'horloge des essais : jeudi 12 novembre, midi
    assert (await temps.ecrire_fin_d_aujourd_hui(e.monde.c, e.monde.a, "reservation", time(21, 0))).statut == "ARGUMENT_INVALIDE"
    r = await temps.ecrire_fin_d_aujourd_hui(e.monde.c, e.monde.a, "emporter", time(13, 0))
    assert r.statut == "OK" and r.faits["le"] == datetime(2026, 11, 12).date(), r
    assert (await _etat(e, "emporter", datetime(2026, 11, 12, 13, 5, tzinfo=PARIS)))["raison"] == "fin_du_jour"
    assert (await _etat(e, "emporter", datetime(2026, 11, 19, 13, 5, tzinfo=PARIS)))["raison"] != "fin_du_jour"  # le jeudi suivant : effacée
    _geste(e.monde.c)
    puce = await temps.temps_par_type(e.monde.c, e.monde.a, datetime(2026, 11, 12, 12, 0, tzinfo=PARIS))
    assert next(t for t in puce["types"] if t["type"] == "emporter")["fin_aujourd_hui"] == time(13, 0)
    assert (await temps.ecrire_fin_d_aujourd_hui(e.monde.c, e.monde.a, "emporter", None)).statut == "OK"
    assert (await _etat(e, "emporter", datetime(2026, 11, 12, 13, 5, tzinfo=PARIS)))["raison"] != "fin_du_jour"


# --------------------------------------------------------------------------- la migration


async def test_lm07_migration_045_montee_descente(base_prete):
    """LM-07 : la 045 monte, descend et remonte (deux fois, rejouable) ; une seule tête (la 045 n'est plus la dernière : les lots 15 et 16 ont posé la 046 et la 047).
    V-5 (règle 2, décor) : la 074 retire ces colonnes ; elles se voient donc à la 073 (la 074 descendue), plus en tête."""
    from api.db.bases_clients import connexion as schema

    async def presentes(c) -> list[bool]:
        return [bool(await c.fetchval("SELECT 1 FROM information_schema.columns WHERE table_schema='mark' AND table_name=$1 AND column_name=$2", t, col))
                for t, col in COLONNES_045]

    assert schema.version_attendue() >= 45
    c = await schema.connecter_proprietaire(base_prete)
    try:
        assert not any(await presentes(c))  # V-5 : retirées par la 074
        for _ in range(2):
            await descendre_jusqu_a(c, 74)
            assert all(await presentes(c))  # la 045 les porte jusqu'à la 073
            await descendre_jusqu_a(c, 45)
            assert not any(await presentes(c)) and 45 not in [r["version"] for r in await c.fetch("SELECT version FROM mark.schema_version")]
            assert 45 in await schema.appliquer_migrations(c)
            assert not any(await presentes(c))  # la 074 les retire de nouveau
    finally:
        await c.close()
