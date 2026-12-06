"""[.mark] Module Restauration, lot 6, étape 1 : l'heure annoncée (heure fixe, tranche, durée), la durée ajoutée par la puce, l'attente de capacité, l'état par type.

Calcul pur (``annonce_heure.py``, mécanisme commun) et vraie base (``restauration_temps.py``), carte de référence, heure fixée au jeudi 12 h.

| Test | Ce qu'il prouve |
|---|---|
| arrondi vers le haut | durée à la minute, heure fixe au multiple de 5, tranche alignée sur le quart : jamais une promesse plus tôt que le calcul |
| dite | « dans 30 minutes », « à 20 h 15 », « entre 20 h 15 et 20 h 30 » |
| capacité | un quart plein pousse au suivant ; sans capacité réglée aucune attente ; borné |
| le délai en entier | la livraison annonce le délai de SA zone, jamais « base + zone » (E-42) ; à emporter celui de son type |
| le chiffre seul | V-5 : rien ne s'ajoute au chiffre, quelle que soit l'heure ; une commande déjà annoncée garde son heure quand le bouton change (E-05) |
| trois formats | réglables par type, jusqu'à l'enregistrement : l'heure écrite et la phrase suivent |
| capacité par quart d'heure | le second du quart plein est annoncé au quart suivant |
| état par type | pause et reprise automatique, fin de service, zones annoncées, caisse qui porte l'état en lecture seule |
| la puce | le chiffre (TA-13), pause (absente, levée, durée, heure, fin de journée) ; refusée quand la caisse porte l'état ; bornes ; journalisée |
| fin du service | lue dans les horaires de l'établissement |
| cloisonnement | la zone d'un autre établissement n'est jamais utilisée ; la puce d'un établissement ne touche pas l'autre |
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from api.db.bases_clients import annonce_heure as ah
from api.db.bases_clients import horloge
from api.db.bases_clients.restauration_carte import etat_combine
from api.db.bases_clients.restauration_commande import enregistrer_commande
from api.db.bases_clients.restauration_temps import PAS_DE_CHANGEMENT, annonce_pour, creneau_complet, ecrire_temps, fin_du_service, temps_par_type
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401
from api.tests.mark.test_restauration_classeur_carte import JEUDI_MIDI
from api.tests.mark.test_restauration_classeur_commande import brouillon, commerce  # noqa: F401

PARIS = ZoneInfo("Europe/Paris")


# --------------------------------------------------------------------------- #
# Le calcul pur
# --------------------------------------------------------------------------- #


def test_une_duree_est_arrondie_a_la_minute_au_dessus_jamais_en_dessous():
    base = datetime(2026, 11, 12, 12, 0, 20, tzinfo=PARIS)
    a = ah.annoncer(base, 20, 0, 0, "duree")
    assert a.prete == datetime(2026, 11, 12, 12, 21, tzinfo=PARIS) and a.minutes == 21 and a.prete >= base + timedelta(minutes=20)


@pytest.mark.parametrize(
    "minute,attendue",
    [(0, 0), (1, 5), (4, 5), (5, 5), (6, 10), (58, 0)],
)
def test_une_heure_fixe_se_dit_au_multiple_de_cinq_au_dessus(minute, attendue):
    a = ah.annoncer(datetime(2026, 11, 12, 12, minute, tzinfo=PARIS), 0, 0, 0, "heure_fixe")
    assert a.prete.minute == attendue and a.prete >= datetime(2026, 11, 12, 12, minute, tzinfo=PARIS)


def test_une_tranche_tient_sur_un_quart_d_heure_aligne_et_ne_promet_pas_plus_tot():
    a = ah.annoncer(datetime(2026, 11, 12, 20, 0, tzinfo=PARIS), 7, 0, 0, "tranche")
    assert (a.debut, a.fin) == (datetime(2026, 11, 12, 20, 15, tzinfo=PARIS), datetime(2026, 11, 12, 20, 30, tzinfo=PARIS))
    assert a.debut >= datetime(2026, 11, 12, 20, 7, tzinfo=PARIS)
    assert ah.annoncer(datetime(2026, 11, 12, 20, 0, tzinfo=PARIS), 15, 0, 0, "tranche").debut == datetime(2026, 11, 12, 20, 15, tzinfo=PARIS)


def test_le_delai_la_duree_ajoutee_et_l_attente_s_additionnent_une_fois_chacun():
    a = ah.annoncer(datetime(2026, 11, 12, 12, 0, tzinfo=PARIS), 30, 10, 5, "duree")
    assert a.minutes == 45


def test_l_annonce_se_dit_en_francais():
    maintenant = datetime(2026, 11, 12, 20, 0, tzinfo=PARIS)
    assert ah.dite(ah.annoncer(maintenant, 30, 0, 0, "duree"), PARIS) == "dans trente minutes"
    assert ah.dite(ah.annoncer(maintenant, 1, 0, 0, "duree"), PARIS) == "dans une minute"
    assert ah.dite(ah.annoncer(maintenant, 75, 0, 0, "duree"), PARIS) == "dans une heure quinze"
    assert ah.dite(ah.annoncer(maintenant, 20, 0, 0, "heure_fixe"), PARIS) == "à vingt heures vingt"
    assert ah.dite(ah.annoncer(maintenant, 60, 0, 0, "heure_fixe"), PARIS) == "à vingt et une heures"
    assert ah.dite(ah.annoncer(maintenant, 10, 0, 0, "tranche"), PARIS) == "entre vingt heures quinze et vingt heures trente"
    # l'heure dite est celle du lieu, pas celle du serveur
    utc = ah.annoncer(datetime(2026, 11, 12, 19, 0, tzinfo=PARIS).astimezone(ZoneInfo("UTC")), 20, 0, 0, "heure_fixe")
    assert ah.dite(utc, PARIS) == "à dix-neuf heures vingt"


def test_un_format_inconnu_ou_un_instant_naif_est_refuse():
    with pytest.raises(ValueError):
        ah.annoncer(datetime(2026, 11, 12, 12, 0, tzinfo=PARIS), 0, 0, 0, "en_chantant")
    with pytest.raises(ValueError):
        ah.annoncer(datetime(2026, 11, 12, 12, 0), 0, 0, 0, "duree")


def test_attente_par_quart_un_quart_plein_pousse_au_suivant_sans_capacite_aucune_attente():
    prete = datetime(2026, 11, 12, 20, 7, tzinfo=PARIS)
    q = ah.quart_de(prete)
    assert q == datetime(2026, 11, 12, 20, 0, tzinfo=PARIS)
    assert ah.attente_par_quart(prete, {q: 1}, 1) == 8  # 20 h 07 -> 20 h 15
    assert ah.attente_par_quart(prete, {q: 1, q + timedelta(minutes=15): 1}, 1) == 23  # deux quarts pleins
    assert ah.attente_par_quart(prete, {q: 3}, 4) == 0  # il reste de la place
    assert ah.attente_par_quart(prete, {q: 99}, None) == 0 and ah.attente_par_quart(prete, {q: 99}, 0) == 0  # sans capacité réglée


def test_attente_par_quart_est_bornee():
    prete = datetime(2026, 11, 12, 20, 0, tzinfo=PARIS)
    tout_plein = {prete + timedelta(minutes=15 * i): 5 for i in range(40)}
    assert ah.attente_par_quart(prete, tout_plein, 5) == 15 * ah.QUARTS_MAX  # au-delà de quatre heures : on s'arrête là


# --------------------------------------------------------------------------- #
# En base : le délai en entier, le chiffre seul, les formats, la capacité
# --------------------------------------------------------------------------- #


async def _reglage(commerce, **colonnes):
    for type_, valeurs in colonnes.items():
        sets = ", ".join(f"{k} = ${i + 3}" for i, k in enumerate(valeurs))
        await commerce.c.execute(f"UPDATE mark.resto_reglage_type SET {sets} WHERE site_id = $1 AND type = $2", commerce.a, type_, *valeurs.values())


async def test_la_livraison_annonce_le_delai_de_sa_zone_en_entier_jamais_une_addition(commerce):
    await _reglage(commerce, livraison={"delai_annonce": None})
    a = await annonce_pour(commerce.c, commerce.a, "livraison", JEUDI_MIDI, commerce.zones["Senlis"])
    assert a["annonce"].minutes == 30 and a["delai_minutes"] == 30 and "ajout_minutes" not in a  # V-5 (règle 2) : plus de durée ajoutée du tout
    proches = await annonce_pour(commerce.c, commerce.a, "livraison", JEUDI_MIDI, commerce.zones["Proches"])
    assert proches["annonce"].minutes == 40
    emporter = await annonce_pour(commerce.c, commerce.a, "emporter", JEUDI_MIDI)
    assert emporter["annonce"].minutes == 20  # le délai de SON type, pas celui d'une zone


async def test_rien_ne_s_ajoute_au_chiffre_de_la_zone_quelle_que_soit_l_heure(commerce):
    # V-5 (Evan, 02/12 ; fiche du temps d'attente, TA-3) : la durée ajoutée par-dessus le délai et son « jusqu'à » sont retirés (règle 2, attendu supprimé
    # avec sa règle). Vérification de remplacement : le chiffre de la zone est annoncé seul, à midi comme une heure plus tard.
    a = await annonce_pour(commerce.c, commerce.a, "livraison", JEUDI_MIDI, commerce.zones["Senlis"])
    assert (a["annonce"].minutes, a["delai_minutes"]) == (30, 30)
    apres = JEUDI_MIDI + timedelta(hours=1, minutes=1)
    with horloge.remplacer(commerce.base, apres):
        a = await annonce_pour(commerce.c, commerce.a, "livraison", apres, commerce.zones["Senlis"])
    assert (a["annonce"].minutes, a["delai_minutes"]) == (30, 30)


async def test_une_commande_deja_annoncee_garde_son_heure_quand_la_puce_change(commerce):
    premiere = await enregistrer_commande(commerce.c, commerce.a, brouillon(), "relu-1")
    assert premiere.faits["heure_annoncee"] == JEUDI_MIDI + timedelta(minutes=20)
    assert (await ecrire_temps(commerce.c, commerce.a, "emporter", 35)).statut == "OK"  # décor (TA-13) : le bouton pose le chiffre 35 (avant : + 15)
    seconde = await enregistrer_commande(commerce.c, commerce.a, brouillon(appel_id="appel-2"), "relu-2")
    assert seconde.faits["heure_annoncee"] == JEUDI_MIDI + timedelta(minutes=35)  # le nouveau chiffre : effet au changement seulement
    ecrite = await commerce.c.fetchval("SELECT heure_annoncee FROM mark.resto_commande WHERE numero = $1::uuid", premiere.faits["numero"])
    assert ecrite == JEUDI_MIDI + timedelta(minutes=20)


@pytest.mark.parametrize("format_", ["duree", "heure_fixe", "tranche"])
async def test_le_format_regle_ne_change_plus_l_heure_dite(commerce, format_):
    """Règle 2, TA-6 et TA-9 (D5 d'Evan, fiche du temps d'attente) : le format réglé (durée, heure fixe, tranche) ne vaut plus pour la voix ni pour l'heure écrite : une seule
    forme, le chiffre et l'heure arrondie à 5 (avant : « dans vingt-deux minutes », « à douze heures vingt-cinq », « entre douze heures trente et … »). Vérification de
    remplacement : ``moteur_trois/test_ta2_faits_du_delai.py::test_enregistree``."""
    await _reglage(commerce, emporter={"delai_annonce": 35, "annonce": format_})
    r = await enregistrer_commande(commerce.c, commerce.a, brouillon(), "relu-1")
    assert r.statut == "ENREGISTREE"
    # décision R-EV7 (99-a-valider, migration 077) : la base refuse un délai hors règle (5 à 240 par pas de 5) ; le chiffre de ce test passe de 22 à 35 (avant : 12 h 22 arrondie à 12 h 25) ;
    # vérification de remplacement : ``moteur_trois/test_l4_faibles_b_contrainte_delais.py`` (la base refuse 22 et 33)
    attendue = JEUDI_MIDI + timedelta(minutes=35)
    assert r.faits["heure_annoncee"] == attendue and (r.faits["delai_minutes"], r.faits["delai_renseigne"]) == (35, True)
    assert (r.suggestion, r.faits["mode"], r.faits["quand_dit"]) == ("", "emporter", "douze heures trente-cinq")
    assert await commerce.c.fetchval("SELECT heure_annoncee FROM mark.resto_commande WHERE numero = $1::uuid", r.faits["numero"]) == attendue


async def test_la_capacite_n_est_plus_ajoutee_a_l_annonce_en_manuel(commerce):
    """Règle 2, TA-3 et D6 d'Evan (l'attente de capacité appartient au mode automatique ; fiche du temps d'attente, T6) : la règle « le second d'un quart plein est annoncé au
    quart suivant » est retirée avec sa règle ; les trois commandes sont annoncées au chiffre (12 h 20). Vérification de remplacement :
    ``moteur_trois/test_ta2_annonce_manuelle.py::test_capacite_hors_annonce``."""
    await _reglage(commerce, emporter={"capacite_quart_heure": 1, "annonce": "heure_fixe", "delai_annonce": 20})
    for i in range(3):
        r = await enregistrer_commande(commerce.c, commerce.a, brouillon(appel_id=f"appel-{i}"), f"relu-{i}")
        assert r.faits["heure_annoncee"] == JEUDI_MIDI + timedelta(minutes=20), r.faits


async def test_une_commande_annulee_ne_compte_plus_dans_la_capacite(commerce):
    """Faible du lot 4 (rendu de L4-5) : depuis TA-3 et D6 d'Evan (l'attente de capacité hors de l'annonce en manuel), l'heure de ``b`` égale celle de ``a`` même si
    l'annulée comptait encore : le test ne prouvait plus rien. Vérification de remplacement (règle 2) : la capacité se compte encore là où elle vit, au créneau voulu
    (``creneau_complet``) : ``a`` remplit le quart, son annulation le libère ; et l'heure annoncée de ``b`` reste au chiffre (D6)."""
    await _reglage(commerce, emporter={"capacite_quart_heure": 1, "annonce": "heure_fixe"})
    a = await enregistrer_commande(commerce.c, commerce.a, brouillon(), "relu-1")
    heure = a.faits["heure_annoncee"]
    assert await creneau_complet(commerce.c, commerce.a, "emporter", heure) == heure + timedelta(minutes=10), "décor : a remplit le quart de 12 h 15"
    await commerce.c.execute("UPDATE mark.resto_commande SET statut = 'annulee' WHERE numero = $1::uuid", a.faits["numero"])
    assert await creneau_complet(commerce.c, commerce.a, "emporter", heure) is None  # l'annulée ne compte plus
    b = await enregistrer_commande(commerce.c, commerce.a, brouillon(appel_id="appel-2"), "relu-2")
    assert b.faits["heure_annoncee"] == a.faits["heure_annoncee"]


