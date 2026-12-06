"""[.mark] Tranche des correctifs A, T77 : plus aucune lecture d'un SMS hors de la porte (``envois.envoyer_et_dire_pourquoi``).

Avant : ``SourceClasseur.envoyer`` lisait l'interrupteur (``envoi_actif``) hors de la porte (une panne de base cassait le tour) ; ``SourceReservation.apres_le_geste``
lisait le téléphone de la réservation hors de la porte, et le flux du portail avant le SMS (une erreur du flux coupait le SMS).
Trois preuves : l'inventaire (qui lit l'interrupteur, qui lit le téléphone de la réservation, qui appelle la porte), la panne forcée de chaque lecture, la même
réservation qu'avant (même SMS, même clé).
"""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from api.services.restauration.appel_et_memoire import flux
from api.services.restauration.appel_et_memoire.appel import Lieu
from api.services.restauration.envois_et_sms import envois
from api.services.restauration.envois_et_sms import sms_restauration as sms_resto
from api.services.restauration.envois_et_sms.sms_restauration import Envoi
from api.services.restauration.source_commande import SourceClasseur
from api.services.restauration.source_reservation import SourceReservation

RACINE = Path(__file__).resolve().parents[3]  # api/
MOBILE = "+33612345678"
PORTES_APPELANTES = {
    # les seuls fichiers qui appellent la porte d'envoi (hors tests) : la porte, la commande demandée, la réservation, la fin de l'appel et l'heure changée
    "services/restauration/envois_et_sms/envois.py", "services/restauration/source_commande.py", "services/restauration/source_reservation.py",
    "services/restauration/caisse/envoi_a_la_fin.py", "services/restauration/caisse/heure_caisse.py",
}


def _fichiers() -> list[Path]:
    return [p for p in RACINE.rglob("*.py") if "tests" not in p.relative_to(RACINE).parts and "__pycache__" not in p.parts and ".venv" not in p.parts]


def _nom(n: ast.Call) -> str:
    f = n.func
    return f.attr if isinstance(f, ast.Attribute) else f.id if isinstance(f, ast.Name) else ""


def _appels(nom: str) -> dict[str, list[str]]:
    """Fichier -> fonctions qui contiennent un appel de ``nom`` (chaîne des fonctions englobantes)."""
    sortie: dict[str, list[str]] = {}

    def visiter(noeud: ast.AST, pile: tuple[str, ...], fichier: str) -> None:
        for e in ast.iter_child_nodes(noeud):
            suite = pile + (e.name,) if isinstance(e, (ast.FunctionDef, ast.AsyncFunctionDef)) else pile
            if isinstance(e, ast.Call) and _nom(e) == nom:
                sortie.setdefault(fichier, []).append("/".join(pile))
            visiter(e, suite, fichier)

    for p in _fichiers():
        visiter(ast.parse(p.read_text(encoding="utf-8")), (), p.relative_to(RACINE).as_posix())
    return sortie


def test_inventaire_l_interrupteur_d_un_envoi_ne_se_lit_que_dans_la_porte():
    assert set(_appels("envoi_actif")) == {"services/restauration/envois_et_sms/envois.py"}, _appels("envoi_actif")


def test_inventaire_le_telephone_de_la_reservation_ne_se_lit_que_dans_un_composeur():
    appels = _appels("telephone_de_la_reservation")
    assert appels, "la lecture du téléphone de la réservation a disparu : le test d'inventaire doit être revu"
    hors = {f: [c for c in chaines if chaines and c.split("/")[-1] != "composer"] for f, chaines in appels.items()}
    assert {f: v for f, v in hors.items() if v} == {}, f"lu hors du composeur donné à la porte : {hors}"


def test_inventaire_la_porte_n_est_appelee_que_par_les_fichiers_connus():
    appelants = set(_appels("envoyer_et_dire_pourquoi")) | set(_appels("envoyer_apres"))
    assert appelants <= PORTES_APPELANTES, sorted(appelants - PORTES_APPELANTES)


async def test_un_envoi_eteint_se_dit_eteint(monkeypatch):
    async def eteint(*_):
        return None

    monkeypatch.setattr(envois.liaison_db, "envoi_actif", eteint)
    assert await envois.envoyer_et_dire_pourquoi(None, 7, 1, "carte", MOBILE, {}, "cle") is Envoi.ETEINT


async def test_une_panne_de_l_interrupteur_ne_casse_pas_le_message_demande(monkeypatch):
    async def en_panne(*_):
        raise ConnectionError("base coupée")

    monkeypatch.setattr(envois.liaison_db, "envoi_actif", en_panne)
    r = await SourceClasseur(None, Lieu("base", 1, 1), nom_prise="test").envoyer("carte", MOBILE, "cle", 7)
    assert (r.statut, r.faits) == ("INDISPONIBLE", {"envoye": False, "panne": True})


@pytest.fixture
def envoyes(monkeypatch):
    liste: list[tuple] = []

    async def actif(*_):
        return {"texte": "Votre réservation {{prenom}} {{quand}}"}

    async def faux(organisation_id, destinataire, modele, fiche, cle_unique):
        liste.append((organisation_id, destinataire, modele, fiche, cle_unique))
        return Envoi.PARTI

    monkeypatch.setattr(envois.liaison_db, "envoi_actif", actif)
    monkeypatch.setattr(sms_resto, "envoyer_un_sms", faux)
    return liste


CTX = SimpleNamespace(organization_id=7)
CREEE = SimpleNamespace(faits={"numero": "00000000-0000-0000-0000-000000000001", "prenom": "Karim", "quand_dit": "demain 20 h", "personnes": 4, "debut": "2026-12-02T20:00", "statut": "confirmee"})


def _source(monkeypatch, telephone):
    async def lire(*_):
        if isinstance(telephone, Exception):
            raise telephone
        return telephone

    async def emettre(*_a, **_k):
        return None

    monkeypatch.setattr("api.services.restauration.source_reservation.telephone_de_la_reservation", lire)
    monkeypatch.setattr(flux, "emettre", emettre)
    return SourceReservation(None, Lieu("base", 1, 1))


async def test_la_reservation_envoie_le_meme_sms_qu_avant(monkeypatch, envoyes):
    await _source(monkeypatch, MOBILE).apres_le_geste("reserver", CREEE, CTX)
    await envois.attendre_les_envois()  # D2-37 : l'envoi de la réservation part en tâche à part
    assert envoyes == [(7, MOBILE, "Votre réservation {{prenom}} {{quand}}", {"prenom": "Karim", "quand": "demain 20 h", "personnes": 4},
                        "reservation_enregistree:1:00000000-0000-0000-0000-000000000001:2026-12-02T20:00:4:confirmee")], envoyes


async def test_une_panne_de_lecture_du_telephone_ne_leve_pas(monkeypatch, envoyes):
    await _source(monkeypatch, ConnectionError("base coupée")).apres_le_geste("reserver", CREEE, CTX)  # ne lève pas ; la réservation reste enregistrée
    assert envoyes == []


async def test_une_erreur_du_flux_ne_coupe_pas_le_sms(monkeypatch, envoyes):
    source = _source(monkeypatch, MOBILE)

    async def casse(*_a, **_k):
        raise flux.EvenementRefuse("refusé")

    monkeypatch.setattr(flux, "emettre", casse)
    await source.apres_le_geste("reserver", CREEE, CTX)
    await envois.attendre_les_envois()  # D2-37
    assert len(envoyes) == 1
