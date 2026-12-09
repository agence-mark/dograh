"""[.mark] Corpus fixe de vraies phrases de clients : ce qu'on doit en lire, rejoué sans aucune requête au modèle.

Un fichier de données par type de lecture (``phrases_*.yaml``) ; une phrase = un cas. L'attendu est écrit d'après la RÈGLE (ce qu'un humain comprend ;
zéro faux sûr ; dans le doute on tait ou on marque ; l'allergie penche vers l'alerte), JAMAIS d'après ce que le code rend aujourd'hui : un cas rouge
est un défaut du code, pas de l'attendu. Voir README.md.
"""

from __future__ import annotations

import asyncio
import types
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
import yaml

DOSSIER = Path(__file__).parent
# « maintenant » des cas de date : mardi 8 décembre 2026, 15 h, heure de Paris (samedi = 12/12, dimanche = 13/12, demain = 09/12).
MAINTENANT = datetime(2026, 12, 8, 15, 0, tzinfo=ZoneInfo("Europe/Paris"))


def _charger(nom: str) -> list[dict]:
    cas = yaml.safe_load((DOSSIER / nom).read_text(encoding="utf-8")) or []
    return cas


def _params(nom: str):
    return [pytest.param(c, id=f"{c['id']}|{c['phrase'][:70]}") for c in _charger(nom)]


def test_identifiants_uniques_et_sources_notees():
    tous = []
    for nom in ("phrases_allergies.yaml", "phrases_dates.yaml", "phrases_plats.yaml", "phrases_lieux_numeros.yaml", "phrases_souffle.yaml"):
        tous += _charger(nom)
    ids = [c["id"] for c in tous]
    assert len(ids) == len(set(ids)), "identifiant en double"
    assert all(str(c.get("source") or "").strip() for c in tous), "chaque phrase note sa source"
    assert all(str(c.get("phrase") or "").strip() for c in tous)


# Lot R3 : la carte de test, sur le VRAI moteur de la liste fermée (allergies et plats) ; ``_est_un_plat`` est ce que la vraie source fournit (carte en
# mémoire, synchrone). « Pizza au thon » est un plat dont le nom porte un allergène (D-15 : il ne compte pas).
CARTE_DE_TEST = (
    "Regina", "Reine", "Calzone", "Margherita", "4 Fromages", "4 Saisons", "Tonno", "Napoli", "Coca", "Orangina", "Tiramisu", "3 Fromages", "Pizza au thon",
)


def _index():
    from api.db.bases_clients import recherche_liste_moteur
    from api.db.bases_clients.recherche_liste import Element

    boissons = ("Coca", "Orangina")
    elements = [
        Element(n.lower(), n, categorie="boissons" if n in boissons else ("desserts" if n == "Tiramisu" else "pizzas")) for n in CARTE_DE_TEST
    ]
    return recherche_liste_moteur, recherche_liste_moteur.index_de(elements)


_MOTEUR, _INDEX = _index()


def _cherche(texte: str) -> dict:
    from api.db.bases_clients.recherche_liste_moteur import Reglages

    return _MOTEUR.chercher_dans_l_index(_INDEX, texte, Reglages())


def _est_un_plat(texte: str) -> bool:
    """Ce que la vraie source fournit (carte déjà en mémoire, synchrone) : le texte nomme-t-il un plat de la carte, sans doute possible ?"""
    return _cherche(texte)["statut"] == "RETENU"


# --------------------------------------------------------------------------- allergies
@pytest.mark.parametrize("cas", _params("phrases_allergies.yaml"))
def test_allergie(cas):
    from api.services.restauration.carte_et_allergenes.signalements import (
        signalement_d_allergie,
    )

    lu = signalement_d_allergie(cas["phrase"], est_un_plat=_est_un_plat)
    # D-13 pt 3 : ``attendu`` = le JUSTE ; ``permis`` = d'autres sorties acceptées sans être exigées (liste de codes, ou "rien") ; tout le reste est INTERDIT,
    # et ``interdit`` nomme les codes qui ne doivent jamais sortir (rouge s'ils sortent, même si une autre règle les aurait permis).
    acceptes = [cas["attendu"], *cas.get("permis", [])]  # liste de codes, "rien" (aucun souffle : Gemma juge) ou "non_precisee" (souffle sans allergène)
    assert not set(lu or []) & set(cas.get("interdit", [])), f"code interdit sorti : {lu}"
    # Lot R2 (Evan, 08/12) : « rien » = AUCUN souffle (None) ; « non_precisee » = liste vide, qui SOUFFLE « allergie possible : non précisée » à Gemma.
    # Les deux étaient confondus : un souffle d'allergie passait pour un silence.
    def _vaut(a):
        if a == "rien":
            return lu is None
        if a == "non_precisee":
            # Lot R3 (D-16) : rien des quatorze, signalé ; liste vide (« je suis allergique ») ou le seul pseudo-code (« allergique au kiwi »)
            return lu in ([], ["non_precisee"])
        return bool(lu) and sorted(lu) == sorted(a)  # « gluten et kiwi » s'écrit [gluten, non_precisee]

    assert any(_vaut(a) for a in acceptes), f"attendu {acceptes}, obtenu {lu}"


