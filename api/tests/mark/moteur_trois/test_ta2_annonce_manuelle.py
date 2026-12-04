"""[.mark] Lot 4, L4-5 (fiche « temps d'attente et conseil », lot TA-2, exigences T6 à T10 et T14) : le chiffre manuel, seul, est l'attente annoncée.

D2 et D5 (Evan), V-5 (Evan, 02/12) : le chiffre du bouton (emporter : ``resto_reglage_type.delai_annonce`` ; livraison : ``resto_zone.delai`` de la zone) EST
l'attente ; rien ne s'y ajoute (ni la capacité par quart d'heure, qui appartient au mode automatique, D6). TA-8 et V-6 : un chiffre vide n'est jamais 0 :
``annonce_pour`` rend une annonce ``None`` et ``delai_renseigne`` faux ; la lecture du délai rend ``LU`` avec la consigne ``CONSIGNE_DELAI_INCONNU``, aucune
heure ni durée. TA-4 : la caisse qui porte ``temps_preparation`` fait le chiffre de l'emporter, plus ses minutes quand elle se dit débordée.

| Exigence | Test |
|---|---|
| T6 | ``test_capacite_hors_annonce`` |
| T7 | ``test_chiffre_seul`` |
| T8 | ``test_sans_chiffre_emporter`` |
| T9 | ``test_sans_chiffre_zone`` |
| T10 | ``test_zone_d_un_autre`` |
| T14 | ``test_caisse_maitre`` |
"""

from __future__ import annotations

from datetime import timedelta

import pytest

from api.db.bases_clients import horloge
from api.db.bases_clients.restauration_temps import annonce_pour
from api.services.actions_communes import phrases_d_information as INFO
from api.services.commande.lire import lire
from api.services.commande import panier as P
from api.services.restauration.appel_et_memoire.appel import Lieu
from api.services.restauration.caisse.prises.prise_essai import PriseTest
from api.services.restauration.source_commande import SourceClasseur
from api.tests.mark import test_base_client as BASE
from api.tests.mark import test_restauration_classeur_commande as CLASSEUR
from api.tests.mark.test_restauration_classeur_carte import JEUDI_MIDI

base_essai, base_prete, commerce = BASE.base_essai, BASE.base_prete, CLASSEUR.commerce


async def _lire_le_delai(commerce, mode: str, zone_id: int | None = None) -> dict:
    """``lire`` sujet ``delai``, la vraie lecture du moteur sur la vraie source (chemin 2 de la fiche)."""
    source = SourceClasseur(commerce.c, Lieu(commerce.base, commerce.a, 1), nom_prise="test", prise=PriseTest())
    p = {**P.nouveau(), "mode": mode, **({"zone": {"id": zone_id}} if zone_id else {})}
    with horloge.remplacer(commerce.base, JEUDI_MIDI):
        return await lire(source, p, None, {"sujet": "delai"})


def _au_multiple_de_5(instant):
    """D5 : la minute pleine arrondie au multiple de 5 au-dessus (le calcul du test, écrit à la main)."""
    reste = instant.minute % 5
    return instant + timedelta(minutes=(5 - reste) % 5)


async def test_capacite_hors_annonce(commerce):
    """T6 (TA-3, D6) : capacité 1 par quart d'heure, le quart de 12 h 15 déjà plein : l'heure annoncée reste celle du chiffre (12 h 20), jamais repoussée au quart suivant."""
    r = await CLASSEUR.enregistrer(commerce)  # une commande à emporter annoncée 12 h 20 (le chiffre 20) : le quart de 12 h 15 a une commande
    assert r.statut == "ENREGISTREE" and r.faits["heure_annoncee"] == JEUDI_MIDI + timedelta(minutes=20), r
    await commerce.c.execute("UPDATE mark.resto_reglage_type SET capacite_quart_heure = 1 WHERE site_id = $1 AND type = 'emporter'", commerce.a)
    a = await annonce_pour(commerce.c, commerce.a, "emporter", JEUDI_MIDI)
    assert a["annonce"].prete == JEUDI_MIDI + timedelta(minutes=20), a  # avant : 12 h 30 (l'attente de capacité ajoutée en manuel)
    assert a["delai_minutes"] == 20, a


@pytest.mark.parametrize("decalage", [timedelta(0), timedelta(hours=7, minutes=3), timedelta(days=2, hours=8)])
async def test_chiffre_seul(commerce, decalage):
    """T7 (V-5, D2) : emporter 30 → ``delai_minutes`` 30 ; zone à 40 → 40 ; à midi, le soir, un autre jour : le chiffre seul, l'heure = minute pleine + chiffre, arrondie à 5."""
    await commerce.c.execute("UPDATE mark.resto_reglage_type SET delai_annonce = 30 WHERE site_id = $1 AND type = 'emporter'", commerce.a)
    await commerce.c.execute("UPDATE mark.resto_zone SET delai = 40 WHERE id = $1", commerce.zones["Senlis"])
    moment = JEUDI_MIDI + decalage
    emporter = await annonce_pour(commerce.c, commerce.a, "emporter", moment)
    assert (emporter["delai_minutes"], emporter["delai_renseigne"], emporter["annonce"].minutes) == (30, True, 30), emporter
    assert emporter["annonce"].prete == _au_multiple_de_5(moment + timedelta(minutes=30)), emporter  # D5 : 19 h 03 + 30 = 19 h 33, dit 19 h 35
    zone = await annonce_pour(commerce.c, commerce.a, "livraison", moment, commerce.zones["Senlis"])
    assert (zone["delai_minutes"], zone["delai_renseigne"], zone["annonce"].minutes) == (40, True, 40), zone
    assert zone["annonce"].prete == _au_multiple_de_5(moment + timedelta(minutes=40)), zone


