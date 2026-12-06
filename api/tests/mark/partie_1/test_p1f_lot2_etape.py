"""[.mark] Plan final Partie 1, lot 2 : l'étape de la commande (mécanisme É). Un seul module l'écrit, par transitions, d'une table fermée.

Preuves : la table est fermée ; chaque transition fait ce que l'ancienne déduction faisait ; plus aucun autre module n'écrit l'étape ni les faits qu'elle
résume ; la règle RC16 du test des combinaisons (étape stockée = ce que disent les faits, après chaque geste) voit un écart.
"""

from __future__ import annotations

import ast
from types import SimpleNamespace

import copy

import pytest

from api.outils import inventaire_rustines as I
from api.services.commande import etape as E
from api.services.commande import panier as P
from api.tests.mark.partie_1 import combinaisons as C

API = I.RACINE_API
CLES_ECRITES_PAR_L_ETAPE = {"etape", "enregistree", "annulee", "numero_de_la_commande_annulee", "numero_de_la_ligne_annulee", "empreinte_enregistree", "commande_enregistree"}


def test_la_table_est_fermee_chaque_etape_connait_chaque_evenement():
    # CMD-8 (décision, 99-a-valider) : « l'enregistrement défait » est retiré, il n'est plus un évènement. CMD-7 (décision) : un « oui » est impossible en cours et à clore (pas de relecture posée) ;
    # CMD-7 (03/12 11 h 06) : « enregistrée en base » est impossible depuis à clore, permis depuis en cours (reprise d'une commande d'un autre appel)
    # « c'est tout dit » (n° 45) ne se dit que pendant la prise : une commande déjà relue, enregistrée ou annulée n'a plus à clore
    permis = {(e, ev) for e in E.ETAPES for ev in E.EVENEMENTS if not (ev == E.ACCORD_DONNE and e in (E.EN_COURS, E.A_CLORE)) and not (ev == E.ENREGISTREE_EN_BASE and e == E.A_CLORE)
              and not (ev == E.C_EST_TOUT_DIT and e in (E.A_RELIRE, E.ACCORDEE, E.ENREGISTREE, E.ANNULEE))}
    permis |= {(E.ANNULEE, E.C_EST_TOUT_DIT)}  # annulée : rien n'y revient, tout évènement y reste annulée
    assert permis == set(E._ARRIVEE)
    assert all(a is None or a in E.ETAPES for a in E._ARRIVEE.values())


def test_un_evenement_inconnu_ou_hors_de_son_etape_leve_au_lieu_de_deviner():
    with pytest.raises(ValueError):
        E.transition(P.nouveau(), "n'importe quoi")
    with pytest.raises(ValueError):
        E.transition(P.nouveau(), "enregistrement_defait")  # CMD-8 : l'évènement n'existe plus, il est inconnu


def test_un_panier_d_avant_le_lot_2_monte_une_fois_a_la_lecture_du_dossier_puis_l_etape_est_stockee_seule():
    """La montée (``monter``, appelée par ``panier.du_dossier``) est la seule lecture des faits ; ``courante`` ne déduit plus rien."""
    for vieux, attendue in (
        ({"lignes": [], "mode": None, "enregistree": {"numero": "n"}}, E.ENREGISTREE),
        ({"lignes": [], "mode": None, "annulee": True, "enregistree": {"numero": "n"}}, E.ANNULEE),
        ({"lignes": [], "relecture": {"x": 1}, "relecture_acceptee": True}, E.A_RELIRE),  # l'accord d'un ancien panier n'est pas repris : la relecture se redit
        ({"lignes": [], "relecture": {"x": 1}, "etape": E.ACCORDEE}, E.ACCORDEE),
        ({"lignes": [], "relecture": {"x": 1}}, E.A_RELIRE),
        ({"lignes": []}, E.EN_COURS),
    ):
        fiche = {P.CLE: vieux}
        assert P.du_dossier(fiche)["etape"] == attendue == E.courante(fiche[P.CLE])
    deja = {"lignes": [], "mode": None, "etape": E.ANNULEE, "enregistree": {"numero": "n"}}
    assert E.monter(deja)["etape"] == E.ANNULEE  # une étape stockée n'est jamais relue des faits
    with pytest.raises(KeyError):
        E.courante({"lignes": []})
    E.transition(P.du_dossier({P.CLE: {"lignes": [], "mode": None, "enregistree": {"numero": "n"}}}), E.ANNULEE_APRES_ENREGISTREMENT, numero_court="1")


