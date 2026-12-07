"""[.mark] Clôture du moteur, lot 3, P14 (00-principes, 03-envoi-et-alertes § A et § F, INV-23) : SMS et courriel au restaurant passent derrière un réglage du site,
éteint par défaut. Le portail reste toujours écrit ; le ticket en cuisine aussi pour les graves (A-2) ; .mark reçoit toujours ses pannes (A-3).

Exemple : commande déjà en cuisine, le client rappelle : « mon fils est allergique aux noix ». L'alerte apparaît au portail et sort en cuisine ; SMS au restaurant seulement
s'il l'a allumé, courriel aussi.

| Test | Ce qu'il prouve |
|---|---|
| ``test_par_defaut_ni_sms_ni_courriel_le_portail_toujours`` | réglage jamais touché : l'alerte est au portail, aucun SMS ni courriel au restaurant |
| ``test_le_sms_allume_seul`` / ``test_le_courriel_allume_seul`` | chaque canal suit son propre réglage |
| ``test_une_panne_de_mark_va_a_mark_meme_eteint`` | « la caisse ne répond pas » éteint : le courriel part à .mark seul ; allumé : au restaurant et à .mark |
| ``test_eteint_la_grave_garde_le_portail_et_le_ticket`` | allergie dite au rappel, tout éteint : portail et ticket en cuisine, rien d'autre |
| ``test_eteint_la_commande_a_saisir_garde_son_ticket`` | refus de la caisse, tout éteint : le ticket de la commande à saisir sort |
| ``test_les_alertes_au_texte_propre_suivent_le_reglage`` | ticket non imprimé, annulation perdue, tenue par la caisse, écart de total, total non relu (panne : .mark seul) |
| ``test_l_alerte_sans_commande_suit_le_reglage`` | « introuvable » : portail seul ; « panne de base » : .mark seul |
| ``test_l_ecran_rend_et_ecrit_les_deux_reglages`` | l'écran rend faux par défaut, écrit et relit ; un ``null`` est refusé (422) |
| ``test_la_migration_des_deux_reglages_monte_et_descend`` | colonnes faux par défaut sur une ligne existante, descente et remontée |
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from api.db.bases_clients import restauration_liaison as liaison_db
from api.db.bases_clients.restauration_ecran import ecrire_les_reglages, reglages_pour_l_ecran
from api.schemas.restauration_ecran import ReglageChange
from api.services.restauration.caisse import annulation_caisse as AN
from api.services.restauration.caisse import envoi_caisse as EC
from api.services.restauration.caisse import tickets as TK
from api.services.restauration.caisse.prises import imprimante_cloudprnt as CP
from api.services.restauration.envois_et_sms import sms_restauration as sms_resto
from api.tests.mark.partie_1.test_cloture_l2_invariants import _enregistree
from api.tests.mark.equipe_commun import sans_preparation_des_organisations  # noqa: F401
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401
from api.tests.mark.test_contacts_portail import seconde_base  # noqa: F401
from api.tests.mark.test_restauration_reservation import salle  # noqa: F401

ORGANISATION = 7


class _Canaux:
    """Ce qui part par SMS au restaurant et par courriel (avec la portée du courriel : ``organisation``, ``tous`` ou ``mark``)."""

    def __init__(self, monkeypatch):
        self.sms: list[str] = []
        self.courriels: list[tuple[str, str]] = []

        async def numeros(_c, _etablissement):
            return ["+33600000001"]

        async def envoyer(_organisation, _destinataire, modele, _fiche, _cle):
            self.sms.append(modele)
            return sms_resto.Envoi.PARTI

        monkeypatch.setattr(sms_resto, "numeros_du_gerant", numeros)
        monkeypatch.setattr(sms_resto, "envoyer_un_sms", envoyer)

    async def secours(self, _organisation, sujet, _texte):
        self.courriels.append((sujet, EC._PORTEE_DU_SECOURS.get()))
        return ["destinataire"]

    def portees(self) -> list[str]:
        return [p for _, p in self.courriels]


async def _regler(e, **valeurs) -> None:
    await ecrire_les_reglages(e.monde.c, e.monde.a, {"reglage": valeurs}, "essai")


async def _au_portail(e, raison: str) -> int:
    return await e.monde.c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE site_id = $1 AND raison = $2", e.monde.a, raison)


async def test_par_defaut_ni_sms_ni_courriel_le_portail_toujours(essai_de, monkeypatch):
    e, numero = await _enregistree(essai_de)
    canaux = _Canaux(monkeypatch)
    await EC.alerter(e.monde.c, ORGANISATION, e.monde.a, numero, canaux.secours, "prete_annulee")
    assert await _au_portail(e, "prete_annulee") == 1
    assert (canaux.sms, canaux.courriels) == ([], []), (canaux.sms, canaux.courriels)


async def test_le_sms_allume_seul(essai_de, monkeypatch):
    e, numero = await _enregistree(essai_de)
    canaux = _Canaux(monkeypatch)
    await _regler(e, sms_au_restaurant=True)
    await EC.alerter(e.monde.c, ORGANISATION, e.monde.a, numero, canaux.secours, "prete_annulee")
    assert len(canaux.sms) == 1 and canaux.courriels == [], (canaux.sms, canaux.courriels)


async def test_le_courriel_allume_seul(essai_de, monkeypatch):
    e, numero = await _enregistree(essai_de)
    canaux = _Canaux(monkeypatch)
    await _regler(e, courriel_au_restaurant=True)
    await EC.alerter(e.monde.c, ORGANISATION, e.monde.a, numero, canaux.secours, "prete_annulee")
    assert canaux.sms == [] and canaux.portees() == ["organisation"], (canaux.sms, canaux.courriels)


async def test_une_panne_de_mark_va_a_mark_meme_eteint(essai_de, monkeypatch):
    """A-3 : .mark est toujours prévenu de ses pannes ; le restaurant seulement s'il a allumé le courriel."""
    e, numero = await _enregistree(essai_de)
    canaux = _Canaux(monkeypatch)
    await EC.alerter(e.monde.c, ORGANISATION, e.monde.a, numero, canaux.secours, "la caisse ne répond pas")
    assert canaux.portees() == ["mark"] and canaux.sms == [], (canaux.sms, canaux.courriels)
    await _regler(e, courriel_au_restaurant=True)
    await EC.alerter(e.monde.c, ORGANISATION, e.monde.a, numero, canaux.secours, "la caisse ne répond pas")
    assert canaux.portees() == ["mark", "organisation", "mark"], canaux.courriels  # P3 (lot propreté, note du 04/12 § 2a, Q-N1 ; décision d'Evan du 05/12) : le restaurant lit son courriel complet (portée « organisation »), .mark reçoit un envoi court à part (portée « mark »)


