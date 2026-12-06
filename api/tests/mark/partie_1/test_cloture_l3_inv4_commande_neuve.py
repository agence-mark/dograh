"""[.mark] Clôture du moteur, lot 3 (INV-4, CMD-17 ; décisions du coordinateur du 02/12, 21 h 5x et 22 h 17) : la neuve qui remplace une commande ANNULÉE est une COMMANDE NEUVE.

Elle garde le lien ``remplace`` (la trace) mais aucune souplesse du changement d'une commande acceptée : l'heure dite est recalculée, l'heure planifiée redemandée est
recontrôlée, l'ouverture et les ruptures la regardent comme toute commande, le SMS dit « enregistrée », le numéro court est un numéro neuf du jour, et rien n'est relu
ni annulé en caisse (l'annulée n'est jamais partie).

| Test | Ce qu'il prouve |
|---|---|
| ``test_la_neuve_apres_une_annulee_recalcule_l_heure_dite`` | promesse passée à l'annulée, recommandée : l'heure repart de maintenant, jamais celle de l'annulée |
| ``test_une_heure_planifiee_redemandee_est_recontrolee`` | l'annulée était pour 19 h ; à 18 h 45 (délai minimal 30 min) la même heure est refusée |
| ``test_la_neuve_passe_le_controle_d_ouverture`` | à 23 h 05, restaurant fermé : même contenu, refusée (une commande acceptée aurait passé) |
| ``test_un_article_mis_en_rupture_entre_temps_est_refuse`` | l'article de l'annulée, en rupture depuis : refusé |
| ``test_de_bout_en_bout_numero_neuf_sms_enregistree_rien_en_caisse`` | annuler puis recommander dans l'appel : numéro court neuf, SMS « enregistrée », aucune lecture ni annulation en caisse |
"""

from __future__ import annotations

import re
import uuid
from datetime import timedelta

import pytest

from api.db.bases_clients import horloge
from api.db.bases_clients.restauration_carte import poser_rupture
from api.services.restauration.appel_et_memoire import flux
from api.services.restauration.caisse import envoi_a_la_fin as FIN
from api.services.restauration.envois_et_sms import sms_restauration as sms_resto
from api.services.restauration.envois_et_sms.sms_restauration import Envoi
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.test_cloture_l2_invariants import _enregistree
from api.tests.mark.partie_1.test_p1f_lot10b_c_heure_du_changement import (
    DIX_NEUF,
    JEUDI_MIDI,
    _changement,
    _enregistrer,
    _meme_commande,
    _partie_pour_19h,
    _partie_sans_heure,
    _regler,
    base_essai,  # noqa: F401
    base_prete,  # noqa: F401
    commerce,  # noqa: F401
)
from api.tests.mark.partie_1.test_p1f_t37_annulation_base_en_panne import _demander_l_annulation
from api.tests.mark.equipe_commun import sans_preparation_des_organisations  # noqa: F401
from api.tests.mark.test_contacts_portail import seconde_base  # noqa: F401
from api.tests.mark.test_restauration_reservation import salle  # noqa: F401

MARGHERITA = "PIZ-MARGHERITA-NORMALE"
COCA = "BOI-COCA-COLA-33-CL"


async def _annuler_la_ligne(commerce, numero: str) -> None:
    """Décor : la commande acceptée par le restaurant, puis annulée (elle ne revit jamais)."""
    await commerce.c.execute("UPDATE mark.resto_commande SET statut = 'annulee' WHERE numero = $1", uuid.UUID(numero))


async def test_la_neuve_apres_une_annulee_recalcule_l_heure_dite(commerce):
    """Client « Une margherita. » … « Oui. » / Agent « Prête à 12 h 20. » / à 12 h 15 « Annulez. » … « Finalement, trois pizzas. » / l'heure dite est recalculée comme pour une commande neuve."""
    ancienne, promesse = await _partie_sans_heure(commerce)
    await _annuler_la_ligne(commerce, ancienne)
    with horloge.remplacer(commerce.base, promesse - timedelta(minutes=5)):
        r = await _enregistrer(commerce, _meme_commande(ancienne, lignes=[{"code_caisse": MARGHERITA, "quantite": 3}, {"code_caisse": COCA}]))
    assert r.statut == "ENREGISTREE", r
    assert r.faits["heure_annoncee"] > promesse, (r.faits["heure_annoncee"], promesse)  # recalculée, jamais celle de l'annulée


async def test_une_heure_planifiee_redemandee_est_recontrolee(commerce):
    """L'annulée était pour 19 h ; à 18 h 45 (délai minimal de 30 min) « finalement, pour 19 h » : une neuve, refusée comme toute heure trop proche."""
    await _regler(commerce, planifiee_permise=True, jours_a_l_avance=1, delai_minimal=30)
    ancienne = await _partie_pour_19h(commerce)
    await _annuler_la_ligne(commerce, ancienne)
    with horloge.remplacer(commerce.base, DIX_NEUF - timedelta(minutes=15)):
        r = await _enregistrer(commerce, _changement(ancienne, DIX_NEUF))
    assert (r.statut, r.manque, r.faits.get("trop_tot")) == ("ARGUMENT_INVALIDE", "heure_voulue", True), r


