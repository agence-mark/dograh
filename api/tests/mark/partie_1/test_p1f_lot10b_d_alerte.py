"""[.mark] Tranche 10B-d : les textes d'alerte au restaurant, par raison (X23, T68), et leurs portes.

Le code n'écrit que ce que le RESTAURANT lit (courriel, SMS, ticket) : jamais une phrase vers la voix, le modèle dit les mots d'après les faits. Chaque raison de secours du code a
son texte : « il faut la saisir à la main » et « NON transmise » ne restent que pour un envoi raté, la seule raison où la commande n'est pas en caisse. Aucun tiers : les SMS et les
courriels sont recueillis par des enregistreurs de ce fichier.

Ex. Client « Ajoutez un tiramisu à ma commande. » (commande prête) / Agent (modèle) « Elle est déjà prête, je préviens le restaurant. » / le restaurant : « Commande L12 prête : le
client demande en plus 1 tiramisu. »
"""

from __future__ import annotations

import ast
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import pytest

from api.db.bases_clients import restauration_liaison as liaison_db
from api.services.commande import contrat as K
from api.services.equipe.transferts_humains import CLE as CLE_TRANSFERTS
from api.services.restauration.caisse import envoi_caisse as EC
from api.services.restauration.envois_et_sms import sms_restauration as sms_resto
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import REGINA, retrouver
from api.tests.mark.partie_1.test_p1f_lot10b_d_prete import NUMERO_DU_RESTAURANT, _enregistreurs, _prete
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")

SERVICES = Path(__file__).resolve().parents[3] / "services"
COURT = "L12"
MODIFICATION = {"marque": "MODIF", "mot_du_remplacement": "remplace", "aucun_article_change": "aucun article ne change", "mot_du_retrait": "sans", "remplace": "L11",
                "lignes_avant": [{"code_caisse": "MAR", "nom": "Margherita", "quantite": 1}], "fuseau": "Europe/Paris", "avant": {}}
LES_RAISONS_NEUVES = {"prete_changement_demande", "prete_annulation_demandee", "introuvable", "panne_de_base", "prete_changee", "prete_annulee", "annulee_et_changee",
                      "changee_par_un_autre_appel", "retirer_l_ancien_ticket", "accord_retire", "allergie_non_transmise", "annulation_perdue"}


def commande_d_essai(**plus: Any) -> dict[str, Any]:
    return {"numero": "11111111-2222-3333-4444-555555555555", "numero_court": COURT, "mode": "emporter", "heure_annoncee": None, "total": 1250, "note": None,
            "client": {"telephone": "+33611111111"}, "lignes": [{"nom": "Margherita", "quantite": 1}, {"nom": "Tiramisu", "quantite": 2, "note": "sans cacao"}], **plus}


class _Connexion:
    @asynccontextmanager
    async def transaction(self):
        yield


def _echelle(monkeypatch, commande: dict[str, Any]) -> dict[str, list]:
    """L'échelle de secours sans tiers : ce que la commande jointe, l'imprimante liée, les SMS et le courriel reçoivent. Rien n'est écrit en base ni envoyé."""
    vu: dict[str, list] = {"courriels": [], "tickets": [], "sms": []}

    async def commande_complete(_c, _etablissement, _numero):
        return dict(commande)

    async def fuseau(_c, _etablissement):
        return "Europe/Paris"

    async def imprimante(_c, _etablissement):
        return object()

    async def creer_le_ticket(_c, _etablissement, numero, **_plus):
        vu["tickets"].append(str(numero))
        return True

    async def numeros(_c, _etablissement):
        return ["+33600000001"]

    async def envoyer(_organisation, _destinataire, modele, fiche, cle):
        vu["sms"].append((modele, dict(fiche), cle))
        return sms_resto.Envoi.PARTI

    async def au_portail(*_a, **_k):  # décor (décision du 04/12 08 h 49) : l'alerte est écrite au portail ; un portail en échec est prouvé par test_cloture_l3_portail_en_echec.py
        return 1

    async def noter_le_courriel(*_a, **_k):
        return None

    async def creer_le_ticket_d_alerte(*_a, **_k):  # décor (A-2) : l'imprimante est liée ; sans base, le ticket d'alerte est posé (prouvé par test_cloture_l3_a2_ticket_des_alertes_graves.py)
        return True

    monkeypatch.setattr(EC, "commande_complete", commande_complete)
    monkeypatch.setattr(EC, "au_portail", au_portail)
    monkeypatch.setattr(EC, "noter_le_courriel", noter_le_courriel)
    monkeypatch.setattr(EC, "fuseau_de", fuseau, raising=False)
    monkeypatch.setattr(liaison_db, "imprimante", imprimante)
    monkeypatch.setattr(liaison_db, "creer_le_ticket", creer_le_ticket)
    monkeypatch.setattr(liaison_db, "creer_le_ticket_d_alerte", creer_le_ticket_d_alerte)
    monkeypatch.setattr(sms_resto, "numeros_du_gerant", numeros)
    monkeypatch.setattr(sms_resto, "envoyer_un_sms", envoyer)
    return vu


