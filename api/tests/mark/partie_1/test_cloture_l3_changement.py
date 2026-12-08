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


# --------------------------------------------------------------------------- CMD-11, reprise 2 (second audit, décisions du coordinateur du 03/12 13 h 12)

import uuid  # noqa: E402

from api.services.actions_communes import conversation as CONV  # noqa: E402
from api.services.actions_communes.du import RIEN_CHANGE  # noqa: E402
from api.services.actions_communes import parole as PAROLE  # noqa: E402
from api.services.commande import porte as PORTE  # noqa: E402
from api.services.mots_dits import montant_en_lettres  # noqa: E402
from api.services.phrases.catalogue import REPONSE_PERDUE  # noqa: E402
from api.services.workflow import parole_de_la_fiche as PF  # noqa: E402
from api.tests.mark.partie_1 import aides_de_la_commande as AC  # noqa: E402


def _question_du_changement(p: dict) -> dict:
    q = CONV.question_de(p) or {}
    return q if q.get("type") == "changement_a_relire" else {}


def _lignes_en_base(base: dict | None) -> list[tuple[str, int]]:
    return sorted((str(l.get("nom")), int(l.get("quantite") or 0)) for l in (base or {}).get("lignes") or [])


async def _enregistree_par_l_essai(essai_de):
    e = await essai_de("casa-italia")
    await AC.a_emporter(e)
    await AC.premier_article(e)
    await AC.refuser_la_proposition(e)
    await AC.jusqu_a_l_enregistrement(e)
    return e


async def test_cmd11_grave_reprise_d_un_autre_appel_au_non_un_seul_fait_la_version_d_avant_reste(essai_de):
    """Grave (second audit) : commande d'un autre appel reprise, « et une regina en plus » (une neuve de cet appel la remplace), « Non, laissez comme avant. » / avant : deux faits
    contraires, ``changement_annule`` puis ``version_d_avant_non_remise`` / après : un seul fait, juste (P8) : la base est revenue, ``version_d_avant_reste``. Agent « Je garde votre
    commande d'avant. »"""
    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import changer, lignes_de_l_appel, premiere_commande, second_appel

    e1, ancienne, _ = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await changer(e2)
    q = _question_du_changement(e2.p)
    assert q.get("id"), CONV.question_de(e2.p)
    r = await e2.tour("Non, laissez comme avant.", reponse={"question_id": q["id"], "sens": "refuse"})
    faits = _faits_du_retour(r)
    assert faits.get("version_d_avant_reste") is True, r
    assert "changement_annule" not in faits and "version_d_avant_non_remise" not in faits, faits
    vu = json.dumps(r, ensure_ascii=False)
    assert PORTE.A_FAIRE_DES_FAITS["changement_annule"] not in vu and PORTE.A_FAIRE_DES_FAITS["version_d_avant_non_remise"] not in vu, vu
    assert str((e2.p.get("enregistree") or {}).get("numero")) == ancienne, e2.p.get("enregistree")  # la commande de l'autre appel redevient celle de cet appel
    assert [l["statut"] for l in await lignes_de_l_appel(e2)] == ["annulee"]  # la neuve écrite pour rien est annulée


async def test_cmd11_le_modele_dit_le_nouveau_total_et_la_question_le_code_ne_dit_rien(essai_de):
    """Qui dit le total (C6 n° 6, décision d'Evan 25/11 9 h 30, 30-contrats ; coordinateur 03/12 13 h 12) : Client « Mettez-en deux. » / modèle « C'est changé. » / code « Ça fait
    maintenant …, c'est bon ? » ; le modèle ne reçoit pas le total à dire.
    Une seule voix (lot C) : le modèle dit le nouveau total et pose la question ; le code ne dit rien, il exige le montant de la phrase."""
    e = await _enregistree_par_l_essai(essai_de)
    r = await e.tour("finalement mettez-en deux", changer_quantite=[{"ligne": e.p["lignes"][0]["n"], "quantite": 2}])
    textes = e.fiche_de_l_appel.get(PORTE.CLE_TEXTES_DU_CODE) or {}
    assert not textes.get("suffixe"), textes  # le code ne dit plus « Ça fait maintenant … »
    assert (textes.get("chiffres_exiges") or {}).get("montant") == montant_en_lettres(int(e.p["enregistree"]["total"])), textes  # K2 : le montant exigé de la phrase du modèle
    assert "changement_a_relire" not in (r.get("faits") or {}), r.get("faits")
    assert _question_du_changement(e.p).get("id"), CONV.question_de(e.p)


