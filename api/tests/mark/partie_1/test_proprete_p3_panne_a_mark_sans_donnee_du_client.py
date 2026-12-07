"""[.mark] Lot propreté P3 (note de Pierre du 04/12 § 2a ; Q-N1 : pannes de notre infrastructure aux deux ; décision d'Evan du 05/12, « R-EV2, R-EV3… dans le lot propreté »).

Une panne de .mark partait à .mark avec LE MÊME texte qu'au restaurant : téléphone du client, allergie, total, lignes. Le restaurant en a besoin (il rappelle son client) ; .mark non.
Attendu : le restaurant garde le courriel complet ; .mark reçoit seulement le type de panne, le restaurant, le numéro de commande et « Détail au portail ».

Exemple : Client « Léa », 0612345678, allergique à l'arachide / la caisse ne répond pas : le restaurant lit la fiche complète ; .mark lit
« Panne : caisse muette. Restaurant : <nom du site>. Commande L12. Détail au portail. ».

| Test | Ce qu'il prouve |
|---|---|
| ``test_aucun_envoi_a_mark_ne_porte_une_donnee_du_client`` | sept chemins d'alerte « panne » : aucun envoi à .mark (``tous`` ou ``mark``) ne porte téléphone, allergie, nom, montant ni ligne ; chacun dit la panne, le numéro et « Détail au portail » |
| ``test_le_restaurant_garde_le_courriel_complet`` | courriel au restaurant allumé : un envoi ``organisation`` avec le téléphone, un envoi ``mark`` à part |
| ``test_le_courriel_du_restaurant_dit_l_allergie_passee_meme_absente_de_la_note`` | décision du 06/12 : les 3 envois ratés (caisse muette, accès refusé, erreur de .mark) disent au restaurant l'allergie passée, même absente de la note ; .mark ne la lit pas |
| ``test_inventaire_aucun_envoi_a_mark_hors_de_la_porte`` | le code ne pose la portée d'un secours qu'à un endroit ; les envois directs à ``notifier(…, portee=…)`` sont listés |
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from api.db.bases_clients import restauration_liaison as liaison_db
from api.db.bases_clients.restauration_ecran import ecrire_les_reglages
from api.services.restauration.caisse import envoi_a_la_fin as FIN
from api.services.restauration.caisse import envoi_caisse as EC
from api.services.restauration.envois_et_sms import sms_restauration as sms_resto
from api.tests.mark.equipe_commun import sans_preparation_des_organisations  # noqa: F401
from api.tests.mark.partie_1.test_cloture_l2_invariants import _enregistree
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401
from api.tests.mark.test_contacts_portail import seconde_base  # noqa: F401
from api.tests.mark.test_restauration_reservation import salle  # noqa: F401

ORGANISATION = 7
TELEPHONE = "0612345678"
ALLERGIE = "arachide"
INTERDITS = ("612345678", "06 12", "12 34", ALLERGIE, "Léa", "gâteau", "noix", "€", "Total :", "Téléphone", "Allergie dite", "Allergy said")


class _Canaux:
    def __init__(self, monkeypatch):
        self.courriels: list[tuple[str, str, str]] = []

        async def numeros(_c, _etablissement):
            return ["+33600000001"]

        async def envoyer(_organisation, _destinataire, modele, _fiche, _cle):
            return sms_resto.Envoi.PARTI

        monkeypatch.setattr(sms_resto, "numeros_du_gerant", numeros)
        monkeypatch.setattr(sms_resto, "envoyer_un_sms", envoyer)

    async def secours(self, _organisation, sujet, texte):
        self.courriels.append((EC._PORTEE_DU_SECOURS.get(), sujet, texte))
        return ["destinataire"]

    def a_mark(self) -> list[tuple[str, str, str]]:
        return [c for c in self.courriels if c[0] in ("tous", "mark")]


def _portail_qui_leve(monkeypatch) -> None:
    async def leve(*_a, **_k):
        raise RuntimeError("bogue de .mark")

    monkeypatch.setattr(liaison_db, "ecrire_l_alerte_au_portail", leve)


async def _preparer(e, numero: str):
    commande = await EC.commande_complete(e.monde.c, e.monde.a, numero)
    court, _ = EC.identite_de_la_commande(commande)
    nom = await e.monde.c.fetchval("SELECT nom FROM mark.site WHERE id = $1", e.monde.a)
    return commande, court, nom


CHEMINS = ["total_non_relu", "caisse_muette", "refus_d_acces", "erreur_de_mark", "panne_de_base_sans_commande", "portail_en_echec", "allergie_sans_base", "heure_a_confirmer", "sans_base_ni_site"]


async def _jouer(chemin: str, e, numero: str, commande: dict, canaux: _Canaux, monkeypatch) -> None:
    c, a = e.monde.c, e.monde.a
    if chemin == "total_non_relu":
        await EC._prevenir_d_un_total_non_relu(c, ORGANISATION, a, numero, canaux.secours)
    elif chemin == "caisse_muette":
        await EC.alerter(c, ORGANISATION, a, numero, canaux.secours, "la caisse ne répond pas", allergie=ALLERGIE)
    elif chemin == "refus_d_acces":
        await EC.alerter(c, ORGANISATION, a, numero, canaux.secours, "la caisse refuse notre accès", allergie=ALLERGIE)
    elif chemin == "erreur_de_mark":
        await EC.alerter(c, ORGANISATION, a, numero, canaux.secours, "erreur de .mark, pas de la caisse", allergie=ALLERGIE)
    elif chemin == "panne_de_base_sans_commande":
        await EC.alerter_sans_commande(c, ORGANISATION, a, "panne_de_base", canaux.secours, telephone=TELEPHONE, cle="p3-panne")
    elif chemin == "portail_en_echec":
        _portail_qui_leve(monkeypatch)
        await EC.alerter(c, ORGANISATION, a, numero, canaux.secours, "prete_annulee", allergie=ALLERGIE)
    elif chemin == "allergie_sans_base":
        court, _ = EC.identite_de_la_commande(commande)
        await EC.alerter_l_allergie_sans_base(ORGANISATION, canaux.secours, court=court, allergie=ALLERGIE, telephone=TELEPHONE)
    elif chemin == "heure_a_confirmer":
        _portail_qui_leve(monkeypatch)
        await FIN._alerter_l_heure_a_confirmer(c, ORGANISATION, a, numero, commande, canaux.secours)
    else:  # sans base ni site : le réglage est illisible, l'envoi d'avant est gardé
        await EC.alerter_sans_commande(None, ORGANISATION, None, "panne_de_base", canaux.secours, telephone=TELEPHONE, cle="p3-sans-base")


@pytest.mark.parametrize("chemin", CHEMINS)
async def test_aucun_envoi_a_mark_ne_porte_une_donnee_du_client(essai_de, monkeypatch, chemin):
    """Exemple : « la caisse ne répond pas », Léa 0612345678 allergique à l'arachide : .mark ne lit ni le téléphone, ni l'allergie, ni le total."""
    e, numero = await _enregistree(essai_de)
    commande, court, nom = await _preparer(e, numero)
    canaux = _Canaux(monkeypatch)
    await _jouer(chemin, e, numero, commande, canaux, monkeypatch)
    a_mark = canaux.a_mark()
    assert a_mark, canaux.courriels  # une panne de .mark est toujours dite à .mark
    assert not [c for c in canaux.courriels if c[0] == "tous"], canaux.courriels  # « tous » = le texte du restaurant envoyé aussi à .mark
    for _portee, sujet, texte in a_mark:
        lu = sujet + "\n" + texte
        trouves = [m for m in INTERDITS if m.lower() in lu.lower()]
        assert not trouves, (trouves, lu)
        assert "Panne" in texte, texte
        if chemin == "portail_en_echec":  # rien au portail : ni renvoi à un détail, ni courriel que .mark ne reçoit pas
            assert "Détail au portail" not in texte and "Rien n'a pu être écrit au portail." in texte, texte
        else:
            assert "Détail au portail" in texte, texte
        if chemin not in ("panne_de_base_sans_commande", "sans_base_ni_site"):
            assert court in texte, (court, texte)
        if chemin not in ("allergie_sans_base", "sans_base_ni_site"):
            assert nom in texte, (nom, texte)


async def test_le_restaurant_garde_le_courriel_complet(essai_de, monkeypatch):
    """Courriel au restaurant allumé, commande illisible en base : le restaurant lit le téléphone de Léa (il la rappelle) ; .mark reçoit un envoi à part, court."""
    e, numero = await _enregistree(essai_de)
    canaux = _Canaux(monkeypatch)
    await ecrire_les_reglages(e.monde.c, e.monde.a, {"reglage": {"courriel_au_restaurant": True}}, "essai")
    await EC.alerter(e.monde.c, ORGANISATION, e.monde.a, numero, canaux.secours, "panne_de_base", allergie=ALLERGIE)
    assert [c[0] for c in canaux.courriels] == ["organisation", "mark"], canaux.courriels
    restaurant, mark = canaux.courriels
    assert "612345678" in restaurant[2] and ALLERGIE in restaurant[2], restaurant
    assert "612345678" not in mark[2] and ALLERGIE not in mark[2], mark


@pytest.mark.parametrize("raison", ["la caisse ne répond pas", "la caisse refuse notre accès", "erreur de .mark, pas de la caisse"])
async def test_le_courriel_du_restaurant_dit_l_allergie_passee_meme_absente_de_la_note(essai_de, monkeypatch, raison):
    """Décision du coordinateur du 06/12 (sécurité d'abord, DS-2 / INV-12) : « la caisse ne répond pas » (et les deux autres envois ratés, dont le texte joint la commande) : l'allergie
    passée à ``alerter(allergie=...)`` est dite au restaurant même si la note de la commande ne l'écrit pas. Exemple : Léa dit « arachide » au téléphone, la note est vide, la caisse
    est muette : le courriel du restaurant dit « Allergie dite : arachide » ; .mark, lui, ne la lit pas."""
    e, numero = await _enregistree(essai_de)
    commande = await EC.commande_complete(e.monde.c, e.monde.a, numero)
    assert ALLERGIE not in str(commande.get("note") or "").lower(), commande.get("note")  # la note n'écrit pas l'allergie : seul l'argument la porte
    canaux = _Canaux(monkeypatch)
    await ecrire_les_reglages(e.monde.c, e.monde.a, {"reglage": {"courriel_au_restaurant": True}}, "essai")
    await EC.alerter(e.monde.c, ORGANISATION, e.monde.a, numero, canaux.secours, raison, allergie=ALLERGIE)
    restaurant = [c for c in canaux.courriels if c[0] == "organisation"]
    assert len(restaurant) == 1, canaux.courriels
    assert f"Allergie dite : {ALLERGIE}" in restaurant[0][2], restaurant[0]
    assert not any(ALLERGIE in c[1] + c[2] for c in canaux.a_mark()), canaux.a_mark()


def test_inventaire_aucun_envoi_a_mark_hors_de_la_porte():
    """Le code ne pose la portée d'un secours qu'à un seul endroit (``envoyer_a_mark`` et la porte du restaurant dans ``envoi_caisse``) ; les envois directs à ``notifier`` avec
    une portée ``mark``/``tous`` sont les deux fins d'appel sans organisation, dont le texte n'a que l'identifiant de l'appel et un numéro tronqué."""
    racine = Path(EC.__file__).resolve().parents[1]  # api/services/restauration
    portees, directs = [], []
    for fichier in racine.rglob("*.py"):
        source = fichier.read_text(encoding="utf-8")
        portees += [fichier.name for _ in re.finditer(r"\bportee_du_secours\(", source)]
        directs += [fichier.name for _ in re.finditer(r"notifier\([^)]*portee=\"(?:mark|tous)\"", source)]
    assert set(portees) == {"envoi_caisse.py"}, portees
    # P3 ter (audit P3 du 06/12, décision du coordinateur) : la porte du secours écrit ses deux portées en clair (``secours_par_defaut``) ; l'inventaire complet par la structure du code
    # (``test_proprete_p3bis_inventaire_des_portees``, module ``ast``) remplace cette lecture par expression régulière, qui ne voit pas une parenthèse imbriquée.
    assert sorted(directs) == ["demande_non_reglee.py", "envoi_a_la_fin.py", "envoi_caisse.py"], directs
