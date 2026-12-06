"""[.mark] Clôture du moteur, lot 3 : reprise de DS-4 après l'audit « NON PRÊT » (``20-decisions-sensibles.md``, P7, R-3, DS-5, V-7).

Le défaut : le gestionnaire de transfert supprimait le rappel d'un renvoi raté dès qu'une demande non réglée existait dans la fiche, QUEL QUE SOIT le sujet du transfert, et même quand la note
était éteinte par un transfert décroché (DS-5). La porte qui donne « transfert possible » pour la demande non réglée pose maintenant une MARQUE (comme V-7, ``transfert_d_abord_demande``) ; le
renvoi raté la consomme ; il ne s'appuie sur la demande notée (aucun rappel en plus, « la demande est notée ») que si sa marque est là ET que la note est encore à alerter.

Client « Ma commande au nom de Karim ? » / (introuvable deux fois) / Client « Et je voudrais réserver pour quatorze samedi. » / la réservation demande le transfert, personne ne décroche /
Agent « Je note votre demande de réservation, le restaurant vous rappelle. » (jamais « votre demande est notée » pour la commande, qui ne parle pas de la réservation).
"""

from __future__ import annotations

from datetime import timedelta
from datetime import datetime

from api.services.apres_appel.rappels import CLE_RAPPEL
from api.services.commande import contrat as K
from api.services.commande.porte import noter_la_demande_non_reglee, ouvrir_la_source
from api.services.equipe.transferts_humains import CLE as CLE_TRANSFERTS
from api.tests.mark.partie_1.test_cloture_l3_v7_grands_groupes import MOTS, NUMERO_DU_RESTAURANT, QUATORZE, _essai, _grande_salle, _occuper_la_grande_table
from api.tests.mark.partie_1.test_cloture_l3_v7_suites import _transfert_par_l_outil
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401
from api.tests.mark.test_restauration_reservation import salle  # noqa: F401

MARQUE = "transfert_propose"


async def _noter_introuvable(essai, source=None) -> dict:
    """La note que la porte de la commande écrit à la seconde recherche vaine (le numéro de transfert de l'appel est réglé : « transfert possible »).
    Décor : la note est écrite avec une vraie source du site de l'appel (son ``lieu`` est un membre déclaré de la ``Source`` ; une source absente ne s'y lit plus comme « aucun site ») :
    celle que l'essai tient (``source``), sinon celle que la porte de la commande ouvre."""
    if source is not None:
        noter_la_demande_non_reglee(essai.ctx, source, "introuvable")
        return essai.fiche_de_l_appel[K.CLE_DEMANDE_NON_REGLEE]
    async with ouvrir_la_source(essai.ctx) as source:
        noter_la_demande_non_reglee(essai.ctx, source, "introuvable")
    return essai.fiche_de_l_appel[K.CLE_DEMANDE_NON_REGLEE]


async def test_une_reservation_apres_un_introuvable_son_transfert_rate_garde_son_rappel(salle, monkeypatch):
    """Le cas de l'auditeur : le transfert raté est celui de la réservation (grand groupe sans place), pas celui de la commande introuvable : la demande à rappeler de la réservation est écrite."""
    await _grande_salle(salle)
    await _occuper_la_grande_table(salle)
    essai = _essai(salle, monkeypatch)
    await _noter_introuvable(essai, source=essai.source)
    r = await essai.tour(MOTS, **QUATORZE)
    assert r["raison"] == "grand_groupe_sans_place" and "transf" in r["a_faire"], r
    entendu = await _transfert_par_l_outil(essai, monkeypatch)
    assert essai.fiche_de_l_appel.get(CLE_RAPPEL), (essai.fiche_de_l_appel, entendu)
    assert "rappel" in entendu["message"].lower() and "notée" not in entendu["message"], entendu