async def _alerter(vu: dict[str, list], raison: str, **plus: Any) -> None:
    async def secours(_organisation, sujet, texte):
        vu["courriels"].append((sujet, texte))

    await EC.alerter(_Connexion(), 7, 3, commande_d_essai()["numero"], secours, raison, **plus)


def _appels(nom: str) -> list[tuple[str, ast.Call]]:
    """Les vrais appels de ``nom`` dans ``services/`` (arbre syntaxique, jamais les mots) : ``(fichier, appel)``."""
    sortie = []
    for chemin in SERVICES.rglob("*.py"):
        for noeud in ast.walk(ast.parse(chemin.read_text(encoding="utf-8"))):
            if isinstance(noeud, ast.Call) and (noeud.func.attr if isinstance(noeud.func, ast.Attribute) else getattr(noeud.func, "id", "")) == nom:
                sortie.append((chemin.name, noeud))
    return sortie


def _corps_de_base(raison: str) -> str:
    # Changé par décision (règle 2) : V-6 (Evan, commande sans heure) et Q4-3 (Pierre, 03/12 15 h 05, jamais une heure inventée) : une commande sans heure annoncée dit
    # « à confirmer », plus « dès que possible » ; vérification de remplacement : ``test_ta2_lecteurs_sans_heure.py::test_courriel_du_secours_dit_heure_a_confirmer``
    return (f"La commande L12 n'a pas pu être transmise à la caisse ({raison}). Elle est enregistrée ; il faut la saisir à la main.\n"
            f"Order L12 could not be sent to the till ({raison}). It is saved; please enter it by hand.\n\n"
            "Mode : emporter\nHeure annoncée : à confirmer\nTéléphone : +33611111111\nTotal : 12,50 €\n\n  1 x Margherita\n  2 x Tiramisu (sans cacao)\n")


# --------------------------------------------------------------------------- les textes par raison


def test_alerte_texte_par_raison():
    """Chaque raison de la table a son sujet, son corps (français et anglais) et son SMS ; aucune ne dit « saisir à la main » ni « NON transmise » (la commande est déjà en caisse,
    ou partie, ou remise) ; aucune ne pose de ticket (il imprimerait la commande : deux préparations)."""
    table = EC.TEXTES_D_ALERTE
    assert LES_RAISONS_NEUVES <= set(table), LES_RAISONS_NEUVES - set(table)
    for raison, entree in table.items():
        assert entree.sms and "NON transmise" not in entree.sms and entree.ticket is False, raison
        if raison in EC.RAISONS_AU_COURRIEL_PROPRE:
            continue
        sans_commande = raison in EC.RAISONS_SANS_COMMANDE
        sujet, corps = EC.texte_du_secours(None if sans_commande else commande_d_essai(modification=MODIFICATION), raison, detail="+ 1 regina", telephone="+33611111111")
        texte = sujet + corps
        assert ("+33611111111" in texte) if sans_commande else ("L11" if raison == "prete_changee" else COURT) in texte, (raison, texte)
        for mot in ("saisir à la main", "enter it by hand", "NON transmise"):
            assert mot not in texte, (raison, mot)


