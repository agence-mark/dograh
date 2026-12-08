"""[.mark] Une seule voix, lot C : le code se tait, l'accord (K1, K2), la consigne du livreur (K3) (U1, U5, U6, U7, U10).

Rouges sur ``ac84bf7f5`` (lot 0) : les 11 motifs du code sont au catalogue ; la relecture pose ``{"jeton", "texte": <phrase du code>}`` ;
la consigne n'est qu'un fait du récapitulatif qui ne bloque jamais (B12). U10 est vert et doit le rester.
Chaque test cite la case de ``tables-d-etats.md`` qu'il prouve.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from api.services.actions_communes import journal_du_dit as J
from api.services.actions_communes import parole as PAROLE
from api.services.commande.etat_pour_le_modele import CLE_CONNU, ce_qui_manque
from api.services.commande.phrases_du_manque import Manque
from api.tests.mark.partie_1 import combinaisons as C

SERVICES = Path(__file__).resolve().parents[3] / "services"
RETIRES = ("NUMERO_AFFICHE_GARDE", "APRES_ENREGISTREMENT", "TOTAL_RELECTURE", "TOTAL_APRES_CORRECTION", "TOTAL_APRES_CHANGEMENT",
           "NUMERO_DE_COMMANDE_CHANGE", "RENDU_DE_MONNAIE", "CONFIRMATION_REGLEE", "NUMERO_DICTE_RELU", "NUMERO_RETENU", "VARIANTES_FRAIS_INCONNUS")
IDS_RETIRES = ("numero_affiche_garde", "apres_enregistrement", "total_relecture", "total_apres_correction", "total_apres_changement",
               "numero_de_commande_change", "rendu_de_monnaie", "confirmation_reglee", "numero_dicte_relu", "numero_retenu", "variantes_frais_inconnus")


# --------------------------------------------------------------------------- U1 : aucune phrase du code dans la commande ni la réservation (invariant « jamais deux phrases »)

def test_u1_le_catalogue_n_a_plus_les_11_motifs():
    from api.services.phrases import catalogue as CAT

    restants = [m for m in IDS_RETIRES if m in CAT.MOTIFS]
    assert not restants, restants
    assert not [n for n in RETIRES if hasattr(CAT, n)], [n for n in RETIRES if hasattr(CAT, n)]


def test_u1_aucun_module_n_importe_un_motif_retire():
    motif = re.compile(r"\b(" + "|".join(RETIRES) + r")\b")
    fautes = []
    for dossier in ("commande", "reservation", "actions_communes", "service_client"):
        for f in (SERVICES / dossier).rglob("*.py"):
            for n, ligne in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if motif.search(ligne):
                    fautes.append(f"{f.relative_to(SERVICES)}:{n}")
    assert not fautes, fautes


# --------------------------------------------------------------------------- U5 : le « oui » vaut accord seulement si la phrase sortie portait les valeurs exigées (K1, K2)
# Cases : C-A_RELIRE × « oui » ; C-identité (numéro affiché, numéro dicté) × « oui » ; C-ENREGISTREE (changement, annulation) × « oui ».

async def _jusqu_a(monkeypatch, faire_monde, avant: list[str], dernier):
    """La recette ``avant`` avec la voix de l'essai, puis le dernier pas SANS voix : la phrase de Gemma est jouée par le test."""
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    monkeypatch.setitem(C.RECETTES, "U5-avant", avant)
    monkeypatch.setitem(C.ATTEINT, "U5-avant", lambda p: True)
    assert await partie.recette("U5-avant"), "recette U5 non atteinte"
    partie.e.voix = False
    await dernier(partie)
    return partie


def _attendu(partie) -> tuple[PAROLE.EtatDuTour, dict]:
    etat = PAROLE.etat_du_tour(partie.e.fiche_de_l_appel)
    attendu = etat.total_a_dire if isinstance(etat.total_a_dire, dict) else {}
    return etat, attendu


