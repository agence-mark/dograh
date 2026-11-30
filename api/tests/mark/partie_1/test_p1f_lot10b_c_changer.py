"""[.mark] Tranche 10B-c : changer une commande retrouvée d'un autre appel (X6, X8, X9, X20, gardes 1 à 3).

Sans modèle ni tiers : la vraie porte, la vraie base, la prise d'essai (elle garde ce qu'elle reçoit et ce qu'on lui annule). Un premier appel enregistre (et envoie, ou
non) une margherita ; un second appel, du même téléphone, la retrouve puis la change. La nouvelle version est la commande retenue de CE second appel, marquée
« remplace » l'ancienne ; tout se décide à la fin de l'appel, la neuve est créée avant que l'ancienne soit annulée (C1, C2).

Ex. Client « Ajoutez une regina à ma commande. » (L12 en caisse) / le code : chargée, ``changement_note``, ``ce_qui_change = [+1 Regina]``, ``garantie = non`` /
Agent « C'est noté, j'ajoute une regina, je préviens la cuisine. » / fin de l'appel : la neuve part marquée, puis L12 est annulée en caisse.

| N° | Test | Ce qu'il prouve |
|---|---|---|
| X6 | ``test_pas_partie_une_seule_version_part`` | ancienne ``nouvelle`` jamais tentée, changée : à la fin, ancienne ``annulee``, neuve envoyée une fois, sans marque |
| X8 | ``test_remplacer_cree_avant_d_annuler`` | neuve envoyée puis ancienne annulée ; envoi raté : ancienne intacte |
| X9 | ``test_marque_reglable_et_difference`` | marque du réglage + « remplace L12 » + différence en tête de ``customer_notes`` ; la note ajoutée après coup en ``seller_notes`` |
| X20 | ``test_remplacement_compte_une_commande`` | ``nb_commandes`` inchangé à l'écriture de la neuve et à l'annulation de l'ancienne |
| garde 1 | ``test_retrouver_ne_rend_pas_la_remplacee`` | après remplacement, le numéro qui appelle retrouve UNE commande, sous le même numéro court |
| garde 2 | ``test_remplacement_pas_pris_pour_un_doublon`` | neuve au même contenu (le prénom seul change) : écrite à part, jamais rendue comme l'ancienne |
| garde 3 | ``test_portail_remplace_aussi`` | prise du portail (C2) : neuve marquée, ancienne annulée en base, aucune réécriture d'une ligne partie |
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest

from api.services.commande import contrat as K
from api.services.restauration.caisse.prises import hubrise_traduction as HT
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.porte_essai import Essai

REGINA = {"article": "regina", "quantite": 1, "variante": "Normale"}
CASE_ANNULER = "annuler_une_commande_enregistree"


# --------------------------------------------------------------------------- aides (reprises par les trois autres fichiers de la tranche)


async def premiere_commande(essai_de, *, envoyer: bool = True) -> tuple[Essai, str, str]:
    """Le premier appel : une margherita enregistrée ; ``envoyer`` : la fin de cet appel l'envoie en caisse (prise d'essai). Rend (l'essai, le numéro long, le numéro court)."""
    e1, _ = await AC.jusqu_a_la_confirmation(essai_de)
    numero, court = str(e1.p["enregistree"]["numero"]), str(e1.p["enregistree"]["numero_court"])
    if envoyer:
        await e1.finir_l_appel()
        assert len(e1.source.prise.recues) == 1, e1.source.prise.recues
    return e1, numero, court


async def ligne(e: Essai, numero: str) -> dict[str, Any]:
    r = await e.monde.c.fetchrow("SELECT * FROM mark.resto_commande WHERE numero = $1", uuid.UUID(numero))
    return dict(r) if r is not None else {}


async def lignes_de_l_appel(e: Essai) -> list[dict[str, Any]]:
    return [dict(r) for r in await e.monde.c.fetch("SELECT * FROM mark.resto_commande WHERE appel_id = $1", str(e.ctx.run_id))]


async def second_appel(e1: Essai) -> Essai:
    """Un autre appel du même téléphone, branché sur la même caisse d'essai (elle a reçu la première commande)."""
    telephone = await e1.monde.c.fetchval("SELECT telephone FROM mark.resto_commande WHERE appel_id = $1", str(e1.ctx.run_id))
    e2 = Essai(e1.monde, e1.monkeypatch, appelant=telephone)
    e2.source.prise = e1.source.prise
    return e2


async def demande_et_parole(e: Essai) -> tuple[dict[str, Any], str]:
    """La recherche par le numéro qui appelle, avec le prénom de la commande quand elle en a un (il est dit)."""
    prenom = await e.monde.c.fetchval("SELECT prenom FROM mark.resto_commande WHERE telephone = $1 ORDER BY cree_le LIMIT 1", e.ctx.appel["caller_number"])
    return ({"prenom": prenom} if prenom else {}), f"bonjour c'est {prenom or 'moi'}, pour ma commande de tout à l'heure"


async def retrouver(e: Essai, **plus: Any) -> dict[str, Any]:
    demande, parole = await demande_et_parole(e)
    return await e.tour(parole + (" " + plus.pop("_parole") if "_parole" in plus else ""), **{K.CASE_RETROUVER: demande}, **plus)


def faits(retour: dict[str, Any], operation: str) -> dict[str, Any]:
    for r in retour.get("resultats") or []:
        if r.get("operation") == operation:
            return r.get("faits") or {}
    raise AssertionError((operation, retour))


def un_fait(retour: dict[str, Any], cle: str) -> Any:
    """La valeur d'un fait, quel que soit le résultat de la fiche qui le porte (``None`` : aucun)."""
    return next(((r.get("faits") or {})[cle] for r in retour.get("resultats") or [] if cle in (r.get("faits") or {})), None)


def raisons(retour: dict[str, Any]) -> list[str]:
    return [r.get("raison") for r in retour.get("refus") or []] + ([retour["raison"]] if retour.get("raison") else [])


def dans_le_retour(retour: dict[str, Any]) -> str:
    return json.dumps(retour, ensure_ascii=False, default=str)


async def changer(e2: Essai) -> dict[str, Any]:
    """Retrouvée (premier tour) puis changée : « et une regina en plus » (second tour)."""
    trouvee = await retrouver(e2)
    assert faits(trouvee, K.CASE_RETROUVER).get("ou_en_est") in ("pas_encore_partie", "en_caisse"), trouvee
    return await e2.tour("et une regina normale en plus", ajouter=[REGINA])


def faits_du_changement(retour: dict[str, Any]) -> dict[str, Any]:
    return faits(retour, "changer_la_commande_enregistree")


# --------------------------------------------------------------------------- X6


async def test_pas_partie_une_seule_version_part(essai_de):
    e1, ancienne, court = await premiere_commande(essai_de, envoyer=False)
    await e1.monde.c.execute("UPDATE mark.resto_commande SET statut = 'nouvelle' WHERE numero = $1", uuid.UUID(ancienne))  # partie de l'appel, jamais tentée
    e2 = await second_appel(e1)
    r = await changer(e2)
    f = faits_du_changement(r)
    assert f.get("changement_note") is True and f.get("garantie") == "oui", f
    assert [c["quantite"] for c in f["ce_qui_change"]] == [1] and "regina" in f["ce_qui_change"][0]["nom"].lower(), f
    neuve = await lignes_de_l_appel(e2)
    assert [(n["statut"], str(n["remplace"]), n["numero_court"]) for n in neuve] == [("retenue", ancienne, court)], neuve
    assert (await ligne(e2, ancienne))["statut"] == "nouvelle"  # rien ne bouge pendant l'appel

    await e2.finir_l_appel()
    assert (await ligne(e2, ancienne))["statut"] == "annulee"
    recues = e2.source.prise.recues
    assert [str(c["numero"]) for c in recues] == [str(neuve[0]["numero"])], recues  # une seule version part
    assert recues[0].get("modification") is None, recues[0]  # l'ancienne n'est jamais partie : rien à marquer
    assert e2.source.prise.annulees == []  # jamais envoyée : rien à dire à la caisse


# --------------------------------------------------------------------------- X8


@pytest.mark.parametrize("panne", [False, True])
async def test_remplacer_cree_avant_d_annuler(essai_de, panne):
    e1, ancienne, _ = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    f = faits_du_changement(await changer(e2))
    assert f.get("changement_note") is True and f.get("garantie") == "non", f
    prise, gestes = e2.source.prise, []
    envoyer, annuler = prise.faire_envoyer, prise.faire_annuler

    async def envoi(commande):
        gestes.append(("envoi", str(commande["numero"])))
        return await envoyer(commande)

    async def annulation(numero, ref_fournisseur=None):
        gestes.append(("annulation", str(numero)))
        return await annuler(numero, ref_fournisseur)

    prise.faire_envoyer, prise.faire_annuler = envoi, annulation
    if panne:
        prise.profil = "panne"
    await e2.finir_l_appel()
    neuve = str((await lignes_de_l_appel(e2))[0]["numero"])
    if panne:
        assert gestes == [("envoi", neuve)], gestes
        assert (await ligne(e2, ancienne))["statut"] not in ("annulee",) and prise.annulees == []  # l'envoi raté : l'ancienne reste intacte
    else:
        assert gestes == [("envoi", neuve), ("annulation", ancienne)], gestes  # créer, puis annuler
        assert (await ligne(e2, ancienne))["statut"] == "annulee"


# --------------------------------------------------------------------------- X9


async def test_marque_reglable_et_difference(essai_de):
    e1, ancienne, court = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await e2.monde.c.execute("UPDATE mark.resto_reglage SET marque_modification = 'MODIF CUISINE' WHERE site_id = $1", e2.monde.a)
    # Le mini-dialogue, en une fiche : « Ajoutez une regina à ma commande, c'est … »
    r = await retrouver(e2, ajouter=[REGINA], _parole="ajoutez une regina normale")
    assert faits_du_changement(r).get("changement_note") is True, r
    await e2.finir_l_appel()
    corps = HT.commande_vers_hubrise(e2.source.prise.recues[-1])
    note = corps.get("customer_notes") or ""
    assert note.startswith(f"MODIF CUISINE : remplace {court} : + 1 "), note
    assert "regina" in note.split(f"remplace {court} :", 1)[1].lower(), note
    assert corps["collection_code"] == court  # le même numéro que le client a entendu

    # Une note ajoutée après coup (la caisse porte une note de commande) : écrite pour la cuisine, à part.
    modifiee = {**e2.source.prise.recues[-1], "note": "sonnez deux fois"}
    assert HT.commande_vers_hubrise(modifiee).get("seller_notes") == "sonnez deux fois"
    assert (await ligne(e2, ancienne))["statut"] == "annulee"


# --------------------------------------------------------------------------- X20


async def test_remplacement_compte_une_commande(essai_de):
    e1, ancienne, _ = await premiere_commande(essai_de)
    telephone = (await ligne(e1, ancienne))["telephone"]

    async def compte() -> int:
        return await e1.monde.c.fetchval("SELECT nb_commandes FROM mark.resto_client WHERE site_id = $1 AND telephone = $2", e1.monde.a, telephone)

    avant = await compte()
    e2 = await second_appel(e1)
    await changer(e2)
    assert await compte() == avant  # la neuve n'est pas une commande de plus
    await e2.finir_l_appel()
    assert (await ligne(e2, ancienne))["statut"] == "annulee"
    assert await compte() == avant  # l'ancienne annulée n'en retire pas une


# --------------------------------------------------------------------------- garde 1


async def test_retrouver_ne_rend_pas_la_remplacee(essai_de):
    e1, ancienne, court = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await changer(e2)
    for fin in (False, True):
        if fin:
            await e2.finir_l_appel()
        e3 = await second_appel(e1)
        r = await retrouver(e3)
        f = faits(r, K.CASE_RETROUVER)
        assert "candidats" not in f and f["commande"]["numero_court"] == court, (fin, r)
        assert e3.fiche_de_l_appel[K.CLE_COMMANDE_VISEE]["numero"] != ancienne, fin


# --------------------------------------------------------------------------- garde 2


async def test_remplacement_pas_pris_pour_un_doublon(essai_de):
    e1, ancienne, court = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await retrouver(e2)
    r = await e2.tour("en fait c'est au nom de Karim", prenom="Karim")  # T18 : le prénom change la commande ; les lignes restent les mêmes
    assert faits_du_changement(r).get("changement_note") is True, r
    neuve = await lignes_de_l_appel(e2)
    assert len(neuve) == 1 and str(neuve[0]["numero"]) != ancienne and str(neuve[0]["remplace"]) == ancienne, neuve
    assert str(e2.p["enregistree"]["numero"]) == str(neuve[0]["numero"]) and neuve[0]["numero_court"] == court


# --------------------------------------------------------------------------- garde 3


async def test_portail_remplace_aussi(essai_de):
    """C2 : le portail (le classeur est maître) prend aussi la voie du remplacement ; aucune écriture « sur place » dans ce lot."""
    e1, ancienne, court = await premiere_commande(essai_de, envoyer=False)
    await e1.monde.c.execute(
        "INSERT INTO mark.resto_liaison (site_id, prise) VALUES ($1, 'portail') ON CONFLICT (site_id) DO UPDATE SET prise = 'portail'", e1.monde.a)
    await e1.finir_l_appel()
    assert (await ligne(e1, ancienne))["statut"] not in ("retenue", "nouvelle")
    lignes_avant = await e1.monde.c.fetch("SELECT code_caisse, quantite FROM mark.resto_commande_ligne WHERE numero = $1 ORDER BY rang", uuid.UUID(ancienne))
    e2 = await second_appel(e1)
    await changer(e2)
    await e2.finir_l_appel()
    neuve = (await lignes_de_l_appel(e2))[0]
    assert str(neuve["remplace"]) == ancienne and neuve["statut"] not in ("retenue", "annulee"), neuve
    assert (await ligne(e2, ancienne))["statut"] == "annulee"
    assert await e1.monde.c.fetch("SELECT code_caisse, quantite FROM mark.resto_commande_ligne WHERE numero = $1 ORDER BY rang", uuid.UUID(ancienne)) == lignes_avant
    from api.db.bases_clients.restauration_commande import commande_complete

    assert (await commande_complete(e2.monde.c, e2.monde.a, str(neuve["numero"])))["modification"]["remplace"] == court