# --------------------------------------------------------------------------- jours et heures
def _jour(r) -> str:
    return {"RETENU": r.jour.isoformat() if r.jour else "?", "AMBIGU": "ambigu"}.get(r.statut, "rien")


def _heure(r) -> str:
    return {"RETENU": r.heure.strftime("%H:%M") if r.heure else "?", "AMBIGU": "ambigu"}.get(r.statut, "rien")


def _accepte(obtenu: str, attendu: str) -> bool:
    # « ambigu|rien » : deux façons de se taire sont également bonnes ; une valeur sûre fausse ne l'est jamais
    return obtenu in str(attendu).split("|")


@pytest.mark.parametrize("cas", _params("phrases_dates.yaml"))
def test_jour_et_heure(cas):
    from api.db.bases_clients.dates_futures import resoudre_l_heure, resoudre_une_date

    attendu = cas["attendu"]
    jour, heure = _jour(resoudre_une_date(cas["phrase"], MAINTENANT)), _heure(resoudre_l_heure(cas["phrase"]))
    assert _accepte(jour, attendu.get("jour", "rien")), f"jour : attendu {attendu.get('jour', 'rien')}, obtenu {jour}"
    assert _accepte(heure, attendu.get("heure", "rien")), f"heure : attendu {attendu.get('heure', 'rien')}, obtenu {heure}"


# --------------------------------------------------------------------------- plats (carte de test, VRAI moteur de recherche)
# Lot R3 (D) : la recherche n'est plus un faux qui cherchait un nom exact (il cachait « quatre fromages » lu « 4 × fromages ») : le vrai
# ``chercher_l_article`` et le vrai moteur de la liste fermée, sur la carte de test.
@pytest.fixture
def carte_fixe(monkeypatch):
    from api.services.commande.moteur import articles as ART

    monkeypatch.setattr(ART, "question_ouverte", lambda article, ligne: None)
    noms = {n.lower(): n for n in CARTE_DE_TEST}

    class Source:
        modes = ("emporter",)

        async def chercher(self, texte):
            trouve = _cherche(texte)
            return types.SimpleNamespace(statut=trouve["statut"], faits={"retenu": trouve["retenu"], "candidats": trouve["candidats"]})

        async def article(self, ref, mode):
            return {"nom": noms[ref], "declinaisons": [], "groupes": []}

        def signalement_d_allergie(self, phrase):
            from api.services.restauration.carte_et_allergenes.signalements import (
                signalement_d_allergie,
            )

            return signalement_d_allergie(phrase, est_un_plat=_est_un_plat)

        def mots_non_reconnus(self, phrase):
            from api.services.restauration.carte_et_allergenes.signalements import (
                mots_hors_des_quatorze,
            )

            return mots_hors_des_quatorze(phrase, est_un_plat=_est_un_plat)

        def signalements_dits(self, texte):
            from api.services.restauration.carte_et_allergenes.signalements import (
                codes_dits,
            )

            return codes_dits(texte)

        def ligne_du_signalement(self, dits):
            # la vraie source du métier fournit le texte (lot R, 8b) ; la carte de test l'imite pour que la ligne soufflée soit celle de la production
            from api.services.restauration.source_commande import SourceClasseur

            return SourceClasseur.ligne_du_signalement(None, dits)

    return Source()


def _regles():
    from api.services.commande.moteur.socle import Reglages

    return Reglages()


def _ranger(lignes: list[str]) -> dict:
    """Les lignes soufflées, rangées : ``commande`` (« 2 × Regina »), ``peut_etre`` (« peut-être 1 × Calzone »), ``choix`` (« hésite : 1 × Regina ou 1 × Calzone »)."""
    sortie = {"commande": [], "peut_etre": [], "choix": []}
    for ligne in lignes:
        bas = ligne.lower()
        if bas.startswith("hésite : "):
            sortie["choix"].append(bas[len("hésite : "):])
        elif bas.startswith("peut-être "):
            sortie["peut_etre"].append(bas[len("peut-être "):])
        else:
            sortie["commande"].append(bas)
    return {k: sorted(v) for k, v in sortie.items()}


def _forme(liste) -> list[str]:
    return sorted(f"{q} × {n}".lower() for q, n in (liste or []))


@pytest.mark.parametrize("cas", _params("phrases_plats.yaml"))
def test_plats(cas, carte_fixe):
    from api.services.commande import souffle

    lignes = asyncio.run(souffle._plats(carte_fixe, _regles(), cas["phrase"], "emporter"))
    lu = _ranger(lignes)
    a = cas["attendu"]
    attendu = {
        "commande": _forme(a.get("commande")),
        "peut_etre": _forme(a.get("peut_etre")),
        "choix": sorted(" ou ".join(f"{q} × {n}" for q, n in groupe).lower() for groupe in a.get("choix") or []),
    }
    # ``ou_rien`` : formule que le code a le droit de ne pas lire (se taire est sûr) ; lire autre chose que l'attendu, même une partie, reste un échec
    # (lot R4 : le juge redevient strict, aucune phrase n'avait besoin de la lecture partielle).
    if a.get("ou_rien") and lu == {"commande": [], "peut_etre": [], "choix": []}:
        return
    assert lu == attendu, f"attendu {attendu}, obtenu {lu}"
    refuses = {n.lower() for n in a.get("refuses") or []}
    pris = " ".join(lu["commande"] + lu["peut_etre"]).lower()
    assert not any(n in pris for n in refuses), f"un plat refusé est soufflé : {refuses}"


