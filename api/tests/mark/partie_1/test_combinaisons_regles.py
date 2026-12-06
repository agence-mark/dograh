"""[.mark] Clôture de la Partie 1, lot A4 : le test des combinaisons (audit du code § 4), sans modèle, sur la vraie porte (``combinaisons.py``).

Niveaux (revue d'ingénierie, point 4) :
* ``-m "combinaisons and not combinaisons_longues"`` : la profondeur 1 (chaque geste depuis chaque état), les défauts connus (DF1 à DF15 et la file du 21/11) et le gabarit ;
* ``-m combinaisons_longues`` (le module entier porte aussi ``combinaisons``) : profondeur 2, gestes fusionnés par deux, 2 000 suites de 6 gestes tirées avec une graine (avant chaque déploiement).

Critère du lot A : rouge sur les défauts connus, AVANT tout correctif (une ligne par défaut dans le rapport ``banc-final/lot-a-combinaisons.json``,
écrit quand ``MARK_RAPPORT_COMBINAISONS`` donne le dossier). S5 (fin du lot B) : tout vert. Hors de la suite par défaut tant que le lot B n'a pas
posé ses mécanismes (``-m "not combinaisons and not combinaisons_longues"``), puis dans la suite.
Lot 0 des trois modules : la profondeur 1 vit dans ``test_combinaisons_profondeur_1.py``, les longues dans ``test_combinaisons_longues.py``.
"""

from __future__ import annotations

import contextlib
import copy
import dataclasses
import json
from types import SimpleNamespace

import pytest

from api.services.actions_communes import journal_du_dit as J
from api.tests.mark.partie_1 import combinaisons as C
from api.tests.mark.partie_1.combinaisons_rapport import ecrire, lignes
from api.tests.mark.partie_1.porte_essai_reservation import EssaiReservation
from api.tests.mark.test_restauration_reservation import SAMEDI_20H, salle  # noqa: F401

pytestmark = pytest.mark.combinaisons

# Les défauts connus (audit du code § 4, « ce que le test verrait rouge ») : DFn = Cn de l'audit des conversations.
DEFAUTS_CONNUS: dict[str, list[tuple[str, tuple[str, ...]]]] = {
    "DF1 changement perdu pendant une question": [("E7", ("G29",)), ("E5", ("G29",)), ("E14", ("G29",))],
    "DF2 proposition jamais fermée": [("E7", ("G25", "G20")), ("E7", ("G23+G6",))],
    "DF3 relecture fermée ou marquée sans être dite": [("E11", ("G25", "G23")), ("E7", ("G25+G20", "G21"))],
    "DF4 fiche vide dite comme faite": [("E4", ("G30",)), ("E16", ("G8",))],
    "DF5 « pardon » après une action faite": [("E16", ("G35",)), ("E17", ("G35",))],
    "DF7 fait redit sans sortie": [("E10", ("G30", "G30", "G30")), ("E3", ("G17", "G17", "G17"))],
    "DF8 deux cases en conflit exécutées": [("E4", ("G10",))],
    "DF9 article perdu par la garde de la réponse": [("E6", ("G26+G6",)), ("E6", ("G26+G4",))],
    "DF10 numéro de question qui change": [("E5", ("G26", "G26", "G26", "G27"))],
    "DF11 annulation sans phase": [("E17", ("G1",)), ("E16", ("G22",))],
    "DF14 relecture et prix": [("E4", ("G20",))],
    "DF15 deux questions dans le tour": [("E0", ("G17+G1",))],
    "file du 21/11": [("E7", ("G2+G15",)), ("E7", ("G25+G20",))],
}


@pytest.mark.parametrize("defaut", DEFAUTS_CONNUS)
async def test_defauts_connus(faire_monde, monkeypatch, defaut):
    """Les suites de l'audit, une par défaut connu : rouges avant le lot B (critère du lot A), vertes après (S5)."""
    monde = await faire_monde("casa-italia")
    resultats = [await C.jouer(monde, monkeypatch, etat, suite) for etat, suite in DEFAUTS_CONNUS[defaut]]
    ecrire("defaut-" + defaut.split()[0], {**C.rapport(resultats, defaut), "lignes": lignes(resultats)})
    non_atteints = [r.etat for r in resultats if not r.atteint]
    assert not lignes(resultats) and not non_atteints, "\n".join(lignes(resultats) + [f"non atteint : {e}" for e in non_atteints])


@pytest.mark.parametrize("modele", C.FICHES_EN_PANNE, ids=lambda m: m.nom)
async def test_rc13_tout_ou_rien_par_case_meme_en_panne(faire_monde, monkeypatch, modele):
    """RC13 : une panne simulée à CHAQUE case de la fiche ; le panier d'après est celui d'avant, ou celui que le retour dit fait (jamais un panier à moitié changé)."""
    monde = await faire_monde("casa-italia")
    cases = C.cases_de_la_fiche(modele.fiche({"lignes": [{"n": 1, "ref": C.MARGHERITA, "quantite": 1}]}))
    assert len(cases) >= 3, cases
    fautes = []
    for case in cases:
        fautes += [f"{modele.nom} [{case}] {regle} : {detail}" for regle, detail in await C.jouer_en_panne(monde, monkeypatch, modele, case)]
    ecrire("rc13-" + modele.nom.split(",")[0].replace(" ", "-"), {"cases": cases, "fautes": fautes})
    assert not fautes, "\n".join(fautes)


def test_rc13_vu_rouge_sur_une_panne_sans_cases_dites():
    """La règle est vue rouge : un panier à moitié changé sans que le retour dise quelles cases sont faites échoue ; le panier d'avant, ou les cases dites faites, passent."""
    modele = C.FICHES_EN_PANNE[0]
    cases = ["retirer_article", "ajouter", "informations", "c_est_tout"]
    margherita, vide = C.Counter({C.MARGHERITA: 1}), C.Counter()
    panne = {"statut": "REJETEE", "faits": {"indisponible": True}}
    assert C.rc13(modele, cases, "ajouter", margherita, vide, panne), "panier à moitié changé, rien dit : doit échouer"
    assert not C.rc13(modele, cases, "ajouter", margherita, margherita, panne), "panier d'avant : passe"
    assert not C.rc13(modele, cases, "ajouter", margherita, vide, {**panne, "cases_executees": ["retirer_article"]}), "cases faites dites : passe"
    assert C.rc13(modele, cases, "ajouter", margherita, vide, {**panne, "cases_executees": ["ajouter"]}), "cases dites qui ne sont pas celles d'avant la panne"
    assert C.rc13(modele, cases, "ajouter", margherita, margherita, {"statut": "FAIT", "faits": {}}), "une panne non dite au retour"


# RC15 : une même fiche mal formée, sur la commande et sur la réservation (M3, M9) : la même raison de refus.
FICHES_MAL_FORMEES = {
    "mauvais numéro": lambda q: {"reponse": {"question_id": "Q-99", "sens": "accepte"}},
    "sens mal formé": lambda q: {"reponse": {"question_id": q, "sens": "refuse}"}},
    "sans numéro": lambda q: {"reponse": {"sens": "accepte"}},
    "réponse vide": lambda q: {"reponse": {}},
    "sans sens": lambda q: {"reponse": {"question_id": q}},
    "autre sans valeur": lambda q: {"reponse": {"question_id": q, "sens": "autre"}},
    "case inconnue": lambda q: {"truc": 1},
}


@pytest.mark.parametrize("avec_question", [False, True], ids=["sans question posée", "question posée"])
async def test_rc15_meme_faute_meme_traitement(faire_monde, salle, monkeypatch, avec_question):  # noqa: F811
    from api.tests.mark.partie_1.porte_essai_reservation import EssaiReservation

    monde = await faire_monde("casa-italia")
    fautes = []
    for nom, fiche in FICHES_MAL_FORMEES.items():
        commande, reservation = C.Partie(monde, monkeypatch), EssaiReservation(salle, monkeypatch)
        qc = qr = None
        if avec_question:
            assert await commande.recette("E7")  # une proposition posée
            qc = C.question(commande.p)["id"]
            r = await reservation.tour("quatre personnes samedi à vingt heures au nom d'Alice", personnes=4, jour="samedi", heure="vingt heures", nom="Alice")
            assert (r.get("question") or {}).get("type") == "recapitulatif", r  # une relecture posée
            qr = r["question"]["id"]
        rc = await commande.e.tour("x", **fiche(qc))
        rr = await reservation.tour("x", **fiche(qr))
        fautes += [f"{avec_question and 'question posée' or 'sans question'} : {detail}" for _, detail in C.rc15_meme_traitement(nom, rc, rr)]
    ecrire(f"rc15-{'avec' if avec_question else 'sans'}-question", {"fautes": fautes})
    assert not fautes, "\n".join(fautes)