def test_un_panier_neuf_est_en_cours_et_phase_lit_l_etape_stockee():
    p = P.nouveau()
    assert p["etape"] == E.EN_COURS == E.courante(p)
    p["etape"] = E.ANNULEE
    assert E.courante(p) == E.ANNULEE


def test_le_parcours_d_une_commande_relecture_accord_enregistrement():
    p = P.nouveau()
    E.transition(p, E.RELECTURE_POSEE, relecture={"empreinte": "x"}, l_accord_vaut=False)
    assert p["etape"] == E.A_RELIRE and not E.accord(p)
    E.transition(p, E.ACCORD_DONNE)
    assert p["etape"] == E.ACCORDEE and E.accord(p)
    E.transition(p, E.RELECTURE_POSEE, relecture={"empreinte": "x"}, l_accord_vaut=True)
    assert p["etape"] == E.ACCORDEE, "la même relecture entendue garde l'accord"
    E.transition(p, E.RELECTURE_POSEE, relecture={"empreinte": "y"}, l_accord_vaut=False)
    assert p["etape"] == E.A_RELIRE and not E.accord(p), "une relecture qui repart ne vaut plus l'accord d'avant (RC10)"
    E.transition(p, E.ACCORD_DONNE)
    E.transition(p, E.ENREGISTREE_EN_BASE, faits={"numero": "1"}, empreinte="e")
    assert p["etape"] == E.ENREGISTREE and p["enregistree"] == {"numero": "1"}


def test_un_panier_change_efface_la_relecture_et_l_accord():
    p = P.nouveau()
    E.transition(p, E.RELECTURE_POSEE, relecture={"a": 1}, l_accord_vaut=False)
    E.transition(p, E.ACCORD_DONNE)
    P.toucher(p)
    assert p["etape"] == E.EN_COURS and p["relecture"] is None and not E.accord(p)


def test_une_commande_enregistree_touchee_reste_enregistree_puis_revient_a_ce_que_disent_les_faits():
    # CMD-7 (décision) : le « oui » vient après une relecture posée ; CMD-8 (décision) : l'enregistrement défait n'existe plus, un panier touché laisse la commande enregistrée (A.3 case 9)
    p = P.nouveau()
    E.transition(p, E.RELECTURE_POSEE, relecture={"empreinte": "x"}, l_accord_vaut=False)
    E.transition(p, E.ACCORD_DONNE)
    E.transition(p, E.ENREGISTREE_EN_BASE, faits={"numero": "1"}, empreinte="e")
    d_avant = copy.deepcopy(p)
    P.toucher(p)
    assert p["etape"] == E.ENREGISTREE and p["enregistree"] == {"numero": "1"}, "touchée, la commande reste enregistrée : sa ligne en base garde la version accordée"
    P.remplacer_par(p, d_avant)  # la nouvelle version refusée : la commande d'avant redevient telle quelle
    assert p["etape"] == E.ENREGISTREE and E.accord(p) and p["enregistree"] == {"numero": "1"} and p["empreinte_enregistree"] == "e"
    E.transition(p, E.ENREGISTREE_EN_BASE, faits={"numero": "2"}, empreinte="e")
    E.transition(p, E.ANNULEE_APRES_ENREGISTREMENT, numero_court="7")
    assert p["etape"] == E.ANNULEE and p["enregistree"] is None and p["annulee"] and p["numero_de_la_commande_annulee"] == "7"


def test_une_commande_annulee_reprend_un_article_et_l_allergie_fait_repartir_la_relecture():
    """Périmé (§ 17 l.407, décision d'Evan du 24/11 12 h 10 : « annuler = vider, on peut recommander ») : l'annulée n'était plus terminale pour un article, elle l'était pour tout.
    Maintenant seul un panier touché (un article dit) la rouvre : l'étape repart en cours et le drapeau d'annulation tombe ; les autres évènements la laissent annulée."""
    p = P.nouveau()
    E.transition(p, E.ANNULEE_EN_COURS)
    for ev in (E.ACCORD_DONNE, E.ENREGISTREE_EN_BASE):
        E.transition(p, ev, faits={}, empreinte="e")
        assert p["etape"] == E.ANNULEE and p["annulee"]
    E.transition(p, E.PANIER_TOUCHE)
    assert p["etape"] == E.EN_COURS and not p.get("annulee")
    q = P.nouveau()
    E.transition(q, E.RELECTURE_POSEE, relecture={"a": 1}, l_accord_vaut=False)
    E.transition(q, E.ACCORD_DONNE)
    E.transition(q, E.ALLERGIE_A_DONNER)
    assert q["etape"] == E.EN_COURS and q["relecture"] is None and not E.accord(q)


