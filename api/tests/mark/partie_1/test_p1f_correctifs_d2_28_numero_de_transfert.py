"""[.mark] Correctifs D2 (02/12), point 28 de l'audit complet de Pierre : le numéro de transfert « 04 72 00 00 00 » était accepté par le formulaire
(``formulaire.py``) et refusé par le schéma de l'établissement (``schemas/etablissements.py``) : l'établissement sortait du catalogue.

Décision : le numéro est normalisé à la saisie (espaces, points, tirets retirés ; ``0`` national et ``0033`` ramenés à ``+33`` ; ``+33`` accepté) puis validé par le
MÊME schéma que l'établissement ; invalide après normalisation = refusé à la saisie, par champ (``transfert.numero``), jamais installé.

Lecteurs inventoriés (``git grep``) de ``transfert.numero`` : ``formulaire._b_present`` (présence), ``restauration_formulaire._ecrire_le_site`` (écriture dans ``mark.site``),
``installation._preparer`` (le contrôle avant l'installation), routes ``/formulaire/controle`` et ``/agents`` (la saisie) ; puis, depuis la base, ``referentiel`` -> schéma ``Etablissement``.
"""

from __future__ import annotations

import pytest

from api.db.bases_clients import connexion as schema
from api.db.bases_clients.restauration_formulaire import ecrire_le_formulaire
from api.schemas.etablissements import Etablissement
from api.services.gabarits import formulaire as F
from api.services.gabarits import installation as I
from api.tests.mark import test_base_client as BASE

base_essai, base_prete = BASE.base_essai, BASE.base_prete

BASE_DU_FORMULAIRE = {"nom_etablissement": "Chez Neuf", "missions": ["transfert_d_appel"]}


def _avec(numero):
    return {**BASE_DU_FORMULAIRE, "transfert": {"numero": numero}}


@pytest.mark.parametrize("saisi", ["04 72 00 00 00", "04.72.00.00.00", "04-72-00-00-00", "0033 4 72 00 00 00", "+33 4 72 00 00 00", "+33472000000"])
def test_un_numero_francais_ecrit_a_la_main_est_normalise_et_valide_par_le_schema_de_l_etablissement(saisi):
    f = F.completer(_avec(saisi))
    assert f["transfert"]["numero"] == "+33472000000", f["transfert"]
    assert F.controler(_avec(saisi)).erreurs == {}
    Etablissement(id="chez-neuf", nom="Chez Neuf", numero_transfert=f["transfert"]["numero"])  # le même numéro passe le schéma : l'établissement reste au catalogue


@pytest.mark.parametrize("saisi", ["abc", "04 72 00", "+33 04 72 00 00 00 99 99", "12345"])
def test_un_numero_invalide_est_refuse_a_la_saisie_sous_son_champ(saisi):
    c = F.controler(_avec(saisi))
    assert "transfert.numero" in c.erreurs and not c.creation_permise, c
    with pytest.raises(I.ErreurInstallation) as e:
        I._preparer(_avec(saisi), None)
    assert e.value.code == "gabarit_formulaire_invalide"


def test_sans_numero_de_transfert_rien_n_est_refuse_temoin():
    for f in (BASE_DU_FORMULAIRE, _avec(""), _avec(None), {**BASE_DU_FORMULAIRE, "transfert": {}}):
        c = F.controler(f)
        assert c.erreurs == {} and c.creation_permise, (f, c)


async def test_la_route_du_controle_rend_l_erreur_par_champ():
    from api.routes.gabarits import DemandeDeFormulaire, controler_un_formulaire

    rendu = await controler_un_formulaire("restauration", DemandeDeFormulaire(formulaire=_avec("abc")), user=None)
    assert rendu["erreurs"] == {"transfert.numero": "numero_invalide"} and rendu["creation_permise"] is False
    temoin = await controler_un_formulaire("restauration", DemandeDeFormulaire(formulaire=_avec("04 72 00 00 00")), user=None)
    assert temoin["erreurs"] == {}


async def test_l_etablissement_ecrit_porte_le_numero_normalise_et_se_relit_par_le_schema(base_prete):
    c = await schema.connecter(base_prete)
    try:
        await ecrire_le_formulaire(c, "chez-neuf", F.completer(_avec("04 72 00 00 00")), "essai")
        ecrit = await c.fetchval("SELECT numero_transfert FROM mark.site WHERE cle = 'chez-neuf'")
    finally:
        await c.close()
    assert ecrit == "+33472000000"
    Etablissement(id="chez-neuf", nom="Chez Neuf", numero_transfert=ecrit)


@pytest.mark.parametrize("saisi", ["+33 (0)4 72 00 00 00", "+33 04 72 00 00 00", "+33(0)472000000"])
def test_le_zero_apres_plus_33_est_retire(saisi):
    """I3 (audit D2) : « +33 (0)4… » et « +33 04… » donnaient +330472000000, un numéro faux accepté."""
    assert F.completer(_avec(saisi))["transfert"]["numero"] == "+33472000000"
    assert F.controler(_avec(saisi)).erreurs == {}


def test_plus_33_exige_neuf_chiffres_apres():
    assert F.controler(_avec("+33 4 72 00 00")).erreurs == {"transfert.numero": "numero_invalide"}