def test_rc15_vu_rouge_sur_deux_raisons_differentes():
    a = {"raison": "question_inconnue", "refus": [{"raison": "question_inconnue"}], "cases_refusees": ["reponse"]}
    assert not C.rc15_meme_traitement("x", a, dict(a, statut="REJETEE"))
    assert C.rc15_meme_traitement("x", a, {"raison": "case_sans_objet", "refus": [{"raison": "case_sans_objet"}], "cases_refusees": ["reponse"]})


# --------------------------------------------------------------------------- Pierre 15 : le test des combinaisons est vu rouge sur ce qu'il ne voyait pas


def _observation(**plus):
    base = dict(geste="G13", avant={}, apres={}, retour={}, textes={}, decision=None, attendu=C.Counter(), fiche={"annuler_la_commande": True})
    return C.Observation(**{**base, **plus})


@pytest.mark.parametrize("etat", ["E8", "E9"])
async def test_e8_e9_sont_atteints_jamais_sautes(faire_monde, monkeypatch, etat):
    """E8 (formule à étapes) et E9 (fermé, heure proposée) sont réellement atteints sur Casa Italia ; un état non atteint ÉCHOUE, il ne se saute jamais."""
    monde = await faire_monde("casa-italia")
    resultat = await C.jouer(monde, monkeypatch, etat, ())
    assert resultat.atteint, f"{etat} non atteint par sa recette"
    partie = C.Partie(monde, monkeypatch)
    with C.horloge.remplacer(monde.base, C.FERMETURE) if etat == "E9" else contextlib.nullcontext():
        assert await partie.recette(etat)
        assert C.question(partie.p)["type"] == ("etape" if etat == "E8" else "heure_proposee")


def test_un_effet_non_declare_echoue_vu_rouge():
    assert C.rc2(_observation(attendu=None)), "un geste sans effet déclaré doit faire échouer le cas"
    assert not C.rc2(_observation(attendu=C.Counter()))


async def test_une_fusion_sans_effet_connu_echoue(faire_monde, monkeypatch):
    """Une fusion dont l'effet d'un des gestes n'est pas connu échoue au lieu de passer verte (300 fusions sur 378 ne contrôlaient pas le panier)."""
    from dataclasses import replace

    monde = await faire_monde("casa-italia")
    monkeypatch.setitem(C.GESTES, "G6", replace(C.GESTES["G6"], effet=lambda avant, p: None))
    r = await C.jouer(monde, monkeypatch, "E4", ("G1+G6",))
    assert any(regle == "RC2" and "non déclaré" in detail for _, regle, detail in r.fautes), r.fautes
    r = await C.jouer(monde, monkeypatch, "E4", ("G6",))
    assert any(regle == "RC2" and "non déclaré" in detail for _, regle, detail in r.fautes), r.fautes


async def test_un_article_compte_en_trop_dans_une_fusion_est_vu(faire_monde, monkeypatch):
    """« oui » + « une regina » qui passerait de 0 à 5 reginas reste rouge : l'effet de chaque geste est tenu. T34 (Pierre, 27/11 10 h 49, ``decisions-du-coordinateur.md``) :
    depuis E7, la margherita est celle du tour d'avant ; « oui » + « encore une margherita » (G23+G6) est désormais « la même fiche » (rien ne change, le modèle demande) et
    l'effet faussé n'y était plus jamais lu. Le geste faussé est donc un article que le tour d'avant n'a pas (G1, la regina)."""
    from dataclasses import replace

    monde = await faire_monde("casa-italia")
    monkeypatch.setitem(C.GESTES, "G1", replace(C.GESTES["G1"], effet=C._plus(C.REGINA, 5)))  # l'attente se trompe : elle dit 5 en plus, le code en met 1
    r = await C.jouer(monde, monkeypatch, "E7", ("G23+G1",))
    assert any(regle == "RC2" for _, regle, _ in r.fautes), r.fautes


def _fait_dit(faits):
    p: dict = {}
    J.dire_le_fait(p, faits, 1)
    return p


def test_rc4_la_phrase_dite_doit_etre_celle_du_fait_accompli_vu_rouge():
    # B9 : le fait accompli est un fait (plus une phrase du code) ; le contrôle lit le fait donné et celui que le journal garde
    en_cours, enregistree_ = {"fait": "annulee_en_cours"}, {"fait": "enregistree", "livree": False, "quand_dit": "pour midi"}
    annulee = dict(avant={"annulee": False}, apres={"annulee": True, **_fait_dit(en_cours)})
    assert C.rc4(_observation(**annulee, textes={"fait_accompli": {"fait": "changee", "total": 1}})), "un autre fait ne dit pas l'annulation"
    assert C.rc4(_observation(**annulee, textes={})), "aucun fait : faute"
    assert C.rc4(_observation(**{**annulee, "apres": {"annulee": True, **_fait_dit({"fait": "autre"})}}, textes={"fait_accompli": en_cours})), "fait non gardé au journal"
    assert not C.rc4(_observation(**annulee, textes={"fait_accompli": en_cours}))
    enregistree = dict(avant={}, apres={"enregistree": {"numero": "n1", "total": 1200}, **_fait_dit(enregistree_)})
    assert C.rc4(_observation(**enregistree, textes={"fait_accompli": {"fait": "annulee"}})), "l'annulation n'est pas l'enregistrement"
    assert not C.rc4(_observation(**enregistree, textes={"fait_accompli": enregistree_}))


def _non_au_changement(faits: dict, a_faire: str | None, textes: dict | None = None, base_lignes: int = 1, base_total: int = 1090, sens: str = "refuse"):
    """« Mettez-en deux » (enregistrée, 21,80 €, « c'est bon ? » attend) puis « non » : la version accordée (une margherita, 10,90 €) revient."""
    q = {"id": "Q-4", "type": C.TYPE_CHANGEMENT_A_RELIRE, "objet": "changement_a_relire:j"}
    ligne = {"ref": C.MARGHERITA, "code": "PIZ-MARGHERITA-NORMALE", "quantite": 1, "pret": True}
    avant = {"enregistree": {"numero": "n1", "numero_court": "T1", "total": 2180}, "lignes": [{**ligne, "quantite": 2}], "mode": "emporter",
             "conversation": {"questions_ouvertes": {q["objet"]: q}, "question_posee": q["objet"]}}
    apres = {"enregistree": {"numero": "n1", "numero_court": "T1", "total": 1090}, "lignes": [ligne], "mode": "emporter"}
    base = {"numero": "n1", "statut": "retenue", "total": base_total, "mode": "emporter", "lignes": [{"code_caisse": "PIZ-MARGHERITA-NORMALE", "quantite": base_lignes}]}
    retour = {"resultats": [{"operation": "reponse", "faits": faits}], "a_faire": a_faire}
    # décor : la version accordée que le juge tenait (une margherita, à emporter, T1, 10,90 €), en articles et entière (juge E18, coordinateur 03/12 21 h 58), et telle que la base
    # la portait à l'accord (coordinateur 04/12 01 h 12 : la base se compare à elle, entière)
    accordee = {**base, "total": 1090, "lignes": [{"code_caisse": "PIZ-MARGHERITA-NORMALE", "quantite": 1}]}
    return _observation(geste="G24", avant=avant, apres=apres, retour=retour, textes=textes or {}, fiche={"reponse": {"question_id": "Q-4", "sens": sens}}, base=base,
                        version_accordee=C.Counter({C.MARGHERITA: 1}), version_accordee_entiere=C.version_de(apres), base_accordee=accordee)


