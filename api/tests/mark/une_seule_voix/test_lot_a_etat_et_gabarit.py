"""[.mark] Une seule voix, lot A : Gemma voit tout dans l'état, gabarit 10 (U2, U3, U9, T2, T5, T10, T12).

Rouges sur ``ac84bf7f5`` (lot 0) : le total n'est dans l'état qu'à la relecture et dit « le code le dit lui-même » ; l'état d'une commande
enregistrée ne porte ni heure, ni délai, ni rendu ; le gabarit est en version 9 et dit « le code dit » ; aucune règle d'impasse muette.
Chaque test cite la case de ``tables-d-etats.md`` qu'il prouve.
"""

from __future__ import annotations

import json
from pathlib import Path

from api.services.commande import panier as P
from api.services.commande.etat_pour_le_modele import texte
from api.services.mots_dits import montant_en_lettres, numero_en_lettres

GABARIT = Path(__file__).resolve().parents[3] / "services" / "gabarits" / "restauration"
TEXTES = ("accueil.txt", "accueil_repris.txt", "commande.txt", "reservation.txt", "service.txt")


def _etat(e, appel=None) -> str:
    return texte(e.fiche_de_l_appel, appel or {}) or ""


def _ligne_du_total(etat: str) -> str | None:
    return next((l for l in etat.splitlines() if l.startswith("- Total de la commande")), None)


async def _emporter_une_margherita(e):
    await e.tour("à emporter", mode_de_retrait="emporter")
    await e.tour("une margherita normale", ajouter=[{"article": "margherita", "quantite": 1, "variante": "Normale"}])


# --------------------------------------------------------------------------- U2 : le total courant dans l'état (case C-EN_COURS × fiche)

async def test_u2_le_total_suit_le_chiffrage_des_la_premiere_ligne(essai_de):
    e = await essai_de()
    await _emporter_une_margherita(e)
    assert not e.p.get("relecture"), "avant toute relecture"
    chiffrage = (e.p.get("connu") or {}).get("chiffrage") or {}
    assert isinstance(chiffrage.get("sous_total"), int), chiffrage
    ligne = _ligne_du_total(_etat(e))
    assert ligne is not None, _etat(e)
    assert montant_en_lettres(chiffrage["sous_total"]) in ligne, ligne
    assert "le code le dit" not in ligne and "Tu le dis à la relecture" in ligne, ligne

    await e.tour("et une regina normale", ajouter=[{"article": "regina", "quantite": 1, "variante": "Normale"}])
    chiffrage2 = (e.p.get("connu") or {}).get("chiffrage") or {}
    ligne2 = _ligne_du_total(_etat(e))
    assert chiffrage2["sous_total"] > chiffrage["sous_total"], (chiffrage, chiffrage2)
    assert ligne2 and montant_en_lettres(chiffrage2["sous_total"]) in ligne2, ligne2


def test_u2_panier_vide_sans_ligne_du_total():
    fiche: dict = {}
    P.du_dossier(fiche)
    assert _ligne_du_total(texte(fiche, {}) or "") is None


# --------------------------------------------------------------------------- U3 : la commande enregistrée, ses quatre valeurs (case C-ENREGISTREE × phrase sortie)

def _fiche_enregistree(**enregistree) -> dict:
    fiche: dict = {}
    p = P.du_dossier(fiche)
    p.update({"mode": "emporter", "lignes": [], "enregistree": {"numero": "A-123", "numero_court": "123", "par_cet_appel": True, **enregistree}})
    return fiche


def test_u3_l_etat_porte_numero_heure_delai_et_rendu():
    fiche = _fiche_enregistree(quand_dit="vingt heures trente", delai_minutes=25, rendu={"billet": 5000, "monnaie": 1250}, total=3750)
    etat = texte(fiche, {}) or ""
    assert "123" in etat, etat
    assert "vingt heures trente" in etat, etat
    assert "25 minutes" in etat or "vingt-cinq minutes" in etat, etat
    assert "Rendu de monnaie" in etat and montant_en_lettres(1250) in etat, etat
    assert "Ce qui manque ensuite : rien" in etat, etat


async def test_u3_parcours_jusqu_a_l_enregistrement(monkeypatch, faire_monde):
    from api.tests.mark.partie_1 import combinaisons as C

    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    await partie.recette("E16")
    enregistree = partie.e.p.get("enregistree") or {}
    assert enregistree, partie.e.p
    etat = _etat(partie.e)
    numero = enregistree.get("numero_court") or enregistree.get("numero")
    assert str(numero) in etat, etat
    assert any(l.startswith(("- Livraison annoncée", "- Retrait annoncé")) for l in etat.splitlines()), etat