async def test_note_eteinte_par_un_transfert_decroche_un_autre_transfert_rate_garde_son_rappel(essai_de, monkeypatch):
    """DS-5 : un transfert décroché APRÈS la note l'a éteinte (le restaurant l'a eue en direct). Un renvoi raté ensuite ne s'appuie plus sur elle : sa demande à rappeler est écrite."""
    e = await essai_de()
    e.ctx.appel["numero_transfert"] = NUMERO_DU_RESTAURANT
    note = await _noter_introuvable(e)
    apres = (datetime.fromisoformat(note["le"]) + timedelta(seconds=5)).isoformat()
    e.fiche_de_l_appel[CLE_TRANSFERTS] = [{"le": apres, "cible": "numero:***", "issue": "decroche"}]
    entendu = await _transfert_par_l_outil(e, monkeypatch, "refuse")
    assert e.fiche_de_l_appel.get(CLE_RAPPEL), (e.fiche_de_l_appel, entendu)
    assert "rappel" in entendu["message"].lower(), entendu


async def test_le_renvoi_rate_de_la_demande_notee_consomme_la_marque_et_n_ecrit_pas_de_rappel(essai_de, monkeypatch):
    """DS-4 reste juste : introuvable, transfert raté : une alerte (la demande reste notée), aucun rappel en plus, « la demande est notée » ; la marque est consommée."""
    e = await essai_de()
    e.ctx.appel["numero_transfert"] = NUMERO_DU_RESTAURANT
    note = await _noter_introuvable(e)
    assert note.get(MARQUE) is True, note
    entendu = await _transfert_par_l_outil(e, monkeypatch, "refuse")
    assert not e.fiche_de_l_appel.get(CLE_RAPPEL), e.fiche_de_l_appel.get(CLE_RAPPEL)
    assert "notée" in entendu["message"] and "rappel" not in entendu["message"].lower(), entendu
    assert e.fiche_de_l_appel[K.CLE_DEMANDE_NON_REGLEE]["raison"] == "introuvable" and MARQUE not in e.fiche_de_l_appel[K.CLE_DEMANDE_NON_REGLEE], e.fiche_de_l_appel


async def test_sans_numero_de_transfert_la_note_ne_porte_pas_de_marque(essai_de):
    """La porte ne donne pas « transfert possible » (aucun numéro réglé) : pas de marque, l'alerte part seule à la fin."""
    e = await essai_de()
    assert MARQUE not in await _noter_introuvable(e)


# --------------------------------------------------------------------------- faibles de l'audit : la porte du service


async def test_la_porte_du_service_note_la_panne_de_base(essai_de, monkeypatch):
    """La base qui ne répond pas à la recherche du service : la demande ``panne_de_base`` est notée (P7), jamais « introuvable »."""
    import asyncpg

    from api.services.commande import porte_du_service
    from api.services.restauration import source_commande as SC

    async def tombee(*_a, **_k):
        raise asyncpg.InterfaceError("connexion perdue")

    e = await essai_de()
    e.ctx.appel.update(numero_transfert=NUMERO_DU_RESTAURANT, version_du_gabarit=7)
    monkeypatch.setattr(SC, "commandes_du_jour_de_service", tombee)
    e.dit("c'est Zoe, pour ma commande de tout à l'heure")
    await porte_du_service.executer_la_fiche_du_service({"retrouver_une_commande_enregistree": {"prenom": "Zoe"}, "a_dire": "x"}, e.ctx)
    assert e.fiche_de_l_appel[K.CLE_DEMANDE_NON_REGLEE]["raison"] == "panne_de_base", e.fiche_de_l_appel


async def test_la_porte_du_service_efface_la_note_quand_la_commande_est_retrouvee(essai_de):
    """Une recherche vaine notée, puis la commande retrouvée par le service : ce qui n'était pas réglé l'est, aucune alerte ne part."""
    from api.services.commande import porte_du_service
    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import premiere_commande, second_appel

    e1, _, _ = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    e2.ctx.appel.update(numero_transfert=NUMERO_DU_RESTAURANT, version_du_gabarit=7)
    await _noter_introuvable(e2)
    e2.dit("pour ma commande de tout à l'heure")
    await porte_du_service.executer_la_fiche_du_service({"retrouver_une_commande_enregistree": {}, "a_dire": "x"}, e2.ctx)
    assert K.CLE_DEMANDE_NON_REGLEE not in e2.fiche_de_l_appel, e2.fiche_de_l_appel