async def test_cmd11_le_numero_qui_change_avec_le_mode_est_dit_par_le_modele_avec_la_question(essai_de):
    """Numéro (coordinateur 03/12 13 h 12) : réglage « numéro préfixé par le type », E12 à emporter, reprise / Client « Finalement en livraison. » / avant : la question « c'est bon ? »
    perdait la phrase du nouveau numéro / après : le code dit « Votre numéro de commande devient L12. » puis le nouveau total et « c'est bon ? »."""
    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import premiere_commande, retrouver, second_appel

    e1, ancienne, court = await premiere_commande(essai_de)
    c, site = e1.monde.c, e1.monde.a
    await c.execute("UPDATE mark.resto_reglage SET numero_mode = 'type' WHERE site_id = $1", site)
    await c.execute("UPDATE mark.resto_commande SET numero_court = 'E' || $2 WHERE numero = $1", uuid.UUID(ancienne), court)
    e2 = await second_appel(e1)
    await retrouver(e2)
    await e2.tour("finalement en livraison au 12 rue de la République à Senlis", mode_de_retrait="livraison", adresse="12 rue de la République", commune="Senlis")
    textes = e2.fiche_de_l_appel.get(PORTE.CLE_TEXTES_DU_CODE) or {}
    assert not textes.get("suffixe"), textes  # le code ne dit plus « Votre numéro de commande devient … » : le modèle le dit (consigne ``a_faire_du_numero``)
    assert PORTE.A_DU_NUMERO_DE_COMMANDE_CHANGE == textes.get("a_faire_du_numero"), textes
    assert _question_du_changement(e2.p).get("id"), CONV.question_de(e2.p)


async def test_cmd11_heure_seule_l_heure_exigee_et_la_question_sans_redire_le_total(essai_de):
    """Heure seule (RC3 ; coordinateur 03/12 13 h 12) : Client « Plutôt pour 19 h. » / Agent « C'est noté pour dix-neuf heures, c'est bon ? » : l'heure exigée comme avant, le total
    n'est pas redit ; la question du changement est ouverte."""
    e = await _enregistree_par_l_essai(essai_de)
    total = montant_en_lettres(int(e.p["enregistree"]["total"]))
    r = await e.tour("plutôt pour dix-neuf heures", heure="dix-neuf heures")
    textes = e.fiche_de_l_appel.get(PORTE.CLE_TEXTES_DU_CODE) or {}
    exiges = textes.get("chiffres_exiges") or {}
    assert exiges.get("quand") and "montant" not in exiges, textes
    assert total not in str(textes.get("suffixe") or ""), textes
    assert _question_du_changement(e.p).get("id"), CONV.question_de(e.p)
    d = PF.decider_apres_la_fiche(e.fiche_de_l_appel, r, {"a_dire": f"C'est noté pour {exiges['quand']}, c'est bon ?"})
    assert d.mode == PAROLE.A_DIRE_SEUL and str(d.a_dire).rstrip().endswith("?") and total not in str(d.a_dire), d


async def test_cmd11_deux_changements_sans_reponse_le_non_revient_a_la_version_accordee(faire_monde, monkeypatch):
    """Coordinateur 03/12 13 h 12 : la version de référence ne bouge qu'à un « oui ». Client « Mettez-en deux… plutôt une regina. » / Agent « Une regina, c'est bon ? » /
    Client « Non. » / avant : retour à la version du milieu (deux margheritas) / après : la margherita accordée, en base et dans le panier."""
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await partie.recette("E16")
    accordee = C.lignes_de(partie.p)
    base_accordee, _ = await partie._lire_la_base()
    await partie.geste("G8")
    await partie.geste("G11")
    q = _question_du_changement(partie.p)
    assert q.get("id"), CONV.question_de(partie.p)
    partie.e.dit("Non.")
    await partie.e.fiche(reponse={"question_id": q["id"], "sens": "refuse"})
    base, _ = await partie._lire_la_base()
    assert C.lignes_de(partie.p) == accordee, dict(C.lignes_de(partie.p))
    assert _lignes_en_base(base) == _lignes_en_base(base_accordee), base


