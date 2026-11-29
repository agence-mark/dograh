"""[.mark] Lot 10B-a (X13, X15 socle) : « relire une commande chez la caisse », geste commun.

Réponses enregistrées le 29/11 sur le compte de test (``reponses_hubrise/10b/``, 313b, 313d, 315b) et le 15/11 (20) : aucun appel réel,
un ``httpx.MockTransport`` seulement.

| Test | Ce qu'il prouve |
|---|---|
| ``test_relire_par_ref_ou_identifiant`` | par identifiant : ``en_caisse`` (en préparation), ``prete``, ``finie`` ; par notre numéro : ``private_ref`` dans la requête, liste vide = ``pas_encore_partie`` ; jamais le numéro court |
| ``test_relire_refuse_sans_capacite`` | imprimante et portail : ``GesteNonPermis``, aucune requête |
| ``test_relecture_bornee`` | trois essais au plus, ``lecture_impossible`` sans exception ; statut inconnu = ``lecture_impossible`` ; le journal ne porte aucun jeton |
| ``test_la_prise_d_essai_relit`` | la prise d'essai rend les mêmes mots communs |
"""

from __future__ import annotations

import dataclasses
import json
from pathlib import Path

import httpx
import pytest
from loguru import logger

from api.services.restauration.caisse.prises import fiches
from api.services.restauration.caisse.prises import capacites
from api.services.restauration.caisse.prises.hubrise_client import ClientHubrise
from api.services.restauration.caisse.prises.prise import GesteNonPermis, Prise, PrisePortail
from api.services.restauration.caisse.prises.prise_essai import PriseTest
from api.services.restauration.caisse.prises.prise_hubrise import PriseHubrise

REPONSES = Path(__file__).parent.parent / "reponses_hubrise"
JETON = "jeton-de-test-secret-123"
IDENTIFIANT = "g25qexq"


def _corps(chemin: str):
    return json.loads((REPONSES / chemin).read_text(encoding="utf-8"))["reponse"]["corps"]


class Faux:
    """Un transport enregistré : note les demandes, rend ce qu'on lui donne."""

    def __init__(self, rendre):
        self.rendre, self.demandes = rendre, []

    def __call__(self, demande: httpx.Request) -> httpx.Response:
        self.demandes.append(demande)
        r = self.rendre(demande)
        if isinstance(r, Exception):
            raise r
        return r


def _prise(faux: Faux) -> tuple[PriseHubrise, list[float]]:
    pauses: list[float] = []

    async def attendre(s):
        pauses.append(s)

    client = ClientHubrise(JETON, point_de_vente="w8xvp-0", transport=httpx.MockTransport(faux), attendre=attendre)
    return PriseHubrise(client), pauses


async def test_relire_par_ref_ou_identifiant():
    for fichier, attendu in (("10b/313b-relue-en-preparation.json", "en_caisse"), ("10b/313d-relue-prete.json", "prete"), ("10b/315b-ancienne-relue.json", "finie")):
        faux = Faux(lambda d, f=fichier: httpx.Response(200, json=_corps(f)))
        prise, _ = _prise(faux)
        r = await prise.relire_commande("mark-10b-L12", ref_fournisseur=IDENTIFIANT)
        assert (r.ou_en_est, r.ref_fournisseur, r.lecture_impossible) == (attendu, IDENTIFIANT, False), fichier
        assert [(d.method, d.url.path) for d in faux.demandes] == [("GET", f"/v1/location/orders/{IDENTIFIANT}")]

    # Sans identifiant : par NOTRE numéro (private_ref), jamais par le numéro court.
    faux = Faux(lambda d: httpx.Response(200, json=_corps("20-commandes-par-reference.json")))
    prise, _ = _prise(faux)
    r = await prise.relire_commande("mark-test-1")
    assert r.ou_en_est == "en_caisse" and r.ref_fournisseur == "8qknnxn" and r.lecture_impossible is False
    assert faux.demandes[0].url.path == "/v1/location/orders" and faux.demandes[0].url.params["private_ref"] == "mark-test-1"

    faux = Faux(lambda d: httpx.Response(200, json=[]))
    prise, _ = _prise(faux)
    r = await prise.relire_commande("mark-10b-L12")
    assert (r.ou_en_est, r.ref_fournisseur, r.lecture_impossible) == ("pas_encore_partie", None, False)
    for demande in faux.demandes:
        assert "collection_code" not in str(demande.url)


