"""[.mark] Correctifs C2 (01/12), I2 de l'audit C2 : une zone sans délai (inconnu = ``NULL``, jamais 0) arrive au modèle avec la marque que l'heure donnée NE COMPTE PAS le trajet.

Avant : le délai inconnu était compté 0 en silence, et l'heure annoncée d'une livraison passait pour une heure d'arrivée ferme. Ce que ces tests prouvent : les FAITS remis au modèle (la lecture de
l'heure annoncée, la réponse d'une commande enregistrée) portent ``heure_sans_le_trajet`` pour une zone sans délai, ne le portent pas pour une zone qui a le sien, et ce fait a sa consigne.
"""

from __future__ import annotations

from zoneinfo import ZoneInfo

from api.db.bases_clients import horloge
from api.db.bases_clients import restauration_commande as RC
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


async def _lecture(commerce, zone_id: int):
    source = SourceClasseur(commerce.c, Lieu(commerce.base, commerce.a, 1), nom_prise="test", prise=PriseTest())
    with horloge.remplacer(commerce.base, JEUDI_MIDI):
        return await moteur.heure_annoncee(source, {"mode": "livraison", "zone": {"id": zone_id}, "lignes": []}, None)


async def test_la_lecture_de_l_heure_annoncee_dit_au_modele_que_le_trajet_n_y_est_pas_pour_une_zone_sans_delai(commerce):
    await commerce.c.execute("UPDATE mark.resto_zone SET delai = NULL WHERE id = $1", commerce.zones["Senlis"])
    r = await _lecture(commerce, commerce.zones["Senlis"])
    assert r.statut == "OK" and r.faits.get("heure_sans_le_trajet") is True, r
    assert len(consignes_des_faits([Resultat("OK", {"heure_sans_le_trajet": True}, "")])) == 1  # le fait a sa consigne : le modèle ne la dit pas comme une heure ferme


async def test_temoin_une_zone_avec_son_delai_ne_porte_pas_la_marque(commerce):
    r = await _lecture(commerce, commerce.zones["Proches"])
    assert r.statut == "OK" and "heure_sans_le_trajet" not in r.faits, r


async def test_la_commande_enregistree_porte_la_marque_pour_une_zone_sans_delai(commerce):
    await commerce.c.execute("UPDATE mark.resto_zone SET delai = NULL WHERE id = $1", commerce.zones["Senlis"])
    annonce = await annonce_pour(commerce.c, commerce.a, "livraison", JEUDI_MIDI, commerce.zones["Senlis"])
    r = RC._enregistree({"heure_annoncee": annonce["annonce"].prete}, annonce, "livraison", JEUDI_MIDI, ZoneInfo("Europe/Paris"))
    assert r.faits.get("heure_sans_le_trajet") is True, r.faits
    temoin = await annonce_pour(commerce.c, commerce.a, "livraison", JEUDI_MIDI, commerce.zones["Proches"])
    t = RC._enregistree({"heure_annoncee": temoin["annonce"].prete}, temoin, "livraison", JEUDI_MIDI, ZoneInfo("Europe/Paris"))
    assert "heure_sans_le_trajet" not in t.faits, t.faits
