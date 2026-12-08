"""[.mark] Une seule voix, lot E : le souffle lit la parole avant de souffler (E6, E9, E11, E12).

Plan : Labo-agent-vocal/plans/une-seule-voix/lot-e/2026-12-08-plan-lot-e-lecture-sure.md. Cas recopiés de ``lot-e/essais/``.
Rouges sur ``6dcb55c2a`` : ``_plats``, ``_garder`` et ``_lu_au_tour`` lisent encore chaque nom comme dit ; ``_garder`` n'existe pas.
E6, E9 et E12 : sans base (source fausse, ``chercher_l_article`` et ``question_ouverte`` remplacés) ; E11 : la vraie route, base Casa.
"""

from __future__ import annotations

import re
import time
from types import SimpleNamespace

import pytest

from api.tests.mark.une_seule_voix.test_lot_b_souffle_et_fin_d_appel import _partie_en_livraison, _source_et_regles

NOMS = {"regina": "Regina", "reine": "Regina", "calzone": "Calzone", "4 fromages": "4 Fromages", "margherita": "Margherita", "tiramisu": "Tiramisu", "coca": "Coca"}


class FauxClient:
    """Une source pessimiste : ``RETENU`` dès qu'UN SEUL nom de la carte figure dans le texte (comme une recherche floue généreuse)."""

    modes = ("livraison",)

    async def chercher(self, texte):
        bas = texte.lower()
        vus = {v for k, v in NOMS.items() if re.search(rf"(?<!\w){re.escape(k)}s?(?!\w)", bas)}
        if len(vus) == 1:
            return {"statut": "RETENU", "retenu": vus.pop()}
        return {"statut": "AMBIGU" if vus else "INTROUVABLE", "retenu": None}

    async def article(self, nom, mode):
        return {"nom": nom}

    def signalement_d_allergie(self, phrase):
        return None


@pytest.fixture
def recherche_fausse(monkeypatch):
    from api.services.commande.moteur import articles

    async def chercher_l_article(source, texte, regles):
        t = await source.chercher(texte)
        return SimpleNamespace(statut=t["statut"], faits={"retenu": t["retenu"]})

    monkeypatch.setattr(articles, "chercher_l_article", chercher_l_article)
    monkeypatch.setattr(articles, "question_ouverte", lambda article, ligne: None)


CAS_PLATS = [
("deux regina et un coca",["2 × Regina","1 × Coca"]),
("je veux plus de margherita",[]),
("une 4 fromages non pardon une reine",["1 × Regina"]),
("deux regina, finalement trois",["3 × Regina"]),
("deux regina non pardon trois",["3 × Regina"]),
("une calzone, finalement une regina",["1 × Regina"]),
("une calzone, finalement une regina aussi",["1 × Calzone","1 × Regina"]),
("pas de calzone, une regina",["1 × Regina"]),
("une regina mais pas de calzone",["1 × Regina"]),
("une regina et une calzone, pas de calzone finalement",["1 × Regina"]),
("peut-être une regina",["peut-être 1 × Regina"]),
("vous avez des calzone ?",[]),
("est-ce que la regina a des olives",[]),
("une regina ou une calzone",["hésite : 1 × Regina ou 1 × Calzone"]),
("une regina ou plutôt une calzone",["1 × Calzone"]),
("une regina plus une calzone",["1 × Regina","1 × Calzone"]),
("non, deux regina",["2 × Regina"]),
("pas de problème, une regina",["1 × Regina"]),
("enlevez la regina",[]),
("deux regina en livraison au 12 rue de la République à Senlis",["2 × Regina"]),
("une regina pas trop cuite",["1 × Regina"]),
("3 tiramisu, une regina",["3 × Tiramisu","1 × Regina"]),
("je crois deux regina",["peut-être 2 × Regina"]),
]


@pytest.mark.parametrize("phrase, attendu", CAS_PLATS)
async def test_e9_plats(recherche_fausse, phrase, attendu):
    from api.services.commande import souffle

    assert await souffle._plats(FauxClient(), None, phrase, "livraison") == attendu


# --------------------------------------------------------------------------- E6 : ville et numéro, étiquetés d'après leur ``entendu``

