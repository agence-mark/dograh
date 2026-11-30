"""[.mark] Tranche 10B-e : les réglages du changement (contrat § 5) et ce qui reste égal à la base.

« Changer d'un appel à l'autre » (réglage allumé par défaut) : éteint, la recherche d'une commande d'un autre appel est cachée ET refusée à la source (C2). Cacher ne bloque pas :
``retrouver_par_concordance``, la seule lecture d'une commande d'un autre appel, rend ``INDISPONIBLE`` + ``lecture_impossible`` avant toute lecture. Les deux textes des SMS du
changement n'ont pas d'écran dans ce lot (C1) : l'écran Envois garde ses 7 lignes.

Ex. Réglage éteint, Client « Où en est ma commande ? » / Agent « Je n'arrive pas à la retrouver, je vous passe le restaurant. » (jamais « elle n'existe pas »).

| N° | Test | Ce qu'il prouve |
|---|---|---|
| § 5 | ``test_reglages_du_changement_par_defaut`` | sans ligne ou avec : recherche allumée, marque « MODIFICATION COMMANDE EN COURS », filet 2 min |
| § 5 | ``test_changer_eteint_cache_la_recherche`` | réglage faux, par ``charger_pour_l_appel`` : les deux cases cachées ; vue sans la clé : cases égales à la base |
| § 5 | ``test_changer_eteint_bloque_la_recherche`` | réglage faux : ``INDISPONIBLE`` + ``lecture_impossible`` + ``transfert``, aucune lecture ; base qui tombe au réglage : pareil, journal sans téléphone ; réglage vrai : comme avant |
| § 5 | ``test_envois_suivis_hors_ecran`` | l'écran rend 7 lignes, refuse les deux neufs, le schéma en accepte 7 |
| base | ``test_envois_egaux_a_la_base`` | commande ordinaire : la confirmation comme avant, aucun SMS de plus ; « heure changée » avec prénom |
"""

from __future__ import annotations

from datetime import timedelta

import asyncpg
import pytest
from loguru import logger

from api.db.bases_clients import restauration_remise_ecran as ECRAN
from api.db.bases_clients.restauration_reglage import PAR_DEFAUT_DU_MODULE, reglages_du_module
from api.schemas.restauration_salle import EnvoisChanges
from api.services.commande import contrat as K
from api.services.restauration import source_commande as SC
from api.services.restauration.appel_et_memoire import flux
from api.services.restauration.caisse import heure_caisse
from api.services.restauration.envois_et_sms import sms_restauration as sms_resto
from api.services.restauration.envois_et_sms.sms_restauration import Envoi
from api.tests.mark.partie_1 import test_p1f_lot10b_b_retrouver as _retrouver
from api.tests.mark.partie_1.test_p1f_lot10b_b_retrouver import AUTRE_TEL, TEL, poser, retrouver, source_de
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import premiere_commande

base_essai, base_prete, commerce, monde = _retrouver.base_essai, _retrouver.base_prete, _retrouver.commerce, _retrouver.monde  # les fixtures du monde de la tranche 10B-b, reprises telles quelles

ANNULER = "annuler_une_commande_enregistree"


async def _regler(m, **colonnes) -> None:
    sets = ", ".join(f"{k} = ${i + 2}" for i, k in enumerate(colonnes))
    if not await m.c.fetchval(f"UPDATE mark.resto_reglage SET {sets} WHERE site_id = $1 RETURNING 1", m.a, *colonnes.values()):
        await m.c.execute("INSERT INTO mark.resto_reglage (site_id) VALUES ($1)", m.a)
        await m.c.execute(f"UPDATE mark.resto_reglage SET {sets} WHERE site_id = $1", m.a, *colonnes.values())


# --------------------------------------------------------------------------- § 5


async def test_reglages_du_changement_par_defaut(monde):
    voulu = {"changer_d_un_appel_a_l_autre": True, "marque_modification": "MODIFICATION COMMANDE EN COURS", "filet_retenue_min": 2}
    await monde.c.execute("DELETE FROM mark.resto_reglage WHERE site_id = $1", monde.a)
    sans_ligne = await reglages_du_module(monde.c, monde.a)
    assert {k: sans_ligne[k] for k in voulu} == voulu and {k: PAR_DEFAUT_DU_MODULE[k] for k in voulu} == voulu, sans_ligne
    await monde.c.execute("INSERT INTO mark.resto_reglage (site_id) VALUES ($1)", monde.a)
    avec_ligne = await reglages_du_module(monde.c, monde.a)
    assert {k: avec_ligne[k] for k in voulu} == voulu, avec_ligne


async def test_changer_eteint_cache_la_recherche(monde):
    for allume in (False, True):
        await _regler(monde, changer_d_un_appel_a_l_autre=allume)
        _, objets = await source_de(monde).charger_pour_l_appel()  # par le chargement de l'appel, jamais une fiche écrite à la main
        assert objets["retrouver"] is allume, objets
        cachees = K.cases_cachees(K.vue_de_l_appel({K.CLE_DES_OBJETS: objets}))
        assert ({K.CASE_RETROUVER, ANNULER} <= cachees) is (not allume), cachees
        if allume:
            assert not ({K.CASE_RETROUVER, ANNULER} & cachees), cachees
    # une vue sans la clé (le banc, les rendus) : cases égales à la base, aucun défaut réécrit
    sans = K.cases_cachees(K.vue_de_l_appel({K.CLE_DES_OBJETS: {"choix": True}}))
    avec = K.cases_cachees(K.vue_de_l_appel({K.CLE_DES_OBJETS: {"choix": True, "retrouver": True}}))
    assert sans == avec and not ({K.CASE_RETROUVER, ANNULER} & sans), sans


