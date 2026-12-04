"""[.mark] Clôture du moteur, lot 1 (structure, 02/12) : une donnée = un sens (P10, R-B), rejoué AVANT la correction (R-A).

Sources : tables ``labo-agent-vocal/plans/modele-des-traitements/`` (``01-commande.md`` § C et D, ``99-a-valider.md``) et inventaire ``cloture/lot-1-inventaire.md``.

| Test | Case | Ce qu'il prouve |
|---|---|---|
| annuler, recommander, raccrocher avant le « oui » | CMD-1 | le restaurant n'est pas alerté pour une commande qu'il n'a jamais reçue (P3) |
| annulation confirmée, base en panne, filet sans fiche | CMD-3, CMD-4 | le filet annule la ligne sans alerte : « accord retiré » ne veut dire qu'allergie |
| la marque « accord retiré » | CMD-3 | une annulation confirmée ne la pose pas ; une allergie, si |
| l'âge de l'accord | CMD-6, R1 | poser puis défaire une alerte, dans un autre processus, ne change pas l'âge lu par le filet |
| une alerte par cause | CMD-9 | deux causes sur une même commande = deux marques ; la même cause sans appel = une seule |
| la cause d'annulation | CMD-10, CMD-16 | la liste fermée est tenue par la base ; l'annulation par le client écrit ``client`` |
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from api.db.bases_clients import restauration
from api.db.bases_clients import restauration_liaison as liaison_db
from api.db.bases_clients.restauration_commun import maintenant
from api.tests.mark.partie_1 import combinaisons as C
from api.tests.mark.partie_1.test_p1f_correctifs_audit_final_f1_version_remplacee import (
    _alertes_recues,
)
from api.tests.mark.partie_1.test_p1f_lot8_annuler_puis_recommander import (
    REGINA_DITE,
    _annuler,
)
from api.tests.mark.partie_1.test_p1f_t37_annulation_base_en_panne import (
    _enregistree,
    _lignes,
    _oui_pendant_la_panne,
)
import pytest
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")


async def _vieillir(c, appel_id: str, minutes: int) -> None:
    """Le décor : l'accord de l'appel donné il y a ``minutes``. Recule l'horloge du filet, quel que soit son nom (``maj_le`` avant la 063, ``accord_donne_le`` après)."""
    colonnes = ["maj_le"] + (["accord_donne_le"] if await c.fetchval(
        "SELECT 1 FROM information_schema.columns WHERE table_schema = 'mark' AND table_name = 'resto_commande' AND column_name = 'accord_donne_le'") else [])
    for colonne in colonnes:
        await c.execute(f"UPDATE mark.resto_commande SET {colonne} = $2::timestamptz - make_interval(mins => $3) WHERE appel_id = $1", appel_id, await maintenant(c), minutes)


async def _le_filet_sans_fiche(e, alertes: list) -> None:
    """Le filet sur l'appel de la partie, noté terminé mais SANS fiche lisible (CMD-4 : la fin d'appel n'a pas tourné, la fiche finale est perdue)."""
    from api.services.restauration.appel_et_memoire.memoire_de_l_appel import (
        EtatDeLAppel,
    )
    from api.services.restauration.caisse import rattrapage
    from api.services.restauration.caisse.prises.prise import poser_prise_de_test

    await _vieillir(e.monde.c, str(e.ctx.run_id), 60)
    await e.monde.c.execute("INSERT INTO mark.resto_liaison (site_id, prise) VALUES ($1, 'test') ON CONFLICT (site_id) DO NOTHING", e.monde.a)

    async def etats_des_appels(cles: list[str], organization_id: int) -> dict[str, EtatDeLAppel]:
        return {c: EtatDeLAppel(termine=True, au_clavier=False) for c in cles if c == str(e.ctx.run_id)}

    async def secours(_organisation, sujet, texte):
        alertes.append((sujet, texte))

    poser_prise_de_test(e.source.prise)
    try:
        await rattrapage.rattrapage_des_envois(bases=[(7, e.monde.base)], etats_des_appels=etats_des_appels, secours=secours)
    finally:
        poser_prise_de_test(None)


async def _une_retenue(c, site: int) -> uuid.UUID:
    numero = uuid.uuid4()
    await c.execute("INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, appel_id, accord_donne_le) "
                    "VALUES ($1, 'S1', $2, 'emporter', 1000, 'retenue', 'appel-s', now())",
                    numero, site)
    return numero


async def test_cmd1_annuler_recommander_raccrocher_avant_le_oui_aucune_alerte(faire_monde, monkeypatch):
    """Client « J'annule. » / Agent « Je l'annule ? » / Client « Oui… finalement, une regina. » / (l'appel coupe avant le « oui ») : rien ne part, le restaurant n'est pas dérangé."""
    alertes = _alertes_recues(monkeypatch)
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await partie.recette("E16")
    await _annuler(partie)
    await partie._executer("G1", "finalement, une regina", REGINA_DITE, C._plus(C.REGINA))
    await partie.e.finir_l_appel()
    assert partie.e.source.prise.recues == [], partie.e.source.prise.recues
    assert alertes == [], alertes