def test_alerte_remplace_dit_l_ancienne():
    """Une commande neuve qui en remplace une déjà partie, envoi raté : le restaurant lit qu'il corrige l'ancienne (ligne en tête du courriel). Sans remplacement : le texte de la base."""
    _, avec = EC.texte_du_secours(commande_d_essai(modification=MODIFICATION), "la caisse ne répond pas")
    assert "Modification de L11" in avec.splitlines()[0] and "ne la refaites pas" in avec.splitlines()[0], avec
    _, sans = EC.texte_du_secours(commande_d_essai(), "la caisse ne répond pas")
    assert "Modification" not in sans and sans.startswith("La commande L12 n'a pas pu être transmise"), sans


@pytest.mark.parametrize("raison", ["la caisse ne répond pas", "refus de la caisse : stock", "erreur de .mark, pas de la caisse", "la caisse refuse notre accès",
                                    "commande retenue d'un appel qui n'a jamais fini : à vérifier, à saisir à la main si le client l'attend"])
async def test_secours_egal_a_la_base(monkeypatch, raison):
    """Un envoi raté (la commande n'est pas en caisse : « saisir à la main » est vrai) : sujet, corps, SMS, clé et ticket sont ceux d'avant la tranche, à l'octet."""  # D1-24 : seul le SMS change (le numéro du client en tête), texte attendu mis à jour
    vu = _echelle(monkeypatch, commande_d_essai())
    await _alerter(vu, raison)
    base = ("Commande L12 non transmise à la caisse / not sent to the till", _corps_de_base(raison))
    # P3 (note du 04/12 § 2a, décision d'Evan du 05/12) : une panne de .mark part aussi à .mark, par un second envoi court (jamais le texte du restaurant) ; le premier est celui d'avant, à l'octet
    assert vu["courriels"][:1] == [base] and len(vu["courriels"]) == (2 if raison in EC.RAISONS_DE_PANNE_DE_MARK else 1), vu
    assert all(sujet.startswith("Panne :") and "+33611111111" not in texte for sujet, texte in vu["courriels"][1:]), vu
    assert vu["tickets"] == [commande_d_essai()["numero"]], vu
    assert vu["sms"] == [("Client {{telephone}} : commande {{numero_court}} NON transmise a la caisse ({{raison}}) : {{resume}}.",
                          {"numero_court": "L12", "resume": "1 Margherita, 2 Tiramisu", "telephone": "+33611111111", "raison": raison}, f"secours:3:{commande_d_essai()['numero']}")], vu


async def test_secours_egal_a_la_base_restee_nouvelle(monkeypatch):
    """Restée nouvelle : texte et SMS d'avant, à l'octet ; le ticket n'est plus posé (la commande est déjà arrivée en caisse : il la ferait préparer deux fois)."""
    vu = _echelle(monkeypatch, commande_d_essai())
    await _alerter(vu, "restée nouvelle depuis 15 minutes", nouvelle_depuis_min=15, delai_min=10)
    assert vu["courriels"] == [("Commande L12 sans réponse de la caisse / no answer from the till",
                                "La commande L12 est arrivée à la caisse mais personne ne l'a prise en charge depuis 15 minutes. Vérifiez la caisse.\n"
                                "Order L12 reached the till but nobody has accepted it for 15 minutes. Please check the till.\n\nTéléphone : +33611111111\nTotal : 12,50 €\n")], vu
    assert vu["sms"] == [("Client {{telephone}} : commande {{numero_court}} sans reponse de la caisse ({{raison}}) : {{resume}}.",
                          {"numero_court": "L12", "resume": "1 Margherita, 2 Tiramisu", "telephone": "+33611111111", "raison": "restée nouvelle depuis 15 minutes"},
                          f"secours:3:{commande_d_essai()['numero']}")], vu
    assert vu["tickets"] == [], vu