async def test_relire_refuse_sans_capacite():
    tentees: list[str] = []

    class QuiNote(Prise):
        async def faire_relire(self, numero, ref_fournisseur=None):
            tentees.append(numero)  # ne doit jamais être atteint pour une fiche qui dit non

    for nom in ("imprimante", "portail"):
        prise = QuiNote(fiches.FICHES[nom])
        prise.nom = nom
        with pytest.raises(GesteNonPermis) as e:
            await prise.relire_commande("n1")
        assert e.value.geste == "relire une commande" and e.value.prise == nom
    with pytest.raises(GesteNonPermis):
        await PrisePortail().relire_commande("n1")
    assert tentees == []


async def test_relecture_bornee():
    # Panne : trois requêtes exactement, jamais d'exception.
    faux = Faux(lambda d: httpx.ReadTimeout("trop long"))
    prise, pauses = _prise(faux)
    r = await prise.relire_commande("mark-10b-L12", ref_fournisseur=IDENTIFIANT)
    assert r == capacites.Relecture(None, IDENTIFIANT, True)
    assert len(faux.demandes) == 3 and pauses == [0.5, 1.5]

    # Statut inconnu de la caisse : jamais deviné.
    inconnu = {**_corps("10b/313b-relue-en-preparation.json"), "status": "pigeon"}
    faux = Faux(lambda d: httpx.Response(200, json=inconnu))
    prise, _ = _prise(faux)
    assert (await prise.relire_commande("mark-10b-L12", ref_fournisseur=IDENTIFIANT)).lecture_impossible is True

    # Accès refusé : lecture impossible, le journal dit le nom de l'erreur et jamais le jeton.
    messages: list[str] = []
    identifiant = logger.add(lambda m: messages.append(str(m)), level="DEBUG")
    try:
        faux = Faux(lambda d: httpx.Response(401, json={}))
        prise, _ = _prise(faux)
        r = await prise.relire_commande("mark-10b-L12", ref_fournisseur=IDENTIFIANT)
        faux = Faux(lambda d: httpx.ReadTimeout("trop long"))
        prise, _ = _prise(faux)
        await prise.relire_commande("mark-10b-L12", ref_fournisseur=IDENTIFIANT)
    finally:
        logger.remove(identifiant)
    assert r.lecture_impossible is True and r.ou_en_est is None
    assert messages and not any(JETON in m for m in messages)
    assert any("JetonRefuse" in m or "ErreurHubrise" in m for m in messages)


def test_les_mots_du_contrat_sont_fermes():
    assert capacites.OU_EN_EST_RELU == ("pas_encore_partie", "en_caisse", "prete", "finie")
    with pytest.raises(ValueError):
        capacites.Relecture("en_cuisine", None, False)
    capacites.Relecture(None, None, True)


async def test_la_prise_d_essai_relit():
    prise = PriseTest()
    assert (await prise.relire_commande("n1")).ou_en_est == "pas_encore_partie"
    await prise.envoyer_commande({"numero": "n1", "mode": "emporter", "lignes": []})
    r = await prise.relire_commande("n1")
    assert r.ou_en_est == "en_caisse" and r.ref_fournisseur == "T-n1" and r.lecture_impossible is False
    assert (await PriseTest("panne").relire_commande("n1")).lecture_impossible is True
    sans = PriseTest(capacites=dataclasses.replace(fiches.TEST, etapes=fiches.TEST.etapes - {"prete"}))
    with pytest.raises(GesteNonPermis):
        await sans.relire_commande("n1")
