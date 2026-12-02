"""[.mark] Réaudit R2 (F4) : la marque d'une alerte pose une heure de reprise (063) ; un processus arrêté entre la marque et l'alerte ne la perd plus : passée l'heure, un autre passage
re-alerte UNE fois ; une alerte confirmée partie n'est jamais rejouée.

Qui écrit et qui lit ``alerte_reprise_le`` : écrite par chaque ``marquer_*`` (la marque et l'heure dans la même requête), effacée par ``confirmer_l_alerte`` (appelée par
``marquer_puis_alerter`` quand l'alerte est partie) et par ``defaire_*`` ; lue par les requêtes de reprise (``commandes_retenues_a_reprendre``, ``annulations_a_reprendre``,
``commandes_sans_reponse``, ``tickets_non_imprimes``) et par les marques elles-mêmes (une marque dont l'heure est passée se repose)."""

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

application_configuree = _M.application_configuree
sans_preparation_des_organisations = _M.sans_preparation_des_organisations
seconde_base = _M.seconde_base


class Tue(BaseException):
    """Le processus meurt dans l'alerte : rien après (ni ``defaire``, ni ``confirmer``)."""


async def _tuer_dans_l_alerte(c, etab, numero):
    async def alerte_tuee():
        raise Tue()

    try:
        await marquer_puis_alerter(c, lambda: lia.marquer_l_alerte_du_filet(c, etab, numero), alerte_tuee, defaire=lambda: asyncio.sleep(0),
                                   confirmer=lambda: lia.confirmer_l_alerte(c, etab, numero), quoi="t")
    except Tue:
        pass


async def test_un_processus_arrete_apres_la_marque_le_passage_suivant_re_alerte_une_fois(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    n = await commande_en_base(cas.base_a, etab, statut="retenue")
    c = await schema.connecter(cas.base_a)
    try:
        with horloge.remplacer(cas.base_a, JEUDI_MIDI):
            await _tuer_dans_l_alerte(c, etab, n)
            secours = SecoursEnPanne(0)
            await FIN.ne_pas_envoyer_une_retenue_sans_accord(c, cas.a, etab, n, secours)
            assert secours.messages == [], "avant l'heure de reprise : la marque tient, personne n'alerte deux fois"
        with horloge.remplacer(cas.base_a, JEUDI_MIDI + lia.REPRISE_DE_L_ALERTE + timedelta(minutes=1)):
            await FIN.ne_pas_envoyer_une_retenue_sans_accord(c, cas.a, etab, n, secours)
            assert len(secours.messages) == 1, secours.messages
            await FIN.ne_pas_envoyer_une_retenue_sans_accord(c, cas.a, etab, n, secours)
            assert len(secours.messages) == 1, "l'alerte confirmée n'est jamais rejouée"
        assert await _valeur(cas.base_a, "SELECT alerte_reprise_le FROM mark.resto_commande WHERE numero = $1", uuid.UUID(n)) is None
    finally:
        await c.close()


async def test_une_alerte_partie_efface_l_heure_de_reprise(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    n = await commande_en_base(cas.base_a, etab, statut="retenue")
    c = await schema.connecter(cas.base_a)
    try:
        secours = SecoursEnPanne(0)
        await FIN.ne_pas_envoyer_une_retenue_sans_accord(c, cas.a, etab, n, secours)
        assert len(secours.messages) == 1
        assert await _valeur(cas.base_a, "SELECT alerte_reprise_le FROM mark.resto_commande WHERE numero = $1", uuid.UUID(n)) is None
    finally:
        await c.close()


def test_chaque_appel_de_la_porte_confirme_son_alerte():
    """Inventaire (arbre syntaxique) : tout appel de ``marquer_puis_alerter`` du code passe ``confirmer`` (sinon l'heure de reprise resterait et l'alerte serait rejouée)."""
    racine = Path(__file__).resolve().parents[3] / "services"
    sans = []
    for fichier in racine.rglob("*.py"):
        for noeud in ast.walk(ast.parse(fichier.read_text(encoding="utf-8"))):
            if isinstance(noeud, ast.Call) and getattr(noeud.func, "id", getattr(noeud.func, "attr", "")) == "marquer_puis_alerter" and "confirmer" not in {k.arg for k in noeud.keywords}:
                sans.append(f"{fichier.name}:{noeud.lineno}")
    assert not sans, sans
