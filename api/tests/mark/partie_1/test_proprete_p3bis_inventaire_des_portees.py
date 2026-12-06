"""[.mark] Lot propreté P3 ter : l'inventaire qui tient (audit P3 du 06/12 ; Q-N1 ; note de Pierre du 04/12 § 2a).

L'inventaire de P3 lisait le code par expression régulière (``notifier\\([^)]*portee=``) : un appel avec une parenthèse dedans, une portée passée par une constante ou la branche « tous » de
``portee_du_secours`` lui échappaient. Celui-ci lit la STRUCTURE du code (module ``ast``) sur tout ``api/services`` :

1. chaque appel à ``notifier`` écrit sa portée en clair (un littéral ``"organisation"``, ``"mark"`` ou ``"tous"``) : jamais d'oubli, jamais une variable ou une constante ;
2. « tous » est interdit sous ``services/restauration`` (le texte du restaurant n'est jamais envoyé aussi à .mark) ;
3. tout envoi qui atteint .mark (``mark`` ou ``tous``) est dans une liste fermée de fonctions : un nouvel envoi à .mark se décide, il ne s'ajoute pas par mégarde ;
4. ``envoyer_a_mark`` ne prend aucun texte libre (ni dans sa définition, ni dans ses appels) : le type de panne (liste fermée), le restaurant et le numéro court ;
5. ``portee_du_secours`` ne prend qu'un littéral ``"organisation"`` ou ``"mark"``.

| Test | Ce qu'il prouve |
|---|---|
| ``test_le_controleur_voit_les_cinq_cas_de_l_audit`` | exemple de l'audit, un par un : sans portée ; ``texte()`` imbriqué dans un envoi à .mark hors liste ; portée par une constante ; ``envoyer_a_mark`` avec le texte du restaurant ; ``with portee_du_secours(True)`` |
| ``test_le_controleur_laisse_passer_un_code_juste`` | le contrôleur n'accuse pas à tort |
| ``test_notifier_n_a_plus_de_valeur_par_defaut`` | ``portee`` est obligatoire dans la définition et la signature |
| ``test_inventaire_de_tout_api_services`` | le vrai code : aucune faute |
"""

from __future__ import annotations

import ast
import inspect
from pathlib import Path

import pytest

from api.services.apres_appel import notification

RACINE = Path(__file__).resolve().parents[3] / "services"  # api/services
PORTEES = {"organisation", "mark", "tous"}
PORTEES_DU_SECOURS = {"organisation", "mark"}
MOTS_DE_TEXTE_LIBRE = ("texte", "sujet", "corps", "message", "detail")
# P3 quinquies (réaudit du 06/12 22 h 30, décision n° 1) : la porte vers .mark ne prend que des identifiants ; un nom de téléphone, de client ou de texte n'y passe jamais.
MOTS_DE_DONNEE_DU_CLIENT = ("telephone", "phone", "tel", "client", "restaurant", "numero", "nom", "allergie")
PARAMETRES_DE_LA_PORTE = ["secours", "connexion", "organization_id", "etablissement_id", "raison", "commande", "quoi", "portail_en_echec"]
LA_PORTE = ("restauration/caisse/envoi_caisse.py", "envoyer_a_mark")  # la seule fonction qui pose la portée « mark » du secours
# (fichier relatif à api/services, fonction) : les seuls envois qui atteignent .mark. Un envoi de plus se décide (Q-N1), il ne s'ajoute pas ici sans décision.
ENVOIS_A_MARK = {
    ("apres_appel/chaine.py", "_signaler"),  # panne : après-appel en échec
    ("apres_appel/taches.py", "nuit_d_une_base"),  # panne : purge de nuit
    ("conservation_appels/purge.py", "conservation_de_nuit"),  # panne : purge de conservation
    ("panne/gardien.py", "_alerter"),  # panne : appel à rappeler
    ("panne/rattrapage.py", "_prevenir_des_appels_perdus"),  # panne : appels perdus
    ("alertes_agent/service.py", "dire_par_mail"),  # alerte qualité de l'agent : .mark seul
    ("alertes_agent/planifie.py", "_prevenir_par_mail"),  # régression de la suite de tests : le réglage ``prevenir`` de l'organisation (aucune donnée de client)
    ("restauration/caisse/envoi_caisse.py", "secours_par_defaut"),  # la porte du secours de la caisse
    ("restauration/caisse/demande_non_reglee.py", "_prevenir_mark_d_une_fin_sans_organisation"),  # fin d'appel sans organisation
    ("restauration/caisse/envoi_a_la_fin.py", "_prevenir_mark_d_une_commande_restee"),  # fin d'appel sans organisation
}


def _nom_appele(appel: ast.Call) -> str | None:
    f = appel.func
    return f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None