async def test_eteint_la_grave_garde_le_portail_et_le_ticket(essai_de, monkeypatch):
    """Commande déjà en cuisine / Client « mon fils est allergique aux noix » : portail et ticket en cuisine ; ni SMS ni courriel (rien d'allumé)."""
    e, numero = await _enregistree(essai_de)
    canaux = _Canaux(monkeypatch)
    await liaison_db.poser_imprimante(e.monde.c, e.monde.a, "jeton-p14")
    imprimante = await liaison_db.imprimante_par_jeton(e.monde.c, "jeton-p14")
    from api.services.restauration.caisse.envoi_a_la_fin import alerter_l_allergie_de_l_appel

    await alerter_l_allergie_de_l_appel(e.monde.c, ORGANISATION, str(e.ctx.run_id), numero, "noix", canaux.secours)
    assert await _au_portail(e, EC.RAISON_ALLERGIE_NON_TRANSMISE) == 1
    offert = await CP.interroger(e.monde.c, None, imprimante, {"statusCode": "200 OK"})
    assert offert.get("jobReady") and liaison_db.est_un_ticket_d_alerte(offert.get("jobToken")), offert
    assert (canaux.sms, canaux.courriels) == ([], []), (canaux.sms, canaux.courriels)


async def test_eteint_la_commande_a_saisir_garde_son_ticket(essai_de, monkeypatch):
    e, numero = await _enregistree(essai_de)
    canaux = _Canaux(monkeypatch)
    await liaison_db.poser_imprimante(e.monde.c, e.monde.a, "jeton-p14")
    await EC.alerter(e.monde.c, ORGANISATION, e.monde.a, numero, canaux.secours, "refus de la caisse : stock")
    assert await liaison_db.le_ticket(e.monde.c, e.monde.a, numero) is not None
    assert (canaux.sms, canaux.courriels) == ([], []), (canaux.sms, canaux.courriels)