CAS_VILLES = [
    ("Senlis, non pardon Chantilly", [("Senlis", "Senlis"), ("Chantilly", "Chantilly")], "Chantilly"),
    ("vous livrez à Senlis ?", [("Senlis", "Senlis")], None),
    ("je crois que c'est Senlis", [("Senlis", "Senlis")], "Senlis (à confirmer)"),
    ("pas Senlis, Chantilly", [("Senlis", "Senlis"), ("Chantilly", "Chantilly")], "Chantilly"),
    ("à Senlis", [("Senlis", "senlis")], "Senlis"),
]


@pytest.mark.parametrize("phrase, traces, attendu", CAS_VILLES)
async def test_e6_garder_ville(recherche_fausse, phrase, traces, attendu):
    from api.services.commande.souffle import souffler

    fiche = {"communes_verifiees": [{"tour": 1, "statut": "sure", "commune_retenue": {"nom": v}, "entendu": e} for v, e in traces]}
    ligne = await souffler(FauxClient(), None, phrase, fiche, 1)
    assert (ligne.split(" : ", 1)[1] if ligne else None) == attendu, ligne


async def test_e6_garder_numero_corrige(recherche_fausse):
    from api.services.commande.souffle import souffler
    from api.services.mots_dits import numero_en_lettres

    fiche = {
        "nombres_lus": [
            {"tour": 1, "type": "telephone", "ecrit": "0612345678", "entendu": "06 12 34 56 78"},
            {"tour": 1, "type": "telephone", "ecrit": "0698765432", "entendu": "06 98 76 54 32"},
        ]
    }
    ligne = await souffler(FauxClient(), None, "06 12 34 56 78 non pardon 06 98 76 54 32", fiche, 1)
    assert ligne and numero_en_lettres("0698765432") in ligne and numero_en_lettres("0612345678") not in ligne, ligne


# --------------------------------------------------------------------------- E11 : la vraie route (R1), base Casa

async def _souffle_lu(partie, phrase: str, traces: list[tuple[str, str]] | None = None, tour: int = 99) -> str | None:
    """Comme ``_souffle`` du lot B, avec l'``entendu`` de chaque ville dans la trace (celle que la lecture de l'appelant consigne)."""
    from api.services.commande.souffle import souffler

    source, regles = _source_et_regles(partie)
    fiche = dict(partie.e.p)
    if traces:
        fiche["communes_verifiees"] = [{"tour": tour, "statut": "sure", "commune_retenue": {"nom": v}, "entendu": e} for v, e in traces]
    return await souffler(source, regles, phrase, fiche, tour)


async def test_e11_souffle_casa(monkeypatch, faire_monde):
    partie = await _partie_en_livraison(monkeypatch, faire_monde)
    ligne = await _souffle_lu(partie, "deux regina, finalement trois")
    assert ligne and "3 × Regina" in ligne and "2 × " not in ligne, ligne
    ligne = await _souffle_lu(partie, "pas de tiramisu, une margherita")
    assert ligne and "Margherita" in ligne and "Tiramisu" not in ligne, ligne
    assert await _souffle_lu(partie, "vous avez des regina ?") is None
    ligne = await _souffle_lu(partie, "Senlis, non pardon Chantilly", [("Senlis", "Senlis"), ("Chantilly", "Chantilly")])
    assert ligne and "Chantilly" in ligne and "Senlis" not in ligne, ligne
    ligne = await _souffle_lu(partie, "je suis pas allergique au gluten mais au lait")
    assert ligne and "allergie possible : lait" in ligne and "gluten" not in ligne, ligne


# --------------------------------------------------------------------------- E12 : la vitesse

async def test_e12_vitesse(recherche_fausse):
    from api.services.commande import souffle
    from api.services.restauration.carte_et_allergenes.signalements import signalement_d_allergie

    source = FauxClient()
    durees = []
    for i in range(300):
        phrase = (
            "bonsoir alors je voudrais deux regina, finalement trois, et peut-être une calzone mais pas de tiramisu, "
            f"je suis pas allergique au gluten mais au lait, en livraison à Senlis numéro {i}"
        )
        debut = time.perf_counter()
        await souffle._plats(source, None, phrase, "livraison")
        signalement_d_allergie(phrase)
        souffle._garder(phrase, [("Senlis", "Senlis"), (f"06{i:08d}", f"numéro {i}")])
        durees.append((time.perf_counter() - debut) * 1000)
    durees.sort()
    p90 = durees[int(len(durees) * 0.9)]
    print(f"E12 p90={p90:.2f} ms max={durees[-1]:.2f} ms")
    assert p90 < 3, f"90e centile {p90:.2f} ms"