def test_la_regle_rc16_voit_une_etape_stockee_qui_ment():
    ok = {"etape": "a_relire", "relecture": {"x": 1}}
    assert C.rc16_etape(SimpleNamespace(observations=[]), SimpleNamespace(apres=ok)) == []
    assert C.rc16_etape(SimpleNamespace(observations=[]), SimpleNamespace(apres={**ok, "etape": "accordee"})) == [], "l'accord n'a plus de clé : « accordée » sur une relecture posée est vrai"
    assert C.rc16_etape(SimpleNamespace(observations=[]), SimpleNamespace(apres={"etape": "accordee", "relecture": None}))[0][0] == "RC16"
    assert C.rc16_etape(SimpleNamespace(observations=[]), SimpleNamespace(apres={"relecture": None}))[0][0] == "RC16"


def test_un_seul_module_ecrit_l_etape_et_les_faits_qu_elle_resume():
    """Inventaire : aucune écriture (``p["etape"] = …``, ``p["annulee"] = …``…) de ces clés hors de ``commande/etape.py``, ni ``setdefault``/``update`` qui les porte."""
    fautes = []
    for p in sorted((API / "services").rglob("*.py")):
        if p.name == "etape.py" or "__pycache__" in p.parts:
            continue
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            cibles = []
            if isinstance(n, ast.Assign):
                cibles = n.targets
            elif isinstance(n, (ast.AugAssign, ast.AnnAssign)):
                cibles = [n.target]
            for c in cibles:
                for t in (c.elts if isinstance(c, ast.Tuple) else [c]):
                    if isinstance(t, ast.Subscript) and isinstance(t.slice, ast.Constant) and t.slice.value in CLES_ECRITES_PAR_L_ETAPE:
                        # un autre dictionnaire que le panier (le retour, l'état d'une vue) peut porter ces mots : seul ``p[...]`` est le panier
                        if isinstance(t.value, ast.Name) and t.value.id in ("p", "panier", "neuf", "essai"):
                            fautes.append(f"{p.relative_to(API).as_posix()}:{n.lineno} {t.slice.value}")
    assert not fautes, fautes


# La restauration nommée : le panier entier (``panier.remplacer_par``). Les faits de l'allergie ne se rouvrent plus (lot 7a, ligne 64) : ils ne sont notés qu'une fois dits.
RESTAURATIONS_PERMISES = {"remplacer_par"}


def _remplacements_du_panier(source: str) -> list[int]:
    """Les lignes où un panier est vidé ou mis à jour d'un coup (``p.clear()``, ``p.update(...)``) hors des restaurations nommées."""
    arbre = ast.parse(source)
    autorisees = {n for f in ast.walk(arbre) if isinstance(f, ast.FunctionDef) and f.name in RESTAURATIONS_PERMISES for n in ast.walk(f)}
    return sorted(n.lineno for n in ast.walk(arbre) if n not in autorisees and isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                  and n.func.attr in ("clear", "update") and isinstance(n.func.value, ast.Name) and n.func.value.id in ("p", "panier", "neuf", "essai"))


def test_un_panier_ne_se_remplace_que_par_remplacer_par():
    """n° 72 : ni ``p.update(...)`` ni ``p.clear()`` hors de la restauration nommée (le test voit un ``update`` et un ``clear`` fabriqués)."""
    assert _remplacements_du_panier("def f(p):\n    p.update({'etape': 'annulee'})\n") == [2]
    assert _remplacements_du_panier("def f(panier):\n    panier.clear()\n") == [2]
    assert _remplacements_du_panier("def remplacer_par(p, a):\n    p.clear()\n    p.update(a)\n") == []
    fautes = [f"{f.relative_to(API).as_posix()}:{n}" for f in sorted((API / "services").rglob("*.py")) if "__pycache__" not in f.parts and "builder" not in f.parts
              for n in _remplacements_du_panier(f.read_text(encoding="utf-8"))]
    assert not fautes, fautes


