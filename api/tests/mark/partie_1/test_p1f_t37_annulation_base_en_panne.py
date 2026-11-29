"""[.mark] T37 (et T39) : la base tombe sur le « oui » de l'annulation demandée par le client ; le « oui » vaut quand même dans le panier (comme T35).

Client « Annulez ma commande. » / « Oui. » / la base tombe pendant l'annulation. Avant : le modèle recevait ``commande_enregistree`` et la commande partait en caisse à la fin de
l'appel. Après : il reçoit le fait d'une annulation réussie (``commande_annulee``), la fin d'appel annule la ligne, rien ne part.

| Test | Ce qu'il prouve |
|---|---|
| E1 | panne au « oui » : fait ``commande_annulee``, panier vide, étape annulée, question fermée, panne au journal sans donnée personnelle |
| E2 | base revenue, fin d'appel : la caisse ne reçoit rien, la ligne passe à ``annulee`` |
| E3 | panne puis « finalement une regina » : une seule commande part, la dernière |
| E4 | la base refuse (pas une panne) : ``annulation_impossible``, rien ne bouge |
| E5 | ``annulation_impossible`` est rangée « métier » |
"""

from __future__ import annotations

from loguru import logger

from api.db.bases_clients import restauration_liaison as liaison_db
from api.db.bases_clients.restauration_commun import Resultat
from api.services.actions_communes import conversation as CONV
from api.services.actions_communes import enveloppe as EN
from api.services.commande import etape as ETAPE
from api.tests.mark.partie_1 import aides_de_la_commande as AC


async def _lignes(e) -> list[tuple[str, str]]:
    return [(r["numero"], r["statut"]) for r in await e.monde.c.fetch("SELECT numero::text AS numero, statut FROM mark.resto_commande WHERE appel_id = $1", str(e.ctx.run_id))]


async def _enregistree(essai_de):
    e, _ = await AC.jusqu_a_la_confirmation(essai_de)
    return e, str(e.p["enregistree"]["numero"])


async def _demander_l_annulation(e) -> dict:
    await e.tour("annulez ma commande", annuler_une_commande_enregistree=True)
    return CONV.question_de(e.p)


async def _oui_pendant_la_panne(e, monkeypatch, cible=liaison_db, nom="marquer_l_accord_retire") -> dict:
    """Le « oui » à l'annulation pendant que la base lève (``ConnectionError``) ; la base revient ensuite."""
    q = await _demander_l_annulation(e)
    original = getattr(cible, nom)

    async def en_panne(*args, **kwargs):
        raise ConnectionError("base indisponible")

    monkeypatch.setattr(cible, nom, en_panne)
    try:
        return await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    finally:
        monkeypatch.setattr(cible, nom, original)


def _faits(retour: dict, statut: str) -> list[dict]:
    return [x["faits"] for x in retour["resultats"] if x.get("statut_du_module") == statut]


async def test_e1_panne_au_oui_l_annulation_vaut_dans_le_panier(essai_de, monkeypatch):
    """Client « Oui. » / la base tombe : le modèle reçoit ``commande_annulee`` (jamais ``commande_enregistree``), le panier est vide, plus de question, la panne est au journal."""
    e, numero = await _enregistree(essai_de)
    numero_court = e.p["enregistree"]["numero_court"]
    journal: list = []
    sortie = logger.add(lambda m: journal.append(m.record), level="ERROR")
    try:
        r = await _oui_pendant_la_panne(e, monkeypatch)
    finally:
        logger.remove(sortie)
    ok = _faits(r, "OK")
    assert any(f.get("commande_annulee") == numero_court for f in ok), (r.get("statut"), r.get("faits"), r["resultats"])
    assert not any("commande_enregistree" in (x.get("faits") or {}) for x in r["resultats"]), r["resultats"]
    assert not e.p.get("lignes") and ETAPE.courante(e.p) == ETAPE.ANNULEE_APRES_ENREGISTREMENT and not CONV.question_de(e.p), (e.p.get("lignes"), ETAPE.courante(e.p))
    texte = " ".join(m["message"] for m in journal)
    assert journal and "annulation" in texte, journal
    assert "0612345678" not in texte and "Léa" not in texte and numero not in texte, texte  # aucune donnée personnelle, aucun numéro en clair


async def test_e2_fin_d_appel_n_envoie_pas_la_commande_annulee(essai_de, monkeypatch):
    e, numero = await _enregistree(essai_de)
    await _oui_pendant_la_panne(e, monkeypatch)
    await e.finir_l_appel()
    assert e.source.prise.recues == [] and await _lignes(e) == [(numero, "annulee")], (e.source.prise.recues, await _lignes(e))


async def test_e3_annulee_pendant_la_panne_puis_reprise_une_seule_part(essai_de, monkeypatch):
    """Client « Annulez » / « Oui » / la base tombe / « Finalement, une regina » : une seule commande part en caisse, la regina."""
    e, numero = await _enregistree(essai_de)
    await _oui_pendant_la_panne(e, monkeypatch)
    await AC.premier_article(e, "regina")
    await AC.refuser_la_proposition(e)
    await AC.jusqu_a_l_enregistrement(e, prenom="Léa", telephone="0612345678")
    await e.finir_l_appel()
    recues = e.source.prise.recues
    assert len(recues) == 1 and [l["nom"] for l in recues[0]["lignes"]] == [e.p["lignes"][0]["nom"]] and "egina" in recues[0]["lignes"][0]["nom"], recues
    assert e.source.prise.annulees == [] and [s for _, s in await _lignes(e)] == ["acceptee"], (e.source.prise.annulees, await _lignes(e))


async def test_e4_refus_de_la_base_inchange(essai_de, monkeypatch):
    """La base répond « interdit » (commande déjà remise) : ce n'est pas une panne ; rien ne bouge, la raison est ``annulation_impossible``."""
    e, numero = await _enregistree(essai_de)
    q = await _demander_l_annulation(e)

    async def refuse(numero_de_la_commande):
        return Resultat("INTERDIT", {})

    monkeypatch.setattr(e.source, "annuler_une_commande", refuse)
    r = await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    assert any(f.get("raison") == "annulation_impossible" for f in _faits(r, "INTERDIT")), r["resultats"]
    assert e.p.get("enregistree") and ETAPE.courante(e.p) != ETAPE.ANNULEE_APRES_ENREGISTREMENT, (ETAPE.courante(e.p), e.p.get("enregistree"))
    assert await _lignes(e) == [(numero, "retenue")], await _lignes(e)


def test_e5_annulation_impossible_rangee_metier():
    assert EN.rangee("annulation_impossible") == "metier"