def test_cmd11_le_non_au_changement_se_juge_par_son_fait_et_par_la_base_vu_rouge(monkeypatch):
    """Vérification qui remplace, par décision (CMD-11 ; coordinateur 03/12 12 h 18 et 13 h 12 ; Q-N4, Pierre 03/12 14 h 56), les attendus d'avant de la combinatoire sur la
    question « c'est bon ? » d'un changement (E18 : G23 sans effet connu, G24 et G34 attendus sans effet, RC4 « changée » attendu en fait accompli, RC8 par l'opération
    ``changer_la_commande_enregistree`` seule). Le « non » remet la version accordée : RC4 exige le fait ``version_d_avant_reste`` et sa consigne, un seul fait ; RC8 exige la base
    revenue ; RC2 attend la version accordée tenue par le juge ; le « oui » ne change rien."""
    monkeypatch.setattr(C, "question", lambda p: next(iter((C.CONV.de(p).get("questions_ouvertes") or {}).values()), {}))
    consigne = CONSIGNE_DU_NON_SEUL  # décor : la consigne du moteur (coordinateur 03/12 23 h 05 bis : le fait seul, sans question)
    juste = _non_au_changement({"version_d_avant_reste": True}, consigne)
    assert not C.rc4(juste) and not C.rc8(juste), (C.rc4(juste), C.rc8(juste))
    assert C.rc4(_non_au_changement({}, consigne)), "sans le fait, la commande changée n'est pas dite"
    assert C.rc8(_non_au_changement({}, consigne)), "sans le fait, rien ne dit que la base est revenue"
    assert C.rc4(_non_au_changement({"version_d_avant_reste": True}, None)), "le fait sans sa consigne n'est pas dit"
    assert C.rc4(_non_au_changement({"version_d_avant_reste": True}, consigne, textes={"fait_accompli": {"fait": "changee", "total": 1090}})), "deux faits : un seul est juste"
    assert C.rc8(_non_au_changement({"version_d_avant_reste": True}, consigne, base_lignes=2, base_total=2180)), "la base n'est pas revenue : le panier change sans elle"
    p = juste.avant
    assert C._non(C.Counter({C.MARGHERITA: 2}), {**p, C.CLE_VERSION_ACCORDEE_DU_JUGE: C.Counter({C.MARGHERITA: 1})}) == C.Counter({C.MARGHERITA: 1})
    assert C._non(C.Counter({C.MARGHERITA: 2}), {**p, C.CLE_VERSION_ACCORDEE_DU_JUGE: None}) is None, "version accordée inconnue : effet inconnu, le cas échoue"
    assert C._oui(C.Counter({C.MARGHERITA: 2}), p) == C.Counter({C.MARGHERITA: 2})
    assert C._non(C.Counter({C.MARGHERITA: 2}), {}) == C.Counter({C.MARGHERITA: 2}), "« non » sans question de changement : rien ne change"


# Décor (coordinateur 03/12 22 h 58 et 23 h 05 bis) : les consignes que le moteur donne au « non » : « reste comme avant », le fait seul, sans question ; suivi d'un changement,
# PUIS « changée » ; la seule question du tour est celle de l'outil (« c'est bon ? »)
CONSIGNE_DU_NON_SEUL = C.A_FAIRE_DE_LA_VERSION_D_AVANT + " (la version d'avant est gardée), en citant les plats gardés (faits.articles_gardes), sans prix"  # Q-N10 (a), Pierre 04/12 22 h 58
CONSIGNES_DU_NON_PUIS_CHANGEMENT = (CONSIGNE_DU_NON_SEUL + " ; dis-lui avec tes mots que "
                                    + C.A_FAIRE_DE_LA_CHANGEE + ", sans prix et sans question : le code dit le nouveau total et la question juste après ta phrase")


def _non_et_ajout(avec_changee: bool, avec_version: bool = True, ajout: bool = True):
    """E18 + « non, et une regina » (G24+G5) : la version accordée revient (une margherita), puis la regina entre (20,00 € ici) ; ``ajout=False`` : le « non » est seul."""
    consigne = CONSIGNES_DU_NON_PUIS_CHANGEMENT if ajout else CONSIGNE_DU_NON_SEUL
    o = _non_au_changement({"version_d_avant_reste": True} if avec_version else {}, consigne)
    margherita = o.apres["lignes"][0]
    lignes = [margherita, {**margherita, "ref": C.REGINA, "code": "PIZ-REGINA-NORMALE"}] if ajout else [margherita]
    changee = {"fait": "changee", "total": 2000}
    apres = {**o.apres, "lignes": lignes, "enregistree": {"numero": "n1", "numero_court": "T1", "total": 2000 if ajout else 1090}, **(_fait_dit(changee) if ajout else {})}
    return dataclasses.replace(o, apres=apres, textes={"fait_accompli": changee} if avec_changee else {})


def _non_et(changement: str, avec_changee: bool):
    """E18 + « Non, et en mega. » (G24+G9) ou « Non, et en livraison. » (G24+G15+G16) : la version accordée revient (une margherita normale, à emporter, T1, 10,90 €), puis le
    changement s'y applique : les ARTICLES restent une margherita, mais la taille, le total, le mode ou le numéro changent."""
    o = _non_au_changement({"version_d_avant_reste": True}, CONSIGNES_DU_NON_PUIS_CHANGEMENT)
    margherita = o.apres["lignes"][0]
    if changement == "mega":
        apres, changee = {**o.apres, "lignes": [{**margherita, "code": "PIZ-MARGHERITA-MEGA"}], "enregistree": {"numero": "n1", "numero_court": "T1", "total": 1690}}, {"fait": "changee", "total": 1690}
    else:
        apres = {**o.apres, "mode": "livraison", "adresse": {"voie": "12 rue de la République", "commune": "Senlis"}, "zone": {"id": 1},
                 "enregistree": {"numero": "n1", "numero_court": "LT1", "total": 2720}}
        changee = {"fait": "changee", "total": 2720, "adresse": "12 rue de la République"}
    apres = {**apres, **(_fait_dit(changee) if avec_changee else {})}
    return dataclasses.replace(o, apres=apres, textes={"fait_accompli": changee} if avec_changee else {})


def test_cmd11_le_non_seul_se_juge_sur_la_version_entiere_vu_rouge(monkeypatch):
    """Vérification qui remplace, par décision (juge E18, coordinateur 03/12 21 h 58), l'attendu « le « non » est seul quand les ARTICLES d'après sont ceux de la version accordée »
    (``_non_seul``, second audit, moyen) : « le panier d'après égale la version accordée » s'entend de TOUTE la version (articles et tailles, mode, heure, total, numéro).
    Client « Non, et en livraison. » → Agent « Je garde votre commande… en livraison, 27,20 €, c'est bon ? » : deux faits."""
    monkeypatch.setattr(C, "question", lambda p: next(iter((C.CONV.de(p).get("questions_ouvertes") or {}).values()), {}))
    assert C.rc4(_non_et("mega", avec_changee=False)), "« Non, et en mega. » sans « changée » : rouge (la taille et le total changent, le changement n'est pas dit)"
    assert C.rc4(_non_et("livraison", avec_changee=False)), "« Non, et en livraison. » sans « changée » : rouge (mode, numéro LT1 et total changent)"
    assert not C.rc4(_non_et("mega", avec_changee=True)), "« Non, et en mega. », les deux faits dits : juste (« changée » n'est pas un fait en trop)"
    assert not C.rc4(_non_et("livraison", avec_changee=True)), "« Non, et en livraison. », les deux faits dits : juste"
    seul = _non_et_ajout(avec_changee=False, ajout=False)
    assert not C.rc4(seul), "« non » seul, toute la version revenue, un seul fait : juste"
    assert C.rc4(dataclasses.replace(seul, textes={"fait_accompli": {"fait": "changee", "total": 1090}})), "« non » seul, « changée » en trop : rouge"
    assert C.rc4(dataclasses.replace(seul, version_accordee_entiere=None)), "P8 : version accordée inconnue, le « non » n'est jamais jugé seul"
    sans_numero = {**seul.apres, "enregistree": {"numero": "n1", "total": 1090}}
    assert C.rc4(dataclasses.replace(seul, apres=sans_numero)), "P8 : numéro court vide = inconnu, le « non » n'est jamais jugé seul"


def _vider_et_une_regina(base_apres_total: int = 2180):
    """Commande enregistrée (deux margheritas, 21,80 €) ; « Videz tout, et une regina. » (G12+G2) : le panier est vidé, la regina attend sa taille ; la base n'a pas bougé."""
    margherita = {"ref": C.MARGHERITA, "code": "PIZ-MARGHERITA-NORMALE", "quantite": 2, "pret": True}
    enregistree = {"numero": "n1", "numero_court": "T1", "total": 2180}
    avant = {"enregistree": enregistree, "lignes": [margherita], "mode": "emporter"}
    apres = {"enregistree": enregistree, "lignes": [{"ref": C.REGINA, "quantite": 1, "attente": {"manque": "taille"}}], "mode": "emporter"}
    base = {"numero": "n1", "statut": "retenue", "total": 2180, "mode": "emporter", "lignes": [{"code_caisse": "PIZ-MARGHERITA-NORMALE", "quantite": 2}]}
    return _observation(geste="G12+G2", avant=avant, apres=apres, fiche={"vider_le_panier": True, "ajouter": [{"article": "regina", "quantite": 1}]},
                        base_avant=base, base={**base, "total": base_apres_total})