# --------------------------------------------------------------------------- T5 : frais inconnus (case C-A_RELIRE × fiche, frais inconnus)

def test_t5_frais_inconnus_dits_par_la_ligne_du_total():
    fiche: dict = {}
    p = P.du_dossier(fiche)
    p.update({"mode": "livraison", "relecture": {"total": 2400, "frais_inconnus": True}})
    ligne = _ligne_du_total(texte(fiche, {}) or "")
    assert ligne and "hors frais de livraison" in ligne and "le code" not in ligne, ligne


def test_t5_la_consigne_des_frais_inconnus_ne_dit_plus_le_code_dit():
    from api.services.actions_communes import consignes_du_metier as C
    from api.services.restauration.consignes_des_appels import TEXTES

    consigne = TEXTES[C.A_FAIRE_FRAIS_INCONNUS]
    assert "le code dit" not in consigne, consigne
    assert "avant de lui demander si c'est bon" in consigne, consigne


# --------------------------------------------------------------------------- T10 : le numéro qui s'affiche, relu en paires (case C-identité × question numero_affiche)

async def test_t10_la_question_du_numero_affiche_donne_le_numero_en_paires(monkeypatch, faire_monde):
    from api.tests.mark.partie_1 import combinaisons as C

    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    await partie.recette("E14")
    appel = dict(partie.e.ctx.appel or {}) if getattr(partie.e.ctx, "appel", None) else {}
    numero = appel.get("caller_number") or "+33622334456"
    appel["caller_number"] = numero
    etat = texte(partie.e.fiche_de_l_appel, appel) or ""
    ligne = next((l for l in etat.splitlines() if "numéro qui s'affiche" in l), None)
    assert ligne and numero_en_lettres(numero) in ligne, etat


# --------------------------------------------------------------------------- U9, T12 : le gabarit 10

def test_u9_gabarit_10_seule_voix():
    assert (GABARIT / "version").read_text(encoding="utf-8").strip() == "12"  # gabarit 12 (09/12) : textes réécrits ; la 11 : lot E : la puce « D'après ce que le code a lu » (E.7)
    for nom in TEXTES:
        t = (GABARIT / "textes_a_trous" / nom).read_text(encoding="utf-8")
        assert "le code dit" not in t, nom
        assert "deja_dit_par_le_code" not in t, nom
        assert "jamais un prix" not in t, nom
    for nom in ("commande.txt", "reservation.txt"):  # gabarit 12 : la phrase « Tu es la seule voix » est retirée (refusée par Evan le 09/12) ; le prompt général dit la parole et les outils
        t = (GABARIT / "textes_a_trous" / nom).read_text(encoding="utf-8")
        assert "Tu es la seule voix" not in t, nom
        assert "L'outil a une place pour ta phrase : tu l'y écris." in t, nom


def test_t12_jamais_un_numero_qui_n_est_pas_dans_l_etat():
    for nom in TEXTES:
        t = (GABARIT / "textes_a_trous" / nom).read_text(encoding="utf-8")
        assert "Jamais un numéro de téléphone qui ne vient pas de l'état ou d'un outil" in t, nom  # gabarit 12 (Evan, 09/12) : le numéro du restaurant vient de l'outil des infos pratiques


# --------------------------------------------------------------------------- T2 : l'impasse muette sur le gabarit 10 (K6)

def test_t2_reglages_du_gabarit_impasse_muette_et_outils_dits():
    agent = json.loads((GABARIT / "reglages.json").read_text(encoding="utf-8"))["agent"]
    regles = {(r.get("motif"), r.get("portee")): r for r in agent.get("phrases_regles") or []}
    assert regles.get(("impasse", "groupe"), {}).get("active") is False, regles
    assert regles.get(("impasse_repetee", "groupe"), {}).get("active") is False, regles
    assert agent.get("outils_dits_par_le_modele") is True, agent


def test_t2_impasse_resolue_inactive():
    from api.services.phrases import regles as R

    agent = json.loads((GABARIT / "reglages.json").read_text(encoding="utf-8"))["agent"]
    for motif in ("impasse", "impasse_repetee"):
        resolue = R.resoudre(motif, reglages_agent=agent, reglages_principal=agent)
        assert resolue.active is False, (motif, resolue)
