"""[.mark] Tranche 10B-c : annuler une commande retrouvée d'un autre appel, et la garde T32 étendue (X11, X12, X16, gardes 4 à 6).

C3 : l'annulation d'une commande d'un autre appel n'est jamais dite à la caisse pendant l'appel ; au « oui », une marque en base (``annulation_demandee_par``), réglée par
une seule fonction à la fin de l'appel et au filet. C4 : « annulez … et mettez une regina » ne fait rien, le modèle demande.

Ex. Client « J'annule ma commande. » / ``confirmation_demandee`` / Agent « Vous voulez vraiment annuler la commande de onze euros ? » / « Oui. » / ``annulation_notee``,
rien en caisse / fin de l'appel : relue, annulée en caisse.

| N° | Test | Ce qu'il prouve |
|---|---|---|
| X11 | ``test_commande_finie_rien_ne_change`` | ``terminee`` + « ajoutez une regina » dans la même fiche : ``raison_finie``, refus ``commande_pas_modifiable``, base et panier intacts |
| X12 | ``test_annulation_d_un_autre_appel_en_deux_temps`` | sans « oui » : ni marque ni annulation, même à la fin de l'appel |
| X16 | ``test_phrase_ambigue_rien_ne_bouge`` | annuler + ajouter sur la commande retrouvée : refus ``annulation_ou_suite``, base et fiche de l'appel intactes |
| garde 4 | ``test_annulation_jamais_dite_pendant_l_appel`` | « oui » sur une commande en caisse : la marque est posée, aucun geste de caisse avant la fin ; à la fin, annulée une fois |
| garde 5 | ``test_annulation_demandee_retentee_apres_panne`` | panne au « oui » : rien de faux au modèle, la retente pose la marque au tour suivant ; fiche finale portant la clé : marque posée à la fin |
| garde 6 | ``test_garde_t32_sur_la_commande_de_l_appel`` | commande de CET appel, « annulez et ajoutez une regina » : rien ne bouge, aucune question de confirmation |
"""

from __future__ import annotations

import uuid

import pytest

from api.db.bases_clients import restauration_liaison as liaison_db
from api.services.actions_communes import conversation as CONV
from api.services.commande import contrat as K
from api.services.commande import registre as RQ
from api.services.commande.moteur import changement as CH
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import (
    CASE_ANNULER,
    REGINA,
    faits,
    ligne,
    lignes_de_l_appel,
    premiere_commande,
    raisons,
    retrouver,
    second_appel,
    un_fait,
)


async def _oui(e, **plus):
    q = CONV.question_de(e.p)
    assert q is not None and q.get("type") == RQ.TYPE_ANNULATION, e.retours[-1]
    return await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"}, **plus)


async def _visee_en_caisse(essai_de):
    e1, ancienne, court = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    r = await retrouver(e2)
    assert faits(r, K.CASE_RETROUVER)["ou_en_est"] == "en_caisse", r
    return e1, e2, ancienne, court


# --------------------------------------------------------------------------- X11


async def test_commande_finie_rien_ne_change(essai_de):
    e1, ancienne, _ = await premiere_commande(essai_de)
    await e1.monde.c.execute("UPDATE mark.resto_commande SET statut = 'terminee' WHERE numero = $1", uuid.UUID(ancienne))
    avant = await ligne(e1, ancienne)
    e2 = await second_appel(e1)
    r = await retrouver(e2, ajouter=[REGINA], _parole="ajoutez une regina normale")
    f = faits(r, K.CASE_RETROUVER)
    assert f["ou_en_est"] == "finie" and f["raison_finie"] == "remise", f
    assert "commande_pas_modifiable" in raisons(r), r
    assert e2.p["lignes"] == [] and not e2.p.get("enregistree"), e2.p
    assert await lignes_de_l_appel(e2) == [] and await ligne(e2, ancienne) == avant


# --------------------------------------------------------------------------- X12


async def test_annulation_d_un_autre_appel_en_deux_temps(essai_de):
    _, e2, ancienne, _ = await _visee_en_caisse(essai_de)
    r = await e2.tour("je veux annuler ma commande", **{CASE_ANNULER: True})
    assert un_fait(r, "confirmation_demandee") is True, r
    assert (await ligne(e2, ancienne))["annulation_demandee_par"] is None
    await e2.finir_l_appel()  # raccroché sans « oui »
    apres = await ligne(e2, ancienne)
    assert apres["statut"] != "annulee" and apres["annulation_demandee_par"] is None, apres
    assert e2.source.prise.annulees == [] and len(e2.source.prise.recues) == 1