async def test_cmd11_un_non_qui_porte_un_autre_changement_garde_la_version_accordee(faire_monde, monkeypatch):
    """Famille (une question ouverte ne remplace pas la référence sans « oui ») : Client « Mettez-en deux. » / « Non, mettez plutôt une regina. » (le non et un autre changement dans
    la même fiche) / « Non. » / avant : la référence devenait la version refusée (deux margheritas) / après : la margherita accordée."""
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await partie.recette("E16")
    accordee = C.lignes_de(partie.p)
    base_accordee, _ = await partie._lire_la_base()
    await partie.geste("G8")
    q = _question_du_changement(partie.p)
    partie.e.dit("Non, mettez plutôt une regina.")
    await partie.e.fiche(reponse={"question_id": q["id"], "sens": "refuse"}, ajouter=[{"article": "regina", "quantite": 1, "variante": "Normale"}])
    q = _question_du_changement(partie.p)
    assert q.get("id"), CONV.question_de(partie.p)
    partie.e.dit("Non.")
    await partie.e.fiche(reponse={"question_id": q["id"], "sens": "refuse"})
    base, _ = await partie._lire_la_base()
    assert C.lignes_de(partie.p) == accordee, dict(C.lignes_de(partie.p))
    assert _lignes_en_base(base) == _lignes_en_base(base_accordee), base


async def test_cmd11_fiche_vide_pendant_c_est_bon_la_question_reste_et_p3(faire_monde, monkeypatch):
    """Cas perdu de ``test_cloture_b8_controle_long_commande`` (coordinateur 03/12 13 h 12, point 6) : E18 (« c'est bon ? » attend), « D'accord. » : fiche vide, rejouée dans le
    tour / la relance du tour, puis P3 (la question attend, rien n'est dû de neuf) ; la question et la version accordée restent : une fiche vide n'est ni un « oui » ni un « non »."""
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await partie.recette("E18")
    q = _question_du_changement(partie.p)
    assert q.get("id"), CONV.question_de(partie.p)
    premiere = await partie.geste("G30")
    seconde = await partie.geste("G31")
    assert (premiere.decision.mode, premiere.decision.motif) == (PAROLE.SECOND_PASSAGE, RIEN_CHANGE), premiere.decision
    assert (seconde.decision.mode, seconde.decision.a_dire, seconde.decision.motif) == (PAROLE.A_DIRE_SEUL, None, REPONSE_PERDUE), seconde.decision
    assert _question_du_changement(partie.p).get("id") == q["id"], CONV.question_de(partie.p)
    assert isinstance(partie.p.get(K.CLE_VERSION_A_RELIRE), dict), "la version accordée n'est plus gardée"


async def test_cmd11_tout_retirer_d_une_commande_enregistree_une_seule_consigne_l_annulation(faire_monde, monkeypatch):
    """Famille (deux faits contraires) : Client « Enlevez la première. » (la seule ligne : c'est l'annuler, DC4) / avant : la consigne « la version d'avant reste, sans prix, demande-lui ce
    qu'elle veut » partait avec celle de l'annulation (« en disant le montant ») / après : la question de l'annulation seule."""
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await partie.recette("E16")
    o = await partie.geste("G7")
    assert C.question(partie.p).get("type") == "annulation_enregistree", C.question(partie.p)
    vu = json.dumps(o.retour, ensure_ascii=False)
    assert PORTE.A_FAIRE_DES_FAITS["version_d_avant_reste"] not in vu, vu
    # Assertion retirée par décision (coordinateur 03/12 23 h 05 bis, 4e refus du juge E18 : on simplifie, commit 2c61e9e45) : elle vérifiait l'absence de la forme
    # « sans question » (``A_FAIRE_DES_FAITS_SANS_QUESTION``), retirée du code avec la décision ; il ne reste qu'une forme du fait, vérifiée par l'assertion ci-dessus.