# --------------------------------------------------------------------------- une seule fois, cloisonnée


async def test_alerte_une_seule_fois(essai_de, monkeypatch):
    """La fin de l'appel rejouée (deux fins : fiche relue, montage tombé) : un courriel et un SMS, pas deux."""
    courriels, textos = _enregistreurs(monkeypatch)
    e, _, _ = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    await retrouver(e, ajouter=[REGINA], _parole="ajoutez une regina normale")
    e.fiche_de_l_appel[CLE_TRANSFERTS] = [{"issue": "sans_reponse"}]
    await e.finir_l_appel()
    await e.finir_l_appel()
    assert (len(courriels), len(textos)) == (1, 1), (courriels, textos)


async def test_alerte_d_une_raison_neuve_part_sur_une_commande_deja_secourue(monkeypatch):
    """Une commande déjà secourue (envoi raté, clé ``secours:…``) puis annulée alors qu'elle est prête : la seconde alerte part quand même, sous une clé distincte."""
    vu = _echelle(monkeypatch, commande_d_essai())
    await _alerter(vu, "la caisse ne répond pas")
    await _alerter(vu, "prete_annulee")
    assert len(vu["sms"]) == 2 and vu["sms"][0][2] != vu["sms"][1][2] and vu["sms"][1][2].startswith("alerte:3:"), vu["sms"]


async def test_alerte_cloisonnee(essai_de, monkeypatch):
    """La demande dit un AUTRE établissement de la base que celui de la commande : rien ne part, la commande n'est jamais relue sous le mauvais site. Un établissement qui n'est pas
    un site du tout : rien ne part non plus."""
    courriels, textos = _enregistreurs(monkeypatch)
    e, _, _ = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    await retrouver(e, ajouter=[REGINA], _parole="ajoutez une regina normale")
    autre = await e.monde.c.fetchval("INSERT INTO mark.site (entreprise_id, cle, nom, fuseau) SELECT id, 'autre', 'autre', 'Europe/Paris' FROM mark.entreprise LIMIT 1 RETURNING id")
    for etablissement in (autre, 987654321):
        e.fiche_de_l_appel[K.CLE_DEMANDE_NON_REGLEE]["etablissement_id"] = etablissement
        e.ctx.run_id = f"{e.ctx.run_id}-{etablissement}"
        await e.finir_l_appel()
        assert courriels == [] and textos == [], (etablissement, courriels, textos)


# --------------------------------------------------------------------------- les inventaires


def _constantes_de(arbre: ast.AST) -> dict[str, ast.expr]:
    return {c.targets[0].id: c.value for c in ast.walk(arbre) if isinstance(c, ast.Assign) and len(c.targets) == 1 and isinstance(c.targets[0], ast.Name)}


def _valeur(noeud: ast.expr, constantes: dict[str, ast.expr]) -> str | None:
    """La raison d'un appel, ou son préfixe constant (une f-string, une somme) ; ``None`` : elle vient d'un paramètre."""
    if isinstance(noeud, ast.Constant) and isinstance(noeud.value, str):
        return noeud.value
    if isinstance(noeud, ast.Name) and noeud.id in constantes:
        return _valeur(constantes[noeud.id], constantes)
    if isinstance(noeud, ast.BinOp) and isinstance(noeud.op, ast.Add):
        return _valeur(noeud.left, constantes)
    if isinstance(noeud, ast.JoinedStr):
        debut = ""
        for morceau in noeud.values:
            if not (isinstance(morceau, ast.Constant) and isinstance(morceau.value, str)):
                break
            debut += morceau.value
        return debut or None
    return None


