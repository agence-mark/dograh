"""[.mark] Tranche 10B-c, seconde reprise après l'audit de Pierre (note du 30/11, ``propositions-pierre/2026-11-30-note-audit-10b-c.md``) : points 6, 8, 9, 10, 13 et 14,
restes R1 à R4. Le point 11 (l'heure d'une commande changée) se joue au classeur : ``test_p1f_lot10b_c_heure_du_changement.py``.

Sans modèle ni tiers : la vraie porte, la vraie base, la prise d'essai. Chaque test rejoue le scénario de la note, avec de fausses données.

| Point | Test | Ce qu'il prouve |
|---|---|---|
| 6 | ``test_code_dit_garde_au_changement`` | commande passée avec le code BIENVENUE, puis une regina ajoutée : la neuve garde la remise du code |
| 6 | ``test_rang_du_client_sans_la_commande_remplacee`` | client au rang 10 (la dixième à moitié prix), puis changement : la neuve est toujours la dixième |
| 6 | ``test_remise_qui_ne_s_applique_plus_est_un_fait`` | deux margherita au-dessus du seuil, puis une seule : le modèle reçoit ``remise_ne_s_applique_plus`` |
| 8 | ``test_neuve_morte_la_recherche_rend_l_ancienne`` | neuve ``refusee``, puis ``echec`` : la recherche rend l'ancienne, jamais la neuve morte |
| 9 | ``test_ticket_de_l_imprimante_porte_la_modification`` | le ticket imprimé ouvre sur la marque, « remplace L… » et la différence, la même tête que la note HubRise |
| 9 | ``test_ticket_d_une_commande_annulee_ne_s_imprime_pas`` | le ticket en file d'une commande annulée n'est ni donné à l'imprimante ni signalé « non imprimé » |
| 10 | ``test_portail_l_ancienne_annulee_sans_alerte`` | portail, changement, fin d'appel : rien « à dire » à une caisse, aucune alerte |
| 13 | ``test_retrouvee_par_deux_donnees_rien_de_personnel_au_modele`` | retrouvée depuis un autre téléphone : téléphone, rue et note restent au code |
| 14 | ``test_issue_seulement_si_cet_appel_a_ecrit`` | retrouvée sans rien changer : pas d'issue « commande enregistrée » ; changée : l'issue est posée |
| R1 | ``test_annulation_apres_une_allergie_vise_la_commande_gardee`` | allergie dite sur la commande reprise, puis « annulez-la » : la question, puis la marque sur la commande gardée |
| R2 | ``test_gardez_la_puis_un_ajout_change_la_commande`` | « Annulez-la. Oui. Non, gardez-la, et ajoutez une regina » : un seul ticket, la neuve remplace l'ancienne |
| R3 | ``test_annulation_deja_demandee_par_un_autre_appel`` | un autre appel a déjà demandé l'annulation : le fait ``annulation_deja_demandee``, jamais « impossible » |
| R4 | ``test_mot_du_remplacement_reglable`` | le mot « remplace » en tête du ticket et de la note HubRise est un réglage du module |
| R4 | ``test_declinaison_dite_gardee_a_la_reprise`` | la ligne reprise garde la déclinaison dite, comme à l'ajout |
"""

from __future__ import annotations

import uuid
from typing import Any

from api.db.bases_clients import restauration_liaison as liaison_db
from api.db.bases_clients.restauration_commande import commande_complete
from api.services.actions_communes import conversation as CONV
from api.services.commande import contrat as K
from api.services.commande import etat_pour_le_modele as ETAT
from api.services.commande import registre as RQ
from api.services.restauration.caisse.prises import hubrise_traduction as HT
from api.services.restauration.caisse.prises import ticket as TICKET
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.aides_canaux_du_restaurant import allumer_sms_et_courriel
from api.tests.mark.partie_1.porte_essai import Essai
from api.tests.mark.partie_1.test_p1f_lot10b_c_audit_pierre import CASE_GARDER
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import (
    CASE_ANNULER,
    REGINA,
    changer,
    ligne,
    lignes_de_l_appel,
    premiere_commande,
    retrouver,
    second_appel,
    un_fait,
)

