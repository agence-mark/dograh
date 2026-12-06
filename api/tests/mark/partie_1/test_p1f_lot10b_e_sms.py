"""[.mark] Tranche 10B-e : les deux SMS au client quand une commande change ou qu'un autre appel l'annule (X22, C1 à C8 de la fiche).

Le SMS suit le réglage de la confirmation (``commande_enregistree`` allumé : aucun bouton de plus), part UNE fois, au téléphone de la COMMANDE (jamais de l'appelant ni
du numéro redit sur la neuve), seulement quand c'est vrai (jamais « annulée » sur une prête ou une annulation que la caisse n'a pas reçue). Textes : celui du restaurant
en base pour ce déclencheur, sinon celui du catalogue ; le code ne remplit que les trous. Jamais à la voix, jamais au modèle.

Ex. Client « Ajoutez un Coca. » / SMS (confirmation allumée) « Bonjour Karim, votre commande L12 est modifiée : 25,00 €, prête à 19:30. », une fois, au téléphone de la L12.

Sans modèle ni tiers : ``envoyer_un_sms`` est remplacé par un enregistreur écrit ICI (jamais importé), qui rend ``DEJA_FAIT`` sur une clé déjà vue. Les déclencheurs sont écrits
en chaînes (jamais par les constantes neuves) : le test est rouge par son assertion, pas par une ``AttributeError``.

| N° | Test | Ce qu'il prouve |
|---|---|---|
| X22 | ``test_sms_du_changement_suit_la_confirmation`` | éteint : rien ; allumé : un ``commande_modifiee`` (texte en base, sinon défaut), jamais ``commande_enregistree`` en plus |
| X22 | ``test_sms_du_changement_une_fois_par_neuve`` | fin, filet, fin rejouée : un SMS ; deux changements : deux ; ancienne retirée : jamais « annulée » (C4) ; annulation d'un autre appel sur l'ancienne : un seul, « modifiée » (C6) |
| X22 | ``test_sms_rien_si_la_neuve_ne_part_pas`` | ancienne relue prête : neuve annulée, aucun SMS ; neuve sans heure annoncée : « modifiée » avec « heure à confirmer » (Q4-3 remplace C8) |
| X22 | ``test_sms_au_telephone_de_la_commande`` | retrouvée depuis un autre téléphone : « modifiée » et « annulée » au téléphone de la commande, jamais celui de l'appelant ni le numéro redit sur la neuve (C5) ; non mobile : refusé |
| X22 | ``test_sms_de_l_annulation_d_un_autre_appel`` | réglée à la fin : un SMS ; prête, ou caisse qui n'a pas reçu : aucun ; jamais envoyée : un ; commande de CET appel : aucun ; filet puis fin : un seul |
| X22 | ``test_sms_cloisonne`` | l'interrupteur et le texte d'un autre établissement ne servent pas celui-ci (``site_id``) |
"""

from __future__ import annotations

import re
import uuid

import pytest

from api.services.actions_communes import conversation as CONV
from api.services.actions_communes.euros import en_euros
from api.services.restauration.appel_et_memoire import flux
from api.services.restauration.caisse import envoi_a_la_fin as FIN
from api.services.restauration.caisse.prises.capacites import Relecture
from api.services.restauration.envois_et_sms import envois
from api.services.restauration.envois_et_sms import sms_restauration as sms_resto
from api.services.restauration.envois_et_sms.sms_restauration import Envoi
from api.tests.mark.partie_1 import test_p1f_lot10b_b_retrouver as _retrouver
from api.tests.mark.partie_1.porte_essai import Essai
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import (
    CASE_ANNULER,
    changer,
    ligne,
    lignes_de_l_appel,
    premiere_commande,
    retrouver,
    second_appel,
)
from api.tests.mark.partie_1.test_p1f_lot10b_c_fin_et_filet import _le_filet, _alertes

base_essai, base_prete, commerce, monde = _retrouver.base_essai, _retrouver.base_prete, _retrouver.commerce, _retrouver.monde  # les fixtures du monde à deux établissements, reprises telles quelles

MODIFIEE, ANNULEE, ENREGISTREE = "commande_modifiee", "commande_annulee", "commande_enregistree"
DEFAUT_MODIFIEE = "Bonjour {{prenom}}, votre commande {{numero_court}} est modifiée : {{total}}, prête à {{heure}}."
DEFAUT_ANNULEE = "Bonjour {{prenom}}, votre commande {{numero_court}} est annulée."


@pytest.fixture
def envoyes(monkeypatch):
    """L'enregistreur : ``(destinataire, modèle, fiche, clé)`` de chaque SMS demandé ; un tiers n'est jamais appelé."""
    liste: list[dict] = []

    async def faux(organization_id, destinataire, modele, fiche, cle_unique):
        if cle_unique in {e["cle"] for e in liste}:
            return Envoi.DEJA_FAIT
        liste.append({"org": organization_id, "a": destinataire, "modele": modele, "fiche": fiche, "cle": cle_unique})
        return Envoi.PARTI

    async def emettre(*a, **k):
        return None

    monkeypatch.setattr(sms_resto, "envoyer_un_sms", faux)
    monkeypatch.setattr(flux, "emettre", emettre)
    return liste


