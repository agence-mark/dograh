"""[.mark] Clôture du moteur, lot 3, suites de R2 (audit PRÊT, reprises 3 et 1) : le comportement existait, ces tests le prouvent par le vrai chemin.

1. Le ticket non imprimé : le processus meurt entre la marque (``resto_ticket.alerte_reprendre_le``) et l'envoi de l'alerte ; le passage suivant de
   ``surveiller_les_tickets`` la reprend après le délai, une fois.
2. Un délai réglé autre que 5 (2 minutes, réglage du restaurant ``reprise_de_l_alerte_min``) : rien à 1 min 59, l'alerte à 2 min 01, une seule fois.

Exemple : Client « Je viens chercher ma pizza. » / le ticket de sa commande ne sort pas de l'imprimante, le serveur redémarre pile pendant l'alerte : deux minutes plus
tard, le restaurant reçoit l'alerte une fois.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

import pytest

from api.db.bases_clients import connexion as schema
from api.db.bases_clients import horloge
from api.db.bases_clients import restauration_liaison as lia
from api.db.bases_clients.restauration_ecran import ecrire_les_reglages
from api.services.restauration.caisse import envoi_a_la_fin as FIN
from api.services.restauration.caisse import tickets as tk
from api.tests.mark.equipe_commun import sans_preparation_des_organisations  # noqa: F401
from api.tests.mark.partie_1 import test_p1f_correctifs_d1_18_porte_de_l_alerte as _M
from api.tests.mark.partie_1.test_cloture_l3_r2_reprise_de_l_alerte import Tue, _retenue_a_allergie, _tuer_dans_l_alerte
from api.tests.mark.partie_1.test_p1f_correctifs_d1_18_porte_de_l_alerte import JEUDI_MIDI, SecoursEnPanne, _valeur, branche_de_la_caisse
from api.tests.mark.test_contacts_portail import seconde_base  # noqa: F401
from api.tests.mark.test_restauration_envoi_caisse import Secours
from api.tests.mark.test_restauration_imprimante import _avec_imprimante
from api.tests.mark.test_restauration_tickets import _ticket
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")

application_configuree = _M.application_configuree


async def test_un_ticket_non_imprime_dont_le_processus_meurt_est_repris_apres_le_delai_et_dit_une_fois(
        db_session, seconde_base, sans_preparation_des_organisations, monkeypatch):  # noqa: F811
    cas, etab, _ = await _avec_imprimante(db_session, seconde_base)
    with horloge.remplacer(cas.base_a, JEUDI_MIDI):
        numero = await _ticket(cas.base_a, cas.a, etab)
        c = await schema.connecter(cas.base_a)
        try:  # décor : le ticket est libéré et non imprimé depuis 10 minutes
            await c.execute("UPDATE mark.resto_ticket SET maj_le = $2, cree_le = $2 WHERE numero = $1", uuid.UUID(numero), JEUDI_MIDI - timedelta(minutes=10))
        finally:
            await c.close()
        vrai_dire, vrai_defaire = tk._dire_le_ticket_non_imprime, tk.liaison_db.defaire_l_alerte_du_ticket

        async def meurt(*_a, **_k):
            raise Tue()

        async def rien_apres_la_mort(*_a, **_k):
            return None

        monkeypatch.setattr(tk, "_dire_le_ticket_non_imprime", meurt)  # le vrai chemin : le processus meurt entre la marque et l'alerte
        monkeypatch.setattr(tk.liaison_db, "defaire_l_alerte_du_ticket", rien_apres_la_mort)  # un processus mort ne défait rien (c'est tout l'objet de R2)
        with pytest.raises(Tue):
            await tk.surveiller_les_tickets(None, bases=[(cas.a, cas.base_a)], secours=Secours())
        monkeypatch.setattr(tk, "_dire_le_ticket_non_imprime", vrai_dire)
        monkeypatch.setattr(tk.liaison_db, "defaire_l_alerte_du_ticket", vrai_defaire)
        assert await _valeur(cas.base_a, "SELECT alerte_reprendre_le FROM mark.resto_ticket WHERE numero = $1", uuid.UUID(numero)) is not None, "la marque attend sa confirmation"
        secours = Secours()
        bilan = await tk.surveiller_les_tickets(None, bases=[(cas.a, cas.base_a)], secours=secours)
        assert bilan[str(cas.a)]["alertes"] == 0 and secours.messages == [], "avant le délai : la marque tient, personne n'alerte deux fois"
    with horloge.remplacer(cas.base_a, JEUDI_MIDI + timedelta(minutes=5, seconds=1)):
        bilan = await tk.surveiller_les_tickets(None, bases=[(cas.a, cas.base_a)], secours=secours)
        assert bilan[str(cas.a)]["alertes"] == 1 and len(secours.messages) == 1, secours.messages
        await tk.surveiller_les_tickets(None, bases=[(cas.a, cas.base_a)], secours=secours)
        assert len(secours.messages) == 1, "l'alerte confirmée n'est jamais rejouée"
        assert await _valeur(cas.base_a, "SELECT alerte_reprendre_le FROM mark.resto_ticket WHERE numero = $1", uuid.UUID(numero)) is None


async def test_un_delai_de_reprise_regle_a_deux_minutes_rien_a_1_min_59_l_alerte_a_2_min_01(
        db_session, seconde_base, sans_preparation_des_organisations, application_configuree):  # noqa: F811
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    n = await _retenue_a_allergie(cas.base_a, etab)
    c = await schema.connecter(cas.base_a)
    try:
        await ecrire_les_reglages(c, etab, {"reglage": {"reprise_de_l_alerte_min": 2}}, "essai")
        secours = SecoursEnPanne(0)
        with horloge.remplacer(cas.base_a, JEUDI_MIDI):
            await _tuer_dans_l_alerte(c, etab, n)
        with horloge.remplacer(cas.base_a, JEUDI_MIDI + timedelta(minutes=1, seconds=59)):
            await FIN.ne_pas_envoyer_une_retenue_sans_accord(c, cas.a, etab, n, secours)
            assert secours.messages == [], "à 1 min 59 : pas encore"
        with horloge.remplacer(cas.base_a, JEUDI_MIDI + timedelta(minutes=2, seconds=1)):
            await FIN.ne_pas_envoyer_une_retenue_sans_accord(c, cas.a, etab, n, secours)
            assert len(secours.messages) == 1, "à 2 min 01 : reprise (le délai réglé, pas 5)"
            await FIN.ne_pas_envoyer_une_retenue_sans_accord(c, cas.a, etab, n, secours)
            assert len(secours.messages) == 1
    finally:
        await c.close()


# --- Refus 18 : le délai de reprise est un réglage visible (modèle : test_p1f_lot8_filet_reglage_visible.py) ---

ECRAN = __import__("pathlib").Path(__file__).resolve().parents[4] / "ui" / "src" / "components" / "mark" / "restauration"


def test_le_delai_de_reprise_se_voit_et_s_enregistre_dans_l_ecran_des_reglages():
    types = (ECRAN / "donnees.ts").read_text(encoding="utf-8")
    ecran = (ECRAN / "reglages-restaurant.tsx").read_text(encoding="utf-8")
    assert "    reprise_de_l_alerte_min: number;" in types
    assert "valeur={String(reglage.reprise_de_l_alerte_min)}" in ecran
    sauver = ecran[ecran.index("const sauver = () => {"):]
    assert "reprise_de_l_alerte_min: reglage.reprise_de_l_alerte_min" in sauver[: sauver.index("};")]


@pytest.mark.parametrize("hors_bornes", [0, 121])
def test_le_delai_de_reprise_a_les_bornes_de_la_base(hors_bornes):
    from pydantic import ValidationError
    from api.schemas.restauration_ecran import ReglageChange
    with pytest.raises(ValidationError):
        ReglageChange(reprise_de_l_alerte_min=hors_bornes)