def test_rc4_une_ligne_qui_attend_sa_taille_n_est_pas_un_changement_fait_vu_rouge(monkeypatch):
    """Vérification qui remplace (règle 2 ; T15 (b), RC8 « la ligne attend sa taille : la caisse après », RC4 « jamais annoncé sans être fait ») l'exigence « changée » que le juge E18
    (coordinateur 03/12 21 h 58, ``version_de``) posait aussi quand une ligne attend sa taille et que la base n'a pas bougé : rien n'est écrit, rien n'est « changé » à dire ; dire
    « changée » est alors une annonce sans fait. Si la base a bougé, « changée » reste exigé. Client « Videz tout, et une regina. » → Agent « Quelle taille, la normale ou la mega ? »."""
    monkeypatch.setattr(C, "question", lambda p: {})
    assert not C.rc4(_vider_et_une_regina()), C.rc4(_vider_et_une_regina())
    annonce = dataclasses.replace(_vider_et_une_regina(), textes={"fait_accompli": {"fait": "changee", "total": 2180}})
    assert C.rc4(annonce), "une ligne attend sa taille, la base n'a pas bougé : « changée » dit sans être fait"
    assert C.rc4(_vider_et_une_regina(base_apres_total=1000)), "la base a bougé : la version change, « changée » reste exigé"
    assert C.rc4(dataclasses.replace(_vider_et_une_regina(), base_avant=None)), "P8 : base d'avant inconnue, « changée » reste exigé"


def _non_vider_et_une_regina(base_lignes: int = 1, base_total: int = 1090):
    """E18 (deux margheritas, 21,80 €, « c'est bon ? » attend) + « Non, videz, et une regina. » (G24+G12+G2) : le « non » remet la version accordée (une margherita, 10,90 €) en
    base, puis le panier est vidé et la regina attend sa taille ; rien d'autre n'est écrit."""
    o = _non_au_changement({"version_d_avant_reste": True}, CONSIGNE_DU_NON_SEUL, base_lignes=base_lignes, base_total=base_total)
    apres = {**o.apres, "lignes": [{"ref": C.REGINA, "quantite": 1, "attente": {"manque": "taille"}}]}
    # décor (coordinateur 04/12 00 h 41) : la base de la version accordée (une margherita, 10,90 €), lue par le juge à l'accord
    accordee = _non_au_changement({"version_d_avant_reste": True}, CONSIGNE_DU_NON_SEUL).base
    return dataclasses.replace(o, geste="G24+G12+G2", apres=apres, fiche={"reponse": {"question_id": "Q-4", "sens": "refuse"}, "vider_le_panier": True,
                                                                          "ajouter": [{"article": "regina", "quantite": 1}]}, base_avant={**o.base, "total": 2180},
                               base_accordee=accordee)


def test_cmd11_non_vider_et_une_ligne_qui_attend_sa_taille_vu_rouge(monkeypatch):
    """Vérification qui remplace (règle 2 ; coordinateur 03/12 22 h 20 « Non, enlevez tout. » et T15 (b)) deux attendus du juge E18 (21 h 27 et 21 h 58) : « changée » exigé dès
    que le panier d'après n'est pas la version accordée, et la base égale aux lignes écrites du panier. « Non, videz, et une regina. » : la base est EXACTEMENT la version accordée,
    la regina attend sa taille, rien d'autre n'est écrit : le fait « reste comme avant » seul, aucun « changée » (il viendra à la réponse qui écrit). Client « Non, videz, et une
    regina. » → Agent « Je garde votre margherita. Quelle taille pour la regina, normale ou mega ? »."""
    monkeypatch.setattr(C, "question", lambda p: next(iter((C.CONV.de(p).get("questions_ouvertes") or {}).values()), {}))
    juste = _non_vider_et_une_regina()
    assert not C.rc4(juste) and not C._la_base_n_a_pas_bouge(juste), (C.rc4(juste), C._la_base_n_a_pas_bouge(juste))
    assert C.rc4(dataclasses.replace(juste, textes={"fait_accompli": {"fait": "changee", "total": 1090}})), "rien d'écrit après le « non » : « changée » en trop"
    assert C.rc4(dataclasses.replace(juste, retour={**juste.retour, "a_faire": None})), "le fait « reste comme avant » sans sa consigne n'est pas dit"
    pas_revenue = _non_vider_et_une_regina(base_lignes=2, base_total=2180)
    assert C._la_base_n_a_pas_bouge(pas_revenue), "la base n'est pas la version accordée : rouge"
    assert C.rc4(pas_revenue), "la base n'est pas la version accordée : le « non » n'est pas « sans rien après », « changée » reste exigé"
    # règle 2 (coordinateur 04/12 00 h 41 : la base se compare à la version accordée ENTIÈRE, ``base_accordee``) : l'inconnu P8 est celui de la base accordée
    assert C.rc4(dataclasses.replace(juste, base_accordee=None)), "P8 : base de la version accordée inconnue, « changée » reste exigé"
    # coordinateur 04/12 01 h 12 : l'attendu P8 retiré (e3856c27d) est remis
    assert C.rc4(dataclasses.replace(juste, version_accordee_entiere=None)), "P8 : version accordée inconnue, « changée » reste exigé"


@pytest.mark.parametrize("cle,valeur", [("heure_voulue", "20:00"), ("paiement", {"moyens": [{"moyen": "especes", "montant": 2180}]}), ("note", "sans oignons"),
                                        ("zone_id", 3), ("remises", [{"code": "R10"}]), ("client", {"telephone": "+33600000000", "prenom": "Léo"})])
def test_rc4_une_ligne_attend_mais_la_base_a_change_exige_changee_vu_rouge(monkeypatch, cle, valeur):
    """Coordinateur 04/12 00 h 41 (« rien n'est écrit » se juge sur la base ENTIÈRE) : une ligne attend sa taille, mais la base a changé ailleurs que dans les lignes, le total et
    le mode (heure, paiement, note, zone, remises, client) : le changement est écrit, « changée » est exigé. Client « Videz tout, une regina, et pour vingt heures. » → l'heure est
    écrite : Agent « C'est changé pour vingt heures… Quelle taille pour la regina ? »."""
    monkeypatch.setattr(C, "question", lambda p: {})
    o = _vider_et_une_regina()
    o = dataclasses.replace(o, base={**o.base, cle: valeur})
    assert C.rc4(o), f"{cle} écrit en base pendant que la regina attend : « changée » tu"


def _non_vider_et_une_regina_base_accordee(cle: str | None = None, valeur=None):
    """« Non, videz, et une regina. » ; la base telle qu'elle était à l'accord (une margherita, 10,90 €) est tenue par le juge (``base_accordee``, décor posé à la main) ;
    ``cle`` : une donnée de la base d'après qui diffère de la version accordée (écrite après le « non »)."""
    o = _non_vider_et_une_regina()
    accordee = {**o.base, "heure_voulue": None, "note": None, "adresse": None, "paiement": {"moyens": [{"moyen": "carte", "montant": 1090}]}}
    o = dataclasses.replace(o, base={**accordee, **({cle: valeur} if cle else {})})
    o.base_accordee = copy.deepcopy(accordee)  # décor : la base de la version accordée, lue par le juge au moment de l'accord
    return o


@pytest.mark.parametrize("cle,valeur", [("note", "sans oignons"), ("heure_voulue", "20:00"), ("adresse", {"voie": "12 rue de la République"})])
def test_cmd11_non_vider_puis_une_donnee_ecrite_exige_changee_vu_rouge(monkeypatch, cle, valeur):
    """Coordinateur 04/12 00 h 41 (après un « non », la base se compare à la version accordée ENTIÈRE) : « Non, videz, et une regina. », mais la note, l'heure ou l'adresse
    écrites en base après le « non » : ce n'est plus la version accordée, le changement est écrit, « changée » est exigé et la base est jugée fausse face à la version accordée."""
    monkeypatch.setattr(C, "question", lambda p: next(iter((C.CONV.de(p).get("questions_ouvertes") or {}).values()), {}))
    o = _non_vider_et_une_regina_base_accordee(cle, valeur)
    o = dataclasses.replace(o, apres={**o.apres, cle: valeur})  # le panier d'après porte la même donnée (aucune différence panier / base à voir)
    o.base_accordee = _non_vider_et_une_regina_base_accordee().base_accordee
    assert C.rc4(o), f"{cle} écrite après le « non » : « changée » tu"
    assert C._la_base_n_a_pas_bouge(o), f"{cle} écrite après le « non » : la base n'est pas la version accordée"


def _non_seul_base_accordee():
    """E18 + « Non. » seul : la version accordée (une margherita, 10,90 €) revient ; la base lue par le juge à l'accord est celle d'après (décor posé à la main)."""
    o = _non_au_changement({"version_d_avant_reste": True}, CONSIGNE_DU_NON_SEUL)
    return dataclasses.replace(o, base_accordee=copy.deepcopy(o.base), base_avant={**o.base, "total": 2180})


