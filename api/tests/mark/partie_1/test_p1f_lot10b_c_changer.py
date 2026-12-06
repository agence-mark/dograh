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
| X9 | ``test_marque_reglable_et_difference`` | marque du réglage + « remplace L12 » + différence en tête de ``customer_notes``, puis la note entière de la neuve (allergie comprise) ; jamais de ``seller_notes`` (audit B1) |
| X20 | ``test_remplacement_compte_une_commande`` | ``nb_commandes`` inchangé à l'écriture de la neuve et à l'annulation de l'ancienne |
| garde 1 | ``test_retrouver_ne_rend_pas_la_remplacee`` | après remplacement, le numéro qui appelle retrouve UNE commande, sous le même numéro court |
| garde 2 | ``test_remplacement_pas_pris_pour_un_doublon`` | neuve au même contenu (le prénom seul change) : écrite à part, jamais rendue comme l'ancienne |
| garde 3 | ``test_portail_remplace_aussi`` | prise du portail (C2) : neuve marquée, ancienne annulée en base, aucune réécriture d'une ligne partie |
| audit B2 | ``test_lot_de_vente_garde_a_la_reprise`` | maki par 6 repris (12 pièces = 2 lots) ; « dix-huit au lieu de douze » : 3 lots en caisse, au prix de 3 lots |
| audit B2 | ``test_prix_au_poids_garde_a_la_reprise`` | 300 g de houmous repris avec son poids et le prix de la portion ; il repart tel quel en caisse |
| audit B2 | ``test_formule_et_ses_etapes_gardees_a_la_reprise`` | formule midi reprise avec ses étapes ; une soupe ajoutée : la formule repart identique, seule la soupe est dans la différence |
| audit B3 | ``test_retrait_d_ingredient_dans_ce_qui_change_et_sur_le_ticket`` | « enlevez les champignons de la regina » : ``ce_qui_change`` le dit (avant, après) et le ticket porte « Regina … : sans champignons » |
| audit M4 | ``test_textes_du_ticket_reglables`` | « aucun article changé » et le mot du retrait sont des réglages du module, comme la marque |
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest

from api.services.commande import contrat as K
from api.services.commande import panier as P
from api.services.restauration.caisse.prises import hubrise_traduction as HT
from api.services.restauration.caisse.prises import modification as MODIF
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.aides_briques import brique, objets_charges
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


def alertes_de_la_raison(alertes: list[tuple[str, str]], raison: str, court: str) -> list[str]:
    """Les textes d'alerte d'une raison pour la commande ``court`` : repérés par le sujet de la table de 10B-d (``TEXTES_D_ALERTE``), plus par le code de la raison que l'ancien texte générique imprimait."""
    from api.services.restauration.caisse.envoi_caisse import TEXTES_D_ALERTE

    fin_du_sujet = TEXTES_D_ALERTE[raison].sujet.split("{court}", 1)[1]
    return [t for s, t in alertes if court in t and s.endswith(fin_du_sujet)]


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
    await e1.monde.c.execute("UPDATE mark.resto_commande SET statut = 'nouvelle', dernier_essai_le = now() WHERE numero = $1", uuid.UUID(ancienne))  # partie de l'appel, jamais tentée décor (clôture lot 1) : l'horloge que le statut exige (063)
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

    # Rapport d'audit ``fiches/10b-c-audit.md`` (B1, reprise du 30/11) : la neuve est une commande CRÉÉE ; sa note entière, allergie comprise (elle ouvre la note, E22),
    # reste dans la note imprimée derrière la marque ; ``seller_notes`` n'est jamais écrit à la création (ce qu'une caisse en fait n'est pas vu, contrat § 2.2).
    # Ex. Client « Ajoutez une regina, ma fille est allergique aux noix. » / ticket : la marque ET la ligne d'allergie.
    modifiee = {**e2.source.prise.recues[-1], "note": "Allergie : noix ; sonnez deux fois"}
    corps_modifie = HT.commande_vers_hubrise(modifiee)
    assert corps_modifie["customer_notes"].startswith(f"MODIF CUISINE : remplace {court} : + 1 "), corps_modifie
    assert corps_modifie["customer_notes"].endswith(" ; Allergie : noix ; sonnez deux fois"), corps_modifie
    assert "seller_notes" not in corps_modifie, corps_modifie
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