# --------------------------------------------------------------------------- X16


async def test_phrase_ambigue_rien_ne_bouge(essai_de):
    _, e2, ancienne, _ = await _visee_en_caisse(essai_de)
    lignes, visee = [dict(l) for l in e2.p["lignes"]], dict(e2.fiche_de_l_appel[K.CLE_COMMANDE_VISEE])
    r = await e2.tour("annulez ma commande et mettez-moi une regina", **{CASE_ANNULER: True}, ajouter=[REGINA])
    assert "annulation_ou_suite" in raisons(r), r
    assert [dict(l) for l in e2.p["lignes"]] == lignes and CONV.question_de(e2.p) is None
    assert e2.fiche_de_l_appel[K.CLE_COMMANDE_VISEE] == visee
    assert await lignes_de_l_appel(e2) == [] and (await ligne(e2, ancienne))["annulation_demandee_par"] is None


# --------------------------------------------------------------------------- garde 4


async def test_annulation_jamais_dite_pendant_l_appel(essai_de):
    _, e2, ancienne, _ = await _visee_en_caisse(essai_de)
    statut = (await ligne(e2, ancienne))["statut"]
    await e2.tour("j'annule ma commande", **{CASE_ANNULER: True})
    r = await _oui(e2)
    assert un_fait(r, "annulation_notee") is True, r
    pendant = await ligne(e2, ancienne)
    assert pendant["annulation_demandee_par"] == str(e2.ctx.run_id) and pendant["statut"] == statut, pendant
    assert e2.source.prise.annulees == []  # rien à la caisse pendant l'appel
    await e2.finir_l_appel()
    await e2.finir_l_appel()  # rejouée : un seul geste
    assert (await ligne(e2, ancienne))["statut"] == "annulee"
    assert e2.source.prise.annulees == [ancienne], e2.source.prise.annulees


# --------------------------------------------------------------------------- garde 5


@pytest.mark.parametrize("fin", ["tour_suivant", "fiche_finale"])
async def test_annulation_demandee_retentee_apres_panne(essai_de, monkeypatch, fin):
    _, e2, ancienne, _ = await _visee_en_caisse(essai_de)
    await e2.tour("j'annule ma commande", **{CASE_ANNULER: True})
    original = liaison_db.demander_l_annulation

    async def en_panne(*_a, **_k):
        raise ConnectionError("base indisponible")

    monkeypatch.setattr(liaison_db, "demander_l_annulation", en_panne)
    r = await _oui(e2)
    monkeypatch.setattr(liaison_db, "demander_l_annulation", original)
    assert un_fait(r, "annulation_notee") is True, r  # T37 : la panne ne change rien pour le modèle
    assert (await ligne(e2, ancienne))["annulation_demandee_par"] is None
    assert e2.p[CH.CLE_ANNULATION_DEMANDEE_A_REFAIRE] == ancienne
    if fin == "tour_suivant":
        await AC.tour_de_parole(e2)
        assert (await ligne(e2, ancienne))["annulation_demandee_par"] == str(e2.ctx.run_id)
        assert CH.CLE_ANNULATION_DEMANDEE_A_REFAIRE not in e2.p
    await e2.finir_l_appel()
    apres = await ligne(e2, ancienne)
    assert apres["annulation_demandee_par"] == str(e2.ctx.run_id) and apres["statut"] == "annulee", apres
    assert e2.source.prise.annulees == [ancienne]


# --------------------------------------------------------------------------- garde 6


async def test_garde_t32_sur_la_commande_de_l_appel(essai_de):
    e, _ = await AC.jusqu_a_la_confirmation(essai_de)
    numero, lignes = str(e.p["enregistree"]["numero"]), [dict(l) for l in e.p["lignes"]]
    r = await e.tour("annulez ma commande et ajoutez une regina", **{CASE_ANNULER: True}, ajouter=[REGINA])
    assert "annulation_ou_suite" in raisons(r), r
    assert CONV.question_de(e.p) is None and [dict(l) for l in e.p["lignes"]] == lignes  # ni confirmation posée, ni regina notée
    assert str(e.p["enregistree"]["numero"]) == numero
    rangs = await e.monde.c.fetchval("SELECT count(*) FROM mark.resto_commande_ligne WHERE numero = $1", uuid.UUID(numero))
    assert rangs == len(lignes) and (await ligne(e, numero))["statut"] == "retenue"