async def test_changer_eteint_bloque_la_recherche(monde, monkeypatch):
    await poser(monde, "L12")
    lues: list[int] = []
    lire = SC.commandes_du_jour_de_service

    async def comptee(*a, **k):
        lues.append(1)
        return await lire(*a, **k)

    monkeypatch.setattr(SC, "commandes_du_jour_de_service", comptee)
    demande = {"numero_de_commande": "L12", "prenom": "Karim"}

    await _regler(monde, changer_d_un_appel_a_l_autre=False)
    direct = await source_de(monde).retrouver_par_concordance(demande, telephone_affiche=AUTRE_TEL, exclure_appel=None)
    assert direct.statut == "INDISPONIBLE" and direct.faits == {"lecture_impossible": True} and lues == [], direct
    par_le_moteur = await retrouver(monde, demande)
    assert par_le_moteur.statut == "INDISPONIBLE" and par_le_moteur.faits["lecture_impossible"] is True and "transfert" in par_le_moteur.faits and lues == [], par_le_moteur

    # la base qui tombe à la lecture du réglage : lecture impossible, jamais « introuvable », journal sans téléphone
    await _regler(monde, changer_d_un_appel_a_l_autre=True)

    async def tombee(*_a, **_k):
        raise asyncpg.InterfaceError(f"connexion perdue pour Karim {TEL}")

    monkeypatch.setattr(SC, "reglages_du_module", tombee)
    journal: list[str] = []
    jeton = logger.add(lambda m: journal.append(str(m)), level="DEBUG")
    try:
        panne = await retrouver(monde, demande)
    finally:
        logger.remove(jeton)
    assert panne.statut == "INDISPONIBLE" and panne.faits["lecture_impossible"] is True and lues == [], panne
    assert "Karim" not in "\n".join(journal) and TEL[-8:] not in "\n".join(journal), journal
    monkeypatch.undo()
    monkeypatch.setattr(SC, "commandes_du_jour_de_service", comptee)

    # réglage vrai : comme avant, la commande est retrouvée
    ok = await retrouver(monde, demande)
    assert ok.statut == "OK" and lues == [1], ok


async def test_envois_suivis_hors_ecran(monde):
    lignes = await ECRAN.envois_pour_l_ecran(monde.c, monde.a)
    assert len(lignes) == 7 and not {"commande_modifiee", "commande_annulee"} & {l["declencheur"] for l in lignes}, [l["declencheur"] for l in lignes]
    assert set(ECRAN.ENVOIS_QUI_SUIVENT) == {"commande_modifiee", "commande_annulee"} and not set(ECRAN.ENVOIS_QUI_SUIVENT) & set(ECRAN.ENVOIS)
    for d in ("commande_modifiee", "commande_annulee"):
        with pytest.raises(ValueError, match="declencheur"):
            await ECRAN.ecrire_les_envois(monde.c, monde.a, [{"declencheur": d, "actif": True}], "essai")
    sept = [{"declencheur": d, "actif": False} for d in ECRAN.ENVOIS]
    assert len(EnvoisChanges(envois=sept).envois) == 7


# --------------------------------------------------------------------------- base


async def test_envois_egaux_a_la_base(essai_de, monkeypatch):
    envoyes: list[dict] = []

    async def faux(organization_id, destinataire, modele, fiche, cle_unique):
        envoyes.append({"a": destinataire, "modele": modele, "fiche": fiche, "cle": cle_unique})
        return Envoi.PARTI

    async def emettre(*a, **k):
        return None

    monkeypatch.setattr(sms_resto, "envoyer_un_sms", faux)
    monkeypatch.setattr(flux, "emettre", emettre)
    e1, numero, court = await premiere_commande(essai_de, envoyer=False)
    c, site = e1.monde.c, e1.monde.a
    await c.execute("INSERT INTO mark.resto_envoi (site_id, type, declencheur, texte, actif) VALUES ($1, 'sms', 'commande_enregistree', 'Merci {{prenom}} {{numero_court}} {{heure}}', true)", site)
    await c.execute("INSERT INTO mark.resto_envoi (site_id, type, declencheur, texte, actif) VALUES ($1, 'sms', 'heure_changee', 'Prête à {{heure}} {{prenom}}', true)", site)
    await e1.finir_l_appel()
    # une commande ordinaire (sans ``remplace``) : la confirmation, comme avant, et rien de plus
    assert [e["cle"].split(":")[0] for e in envoyes] == ["commande_enregistree"], envoyes
    assert set(envoyes[0]["fiche"]) == {"prenom", "numero_court", "heure", "quand"} and envoyes[0]["fiche"]["numero_court"] == court, envoyes
    # l'heure changée par la caisse : le SMS de la même porte, avec le prénom qu'il omettait
    avant = (await c.fetchrow("SELECT heure_annoncee, prenom FROM mark.resto_commande WHERE numero::text = $1", numero))
    assert await heure_caisse.appliquer_l_heure(c, 990001, site, numero, avant["heure_annoncee"] + timedelta(minutes=10)) is True
    dernier = envoyes[-1]
    assert dernier["cle"].startswith(f"heure_changee:{site}:{numero}:") and dernier["fiche"]["prenom"] == avant["prenom"] and dernier["modele"] == "Prête à {{heure}} {{prenom}}", envoyes
    assert [e["cle"].split(":")[0] for e in envoyes] == ["commande_enregistree", "heure_changee"], envoyes