MARQUE = "MODIFICATION COMMANDE EN COURS"


def _alertes(monkeypatch) -> list[tuple[str, str]]:
    """Les messages de secours au restaurant (le mail de ``notifier``), recueillis."""
    from api.services.apres_appel import notification

    vues: list[tuple[str, str]] = []

    async def notifier(_organisation, sujet, texte, *, portee: str = "tous"):  # A-3 : le secours dit sa portée (décor)
        vues.append((sujet, texte))

    monkeypatch.setattr(notification, "notifier", notifier)
    return vues


async def _oui(e: Essai) -> dict[str, Any]:
    """Le « oui » à la question de l'annulation (DC4, second temps)."""
    q = CONV.question_de(e.p)
    assert q is not None and q.get("type") == RQ.TYPE_ANNULATION, e.retours[-1]
    return await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})


def _geste(parole: str, **cases: Any):
    async def geste(e: Essai) -> None:
        await e.tour(parole, **cases)

    return geste


async def _poser_la_remise(e: Essai, ref: str, nom: str, mecanisme: str, declencheur: str, effet: str, code: str | None = None) -> None:
    """Une remise ACTIVE de l'établissement, posée AVANT le premier geste de l'appel (le chargement de l'appel lit les remises une fois)."""
    await e.monde.c.execute(
        "INSERT INTO mark.resto_remise (site_id, ref, nom, mecanisme, declencheur, effet, etat, code) VALUES ($1, $2, $3, $4, $5::jsonb, $6::jsonb, 'active', $7)",
        e.monde.a, ref, nom, mecanisme, declencheur, effet, code)


async def _premiere_avec_remise(essai_de, carte: str, remise: tuple, *gestes) -> tuple[Essai, str]:
    """Le premier appel : la remise posée, à emporter, les gestes, puis jusqu'à l'enregistrement ; envoyée à la fin de l'appel. Rend (l'essai, le numéro long)."""
    e1 = await essai_de(carte)
    await _poser_la_remise(e1, *remise)
    await e1.charger()  # comme ``test_l14_briques._essai_avec`` : les objets de la carte relus avec la remise (un code de remise ouvre sa case)
    e1.fiche_de_l_appel[K.CLE_DES_OBJETS] = (await e1.source.charger_pour_l_appel())[1]
    await AC.a_emporter(e1)
    for geste in gestes:
        await geste(e1)
    await AC.refuser_la_proposition(e1)
    await AC.jusqu_a_l_enregistrement(e1)
    numero = str(e1.p["enregistree"]["numero"])
    await e1.finir_l_appel()
    return e1, numero


async def _noms_des_remises(e: Essai, numero: str) -> list[str]:
    return [r["nom"] for r in (await commande_complete(e.monde.c, e.monde.a, numero))["remises"] or []]


# --------------------------------------------------------------------------- point 6


async def test_code_dit_garde_au_changement(essai_de):
    """Client (1er appel) « Une margherita, j'ai le code BIENVENUE. » / (2e appel) « Ajoutez une reine. » / avant : la remise du code perdue, le total monte sans elle /
    après : la neuve garde la remise du code."""
    e1, ancienne = await _premiere_avec_remise(
        essai_de, "briques/OFF3", ("R-BIENVENUE", "Bienvenue", "pourcentage", "{}", '{"pourcentage": 10}', "BIENVENUE"),
        _geste("une margherita", ajouter=[{"article": "margherita", "quantite": 1}]), _geste("j'ai le code bienvenue", code_de_remise="BIENVENUE"))
    assert "Bienvenue" in await _noms_des_remises(e1, ancienne)  # la commande d'avant porte la remise du code
    e2 = await second_appel(e1)
    await retrouver(e2)
    await e2.tour("et une reine en plus", ajouter=[{"article": "reine", "quantite": 1}])
    neuve = (await lignes_de_l_appel(e2))[0]
    assert "Bienvenue" in await _noms_des_remises(e2, str(neuve["numero"])), neuve