def _identifiants(noeud: ast.AST) -> list[str]:
    return [n.id for n in ast.walk(noeud) if isinstance(n, ast.Name)] + [n.attr for n in ast.walk(noeud) if isinstance(n, ast.Attribute)]


def _fonction_de(arbre: ast.AST) -> dict[int, str]:
    """Le nom de la fonction qui contient chaque appel (par identifiant de nœud)."""
    contenant: dict[int, str] = {}
    for f in ast.walk(arbre):
        if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for n in ast.walk(f):
                contenant[id(n)] = f.name  # la plus interne gagne : ``ast.walk`` descend de l'extérieur vers l'intérieur
    return contenant


def controler(source: str, chemin: str) -> list[str]:
    """Les fautes de portée d'un fichier (``chemin`` relatif à ``api/services``, avec des ``/``). Vide : rien à dire."""
    arbre = ast.parse(source)
    contenant = _fonction_de(arbre)
    en_restauration = chemin.startswith("restauration/")
    appeles = {id(c.func) for c in ast.walk(arbre) if isinstance(c, ast.Call)}
    fautes: list[str] = []
    for n in ast.walk(arbre):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == "envoyer_a_mark":
            libres = [a.arg for a in n.args.args + n.args.kwonlyargs if any(m in a.arg for m in MOTS_DE_TEXTE_LIBRE)]
            if libres:
                fautes.append(f"{chemin}: envoyer_a_mark prend un texte libre ({libres})")
            if [a.arg for a in n.args.args + n.args.kwonlyargs] != PARAMETRES_DE_LA_PORTE:
                fautes.append(f"{chemin}: envoyer_a_mark n'a plus les paramètres de la porte ({PARAMETRES_DE_LA_PORTE})")
        if isinstance(n, ast.Constant) and n.value == "tous" and en_restauration:
            fautes.append(f"{chemin}:{n.lineno}: la portée « tous » est interdite en restauration")
        if isinstance(n, ast.ImportFrom) and any(a.name == "notifier" and a.asname for a in n.names):
            fautes.append(f"{chemin}:{n.lineno}: notifier importé sous un alias")
        if isinstance(n, (ast.Name, ast.Attribute)) and (getattr(n, "id", None) == "notifier" or getattr(n, "attr", None) == "notifier") and id(n) not in appeles:
            fautes.append(f"{chemin}:{n.lineno}: notifier n'est appelé que directement (ni passé en valeur, ni partial, ni alias)")
        if not isinstance(n, ast.Call):
            continue
        nom = _nom_appele(n)
        ou = f"{chemin}:{n.lineno}"
        ici = (chemin, contenant.get(id(n), ""))
        if nom == "getattr" and any(isinstance(a, ast.Constant) and a.value == "notifier" for a in n.args):
            fautes.append(f"{ou}: notifier n'est appelé que directement (getattr)")
        if isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name) and n.func.value.id == "_PORTEE_DU_SECOURS" and n.func.attr in ("set", "reset") and ici[1] != "portee_du_secours":
            fautes.append(f"{ou}: _PORTEE_DU_SECOURS ne se pose que dans portee_du_secours")
        if nom == "notifier":
            portee = next((k.value for k in n.keywords if k.arg == "portee"), None)
            if portee is None:
                fautes.append(f"{ou}: notifier sans portée écrite")
            elif not (isinstance(portee, ast.Constant) and portee.value in PORTEES):
                fautes.append(f"{ou}: la portée de notifier n'est pas un littéral (constante, variable ou calcul)")
            elif portee.value in ("mark", "tous") and (chemin, contenant.get(id(n), "")) not in ENVOIS_A_MARK:
                fautes.append(f"{ou}: un envoi à .mark hors de la liste fermée ({contenant.get(id(n), '')})")
        elif nom == "envoyer_a_mark":
            texte_libre = [i for a in list(n.args) + [k.value for k in n.keywords] for i in _identifiants(a) if any(m in i.lower() for m in MOTS_DE_TEXTE_LIBRE)]
            if texte_libre:
                fautes.append(f"{ou}: envoyer_a_mark reçoit un texte libre ({texte_libre})")
            # la porte : sept arguments (le dernier, ``quoi``, ne va qu'au journal), aucun mot-clé de texte, aucun nom de donnée du client dans les six premiers
            donnees = [i for a in list(n.args[:6]) + [k.value for k in n.keywords if k.arg != "quoi"] for i in _identifiants(a) if any(m in i.lower() for m in MOTS_DE_DONNEE_DU_CLIENT)]
            donnees += [k.arg for k in n.keywords if k.arg and k.arg not in ("quoi", "portail_en_echec")]
            if donnees or len(n.args) + len([k for k in n.keywords if k.arg == "quoi"]) != 7:
                fautes.append(f"{ou}: envoyer_a_mark reçoit autre chose que des identifiants ({donnees or 'nombre d arguments'})")
        elif nom == "portee_du_secours":
            if not (len(n.args) == 1 and not n.keywords and isinstance(n.args[0], ast.Constant) and n.args[0].value in PORTEES_DU_SECOURS):
                fautes.append(f"{ou}: portee_du_secours ne prend qu'un littéral « organisation » ou « mark »")
            elif n.args[0].value == "mark" and ici != LA_PORTE:
                fautes.append(f"{ou}: la portée « mark » du secours est posée hors de envoyer_a_mark ({ici[1]})")
    return fautes