async def test_la_capacite_d_un_type_ne_compte_pas_les_commandes_d_un_autre(commerce):
    await _reglage(commerce, emporter={"capacite_quart_heure": 1, "annonce": "heure_fixe"})
    liv = await enregistrer_commande(
        commerce.c, commerce.a, brouillon(mode="livraison", zone_id=commerce.zones["Senlis"], adresse={"voie": "1 rue X"}, lignes=[{"code_caisse": "PIZ-MARGHERITA-NORMALE", "quantite": 3}],
                                          paiement={"moyens": [{"moyen": "carte", "montant": 3270}]}), "relu-1",
    )
    assert liv.statut == "ENREGISTREE", liv  # la livraison occupe le quart de 12 h 30 (zone de 30 minutes), pas celui de l'emporter
    # Faible du lot 4 (rendu de L4-5) : depuis TA-3 et D6 d'Evan, l'heure de l'emporter ne lit plus la capacité : l'attendu ci-dessous passait sans rien prouver.
    # Vérification de remplacement (règle 2) : au créneau voulu (``creneau_complet``, qui compte encore la capacité), la livraison ne remplit pas le quart de
    # l'emporter ; témoin : la même commande, du type de l'emporter, le remplit (seul le type change).
    heure = liv.faits["heure_annoncee"]
    assert await creneau_complet(commerce.c, commerce.a, "emporter", heure) is None
    emporter = await enregistrer_commande(commerce.c, commerce.a, brouillon(appel_id="appel-9"), "relu-2")
    assert emporter.faits["heure_annoncee"] == JEUDI_MIDI + timedelta(minutes=20)
    await commerce.c.execute("UPDATE mark.resto_commande SET mode = 'emporter' WHERE numero = $1::uuid", liv.faits["numero"])
    assert await creneau_complet(commerce.c, commerce.a, "emporter", heure) is not None


