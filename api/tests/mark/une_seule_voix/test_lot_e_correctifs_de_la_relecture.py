"""[.mark] Une seule voix, correctifs de la relecture des lots C et D (G1, G2, M3, M5, P6).

Chaque test a été vu rouge sur la tête ``53d62ac93`` avant sa correction.
"""

from __future__ import annotations

import json
import logging
from types import SimpleNamespace

from api.services.actions_communes import parole as PAROLE
from api.services.mots_dits import montant_en_lettres, numero_en_lettres
from api.services.workflow import parole_de_la_fiche as PF
from api.tests.mark.une_seule_voix.test_lot_d_barriere import _partie


# --------------------------------------------------------------------------- G1 : la phrase de Gemma n'entre jamais dans la fiche de l'appel (invariant : donnée personnelle, règle 4)

async def test_g1_la_retenue_ne_garde_ni_le_numero_ni_le_montant_de_la_phrase(monkeypatch, faire_monde, caplog):
    partie = await _partie(monkeypatch, faire_monde, ["mode:emporter", "margherita", "G24", "fin"], ["relu_par_carte"])
    numero = (partie.e.ctx.appel or {}).get("caller_number")
    paires = numero_en_lettres(numero).split(", ")
    paires[-1] = "quatre-vingt-dix-neuf" if paires[-1] != "quatre-vingt-dix-neuf" else "onze"
    faux = ", ".join(paires)
    phrase = f"Je note le {faux}, ça fait cinquante-sept euros quarante, c'est bien ça ?"
    premier = PF.decider_apres_la_fiche(partie.e.fiche_de_l_appel, partie.e.retours[-1], {})
    assert premier.mode == PAROLE.SECOND_PASSAGE, premier
    moteur = SimpleNamespace(_gathered_context=partie.e.fiche_de_l_appel)
    with caplog.at_level(logging.DEBUG):
        retenue = PF.VerificateurDeLaFiche(moteur).controler(phrase)
    assert retenue is not None, "la phrase est passée sans retenue"
    tracees = json.dumps(partie.e.fiche_de_l_appel.get("retenues_verite") or [], ensure_ascii=False)
    assert retenue.raison in tracees, "la retenue n'est pas tracée"
    for morceau in (paires[0], paires[-1], "cinquante-sept", "quarante"):
        assert morceau not in tracees, f"« {morceau} » est stocké dans la fiche"
        assert morceau not in caplog.text, f"« {morceau} » est journalisé"
    assert retenue.detail in ("", None) or phrase[:20] not in retenue.detail


# --------------------------------------------------------------------------- G2 : frais inconnus (règle 4 : l'argent), ``LIGNE_DU_TOTAL_SANS_FRAIS`` lue par l'état donné au modèle (case C-A_RELIRE, C-ENREGISTREE × frais inconnus)

HORS_FRAIS = "hors frais de livraison"


def _etat(**p_en_plus) -> str:
    from api.services.commande import panier as P
    from api.services.commande.etat_pour_le_modele import texte

    fiche: dict = {}
    p = P.du_dossier(fiche)
    p.update({"mode": "livraison", **p_en_plus})
    return texte(fiche, {}) or ""


def _ligne_du_total(etat: str) -> str:
    ligne = next((l for l in etat.splitlines() if l.startswith("- Total de la commande")), None)
    assert ligne, etat
    return ligne


def test_g2_relecture_a_frais_inconnus_porte_hors_frais_et_le_total_en_lettres():
    ligne = _ligne_du_total(_etat(relecture={"total": 2380, "frais_inconnus": True}))
    assert HORS_FRAIS in ligne and montant_en_lettres(2380) in ligne and "{total}" not in ligne, ligne


def test_g2_temoin_relecture_a_frais_connus_ne_porte_pas_hors_frais():
    ligne = _ligne_du_total(_etat(relecture={"total": 2380}))
    assert HORS_FRAIS not in ligne and montant_en_lettres(2380) in ligne, ligne


def test_g2_le_total_apres_ajout_dit_le_nouveau_total_hors_frais():
    avant = _ligne_du_total(_etat(relecture={"total": 2380, "frais_inconnus": True}))
    apres = _ligne_du_total(_etat(relecture={"total": 2880, "frais_inconnus": True}))
    assert HORS_FRAIS in apres and montant_en_lettres(2880) in apres and montant_en_lettres(2380) not in apres, (avant, apres)
    assert HORS_FRAIS not in _ligne_du_total(_etat(relecture={"total": 2880}))


def test_g2_une_commande_enregistree_puis_changee_dit_hors_frais_au_nouveau_total():
    enregistree = {"numero": "L11", "numero_court": "L11", "par_cet_appel": True, "remplace": "L11", "total": 2380}
    ligne = _ligne_du_total(_etat(enregistree={**enregistree, "frais_inconnus": True}, version=3))
    assert HORS_FRAIS in ligne and montant_en_lettres(2380) in ligne, ligne
    assert HORS_FRAIS not in _ligne_du_total(_etat(enregistree=enregistree, version=3))