async def test_cmd11_la_base_refuse_de_remettre_la_version_d_avant_un_seul_fait(faire_monde, monkeypatch):
    """Famille (deux faits contraires) : « Mettez-en deux. » / « Non. » et la base refuse de réécrire la version d'avant / avant : ``version_d_avant_non_remise`` partait avec
    ``commande_d_avant_gardee`` (la commande d'avant gardée : le contraire) / après : le seul fait ``version_d_avant_non_remise``, la version écrite reste en base."""
    from api.services.commande.moteur import changement
    from api.services.commande.resultat import Resultat

    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await partie.recette("E16")
    await partie.geste("G8")
    q = _question_du_changement(partie.p)

    async def refuse(*_a, **_k):
        return Resultat("INTERDIT", {"raison": "rupture"}, "")

    monkeypatch.setattr(changement, "reecrire", refuse)
    partie.e.dit("Non.")
    retour = await partie.e.fiche(reponse={"question_id": q["id"], "sens": "refuse"})
    faits = _faits_du_retour(retour)
    assert faits.get("version_d_avant_non_remise") is True, retour
    assert not faits.get("version_d_avant_reste") and not faits.get("commande_d_avant_gardee"), faits
    base, _ = await partie._lire_la_base()
    assert sum(q for _, q in _lignes_en_base(base)) == 2, base


async def test_cmd11_une_annulation_puis_une_commande_neuve_la_reference_est_la_neuve(faire_monde, monkeypatch):
    """Famille : « Mettez-en deux. » (« c'est bon ? » sans réponse), « Annulez ma commande. » « Oui. », puis une regina accordée et enregistrée, « mettez-en deux », « Non. » /
    la référence est la regina accordée, jamais la margherita d'une commande annulée."""
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await partie.recette("E16")
    await partie.geste("G8")
    await partie.geste("G22")
    await partie.geste("G23")
    assert partie.p.get("annulee") or (partie.p.get("enregistree") or {}).get("annulee"), partie.p.get("etape")
    await partie._executer("neuve", "une regina normale", {"ajouter": [{"article": "regina", "quantite": 1, "variante": "Normale"}]}, None)
    for _ in range(6):
        if partie.p.get("enregistree") and not partie.p.get("annulee") and C.lignes_de(partie.p):
            break
        q = C.question(partie.p)
        if q.get("type") == "relecture":
            await partie._executer("oui", "oui par carte", {"reponse": {"question_id": q["id"], "sens": "accepte"}, "moyen_de_paiement": "carte_bancaire"}, None)
        elif q.get("id"):
            await partie._executer("oui", "oui", {"reponse": {"question_id": q["id"], "sens": "accepte"}}, None)
        else:
            await partie._executer("fin", "c'est tout, Léa", {"c_est_tout": True, "prenom": "Léa"}, None)
    accordee = C.lignes_de(partie.p)
    assert partie.p.get("enregistree") and sum(accordee.values()) == 1, (partie.p.get("etape"), dict(accordee))
    await partie._executer("deux", "mettez-en deux", {"changer_quantite": [{"ligne": partie.p["lignes"][0]["n"], "quantite": 2}]}, None)
    q = _question_du_changement(partie.p)
    assert q.get("id"), CONV.question_de(partie.p)
    partie.e.dit("Non.")
    await partie.e.fiche(reponse={"question_id": q["id"], "sens": "refuse"})
    assert C.lignes_de(partie.p) == accordee, dict(C.lignes_de(partie.p))