# --------------------------------------------------------------------------- #
# L'état par type
# --------------------------------------------------------------------------- #


async def test_l_etat_par_type_rend_les_annonces_par_zone_et_les_types_dans_l_ordre(commerce):
    etat = await temps_par_type(commerce.c, commerce.a)
    assert [t["type"] for t in etat["types"]] == ["emporter", "livraison", "sur_place", "reservation"]
    emporter, livraison, _, reservation = etat["types"]
    assert emporter["ouvert"] and emporter["annonce"]["phrase"] == "à douze heures vingt" and emporter["delai_minutes"] == 20  # règle 2, TA-6 et TA-14 (D5) : la puce montre l'annonce que l'agent dit (P13), plus le format réglé ; vérification de remplacement : ``moteur_trois/test_ta2_annonce_manuelle.py::test_chiffre_seul``
    assert [(z["nom"], z["delai_zone"], z["annonce"]["minutes"]) for z in livraison["par_zone"]] == [("Senlis", 30, 30), ("Proches", 40, 40)]
    assert reservation["annonce"] is None and reservation["par_zone"] == []
    assert (etat["lecture_seule"], etat["source_de_l_etat"], etat["etat_caisse"]) == (False, "portail", None)


async def test_la_pause_d_un_type_ferme_ce_type_et_reprend_toute_seule(commerce):
    await ecrire_temps(commerce.c, commerce.a, "livraison", pause={"minutes": 30})  # décor (TA-13) : la pause seule
    etat = await temps_par_type(commerce.c, commerce.a)
    liv = next(t for t in etat["types"] if t["type"] == "livraison")
    assert liv["ouvert"] is False and liv["raison"] == "pause_type" and liv["pause_jusqu_a"] == JEUDI_MIDI + timedelta(minutes=30)
    assert next(t for t in etat["types"] if t["type"] == "emporter")["ouvert"] is True  # par type : l'emporter reste ouvert
    plus_tard = JEUDI_MIDI + timedelta(minutes=31)
    with horloge.remplacer(commerce.base, plus_tard):
        assert (await etat_combine(commerce.c, commerce.a, "livraison", plus_tard))["ouvert"] is True  # retour automatique


