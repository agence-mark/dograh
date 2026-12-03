"""[.mark] Clôture du moteur, lot 3 (fiche 10) : le changement d'une commande déjà enregistrée.

- CMD-11 (99-a-valider, case 10 de 01-commande) : « non » à la relecture d'un changement, la version accordée d'avant reste en base, et le modèle reçoit le fait
  ``version_d_avant_reste`` (aujourd'hui introuvable).
- DS-9 (20-decisions-sensibles) : plusieurs commandes concordantes par deux données, le code demande la donnée qui départage, sans compter d'essai.
"""

from __future__ import annotations

from api.tests.mark.partie_1 import combinaisons as C


def _faits(o: C.Observation) -> dict:
    faits: dict = {}
    for x in (o.retour or {}).get("resultats") or []:
        faits.update(x.get("faits") or {})
    return faits


async def test_cmd11_un_changement_qui_n_aboutit_pas_dit_au_modele_que_la_version_d_avant_reste(faire_monde, monkeypatch):
    """Client (commande enregistrée, une margherita) « En fait mettez-en deux. » (le chiffrage refuse) / avant : le panier revient, mais aucun fait ne dit au modèle que la commande
    d'avant reste / après : le fait ``version_d_avant_reste`` ; la base garde la version accordée d'avant."""
    from api.services.commande.moteur import changement
    from api.services.commande.resultat import Resultat

    async def refuse(*_a, **_k):
        return Resultat("INTERDIT", {"raison": "rupture"}, "")

    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await partie.recette("E16")
    enregistre = C.lignes_de(partie.p)
    monkeypatch.setattr(changement, "chiffrer_le_panier", refuse)
    o = await partie.geste("G8")
    faits = {}
    for x in (o.retour or {}).get("resultats") or []:
        if x.get("operation") == "changer_la_commande_enregistree":
            faits = x.get("faits") or {}
    assert faits.get("version_d_avant_reste") is True, o.retour
    assert C.lignes_de(o.apres) == enregistre, dict(C.lignes_de(o.apres))
    assert sum(int(l.get("quantite") or 0) for l in (o.base or {}).get("lignes") or []) == sum(enregistre.values()), o.base


async def _changer_puis_repondre(faire_monde, monkeypatch, sens: str, dit: str):
    """Par la porte, sans aucun appel direct au moteur : commande enregistrée à une margherita, « mettez-en deux » (G8, réécrite tout de suite en base), puis la réponse du client
    à la question « c'est bon ? » que la porte pose. Rend (la partie, le retour de la réponse, la quantité en base après la réponse)."""
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await partie.recette("E16")
    o = await partie.geste("G8")
    assert sum(int(l.get("quantite") or 0) for l in o.base["lignes"]) == 2, o.base  # le changement est écrit tout de suite (rien ne se perd si l'appel coupe)
    q = C.question(partie.p)
    partie.e.dit(dit)
    retour = await partie.e.fiche(reponse={"question_id": q.get("id") or "Q-0", "sens": sens})  # la question « c'est bon ? » que la porte pose (sans elle, la réponse est écartée)
    base, _ = await partie._lire_la_base()
    return partie, retour, sum(int(l.get("quantite") or 0) for l in base["lignes"])


def _faits_du_retour(retour: dict) -> dict:
    faits: dict = {}
    for x in (retour or {}).get("resultats") or []:
        faits.update(x.get("faits") or {})
    return faits


