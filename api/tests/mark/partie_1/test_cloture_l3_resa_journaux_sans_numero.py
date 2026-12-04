"""[.mark] Clôture du moteur, lot 3 : les journaux de la réservation et du transfert ne gardent jamais un numéro dicté (relecteur neuf du lot 3, ``decisions-du-coordinateur.md``
04/12 04 h 04, faibles : ``{erreur!r}`` dans ``reservation/porte.py`` et ``actions_communes/transfert.py`` → le type de l'erreur seul, comme le reste du code).

Client « Rappelez-moi au 06 12 34 56 78. » / une panne dont le message porte ce numéro : le journal dit le type de la panne (``ValueError``), jamais le numéro.
Chaque cas passe par la branche ``except`` d'une fonction qui ne lève jamais ; le type de l'erreur doit y être écrit (la branche a bien été prise).
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest
from loguru import logger

from api.services.actions_communes import transfert as TR
from api.services.reservation import moteur
from api.services.reservation import porte as P

NUMERO_DICTE = "06 12 34 56 78"
MESSAGE = f"le client a dit de rappeler au {NUMERO_DICTE}"


class _Piege(dict):
    """Un dictionnaire dont toute lecture d'une clé absente (et tout retrait) lève une erreur qui porte le numéro dicté."""

    def get(self, cle: Any, defaut: Any = None) -> Any:
        if cle in self:
            return super().get(cle, defaut)
        raise ValueError(MESSAGE)

    def pop(self, *_a: Any) -> Any:
        raise ValueError(MESSAGE)


class _CtxPiege:
    """Un contexte dont la fiche (ou les réglages) lève à la lecture une erreur qui porte le numéro dicté."""

    def __init__(self, *, piege_sur: str = "fiche") -> None:
        self._piege_sur = piege_sur
        self.appel: dict = {}
        self.run_id = None
        self.organization_id = None
        self.configurations = None
        if piege_sur != "fiche":
            self.fiche: dict = {}

    def __getattr__(self, nom: str) -> Any:
        if nom == object.__getattribute__(self, "_piege_sur"):
            raise ValueError(MESSAGE)
        raise AttributeError(nom)


class _SourceEnPanne:
    async def apres_le_geste(self, *_a: Any) -> None:
        raise ValueError(MESSAGE)


async def _mise_de_cote() -> None:
    P.transmettre_la_mise_de_cote_gardee({moteur.CLE: {"mise_de_cote": _Piege()}})


async def _rappel_apres_le_transfert_rate() -> None:
    P._rappel_apres_le_transfert_rate(SimpleNamespace(fiche={}, appel={}, organization_id=None), _Piege({moteur.GRAND_GROUPE_SANS_REPONSE: True}))


async def _transfert_d_abord_sans_suite() -> None:
    P.transmettre_le_transfert_d_abord_sans_suite({moteur.CLE: _Piege()})


async def _rappel_du_jour() -> None:
    await P._retirer_le_rappel_du_jour(_CtxPiege(), None, [])


async def _flux() -> None:
    await P._dire_au_flux(SimpleNamespace(fiche={}), _SourceEnPanne(), [("reserver", SimpleNamespace(statut="ENREGISTREE", manque=None))])


async def _temps_du_code() -> None:
    P._noter_le_temps_du_code(_CtxPiege(), "fiche", 0.0)


async def _fin_du_tour() -> None:
    P._ranger_ce_que_le_tour_a_pose(_CtxPiege())


async def _outil() -> None:
    await P.executer(SimpleNamespace(nom="lire"), {}, _CtxPiege(piege_sur="reglages"), 1.0)


async def _etat_du_transfert() -> None:
    TR.etat_du_transfert(_CtxPiege())


async def _echec_grand_groupe() -> None:
    TR.l_echec_est_celui_d_un_grand_groupe(_Piege())


async def _echec_demande_non_reglee() -> None:
    TR.l_echec_laisse_une_demande_non_reglee(_Piege())


async def _laisser_le_transfert() -> None:
    TR.laisser_le_transfert_a_un_autre_sujet(_CtxPiege())


async def _etat_pour_le_modele() -> None:
    from api.services.reservation import etat_pour_le_modele as E

    E.texte(_Piege())


async def _commande_ouverture() -> None:
    from api.services.commande.etat_pour_le_modele import SourceQuiRetient

    async def etat(_mode: str) -> dict:
        return _Piege()

    await SourceQuiRetient(SimpleNamespace(etat=etat)).etat("emporter")


async def _commande_retenir() -> None:
    from api.services.commande.etat_pour_le_modele import retenir

    retenir({}, _CtxPiege(piege_sur="modes"))


async def _commande_etat_pour_le_modele() -> None:
    from api.services.commande import etat_pour_le_modele as EC

    EC.texte(_Piege())


CAS = {
    "commande_ouverture": _commande_ouverture,
    "commande_retenir": _commande_retenir,
    "commande_etat_pour_le_modele": _commande_etat_pour_le_modele,
    "reservation_etat_pour_le_modele": _etat_pour_le_modele,
    "porte_mise_de_cote": _mise_de_cote,
    "porte_rappel_apres_transfert_rate": _rappel_apres_le_transfert_rate,
    "porte_transfert_d_abord_sans_suite": _transfert_d_abord_sans_suite,
    "porte_rappel_du_jour": _rappel_du_jour,
    "porte_flux_en_direct": _flux,
    "porte_temps_du_code": _temps_du_code,
    "porte_fin_du_tour": _fin_du_tour,
    "porte_outil_indisponible": _outil,
    "transfert_etat": _etat_du_transfert,
    "transfert_echec_grand_groupe": _echec_grand_groupe,
    "transfert_echec_demande_non_reglee": _echec_demande_non_reglee,
    "transfert_laisser_a_un_autre_sujet": _laisser_le_transfert,
}


@pytest.mark.parametrize("cas", list(CAS))
async def test_une_erreur_qui_porte_un_numero_ne_le_met_pas_au_journal(cas):
    lignes: list[str] = []
    jeton = logger.add(lambda m: lignes.append(str(m)), level="DEBUG")
    try:
        await CAS[cas]()
    finally:
        logger.remove(jeton)
    journal = "\n".join(lignes)
    assert "ValueError" in journal, f"la branche de l'erreur n'a pas été prise : {journal!r}"
    assert NUMERO_DICTE not in journal and "12 34 56 78" not in journal, journal