def test_inventaire_des_raisons():
    """Toute raison posée dans le code (``alerter``, ``secours_de_la_commande``, ``texte_du_secours``) est une clé de la table, un envoi raté (``RAISONS_A_SAISIR``, par son début) ou
    une raison au texte propre ; une raison nouvelle sans texte fait échouer ce test."""
    rang = {"alerter": 5, "secours_de_la_commande": 4, "texte_du_secours": 1}
    vues: list[tuple[str, str]] = []
    arbres = {chemin: ast.parse(chemin.read_text(encoding="utf-8")) for chemin in (SERVICES / "restauration").rglob("*.py")}
    constantes = {nom: valeur for arbre in arbres.values() for nom, valeur in _constantes_de(arbre).items() if nom.startswith("RAISON")}  # une raison importée se lit où elle est écrite
    for chemin, arbre in arbres.items():
        for appel in (n for n in ast.walk(arbre) if isinstance(n, ast.Call)):
            nom = appel.func.attr if isinstance(appel.func, ast.Attribute) else getattr(appel.func, "id", "")
            if nom not in rang:
                continue
            noeud = next((k.value for k in appel.keywords if k.arg == "raison"), appel.args[rang[nom]] if len(appel.args) > rang[nom] else None)
            if noeud is not None and (valeur := _valeur(noeud, constantes)) is not None:
                vues.append((chemin.name, valeur))
    assert len(vues) >= 8, vues  # le test regarde de vrais appels
    permises = (*EC.TEXTES_D_ALERTE, *EC.RAISONS_A_SAISIR, *EC.RAISONS_AU_TEXTE_PROPRE)
    hors = [(f, v) for f, v in vues if not any(v.startswith(p) for p in permises)]
    assert not hors, hors
    # Règle 2, décision F48/F51 (faibles du lot 3, lot 5 ; décision du coordinateur du 03/12 18 h 58 « à la fusion ») : l'annulation perdue et l'échouée tenue par la caisse passent
    # par UNE échelle (``annulation_caisse._echelle``) avec la raison en variable et le SMS lu dans ``TEXTES_D_ALERTE`` : l'arbre ne lit plus « annulation_perdue » en clair.
    # Vérification de remplacement : ``test_annulation_perdue_et_echouee_partent_avec_leur_raison_et_le_sms_de_la_table`` (l'appel réel, raison et SMS reçus par l'échelle).
    assert {"prete_changee", "retirer_l_ancien_ticket", "accord_retire"} <= {v for _, v in vues}, vues


@pytest.mark.parametrize("raison", ["annulation_perdue", "echouee_tenue_par_la_caisse"])
async def test_annulation_perdue_et_echouee_partent_avec_leur_raison_et_le_sms_de_la_table(monkeypatch, raison):
    """Remplace l'attendu statique « annulation_perdue » de ``test_inventaire_des_raisons`` (règle 2, F48/F51) : la raison est une clé de la table, et l'alerte de
    ``annulation_caisse`` la donne vraiment à l'échelle de secours, avec le SMS de la table, et au portail."""
    from api.services.restauration.caisse import annulation_caisse as AN

    assert raison in EC.TEXTES_D_ALERTE
    vu: dict[str, Any] = {}

    async def commande_complete(*_a, **_k):
        return commande_d_essai()

    async def portail(_c, _etablissement, _numero, raison_dite, **_k):
        vu["portail"] = raison_dite
        return 1

    async def echelle(_c, _org, _etab, _commande, raison_dite, *, modele_sms=None, **_k):
        vu["echelle"] = (raison_dite, modele_sms)
        return {"sms": 1, "ticket": None}

    async def courriel(*_a, **_k):
        return None

    async def secours(*_a):
        return ["x"]

    monkeypatch.setattr(AN, "commande_complete", commande_complete)
    monkeypatch.setattr(AN, "au_portail", portail)
    monkeypatch.setattr(AN, "secours_de_la_commande", echelle)
    monkeypatch.setattr(EC, "noter_le_courriel", courriel)  # P14 (décor) : l'état du courriel est noté par envoi_caisse.courriel_de_l_alerte, plus par annulation_caisse
    assert await AN._alerter(_Connexion(), 7, 3, commande_d_essai()["numero"], 5, secours, raison) is True
    assert vu == {"portail": raison, "echelle": (raison, EC.TEXTES_D_ALERTE[raison].sms)}, vu