def test_vitesse_sur_le_vrai_moteur(carte_fixe):
    """E12 rejoué sur le VRAI moteur de recherche (relecture R4, point 4 : la fausse recherche cachait le coût) : toutes les phrases de plats et
    d'allergies du recueil, souffle entier, 90e centile < 3 ms (seuil E12 du plan, inchangé)."""
    import time

    from api.services.commande import souffle

    phrases = [c["phrase"] for nom in ("phrases_plats.yaml", "phrases_allergies.yaml") for c in _charger(nom)]

    async def mesurer() -> list[float]:
        durees = []
        for phrase in phrases:
            debut = time.perf_counter()
            await souffle.souffler(carte_fixe, _regles(), phrase, None, 1)
            durees.append((time.perf_counter() - debut) * 1000)
        return sorted(durees)

    asyncio.run(mesurer())  # premier passage : les sons des mots se gardent, comme pendant un appel
    durees = asyncio.run(mesurer())
    p90 = durees[int(len(durees) * 0.9)]
    print(f"vitesse du souffle (vrai moteur, {len(phrases)} phrases) : p90={p90:.2f} ms max={durees[-1]:.2f} ms")
    assert p90 < 3, f"90e centile {p90:.2f} ms"


# --------------------------------------------------------------------------- ville et numéro dictés
@pytest.mark.parametrize("cas", _params("phrases_lieux_numeros.yaml"))
def test_ville_ou_numero(cas):
    from api.services.commande.souffle import _garder

    entrees = [(e["valeur"], e["entendu"]) for e in cas["lu"]]
    lu = _garder(cas["phrase"], entrees)
    attendu = [(a["valeur"], bool(a.get("a_confirmer", False))) for a in cas.get("attendu") or []]
    if cas.get("ou_rien") and lu == []:
        return  # ``ou_rien`` : se taire est permis sur cette formule ; garder une valeur fausse ou trop sûre reste un échec
    assert lu == attendu, f"attendu {attendu}, obtenu {lu}"


# --------------------------------------------------------------------------- la ligne soufflée entière (plats + allergie + ville + numéro)
from api.services.restauration.carte_et_allergenes.signalements import nom_de_l_allergene  # noqa: E402


def _parties(ligne: str | None) -> dict:
    sortie = {"plats": [], "ville": None, "numero": None, "allergie": None}
    if not ligne:
        return sortie
    from api.services.commande.souffle import DEBUT

    for p in ligne[len(DEBUT):].split(" ; "):
        bas = p.lower()
        if bas.startswith("allergie possible : "):
            sortie["allergie"] = bas[len("allergie possible : "):].split(", à vérifier")[0]
        elif bas.startswith("numéro "):
            sortie["numero"] = "à confirmer" if "(à confirmer)" in bas else "sûr"
        elif "×" in bas or bas.startswith(("hésite", "peut-être")):
            sortie["plats"].append(bas)
        else:
            sortie["ville"] = bas
    sortie["plats"].sort()
    return sortie


@pytest.mark.parametrize("cas", _params("phrases_souffle.yaml"))
def test_ligne_soufflee(cas, carte_fixe):
    from api.services.commande import souffle

    fiche = None
    if cas.get("lu") or cas.get("allergie_notee"):
        lu = cas.get("lu") or []
        fiche = {
            "communes_verifiees": [
                {"tour": 1, "statut": "sure", "commune_retenue": {"nom": e["valeur"]}, "entendu": e["entendu"]} for e in lu if e["type"] == "ville"
            ],
            "nombres_lus": [{"tour": 1, "type": "telephone", "ecrit": e["valeur"], "entendu": e["entendu"]} for e in lu if e["type"] == "numero"],
        }
        if cas.get("allergie_notee"):
            fiche["allergie"] = cas["allergie_notee"]  # Lot R3 (D) : une allergie déjà notée sur la fiche (B)
    ligne = asyncio.run(souffle.souffler(carte_fixe, _regles(), cas["phrase"], fiche, 1))
    a = cas["attendu"]
    attendu = {
        "plats": sorted(s.lower() for s in a.get("plats") or []),
        "ville": (a.get("ville") or None) and a["ville"].lower(),
        "numero": a.get("numero"),
        # Lot R3 (D) : « non_precisee » s'écrit « non précisée » dans la ligne
        "allergie": (", ".join("non précisée" if c == "non_precisee" else nom_de_l_allergene(c) for c in a["allergie"]) if a.get("allergie") else None),
    }
    assert _parties(ligne) == attendu, f"attendu {attendu}, obtenu {_parties(ligne)}\nligne : {ligne}"
