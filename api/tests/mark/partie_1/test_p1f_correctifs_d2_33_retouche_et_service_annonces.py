"""[.mark] Correctifs D2 (02/12), point 33 de l'audit complet de Pierre : prompt retouché à la main, un changement de service se perd. Deux défauts de la réécriture d'après la fiche
(``actualisation._actualiser_une_application``) et de la porte (``mise_en_ligne.donnees_manquantes_pour_la_mise_en_ligne``) :

* la porte n'annonçait un conflit que si le brouillon portait encore « non renseigné » : une retouche qui a retiré ce marqueur laissait publier un texte sans le service ;
* ``trous`` avançait à la valeur neuve alors que l'étape retouchée ne l'avait pas reçue (aucune écriture), donc plus rien ne la reprenait ; le conflit d'une réécriture était aussi
  effacé par la suivante quand celle-ci ne touchait pas à la retouche.

Décision : TOUT conflit est annoncé par la porte, qui nomme l'étape ; un trou qu'une étape retouchée n'a pas reçu n'avance pas dans ``trous`` ; le conflit se lève quand
l'étape porte la valeur de la fiche (la personne l'a écrite) ou revient à ce que le gabarit avait posé.

Lecteurs inventoriés (``git grep CLE_CONFLITS``) : ``actualisation`` (écrit), ``mise_en_ligne`` (lit, une seule porte) ; ``trous`` : ``valeurs_des_trous_de_l_application`` (recalculés depuis le
formulaire, jamais depuis ``a["trous"]``), ``actualisation`` (comparaison).
"""

from __future__ import annotations

import copy

from api.db import db_client
from api.db.bases_clients import connexion as schema
from api.services.gabarits import actualisation as A
from api.tests.mark.partie_1.test_p1f_lot10b_f2_valeurs_vivantes import NON_RENSEIGNE, _brouillon_dit, _installer_au_nom_seul, _refus
from api.tests.mark import equipe_commun as _equipe_commun
from api.tests.mark import test_base_client as _test_base_client

sans_preparation_des_organisations = _equipe_commun.sans_preparation_des_organisations
base_essai = _test_base_client.base_essai

RETOUCHE = "On sert surtout le soir, voir avec le restaurant."


async def _retoucher_sans_le_marqueur(cas, wid: int) -> None:
    """La personne réécrit à la main la ligne « non renseigné » du lieu : plus de marqueur dans l'étape."""
    definition = copy.deepcopy((await db_client.get_draft_version(wid)).workflow_json)
    for noeud in definition["nodes"]:
        for cle, valeur in (noeud.get("data") or {}).items():
            if isinstance(valeur, str) and NON_RENSEIGNE in valeur:
                noeud["data"][cle] = valeur.replace(NON_RENSEIGNE, RETOUCHE)
    await db_client.update_workflow(workflow_id=wid, name=None, workflow_definition=definition, template_context_variables=None, workflow_configurations=None, organization_id=cas.org)


async def _base(base: str, instruction: str) -> None:
    c = await schema.connecter(base)
    try:
        await c.execute(instruction)
    finally:
        await c.close()


async def _messages(cas, wid: int) -> list[str]:
    return [e["message"] for e in ((await _refus(cas, wid)) or {}).get("errors", [])]


async def test_retouche_sans_marqueur_puis_service_ouvert_la_porte_refuse_en_nommant_l_etape(db_session, base_essai):
    cas, wid = await _installer_au_nom_seul(db_session, base_essai)
    await _retoucher_sans_le_marqueur(cas, wid)
    assert NON_RENSEIGNE not in await _brouillon_dit(wid)
    await _base(base_essai, "UPDATE mark.resto_reglage_type SET ouvert = true WHERE type = 'sur_place'")
    await A.actualiser_les_textes(cas.org)
    dit = await _brouillon_dit(wid)
    assert RETOUCHE in dit and "On mange en salle" not in dit  # la retouche est gardée, jamais écrasée
    assert any("étape accueil retouchée à la main" in m for m in await _messages(cas, wid)), await _messages(cas, wid)


async def test_le_trou_que_l_etape_retouchee_n_a_pas_recu_n_avance_pas(db_session, base_essai):
    cas, wid = await _installer_au_nom_seul(db_session, base_essai)
    avant = (await db_client.application_de(cas.org, wid))["trous"]["phrase_du_lieu"]
    await _retoucher_sans_le_marqueur(cas, wid)
    await _base(base_essai, "UPDATE mark.resto_reglage_type SET ouvert = true WHERE type = 'sur_place'")
    await A.actualiser_les_textes(cas.org)
    assert (await db_client.application_de(cas.org, wid))["trous"]["phrase_du_lieu"] == avant