async def test_inventaire_des_portes_d_alerte(monkeypatch):
    """P1 : (a) l'échelle de secours n'est appelée que par l'envoi et l'annulation, toujours avec le SMS et le ticket de la table ; (b) un ticket de secours n'est posé que par
    elle (et la prise imprimante, légitime) ; (c) « NON transmise » n'est écrit qu'une fois, dans le modèle par défaut ; (d) le texte de secours n'est demandé que par l'envoi et les
    tickets ; et avec une imprimante liée, aucune raison de la table ne pose de ticket."""
    appels = _appels("secours_de_la_commande")
    assert {f for f, _ in appels} <= {"envoi_caisse.py", "annulation_caisse.py"}, appels
    assert all({"ticket", "modele_sms"} <= {k.arg for k in a.keywords} for _, a in appels), [(f, a.lineno) for f, a in appels]
    assert {f for f, _ in _appels("creer_le_ticket")} <= {"secours.py", "prise_imprimante.py"}
    assert {f for f, _ in _appels("texte_du_secours")} <= {"envoi_caisse.py", "tickets.py"}
    litteraux = [(c.name, n.value) for c in SERVICES.rglob("*.py") for n in ast.walk(ast.parse(c.read_text(encoding="utf-8")))
                 if isinstance(n, ast.Constant) and isinstance(n.value, str) and "NON transmise" in n.value]
    assert [f for f, _ in litteraux] == ["secours.py"], litteraux
    for raison in EC.TEXTES_D_ALERTE:
        vu = _echelle(monkeypatch, commande_d_essai(modification=MODIFICATION))
        await _alerter(vu, raison)
        assert vu["tickets"] == [], raison


def test_allergie_dite_n_est_lue_que_par_une_porte():
    """P2 : dans ``services/restauration/``, l'allergie que le greffier a notée ne se lit que dans ``allergie_non_transmise`` (la commande reprise) et ``allergie_dite`` (la
    porte de l'alerte d'une commande prête : le lecteur de la commande ET la fiche de l'appel), jamais par une lecture de plus."""
    lecteurs = []
    for chemin in (SERVICES / "restauration").rglob("*.py"):
        arbre = ast.parse(chemin.read_text(encoding="utf-8"))
        for fonction in (n for n in ast.walk(arbre) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))):
            for n in ast.walk(fonction):
                lit = isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "get" and n.args and isinstance(n.args[0], ast.Constant) and n.args[0].value == "allergie"
                lit = lit or (isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Constant) and n.slice.value == "allergie")
                if lit:
                    lecteurs.append(f"{chemin.name}:{fonction.name}")
    assert set(lecteurs) <= {"envoi_a_la_fin.py:allergie_non_transmise", "envoi_a_la_fin.py:allergie_dite"}, lecteurs


async def test_alerte_part_meme_si_la_cle_a_usage_unique_est_tombee(essai_de, monkeypatch):
    """Redis tombé : l'alerte part quand même (au pire deux fois), elle n'est jamais tue."""
    from redis.exceptions import ConnectionError as RedisTombe

    from api.services.restauration.caisse import demande_non_reglee as DNR

    courriels, textos = _enregistreurs(monkeypatch)

    async def redis_tombe(_cle):
        raise RedisTombe("redis tombé")

    monkeypatch.setattr(DNR, "une_seule_fois", redis_tombe)
    e, _, _ = await _prete(essai_de, numero_transfert=NUMERO_DU_RESTAURANT)
    await retrouver(e, ajouter=[REGINA], _parole="ajoutez une regina normale")
    e.fiche_de_l_appel[CLE_TRANSFERTS] = [{"issue": "sans_reponse"}]
    await e.finir_l_appel()
    assert (len(courriels), len(textos)) == (1, 1), (courriels, textos)
