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


async def test_cmd11_un_non_a_la_relecture_d_un_changement_ramene_le_panier_a_la_version_accordee(faire_monde, monkeypatch):
    """Décision du coordinateur (03/12 11 h 44, point 1) : Client « Non, laissez comme avant. » à la relecture d'un changement / le panier REVIENT à la version accordée (celle en
    base, qui partira) et le modèle reçoit ``version_d_avant_reste``. Décor : le panier changé (trois margheritas) sans écriture, comme avant une relecture."""
    from api.services.commande import moteur

    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await partie.recette("E16")
    enregistre = C.lignes_de(partie.p)
    partie.p["lignes"][0]["quantite"] = 3
    assert C.lignes_de(partie.p) != enregistre
    faits = moteur.revenir_a_la_version_d_avant(partie.p)
    assert faits.get("version_d_avant_reste") is True, faits
    assert C.lignes_de(partie.p) == enregistre, dict(C.lignes_de(partie.p))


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