@pytest.mark.parametrize("cle,valeur", [("remises", [{"ref": "R10"}]), ("frais", 250), ("client", {"telephone": "+33600000000", "prenom": None, "second_numero": "+33611111111"}),
                                        ("paiement", {"moyens": [{"moyen": "carte"}, {"moyen": "especes"}]}), ("zone_id", 3), ("heure_annoncee", "2026-12-04 20:00:00+00:00"),
                                        ("consigne_livreur", "code 1234"), ("note", "sans oignons"), ("numero_court", "T9")])
def test_cmd11_non_seul_la_base_egale_la_version_accordee_entiere_vu_rouge(monkeypatch, cle, valeur):
    """Coordinateur 04/12 01 h 12 (une seule comparaison : la base égale la version accordée ENTIÈRE) : « Non. » seul, mais la base porte une remise, des frais, un client, un
    second règlement, une zone, une heure annoncée, une consigne, une note ou un numéro qui ne sont pas ceux de la version accordée : ce n'est pas la version accordée, la base
    est jugée fausse et « changée » est exigé."""
    monkeypatch.setattr(C, "question", lambda p: next(iter((C.CONV.de(p).get("questions_ouvertes") or {}).values()), {}))
    juste = _non_seul_base_accordee()
    assert not C.rc4(juste) and not C.rc8(juste) and not C.rc_base(juste), (C.rc4(juste), C.rc8(juste), C.rc_base(juste))
    o = dataclasses.replace(juste, base={**juste.base, cle: valeur})
    assert C.rc4(o), f"« non » seul, {cle} en base hors de la version accordée : « changée » tu"
    assert C.rc_base(o), f"« non » seul, {cle} en base hors de la version accordée : la base n'est pas jugée"


@pytest.mark.parametrize("inconnue", ["version_accordee_entiere", "version_accordee", "base_accordee", "base"])
def test_cmd11_non_vider_p8_version_ou_base_accordee_inconnue_exige_changee_vu_rouge(monkeypatch, inconnue):
    """Coordinateur 04/12 01 h 12 (P8) : « Non, videz, et une regina. » avec la version accordée ou la base (accordée ou d'après) inconnue : « changée » est exigé (l'attendu P8
    du 03/12, remis)."""
    monkeypatch.setattr(C, "question", lambda p: next(iter((C.CONV.de(p).get("questions_ouvertes") or {}).values()), {}))
    o = dataclasses.replace(_non_vider_et_une_regina(), **{inconnue: None})
    assert C.rc4(o), f"P8 : {inconnue} inconnue, « changée » n'est pas exigé"


def test_cmd11_non_puis_changement_l_ordre_et_la_question_unique_vu_rouge(monkeypatch):
    """Vérification qui remplace, par décision (coordinateur 03/12 22 h 58), l'attendu « après « non » + changement, la consigne « reste comme avant » est là » (RC4, présence
    seule) : l'ordre est fixe, « reste comme avant » PUIS « changée » ; « reste comme avant » ne pose aucune question, le « c'est bon ? » est la seule du tour.
    Client « Non, et ajoutez une regina. » → Agent « Je garde votre margherita… et j'ajoute une regina, 24,70 €, c'est bon ? »."""
    monkeypatch.setattr(C, "question", lambda p: next(iter((C.CONV.de(p).get("questions_ouvertes") or {}).values()), {}))
    juste = _non_et_ajout(avec_changee=True)
    assert not C.rc4(juste), C.rc4(juste)
    reste, changee = CONSIGNES_DU_NON_PUIS_CHANGEMENT.split(" ; ")
    inverse = dataclasses.replace(juste, retour={**juste.retour, "a_faire": f"{changee} ; {reste}"})
    assert C.rc4(inverse), "« changée » avant « reste comme avant » : rouge (ordre inversé)"
    question_en_plus = dataclasses.replace(juste, retour={**juste.retour, "a_faire": f"{reste}, puis demande-lui ce qu'elle veut ; {changee}"})
    assert C.rc4(question_en_plus), "« reste comme avant… puis demande-lui ce qu'elle veut » avec le « c'est bon ? » : rouge (une question en plus)"


def test_cmd11_le_fait_de_la_version_d_avant_ne_porte_aucune_question_vu_rouge(monkeypatch):
    """Vérification qui remplace, par décision (coordinateur 03/12 23 h 05 bis, 4e refus du juge E18 : on simplifie), l'attendu « au « non » seul, la consigne de
    ``version_d_avant_reste`` est là » (présence seule, avec sa question « puis demande-lui ce qu'elle veut ») : le fait est dit, il ne porte AUCUNE question, seul ou suivi d'un
    changement. Client « Non. » → Agent « Très bien, je garde votre margherita. »."""
    monkeypatch.setattr(C, "question", lambda p: next(iter((C.CONV.de(p).get("questions_ouvertes") or {}).values()), {}))
    seul = _non_et_ajout(avec_changee=False, ajout=False)
    assert not C.rc4(seul), C.rc4(seul)
    avec_question = dataclasses.replace(seul, retour={**seul.retour, "a_faire": CONSIGNE_DU_NON_SEUL + ", puis demande-lui ce qu'elle veut"})
    assert C.rc4(avec_question), "« non » seul : « reste comme avant… puis demande-lui ce qu'elle veut » : rouge (le fait porte une question)"
    sans_le_fait = dataclasses.replace(seul, retour={**seul.retour, "a_faire": "demande-lui ce qu'elle veut"})
    assert C.rc4(sans_le_fait), "« non » seul sans la consigne du fait : rouge (le fait n'est pas dit)"


def test_rc8_et_rc4_jugent_la_version_entiere_vu_rouge():
    """Famille du défaut (juge E18, coordinateur 03/12 21 h 58) : une commande enregistrée dont seule l'heure change (mêmes articles, même total, même numéro) a changé : RC8 exige le
    passage par la caisse, RC4 le fait « changée »."""
    ligne = {"ref": C.MARGHERITA, "code": "PIZ-MARGHERITA-NORMALE", "quantite": 1}
    avant = {"enregistree": {"numero": "n1", "numero_court": "T1", "total": 1090}, "lignes": [ligne], "mode": "emporter"}
    apres = {**avant, "heure_voulue": "2026-11-13T19:00:00+01:00"}
    o = _observation(geste="G18", avant=avant, apres=apres, fiche={"heure": "dix-neuf heures"}, attendu=C.Counter({C.MARGHERITA: 1}))
    assert C.rc8(o), "l'heure d'une commande enregistrée change sans passer par la caisse : rouge"
    assert not C.rc8(dataclasses.replace(o, retour={"resultats": [{"operation": "changer_la_commande_enregistree"}]}))
    assert C.rc4(o), "l'heure change : la commande est changée, le fait « changée » est exigé"


def test_cmd11_non_plus_ajout_donne_deux_faits_vu_rouge(monkeypatch):
    """Vérification qui remplace, par décision (R-G du juge E18, coordinateur 03/12 ; P8, CMD-11), l'attendu « le fait ``version_d_avant_reste`` lève l'exigence « changée » » de RC4 :
    un « non » suivi d'un ajout ou d'un autre changement dans la même fiche donne DEUX faits (``version_d_avant_reste``, puis « changée » avec son total et « c'est bon ? ») ;
    l'exigence « changée » ne tombe que si le panier d'après est la version accordée (le « non » est seul)."""
    monkeypatch.setattr(C, "question", lambda p: next(iter((C.CONV.de(p).get("questions_ouvertes") or {}).values()), {}))
    assert not C.rc4(_non_et_ajout(avec_changee=True)), "les deux faits dits : juste"
    assert C.rc4(_non_et_ajout(avec_changee=False)), "(a) « non » + ajout sans le fait « changée » : rouge (le changement n'est pas dit)"
    assert C.rc4(_non_et_ajout(avec_changee=True, avec_version=False)), "« non » + ajout sans ``version_d_avant_reste`` : la version revenue n'est pas dite"
    assert C.rc4(_non_et_ajout(avec_changee=True, ajout=False)), "(b) « non » seul avec un fait « changée » en trop : rouge"
    assert not C.rc4(_non_et_ajout(avec_changee=False, ajout=False)), "« non » seul, un seul fait : juste"
    inconnue = _non_et_ajout(avec_changee=False, ajout=False)
    assert C.rc4(dataclasses.replace(inconnue, version_accordee=None)), "version accordée inconnue : le « non » n'est pas dit seul, « changée » reste exigé"