CAS_DE_L_AUDIT = {
    "sans_portee": ("restauration/caisse/x.py", "async def f(org, sujet, texte):\n    await notifier(org, sujet, texte)\n", "sans portée"),
    "texte_imbrique_a_mark": ("panne/x.py", "async def f(org, sujet):\n    await notifier(org, sujet, texte(), portee=\"mark\")\n", "hors de la liste fermée"),
    "portee_par_une_constante": ("panne/x.py", "PORTEE = \"mark\"\n\nasync def f(org, sujet, texte):\n    await notifier(org, sujet, texte, portee=PORTEE)\n", "n'est pas un littéral"),
    "texte_du_restaurant_a_mark": ("restauration/caisse/x.py", "async def f(secours, org, sujet, texte_du_restaurant, quoi):\n    await envoyer_a_mark(secours, org, sujet, texte_du_restaurant, quoi)\n", "texte libre"),
    "tous_dans_le_secours": ("restauration/caisse/envoi_caisse.py", "def f():\n    with portee_du_secours(True):\n        pass\n", "portee_du_secours ne prend qu'un littéral"),
}


@pytest.mark.parametrize("cas", list(CAS_DE_L_AUDIT))
def test_le_controleur_voit_les_cinq_cas_de_l_audit(cas):
    chemin, source, mot = CAS_DE_L_AUDIT[cas]
    fautes = controler(source, chemin)
    assert any(mot in f for f in fautes), (cas, fautes)


def test_la_branche_tous_du_secours_est_vue_en_restauration():
    """L'ancienne ligne ``_PORTEE_DU_SECOURS.set(("tous" if au_restaurant else "mark") if panne_de_mark else "organisation")`` : « tous » en restauration."""
    source = "def f(au_restaurant, panne_de_mark):\n    return (\"tous\" if au_restaurant else \"mark\") if panne_de_mark else \"organisation\"\n"
    assert any("interdite en restauration" in f for f in controler(source, "restauration/caisse/envoi_caisse.py"))


def test_le_controleur_laisse_passer_un_code_juste():
    source = (
        "async def _signaler(org, sujet, texte, court):\n"
        "    await notifier(org, sujet, texte, portee=\"organisation\")\n"
        "    await notifier(org, court, court, portee=\"mark\")\n"
        "def g():\n    with portee_du_secours(\"organisation\"):\n        pass\n"  # P3 quinquies (décision n° 1 du réaudit du 06/12) : « mark » ne se pose plus que dans envoyer_a_mark
        "async def h(secours, c, org, site, type_de_panne, commande, quoi):\n    await envoyer_a_mark(secours, c, org, site, type_de_panne, commande, quoi)\n"
    )
    assert controler(source, "apres_appel/chaine.py") == []


def test_notifier_n_a_plus_de_valeur_par_defaut():
    """Q-N1 : « puis plus de valeur par défaut de ``portee`` » : chaque appel dit sa portée."""
    parametre = inspect.signature(notification.notifier).parameters["portee"]
    assert parametre.default is inspect.Parameter.empty, parametre


def test_inventaire_de_tout_api_services():
    fautes: list[str] = []
    vus_a_mark: set[tuple[str, str]] = set()
    for fichier in sorted(RACINE.rglob("*.py")):
        chemin = fichier.relative_to(RACINE).as_posix()
        source = fichier.read_text(encoding="utf-8")
        if "notifier" not in source and "envoyer_a_mark" not in source and "portee_du_secours" not in source and '"tous"' not in source:
            continue
        fautes += controler(source, chemin)
        arbre = ast.parse(source)
        contenant = _fonction_de(arbre)
        for n in ast.walk(arbre):
            if isinstance(n, ast.Call) and _nom_appele(n) == "notifier":
                portee = next((k.value for k in n.keywords if k.arg == "portee"), None)
                if isinstance(portee, ast.Constant) and portee.value in ("mark", "tous"):
                    vus_a_mark.add((chemin, contenant.get(id(n), "")))
    assert not fautes, "\n".join(fautes)
    assert vus_a_mark == ENVOIS_A_MARK, (sorted(vus_a_mark ^ ENVOIS_A_MARK))  # la liste fermée dit vrai : ni un envoi de plus, ni une ligne morte