async def test_sans_chiffre_emporter(commerce):
    """T8 (TA-8, V-6) : emporter sans ``delai_annonce`` ni caisse : aucune annonce (jamais « dans zéro minute ») ; la lecture du délai rend ``LU``,
    ``delai_renseigne`` faux, aucune heure ni durée, et la consigne ``CONSIGNE_DELAI_INCONNU``."""
    await commerce.c.execute("UPDATE mark.resto_reglage_type SET delai_annonce = NULL WHERE site_id = $1 AND type = 'emporter'", commerce.a)
    a = await annonce_pour(commerce.c, commerce.a, "emporter", JEUDI_MIDI)
    assert (a["annonce"], a["delai_minutes"], a["delai_renseigne"]) == (None, None, False), a
    r = await _lire_le_delai(commerce, "emporter")
    assert r["statut"] == "LU" and r["resultats"][0]["statut_du_module"] == "OK", r
    assert r["faits"].get("delai_renseigne") is False and r["faits"].get("mode") == "emporter", r
    assert not {"quand_dit", "delai_minutes", "heure_annoncee", "texte", "minutes"} & set(r["faits"]), r
    assert r.get("a_faire") == INFO.CONSIGNE_DELAI_INCONNU, r


async def test_sans_chiffre_zone(commerce):
    """T9 (TA-8, C2 point 29) : une zone à ``delai`` NULL : même chose, jamais une heure sans le trajet (``heure_sans_le_trajet`` retiré, V-6)."""
    await commerce.c.execute("UPDATE mark.resto_zone SET delai = NULL WHERE id = $1", commerce.zones["Senlis"])
    a = await annonce_pour(commerce.c, commerce.a, "livraison", JEUDI_MIDI, commerce.zones["Senlis"])
    assert (a["annonce"], a["delai_minutes"], a["delai_renseigne"]) == (None, None, False), a
    r = await _lire_le_delai(commerce, "livraison", commerce.zones["Senlis"])
    assert r["statut"] == "LU" and r["faits"].get("delai_renseigne") is False, r
    assert not {"quand_dit", "delai_minutes", "heure_annoncee", "heure_sans_le_trajet"} & set(r["faits"]), r
    assert r.get("a_faire") == INFO.CONSIGNE_DELAI_INCONNU, r


async def test_zone_d_un_autre(commerce):
    """T10 (cloisonnement, piège 12) : la zone d'un autre établissement : ``LookupError``, jamais son délai ; la lecture rend ``INDISPONIBLE`` (inchangé)."""
    with pytest.raises(LookupError):
        await annonce_pour(commerce.c, commerce.a, "livraison", JEUDI_MIDI, commerce.zone_b)
    r = await _lire_le_delai(commerce, "livraison", commerce.zone_b)
    assert r["resultats"][0]["statut_du_module"] == "INDISPONIBLE", r
    assert "delai_renseigne" not in r["faits"] and "quand_dit" not in r["faits"], r


async def test_caisse_maitre(commerce):
    """T14 (TA-4, D3) : la caisse porte ``temps_preparation`` 25 : c'est le chiffre de l'emporter ; débordée de 10 : 35 ; le bouton d'ici n'y est pour rien."""
    await commerce.c.execute("INSERT INTO mark.resto_etat_caisse (site_id, mode, temps_preparation, source) VALUES ($1, 'normal', 25, 'caisse')", commerce.a)
    a = await annonce_pour(commerce.c, commerce.a, "emporter", JEUDI_MIDI)
    assert (a["delai_minutes"], a["delai_renseigne"], a["annonce"].prete) == (25, True, JEUDI_MIDI + timedelta(minutes=25)), a
    await commerce.c.execute("UPDATE mark.resto_etat_caisse SET mode = 'deborde', minutes_en_plus = 10 WHERE site_id = $1", commerce.a)
    a = await annonce_pour(commerce.c, commerce.a, "emporter", JEUDI_MIDI)
    assert (a["delai_minutes"], a["annonce"].prete) == (35, JEUDI_MIDI + timedelta(minutes=35)), a
    # la caisse porte le temps même quand le bouton d'ici est vide : jamais « sans chiffre »
    await commerce.c.execute("UPDATE mark.resto_reglage_type SET delai_annonce = NULL WHERE site_id = $1 AND type = 'emporter'", commerce.a)
    a = await annonce_pour(commerce.c, commerce.a, "emporter", JEUDI_MIDI)
    assert (a["delai_minutes"], a["delai_renseigne"]) == (35, True), a