def test_cmd11_la_version_d_avant_remise_est_un_non(monkeypatch):
    """Faible de l'audit : ``_version_d_avant_remise`` vérifie que la réponse de la fiche est un « non » (un « oui » qui porterait le fait n'est pas une version remise) ; « refuse} » (B5) est un « non »."""
    monkeypatch.setattr(C, "question", lambda p: next(iter((C.CONV.de(p).get("questions_ouvertes") or {}).values()), {}))
    consigne = C.A_FAIRE_DE_LA_VERSION_D_AVANT
    assert C._version_d_avant_remise(_non_au_changement({"version_d_avant_reste": True}, consigne))
    assert C._version_d_avant_remise(_non_au_changement({"version_d_avant_reste": True}, consigne, sens="refuse}"))
    assert not C._version_d_avant_remise(_non_au_changement({"version_d_avant_reste": True}, consigne, sens="accepte"))


def test_rc10_la_relecture_doit_etre_dite_dans_le_tour_ou_elle_est_marquee_vu_rouge():
    """C6 (décision d'Evan 25/11 9 h 30) : le modèle relit, le code dit la phrase réglée du total ; « dite » = notée partie à la voix au jeton de la relecture (journal du dit)."""
    from api.services.actions_communes import parole as PAROLE

    total = "Cela fait douze euros, c'est bon pour vous ?"
    pas_dite = {"relecture": {"jeton": "j1", "total": 1200}}
    dite = {"relecture": {"jeton": "j1", "total": 1200}}
    PAROLE.noter_le_total_dit(dite, PAROLE.EtatDuTour(tour=1, total_a_dire={"jeton": "j1", "texte": total}), f"Alors une margherita. {total}")
    assert C.rc10(None, _observation(avant={"relecture": None}, apres=pas_dite, textes={"suffixe": total})), "relecture marquée, sa phrase du total pas partie"
    assert not C.rc10(None, _observation(avant={"relecture": None}, apres=dite, textes={"suffixe": total}))


async def test_la_base_falsifiee_est_vue_rouge(faire_monde, monkeypatch):
    """Une commande fausse en caisse ne reste pas verte parce que le panier en mémoire est juste : une ligne changée à la main en base est vue (resto_commande_ligne).
    § 17 (Evan, 24/11) : pendant l'appel, la commande est en base au statut « retenue » et la caisse n'a RIEN reçu (un envoi pendant l'appel est vu) ; la caisse est comparée
    à la base après la fin de l'appel (``Partie.finir_l_appel``)."""
    monde = await faire_monde("casa-italia")
    partie = C.Partie(monde, monkeypatch)
    assert await partie.recette("E16")
    o = await partie.geste("G30")  # une fiche vide : rien ne change
    assert o.base is not None and o.base["statut"] == "retenue" and o.prise is None, "la commande est lue en base ; rien en caisse pendant l'appel"
    assert not [x for x in C.juger(partie, o) if x[0] == "BASE"]
    await monde.c.execute("UPDATE mark.resto_commande_ligne SET quantite = quantite + 1 WHERE numero = $1::uuid", o.base["numero"])
    await monde.c.execute("UPDATE mark.resto_commande SET total = total + 100 WHERE numero = $1::uuid", o.base["numero"])
    o = await partie.geste("G30")
    fautes = [x for x in C.juger(partie, o) if x[0] == "BASE"]
    assert len(fautes) >= 2, fautes
    partie.e.source.prise.recues.append({"numero": o.base["numero"], "lignes": [], "total": 0, "mode": "emporter"})
    o = await partie.geste("G30")
    assert any("pendant l'appel" in d for r, d in C.juger(partie, o) if r == "BASE")


async def test_apres_la_fin_de_l_appel_la_caisse_est_comparee_a_la_base(faire_monde, monkeypatch):
    """§ 17 : après la fin de l'appel, la caisse a reçu UNE fois ce que porte la base ; une commande annulée ou jamais accordée n'y est pas."""
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await partie.recette("E16")
    assert await partie.finir_l_appel() == []
    recue = dict(partie.e.source.prise.recues[-1])
    partie.e.source.prise.recues[-1]["total"] += 1
    assert any("la prise a reçu" in d for r, d in await partie.juger_la_fin() if r == "BASE")
    partie.e.source.prise.recues[-1] = recue
    partie.e.source.prise.recues.append(dict(recue))
    assert any("deux" in d or "2" in d for r, d in await partie.juger_la_fin() if r == "BASE")

    annulee = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await annulee.recette("E17")  # « annulez », puis « oui »
    assert await annulee.finir_l_appel() == []
    annulee.e.source.prise.recues.append(dict(recue))
    assert any(r == "BASE" for r, _ in await annulee.juger_la_fin())


async def _une_version_d_avant_restee_retenue(partie: C.Partie) -> str:
    """Une seconde ligne « retenue » du même appel (la fenêtre du changement : nouvelle version écrite, l'ancienne pas encore annulée, E4)."""
    return await partie.e.monde.c.fetchval(
        "INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, appel_id, accord_donne_le) "  # décor (clôture lot 1) : l'horloge que le statut exige (063)
        "VALUES (gen_random_uuid(), 'X1', $1, 'emporter', 0, 'retenue', $2, now()) RETURNING numero::text", partie.e.monde.a, str(partie.e.ctx.run_id))


async def test_apres_la_fin_aucune_ligne_de_l_appel_ne_reste_retenue_et_l_ancienne_version_est_annulee(faire_monde, monkeypatch):
    """Audit 8b-1a, R3 : le juge de fin lit TOUTES les lignes de l'appel : aucune « retenue », toute autre que celle qui est partie « annulee »."""
    from api.services.restauration.caisse import envoi_a_la_fin

    juste = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await juste.recette("E16")
    await _une_version_d_avant_restee_retenue(juste)
    assert await juste.finir_l_appel() == []  # la vraie fin annule la version d'avant

    debranchee = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await debranchee.recette("E16")
    ancienne = await _une_version_d_avant_restee_retenue(debranchee)

    async def ne_pas_annuler(*a, **k):
        return None

    monkeypatch.setattr(envoi_a_la_fin, "_annuler", ne_pas_annuler)  # la fin n'annule plus la version d'avant
    assert any(r == "BASE" and "retenue" in d for r, d in await debranchee.finir_l_appel())
    await debranchee.e.monde.c.execute("UPDATE mark.resto_commande SET statut = 'envoyee', dernier_essai_le = now() WHERE numero = $1::uuid", ancienne)  # décor (clôture lot 1) : l'horloge que le statut exige (063)
    assert any(r == "BASE" and "envoyee" in d for r, d in await debranchee.juger_la_fin())  # une seconde version partie : faute aussi
    await debranchee.e.monde.c.execute("UPDATE mark.resto_commande SET statut = 'annulee' WHERE numero = $1::uuid", ancienne)
    assert await debranchee.juger_la_fin() == []


async def test_chaque_partie_jouee_finit_l_appel_et_le_juge(faire_monde, monkeypatch):
    monde = await faire_monde("casa-italia")
    fins: list = []
    vraie = C.Partie.finir_l_appel

    async def espionne(self):
        fins.append(self)
        return await vraie(self)

    monkeypatch.setattr(C.Partie, "finir_l_appel", espionne)
    res = await C.jouer(monde, monkeypatch, "E16", ("G30",))
    assert res.atteint and len(fins) == 1 and res.fautes == [], res.fautes


def test_le_rapport_compte_les_cas_joues_a_part_des_non_applicables():
    a = C.Resultat("E0", ("G7",), True, joues=1)
    b = C.Resultat("E0", ("G12",), True, non_applicables=1)
    r = C.rapport([a, b], "x")
    assert (r["cas_joues"], r["cas_non_applicables"], r["gestes_joues"], r["gestes_non_applicables"]) == (1, 1, 1, 1)


def test_rc14_action_ouverte_joignable():
    """RC14 (M8, DF6) : sur le gabarit, la sortie ``rendre_la_main`` de la commande et de la réservation se ferme quand l'action est ouverte."""
    fautes = C.rc14_gabarit()
    assert not fautes, fautes



def test_le_temps_du_code_par_fiche_est_releve():
    """S4a : le seuil (50 ms au 95e centile par fiche) est lu dans le rapport ; ici, seulement que la mesure existe (sans base)."""
    assert C.centile([10.0, 20.0, 30.0, 40.0, 100.0], 0.95) == 100.0


# --------------------------------------------------------------------------- DF12 : la réservation (même règles, autre module ; RC4, RC15, M9)