def _verifier_k1(partie, cle_exigee: str) -> None:
    etat, attendu = _attendu(partie)
    assert attendu, "aucune question à entendre posée"
    assert attendu.get("texte") == "" and attendu.get("question") is True, attendu  # K1 : une seule forme, aucun texte du code
    assert cle_exigee in (attendu.get("exiges") or {}), attendu  # K2
    p = partie.e.p
    PAROLE.noter_le_total_dit(p, etat, "C'est bon pour vous ?")  # la phrase sortie sans la valeur : rien n'est noté
    assert not PAROLE.a_ete_dit(p, attendu.get("jeton")), "accord sans la valeur exigée"
    valeurs = " ".join(str(v) for v in attendu["exiges"].values())
    PAROLE.noter_le_total_dit(p, etat, f"Alors {valeurs}. C'est bon pour vous ?")
    assert PAROLE.a_ete_dit(p, attendu.get("jeton")), "la valeur exigée dite avec la question ne vaut pas"


async def _pas(partie, nom):
    partie.e.voix = False
    C.RECETTES["U5-pas"] = [nom]
    C.ATTEINT["U5-pas"] = lambda p: True
    try:
        await partie.recette("U5-pas")
    finally:
        C.RECETTES.pop("U5-pas", None)
        C.ATTEINT.pop("U5-pas", None)


async def test_u5_relecture(monkeypatch, faire_monde):
    partie = await _jusqu_a(monkeypatch, faire_monde, ["mode:emporter", "margherita", "G24"], lambda pt: _pas(pt, "fin"))
    assert C.question(partie.e.p).get("type") == "relecture"
    _verifier_k1(partie, "total")


async def test_u5_numero_affiche(monkeypatch, faire_monde):
    partie = await _jusqu_a(monkeypatch, faire_monde, ["mode:emporter", "margherita", "G24", "fin"], lambda pt: _pas(pt, "relu_par_carte"))
    assert C.question(partie.e.p).get("type") == "numero_affiche"
    _verifier_k1(partie, "telephone_affiche")


async def test_u5_numero_dicte(monkeypatch, faire_monde):
    async def dicte(pt):
        q = C.question(pt.e.p)
        await pt.e.tour("non, le 06 12 34 56 78, c'est Léa", reponse={"question_id": q["id"], "sens": "autre"}, telephone="0612345678", prenom="Léa")

    partie = await _jusqu_a(monkeypatch, faire_monde, ["mode:emporter", "margherita", "G24", "fin", "relu_par_carte"], dicte)
    _verifier_k1(partie, "telephone")


async def test_u5_changement(monkeypatch, faire_monde):
    partie = await _jusqu_a(monkeypatch, faire_monde, ["mode:emporter", "margherita", "G24", "fin", "relu_par_carte", "G23", "prenom"],
                            lambda pt: pt.geste("G8"))
    etat, attendu = _attendu(partie)
    assert {"montant", "heure"} & set(attendu.get("exiges") or {}), attendu
    _verifier_k1(partie, next(iter({"montant", "heure"} & set(attendu["exiges"]))))


async def test_u5_annulation(monkeypatch, faire_monde):
    partie = await _jusqu_a(monkeypatch, faire_monde, ["mode:emporter", "margherita", "G24", "fin", "relu_par_carte", "G23", "prenom"],
                            lambda pt: pt.geste("G22"))
    _verifier_k1(partie, "montant")


# --------------------------------------------------------------------------- U6 : la consigne du livreur, entre le règlement et le numéro (K3, V6, R2, B3)
# Cases : C-règlement × fiche (livraison) → C-consigne ; C-consigne × reparle sans consigne → C-identité ; C-consigne × 2 demandes ratées → C-identité.

LIVRAISON_ACCORDEE = ["mode:livraison", "adresse:Chantilly", "margherita", "G24", "regina", "margherita", "fin", "relu_par_carte"]  # au-dessus du minimum de la zone (25 €)


async def _livraison_reglee(monkeypatch, faire_monde, consigne=None):
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    monkeypatch.setitem(C.RECETTES, "U6a", LIVRAISON_ACCORDEE[:2])
    monkeypatch.setitem(C.RECETTES, "U6b", LIVRAISON_ACCORDEE[2:])
    monkeypatch.setitem(C.ATTEINT, "U6a", lambda p: True)
    monkeypatch.setitem(C.ATTEINT, "U6b", lambda p: True)
    assert await partie.recette("U6a")
    if consigne is not None:  # Gemma l'a posée d'elle-même plus tôt dans l'appel
        await partie.e.tour(f"pour le livreur, {consigne}", consigne_livreur=consigne)
    assert await partie.recette("U6b"), "recette de livraison non atteinte"
    return partie