async def _poser(c, site, declencheur, texte, actif=True):
    await c.execute("INSERT INTO mark.resto_envoi (site_id, type, declencheur, texte, actif) VALUES ($1, 'sms', $2, $3, $4)", site, declencheur, texte, actif)


async def _allumer_la_confirmation(e):
    await _poser(e.monde.c, e.monde.a, ENREGISTREE, "Merci {{prenom}}, {{numero_court}} à {{heure}}")


def _de(envoyes, declencheur: str) -> list[dict]:
    return [e for e in envoyes if e["cle"].startswith(declencheur + ":")]


# --------------------------------------------------------------------------- X22


@pytest.mark.parametrize("cas", ["eteint", "texte_en_base", "texte_par_defaut"])
async def test_sms_du_changement_suit_la_confirmation(essai_de, envoyes, cas):
    e1, ancienne, court = await premiere_commande(essai_de)
    c, site = e1.monde.c, e1.monde.a
    if cas != "eteint":
        await _allumer_la_confirmation(e1)
    if cas == "texte_en_base":
        await _poser(c, site, MODIFIEE, "Modifiée {{numero_court}} : {{total}} à {{heure}} ({{prenom}})", actif=False)
    envoyes.clear()
    e2 = await second_appel(e1)
    await changer(e2)
    await e2.finir_l_appel()
    if cas == "eteint":
        assert envoyes == [], envoyes  # le défaut : rien ne part
        return
    assert _de(envoyes, ENREGISTREE) == [], envoyes  # jamais « commande enregistrée » en plus
    (sms,) = _de(envoyes, MODIFIEE)
    neuve = (await lignes_de_l_appel(e2))[0]
    assert sms["cle"].startswith(f"{MODIFIEE}:{site}:") and sms["a"] == (await ligne(e2, ancienne))["telephone"], sms
    assert sms["modele"] == ("Modifiée {{numero_court}} : {{total}} à {{heure}} ({{prenom}})" if cas == "texte_en_base" else DEFAUT_MODIFIEE), sms
    assert sms["fiche"]["numero_court"] == court and sms["fiche"]["total"] == en_euros(neuve["total"]), sms
    assert re.fullmatch(r"\d\d:\d\d", sms["fiche"]["heure"]) and sms["fiche"]["prenom"] == (await ligne(e2, ancienne))["prenom"], sms


async def test_sms_du_changement_une_fois_par_neuve(essai_de, envoyes):
    e1, ancienne, _ = await premiere_commande(essai_de)
    await _allumer_la_confirmation(e1)
    envoyes.clear()
    e2 = await second_appel(e1)
    await changer(e2)
    await e2.finir_l_appel()
    await _le_filet(e2)
    await e2.finir_l_appel()  # la fin jouée deux fois
    assert len(_de(envoyes, MODIFIEE)) == 1 and (await ligne(e2, ancienne))["statut"] == "annulee", envoyes
    assert _de(envoyes, ANNULEE) == [], envoyes  # C4 : l'ancienne retirée par la neuve est MODIFIÉE, jamais « annulée »

    # deux changements, deux SMS (une neuve = une version)
    e3 = await second_appel(e1)
    await changer(e3)
    await e3.finir_l_appel()
    assert len(_de(envoyes, MODIFIEE)) == 2 and _de(envoyes, ANNULEE) == [], envoyes


async def test_sms_du_changement_quand_l_ancienne_porte_une_annulation_d_un_autre_appel(essai_de, envoyes):
    """C6 : la neuve part (elle est vivante en cuisine) ; l'annulation demandée sur l'ancienne ne passe plus par le réglage : un seul SMS, « modifiée »."""
    e1, ancienne, _ = await premiere_commande(essai_de)
    await _allumer_la_confirmation(e1)
    envoyes.clear()
    e2 = await second_appel(e1)
    await changer(e2)
    await e1.monde.c.execute("UPDATE mark.resto_commande SET annulation_demandee_par = 'un-autre-appel', annulation_demandee_le = now() WHERE numero = $1", uuid.UUID(ancienne))  # décor (clôture lot 1) : l'horloge que le statut exige (063)
    await e2.finir_l_appel()
    await _le_filet(e2)
    assert len(_de(envoyes, MODIFIEE)) == 1 and _de(envoyes, ANNULEE) == [], envoyes


