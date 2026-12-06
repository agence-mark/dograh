"""[.mark] Clôture du moteur, lot 3 : R2 du réaudit (decisions-du-coordinateur, 02/12 14 h 27), recodé sur ``resto_alerte`` (clôture lot 1).

Le processus peut s'arrêter entre la marque d'une alerte et son envoi : la marque restait, l'alerte n'était jamais dite. Désormais une marque posée attend sa
confirmation (``reprendre_le`` : l'heure à partir de laquelle un autre passage la reprend) ; l'alerte partie la confirme (``reprendre_le`` vidé) et n'est jamais
rejouée. Le délai : 5 minutes, réglage du restaurant (Pierre, 02/12 : « 5 minutes, réglable »). Scène reprise du test rouge de la branche gelée (9875d81f9),
noms suivis vers la structure du lot 1.

Exemple : Client « Oui, c'est bon. » / « Ah, mon fils est allergique aux noix. » / il raccroche ; le serveur redémarre pile pendant l'alerte « accord retiré » :
5 minutes plus tard, le filet la dit au restaurant, une fois.
"""

from __future__ import annotations

import ast
import asyncio
import uuid
from datetime import timedelta
from pathlib import Path

from api.db.bases_clients import connexion as schema
from api.db.bases_clients import horloge
from api.db.bases_clients import restauration_liaison as lia
from api.services.restauration.caisse import envoi_a_la_fin as FIN
from api.services.restauration.caisse.envoi_caisse import marquer_puis_alerter
from api.tests.mark.partie_1 import test_p1f_correctifs_d1_18_porte_de_l_alerte as _M
from api.tests.mark.partie_1.test_p1f_correctifs_d1_18_porte_de_l_alerte import JEUDI_MIDI, SecoursEnPanne, _valeur, branche_de_la_caisse, commande_en_base
import pytest
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")

application_configuree = _M.application_configuree
sans_preparation_des_organisations = _M.sans_preparation_des_organisations
seconde_base = _M.seconde_base

CINQ_MINUTES = timedelta(minutes=5)


class Tue(BaseException):
    """Le processus meurt dans l'alerte : rien après (ni défaite de la marque, ni confirmation)."""


async def _retenue_a_allergie(base: str, etab: int) -> str:
    numero = await commande_en_base(base, etab, statut="retenue")
    c = await schema.connecter(base)
    try:  # décor : l'allergie dite après le « oui » a retiré l'accord
        await c.execute("UPDATE mark.resto_commande SET accord_retire_le = now() WHERE numero = $1", uuid.UUID(numero))
    finally:
        await c.close()
    return numero


async def _tuer_dans_l_alerte(c, etab, numero) -> None:
    async def alerte_tuee():
        raise Tue()

    try:
        await marquer_puis_alerter(c, lambda: lia.marquer_l_alerte_du_filet(c, etab, numero, lia.ALERTE_ACCORD_RETIRE), alerte_tuee,
                                   defaire=lambda: asyncio.sleep(0), quoi="essai : le processus meurt",
                                   confirmer=lambda: lia.confirmer_l_alerte(c, etab, numero, lia.ALERTE_ACCORD_RETIRE))
    except Tue:
        pass


async def test_un_processus_arrete_apres_la_marque_un_autre_passage_re_alerte_une_fois_apres_cinq_minutes(
        db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    n = await _retenue_a_allergie(cas.base_a, etab)
    c = await schema.connecter(cas.base_a)
    try:
        secours = SecoursEnPanne(0)
        with horloge.remplacer(cas.base_a, JEUDI_MIDI):
            await _tuer_dans_l_alerte(c, etab, n)
            await FIN.ne_pas_envoyer_une_retenue_sans_accord(c, cas.a, etab, n, secours)
            assert secours.messages == [], "avant les 5 minutes : la marque tient, personne n'alerte deux fois"
        with horloge.remplacer(cas.base_a, JEUDI_MIDI + CINQ_MINUTES + timedelta(seconds=1)):
            await FIN.ne_pas_envoyer_une_retenue_sans_accord(c, cas.a, etab, n, secours)
            assert len(secours.messages) == 1, secours.messages
            await FIN.ne_pas_envoyer_une_retenue_sans_accord(c, cas.a, etab, n, secours)
            assert len(secours.messages) == 1, "l'alerte confirmée n'est jamais rejouée"
        assert await _valeur(cas.base_a, "SELECT reprendre_le FROM mark.resto_alerte WHERE numero = $1 AND raison = 'accord_retire'", uuid.UUID(n)) is None
    finally:
        await c.close()


async def test_une_alerte_partie_est_confirmee_aussitot(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    n = await _retenue_a_allergie(cas.base_a, etab)
    c = await schema.connecter(cas.base_a)
    try:
        secours = SecoursEnPanne(0)
        await FIN.ne_pas_envoyer_une_retenue_sans_accord(c, cas.a, etab, n, secours)
        assert len(secours.messages) == 1
        assert await _valeur(cas.base_a, "SELECT count(*) FROM mark.resto_alerte WHERE numero = $1 AND raison = 'accord_retire' AND reprendre_le IS NULL",
                             uuid.UUID(n)) == 1
    finally:
        await c.close()


def test_chaque_appel_de_la_porte_confirme_son_alerte():
    """Inventaire (arbre syntaxique) : tout appel de ``marquer_puis_alerter`` du code passe ``confirmer`` (sinon la marque resterait « à reprendre » et l'alerte serait
    rejouée 5 minutes après)."""
    racine = Path(__file__).resolve().parents[3] / "services"
    sans = []
    for fichier in racine.rglob("*.py"):
        for noeud in ast.walk(ast.parse(fichier.read_text(encoding="utf-8"))):
            if isinstance(noeud, ast.Call) and getattr(noeud.func, "id", getattr(noeud.func, "attr", "")) == "marquer_puis_alerter" and "confirmer" not in {k.arg for k in noeud.keywords}:
                sans.append(f"{fichier.name}:{noeud.lineno}")
    assert not sans, sans