# --------------------------------------------------------------------------- audit B2, B3, M4 (reprise du 30/11)


def _ajout(parole: str, **article: Any):
    async def geste(e: Essai) -> None:
        await e.tour(parole, ajouter=[article])

    return geste


async def premiere_commande_de(essai_de, carte: str, *gestes) -> tuple[Essai, str, str]:
    """Le premier appel sur une carte d'essai (``briques/QTE2``, ``casa-italia``…) : à emporter, les gestes, puis jusqu'à l'enregistrement ; envoyée à la fin de l'appel."""
    e1 = await brique(essai_de, carte.removeprefix("briques/")) if carte.startswith("briques/") else await essai_de(carte)
    if not carte.startswith("briques/"):
        await AC.a_emporter(e1)
    for geste in gestes:
        await geste(e1)
    await AC.refuser_la_proposition(e1)
    await AC.jusqu_a_l_enregistrement(e1)
    numero, court = str(e1.p["enregistree"]["numero"]), str(e1.p["enregistree"]["numero_court"])
    await e1.finir_l_appel()
    assert len(e1.source.prise.recues) == 1, e1.source.prise.recues
    return e1, numero, court


async def test_lot_de_vente_garde_a_la_reprise(essai_de):
    """Ex. (maki vendus par 6, L12 = 2 lots = 12 pièces) Client « Mettez-en dix-huit au lieu de douze. » / avant : 18 lots, 108 maki en cuisine / après : 3 lots, 18 maki."""
    e1, _, _ = await premiere_commande_de(essai_de, "briques/QTE2", _ajout("douze maki", article="maki", quantite=12))
    e2 = await second_appel(e1)
    await retrouver(e2)
    reprise = e2.p["lignes"][0]
    assert reprise.get("lot_de_vente") == 6 and P.pieces(reprise) == 12, reprise
    r = await e2.tour("mettez-en dix-huit au lieu de douze", changer_quantite=[{"ligne": reprise["n"], "quantite": 18}])
    assert e2.p["lignes"][0]["quantite"] == 3, (e2.p["lignes"], r)
    assert [c["quantite"] for c in faits_du_changement(r)["ce_qui_change"]] == [6], r  # en pièces, comme la personne les dit
    await e2.finir_l_appel()
    maki = e2.source.prise.recues[-1]["lignes"]
    assert [(l["quantite"], l["prix_unitaire"]) for l in maki] == [(3, 600)], maki  # trois lots au prix d'un lot


async def test_prix_au_poids_garde_a_la_reprise(essai_de):
    async def houmous(e: Essai) -> None:
        await objets_charges(e)  # la sous-case ``poids`` n'existe que si la carte vend au poids (objets de l'appel)
        await _ajout("trois cents grammes de houmous", article="houmous", quantite=1, poids="trois cents grammes")(e)

    e1, _, _ = await premiere_commande_de(essai_de, "briques/QTE1", houmous)
    e2 = await second_appel(e1)
    await objets_charges(e2)
    await retrouver(e2)
    reprise = e2.p["lignes"][0]
    assert (reprise.get("poids_g"), reprise.get("prix_du_poids")) == (300, 540), reprise  # 300 g à 18 € le kilo : l'état dit le prix de la ligne
    r = await e2.tour("et une pita", ajouter=[{"article": "pita", "quantite": 1}])
    assert faits_du_changement(r).get("changement_note") is True, r
    await e2.finir_l_appel()
    houmous = [l for l in e2.source.prise.recues[-1]["lignes"] if l["code_caisse"] == "P-HOUMOUS-UNIQUE"]
    assert [(l["poids_g"], l["prix_unitaire"]) for l in houmous] == [(300, 540)], houmous