async def test_sms_rien_si_la_neuve_ne_part_pas(essai_de, envoyes, monkeypatch):
    _alertes(monkeypatch)
    e1, ancienne, _ = await premiere_commande(essai_de)
    await _allumer_la_confirmation(e1)
    envoyes.clear()

    async def relue_prete(numero, ref_fournisseur=None):  # 313d : HubRise « awaiting_collection »
        return Relecture("prete", ref_fournisseur or f"T-{str(numero)[:8]}", False)

    e2 = await second_appel(e1)
    await changer(e2)
    relue = e2.source.prise.faire_relire
    e2.source.prise.faire_relire = relue_prete
    await e2.finir_l_appel()
    assert (await lignes_de_l_appel(e2))[0]["statut"] == "annulee" and envoyes == [], envoyes  # la neuve ne part pas : aucun SMS
    e2.source.prise.faire_relire = relue


async def test_sms_rien_si_pas_d_heure_annoncee(essai_de, envoyes):
    """C8 : une neuve sans heure annoncée ne dit jamais « prête à . ». Changé par décision (règle 2) : Q4-3 (Pierre, 03/12 15 h 05) et V-6 (Evan) : la commande sans heure a son SMS
    « modifiée », la même phrase réglée avec « heure à confirmer » à la place de l'heure (plus le silence d'avant) ; jamais un trou vide ni une heure inventée."""
    e1, ancienne, _ = await premiere_commande(essai_de)
    await _allumer_la_confirmation(e1)
    envoyes.clear()
    e3 = await second_appel(e1)
    await changer(e3)
    await e1.monde.c.execute("UPDATE mark.resto_commande SET heure_annoncee = NULL WHERE appel_id = $1", str(e3.ctx.run_id))
    await e3.finir_l_appel()
    (modifiee,) = _de(envoyes, MODIFIEE)
    assert _de(envoyes, ENREGISTREE) == [], envoyes
    assert modifiee["fiche"]["heure"] == FIN.HEURE_A_CONFIRMER and "heure à confirmer" in modifiee["fiche"]["heure"], modifiee
    assert not re.search(r"\d", modifiee["fiche"]["heure"]), modifiee   # jamais une heure inventée


async def test_sms_au_telephone_de_la_commande(essai_de, envoyes):
    e1, ancienne, court = await premiere_commande(essai_de)
    await _allumer_la_confirmation(e1)
    await _poser(e1.monde.c, e1.monde.a, ANNULEE, "Annulée {{numero_court}} ({{prenom}})", actif=False)
    envoyes.clear()
    c = e1.monde.c
    proprietaire = (await ligne(e1, ancienne))["telephone"]
    autre, redit = "+33611111111", "+33622222222"
    e2 = Essai(e1.monde, e1.monkeypatch, appelant=autre)
    e2.source.prise = e1.source.prise
    prenom = (await ligne(e1, ancienne))["prenom"]
    from api.services.commande import contrat as K
    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import REGINA

    await e2.tour(f"c'est {prenom}, pour la commande {court}", **{K.CASE_RETROUVER: {"numero_de_commande": court, "prenom": prenom}})
    await e2.tour("et une regina en plus", ajouter=[REGINA])
    await c.execute("UPDATE mark.resto_commande SET telephone = $2 WHERE appel_id = $1", str(e2.ctx.run_id), redit)  # le numéro redit pendant l'appel sur la neuve
    await e2.finir_l_appel()
    (modifiee,) = _de(envoyes, MODIFIEE)
    assert modifiee["a"] == proprietaire and redit not in str(envoyes) and autre not in str(envoyes), envoyes

    # un numéro qui n'est pas un mobile français : refusé, rien ne part (le vrai contrôle du numéro, hors de l'enregistreur)
    e1.monkeypatch.undo()
    assert await envois.envoyer_et_dire_pourquoi(c, 990001, e1.monde.a, MODIFIEE, "+33140000000", {"prenom": "X", "numero_court": "L1", "total": "1,00 €", "heure": "12:00"}, "x") is Envoi.REFUSEE


async def test_sms_de_l_annulation_au_telephone_de_la_commande(essai_de, envoyes):
    """C5 : l'annulation, demandée depuis un autre téléphone, part au téléphone de la commande annulée et avec son prénom."""
    from api.services.commande import contrat as K

    e1, ancienne, court = await premiere_commande(essai_de)
    await _allumer_la_confirmation(e1)
    await _poser(e1.monde.c, e1.monde.a, ANNULEE, "Annulée {{numero_court}} ({{prenom}})", actif=False)
    envoyes.clear()
    proprietaire, prenom, autre = (await ligne(e1, ancienne))["telephone"], (await ligne(e1, ancienne))["prenom"], "+33611111111"
    e3 = Essai(e1.monde, e1.monkeypatch, appelant=autre)
    e3.source.prise = e1.source.prise
    await e3.tour(f"c'est {prenom}, pour la commande {court}", **{K.CASE_RETROUVER: {"numero_de_commande": court, "prenom": prenom}})
    await e3.tour("j'annule", **{CASE_ANNULER: True})
    q = CONV.question_de(e3.p)
    await e3.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    await e3.finir_l_appel()
    (annulee,) = _de(envoyes, ANNULEE)
    assert annulee["a"] == proprietaire and annulee["fiche"]["prenom"] == prenom and annulee["cle"].endswith(":annulee"), envoyes
    assert annulee["modele"] == "Annulée {{numero_court}} ({{prenom}})" and autre not in str(envoyes), envoyes  # le texte du restaurant, quand il en a écrit un