async def test_cmd11_un_non_a_la_relecture_d_un_changement_remet_la_version_d_avant_en_base_et_dans_le_panier(faire_monde, monkeypatch):
    """Décision du coordinateur (03/12, applique CMD-11 et P8, et la décision du 03/12 11 h 44) : Client « Mettez deux pizzas. » / Agent « Deux margheritas, 24 €, c'est bon ? » /
    Client « Non, laissez comme avant. » / la version d'avant (une margherita) est remise EN BASE et dans le panier, le modèle reçoit ``version_d_avant_reste``.
    Remplace l'ancien test n° 2, qui montait le décor à la main sans passer par la porte (le chemin du « non » y était mort en production : la commande enregistrée est réécrite au tour même)."""
    partie, retour, en_base = await _changer_puis_repondre(faire_monde, monkeypatch, "refuse", "Non, laissez comme avant.")
    assert en_base == 1, f"la version d'avant n'est pas remise en base : {en_base} margherita(s)"
    assert sum(C.lignes_de(partie.p).values()) == 1, dict(C.lignes_de(partie.p))
    assert _faits_du_retour(retour).get("version_d_avant_reste") is True, retour


async def test_cmd11_temoin_un_oui_a_la_relecture_d_un_changement_laisse_la_version_ecrite(faire_monde, monkeypatch):
    """Témoin (même décision) : Client « Oui, c'est bon. » / rien ne change, la version écrite (deux margheritas) reste en base et dans le panier."""
    partie, retour, en_base = await _changer_puis_repondre(faire_monde, monkeypatch, "accepte", "Oui, c'est bon.")
    assert en_base == 2, en_base
    assert sum(C.lignes_de(partie.p).values()) == 2, dict(C.lignes_de(partie.p))
    assert "version_d_avant_reste" not in str(retour), retour


# --------------------------------------------------------------------------- DS-9

import json  # noqa: E402
from datetime import timedelta  # noqa: E402

from api.services.commande import contrat as K  # noqa: E402
from api.tests.mark.partie_1.test_p1f_lot10b_b_retrouver import (  # noqa: E402, F401
    VOIE, TEL, base_essai, base_prete, commerce, monde, poser, retrouver, sans_panier, faits_du_modele,
)


async def test_ds9_deux_commandes_concordantes_d_un_autre_telephone_demandent_la_donnee_qui_departage(monde):
    """Client (d'un autre téléphone) « C'est Karim, au 12 rue de la République. » (deux commandes concordent par deux données) / avant : « introuvable », « une donnée de plus » et
    un essai compté / après : le code demande la donnée qui départage ; rien n'est dit des deux commandes (jamais de candidats d'un autre téléphone)."""
    await poser(monde, "L12", prenom="Karim")
    await poser(monde, "L14", prenom="Karim", lignes=(("Tiramisu", 1),), il_y_a=timedelta(minutes=10))
    r = await retrouver(monde, {"prenom": "Karim", "adresse": VOIE})
    assert r.statut != "INTROUVABLE" and sans_panier(r).get("il_manque") == "une_donnee_qui_departage", r
    assert "candidats" not in r.faits and "commande" not in r.faits, r.faits
    vu = faits_du_modele(r)
    assert "L12" not in vu and "L14" not in vu and "Tiramisu" not in vu and "regina" not in vu.lower(), vu


async def test_ds9_la_demande_de_depart_age_ne_compte_pas_d_essai_et_la_donnee_de_plus_retrouve(essai_de):
    """Client « Karim, au 12 rue de la République. » / Agent « Il me faut une précision de plus : qu'avez-vous commandé ? » / Client « Un tiramisu. » / Agent « Votre commande
    L14… » : la première demande ne compte pas d'essai (il en reste deux), la seconde retrouve la L14."""
    e = await essai_de()
    await poser(e.monde, "L12", tel="+33600000001", prenom="Karim")
    await poser(e.monde, "L14", tel="+33600000001", prenom="Karim", lignes=(("Tiramisu", 1),), il_y_a=timedelta(minutes=10))
    r = await e.tour("Karim, au 12 rue de la République", retrouver_une_commande_enregistree={"prenom": "Karim", "adresse": VOIE})
    assert "une_donnee_qui_departage" in json.dumps(r, ensure_ascii=False), r
    assert int(e.fiche_de_l_appel.get(K.CLE_ESSAIS_DE_RETROUVER) or 0) == 0, e.fiche_de_l_appel.get(K.CLE_ESSAIS_DE_RETROUVER)
    r = await e.tour("Karim, 12 rue de la République, un tiramisu", retrouver_une_commande_enregistree={"prenom": "Karim", "adresse": VOIE, "articles": ["un tiramisu"]})
    assert "L14" in json.dumps(r, ensure_ascii=False) and "L12" not in json.dumps(r, ensure_ascii=False), r
    assert int(e.fiche_de_l_appel.get(K.CLE_ESSAIS_DE_RETROUVER) or 0) == 0