async def test_la_caisse_qui_porte_l_etat_le_rend_en_lecture_seule(commerce):
    await commerce.c.execute("INSERT INTO mark.resto_etat_caisse (site_id, mode, minutes_en_plus, temps_preparation, source) VALUES ($1, 'deborde', 10, 25, 'caisse')", commerce.a)
    etat = await temps_par_type(commerce.c, commerce.a)
    assert etat["lecture_seule"] is True and etat["source_de_l_etat"] == "caisse"
    assert etat["etat_caisse"]["mode"] == "deborde" and etat["etat_caisse"]["minutes_en_plus"] == 10
    emporter = etat["types"][0]
    assert emporter["delai_minutes"] == 25 + 10 - 0 and emporter["annonce"]["minutes"] == 35  # la caisse prime : son temps et son débordement


# --------------------------------------------------------------------------- #
# La puce
# --------------------------------------------------------------------------- #


async def test_la_puce_pose_le_chiffre_et_le_remplace(commerce):
    # TA-13 et V-5 (fiche du temps d'attente, lot TA-3) : attendu changé par décision (règle 2). La durée ajoutée, son « jusqu'à » et sa remise à zéro
    # sont retirés ; vérification de remplacement : la puce pose LE CHIFFRE (``delai_annonce``) et le suivant le remplace.
    r = await ecrire_temps(commerce.c, commerce.a, "emporter", 15)
    assert r.statut == "OK" and (r.faits["minutes"], r.faits["pause_changee"]) == (15, False)
    assert await commerce.c.fetchval("SELECT delai_annonce FROM mark.resto_reglage_type WHERE site_id = $1 AND type = 'emporter'", commerce.a) == 15
    assert (await ecrire_temps(commerce.c, commerce.a, "emporter", 20)).statut == "OK"
    assert await commerce.c.fetchval("SELECT delai_annonce FROM mark.resto_reglage_type WHERE site_id = $1 AND type = 'emporter'", commerce.a) == 20