async def test_sms_de_l_annulation_d_un_autre_appel(essai_de, envoyes, monkeypatch):
    _alertes(monkeypatch)
    e1, ancienne, court = await premiere_commande(essai_de)
    await _allumer_la_confirmation(e1)
    envoyes.clear()

    async def annuler_chez(e, numero):
        await retrouver(e)
        await e.tour("j'annule ma commande", **{CASE_ANNULER: True})
        q = CONV.question_de(e.p)
        await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})

    # réglée à la fin de l'appel qui l'a demandée, puis par le filet : un seul SMS, au téléphone de la commande
    e2 = await second_appel(e1)
    await annuler_chez(e2, ancienne)
    await e2.finir_l_appel()
    await _le_filet(e2)
    (sms,) = _de(envoyes, ANNULEE)
    assert sms["cle"] == f"{ANNULEE}:{e1.monde.a}:{ancienne}:annulee" and sms["modele"] == DEFAUT_ANNULEE, sms
    assert sms["a"] == (await ligne(e2, ancienne))["telephone"] and sms["fiche"]["numero_court"] == court, sms
    assert _de(envoyes, MODIFIEE) == [], envoyes


async def test_sms_de_l_annulation_pas_dit_sur_une_prete(essai_de, envoyes, monkeypatch):
    """Relue prête chez la caisse : l'annulation part quand même (contrat § 3), mais « annulée » serait faux : aucun SMS."""
    _alertes(monkeypatch)
    e1, ancienne, _ = await premiere_commande(essai_de)
    await _allumer_la_confirmation(e1)
    envoyes.clear()

    async def relue_prete(numero, ref_fournisseur=None):
        return Relecture("prete", ref_fournisseur or f"T-{str(numero)[:8]}", False)

    e2 = await second_appel(e1)
    await retrouver(e2)
    await e2.tour("j'annule ma commande", **{CASE_ANNULER: True})
    q = CONV.question_de(e2.p)
    await e2.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    e2.source.prise.faire_relire = relue_prete
    await e2.finir_l_appel()
    assert e2.source.prise.annulees == [ancienne] and envoyes == [], envoyes


async def test_sms_de_l_annulation_pas_dit_quand_la_caisse_n_a_pas_recu(essai_de, envoyes, monkeypatch):
    """L'annulation reste « à dire » à la caisse (rejouée plus tard par le filet) : aucun SMS, jamais un faux « annulée »."""
    _alertes(monkeypatch)
    e1, ancienne, _ = await premiere_commande(essai_de)
    await _allumer_la_confirmation(e1)
    envoyes.clear()
    e2 = await second_appel(e1)
    await retrouver(e2)
    await e2.tour("j'annule ma commande", **{CASE_ANNULER: True})
    q = CONV.question_de(e2.p)
    await e2.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})

    async def en_panne(n, ref_fournisseur=None):
        raise ConnectionError("caisse injoignable")

    e2.source.prise.faire_annuler = en_panne
    await e2.finir_l_appel()
    assert (await ligne(e2, ancienne))["annulation_a_dire_le"] is not None and _de(envoyes, ANNULEE) == [], envoyes


async def test_sms_de_l_annulation_jamais_envoyee_et_de_cet_appel(essai_de, envoyes, monkeypatch):
    _alertes(monkeypatch)
    # jamais envoyée en caisse : annulée en base seule, rien à dire à la caisse : un SMS
    e1, ancienne, _ = await premiere_commande(essai_de, envoyer=False)
    await e1.monde.c.execute("UPDATE mark.resto_commande SET statut = 'nouvelle', dernier_essai_le = now() WHERE numero = $1", uuid.UUID(ancienne))  # décor (clôture lot 1) : l'horloge que le statut exige (063)
    await _allumer_la_confirmation(e1)
    envoyes.clear()
    e2 = await second_appel(e1)
    await retrouver(e2)
    await e2.tour("j'annule ma commande", **{CASE_ANNULER: True})
    q = CONV.question_de(e2.p)
    await e2.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    await e2.finir_l_appel()
    assert len(_de(envoyes, ANNULEE)) == 1, envoyes

    # la commande de CET appel, annulée dans l'appel (T38) : ce n'est pas l'annulation d'un autre appel, aucun SMS
    e5, neuve, _ = await premiere_commande(essai_de, envoyer=False)
    envoyes.clear()
    await e5.tour("finalement j'annule", **{CASE_ANNULER: True})
    q = CONV.question_de(e5.p)
    if q is not None:
        await e5.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    await e5.finir_l_appel()
    assert _de(envoyes, ANNULEE) == [], envoyes