async def test_ds9_temoin_deux_commandes_du_meme_numero_demandent_laquelle_sans_compter_d_essai(essai_de):
    """Témoin (déjà tenu) : Client (deux commandes à son numéro) « Ma commande. » / Agent « Laquelle : celle de 19 h ou celle de 20 h ? » : aucun essai compté."""
    e = await essai_de()
    await poser(e.monde, "L12", tel="+33600000001", prenom="Karim")
    await poser(e.monde, "L14", tel="+33600000001", prenom="Karim", lignes=(("Tiramisu", 1),), il_y_a=timedelta(minutes=10))
    from api.services.commande.moteur import Appelant, Reglages
    from api.services.commande import moteur, panier as P
    from api.tests.mark.partie_1.test_p1f_lot10b_b_retrouver import source_de

    r = await moteur.retrouver_commande(source_de(e.monde), P.nouveau(), Reglages(), Appelant("+33600000001", "appel-courant"), None, demande={}, essais=0)
    assert r.statut == "AMBIGU" and sorted(c["numero_court"] for c in r.faits["candidats"]) == ["L12", "L14"], r


async def test_ds9_la_demande_qui_departage_est_bornee_a_deux_puis_c_est_introuvable(essai_de):
    """Décision du coordinateur (03/12 11 h 44, point 2) : deux demandes au plus, comptées à part ; la troisième suit la voie d'« introuvable » (un essai compté)."""
    e = await essai_de()
    await poser(e.monde, "L12", tel="+33600000001", prenom="Karim")
    await poser(e.monde, "L14", tel="+33600000001", prenom="Karim", lignes=(("Tiramisu", 1),), il_y_a=timedelta(minutes=10))
    demande = {"prenom": "Karim", "adresse": VOIE}
    for dit in ("Karim, 12 rue de la République", "Karim, toujours 12 rue de la République"):
        r = await e.tour(dit, retrouver_une_commande_enregistree=dict(demande))
        assert "une_donnee_qui_departage" in json.dumps(r, ensure_ascii=False), r
    assert int(e.fiche_de_l_appel.get(K.CLE_ESSAIS_DE_RETROUVER) or 0) == 0
    r = await e.tour("Karim, encore 12 rue de la République", retrouver_une_commande_enregistree=dict(demande))
    assert "une_donnee_qui_departage" not in json.dumps(r, ensure_ascii=False) and "INTROUVABLE" in json.dumps(r, ensure_ascii=False), r
    assert int(e.fiche_de_l_appel.get(K.CLE_ESSAIS_DE_RETROUVER) or 0) == 1


async def test_ds9_une_egalite_apres_la_donnee_de_plus_redemande_dans_la_borne(essai_de):
    """Décision du coordinateur (point 3) : la donnée de plus qui concorde avec les deux commandes ne départage pas : nouvelle demande (la borne court)."""
    e = await essai_de()
    await poser(e.monde, "L12", tel="+33600000001", prenom="Karim")
    await poser(e.monde, "L14", tel="+33600000001", prenom="Karim", il_y_a=timedelta(minutes=10))
    await e.tour("Karim, 12 rue de la République", retrouver_une_commande_enregistree={"prenom": "Karim", "adresse": VOIE})
    r = await e.tour("Karim, 12 rue de la République, une regina", retrouver_une_commande_enregistree={"prenom": "Karim", "adresse": VOIE, "articles": ["une regina"]})
    assert "une_donnee_qui_departage" in json.dumps(r, ensure_ascii=False), r
    assert int(e.fiche_de_l_appel.get("retrouver_departages") or 0) == 2