async def test_cmd11_un_changement_qui_ramene_a_la_version_accordee_ferme_la_question(essai_de):
    """Famille (un « non » ne doit jamais écrire une neuve identique) : commande d'un autre appel reprise, « et une regina en plus » (« c'est bon ? »), puis « finalement pas de
    regina » : la commande d'origine redevient celle de l'appel (``changement_annule``) ; il n'y a plus rien à confirmer : la question tombe avec sa garde."""
    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import changer, premiere_commande, second_appel

    e1, ancienne, _ = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await changer(e2)
    assert _question_du_changement(e2.p).get("id"), CONV.question_de(e2.p)
    regina = next(l["n"] for l in e2.p["lignes"] if "regina" in str(l.get("nom")).lower())
    r = await e2.tour("finalement pas de regina", retirer_article=[regina])
    assert _faits_du_retour(r).get("changement_annule") is True, r
    assert str((e2.p.get("enregistree") or {}).get("numero")) == ancienne
    assert not _question_du_changement(e2.p) and K.CLE_VERSION_A_RELIRE not in e2.p, (CONV.question_de(e2.p), e2.p.get(K.CLE_VERSION_A_RELIRE))


# --------------------------------------------------------------------------- juge E18, coordinateur 03/12 22 h 20 : un « non » dans la même fiche qu'un autre geste


async def _e18_avec_sa_version_accordee(faire_monde, monkeypatch):
    """E16 (une margherita enregistrée, la version accordée), puis « mettez-en deux » (G8) : E18, « c'est bon ? » attend. Rend (la partie, les lignes et la base accordées)."""
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await partie.recette("E16")
    accordee, (base_accordee, _) = C.lignes_de(partie.p), await partie._lire_la_base()
    await partie.geste("G8")
    assert _question_du_changement(partie.p).get("id"), CONV.question_de(partie.p)
    return partie, accordee, base_accordee


async def _apres_le_non(partie, codes: tuple[str, ...]):
    o = await partie.fusion(codes)
    assert o is not None, codes
    base, _ = await partie._lire_la_base()
    return o, base


async def test_cmd11_non_et_en_livraison_sans_adresse_panier_base_et_version_accordee_egaux(faire_monde, monkeypatch):
    """Coordinateur 03/12 22 h 20 (R-G du juge E18, G15+G24) : Client « Non, et en livraison. » (sans adresse) / Agent « Je garde votre commande comme avant. Pour la livraison, à
    quelle adresse ? » / avant : le changement incomplet remettait le panier d'avant la fiche (deux margheritas) et défaisait dans le panier le « non » écrit en base / après : panier,
    base et version accordée égaux (une margherita, à emporter)."""
    partie, accordee, base_accordee = await _e18_avec_sa_version_accordee(faire_monde, monkeypatch)
    o, base = await _apres_le_non(partie, ("G15", "G24"))
    assert C.lignes_de(partie.p) == accordee, f"panier {dict(C.lignes_de(partie.p))} / version accordée {dict(accordee)}"
    assert _lignes_en_base(base) == _lignes_en_base(base_accordee), base
    assert partie.p.get("mode") == "emporter" and (partie.p.get("enregistree") or {}).get("total") == base.get("total"), (partie.p.get("mode"), partie.p.get("enregistree"), base.get("total"))
    assert _faits(o).get("version_d_avant_reste") is True, o.retour


async def test_cmd11_non_et_enlevez_la_seule_ligne_panier_base_et_version_accordee_egaux(faire_monde, monkeypatch):
    """Même décision (G7+G24) : Client « Non, enlevez-la. » (la seule ligne de la version accordée : c'est l'annuler, DC4) / avant : panier à deux margheritas, base à une / après :
    panier, base et version accordée égaux ; l'annulation se demande comme d'habitude."""
    partie, accordee, base_accordee = await _e18_avec_sa_version_accordee(faire_monde, monkeypatch)
    _, base = await _apres_le_non(partie, ("G7", "G24"))
    assert C.lignes_de(partie.p) == accordee, f"panier {dict(C.lignes_de(partie.p))} / version accordée {dict(accordee)}"
    assert _lignes_en_base(base) == _lignes_en_base(base_accordee), base
    assert (partie.p.get("enregistree") or {}).get("total") == base.get("total"), (partie.p.get("enregistree"), base.get("total"))
    assert C.question(partie.p).get("type") == "annulation_enregistree", C.question(partie.p)