async def test_rang_du_client_sans_la_commande_remplacee(essai_de):
    """Le client vient de passer sa dixième commande (la dixième à moitié prix) et la change : la neuve n'est pas la onzième, elle EST la dixième."""
    e1, ancienne, _ = await premiere_commande(essai_de)
    telephone = (await ligne(e1, ancienne))["telephone"]
    await _poser_la_remise(e1, "FIDE", "Fidélité", "fidelite", '{"tous_les": 10}', '{"pourcentage": 50}')  # le second appel la lit à son chargement
    await e1.monde.c.execute("UPDATE mark.resto_client SET nb_commandes = 10 WHERE site_id = $1 AND telephone = $2", e1.monde.a, telephone)
    e2 = await second_appel(e1)
    await changer(e2)
    neuve = (await lignes_de_l_appel(e2))[0]
    assert "Fidélité" in await _noms_des_remises(e2, str(neuve["numero"])), neuve


async def test_remise_qui_ne_s_applique_plus_est_un_fait(essai_de):
    """Ex. deux margherita (21,80 €), deux euros offerts dès 20 € ; « une seule finalement » : le modèle sait que la remise tombe (il le dit avec ses mots)."""
    e1, ancienne = await _premiere_avec_remise(
        essai_de, "casa-italia", ("SEUIL", "Deux euros", "seuil_panier", '{"minimum": 2000}', '{"montant": 200}'),
        _geste("deux margherita normales", ajouter=[{"article": "margherita", "quantite": 2, "variante": "Normale"}]))
    assert "Deux euros" in await _noms_des_remises(e1, ancienne)
    e2 = await second_appel(e1)
    await retrouver(e2)
    reprise = e2.p["lignes"][0]
    r = await e2.tour("une seule margherita finalement", changer_quantite=[{"ligne": reprise["n"], "quantite": 1}])
    assert un_fait(r, "remise_ne_s_applique_plus") == ["Deux euros"], r


async def test_remise_qui_tombe_apres_une_allergie_est_dite_a_la_relecture(essai_de):
    """Cas voisin : « Ma fille est allergique aux noix. » puis « une seule margherita finalement » : la relecture qui repart porte la remise tombée (jamais oubliée
    parce que l'allergie a fait repartir l'accord)."""
    e1, ancienne = await _premiere_avec_remise(
        essai_de, "casa-italia", ("SEUIL", "Deux euros", "seuil_panier", '{"minimum": 2000}', '{"montant": 200}'),
        _geste("deux margherita normales", ajouter=[{"article": "margherita", "quantite": 2, "variante": "Normale"}]))
    e2 = await second_appel(e1)
    await retrouver(e2)

    async def rattraper(delai: float) -> bool:
        e2.fiche_de_l_appel["allergie"] = "noix"
        return True

    e2.ctx.rattraper = rattraper
    await e2.tour("ma fille est allergique aux noix")
    reprise = e2.p["lignes"][0]
    await e2.tour("une seule margherita finalement", changer_quantite=[{"ligne": reprise["n"], "quantite": 1}])
    await AC.jusqu_au_recapitulatif(e2)
    assert un_fait(e2.retours[-1], "remise_ne_s_applique_plus") == ["Deux euros"], e2.retours[-1]


# --------------------------------------------------------------------------- point 8