@pytest.mark.parametrize("quoi", ["ticket_non_imprime", "annulation_perdue", "echouee_tenue_par_la_caisse", "ecart_de_total", "total_non_relu"])
async def test_les_alertes_au_texte_propre_suivent_le_reglage(essai_de, monkeypatch, quoi):
    """Éteint : au portail seulement (le total non relu, panne de .mark : courriel à .mark seul) ; allumé : au restaurant aussi."""
    e, numero = await _enregistree(essai_de)
    canaux = _Canaux(monkeypatch)

    async def dire():
        if quoi == "ticket_non_imprime":
            await TK._dire_le_ticket_non_imprime(e.monde.c, ORGANISATION, e.monde.a, numero, canaux.secours)
        elif quoi == "annulation_perdue":
            await AN._alerter(e.monde.c, ORGANISATION, e.monde.a, numero, 3, canaux.secours)
        elif quoi == "echouee_tenue_par_la_caisse":
            await AN._alerter(e.monde.c, ORGANISATION, e.monde.a, numero, 0, canaux.secours, AN.RAISON_ECHOUEE_TENUE_PAR_LA_CAISSE)
        elif quoi == "ecart_de_total":
            await EC._prevenir_d_un_ecart_de_total(e.monde.c, ORGANISATION, e.monde.a, numero, canaux.secours, 1250, 1300)
        else:
            await EC._prevenir_d_un_total_non_relu(e.monde.c, ORGANISATION, e.monde.a, numero, canaux.secours)

    await dire()
    assert canaux.sms == [] and canaux.portees() == (["mark"] if quoi == "total_non_relu" else []), (canaux.sms, canaux.courriels)
    await _regler(e, courriel_au_restaurant=True)
    canaux.courriels.clear()
    await dire()
    assert canaux.portees() == (["organisation", "mark"] if quoi == "total_non_relu" else ["organisation"])  # P3 : le restaurant ET .mark, deux envois, canaux.courriels


async def test_l_alerte_sans_commande_suit_le_reglage(essai_de, monkeypatch):
    """« introuvable » (le client n'a pas retrouvé sa commande) : portail seul ; « panne de base » : panne de .mark, courriel à .mark seul."""
    e, _ = await _enregistree(essai_de)
    canaux = _Canaux(monkeypatch)
    await EC.alerter_sans_commande(e.monde.c, ORGANISATION, e.monde.a, "introuvable", canaux.secours, telephone="+33611111111", cle="p14-introuvable")
    assert await _au_portail(e, "introuvable") == 1
    assert (canaux.sms, canaux.courriels) == ([], []), (canaux.sms, canaux.courriels)
    await EC.alerter_sans_commande(e.monde.c, ORGANISATION, e.monde.a, "panne_de_base", canaux.secours, telephone="+33611111111", cle="p14-panne")
    assert canaux.sms == [] and canaux.portees() == ["mark"], (canaux.sms, canaux.courriels)


async def test_l_ecran_rend_et_ecrit_les_deux_reglages(essai_de):
    e, _ = await _enregistree(essai_de)
    lu = (await reglages_pour_l_ecran(e.monde.c, e.monde.a))["reglage"]
    assert (lu["sms_au_restaurant"], lu["courriel_au_restaurant"]) == (False, False)
    await _regler(e, sms_au_restaurant=True, courriel_au_restaurant=True)
    lu = (await reglages_pour_l_ecran(e.monde.c, e.monde.a))["reglage"]
    assert (lu["sms_au_restaurant"], lu["courriel_au_restaurant"]) == (True, True)
    assert ReglageChange.model_validate({"sms_au_restaurant": False}).sms_au_restaurant is False
    for champ in ("sms_au_restaurant", "courriel_au_restaurant"):
        with pytest.raises(ValidationError):  # le lot 6 : un null explicite donne 422, jamais 200 sans rien changer
            ReglageChange.model_validate({champ: None})


async def test_la_migration_des_deux_reglages_monte_et_descend(base_prete):
    from api.db.bases_clients import connexion as schema
    from api.tests.mark.partie_1.aides_briques import descendre_jusqu_a

    c = await schema.connecter_proprietaire(base_prete)
    try:
        await c.execute("INSERT INTO mark.entreprise (raison_sociale) VALUES ('E')")
        site = await c.fetchval("INSERT INTO mark.site (entreprise_id, cle, nom) SELECT id, 'a', 'A' FROM mark.entreprise LIMIT 1 RETURNING id")
        for _ in range(2):  # la descente se rejoue
            await descendre_jusqu_a(c, 72)
        colonnes = "SELECT count(*) FROM information_schema.columns WHERE table_schema = 'mark' AND table_name = 'resto_reglage' AND column_name IN ('sms_au_restaurant', 'courriel_au_restaurant')"
        assert await c.fetchval(colonnes) == 0
        await c.execute("INSERT INTO mark.resto_reglage (site_id) VALUES ($1)", site)  # une ligne d'avant la montée
        assert 72 in await schema.appliquer_migrations(c)
        assert await c.fetchval(colonnes) == 2
        assert tuple(await c.fetchrow("SELECT sms_au_restaurant, courriel_au_restaurant FROM mark.resto_reglage WHERE site_id = $1", site)) == (False, False)
    finally:
        await c.close()