def test_aucun_module_ne_lit_le_drapeau_de_l_accord_sous_son_nom():
    fautes = []
    for p in sorted((API / "services").rglob("*.py")):
        if p.name in ("etape.py", "contrat.py") or "__pycache__" in p.parts or "builder" in p.parts:
            continue
        if "relecture_acceptee" in p.read_text(encoding="utf-8").replace("gabarits", ""):
            fautes.append(p.relative_to(API).as_posix())
    assert not fautes, fautes


def test_les_connecteurs_lisent_l_etape_et_gardent_la_forme_de_leurs_retours():
    """n° 108 : ``_etat_final`` rend toujours ``{"enregistree": bool, "articles", "mode"}`` (les tests générés stockés chez les clients le comparent) et
    ``_action_ouverte`` (ouverte dès un mode ou une ligne, éteinte à la fin de la commande) sont lus de l'étape."""
    from api.services.integrations.connectors.actions import commande as A

    p = P.nouveau()
    p["lignes"] = [{"nom": "Regina", "quantite": 2}]
    p["mode"] = "emporter"
    fiche = {P.CLE: p}
    assert A._action_ouverte(fiche) == {"outil": "fiche", "attend_une_reponse": False, "a_finir": True}
    assert A._etat_final(fiche) == {"enregistree": False, "articles": {"Regina": 2}, "mode": "emporter"}
    E.transition(p, E.RELECTURE_POSEE, relecture={"x": 1}, l_accord_vaut=False)  # décor (CMD-7) : le « oui » vient après une relecture posée
    E.transition(p, E.ACCORD_DONNE)
    E.transition(p, E.ENREGISTREE_EN_BASE, faits={"numero": "1"}, empreinte="e")
    assert A._action_ouverte(fiche) is None and A._etat_final(fiche)["enregistree"] is True
    E.transition(p, E.ANNULEE_APRES_ENREGISTREMENT, numero_court="1")
    assert A._action_ouverte(fiche) is None and A._etat_final(fiche)["enregistree"] is False


def test_un_mode_choisi_sans_article_est_une_commande_ouverte_sans_rien_a_perdre():
    """G36 : « à emporter », puis un détour : l'appel doit revenir à la commande. Le connecteur la déclare ouverte dès le mode, et dit
    (``a_finir``, un fait brut) qu'elle n'a encore aucune ligne à perdre : la porte de fin et le refus de fin ne la retiennent pas."""
    from api.services.integrations.connectors.actions import commande as A

    p = P.nouveau()
    p["mode"] = "emporter"
    ouverte = A._action_ouverte({P.CLE: p})
    assert ouverte is not None and ouverte["outil"] == "fiche" and ouverte["a_finir"] is False, ouverte
    p["lignes"] = [{"nom": "Regina", "quantite": 1}]
    assert A._action_ouverte({P.CLE: p})["a_finir"] is True  # une ligne : il y a de quoi perdre


def test_une_commande_finie_garde_son_mode_sans_etre_ouverte():
    """Voisin : enregistrée ou annulée, la commande garde son mode et n'est plus une action ouverte."""
    from api.services.integrations.connectors.actions import commande as A

    for fin in (lambda p: E.transition(p, E.ENREGISTREE_EN_BASE, faits={"numero": "1"}, empreinte="e"),
                lambda p: E.transition(p, E.ANNULEE_EN_COURS)):
        p = P.nouveau()
        p["mode"] = "emporter"
        fin(p)
        assert p["mode"] == "emporter" and A._action_ouverte({P.CLE: p}) is None


def test_un_appelant_connu_n_ouvre_pas_la_commande_au_bonjour():
    """Piège G36 : ce que la source sait de l'appelant (``connu``, ``client``) est rangé à part : sans mode dit dans l'appel, rien d'ouvert."""
    from api.services.commande.etat_pour_le_modele import CLE_CONNU
    from api.services.integrations.connectors.actions import commande as A

    fiche: dict = {}
    p = P.du_dossier(fiche)
    p["client"] = {"nom": "Marie", "telephone": "0600000000"}
    p[CLE_CONNU] = {"modes": {"emporter": "à emporter"}, "modes_a_adresse": [], "ouverture": {}, "minimums": {}}
    assert A._action_ouverte(fiche) is None