async def test_neuve_morte_la_recherche_rend_l_ancienne(essai_de):
    """La neuve d'un changement refusée par la caisse (puis en échec) : l'ancienne tient, c'est elle qu'un nouvel appel retrouve."""
    e1, ancienne, court = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await changer(e2)
    neuve = str((await lignes_de_l_appel(e2))[0]["numero"])
    for statut in ("refusee", "echec"):
        await e1.monde.c.execute("UPDATE mark.resto_commande SET statut = $2 WHERE numero = $1", uuid.UUID(neuve), statut)
        e3 = await second_appel(e1)
        await retrouver(e3)
        assert (e3.p.get("enregistree") or {}).get("numero") == ancienne, (statut, e3.retours[-1])
        assert (e3.p.get("enregistree") or {}).get("numero_court") == court


# --------------------------------------------------------------------------- point 9


async def test_ticket_de_l_imprimante_porte_la_modification(essai_de):
    """Ex. L12 imprimée, une regina ajoutée : le ticket de la neuve ouvre sur « MODIFICATION COMMANDE EN COURS : remplace L12 : + 1 Regina », comme la note HubRise."""
    e1, _, court = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await changer(e2)
    await e2.finir_l_appel()
    neuve = str((await lignes_de_l_appel(e2))[0]["numero"])
    commande = await commande_complete(e2.monde.c, e2.monde.a, neuve)
    sortie = TICKET.lignes_du_ticket(commande)
    style, tete = sortie[1]  # juste sous le numéro
    assert style == "gras" and tete.startswith(f"{MARQUE} : remplace {court} : ") and "Regina" in tete, sortie
    assert HT.commande_vers_hubrise(commande)["customer_notes"].startswith(tete)  # la même tête, par la même fonction


async def test_ticket_d_une_commande_annulee_ne_s_imprime_pas(essai_de):
    e1, ancienne, _ = await premiere_commande(essai_de)
    assert await liaison_db.creer_le_ticket(e1.monde.c, e1.monde.a, ancienne)
    await e1.monde.c.execute("UPDATE mark.resto_commande SET statut = 'annulee' WHERE numero = $1", uuid.UUID(ancienne))
    assert await liaison_db.ticket_a_imprimer(e1.monde.c, e1.monde.a) is None
    assert ancienne not in [t["numero"] for t in await liaison_db.tickets_non_imprimes(e1.monde.c, e1.monde.a, 0)]


# --------------------------------------------------------------------------- point 10


async def test_portail_l_ancienne_annulee_sans_alerte(essai_de, monkeypatch):
    """Le portail (le classeur est maître) : l'ancienne annulée chez nous est annulée partout ; rien n'est gardé « à dire » à une caisse, aucune alerte au restaurant.
    P14 (lot 3) : SMS et courriel au restaurant sont éteints par défaut ; le décor les allume (règle 2 : décor) et l'alerte est aussi cherchée au portail (A-1, toujours
    allumé) : sans quoi « aucune alerte » passait même si une alerte partait (plan du lot 4 § 2 bis, « test vidé par P14 »)."""
    alertes = _alertes(monkeypatch)
    allumer_sms_et_courriel(monkeypatch)
    e1, ancienne, _ = await premiere_commande(essai_de, envoyer=False)
    await e1.monde.c.execute(
        "INSERT INTO mark.resto_liaison (site_id, prise) VALUES ($1, 'portail') ON CONFLICT (site_id) DO UPDATE SET prise = 'portail'", e1.monde.a)
    await e1.finir_l_appel()
    e2 = await second_appel(e1)
    await changer(e2)
    await e2.finir_l_appel()
    apres = await ligne(e2, ancienne)
    assert apres["statut"] == "annulee" and apres["annulation_a_dire_le"] is None, apres
    assert alertes == []
    au_portail = await e1.monde.c.fetch("SELECT raison, numero FROM mark.resto_alerte WHERE site_id = $1", e1.monde.a)
    assert [dict(r) for r in au_portail] == [], au_portail


# --------------------------------------------------------------------------- point 13