async def test_sms_cloisonne(monde, envoyes):
    c, a, b = monde.c, monde.a, monde.b
    await _poser(c, b, MODIFIEE, "Texte de B {{numero_court}}", actif=True)
    await _poser(c, b, ENREGISTREE, "Confirmation de B", actif=True)
    # A n'a rien : ni le texte ni l'interrupteur de B ne servent A
    assert await envois.envoyer_apres(c, 990001, a, MODIFIEE, "+33600000000", {"numero_court": "L1"}, "k1") is False and envoyes == []
    await _poser(c, a, ENREGISTREE, "Confirmation de A")
    assert await envois.envoyer_apres(c, 990001, a, MODIFIEE, "+33600000000", {"numero_court": "L1"}, "k2") is True
    assert envoyes[-1]["modele"] == DEFAUT_MODIFIEE and "Texte de B" not in envoyes[-1]["modele"], envoyes  # le texte de A est celui du catalogue, jamais celui de B


# --------------------------------------------------------------------------- audit de la tranche (défauts 1, 3, 4)


async def test_sms_en_panne_de_base_ne_bloque_jamais_la_commande(essai_de, envoyes, monkeypatch):
    """Défaut 1 : la base tombe à la lecture du SMS « modifiée » : la neuve part en caisse quand même. Ex. Client « Ajoutez un Coca. » / Agent « C'est noté. » : la cuisine la reçoit."""
    e1, ancienne, _ = await premiere_commande(essai_de)
    await _allumer_la_confirmation(e1)
    reel = FIN.commande_complete

    async def panne_sur_l_ancienne(c, etablissement_id, numero):
        if str(numero) == ancienne:  # la lecture du téléphone de la commande remplacée, propre au SMS
            raise ConnectionError("base tombée")
        return await reel(c, etablissement_id, numero)

    monkeypatch.setattr(FIN, "commande_complete", panne_sur_l_ancienne)
    e2 = await second_appel(e1)
    await changer(e2)
    await e2.finir_l_appel()
    assert len(e2.source.prise.recues) == 2, e2.source.prise.recues  # la première, puis la neuve : le SMS en panne ne coupe pas l'envoi
    assert _de(envoyes, MODIFIEE) == [], envoyes


async def _copie_de_la_commande(c, numero: str, court: str, site: int | None = None) -> str:
    """Une seconde commande vivante, copie de ``numero`` (autre numéro, autre numéro court, éventuellement un autre établissement), sans lien de remplacement."""
    neuf = str(uuid.uuid4())
    await c.execute("CREATE TEMP TABLE copie_essai AS SELECT * FROM mark.resto_commande WHERE numero = $1", uuid.UUID(numero))
    await c.execute("UPDATE copie_essai SET numero = $1, numero_court = $2, remplace = NULL, cle_doublon = NULL, ref_fournisseur = ref_fournisseur || '-bis', annulation_demandee_par = NULL", uuid.UUID(neuf), court)
    if site is not None:
        await c.execute("UPDATE copie_essai SET site_id = $1", site)
    await c.execute("INSERT INTO mark.resto_commande SELECT * FROM copie_essai")
    await c.execute("DROP TABLE copie_essai")
    return neuf


async def test_sms_en_panne_de_base_ne_bloque_pas_les_annulations_suivantes(essai_de, envoyes, monkeypatch):
    """Défaut 1 : la base tombe à la lecture du SMS « annulée » de la première : la boucle continue, la seconde est annulée en caisse et son SMS part."""
    _alertes(monkeypatch)
    e1, premiere, _ = await premiere_commande(essai_de)
    await _allumer_la_confirmation(e1)
    c, site = e1.monde.c, e1.monde.a
    seconde = await _copie_de_la_commande(c, premiere, "L98")
    await c.execute("UPDATE mark.resto_commande SET annulation_demandee_par = 'appel-x', maj_le = now() - interval '2 minutes', annulation_demandee_le = now() - interval '2 minutes' WHERE numero = $1", uuid.UUID(premiere))
    await c.execute("UPDATE mark.resto_commande SET annulation_demandee_par = 'appel-x', maj_le = now() - interval '1 minute', annulation_demandee_le = now() - interval '1 minute' WHERE numero = $1", uuid.UUID(seconde))
    envoyes.clear()
    reel = FIN.commande_complete

    async def panne_sur_la_premiere(c_, etablissement_id, numero):
        if str(numero) == premiere:
            raise ConnectionError("base tombée")
        return await reel(c_, etablissement_id, numero)

    monkeypatch.setattr(FIN, "commande_complete", panne_sur_la_premiere)
    await FIN.regler_les_annulations_demandees(c, 990001, e1.monde.base, site, ["appel-x"])
    assert (await ligne(e1, premiere))["statut"] == "annulee" and (await ligne(e1, seconde))["statut"] == "annulee"
    assert [e["cle"] for e in _de(envoyes, ANNULEE)] == [f"{ANNULEE}:{site}:{seconde}:annulee"], envoyes