def test_seuls_le_choix_du_mode_et_le_panier_neuf_ecrivent_le_mode():
    """Le mode n'est jamais écrit par le chargement de l'appelant connu : dans ``services/commande``, seul le choix du mode (``mode_et_adresse``) l'écrit
    DIRECTEMENT (``["mode"] =``). Un second écrivain direct ouvrirait la commande dès le bonjour d'un habitué. Règle 2, DC-6 (L4-6, P2 : une commande par appel) :
    ``repartir_de_zero`` (``panier``), code mort sans appelant, est retiré : ``panier.py`` n'écrit plus le mode.
    (§ 17 l.407 : ``registre.repartir`` n'existe plus, une commande annulée reprend dans le même panier.)"""
    import re

    ecrivains = sorted(
        p.relative_to(API / "services" / "commande").as_posix()
        for p in (API / "services" / "commande").rglob("*.py")
        if re.search(r"""\[['"]mode['"]\]\s*=(?!=)|setdefault\(['"]mode['"]|update\([^)]*mode\s*=""", p.read_text(encoding="utf-8"))
    )
    assert ecrivains == ["moteur/mode_et_adresse.py"], ecrivains



# --------------------------------------------------------------------------- la fin du lot 2 (reprise de l'audit) : une source par fait, plus de drapeau déduit

def _sources_de(dossier: str) -> dict[str, str]:
    return {str(f.relative_to(API)): f.read_text(encoding="utf-8") for f in (API / "services" / dossier).rglob("*.py")}


def test_plus_de_phase_deduite_ni_de_fin_dite_ni_de_drapeau_sur_la_question_ni_de_lecture_de_texte_dans_services():
    from api.services.commande import registre as RQ

    assert not hasattr(RQ, "phase"), "registre.phase est retiré : l'étape stockée est la seule lecture"
    sources = _sources_de("commande")
    for mot in ("fin_dite", "APRES_C_EST_TOUT", "empreinte_avant", "manque_du_moteur", "retire_tout_le_changement", "proposition_fermee_au_tour"):
        assert not [f for f, s in sources.items() if mot in s], mot
    assert any("numero_de_la_commande_annulee" in s for s in sources.values())  # M7 : un nom pour la clé interne, « commande_annulee » reste celui du fait public


def test_la_montee_est_la_seule_lecture_des_faits_et_courante_ne_devine_rien():
    with pytest.raises(KeyError):
        E.courante({"lignes": [], "enregistree": {"numero": "n"}})


def test_c_est_tout_dit_est_une_etape_que_l_heure_proposee_lit_sans_drapeau():
    p = P.nouveau()
    assert not E.c_est_tout_dit(p)
    E.transition(p, E.C_EST_TOUT_DIT)
    assert E.c_est_tout_dit(p) and p["etape"] == E.A_CLORE
    p["lignes"] = [{"n": 1}]  # décor (R-G F1 tranchée, coordinateur 04/12 02 h 00) : « un article de plus » ; un panier vidé en « à clore » repart « en cours » (test_cloture_l3_faibles_commande)
    E.transition(p, E.PANIER_TOUCHE)
    assert E.c_est_tout_dit(p), "un article de plus ne rouvre pas la prise : « c'est tout » reste dit"
    E.transition(p, E.RELECTURE_POSEE, relecture={"x": 1}, l_accord_vaut=False)
    assert p["etape"] == E.A_RELIRE and not E.c_est_tout_dit(p)


def test_l_heure_posee_ou_retiree_declare_le_changement_a_l_etape():
    from datetime import datetime, timedelta, timezone

    from api.services.commande.moteur import prealables as PRE
    from api.services.commande.moteur.prealables import poser_le_moment

    p = P.nouveau()
    E.transition(p, E.RELECTURE_POSEE, relecture={"x": 1}, l_accord_vaut=False)
    assert p["etape"] == E.A_RELIRE
    moment = SimpleNamespace(debut=(datetime(2026, 11, 24, 19, 0, tzinfo=timezone.utc) + timedelta(0)).isoformat(), vers_json=lambda: {"texte_dit": "dix-neuf heures"})
    poser_le_moment(p, moment)
    assert p["etape"] == E.EN_COURS and p["relecture"] is None, "l'heure change l'empreinte : la relecture entendue ne vaut plus"
    E.transition(p, E.RELECTURE_POSEE, relecture={"x": 1}, l_accord_vaut=False)
    poser_le_moment(p, moment)
    assert p["etape"] == E.A_RELIRE, "la même heure redite ne change rien"
    assert PRE.poser_le_moment is poser_le_moment