async def test_defauts_connus_df12_reservation(salle, monkeypatch):  # noqa: F811
    """DF12 (C12) : « oui c'est bon, à vingt heures » à la relecture ; un créneau complet propose des heures (jamais ``null``)."""
    from api.db.bases_clients.restauration_reservation import creer_reservation
    from api.services.actions_communes import parole as PAROLE

    fautes = []
    e = EssaiReservation(salle, monkeypatch)
    r = await e.tour("quatre personnes samedi à vingt heures au nom d'Alice", personnes=4, jour="samedi", heure="vingt heures", nom="Alice")
    q = r.get("question") or {}
    if q.get("type") != "recapitulatif":
        fautes.append(f"relecture non atteinte : {r}")
    else:
        r = await e.tour("oui c'est bon, à vingt heures", reponse={"question_id": q["id"], "sens": "accepte"}, heure="vingt heures")
        # C6 n° 9 (décision d'Evan 25/11 9 h 30) : la réservation faite est dite par le modèle (personnes et heure exigées) ; le code en garde le fait au journal, jamais redit (reprise R1)
        textes = e.fiche_de_l_appel.get(PAROLE.CLE_TEXTES_DU_CODE) or {}
        if r.get("statut") != "ENREGISTREE":
            fautes.append(f"RC4 : l'accord avec l'heure redite n'enregistre pas (statut {r.get('statut')}, {r.get('raison')})")
        elif not (textes.get("chiffres_exiges") and textes.get("a_faire")):  # C7 : la clé « fait_accompli » est retirée (aucun lecteur) ; la consigne du fait accompli fait foi
            fautes.append("RC4 : réservation enregistrée, ni le modèle ni le repli ne peuvent le dire")
    await creer_reservation(salle.c, salle.a, {"debut": SAMEDI_20H, "couverts": 6, "prenom": "Zoe", "telephone": "+33600000001", "appel_id": "z"})
    e2 = EssaiReservation(salle, monkeypatch, appelant="+33600000077")
    r2 = await e2.tour("six personnes samedi à vingt heures au nom de Bob", personnes=6, jour="samedi", heure="vingt heures", nom="Bob")
    heures = [x.get("heure_dite") for x in (r2.get("faits") or {}).get("propositions") or [] if isinstance(x, dict)]
    if any(h is None for h in heures) or '"quand_dit": null' in json.dumps(r2):
        fautes.append(f"M9 : créneau complet, des heures proposées à null : {json.dumps(r2.get('faits'), ensure_ascii=False)[:300]}")
    ecrire("defaut-DF12", {"lignes": fautes})
    assert not fautes, "\n".join(fautes)


def test_rc7_la_consigne_de_relance_doit_porter_la_question_en_attente_vu_rouge():
    """Lot 7b-C5 n° 11 : après « pardon ? », le code ne dit rien de sa voix ; la consigne qui relance le modèle doit porter la question en attente (son identifiant)."""
    question = {"id": "Q-2", "type": "variante", "texte": "Quelle taille ?", "article_en_question": "Regina"}
    apres = {"conversation": {"question": question}}
    avec = '- relance : {"puis": {"question": {"id": "Q-2", "type": "variante"}}}'
    sans = '- relance : {"puis": {"manque": "les articles"}}'
    assert not C.rc7(_observation(geste="G35", apres=apres, consigne=avec))
    assert C.rc7(_observation(geste="G35", apres=apres, consigne=sans)), "la consigne a perdu la question en attente"
    assert C.rc7(_observation(geste="G35", apres={"lignes": [{}]}, consigne=None)), "rien à relancer alors que la commande n'est pas finie"


def test_rc6_et_rc9_lisent_la_question_par_sa_structure_vu_rouge():
    """Lot 7b-C5 n° 11 : même texte et autre objet = deux questions ; le texte changé avec le même objet = la même question (avant : le texte tenait lieu d'identité)."""
    def etat(q):
        return {"lignes": [], "conversation": {"question": q}}

    meme_objet = {"type": "variante", "article_en_question": "Regina"}
    q1, q2 = {"id": "Q-1", "texte": "Quelle taille ?", **meme_objet}, {"id": "Q-2", "texte": "Une taille pour la Regina ?", **meme_objet}
    assert C.rc9(_observation(geste="G1", avant=etat(q1), apres=etat(q2))), "même type et même objet, un autre numéro : la même question change de numéro"
    autre = {"id": "Q-2", "texte": "Quelle taille ?", "type": "variante", "article_en_question": "Margherita"}
    assert not [f for f in C.rc9(_observation(geste="G1", avant=etat(q1), apres=etat(autre))) if "change de numéro" in f[1]], "même texte, autre objet : deux questions"

    def trois_fois(*qs):  # C7 B10 : RC6 (sortie de boucle) lit lui aussi la question par sa structure
        return SimpleNamespace(observations=[_observation(geste="G1", avant=etat(q), apres=etat(q)) for q in qs])

    q2_meme_numero = {**q2, "id": "Q-1"}
    assert C.rc6(trois_fois(q1, q2_meme_numero, q1)), "même question (même structure), texte changé : trois fois la même chose"
    assert not C.rc6(trois_fois(q1, {**autre, "id": "Q-1"}, q1)), "même texte, autre objet : pas trois fois la même chose"


# --------------------------------------------------------------------------- faibles du lot 3, lot 7 « Oracle » (cloture/faibles-lot-3-lots.md, F61, F62 et l'audit b8)


def _non_enlevez_tout_confirme(refus_de_la_reponse: bool = True):
    """F61 (coordinateur 03/12 22 h 58, faible) : E18 + « Non, enlevez tout. » (G12+G24) : la réponse est reçue au premier passage (``version_d_avant_reste``), « vider » attend sa
    confirmation (T80) ; la fiche repassée avec ``confirme`` vide, puis refuse la réponse déjà reçue (« aucune question n'attend, ne mets pas reponse ») : le retour que le juge lit
    (``_avec_la_reponse_recue_avant``) porte les deux consignes, contraires. Décor : le retour relevé sur le moteur (sonde du lot 7)."""
    recue = {"operation": "reponse", "statut_du_module": "OK", "faits": {"version_d_avant_reste": True, "numero_court": "T1"}}
    refus = [{"raison": "question_inconnue", "cases": ["reponse"], "a_faire": "rien n'est changé : aucune question n'attend, ne mets pas reponse, dis le changement dans sa case"}]
    confirme = {"statut": "PARTIEL", "resultats": [{"operation": "vider_le_panier", "statut_du_module": "OK", "faits": {"vide": True}}],
                "refus": refus if refus_de_la_reponse else [], "a_faire": "le reste de la fiche est déjà fait (vider_le_panier)", "cases_executees": ["vider_le_panier"]}
    retour = C._avec_la_reponse_recue_avant({"resultats": [recue], "a_faire": CONSIGNE_DU_NON_SEUL}, confirme)
    return _observation(geste="G12+G24", fiche={"vider_le_panier": True, "reponse": {"question_id": "Q-4", "sens": "refuse"}}, retour=retour)


def test_f61_la_reponse_recue_puis_refusee_au_second_passage_vu_rouge():
    """F61 : la réponse reçue au premier passage, puis refusée par la fiche repassée après la confirmation : deux consignes contraires au modèle (« sa commande reste comme avant »
    puis « aucune question n'attend, ne mets pas reponse… rien n'est changé »). L'aide de l'oracle qui réunit les deux retours ne doit pas cacher ce refus."""
    assert not C.rc5(_non_enlevez_tout_confirme(refus_de_la_reponse=False)), C.rc5(_non_enlevez_tout_confirme(refus_de_la_reponse=False))
    assert C.rc5(_non_enlevez_tout_confirme()), "la réponse reçue est refusée au second passage : deux consignes contraires, l'oracle ne le voit pas"
    # G27 (réponse au mauvais numéro, un seul passage) : le résultat « reponse » INCOMPLETE est le fait bloquant du refus, pas une réponse reçue
    mauvais_numero = {"resultats": [{"operation": "reponse", "statut_du_module": "INCOMPLETE", "manque": "articles", "faits": {}}],
                      "refus": [{"raison": "question_inconnue", "cases": ["reponse"], "a_faire": "rien n'est changé : la question en attente est Q-1 ; reponse.question_id recopie Q-1"}]}
    assert not C.rc5(_observation(geste="G27", fiche={"reponse": {"question_id": "Q-99", "sens": "accepte"}}, retour=mauvais_numero))


@pytest.mark.parametrize("codes", [("G12", "G24"), ("G23", "G12")], ids=["non-enlevez-tout", "oui-enlevez-tout"])
async def test_f61_le_moteur_ne_refuse_pas_la_reponse_deja_recue(faire_monde, monkeypatch, codes):
    """F61 sur la vraie porte : E18 (« c'est bon ? » attend) + « Non, enlevez tout. » ou « Oui, et enlevez tout. » : aucune faute du juge (dont la réponse reçue puis refusée)."""
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await partie.recette("E18")
    o = await partie.fusion(codes)
    assert o is not None, codes
    fautes = C.juger(partie, o)
    assert not fautes, fautes