async def test_sms_annulee_un_seul_par_geste_au_telephone_de_la_commande_visee(essai_de, envoyes, monkeypatch):
    """Défaut 3 : la neuve de cet appel est partie, l'ancienne n'est pas encore retirée, les deux portent la marque : un seul « annulée », au téléphone de l'ancienne (jamais celui de la neuve, redit pendant l'appel)."""
    _alertes(monkeypatch)
    e1, ancienne, _ = await premiere_commande(essai_de)
    await _allumer_la_confirmation(e1)
    c, site = e1.monde.c, e1.monde.a
    proprietaire, redit = (await ligne(e1, ancienne))["telephone"], "+33622222222"
    e2 = await second_appel(e1)
    await changer(e2)
    await e2.finir_l_appel()
    neuve = str((await lignes_de_l_appel(e2))[0]["numero"])
    await c.execute("UPDATE mark.resto_commande SET telephone = $2 WHERE numero = $1", uuid.UUID(neuve), redit)
    await c.execute("UPDATE mark.resto_commande SET statut = 'nouvelle', cause_annulation = NULL WHERE numero = $1", uuid.UUID(ancienne))  # l'ancienne n'est pas encore retirée (décor, clôture lot 1 : la cause s'efface avec le statut)
    appel = str(e2.ctx.run_id)
    await c.execute("UPDATE mark.resto_commande SET annulation_demandee_par = $2, maj_le = now(), annulation_demandee_le = now() WHERE numero = ANY($1::uuid[])", [uuid.UUID(neuve), uuid.UUID(ancienne)], appel)
    envoyes.clear()
    await FIN.regler_les_annulations_demandees(c, 990001, e1.monde.base, site, [appel])
    (sms,) = _de(envoyes, ANNULEE)
    assert sms["a"] == proprietaire and redit not in str(envoyes), envoyes


async def test_sms_modifiee_ancienne_introuvable_aucun_sms(essai_de, envoyes, monkeypatch):
    """Défaut 4 : l'ancienne est introuvable : aucun SMS (jamais vers le téléphone de la neuve, qui peut être un numéro redit pendant l'appel)."""
    e1, ancienne, _ = await premiere_commande(essai_de)
    await _allumer_la_confirmation(e1)
    reel = FIN.commande_complete

    async def ancienne_introuvable(c, etablissement_id, numero):
        return None if str(numero) == ancienne else await reel(c, etablissement_id, numero)

    monkeypatch.setattr(FIN, "commande_complete", ancienne_introuvable)
    envoyes.clear()
    e2 = await second_appel(e1)
    await changer(e2)
    await e1.monde.c.execute("UPDATE mark.resto_commande SET telephone = '+33622222222' WHERE appel_id = $1", str(e2.ctx.run_id))  # numéro redit sur la neuve
    await e2.finir_l_appel()
    assert len(e2.source.prise.recues) == 2 and envoyes == [], envoyes  # la neuve part en caisse, aucun SMS


# --------------------------------------------------------------------------- audit (reprise) : AUCUNE erreur ne coupe une commande, composition comprise

ERREURS_DE_COMPOSITION = ["sain", "ancienne_valueerror", "envoi_actif_keyerror", "en_euros_typeerror", "ancienne_client_str"]


@pytest.mark.parametrize("cas", ERREURS_DE_COMPOSITION)
async def test_sms_aucune_erreur_de_composition_ne_coupe_l_envoi_de_la_neuve(essai_de, envoyes, monkeypatch, cas):
    """Le SMS « modifiée » se compose et s'envoie par UNE fonction qui ne lève jamais : quelle que soit l'erreur, la neuve part en caisse ; le témoin sain envoie son SMS."""
    from api.db.bases_clients import restauration_liaison as liaison_db

    e1, ancienne, _ = await premiere_commande(essai_de)
    await _allumer_la_confirmation(e1)
    reel = FIN.commande_complete
    reel_envoi_actif = liaison_db.envoi_actif

    async def ancienne_abimee(c, etablissement_id, numero):
        if str(numero) != ancienne:
            return await reel(c, etablissement_id, numero)
        if cas == "ancienne_valueerror":
            raise ValueError("json illisible")
        lue = await reel(c, etablissement_id, numero)
        lue["client"] = "pas un dict"
        return lue

    async def envoi_actif_abime(c, etablissement_id, type_, declencheur):
        if declencheur == ENREGISTREE and type_ == "sms":
            raise KeyError("x")
        return await reel_envoi_actif(c, etablissement_id, type_, declencheur)

    def en_euros_abime(montant):
        raise TypeError("None")

    if cas in ("ancienne_valueerror", "ancienne_client_str"):
        monkeypatch.setattr(FIN, "commande_complete", ancienne_abimee)
    elif cas == "envoi_actif_keyerror":
        monkeypatch.setattr(liaison_db, "envoi_actif", envoi_actif_abime)
    elif cas == "en_euros_typeerror":
        monkeypatch.setattr(FIN, "en_euros", en_euros_abime)
    envoyes.clear()
    e2 = await second_appel(e1)
    await changer(e2)
    await e2.finir_l_appel()
    assert len(e2.source.prise.recues) == 2, (cas, e2.source.prise.recues)  # la première, puis la neuve
    assert len(_de(envoyes, MODIFIEE)) == (1 if cas == "sain" else 0), (cas, envoyes)