async def test_cmd11_non_et_on_recommence_tout_le_non_est_recu_d_abord(faire_monde, monkeypatch):
    """Coordinateur 03/12 22 h 20 (G12+G24) : Client « Non, enlevez tout. » / avant : « vider » passait d'abord, la réponse était refusée (« la question en attente a disparu avec le
    panier ») et la version jamais acceptée (deux margheritas) restait en base sans « oui » (CMD-11) / après : le « non » est reçu d'abord (la base garde la margherita accordée), puis
    « vider » s'applique comme sur une commande accordée."""
    partie, accordee, base_accordee = await _e18_avec_sa_version_accordee(faire_monde, monkeypatch)
    o, base = await _apres_le_non(partie, ("G12", "G24"))
    assert _faits(o).get("version_d_avant_reste") is True, o.retour
    assert _lignes_en_base(base) == _lignes_en_base(base_accordee), f"une version jamais acceptée reste en base : {_lignes_en_base(base)}"
    assert not partie.p.get("enregistree") or C.lignes_de(partie.p) == accordee, dict(C.lignes_de(partie.p))

# --------------------------------------------------------------------------- juge E18, coordinateur 03/12 22 h 58 : l'ordre des consignes et la question unique

import pytest  # noqa: E402

RESTE_COMME_AVANT = "sa commande reste comme avant"  # le fait ``version_d_avant_reste`` (``porte.A_FAIRE_DES_FAITS``), écrit ici à la main
CHANGEES = ("sa commande est changée", "ce qui a changé et le nouveau total")  # le fait accompli « changée » (``porte.A_FAIRE_DU_CHANGEMENT`` et ses variantes), dit par le modèle ; écrit ici à la main


def _rang_du_changement(a_faire: str) -> int:
    return min((a_faire.index(c) for c in CHANGEES if c in a_faire), default=-1)
QUESTION_EN_PLUS = "demande-lui ce qu'elle veut"


@pytest.mark.parametrize("codes", [("G9", "G24"), ("G16", "G24"), ("G18", "G24"), ("G5", "G24")], ids=["mega", "adresse", "heure", "regina"])
async def test_cmd11_non_puis_un_changement_reste_comme_avant_d_abord_et_une_seule_question(faire_monde, monkeypatch, codes):
    """Coordinateur 03/12 22 h 58 : Client « Non, et ajoutez une regina. » / Agent « Je garde votre margherita… et j'ajoute une regina, 24,70 €, c'est bon ? » / avant : la consigne
    « changée » venait d'abord, puis « reste comme avant… puis demande-lui ce qu'elle veut » (deux questions en plus du « c'est bon ? ») / après : « reste comme avant » d'abord,
    sans question, puis « changée » ; la seule question du tour est « c'est bon ? »."""
    partie, _, _ = await _e18_avec_sa_version_accordee(faire_monde, monkeypatch)
    o, _ = await _apres_le_non(partie, codes)
    a_faire = str((o.retour or {}).get("a_faire") or "")
    assert RESTE_COMME_AVANT in a_faire and _rang_du_changement(a_faire) >= 0, a_faire
    assert a_faire.index(RESTE_COMME_AVANT) < _rang_du_changement(a_faire), f"ordre inversé : {a_faire}"
    assert QUESTION_EN_PLUS not in a_faire, f"une question en plus du « c'est bon ? » : {a_faire}"
    assert _question_du_changement(partie.p).get("id"), CONV.question_de(partie.p)


@pytest.mark.parametrize("codes", [("G2", "G24"), ("G7", "G24")], ids=["taille", "annulation"])
async def test_cmd11_non_et_une_question_nee_reste_comme_avant_sans_question(faire_monde, monkeypatch, codes):
    """Famille (coordinateur 03/12 22 h 58 : une seule question dans le tour) : « Non, et une regina. » (sa taille à demander) ou « Non, enlevez-la. » (l'annulation à confirmer) :
    la question née dans ce tour est la seule ; « reste comme avant » ne demande rien de plus."""
    partie, _, _ = await _e18_avec_sa_version_accordee(faire_monde, monkeypatch)
    o, _ = await _apres_le_non(partie, codes)
    a_faire = str((o.retour or {}).get("a_faire") or "")
    assert RESTE_COMME_AVANT in a_faire, a_faire
    assert QUESTION_EN_PLUS not in a_faire, f"une question en plus de celle née dans le tour : {a_faire}"
    assert C.question(partie.p).get("id"), CONV.question_de(partie.p)