@pytest.mark.parametrize("question", [", puis pose-lui la question de ce qu'elle veut", ", puis redemande-lui ce qu'elle veut", ", et propose-lui une autre pizza",
                                      " : vous voulez autre chose ?", ", puis demande à la cliente ce qu'elle veut", ", veut-elle autre chose"])
def test_f62_le_fait_de_la_version_d_avant_ne_porte_aucune_question_quels_que_soient_les_mots_vu_rouge(question):
    """F62 : l'oracle ne voyait une question dans le fait « reste comme avant » que par « demande-lui » ; une question posée avec d'autres mots (pose-lui, redemande, propose,
    un point d'interrogation, « demande à ») passait (coordinateur 03/12 23 h 05 bis : le fait se dit seul, la question est celle de l'outil)."""
    assert not C._consigne_de_la_version_d_avant(CONSIGNE_DU_NON_SEUL), C._consigne_de_la_version_d_avant(CONSIGNE_DU_NON_SEUL)
    assert not C._consigne_de_la_version_d_avant(CONSIGNES_DU_NON_PUIS_CHANGEMENT), C._consigne_de_la_version_d_avant(CONSIGNES_DU_NON_PUIS_CHANGEMENT)
    assert C._consigne_de_la_version_d_avant(CONSIGNE_DU_NON_SEUL + question), f"« reste comme avant{question} » : la question n'est pas vue"


@pytest.mark.parametrize("inconnue", ["version_accordee_entiere", "apres_sans_numero_court"])
def test_rc_base_non_seul_p8_version_accordee_inconnue_vu_rouge(monkeypatch, inconnue):
    """Audit b8 (faible, combinaisons.py:974) : « Non. » seul avec la version accordée entière (ou la version d'après) inconnue : rc_base ne disait rien (il ne comparait que le
    panier à la base). Coordinateur 04/12 01 h 12 (P8) : version accordée inconnue = rien ne dit que la base est revenue à la version accordée : faute."""
    monkeypatch.setattr(C, "question", lambda p: next(iter((C.CONV.de(p).get("questions_ouvertes") or {}).values()), {}))
    juste = _non_seul_base_accordee()
    assert not C.rc_base(juste), C.rc_base(juste)
    if inconnue == "version_accordee_entiere":
        o = dataclasses.replace(juste, version_accordee_entiere=None)
    else:
        o = dataclasses.replace(juste, apres={**juste.apres, "enregistree": {"numero": "n1", "total": 1090}})
    assert C.rc_base(o), f"P8 : {inconnue}, rc_base ne signale rien"


@pytest.mark.parametrize("cle,valeur", [("note", "sans oignons"), ("heure_annoncee", "2026-11-12 20:00:00+00:00"), ("client", {"telephone": "+33600000000", "prenom": "Léo", "second_numero": None}),
                                        ("paiement", {"moyens": [{"moyen": "especes", "montant": 1090}]}), ("consigne_livreur", "code 1234"), ("numero_court", "T9")])
async def test_a_la_fin_la_prise_a_recu_la_base_entiere_vu_rouge(faire_monde, monkeypatch, cle, valeur):
    """Audit b8 (faible, combinaisons.py:1337-1343) : à la fin de l'appel, ce que la prise a reçu n'était comparé à la base que par les lignes, le total et le mode ; une note, une
    heure, un client, un règlement, une consigne ou un numéro reçus autres que ceux de resto_commande passaient (coordinateur 04/12 00 h 41 : aucune comparaison partielle)."""
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await partie.recette("E16")
    assert await partie.finir_l_appel() == []
    partie.e.source.prise.recues[-1] = {**partie.e.source.prise.recues[-1], cle: valeur}
    assert any("la prise a reçu" in d for r, d in await partie.juger_la_fin() if r == "BASE"), f"la prise a reçu {cle} = {valeur!r}, la base porte autre chose : rien n'est vu"


async def test_a_la_fin_avec_une_ligne_en_attente_la_base_est_comparee_vu_rouge(faire_monde, monkeypatch):
    """Audit b8 (faible, combinaisons.py:1331) : une ligne attend sa taille à la fin de l'appel ; la base finale n'était comparée à rien (ni au panier, qui porte la ligne en
    attente, ni à la base d'avant). T15 (b) et RC8 : tant que la ligne attend, la base ne bouge pas ; c'est elle qui part : la base finale est celle de la dernière observation
    (hors ce que l'envoi écrit : statut, référence, essais, heures d'envoi)."""
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await partie.recette("E16")
    assert await partie.geste("G2") and C._une_ligne_attend(partie.p), "la regina attend sa taille"
    assert await partie.finir_l_appel() == [], "rien de faux : la base d'avant part"

    faussee = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await faussee.recette("E16")
    o = await faussee.geste("G2")
    await faussee.e.monde.c.execute("UPDATE mark.resto_commande SET note = 'sans oignons' WHERE numero = $1::uuid", o.base["numero"])
    assert any(r == "BASE" for r, _ in await faussee.finir_l_appel()), "une ligne attend, la base a bougé avant la fin (note écrite) : rien n'est vu"


# Audit du lot 7 NON PRÊT (coordinateur 04/12 03 h 26, F62) : une liste de mots laisse passer des questions et en invente ; le morceau de consigne d'un fait sans question
# est ÉGAL au texte du fait, écrit ici à la main (jamais recopié de porte.py) ; tout autre texte est une faute
TEXTES_DES_FAITS_SANS_QUESTION = {
    # Q-N10 (a), Pierre 04/12 22 h 58 : la consigne fait citer les plats gardés (vérification de remplacement : ``test_q_n10_a_le_juge_voit_la_consigne_d_avant_fautive``)
    "version_d_avant_reste": "dis-lui avec tes mots que sa commande reste comme avant (la version d'avant est gardée), en citant les plats gardés (faits.articles_gardes), sans prix",
    "version_d_avant_non_remise": "dis-lui avec tes mots que la commande d'avant n'a pas pu être remise : la version changée reste",
    "heure_annoncee_passee": "dis-lui avec tes mots que l'heure annoncée pour sa commande est déjà passée",
}
SONDES_DE_L_AUDIT = [", puis vois avec elle ce qu'elle veut", ", vérifie si elle veut autre chose", ", est-ce qu'elle veut autre chose", ", invite-la à choisir",
                     " et ce qu'elle désire", ", aucune question", ", ne pose pas de question", ", ne lui demande rien", " : la version proposée", " selon sa demande"]


@pytest.mark.parametrize("sonde", SONDES_DE_L_AUDIT)
def test_f62_le_fait_de_la_version_d_avant_est_son_texte_seul_vu_rouge(sonde):
    """Coordinateur 04/12 03 h 26 : le morceau « reste comme avant » est le texte du fait, et lui seul ; toute autre phrase (une question avec d'autres mots, ou même une négation)
    est une faute."""
    texte = TEXTES_DES_FAITS_SANS_QUESTION["version_d_avant_reste"]
    assert not C._consigne_de_la_version_d_avant(texte), C._consigne_de_la_version_d_avant(texte)
    assert C._consigne_de_la_version_d_avant(texte + sonde), f"« reste comme avant{sonde} » : un autre texte que le fait passe"


def _fait_sans_question(fait: str, a_faire: str | None):
    retour = {"resultats": [{"operation": "changer_la_commande_enregistree", "statut_du_module": "ENREGISTREE", "faits": {fait: True}}], "a_faire": a_faire}
    return _observation(geste="G18", avant={}, apres={}, fiche={"heure": "vingt heures"}, retour=retour)


@pytest.mark.parametrize("fait", ["version_d_avant_non_remise", "heure_annoncee_passee"])
@pytest.mark.parametrize("sonde", [*SONDES_DE_L_AUDIT, ", puis demande-lui ce qu'elle veut"])
def test_f62_les_autres_faits_sans_question_sont_leur_texte_seul_vu_rouge(fait, sonde):
    """Même décision pour ``version_d_avant_non_remise`` et ``heure_annoncee_passee`` (coordinateur 03/12 23 h 05 bis : le fait seul) : rendu, le fait a sa consigne, égale à son
    texte ; un autre texte, ou pas de consigne, est une faute (RC4 : jamais fait sans être dit)."""
    texte = TEXTES_DES_FAITS_SANS_QUESTION[fait]
    assert not C.rc4(_fait_sans_question(fait, texte)), C.rc4(_fait_sans_question(fait, texte))
    assert not C.rc4(_fait_sans_question(fait, f"le reste de la fiche est déjà fait (heure) ; {texte}"))
    assert C.rc4(_fait_sans_question(fait, texte + sonde)), f"« {fait}{sonde} » : un autre texte que le fait passe"
    assert C.rc4(_fait_sans_question(fait, None)), f"{fait} rendu sans sa consigne : le fait n'est pas dit"