@pytest.mark.parametrize("cas", ["sain", "valueerror", "keyerror_numero_court", "envoi_actif_typeerror"])
async def test_sms_aucune_erreur_ne_coupe_la_boucle_des_annulations(essai_de, envoyes, monkeypatch, cas):
    """Le SMS « annulée » : la première commande en erreur, la seconde est réglée ET le SMS de la seconde part, puis l'établissement suivant est réglé ; le témoin sain envoie les trois."""
    from api.db.bases_clients import restauration_liaison as liaison_db

    _alertes(monkeypatch)
    e1, premiere, _ = await premiere_commande(essai_de)
    c, site = e1.monde.c, e1.monde.a
    autre_site = await c.fetchval(  # l'établissement suivant de la boucle de la fin de l'appel
        "INSERT INTO mark.site (entreprise_id, cle, nom, fuseau) SELECT entreprise_id, 'suite', 'suite', 'Europe/Paris' FROM mark.site WHERE id = $1 RETURNING id", site)
    await c.execute("INSERT INTO mark.resto_liaison (site_id, prise) VALUES ($1, 'test') ON CONFLICT (site_id) DO NOTHING", autre_site)
    await _allumer_la_confirmation(e1)
    await _poser(c, autre_site, ENREGISTREE, "Confirmation de l'autre établissement")
    seconde = await _copie_de_la_commande(c, premiere, "L98")
    suivante = await _copie_de_la_commande(c, premiere, "L97", autre_site)
    await c.execute("UPDATE mark.resto_commande SET annulation_demandee_par = 'appel-x', maj_le = now() - interval '2 minutes', annulation_demandee_le = now() - interval '2 minutes' WHERE numero = $1", uuid.UUID(premiere))
    await c.execute("UPDATE mark.resto_commande SET annulation_demandee_par = 'appel-x', maj_le = now() - interval '1 minute', annulation_demandee_le = now() - interval '1 minute' WHERE numero = ANY($1::uuid[])", [uuid.UUID(seconde), uuid.UUID(suivante)])
    envoyes.clear()
    reel, reel_envoi_actif = FIN.commande_complete, liaison_db.envoi_actif
    appels_envoi_actif = {"n": 0}

    async def commande_abimee(c_, etablissement_id, numero):
        if str(numero) != premiere:
            return await reel(c_, etablissement_id, numero)
        if cas == "valueerror":
            raise ValueError("json illisible")
        lue = await reel(c_, etablissement_id, numero)
        del lue["numero_court"]
        return lue

    async def envoi_actif_abime(c_, etablissement_id, type_, declencheur):
        appels_envoi_actif["n"] += 1
        if appels_envoi_actif["n"] == 1:
            raise TypeError("x")
        return await reel_envoi_actif(c_, etablissement_id, type_, declencheur)

    if cas in ("valueerror", "keyerror_numero_court"):
        monkeypatch.setattr(FIN, "commande_complete", commande_abimee)
    elif cas == "envoi_actif_typeerror":
        monkeypatch.setattr(liaison_db, "envoi_actif", envoi_actif_abime)
    await FIN.envoyer_les_commandes_retenues(c, 990001, e1.monde.base, "appel-x", {"commande": {}})  # la boucle des établissements de la fin de l'appel
    statuts = [(await ligne(e1, n))["statut"] for n in (premiere, seconde, suivante)]
    assert statuts == ["annulee"] * 3, (cas, statuts)  # la seconde ET l'établissement suivant sont réglés
    cles = sorted(e["cle"].split(":")[2] for e in _de(envoyes, ANNULEE))
    assert seconde in cles and suivante in cles and (premiere in cles) == (cas == "sain"), (cas, envoyes)


# --------------------------------------------------------------------------- revérification : aucune LECTURE faite pour un SMS ne coupe la caisse ni la boucle


