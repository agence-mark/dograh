"""[.mark] Clôture du moteur, lot 3, DC-1 / RE-1 (INV-6, principe P8 « vide = inconnu, jamais 0 ») : les frais de livraison, le minimum de commande et le temps de préparation non saisis
sont INCONNUS. L'agent ne dit jamais « gratuit » ni « pas de minimum » pour un vide : le code pose le fait « inconnu » et le modèle dit que les frais seront confirmés ;
un vide n'empêche pas d'enregistrer la commande ; un vrai 0 saisi reste un vrai 0 (gratuit).
"""

from __future__ import annotations

from api.db.bases_clients import horloge
from api.db.bases_clients.restauration_temps import annonce_pour
from api.services.commande import moteur
from api.services.commande.porte import consignes_des_faits
from api.services.commande.resultat import Resultat
from api.services.restauration.appel_et_memoire.appel import Lieu
from api.services.restauration.caisse.prises.prise_essai import PriseTest
from api.services.restauration.source_commande import SourceClasseur
from api.tests.mark import test_base_client as BASE
from api.tests.mark import test_restauration_classeur_commande as CLASSEUR
from api.tests.mark.test_restauration_classeur_carte import JEUDI_MIDI

base_essai, base_prete, commerce = BASE.base_essai, BASE.base_prete, CLASSEUR.commerce


def _paiement(montant: int) -> dict:
    return {"moyens": [{"moyen": "carte", "montant": montant}]}


async def test_des_frais_et_un_minimum_non_saisis_sont_vides_en_base_pas_zero(commerce):
    z = await commerce.c.fetchrow("INSERT INTO mark.resto_zone (site_id, nom, forme, communes) VALUES ($1, 'Vide', 'communes', '{z}') RETURNING frais, minimum, delai", commerce.a)
    assert (z["frais"], z["minimum"], z["delai"]) == (None, None, None), dict(z)


async def test_des_frais_vides_n_empechent_pas_la_commande_et_le_modele_est_prevenu(commerce):
    await commerce.c.execute("UPDATE mark.resto_zone SET frais = NULL, minimum = NULL WHERE id = $1", commerce.zones["Senlis"])
    b = CLASSEUR.brouillon(mode="livraison", adresse={"commune": "Senlis"}, zone_id=commerce.zones["Senlis"], paiement=_paiement(2380))
    r = await CLASSEUR.enregistrer(commerce, b)
    assert r.statut == "ENREGISTREE", r  # un vide n'empêche pas d'enregistrer (DC-1) : ni les frais, ni le minimum
    assert r.faits.get("frais_inconnus") is True, r.faits
    assert len(consignes_des_faits([Resultat("OK", {"frais_inconnus": True}, "")])) == 1  # le fait a sa consigne : « les frais seront confirmés », jamais « gratuit »


async def test_temoin_un_vrai_zero_saisi_reste_gratuit(commerce):
    b = CLASSEUR.brouillon(mode="livraison", adresse={"commune": "Senlis"}, zone_id=commerce.zones["Proches"], paiement=_paiement(2380))
    r = await CLASSEUR.enregistrer(commerce, b)  # Proches : frais saisis à 0
    assert r.statut == "ENREGISTREE" and r.faits["total"] == 2380, r
    assert "frais_inconnus" not in r.faits, r.faits


async def _lecture(commerce, mode: str = "emporter"):
    source = SourceClasseur(commerce.c, Lieu(commerce.base, commerce.a, 1), nom_prise="test", prise=PriseTest())
    with horloge.remplacer(commerce.base, JEUDI_MIDI):
        return await moteur.heure_annoncee(source, {"mode": mode, "lignes": []}, None)


async def test_un_delai_de_retrait_vide_est_un_fait_inconnu_pas_zero_minute(commerce):
    await commerce.c.execute("UPDATE mark.resto_reglage_type SET delai_annonce = NULL WHERE site_id = $1 AND type = 'emporter'", commerce.a)
    annonce = await annonce_pour(commerce.c, commerce.a, "emporter", JEUDI_MIDI)
    assert annonce["delai_type_inconnu"] is True, annonce
    r = await _lecture(commerce)
    assert r.statut == "OK" and r.faits.get("heure_sans_le_delai") is True, r
    assert len(consignes_des_faits([Resultat("OK", {"heure_sans_le_delai": True}, "")])) == 1


async def test_temoin_un_delai_de_retrait_saisi_ne_porte_pas_la_marque(commerce):
    r = await _lecture(commerce)  # la base d'essai : emporter à 20 minutes
    assert r.statut == "OK" and "heure_sans_le_delai" not in r.faits, r


# --------------------------------------------------------------------------- #
# DC-1, suite (coordinateur, 03/12 02 h 02) : une commande à frais inconnus le GARDE écrit, et le ticket comme la caisse disent « à confirmer », jamais « 0 € »
# --------------------------------------------------------------------------- #

from api.db.bases_clients.restauration_commande import commande_complete, reecrire_la_commande  # noqa: E402
from api.services.restauration.caisse.prises import hubrise_traduction as ht  # noqa: E402
from api.services.restauration.caisse.prises import ticket as T  # noqa: E402

_TICKET = {"numero": "11111111-2222-3333-4444-555555555555", "numero_court": "L12", "mode": "livraison", "heure_annoncee": None, "total": 1250,
           "client": {"telephone": "+33611111111", "prenom": "Léa"}, "lignes": [{"nom": "Regina", "quantite": 1}], "adresse": {"voie": "1 rue X", "commune": "Senlis"}}


