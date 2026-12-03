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