async def test_cmd4_annulation_confirmee_base_en_panne_filet_sans_fiche_annule_sans_alerte(essai_de, monkeypatch):
    """Client « Annulez ma commande. » / Agent « Je l'annule ? » / Client « Oui. » (la base tombe au changement de statut, la ligne reste ``retenue``), puis l'appel plante
    et la fiche finale est perdue : le filet ne l'envoie pas et n'alerte personne (P3), la ligne est annulée."""
    e, numero = await _enregistree(essai_de)
    await _oui_pendant_la_panne(e, monkeypatch, cible=restauration, nom="changer_statut")
    assert await _lignes(e) == [(numero, "retenue")], await _lignes(e)
    alertes: list = []
    await _le_filet_sans_fiche(e, alertes)
    assert e.source.prise.recues == [] and await _lignes(e) == [(numero, "annulee")], (e.source.prise.recues, await _lignes(e))
    assert alertes == [], alertes


async def test_cmd3_annulation_confirmee_ne_pose_pas_accord_retire(essai_de, monkeypatch):
    """La marque « accord retiré » ne dit qu'une allergie (CMD-3) : l'annulation confirmée pose sa propre marque."""
    e, numero = await _enregistree(essai_de)
    await _oui_pendant_la_panne(e, monkeypatch, cible=restauration, nom="changer_statut")
    ligne = await e.monde.c.fetchrow("SELECT accord_retire_le, annulee_par_le_client_le FROM mark.resto_commande WHERE numero = $1::uuid", numero)
    assert ligne["accord_retire_le"] is None and ligne["annulee_par_le_client_le"] is not None, dict(ligne)


async def test_cmd6_l_age_de_l_accord_survit_a_une_alerte_defaite_dans_un_autre_processus(essai_de):
    """Le filet compte l'âge depuis le dernier « oui » ; une alerte posée puis défaite (une alerte qui n'est partie par aucun canal) ne le rajeunit pas, même quand le processus
    qui l'a posée n'est plus là (aujourd'hui : mémoire ``_MAJ_LE_AVANT_LA_MARQUE`` d'un seul processus)."""
    e, numero = await _enregistree(essai_de)
    c, site = e.monde.c, e.monde.a
    await _vieillir(c, str(e.ctx.run_id), 60)
    assert await liaison_db.marquer_l_alerte_du_filet(c, site, numero)
    getattr(liaison_db, "_MAJ_LE_AVANT_LA_MARQUE", {}).clear()  # un autre processus défait la marque
    await liaison_db.defaire_l_alerte_de_la_commande(c, site, numero)
    page = await liaison_db.commandes_retenues_a_reprendre(c, site, jusqu_a=await maintenant(c) - timedelta(minutes=30))
    assert numero in [n for n, _, _ in page], page


async def test_cmd9_une_marque_par_cause_et_une_seule_sans_appel(essai_de):
    """Deux causes sur une même commande (l'ancienne non retirable, puis l'annulation d'une commande remise) : deux alertes. La même cause, sans appel : une seule."""
    e, _ = await _enregistree(essai_de)
    c, site = e.monde.c, e.monde.a
    numero = await _une_retenue(c, site)
    assert await liaison_db.marquer_l_alerte(c, site, numero, "retirer_l_ancien_ticket") is True
    assert await liaison_db.marquer_l_alerte(c, site, numero, "prete_annulee") is True
    await liaison_db.confirmer_l_alerte(c, site, numero, "prete_annulee")  # décor (clôture lot 3, R2) : l'alerte est partie, la porte confirme sa marque
    assert await liaison_db.marquer_l_alerte(c, site, numero, "prete_annulee") is False
    assert await c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE numero = $1", numero) == 2


async def test_cmd10_la_cause_d_annulation_est_une_liste_fermee_ecrite_par_changer_statut(essai_de, monkeypatch):
    """Client « Annulez ma commande. » / « Oui. » : la ligne est ``annulee``, cause ``client`` ; une cause hors liste est refusée par la base."""
    from api.tests.mark.partie_1.test_p1f_t37_annulation_base_en_panne import (
        _demander_l_annulation,
    )

    e, numero = await _enregistree(essai_de)
    q = await _demander_l_annulation(e)
    await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    assert await e.monde.c.fetchval("SELECT cause_annulation FROM mark.resto_commande WHERE numero = $1::uuid", numero) == "client"
    autre = await _une_retenue(e.monde.c, e.monde.a)
    try:
        await e.monde.c.execute("UPDATE mark.resto_commande SET statut = 'annulee', cause_annulation = 'au_hasard' WHERE numero = $1", autre)
    except Exception as erreur:  # noqa: BLE001 -- la base refuse : c'est ce qu'on prouve
        assert "cause_annulation" in str(erreur), erreur
    else:
        raise AssertionError("une cause hors liste a été acceptée")


async def test_cle_a_refaire_l_allergie_base_en_panne_puis_fin_d_appel_alerte_accord_retire(essai_de, monkeypatch):
    """Inventaire du lot 1 (R-B) : la clé ``CLE_ANNULATION_A_REFAIRE`` de la fiche avait deux sens (annulation par le client, annulation pour allergie). Client « Oui, c'est bon. »
    / « Ah, et mon fils est allergique aux noix. » / la base tombe pendant la mise de côté / l'appel finit sans nouveau « oui » : rien ne part et le restaurant est alerté
    « accord retiré » (CMD-1 : cette alerte est celle de l'allergie), jamais une annulation muette comme pour un client qui a annulé."""
    from api.tests.mark.partie_1.test_p1f_lot8_t35_filet_relit_l_accord import (
        _allergie_avec_une_base_qui_leve,
    )

    alertes = _alertes_recues(monkeypatch)
    e, _ = await _enregistree(essai_de)
    await _allergie_avec_une_base_qui_leve(e, monkeypatch)
    await e.finir_l_appel()
    assert e.source.prise.recues == [], e.source.prise.recues
    assert len(alertes) == 1 and "accord" in alertes[0][0].lower(), alertes