def test_le_ticket_d_une_livraison_a_frais_inconnus_dit_a_confirmer_et_un_total_hors_frais():
    """Client « Une regina en livraison. » (frais de la zone non saisis) : le ticket dit « Frais de livraison : à confirmer », le total dit qu'il est hors frais."""
    lignes = T.lignes_du_ticket({**_TICKET, "frais": 0, "frais_inconnus": True})
    assert ("texte", "Frais de livraison : à confirmer") in lignes, lignes
    total = next(texte for style, texte in lignes if style == "total")
    assert "hors frais de livraison" in total.lower() and "12,50 €" in total, total
    assert not any("0,00 €" in texte for _, texte in lignes), lignes  # jamais « 0 € » de frais
    assert "à confirmer" in T.en_texte(lignes).decode() and "à confirmer" in T.en_markup(lignes).decode()


def test_temoin_des_frais_saisis_a_3_euros_s_impriment_comme_avant():
    lignes = T.lignes_du_ticket({**_TICKET, "frais": 300, "total": 1550})
    assert ("texte", "Livraison : 3,00 €") in lignes and ("total", "TOTAL 15,50 €") in lignes, lignes
    assert not any("à confirmer" in texte or "hors frais" in texte.lower() for _, texte in lignes)


def test_temoin_des_frais_saisis_a_0_ne_disent_ni_a_confirmer_ni_hors_frais():
    lignes = T.lignes_du_ticket({**_TICKET, "frais": 0})  # un vrai 0 : le ticket d'avant n'a aucune ligne de frais, il reste ainsi
    assert ("total", "TOTAL 12,50 €") in lignes, lignes
    assert not any("livraison :" in texte.lower() or "à confirmer" in texte for _, texte in lignes), lignes


def test_la_caisse_hubrise_recoit_a_confirmer_et_aucun_frais_a_zero():
    corps = ht.commande_vers_hubrise({**_TICKET, "frais": 0, "frais_inconnus": True, "paiement": {}, "remises": [], "lignes": [
        {"nom": "Regina", "code_caisse": "R", "prix_unitaire": 1250, "quantite": 1}]})
    assert "charges" not in corps, corps
    assert "Frais de livraison : à confirmer" in corps["customer"]["delivery_notes"], corps


async def _colonne(commerce, numero: str):
    return await commerce.c.fetchval("SELECT frais_inconnus FROM mark.resto_commande WHERE numero = $1", __import__("uuid").UUID(numero))


async def test_une_commande_a_frais_inconnus_l_ecrit_a_l_enregistrement_et_la_commande_complete_le_rend(commerce):
    await commerce.c.execute("UPDATE mark.resto_zone SET frais = NULL, minimum = NULL WHERE id = $1", commerce.zones["Senlis"])
    r = await CLASSEUR.enregistrer(commerce, CLASSEUR.brouillon(mode="livraison", adresse={"commune": "Senlis"}, zone_id=commerce.zones["Senlis"], paiement=_paiement(2380)))
    assert r.statut == "ENREGISTREE", r
    assert await _colonne(commerce, r.faits["numero"]) is True
    complete = await commande_complete(commerce.c, commerce.a, r.faits["numero"])
    assert complete["frais_inconnus"] is True and complete["frais"] == 0, complete
    assert ("texte", "Frais de livraison : à confirmer") in T.lignes_du_ticket(complete)


async def test_temoin_une_commande_a_frais_saisis_ou_a_emporter_n_a_pas_la_marque(commerce):
    r = await CLASSEUR.enregistrer(commerce, CLASSEUR.brouillon(mode="livraison", adresse={"commune": "Senlis"}, zone_id=commerce.zones["Proches"], paiement=_paiement(2380)))
    assert await _colonne(commerce, r.faits["numero"]) is False  # frais saisis à 0
    e = await CLASSEUR.enregistrer(commerce, CLASSEUR.brouillon(appel_id="appel-2", client={"telephone": "+33600000002", "prenom": "Bob"}))
    assert await _colonne(commerce, e.faits["numero"]) is False


async def test_la_reecriture_met_la_marque_a_jour_dans_les_deux_sens(commerce):
    await commerce.c.execute("UPDATE mark.resto_zone SET frais = NULL, minimum = NULL WHERE id = $1", commerce.zones["Senlis"])
    r = await CLASSEUR.enregistrer(commerce, CLASSEUR.brouillon(mode="livraison", adresse={"commune": "Senlis"}, zone_id=commerce.zones["Proches"], paiement=_paiement(2380)))
    numero = r.faits["numero"]
    assert await commerce.c.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1", __import__("uuid").UUID(numero)) == "retenue"
    assert await _colonne(commerce, numero) is False
    vers_inconnus = CLASSEUR.brouillon(mode="livraison", adresse={"commune": "Senlis"}, zone_id=commerce.zones["Senlis"], paiement=_paiement(2380))
    assert (await reecrire_la_commande(commerce.c, commerce.a, numero, vers_inconnus, "relu-2")).statut == "ENREGISTREE"
    assert await _colonne(commerce, numero) is True
    vers_saisis = CLASSEUR.brouillon(mode="livraison", adresse={"commune": "Senlis"}, zone_id=commerce.zones["Proches"], paiement=_paiement(2380))
    assert (await reecrire_la_commande(commerce.c, commerce.a, numero, vers_saisis, "relu-3")).statut == "ENREGISTREE"
    assert await _colonne(commerce, numero) is False