def test_la_fin_dite_s_ecrit_une_fois_dans_la_commande():
    from api.services.commande.moteur.enregistrement import noter_le_client

    p = P.nouveau()
    assert noter_le_client(p, telephone="06 12 34 56 78", prenom="  Alice  ") is None
    assert p["client"]["prenom"] == "Alice" and p["client"]["telephone"]
    avant = dict(p["client"])
    refus = noter_le_client(p, telephone="12 34", prenom=None)
    assert refus is not None and refus.statut == "ARGUMENT_INVALIDE" and p["client"] == avant, "un numéro illisible n'écrit rien"
    P.vouloir_le_reglement(p, {"moyen_de_paiement": "especes", "rendu_sur": 5000})
    P.vouloir_le_reglement(p, {"moyen_de_paiement": "carte"})
    assert p["reglement_voulu"] == {"moyen_de_paiement": "carte"}, "un moyen autre qu'espèces efface le billet (C3)"
    P.vouloir_le_reglement(p, {"moyen_de_paiement": "carte", "part": 1000, "moyen_reste": "especes"})
    P.vouloir_le_reglement(p, {"moyen_de_paiement": "especes"})
    assert "part" not in p["reglement_voulu"] and "moyen_reste" not in p["reglement_voulu"], "un autre moyen redit sans part remplace le règlement entier (Pierre 10)"



def test_l_empreinte_ne_compte_pas_les_lignes_qui_attendent_et_la_commande_enregistree_garde_la_sienne():
    """Second audit du lot 2 : une ligne en attente ne fait pas bouger l'empreinte ; la comparaison se fait à l'empreinte de la commande ENREGISTRÉE, écrite par l'étape."""
    p = {**P.nouveau(), "mode": "emporter", "lignes": []}
    base = P.empreinte(p)
    attend = {**p, "lignes": [{"n": 1, "ref": "r1", "quantite": 1, "attente": {"nom": "taille"}, "code": None, "choix": [], "retires": []}]}
    assert P.empreinte(attend) == base, "une ligne qui attend sa réponse n'est pas dans l'empreinte"
    E.transition(p, E.ENREGISTREE_EN_BASE, faits={"numero": "n"}, empreinte=base)
    assert p["empreinte_enregistree"] == base and p["enregistree"] == {"numero": "n"}
    ancien = {"lignes": [], "mode": "emporter", "enregistree": {"numero": "n"}}
    assert P.du_dossier({P.CLE: ancien})["empreinte_enregistree"] == P.empreinte(ancien), "un ancien panier enregistré monte avec l'empreinte de son panier"



def test_une_proposition_fermee_sans_reponse_se_lit_dans_le_registre_pas_dans_un_drapeau():
    """n° 56 : « non merci » au tour d'après répond à la proposition redite si la proposition s'est fermée sans réponse (« autre ») ; fermée par un « non », non."""
    from api.services.commande import registre as RQ

    p = {**P.nouveau(), "conversation": {"tour_de_l_appel": 4}}
    RQ.fermer(p, {"type": "proposition", "id": "Q-1"}, "autre")
    p["conversation"]["tour_de_l_appel"] = 5
    assert RQ.fermee_sans_reponse_au_tour_d_avant(p, "proposition")
    p["conversation"]["tour_de_l_appel"] = 6
    assert not RQ.fermee_sans_reponse_au_tour_d_avant(p, "proposition"), "seulement le tour d'après"
    p["conversation"]["tour_de_l_appel"] = 4
    RQ.fermer(p, {"type": "proposition", "id": "Q-1"}, "refuse")
    p["conversation"]["tour_de_l_appel"] = 5
    assert not RQ.fermee_sans_reponse_au_tour_d_avant(p, "proposition"), "un « non » a répondu : « non merci » ensuite est la fin de la prise"