async def test_la_puce_cree_la_ligne_d_un_type_qui_n_en_a_pas(commerce):
    assert await commerce.c.fetchval("SELECT count(*) FROM mark.resto_reglage_type WHERE site_id = $1 AND type = 'sur_place'", commerce.a) == 0
    assert (await ecrire_temps(commerce.c, commerce.a, "sur_place", 5)).statut == "OK"
    # TA-13 (règle 2) : la ligne créée porte le chiffre (avant : la durée ajoutée)
    assert await commerce.c.fetchval("SELECT delai_annonce FROM mark.resto_reglage_type WHERE site_id = $1 AND type = 'sur_place'", commerce.a) == 5


async def test_la_pause_absente_n_est_pas_touchee_levee_ou_posee(commerce):
    # décor (TA-13) : le chiffre est celui d'un type au chiffre (l'emporter) ; la livraison porte le sien par zone
    await ecrire_temps(commerce.c, commerce.a, "emporter", pause={"jusqu_a": JEUDI_MIDI + timedelta(hours=1)})
    assert (await ecrire_temps(commerce.c, commerce.a, "emporter", 5)).faits["pause_changee"] is False  # pause absente : intacte
    ligne = await commerce.c.fetchval("SELECT pause_jusqu_a FROM mark.resto_reglage_type WHERE site_id = $1 AND type = 'emporter'", commerce.a)
    assert ligne == JEUDI_MIDI + timedelta(hours=1)
    await ecrire_temps(commerce.c, commerce.a, "emporter", 5, pause=None)  # levée
    assert await commerce.c.fetchval("SELECT pause_jusqu_a FROM mark.resto_reglage_type WHERE site_id = $1 AND type = 'emporter'", commerce.a) is None
    await ecrire_temps(commerce.c, commerce.a, "emporter", 5, pause={})  # sans heure : jusqu'à la fin de la journée, jamais plus d'un jour
    fin_de_journee = await commerce.c.fetchval("SELECT pause_jusqu_a FROM mark.resto_reglage_type WHERE site_id = $1 AND type = 'emporter'", commerce.a)
    assert fin_de_journee == datetime(2026, 11, 13, 0, 0, tzinfo=PARIS)
    _ = PAS_DE_CHANGEMENT