async def test_retrouvee_par_deux_donnees_rien_de_personnel_au_modele(essai_de):
    """Ex. « C'est Léa, mon numéro c'est le 06… » depuis le fixe du bureau : la commande se charge, mais son téléphone, sa rue et sa note restent au code."""
    e1, ancienne, _ = await premiere_commande(essai_de)
    await e1.monde.c.execute(
        "UPDATE mark.resto_commande SET note = 'digicode 4512', adresse = '{\"voie\": \"12 rue des Lilas\", \"code_postal\": \"60300\", \"commune\": \"Senlis\"}'::jsonb "
        "WHERE numero = $1", uuid.UUID(ancienne))
    commande = await ligne(e1, ancienne)
    e2 = Essai(e1.monde, e1.monkeypatch, appelant="+33699999999")
    e2.source.prise = e1.source.prise
    assert commande["telephone"] == "+33612345678", commande  # le numéro dicté au premier appel (``AC.jusqu_a_l_enregistrement``)
    demande = {"telephone": "0612345678", "prenom": commande["prenom"]}
    await e2.tour(f"c'est {commande['prenom']}, mon numéro c'est le zéro six douze trente-quatre cinquante-six soixante-dix-huit", **{K.CASE_RETROUVER: demande})
    assert (e2.p.get("enregistree") or {}).get("numero") == ancienne, e2.retours[-1]
    vu = ETAT.texte(e2.fiche_de_l_appel, e2.ctx.appel) or ""
    chiffres = str(commande["telephone"])[-9:]
    assert chiffres not in vu.replace(" ", ""), vu
    assert "Lilas" not in vu and "4512" not in vu, vu


# --------------------------------------------------------------------------- point 14


async def test_issue_seulement_si_cet_appel_a_ecrit(essai_de):
    e1, _, _ = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await retrouver(e2)
    assert e2.fiche_de_l_appel.get("call_disposition") != "commande_enregistree", e2.fiche_de_l_appel.get("call_disposition")
    await e2.tour("et une regina normale en plus", ajouter=[REGINA])
    assert e2.fiche_de_l_appel.get("call_disposition") == "commande_enregistree", e2.fiche_de_l_appel.get("call_disposition")


# --------------------------------------------------------------------------- R1, R2, R3


async def test_annulation_apres_une_allergie_vise_la_commande_gardee(essai_de):
    """Client « Ma fille est allergique aux noix. … Non, annulez-la. » / avant : « introuvable », la commande reste en caisse / après : la question, puis au « oui » la
    commande gardée est marquée ; la fin de l'appel la retire, rien d'autre ne part."""
    e1, ancienne, _ = await premiere_commande(essai_de)
    envois = len(e1.source.prise.recues)
    e2 = await second_appel(e1)
    await retrouver(e2)

    async def rattraper(delai: float) -> bool:
        e2.fiche_de_l_appel["allergie"] = "noix"
        return True

    e2.ctx.rattraper = rattraper
    await e2.tour("ma fille est allergique aux noix")
    await e2.tour("non, annulez-la", **{CASE_ANNULER: True})
    question = CONV.question_de(e2.p)
    assert question is not None and question.get("type") == RQ.TYPE_ANNULATION, e2.retours[-1]
    await _oui(e2)
    assert (await ligne(e2, ancienne))["annulation_demandee_par"] == str(e2.ctx.run_id)
    await e2.finir_l_appel()
    assert (await ligne(e2, ancienne))["statut"] == "annulee" and len(e2.source.prise.recues) == envois
    assert await lignes_de_l_appel(e2) == []


async def test_nouvel_accord_apres_une_allergie_dit_le_nouveau_total(essai_de):
    """Client « Ma fille est allergique aux noix. Ajoutez une regina. » / « Oui. » / avant : le modèle reçoit le total de la commande d'avant (la regina oubliée) /
    après : le total redit est celui de la commande écrite."""
    e1, ancienne, _ = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await retrouver(e2)

    async def rattraper(delai: float) -> bool:
        e2.fiche_de_l_appel["allergie"] = "noix"
        return True

    e2.ctx.rattraper = rattraper
    await e2.tour("ma fille est allergique aux noix")
    await e2.tour("et une regina normale en plus", ajouter=[REGINA])
    await AC.jusqu_a_l_enregistrement(e2)
    neuve = (await lignes_de_l_appel(e2))[0]
    assert neuve["total"] > (await ligne(e2, ancienne))["total"], neuve
    assert e2.p["enregistree"]["total"] == neuve["total"], e2.p["enregistree"]