async def test_formule_et_ses_etapes_gardees_a_la_reprise(essai_de):
    async def formule(e: Essai) -> None:
        await e.tour("la formule midi avec des nems", ajouter=[{"article": "formule midi", "quantite": 1, "composition": ["nems"]}])
        q = AC.question_posee(e)
        await e.tour("un bo bun", reponse={"question_id": q["id"], "valeurs": ["bo bun"]})

    def etapes(lignes: list[dict[str, Any]]) -> list[tuple]:
        return [(c["option_code"], c.get("etape")) for l in lignes if l.get("formule_id") for c in l["choix"]]

    e1, _, court = await premiere_commande_de(essai_de, "briques/FOR2", formule)
    partie = etapes(e1.source.prise.recues[0]["lignes"])
    assert [code for code, _ in partie] == ["P-NEMS-UNIQUE", "P-BOBUN-UNIQUE"], partie
    e2 = await second_appel(e1)
    await retrouver(e2)
    assert [(c["option_code"], c.get("etape")) for c in e2.p["lignes"][0]["choix"]] == partie, e2.p["lignes"]
    r = await e2.tour("et une soupe pho", ajouter=[{"article": "soupe pho", "quantite": 1}])
    assert [(c["nom"].lower(), c["quantite"]) for c in faits_du_changement(r)["ce_qui_change"]] == [("soupe pho", 1)], r
    await e2.finir_l_appel()
    neuve = e2.source.prise.recues[-1]
    assert etapes(neuve["lignes"]) == partie, neuve["lignes"]  # la formule repart identique, ses étapes comprises
    assert MODIF.difference_des_lignes(neuve["modification"]["lignes_avant"], neuve["lignes"], neuve["modification"]).lower() == "+ 1 soupe pho", neuve["modification"]


async def test_retrait_d_ingredient_dans_ce_qui_change_et_sur_le_ticket(essai_de):
    """Ex. Client « Enlevez les champignons de la regina. » / avant : ``ce_qui_change = []`` et le ticket dit « aucun article changé » (la pizza lancée reste telle quelle) /
    après : le modèle reçoit la ligne avant et après, le ticket porte « Regina … : sans champignons »."""
    e1, _, court = await premiere_commande_de(essai_de, "casa-italia", _ajout("une regina normale", **REGINA))
    e2 = await second_appel(e1)
    await retrouver(e2)
    n = e2.p["lignes"][0]["n"]
    r = await e2.tour("enlevez les champignons de la regina", changer_quantite=[{"ligne": n, "quantite": 1, "sans": ["champignons"]}])
    change = faits_du_changement(r)["ce_qui_change"]
    assert len(change) == 1 and "regina" in change[0]["nom"].lower(), change
    assert (change[0]["avant"]["retires"], change[0]["apres"]["retires"], change[0]["pieces"]) == ([], ["champignons"], 1), change
    await e2.finir_l_appel()
    note = HT.commande_vers_hubrise(e2.source.prise.recues[-1])["customer_notes"]
    difference = note.split(f"remplace {court} : ", 1)[1].lower()
    assert difference.startswith("regina") and " : sans champignons" in difference and "aucun article" not in difference, note


async def test_textes_du_ticket_reglables(essai_de):
    """Audit M4 : les mots du ticket d'une commande modifiée sont des réglages du module (comme la marque), jamais du texte en dur."""
    e1, _, court = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await e2.monde.c.execute("UPDATE mark.resto_reglage SET aucun_article_change = 'MEMES ARTICLES', mot_du_retrait = 'SANS' WHERE site_id = $1", e2.monde.a)
    await retrouver(e2)
    await e2.tour("en fait c'est au nom de Karim", prenom="Karim")  # seul le prénom change
    await e2.finir_l_appel()
    note = HT.commande_vers_hubrise(e2.source.prise.recues[-1])["customer_notes"]
    assert note.startswith(f"MODIFICATION COMMANDE EN COURS : remplace {court} : MEMES ARTICLES"), note
    neuve = e2.source.prise.recues[-1]
    sans = [{**l, "retires": ["basilic"]} for l in neuve["lignes"]]
    assert " : SANS basilic" in MODIF.difference_des_lignes(neuve["modification"]["lignes_avant"], sans, neuve["modification"]), neuve["modification"]