def _manque(p) -> Manque | None:
    return ce_qui_manque(p, p.get(CLE_CONNU) or {})[0]


async def test_u6_la_consigne_vient_apres_le_reglement_avant_le_numero(monkeypatch, faire_monde):
    partie = await _livraison_reglee(monkeypatch, faire_monde)
    p = partie.e.p
    assert p.get("etape") == "accordee" and not p.get("enregistree"), p.get("etape")
    assert _manque(p) == Manque.CONSIGNE_LIVREUR, _manque(p)
    assert C.question(p).get("type") != "numero_affiche", C.question(p)
    dernier = partie.e.retours[-1]
    assert "consigne_livreur" in str(dernier), dernier


async def test_u6_consigne_posee_par_gemma_jamais_demandee(monkeypatch, faire_monde):
    for consigne in ("deuxième étage, code 1234", "aucune"):
        partie = await _livraison_reglee(monkeypatch, faire_monde, consigne=consigne)
        assert _manque(partie.e.p) != Manque.CONSIGNE_LIVREUR, (consigne, _manque(partie.e.p))


async def test_u6_reparle_sans_consigne_reputee_repondue(monkeypatch, faire_monde):
    partie = await _livraison_reglee(monkeypatch, faire_monde)
    p = partie.e.p
    assert _manque(p) == Manque.CONSIGNE_LIVREUR, "précondition : la consigne est due (sinon ce test passe à vide)"
    J.noter(p, "consigne_demandee")  # la phrase de Gemma qui la demande est sortie du contrôle (U7)
    await partie.e.tour("c'est bon")
    assert _manque(partie.e.p) != Manque.CONSIGNE_LIVREUR, _manque(partie.e.p)
    assert not partie.e.p.get("consigne_livreur")


async def test_u6_deux_demandes_ratees_reputee_repondue(monkeypatch, faire_monde):
    partie = await _livraison_reglee(monkeypatch, faire_monde)
    p = partie.e.p
    assert _manque(p) == Manque.CONSIGNE_LIVREUR, "précondition : la consigne est due (sinon ce test passe à vide)"
    J.noter(p, "consigne_demandee")
    J.noter(p, "consigne_demandee")
    assert _manque(p) != Manque.CONSIGNE_LIVREUR, _manque(p)


async def test_u6_emporter_jamais_de_consigne(monkeypatch, faire_monde):
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    await partie.recette("E14")
    assert _manque(partie.e.p) != Manque.CONSIGNE_LIVREUR


# --------------------------------------------------------------------------- U7 : « demandée » seulement si la phrase est sortie du contrôle (case C-consigne × phrase retenue / sortie)

async def test_u7_phrase_retenue_non_notee_phrase_sortie_notee(monkeypatch, faire_monde):
    from api.services.workflow import parole_de_la_fiche as PF

    partie = await _livraison_reglee(monkeypatch, faire_monde)
    assert hasattr(PF, "noter_la_consigne_demandee"), "le geste 2.9 (dire_le_retour note la consigne demandée) n'existe pas encore"
    p = partie.e.p
    PF.noter_la_consigne_demandee(p, sortie=False)
    assert J.fois(p, "consigne_demandee") == 0
    PF.noter_la_consigne_demandee(p, sortie=True)
    assert J.fois(p, "consigne_demandee") == 1


# --------------------------------------------------------------------------- U10 : rien n'est enregistré sans accord (invariant argent ; déjà vert, gardé vert)

async def test_u10_sans_accord_rien_a_la_caisse(monkeypatch, faire_monde):
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    await partie.recette("E14")  # relue, mais le « oui » n'a jamais été dit
    monkeypatch.setitem(C.RECETTES, "U10", ["G24", "prenom"])
    monkeypatch.setitem(C.ATTEINT, "U10", lambda p: True)
    await partie.recette("U10")
    p = partie.e.p
    assert not p.get("enregistree"), p.get("enregistree")
    base, _ = await partie._lire_la_base()
    assert not base or not any(base.values()) if isinstance(base, dict) else not base, base