async def test_le_conflit_survit_a_une_reecriture_suivante_qui_ne_touche_pas_la_retouche(db_session, base_essai):
    cas, wid = await _installer_au_nom_seul(db_session, base_essai)
    await _retoucher_sans_le_marqueur(cas, wid)
    await _base(base_essai, "UPDATE mark.resto_reglage_type SET ouvert = true WHERE type = 'sur_place'")
    await A.actualiser_les_textes(cas.org)
    await _base(base_essai, "UPDATE mark.site SET adresse_commune = 'Creil', adresse_cp = '60100', adresse_insee = '60175', adresse_voie = '9 rue des Tilleuls'")
    await A.actualiser_les_textes(cas.org)  # autre changement : la commune
    assert any("étape accueil retouchée à la main" in m and "phrase_du_lieu" in m for m in await _messages(cas, wid)), await _messages(cas, wid)


async def test_le_conflit_se_leve_quand_l_etape_porte_la_valeur_de_la_fiche(db_session, base_essai):
    cas, wid = await _installer_au_nom_seul(db_session, base_essai)
    await _retoucher_sans_le_marqueur(cas, wid)
    await _base(base_essai, "UPDATE mark.resto_reglage_type SET ouvert = true WHERE type = 'sur_place'")
    await A.actualiser_les_textes(cas.org)
    definition = copy.deepcopy((await db_client.get_draft_version(wid)).workflow_json)
    for noeud in definition["nodes"]:
        for cle, valeur in (noeud.get("data") or {}).items():
            if isinstance(valeur, str) and RETOUCHE in valeur:
                noeud["data"][cle] = valeur.replace(RETOUCHE, "On mange en salle.")  # la personne écrit la valeur de la fiche
    await db_client.update_workflow(workflow_id=wid, name=None, workflow_definition=definition, template_context_variables=None, workflow_configurations=None, organization_id=cas.org)
    await A.actualiser_les_textes(cas.org)  # la fiche est enregistrée de nouveau : la réécriture relit l'étape
    assert not any("retouchée à la main" in m for m in await _messages(cas, wid)), await _messages(cas, wid)


async def test_temoin_sans_retouche_le_service_ouvert_est_ecrit_et_la_porte_ne_refuse_pas_le_texte(db_session, base_essai):
    cas, wid = await _installer_au_nom_seul(db_session, base_essai)
    await _base(base_essai, "UPDATE mark.resto_reglage_type SET ouvert = true WHERE type = 'sur_place'")
    await A.actualiser_les_textes(cas.org)
    assert "On mange en salle" in await _brouillon_dit(wid)
    assert not any("retouchée à la main" in m for m in await _messages(cas, wid))
    avant = (await db_client.application_de(cas.org, wid))["trous"]["phrase_du_lieu"]
    assert "On mange en salle" in avant  # sans conflit, les trous avancent comme avant


async def _conflit_ouvert(db_session, base_essai):
    cas, wid = await _installer_au_nom_seul(db_session, base_essai)
    await _retoucher_sans_le_marqueur(cas, wid)
    await _base(base_essai, "UPDATE mark.resto_reglage_type SET ouvert = true WHERE type = 'sur_place'")
    await A.actualiser_les_textes(cas.org)
    assert any("retouchée à la main" in m for m in await _messages(cas, wid))
    return cas, wid


async def test_garder_ma_retouche_leve_le_conflit_de_l_etape_et_s_enregistre(db_session, base_essai):
    """I4 (audit D2) : le geste « garder ma retouche » (serveur) lève le conflit de CETTE étape, avec qui et quand ; un autre changement sans rapport ne le fait pas revenir."""
    cas, wid = await _conflit_ouvert(db_session, base_essai)
    assert await A.garder_la_retouche(cas.org, wid, "accueil", cas.user.id) is True
    assert not any("retouchée à la main" in m for m in await _messages(cas, wid))
    gardee = ((await db_client.application_de(cas.org, wid))["retouches"].get("gardees") or {})["accueil"]
    assert gardee["par"] == cas.user.id and gardee["le"]
    await A.actualiser_les_textes(cas.org)  # rien n'a changé dans la fiche : le geste tient
    assert not any("retouchée à la main" in m for m in await _messages(cas, wid))
    assert RETOUCHE in await _brouillon_dit(wid)  # la retouche n'a jamais été écrasée


async def test_fiche_changee_apres_le_geste_le_conflit_revient(db_session, base_essai):
    cas, wid = await _conflit_ouvert(db_session, base_essai)
    await A.garder_la_retouche(cas.org, wid, "accueil", cas.user.id)
    await _base(base_essai, "UPDATE mark.resto_reglage_type SET ouvert = true WHERE type = 'emporter'")
    await A.actualiser_les_textes(cas.org)
    assert any("retouchée à la main" in m for m in await _messages(cas, wid)), await _messages(cas, wid)


async def test_garder_sans_conflit_ne_fait_rien(db_session, base_essai):
    cas, wid = await _installer_au_nom_seul(db_session, base_essai)
    assert await A.garder_la_retouche(cas.org, wid, "accueil", cas.user.id) is False
