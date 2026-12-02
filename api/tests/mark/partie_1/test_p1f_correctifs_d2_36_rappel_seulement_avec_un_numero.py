"""[.mark] Correctifs D2 (02/12), point 36 de l'audit de Pierre : ``_transmettre_la_demande_a_l_equipe`` rendait « transmise » même sans numéro écrit, donc le fait
``transmise_a_l_equipe`` et la consigne « l'équipe le rappelle » partaient à un appelant au numéro masqué : une promesse de rappel impossible à tenir.
Décision : le fait « rappel possible » n'existe que si un numéro est écrit ; sinon la demande reste écrite pour l'équipe (elle la voit) mais le code ne donne aucun fait de rappel.
Client « Vous me rappelez ? » (numéro masqué) : aucun fait de rappel ; le modèle dit de son côté « Je n'ai pas votre numéro, vous pouvez rappeler le restaurant ».

Lecteurs (``git grep transmise_a_l_equipe``) : ``porte._enveloppe`` (le fait) et la consigne de ``_refus_du_metier`` ; la liste des rappels (``CLE_RAPPEL``) lue par l'après-appel.
"""

from __future__ import annotations

from api.services.apres_appel.rappels import CLE_RAPPEL
from api.tests.mark import test_restauration_reservation as _RESA
from api.tests.mark.partie_1.porte_essai_reservation import EssaiReservation
from api.tests.mark.partie_1.test_l07_reservation import MOTS

salle = _RESA.salle


async def _annuler_puis_redemander(salle, monkeypatch, appelant):
    essai = EssaiReservation(salle, monkeypatch, appelant=appelant) if appelant else EssaiReservation(salle, monkeypatch, appelant=None)
    r = await essai.tour(MOTS, personnes=4, jour="samedi", heure="vingt heures", nom="Alice", **({"telephone": "0698765432"} if not appelant else {}))
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    r = await essai.tour("j'annule", annuler_une_reservation_enregistree=True)
    r = await essai.tour("oui", reponse={"question_id": r["question"]["id"], "sens": "accepte"})
    assert r["statut"] == "ANNULEE", r
    return essai, await essai.tour("et plutôt dimanche à vingt heures pour deux au nom de Bob", personnes=2, jour="dimanche", heure="vingt heures", nom="Bob")


async def test_numero_masque_mais_dicte_le_fait_de_rappel_est_rendu_au_numero_dicte(salle, monkeypatch):
    """I1 (audit D2) : ligne masquée, numéro DICTÉ et validé : le rappel est possible à ce numéro (modifié le 02/12 : ce test figeait l'absence de rappel avec un numéro dicté)."""
    essai, r = await _annuler_puis_redemander(salle, monkeypatch, None)
    assert r["faits"].get("transmise_a_l_equipe") is True, r["faits"]
    assert "rappelle" in str(r.get("a_faire")).lower()
    assert [x.get("numero") for x in essai.fiche_de_l_appel.get(CLE_RAPPEL) or []] == ["+33698765432"]


def test_ni_ligne_ni_numero_dicte_aucun_fait_de_rappel():
    from types import SimpleNamespace

    from api.services.reservation import porte as PORTE

    ctx = SimpleNamespace(fiche={}, appel={}, organization_id=None, etat={})
    assert PORTE._transmettre_la_demande_a_l_equipe(ctx, {"personnes": 2, "jour": "dimanche"}) is False
    assert PORTE._transmettre_la_demande_a_l_equipe(SimpleNamespace(fiche={}, appel={}, organization_id=None, etat={"brouillon": {"telephone_dit": "0698765432"}}), {"personnes": 2}) is True


async def test_temoin_numero_ecrit_le_fait_de_rappel_est_rendu(salle, monkeypatch):
    essai, r = await _annuler_puis_redemander(salle, monkeypatch, "+33612345678")
    assert r["faits"].get("transmise_a_l_equipe") is True, r["faits"]
    assert "rappelle" in str(r.get("a_faire")).lower()
    assert any(x.get("numero") for x in essai.fiche_de_l_appel.get(CLE_RAPPEL) or [])


def _commande(monkeypatch, appel, client):
    from types import SimpleNamespace

    from api.services.commande import porte as CPORTE

    monkeypatch.setattr(CPORTE.moteur, "contenu_dit", lambda p: "un kebab")
    ctx = SimpleNamespace(fiche={}, appel=appel, organization_id=None)
    return CPORTE._joindre_la_commande_au_message_de_l_equipe({"lignes": [{"x": 1}], "client": client}, ctx), ctx


def test_commande_en_panne_sans_aucun_numero_aucun_fait_de_rappel(monkeypatch):
    """I2 (audit D2) : « l'équipe la rappelle » n'est dit que si un numéro est écrit (ligne, sinon numéro dicté et validé du client)."""
    transmise, ctx = _commande(monkeypatch, {}, {})
    assert transmise is False


def test_commande_en_panne_ligne_masquee_numero_dicte_rappel_possible(monkeypatch):
    transmise, ctx = _commande(monkeypatch, {}, {"telephone": "+33698765432"})
    assert transmise is True
    assert ctx.fiche["planificateur_rappel"][0]["numero"] == "+33698765432" or any(x["numero"] == "+33698765432" for v in ctx.fiche.values() for x in v)


def test_commande_en_panne_temoin_ligne_affichee(monkeypatch):
    transmise, _ = _commande(monkeypatch, {"caller_number": "+33612345678"}, {})
    assert transmise is True