async def test_la_puce_est_refusee_quand_la_caisse_porte_l_etat_et_ne_change_rien(commerce):
    # Décision du coordinateur (04/12 13 h 55, TA-4 ; règle 2, décor) : le chiffre n'est refusé que si la caisse porte son temps de préparation
    await commerce.c.execute("INSERT INTO mark.resto_etat_caisse (site_id, mode, temps_preparation, source) VALUES ($1, 'normal', 25, 'caisse')", commerce.a)
    r = await ecrire_temps(commerce.c, commerce.a, "emporter", 15)
    assert r.statut == "REFUSEE" and r.faits["detail"] == "caisse_maitre" and "caisse" in r.suggestion
    # décor (TA-13) : la colonne du chiffre ; celui de la carte de référence (20) n'a pas bougé
    assert await commerce.c.fetchval("SELECT delai_annonce FROM mark.resto_reglage_type WHERE site_id = $1 AND type = 'emporter'", commerce.a) == 20


@pytest.mark.parametrize(
    "type_,minutes,kw",
    [
        # TA-13 (règle 2) : les bornes du chiffre (5 à 240, pas de 5) remplacent celles de la durée ajoutée ; son « jusqu'à » est retiré (V-5)
        ("sur_la_lune", 5, {}),
        ("emporter", -5, {}),
        ("emporter", 3, {}),
        ("emporter", 27, {}),
        ("emporter", 245, {}),
        ("emporter", True, {}),
        ("emporter", None, {}),
        ("reservation", 5, {}),
        ("livraison", 5, {}),
        ("emporter", 5, {"pause": {"minutes": 0}}),
        ("emporter", 5, {"pause": {"minutes": 99999}}),
        ("emporter", 5, {"pause": {"jusqu_a": JEUDI_MIDI - timedelta(minutes=5)}}),
        ("emporter", 5, {"pause": "oui"}),
    ],
)
async def test_la_puce_refuse_ce_qui_n_a_pas_de_sens_et_n_ecrit_rien(commerce, type_, minutes, kw):
    avant = await commerce.c.fetchval("SELECT count(*) FROM mark.resto_journal WHERE site_id = $1", commerce.a)
    r = await ecrire_temps(commerce.c, commerce.a, type_, minutes, **kw)
    assert r.statut == "ARGUMENT_INVALIDE"
    assert await commerce.c.fetchval("SELECT count(*) FROM mark.resto_journal WHERE site_id = $1", commerce.a) == avant


