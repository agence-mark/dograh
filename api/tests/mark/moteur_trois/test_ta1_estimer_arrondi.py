"""[.mark] Lot 4, L4-1 (TA-1) : l'heure estimée du temps d'attente (fiche ``temps-d-attente-et-conseil-fiche.md`` § 1.5, T1 à T3).

| Test | Ce qu'il prouve |
|---|---|
| T1 ``test_arrondi_d5`` | D5 et TA-5 (Evan, 30/11) : heure = minute pleine (secondes jetées) + chiffre, arrondie au multiple de 5 au-dessus ; le chiffre annoncé est le chiffre (piège 22) |
| T2 ``test_changement_d_heure`` | Nuits du passage à l'heure d'été et à l'heure d'hiver à Paris : l'heure locale dite est juste (le calcul se fait sur l'instant, pas sur l'heure murale) |
| T3 ``test_refus`` | Un instant sans fuseau et un chiffre négatif sont refusés ; ``estimer`` rend une ``Annonce``, jamais un texte (piège 5, P1) |

Horloge injectée (piège 10) : chaque instant est fixé par le test.
"""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest

from api.db.bases_clients.annonce_heure import Annonce, estimer, heure_dite
from api.services.mots_dits import heure_en_lettres

PARIS = ZoneInfo("Europe/Paris")


def _a_paris(*champs: int, fold: int = 0) -> datetime:
    return datetime(*champs, tzinfo=PARIS, fold=fold)


@pytest.mark.parametrize(
    ("maintenant", "chiffre", "attendue"),
    [
        (_a_paris(2026, 12, 4, 19, 50, 40), 10, (20, 0)),  # TA-5 : les secondes sont jetées avant d'ajouter le chiffre (pas 20 h 05)
        (_a_paris(2026, 12, 4, 19, 50), 10, (20, 0)),  # D5 : « 19 h 50 + 10 donne environ 20 h »
        (_a_paris(2026, 12, 4, 19, 52), 10, (20, 5)),  # D5 : « 19 h 52 + 10 donne environ 20 h 05 »
        (_a_paris(2026, 12, 4, 19, 55), 0, (19, 55)),  # déjà sur un multiple de 5 : rien ne monte
        (_a_paris(2026, 12, 4, 19, 52, 30), 35, (20, 30)),  # plan du lot 4 § 6 : « emporter 35 à 19:52:30 → vingt heures trente »
        (_a_paris(2026, 12, 4, 23, 50), 45, (0, 35)),  # passage de minuit
    ],
)
def test_arrondi_d5(maintenant, chiffre, attendue):
    annonce = estimer(maintenant, chiffre)
    local = annonce.prete.astimezone(PARIS)
    assert (local.hour, local.minute, local.second, local.microsecond) == (*attendue, 0, 0), annonce
    assert annonce.minutes == chiffre  # le chiffre annoncé EST le chiffre du bouton (D2, V-5), pas l'écart arrondi
    assert annonce.format == "heure_fixe" and annonce.debut is None and annonce.fin is None
    assert annonce.prete >= maintenant  # jamais une heure plus tôt que l'instant de la demande


def test_changement_d_heure():
    # Heure d'été, 29/03/2026 : à 2 h (heure d'hiver) il est 3 h. 1 h 58 + 35 min = 3 h 33 à Paris, arrondie à 3 h 35.
    ete = estimer(_a_paris(2026, 3, 29, 1, 58), 35)
    assert ete.prete == datetime(2026, 3, 29, 1, 35, tzinfo=UTC)
    assert heure_dite(ete.prete, PARIS) == heure_en_lettres(3, 35)
    assert ete.minutes == 35
    # Heure d'hiver, 25/10/2026 : à 3 h (heure d'été) il est 2 h. 2 h 50 (heure d'été) + 20 min = 2 h 10 (heure d'hiver) : une heure murale
    # additionnée dirait 3 h 10, une heure trop tard.
    hiver = estimer(_a_paris(2026, 10, 25, 2, 50, fold=0), 20)
    # Comparé en UTC : Python dit toujours différents deux fuseaux dont l'un tombe dans l'heure répétée (PEP 495), même au même instant.
    assert hiver.prete.astimezone(UTC) == datetime(2026, 10, 25, 1, 10, tzinfo=UTC)
    assert heure_dite(hiver.prete, PARIS) == heure_en_lettres(2, 10)
    # Le même instant donné en UTC ou à Paris donne la même heure (le fuseau sert seulement à la dire).
    instant = _a_paris(2026, 3, 29, 1, 58)
    assert estimer(instant.astimezone(UTC), 35).prete == ete.prete


def test_refus():
    with pytest.raises(ValueError):
        estimer(datetime(2026, 12, 4, 19, 50), 10)  # instant sans fuseau
    with pytest.raises(ValueError):
        estimer(_a_paris(2026, 12, 4, 19, 50), -5)  # un délai n'est jamais négatif
    annonce = estimer(_a_paris(2026, 12, 4, 19, 50), 10)
    assert type(annonce) is Annonce  # une annonce (des faits), jamais une phrase composée (piège 5, P1)
    assert isinstance(annonce.prete, datetime) and isinstance(annonce.minutes, int)


def test_consignes_du_delai():
    """TA-1 geste 4 : les deux consignes données au modèle avec le délai, au module commun des phrases d'information, sans mot de restaurant (piège 11)."""
    from api.services.actions_communes import phrases_d_information as INFO

    assert INFO.CONSIGNE_ESTIMATION == "dis-lui le délai et l'heure du retour avec « environ » : c'est une estimation, jamais une promesse"
    assert INFO.CONSIGNE_DELAI_INCONNU == "tu ne connais pas le délai : dis que l'heure lui sera confirmée, ne donne aucune durée ni aucune heure"
    for consigne in (INFO.CONSIGNE_ESTIMATION, INFO.CONSIGNE_DELAI_INCONNU):
        assert not any(c.isdigit() for c in consigne)
        assert not any(mot in consigne for mot in ("restaurant", "commande", "pizza", "emporter", "livraison", "cuisine"))