def test_g2_le_rendu_de_monnaie_et_les_frais_inconnus_sont_dits_ensemble():
    enregistree = {"numero": "A-123", "numero_court": "123", "par_cet_appel": True, "total": 2380, "frais_inconnus": True, "rendu": {"billet": 5000, "monnaie": 2620}}
    etat = _etat(enregistree=enregistree)
    assert HORS_FRAIS in _ligne_du_total(etat), etat
    assert f"Rendu de monnaie : {montant_en_lettres(2620)} (sur un billet de {montant_en_lettres(5000)})" in etat, etat
    sans = _etat(enregistree={**enregistree, "frais_inconnus": False})
    assert HORS_FRAIS not in sans and montant_en_lettres(2620) in sans, sans


# --------------------------------------------------------------------------- M3 : jamais une relance pour un chiffre, sauf le repli K11 (I-4 ; K11 : valeur exigée, sinon valeur du moteur du même genre, sinon seulement alors le repli)

def test_m3_un_montant_faux_sans_valeur_exigee_n_est_plus_remplace_la_phrase_est_retenue():
    """Lot R, point 4 (D-12, Evan : la vérité avant la latence) : le repli « la valeur du moteur la plus proche » est retiré ; la phrase reste telle quelle et la barrière la retient."""
    from api.services.actions_communes.barriere_des_chiffres import chiffre_dans_la_phrase, remplacer_les_chiffres

    faits = {"total": 2380}
    phrase = "Ça fait vingt euros, c'est bon ?"
    corrigee = remplacer_les_chiffres(phrase, (), (), faits, None)
    assert corrigee == phrase, corrigee
    assert chiffre_dans_la_phrase(corrigee, (), [], faits), "la phrase au chiffre inconnu doit être retenue"


def test_m3_un_montant_faux_avec_une_autre_valeur_exigee_n_est_plus_remplace():
    """Lot R, point 4 (D-12) : une valeur exigée d'un AUTRE genre (l'heure) ne couvre pas le montant faux ; rien n'est remplacé."""
    from api.services.actions_communes.barriere_des_chiffres import remplacer_les_chiffres

    phrase = "Ça fait vingt euros, pour vingt heures."
    assert remplacer_les_chiffres(phrase, (), (), {"total": 2380}, {"heure": "vingt heures"}) == phrase


def test_m3_aucune_valeur_du_meme_genre_dans_le_moteur_reste_le_repli_k11():
    from api.services.actions_communes.barriere_des_chiffres import chiffre_dans_la_phrase, remplacer_les_chiffres

    faits = {"numero": "A-123"}
    phrase = "Ça fait vingt euros, c'est bon ?"
    assert remplacer_les_chiffres(phrase, (), (), faits, None) == phrase, "rien n'est inventé quand le moteur n'a aucun montant"
    assert chiffre_dans_la_phrase(phrase, (), [], faits), "le repli K11 ne retient plus"


def test_m3_la_phrase_libre_au_chiffre_inconnu_est_retenue_quel_que_soit_le_moteur():
    """Lot R, point 4 (D-12) : plus de remplacement par le moteur, donc la retenue vaut aussi quand le moteur connaît un montant."""
    from api.services.actions_communes.barriere_des_chiffres import remplacer_les_chiffres

    for faits, retenue in (({"total": 2380}, PAROLE.CHIFFRE), ({"numero": "A-123"}, PAROLE.CHIFFRE)):
        etat = PAROLE.etat_du_tour({})
        etat.faits_du_refus = faits
        corrigee = remplacer_les_chiffres("Ça fait vingt euros, c'est bon ?", etat.executees, [], etat.faits_du_refus, PAROLE.exiges_du_moment(etat))
        raison = PAROLE.phrase_libre_retenue(corrigee, etat, objet_en_cours=False, question_en_attente=False, paroles=[])
        assert raison == retenue, (faits, raison)


# --------------------------------------------------------------------------- M5 : la consigne n'est « demandée » que si la phrase sort vraiment (U7, K3, K12)

async def test_m5_une_phrase_retenue_en_manque_ne_note_pas_la_consigne_demandee(monkeypatch, faire_monde):
    from api.services.actions_communes import journal_du_dit as J
    from api.services.commande.etat_pour_le_modele import Manque, manque_de_la_consigne  # noqa: F401
    from api.tests.mark.une_seule_voix.test_lot_c_accord_et_consigne import _livraison_reglee, _manque

    partie = await _livraison_reglee(monkeypatch, faire_monde)
    p = partie.e.p
    assert _manque(p) == Manque.CONSIGNE_LIVREUR, "précondition : la consigne est due"
    monkeypatch.setattr(PAROLE, "demande_ce_qui_est_du", lambda *a, **k: False)
    monkeypatch.setattr(PF, "consigne_de_relance", lambda *a, **k: "Dis-lui la consigne.")  # K12 : la question de la phrase ne nomme pas le choix dû
    moteur = SimpleNamespace(_gathered_context=partie.e.fiche_de_l_appel)
    retenue = PF.VerificateurDeLaFiche(moteur).controler("Vous voulez autre chose ?")
    assert retenue is not None and retenue.raison == PAROLE.MANQUE, retenue
    assert J.fois(p, "consigne_demandee") == 0, "la phrase est rendue au modèle : elle n'a pas été dite"
    assert _manque(p) == Manque.CONSIGNE_LIVREUR, "le tour suivant doit la demander encore"
