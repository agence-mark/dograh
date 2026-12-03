"""[.mark] Tranche 10B-e : les trois portes du lot, chacune avec son test d'inventaire (§ 14 de la fiche : P1, P2, P3). Un test d'inventaire ne compte que les VRAIS appels
(nœuds ``Call`` de l'arbre du code, jamais un mot dans un commentaire ou un nom d'outil), et échoue avec le nom du fichier en trop.

| Porte | Test | Ce qu'il prouve |
|---|---|---|
| P1 : un SMS au client | ``test_inventaire_une_seule_porte_sms`` | tout appel d'envoi de SMS de ``api/`` (hors tests) vit dans une liste fermée de fichiers ; sous ``services/restauration/`` seuls ``envois.py`` (client) et ``secours.py`` (gérant) appellent ``envoyer_un_sms`` ; un envoi en panne n'écrit au journal ni numéro ni prénom |
| P2 : une seule fois | ``test_inventaire_envois_par_geste_unique`` | dans ``caisse/``, tout appel de la porte vient d'une fonction de la liste fermée ; fin, filet et fin rejouée : un SMS par neuve ; l'annulation réglée par la fin puis le filet : un SMS |
| P3 : éteints par défaut | ``test_inventaire_envois_eteints_par_defaut`` | ``resto_envoi.actif`` est faux par défaut ; seules deux écritures d'écran le posent ; chaque déclencheur, base neuve : rien ne part ; l'écran refuse les deux neufs |
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from api.db.bases_clients import connexion as schema
from api.db.bases_clients import restauration_remise_ecran as ECRAN
from api.services.actions_communes import conversation as CONV
from api.services.restauration.appel_et_memoire import flux
from api.services.restauration.envois_et_sms import envois
from api.services.restauration.envois_et_sms import sms_restauration as sms_resto
from api.services.restauration.envois_et_sms.sms_restauration import Envoi
from api.tests.mark.partie_1 import test_p1f_lot10b_b_retrouver as _retrouver
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import CASE_ANNULER, changer, lignes_de_l_appel, premiere_commande, retrouver, second_appel
from api.tests.mark.partie_1.test_p1f_lot10b_c_fin_et_filet import _le_filet

base_essai, base_prete, commerce, monde = _retrouver.base_essai, _retrouver.base_prete, _retrouver.commerce, _retrouver.monde

RACINE = Path(__file__).resolve().parents[3]  # api/
POSTES_D_ENVOI = {
    # P1 : tout ce qui écrit un SMS (fournisseur) : le module d'envoi, le SMS d'après-appel, la vérification de l'appelant, deux actions de l'agent d'un client
    "services/apres_appel/sms.py", "services/restauration/envois_et_sms/sms_restauration.py", "services/restauration/envois_et_sms/envois.py",
    "services/restauration/envois_et_sms/secours.py", "services/apres_appel/modules.py", "services/verification/action.py",
    "services/integrations/connectors/actions/twilio_sms.py", "services/integrations/connectors/actions/doctolib.py",
}
# Sous ``services/restauration/`` : seuls le client (``envois``) et le gérant (``secours``, la seule exception écrite) appellent ``envoyer_un_sms``.
APPELANTS_RESTAURATION = {"services/restauration/envois_et_sms/envois.py", "services/restauration/envois_et_sms/secours.py"}
# Décision du coordinateur du 03/12 (« suite CMD-12 rendue, trois points tranchés ») : « annulée par la caisse » est un geste public de ``envoi_a_la_fin.py`` (même clé que l'annulation),
# il remplace ``dire_au_client_l_annulation_de_la_caisse`` ; la vérification de remplacement est dans ``test_inventaire_envois_par_geste_unique``.
FONCTIONS_QUI_ENVOIENT = {"_dire_la_commande_creee", "_dire_la_commande_modifiee", "_dire_la_commande_annulee", "dire_la_commande_annulee_par_la_caisse", "prevenir_l_appelant"}


def _fichiers() -> list[Path]:
    return [p for p in RACINE.rglob("*.py") if "tests" not in p.relative_to(RACINE).parts and "__pycache__" not in p.parts and ".venv" not in p.parts]


def _nom_appele(noeud: ast.Call) -> str:
    f = noeud.func
    return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""


def _dans(p: Path) -> str:
    return p.relative_to(RACINE).as_posix()


def _arbre(p: Path) -> ast.AST:
    return ast.parse(p.read_text(encoding="utf-8"))


def _docstrings(arbre: ast.AST) -> set[int]:
    sortie = set()
    for n in ast.walk(arbre):
        if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body and isinstance(n.body[0], ast.Expr):
            if isinstance(n.body[0].value, ast.Constant) and isinstance(n.body[0].value.value, str):
                sortie.add(id(n.body[0].value))
    return sortie


@pytest.fixture
def envoyes(monkeypatch):
    liste: list[dict] = []

    async def faux(organization_id, destinataire, modele, fiche, cle_unique):
        if cle_unique in {e["cle"] for e in liste}:
            return Envoi.DEJA_FAIT
        liste.append({"a": destinataire, "modele": modele, "fiche": fiche, "cle": cle_unique})
        return Envoi.PARTI

    async def emettre(*a, **k):
        return None

    monkeypatch.setattr(sms_resto, "envoyer_un_sms", faux)
    monkeypatch.setattr(flux, "emettre", emettre)
    return liste


async def _allumer_la_confirmation(e):
    await e.monde.c.execute("INSERT INTO mark.resto_envoi (site_id, type, declencheur, texte, actif) VALUES ($1, 'sms', 'commande_enregistree', 'Merci {{prenom}}', true)", e.monde.a)


# --------------------------------------------------------------------------- P1


async def test_inventaire_une_seule_porte_sms(monde, envoyes, monkeypatch):
    hors_liste: list[str] = []
    for p in _fichiers():
        arbre = _arbre(p)
        docs = _docstrings(arbre)
        fichier = _dans(p)
        for n in ast.walk(arbre):
            envoie = isinstance(n, ast.Call) and (_nom_appele(n) == "envoyer_un_sms" or (_nom_appele(n) == "envoyer" and isinstance(n.func, ast.Attribute)
                                                                                         and isinstance(n.func.value, ast.Name) and n.func.value.id == "sms"))
            url = isinstance(n, ast.Constant) and isinstance(n.value, str) and "Messages.json" in n.value and id(n) not in docs
            if (envoie or url) and fichier not in POSTES_D_ENVOI:
                hors_liste.append(fichier)
            if isinstance(n, ast.Call) and _nom_appele(n) == "envoyer_un_sms" and fichier.startswith("services/restauration/") and fichier not in APPELANTS_RESTAURATION:
                hors_liste.append(f"{fichier} (appelle envoyer_un_sms hors de la porte du client ou du gérant)")
    assert sorted(set(hors_liste)) == [], f"un SMS part par un chemin qui n'est pas la porte : {sorted(set(hors_liste))}"

    # un envoi en panne s'écrit au journal sans numéro ni prénom (le nom de l'erreur seulement)
    async def en_panne(*a, **k):
        raise ConnectionError("Twilio a répondu pour +33612345678 Karim")

    monkeypatch.setattr(sms_resto, "envoyer_un_sms", en_panne)
    from loguru import logger

    lignes: list[str] = []
    identifiant = logger.add(lambda m: lignes.append(str(m)), level="DEBUG")
    try:
        await monde.c.execute("INSERT INTO mark.resto_envoi (site_id, type, declencheur, texte, actif) VALUES ($1, 'sms', 'commande_enregistree', 'Merci {{prenom}}', true)", monde.a)
        for d in ("commande_enregistree", "commande_modifiee", "commande_annulee"):
            assert await envois.envoyer_et_dire_pourquoi(monde.c, 990001, monde.a, d, "+33612345678", {"prenom": "Karim"}, f"k-{d}") is Envoi.PANNE, d
    finally:
        logger.remove(identifiant)
    journal = "\n".join(lignes)
    assert "ConnectionError" in journal and "612345678" not in journal and "Karim" not in journal, journal


# --------------------------------------------------------------------------- P2


def _fonctions_de(arbre: ast.AST) -> dict[int, str]:
    """Pour chaque nœud, le nom de la fonction qui le contient."""
    sortie: dict[int, str] = {}
    for f in ast.walk(arbre):
        if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for n in ast.walk(f):
                sortie[id(n)] = f.name
    return sortie


async def test_inventaire_envois_par_geste_unique(essai_de, envoyes):
    envoyeurs = {"envoyer_apres", "envoyer_et_dire_pourquoi"}
    appels: dict[str, set[str]] = {}
    for p in _fichiers():
        if not _dans(p).startswith("services/restauration/caisse/"):
            continue
        arbre = _arbre(p)
        dans = _fonctions_de(arbre)
        for n in ast.walk(arbre):
            if isinstance(n, ast.Call) and _nom_appele(n) in envoyeurs:
                appels.setdefault(dans.get(id(n), "<module>"), set()).add(_dans(p))
    assert set(appels) <= FONCTIONS_QUI_ENVOIENT, f"un envoi de SMS hors des fonctions d'un geste unique : {sorted(set(appels) - FONCTIONS_QUI_ENVOIENT)}"
    assert "_dire_la_commande_annulee" in appels, "le SMS d'annulation doit avoir sa fonction"
    # remplacement (décision du 03/12) : le geste « annulée par la caisse » remplace l'ancien envoi de ``annulation_caisse.py`` : ce fichier n'envoie plus rien,
    # et le nouveau geste, dans ``envoi_a_la_fin.py``, n'appelle la porte qu'une fois
    assert not any("annulation_caisse.py" in fichiers for fichiers in appels.values()), appels
    assert appels["dire_la_commande_annulee_par_la_caisse"] == {"services/restauration/caisse/envoi_a_la_fin.py"}, appels
    appels_de_la_porte = 0
    for p in _fichiers():
        if _dans(p) == "services/restauration/caisse/envoi_a_la_fin.py":
            arbre = _arbre(p)
            for f in ast.walk(arbre):
                if isinstance(f, ast.AsyncFunctionDef) and f.name == "dire_la_commande_annulee_par_la_caisse":
                    appels_de_la_porte = sum(1 for n in ast.walk(f) if isinstance(n, ast.Call) and _nom_appele(n) in envoyeurs)
    assert appels_de_la_porte == 1, appels_de_la_porte

    # la fonction de l'annulation n'est appelée que par la boucle de ``regler_les_annulations_demandees`` (jamais par ``annuler_en_caisse``, trois appelants)
    appelants: set[str] = set()
    for p in _fichiers():
        arbre = _arbre(p)
        dans = _fonctions_de(arbre)
        appelants |= {dans.get(id(n), "<module>") for n in ast.walk(arbre) if isinstance(n, ast.Call) and _nom_appele(n) == "_dire_la_commande_annulee"}
    assert appelants == {"regler_les_annulations_demandees"}, appelants

    # comportement : la fin, le filet et la fin rejouée sur la même neuve : un SMS ; l'annulation réglée par la fin puis par le filet : un SMS
    e1, ancienne, _ = await premiere_commande(essai_de)
    await _allumer_la_confirmation(e1)
    envoyes.clear()
    e2 = await second_appel(e1)
    await changer(e2)
    await e2.finir_l_appel()
    await _le_filet(e2)
    await e2.finir_l_appel()
    assert [e["cle"].split(":")[0] for e in envoyes] == ["commande_modifiee"], envoyes
    e3 = await second_appel(e1)
    await retrouver(e3)
    await e3.tour("j'annule ma commande", **{CASE_ANNULER: True})
    await e3.tour("oui", reponse={"question_id": CONV.question_de(e3.p)["id"], "sens": "accepte"})
    await e3.finir_l_appel()
    await _le_filet(e3)
    assert [e["cle"].split(":")[0] for e in envoyes] == ["commande_modifiee", "commande_annulee"], envoyes
    assert (await lignes_de_l_appel(e2))[0]["numero"] is not None


# --------------------------------------------------------------------------- P3


async def test_inventaire_envois_eteints_par_defaut(base_prete, monde, envoyes):
    # (a) la colonne est éteinte par défaut, lue sur la vraie base
    c = await schema.connecter_proprietaire(base_prete)
    try:
        defaut = await c.fetchval("SELECT column_default FROM information_schema.columns WHERE table_schema = 'mark' AND table_name = 'resto_envoi' AND column_name = 'actif'")
    finally:
        await c.close()
    assert defaut is not None and defaut.lower() == "false", defaut

    # (b) les seules écritures d'un envoi : les deux écrans (Réglages › Envois et Réglages restaurant)
    ecritures = re.compile(r"(INSERT\s+INTO|UPDATE)\s+(mark\.)?resto_envoi\b", re.IGNORECASE)
    autorises = {"db/bases_clients/restauration_remise_ecran.py", "db/bases_clients/restauration_ecran.py"}
    ailleurs = sorted({_dans(p) for p in _fichiers() if ecritures.search(p.read_text(encoding="utf-8"))} - autorises)
    assert ailleurs == [], f"un envoi est écrit hors des deux écrans : {ailleurs}"

    # (c) pour CHAQUE déclencheur, y compris les deux neufs, base neuve : rien ne part
    assert {"commande_modifiee", "commande_annulee"} <= set(envois.DECLENCHEURS), envois.DECLENCHEURS
    for d in envois.DECLENCHEURS:
        assert await envois.envoyer_apres(monde.c, 990001, monde.a, d, "+33600000000", {}, f"inv-{d}") is False, d
    assert envoyes == [], envoyes

    # (d) l'écran n'écrit jamais les deux neufs (ils suivent la confirmation, leur écran est en Partie 2)
    for d in ("commande_modifiee", "commande_annulee"):
        with pytest.raises(ValueError, match="declencheur"):
            await ECRAN.ecrire_les_envois(monde.c, monde.a, [{"declencheur": d, "actif": True}], "essai")


# --------------------------------------------------------------------------- P3 (audit, reprise) : composer ET envoyer un SMS ne lève jamais


def _sans_les_fonctions_imbriquees(f: ast.AST):
    """Les nœuds du corps de ``f``, sans entrer dans les fonctions qu'elle définit (le compositeur d'un SMS y vit, dans la porte)."""
    pile = list(ast.iter_child_nodes(f))
    while pile:
        n = pile.pop()
        yield n
        if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            pile.extend(ast.iter_child_nodes(n))


def _la_porte(arbre_envois: ast.AST) -> set[str]:
    """Les noms de la porte, TROUVÉS par ce qu'ils appellent (jamais une liste de noms fermée) : les fonctions de ``envois.py`` qui appellent ``envoyer_un_sms`` (le fournisseur),
    puis celles qui appellent l'une d'elles."""
    fonctions = {f.name: f for f in ast.walk(arbre_envois) if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef))}
    porte = {nom for nom, f in fonctions.items() if any(isinstance(n, ast.Call) and _nom_appele(n) == "envoyer_un_sms" for n in ast.walk(f))}
    while True:
        de_plus = {nom for nom, f in fonctions.items() if nom not in porte and any(isinstance(n, ast.Call) and _nom_appele(n) in porte for n in ast.walk(f))}
        if not de_plus:
            return porte
        porte |= de_plus


def test_inventaire_un_sms_se_compose_dans_la_porte_qui_ne_leve_jamais():
    """Un SMS ne coupe jamais une commande : toute fonction de ``caisse/`` qui appelle la porte des SMS (trouvée par ce qu'elle appelle) n'a ni ``try``, ni ``await``, ni ``async with``
    hors de l'appel de la porte : tout ce qu'il faut lire pour écrire le SMS (l'ancienne commande, le fuseau, l'annulation en attente) est donné à la porte dans un ``composer`` ;
    la porte attrape tout (composition comprise)."""
    porte = _la_porte(_arbre(RACINE / "services/restauration/envois_et_sms/envois.py"))
    assert {"envoyer_et_dire_pourquoi", "envoyer_apres"} <= porte, porte
    fonctions = [f for p in sorted((RACINE / "services/restauration/caisse").rglob("*.py")) for f in ast.walk(_arbre(p)) if isinstance(f, ast.AsyncFunctionDef)]
    vues = {f.name for f in fonctions if any(isinstance(n, ast.Call) and _nom_appele(n) in porte for n in _sans_les_fonctions_imbriquees(f))}
    for f in fonctions:
        if f.name in vues:
            corps = list(_sans_les_fonctions_imbriquees(f))
            envois_ = [n for n in corps if isinstance(n, ast.Call) and _nom_appele(n) in porte]
            assert not [n for n in corps if isinstance(n, ast.Try)], f"{f.name} garde un try : la porte attrape tout"
            assert all(any(k.arg == "composer" for k in n.keywords) for n in envois_), f"{f.name} doit passer un composer à la porte"
            de_la_porte = {id(n.value) for n in corps if isinstance(n, ast.Await) and isinstance(n.value, ast.Call) and _nom_appele(n.value) in porte | vues}  # la porte, ou une autre fonction qui l'appelle (elle est contrôlée aussi)
            hors = [n for n in corps if (isinstance(n, ast.Await) and id(n.value) not in de_la_porte) or isinstance(n, (ast.AsyncWith, ast.AsyncFor))]
            assert not hors, f"{f.name} attend (lit ou écrit) hors du composer de la porte, ligne {hors[0].lineno} : une erreur couperait la commande"
    assert {"_dire_la_commande_modifiee", "_dire_la_commande_annulee", "_dire_la_commande_creee"} <= vues, vues
    # la porte : ``composer`` est appelé DANS le ``try ... except Exception`` de ``envoyer_et_dire_pourquoi``
    porte = next(f for f in ast.walk(_arbre(RACINE / "services/restauration/envois_et_sms/envois.py")) if isinstance(f, ast.AsyncFunctionDef) and f.name == "envoyer_et_dire_pourquoi")
    gardes = [t for t in ast.walk(porte) if isinstance(t, ast.Try) and any(isinstance(h.type, ast.Name) and h.type.id == "Exception" for h in t.handlers)]
    assert gardes and any(isinstance(n, ast.Call) and _nom_appele(n) == "composer" for t in gardes for b in t.body for n in ast.walk(b)), "la porte doit appeler le composer dans son try"