async def test_gardez_la_puis_un_ajout_change_la_commande(essai_de):
    """Client « Annulez-la. » / « Oui. » / « Non, gardez-la, et ajoutez une regina. » / avant : deux tickets (l'ancienne et une commande neuve avec la seule regina) /
    après : la neuve remplace l'ancienne (margherita et regina), un seul ticket de plus, l'ancienne retirée."""
    e1, ancienne, court = await premiere_commande(essai_de)
    envois = len(e1.source.prise.recues)
    e2 = await second_appel(e1)
    await retrouver(e2)
    await e2.tour("annulez-la", **{CASE_ANNULER: True})
    await _oui(e2)
    await e2.tour("non, gardez-la, et ajoutez une regina normale", **{CASE_GARDER: True}, ajouter=[REGINA])
    neuve = await lignes_de_l_appel(e2)
    assert [(str(n["remplace"]), n["numero_court"]) for n in neuve] == [(ancienne, court)], neuve
    await e2.finir_l_appel()
    parties = e2.source.prise.recues[envois:]
    assert [str(c["numero"]) for c in parties] == [str(neuve[0]["numero"])], parties
    assert sorted(l["code_caisse"] for l in parties[0]["lignes"]) == ["PIZ-MARGHERITA-NORMALE", "PIZ-REGINA-NORMALE"], parties[0]["lignes"]
    assert (await ligne(e2, ancienne))["statut"] == "annulee"


async def test_annulation_deja_demandee_par_un_autre_appel(essai_de):
    """Deux appels pour la même commande : le premier a dit « oui » à l'annulation ; au second, le modèle sait qu'elle est déjà demandée (pas « impossible »)."""
    e1, ancienne, _ = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await retrouver(e2)
    await e2.tour("annulez-la", **{CASE_ANNULER: True})
    await _oui(e2)
    e3 = await second_appel(e1)
    await retrouver(e3)
    await e3.tour("annulez-la", **{CASE_ANNULER: True})
    r = await _oui(e3)
    assert un_fait(r, "raison") != "annulation_impossible", r
    assert un_fait(r, "annulation_deja_demandee") is True, r
    assert (await ligne(e3, ancienne))["annulation_demandee_par"] == str(e2.ctx.run_id)


# --------------------------------------------------------------------------- R4


async def test_mot_du_remplacement_reglable(essai_de):
    e1, _, court = await premiere_commande(essai_de)
    await e1.monde.c.execute("UPDATE mark.resto_reglage SET mot_du_remplacement = 'annule et remplace' WHERE site_id = $1", e1.monde.a)
    e2 = await second_appel(e1)
    await changer(e2)
    await e2.finir_l_appel()
    commande = await commande_complete(e2.monde.c, e2.monde.a, str((await lignes_de_l_appel(e2))[0]["numero"]))
    assert TICKET.lignes_du_ticket(commande)[1][1].startswith(f"{MARQUE} : annule et remplace {court} : ")
    assert HT.commande_vers_hubrise(commande)["customer_notes"].startswith(f"{MARQUE} : annule et remplace {court} : ")


async def test_declinaison_dite_gardee_a_la_reprise(essai_de):
    """Audit B2 : la ligne reprise porte la déclinaison qui a été dite (la margherita « Normale » du premier appel), comme une ligne ajoutée avec sa variante."""
    e1, _, _ = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await retrouver(e2)
    assert e2.p["lignes"][0].get("declinaison_dite") == "Normale", e2.p["lignes"][0]