@pytest.mark.parametrize("panne", ["sain", ConnectionError, ValueError])
async def test_sms_annulation_en_attente_en_panne_ne_coupe_pas_la_boucle(essai_de, envoyes, monkeypatch, panne):
    """La lecture « l'annulation est-elle encore à dire à la caisse ? » ne sert qu'au SMS : en panne sur la première, la seconde est annulée en caisse et son SMS part ;
    le témoin sain envoie les deux."""
    from api.db.bases_clients import restauration_liaison as liaison_db

    _alertes(monkeypatch)
    e1, premiere, _ = await premiere_commande(essai_de)
    await _allumer_la_confirmation(e1)
    c, site = e1.monde.c, e1.monde.a
    seconde = await _copie_de_la_commande(c, premiere, "L98")
    await c.execute("UPDATE mark.resto_commande SET annulation_demandee_par = 'appel-x', maj_le = now() - interval '2 minutes', annulation_demandee_le = now() - interval '2 minutes' WHERE numero = $1", uuid.UUID(premiere))
    await c.execute("UPDATE mark.resto_commande SET annulation_demandee_par = 'appel-x', maj_le = now() - interval '1 minute', annulation_demandee_le = now() - interval '1 minute' WHERE numero = $1", uuid.UUID(seconde))
    envoyes.clear()
    reel = liaison_db.annulation_en_attente

    async def en_panne_sur_la_premiere(c_, etablissement_id, numero):
        if panne != "sain" and str(numero) == premiere:
            raise panne("base tombée")
        return await reel(c_, etablissement_id, numero)

    monkeypatch.setattr(liaison_db, "annulation_en_attente", en_panne_sur_la_premiere)
    await FIN.regler_les_annulations_demandees(c, 990001, e1.monde.base, site, ["appel-x"])
    assert (await ligne(e1, premiere))["statut"] == "annulee" and (await ligne(e1, seconde))["statut"] == "annulee"
    cles = sorted(e["cle"].split(":")[2] for e in _de(envoyes, ANNULEE))
    assert cles == sorted([premiere, seconde] if panne == "sain" else [seconde]), (panne, envoyes)


@pytest.mark.parametrize("remplace", [True, False])
async def test_sms_fuseau_en_panne_ne_coupe_pas_l_envoi_en_caisse(essai_de, envoyes, monkeypatch, remplace):
    """Le fuseau (l'heure du SMS) se lit dans la porte : en panne, la neuve part quand même en caisse. ``remplace`` : le SMS « modifiée » ; sinon la confirmation ordinaire."""
    async def panne(c_, etablissement_id):
        raise ConnectionError("base tombée")

    if remplace:
        e1, _, _ = await premiere_commande(essai_de)
        await _allumer_la_confirmation(e1)
        monkeypatch.setattr(FIN, "fuseau_de", panne)
        envoyes.clear()
        e2 = await second_appel(e1)
        await changer(e2)
        await e2.finir_l_appel()
        assert len(e2.source.prise.recues) == 2, e2.source.prise.recues  # la première, puis la neuve
        assert (await lignes_de_l_appel(e2))[0]["statut"] == "acceptee"
        assert _de(envoyes, MODIFIEE) == [], envoyes
    else:
        e1, numero, _ = await premiere_commande(essai_de, envoyer=False)
        await _allumer_la_confirmation(e1)
        monkeypatch.setattr(FIN, "fuseau_de", panne)
        envoyes.clear()
        await e1.finir_l_appel()
        assert len(e1.source.prise.recues) == 1, e1.source.prise.recues
        assert (await ligne(e1, numero))["statut"] == "acceptee"
        assert _de(envoyes, ENREGISTREE) == [], envoyes


@pytest.mark.parametrize("panne", ["sain", ConnectionError, ValueError])
async def test_sms_heure_changee_aucune_lecture_ne_coupe_la_reprise_de_l_heure(essai_de, envoyes, monkeypatch, panne):
    """Le SMS « heure changée » : l'interrupteur et la commande se lisent dans la porte ; une panne de lecture ne lève jamais (la reprise de l'heure de la caisse continue) ; le témoin sain envoie."""
    from datetime import datetime, timezone

    from api.db.bases_clients import restauration_liaison as liaison_db
    from api.services.restauration.caisse import heure_caisse

    e1, numero, _ = await premiere_commande(essai_de)
    c, site = e1.monde.c, e1.monde.a
    await _poser(c, site, "heure_changee", "Bonjour {{prenom}}, c'est prêt à {{heure}}.")
    reel = liaison_db.envoi_actif

    async def en_panne(c_, etablissement_id, type_, declencheur):
        if panne != "sain":
            raise panne("base tombée")
        return await reel(c_, etablissement_id, type_, declencheur)

    monkeypatch.setattr(liaison_db, "envoi_actif", en_panne)
    envoyes.clear()
    parti = await heure_caisse.prevenir_l_appelant(c, 990001, site, numero, datetime(2030, 1, 1, 12, 0, tzinfo=timezone.utc))
    assert parti is (panne == "sain"), (panne, envoyes)
    assert len(_de(envoyes, "heure_changee")) == (1 if panne == "sain" else 0), (panne, envoyes)