async def test_la_neuve_passe_le_controle_d_ouverture(commerce):
    """À 23 h 05 le restaurant est fermé : la même commande redite après une annulée est refusée (sur une commande acceptée, une note seule passerait)."""
    ancienne, _ = await _partie_sans_heure(commerce)
    await _annuler_la_ligne(commerce, ancienne)
    memes = [{"code_caisse": MARGHERITA, "quantite": 2}, {"code_caisse": COCA}]
    with horloge.remplacer(commerce.base, JEUDI_MIDI.replace(hour=23, minute=5)):
        r = await _enregistrer(commerce, _meme_commande(ancienne, lignes=memes, note="allergie aux arachides"))
    assert r.statut in ("FERME", "PAUSE_TYPE", "FERME_PLANIFIABLE"), r


async def test_un_article_mis_en_rupture_entre_temps_est_refuse(commerce):
    ancienne, _ = await _partie_sans_heure(commerce)
    await _annuler_la_ligne(commerce, ancienne)
    await poser_rupture(commerce.c, commerce.a, MARGHERITA, False, JEUDI_MIDI + timedelta(hours=1), "caisse")
    r = await _enregistrer(commerce, _meme_commande(ancienne))
    assert (r.statut, r.faits.get("code")) == ("RUPTURE", MARGHERITA), r  # l'annulée en portait deux : aucune n'est « déjà commandée »


# --------------------------------------------------------------------------- de bout en bout (fin d'appel, SMS, caisse)


@pytest.fixture
def envoyes(monkeypatch):
    liste: list[dict] = []

    async def faux(organization_id, destinataire, modele, fiche, cle_unique):
        if cle_unique in {e["cle"] for e in liste}:
            return Envoi.DEJA_FAIT
        liste.append({"a": destinataire, "modele": modele, "fiche": fiche, "cle": cle_unique})
        return Envoi.PARTI

    async def emettre(*a, **k):
        return None

    monkeypatch.setattr(sms_resto, "envoyer_un_sms", faux)
    monkeypatch.setattr(flux, "emettre", emettre)
    return liste


async def test_de_bout_en_bout_numero_neuf_sms_enregistree_rien_en_caisse(essai_de, envoyes, monkeypatch):
    """Client « Oui, c'est bon. » (E12) / « Annulez. » / « Oui. » / « Finalement, un gâteau aux noix. » / « Oui. » / Agent « C'est noté, numéro E13. » / SMS « enregistrée »
    (la confirmation est allumée), jamais « modifiée » ; la caisse n'est ni relue ni appelée pour l'annulée (elle n'est jamais partie)."""
    e, annulee = await _enregistree(essai_de)
    court_annulee = await e.monde.c.fetchval("SELECT numero_court FROM mark.resto_commande WHERE numero = $1::uuid", annulee)
    await e.monde.c.execute("INSERT INTO mark.resto_envoi (site_id, type, declencheur, texte, actif) VALUES ($1, 'sms', 'commande_enregistree', 'Merci {{prenom}}, {{numero_court}}', true)", e.monde.a)
    q = await _demander_l_annulation(e)
    await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    await e.tour("finalement, un gâteau aux noix", ajouter=[{"article": "gâteau aux noix", "quantite": 1}])
    await AC.refuser_la_proposition(e)
    await AC.jusqu_a_l_enregistrement(e, prenom="Léa", telephone="0612345678")
    neuve = str(e.p["enregistree"]["numero"])
    court_neuve = str(e.p["enregistree"]["numero_court"])
    assert neuve != annulee and await e.monde.c.fetchval("SELECT remplace::text FROM mark.resto_commande WHERE numero = $1::uuid", neuve) == annulee  # le lien reste
    assert court_neuve != court_annulee and int(re.sub(r"\D", "", court_neuve)) == int(re.sub(r"\D", "", court_annulee)) + 1, (court_annulee, court_neuve)  # numéro neuf du jour

    appels_en_caisse: list = []

    async def interdit(*a, **k):
        appels_en_caisse.append(a)
        raise AssertionError("la caisse est relue pour une commande annulée")

    monkeypatch.setattr(FIN, "ou_en_est_chez_la_caisse", interdit)
    await e.finir_l_appel()
    assert appels_en_caisse == [] and e.source.prise.annulees == [], (appels_en_caisse, e.source.prise.annulees)
    assert [str(r["numero"]) for r in e.source.prise.recues] == [neuve], e.source.prise.recues
    assert [s["cle"].split(":")[0] for s in envoyes] == ["commande_enregistree"], envoyes  # « enregistrée », jamais « modifiée »