async def test_un_reglage_de_la_puce_est_journalise_avec_sa_source_et_son_auteur(commerce):
    await ecrire_temps(commerce.c, commerce.a, "emporter", 15, source="portail")
    j = await commerce.c.fetchrow(
        "SELECT source, auteur FROM mark.resto_journal WHERE site_id = $1 AND objet = 'resto_reglage_type' ORDER BY id DESC LIMIT 1", commerce.a
    )
    assert (j["source"], j["auteur"]) == ("portail", "puce:portail")


# --------------------------------------------------------------------------- #
# Fin du service, cloisonnement
# --------------------------------------------------------------------------- #


async def test_la_fin_du_service_est_lue_dans_les_horaires(commerce):
    assert await fin_du_service(commerce.c, commerce.a, JEUDI_MIDI) == datetime(2026, 11, 12, 14, 0, tzinfo=PARIS)  # la plage du midi en cours
    assert await fin_du_service(commerce.c, commerce.a, datetime(2026, 11, 12, 15, 0, tzinfo=PARIS)) == datetime(2026, 11, 12, 22, 30, tzinfo=PARIS)
    assert await fin_du_service(commerce.c, commerce.a, datetime(2026, 11, 12, 23, 0, tzinfo=PARIS)) == datetime(2026, 11, 13, 0, 0, tzinfo=PARIS)
    assert await fin_du_service(commerce.c, commerce.b, JEUDI_MIDI) == datetime(2026, 11, 13, 0, 0, tzinfo=PARIS)  # B n'a pas d'horaires


async def test_la_zone_d_un_autre_etablissement_n_est_jamais_utilisee_et_la_puce_de_l_un_ne_touche_pas_l_autre(commerce):
    with pytest.raises(LookupError):
        await annonce_pour(commerce.c, commerce.a, "livraison", JEUDI_MIDI, commerce.zone_b)
    await ecrire_temps(commerce.c, commerce.a, "emporter", 30)
    # décor (TA-13, règle 2) : le chiffre posé chez A ; celui de B ne bouge pas (la durée ajoutée n'existe plus, V-5)
    assert await commerce.c.fetchval("SELECT count(*) FROM mark.resto_reglage_type WHERE site_id = $1 AND delai_annonce = 30", commerce.b) == 0
    etat_b = await temps_par_type(commerce.c, commerce.b)
    assert next(t for t in etat_b["types"] if t["type"] == "emporter")["delai_minutes"] is None  # B n'a pas de chiffre (TA-8, jamais 0)