async def test_cmd11_temoin_le_non_seul_dit_seulement_le_fait(faire_monde, monkeypatch):
    """Témoin. Attendu changé par décision (coordinateur 03/12 23 h 05 bis, 4e refus du juge E18 : on simplifie) : le « non » seul ne garde plus sa question (« puis demande-lui
    ce qu'elle veut ») ; il dit « reste comme avant », jamais « changée ». Vérification de remplacement : ``test_cmd11_le_non_seul_dit_le_fait_sans_question`` (ci-dessous) et
    ``test_cmd11_le_fait_de_la_version_d_avant_ne_porte_aucune_question_vu_rouge`` (``test_combinaisons_regles.py``)."""
    partie, _, _ = await _e18_avec_sa_version_accordee(faire_monde, monkeypatch)
    o = await partie.geste("G24")
    a_faire = str((o.retour or {}).get("a_faire") or "")
    assert RESTE_COMME_AVANT in a_faire and QUESTION_EN_PLUS not in a_faire and _rang_du_changement(a_faire) < 0, a_faire

# --------------------------------------------------------------------------- juge E18, coordinateur 03/12 23 h 05 bis : on simplifie, ces faits ne portent plus de question

FAITS_SANS_QUESTION = ("version_d_avant_reste", "version_d_avant_non_remise", "heure_annoncee_passee")


@pytest.mark.parametrize("fait", FAITS_SANS_QUESTION)
def test_ces_faits_disent_seulement_le_fait_sans_question(fait):
    """Coordinateur 03/12 23 h 05 bis (4e refus du juge E18 : on simplifie) : ces faits ne portent plus de question (« puis demande-lui ce qu'elle veut ») : ils disent le fait ;
    la seule question du tour est celle de l'outil, sinon le modèle enchaîne avec ses mots (Q-N4)."""
    from api.services.commande.porte import consignes_des_faits
    from api.services.commande.resultat import Resultat

    consignes = consignes_des_faits([Resultat("OK", {fait: True}, "")])
    assert len(consignes) == 1 and "demande-lui" not in consignes[0][1], consignes


async def test_cmd11_non_et_on_recommence_tout_une_seule_question_au_premier_retour(faire_monde, monkeypatch):
    """Même décision : Client « Non, enlevez tout. » / Agent « Je garde votre margherita. Vous voulez l'annuler ou vider le panier ? » / avant : au premier retour, la question de
    la confirmation ET « reste comme avant… puis demande-lui ce qu'elle veut » / après : une seule question, celle de la confirmation."""
    partie, _, _ = await _e18_avec_sa_version_accordee(faire_monde, monkeypatch)
    q = _question_du_changement(partie.p)
    partie.e.dit("Non, enlevez tout.")
    r = await partie.e.fiche(reponse={"question_id": q["id"], "sens": "refuse"}, vider_le_panier=True)
    a_faire = str((r or {}).get("a_faire") or "")
    assert _faits_du_retour(r).get("version_d_avant_reste") is True and RESTE_COMME_AVANT in a_faire, r
    assert a_faire.count("demande-lui") == 1, f"plus d'une question au premier retour : {a_faire}"


async def test_cmd11_le_non_seul_dit_le_fait_sans_question(faire_monde, monkeypatch):
    """Même décision : Client « Non. » / Agent « Très bien, je garde votre margherita. » : le fait, sans question imposée (le modèle enchaîne avec ses mots)."""
    partie, _, _ = await _e18_avec_sa_version_accordee(faire_monde, monkeypatch)
    o = await partie.geste("G24")
    a_faire = str((o.retour or {}).get("a_faire") or "")
    assert RESTE_COMME_AVANT in a_faire and "demande-lui" not in a_faire, a_faire