def test_chaque_ligne_du_md_des_phrases_est_rendue_au_modele_ou_une_exception_nommee_du_plan():
    from api.services.phrases.catalogue import PHRASES_DU_CODE

    lignes = [l.split("|") for l in (I.RACINE_API / "outils" / "phrases-a-rendre-au-modele.md").read_text(encoding="utf-8").splitlines()
              if l.startswith("|") and not l.startswith(("| Où", "|---"))]
    assert lignes
    for cases in lignes:
        nature = cases[3].strip()
        assert nature.startswith("rendue au modèle (lot 7)") or nature.startswith("exception du § 2 : "), nature
        assert "à trancher" not in nature.casefold()
    assert any("NOUVELLE_COMMANDE_PROPOSEE" in c[1] and c[3].strip().startswith("rendue au modèle") for c in lignes), "DC5 : une ligne, rendue au modèle"
    assert not [k for k in PHRASES_DU_CODE if "panne" in k or "nouvelle" in k]  # C6 n° 12 (décision d'Evan 25/11 9 h 30) : la liste fermée des phrases du code


def test_la_montee_d_un_ancien_panier_n_est_appelee_que_par_du_dossier():
    appelants = []
    for f in (I.RACINE_API / "services").rglob("*.py"):
        if f.name != "etape.py" and ".monter(" in f.read_text(encoding="utf-8"):
            appelants.append(f.name)
    assert appelants == ["panier.py"], appelants


def test_a_clore_n_est_admis_que_si_c_est_tout_figure_dans_les_gestes_joues():
    p = {**P.nouveau(), "etape": "a_clore"}
    sans = SimpleNamespace(observations=[SimpleNamespace(fiche={"ajouter": []}), SimpleNamespace(fiche=None)])
    avec = SimpleNamespace(observations=[SimpleNamespace(fiche={"ajouter": []}), SimpleNamespace(fiche={"c_est_tout": True})])
    assert C.rc16_etape(sans, SimpleNamespace(apres=p))[0][0] == "RC16"
    assert C.rc16_etape(avec, SimpleNamespace(apres=p)) == []


# CMD-7 (99-a-valider, 01-commande A.3 cases 1 et 3, Pierre/Evan : « une règle à un seul endroit ») : un « oui » et un enregistrement sans relecture posée sont « impossible » dans la table,
# comme la porte ne les laisse déjà pas passer.
# Un « oui » sans relecture est impossible. (L'enregistrement depuis « en cours » est permis : reprise d'une commande d'un autre appel, ``changement.reprendre_la_commande_visee`` ; depuis « à clore » il est impossible, CMD-7 du 03/12 11 h 06.)
@pytest.mark.parametrize("avant", [E.EN_COURS, E.A_CLORE])
def test_cmd7_un_oui_sans_relecture_est_impossible_dans_la_table(avant):
    assert (avant, E.ACCORD_DONNE) not in E._ARRIVEE
    p = P.nouveau()
    p["etape"] = avant
    with pytest.raises(ValueError):
        E.transition(p, E.ACCORD_DONNE)
    assert p["etape"] == avant


# CMD-8 (99-a-valider, 01-commande A.3 case 4) : « l'enregistrement défait » n'est jamais émis : il n'existe plus.
def test_cmd8_l_enregistrement_defait_n_existe_plus():
    assert not hasattr(E, "ENREGISTREMENT_DEFAIT")
    assert "enregistrement_defait" not in E.EVENEMENTS
    assert all(ev != "enregistrement_defait" for (_, ev) in E._ARRIVEE)


# CMD-7 (décision du coordinateur, 03/12 11 h 06) : « enregistrée en base » est permis depuis en_cours (reprise d'une commande d'un autre appel) et impossible depuis a_clore.
def test_cmd7_enregistree_en_base_permis_depuis_en_cours_impossible_depuis_a_clore():
    assert (E.EN_COURS, E.ENREGISTREE_EN_BASE) in E._ARRIVEE
    assert (E.A_CLORE, E.ENREGISTREE_EN_BASE) not in E._ARRIVEE
    p = P.nouveau()
    p["etape"] = E.A_CLORE
    with pytest.raises(ValueError):
        E.transition(p, E.ENREGISTREE_EN_BASE, faits={"numero": "1"}, empreinte="e")
    assert p["etape"] == E.A_CLORE
