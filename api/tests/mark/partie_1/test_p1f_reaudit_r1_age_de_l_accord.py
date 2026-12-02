"""[.mark] Réaudit R1 : ``accord_donne_le`` (migration 063) est l'ÂGE de l'accord que lit le filet ; ``maj_le`` redevient la seule date de dernière écriture.

Qui écrit et qui lit (R-B) :
- ``maj_le`` : écrit par le déclencheur ``resto_maj_le`` à CHAQUE écriture de la ligne (jamais rendu en arrière) ; lu par le tri des reprises d'envoi, des tickets et de « restée nouvelle ».
- ``accord_donne_le`` : écrit par le « oui » (création de la ligne, ``reecrire_la_commande``) et par chaque changement voulu par le client (``demander_l_annulation`` et son retrait) ; lu par
  le filet (``commandes_retenues_a_reprendre``, ``annulations_demandees_a_reprendre``) comme âge de l'accord. Aucune marque d'alerte ne l'écrit.
"""

from __future__ import annotations

import uuid
from datetime import timedelta

from api.db.bases_clients import connexion as schema
from api.db.bases_clients import restauration_liaison as lia
from api.services.restauration.caisse import envoi_a_la_fin as FIN
from api.services.restauration.caisse.envoi_caisse import PERDU, marquer_puis_alerter
from api.tests.mark import test_base_client as _B
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1 import test_p1f_correctifs_d1_18_porte_de_l_alerte as _M
from api.tests.mark.partie_1.test_p1f_correctifs_d1_18_porte_de_l_alerte import SecoursEnPanne, _valeur, branche_de_la_caisse, commande_en_base

application_configuree = _M.application_configuree
sans_preparation_des_organisations = _M.sans_preparation_des_organisations
seconde_base = _M.seconde_base
base_essai = _B.base_essai
base_prete = _B.base_prete


async def _retenue(cas, etab, **colonnes):
    numero = await commande_en_base(cas.base_a, etab, statut="retenue")
    c = await schema.connecter(cas.base_a)
    try:
        sets = ", ".join(f"{k} = ${i + 2}" for i, k in enumerate(colonnes))
        await c.execute(f"UPDATE mark.resto_commande SET appel_id = 'appel-r1', {sets} WHERE numero = $1", uuid.UUID(numero), *colonnes.values())
    finally:
        await c.close()
    return numero


async def test_le_filet_lit_l_age_de_l_accord_pas_la_derniere_ecriture(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    maintenant = await _valeur(cas.base_a, "SELECT now()")
    vieil_accord = await _retenue(cas, etab, accord_donne_le=maintenant - timedelta(hours=3), maj_le=maintenant)  # une marque vient d'écrire la ligne : l'accord, lui, date de 3 h
    accord_recent = await _retenue(cas, etab, accord_donne_le=maintenant, maj_le=maintenant - timedelta(hours=3))
    c = await schema.connecter(cas.base_a)
    try:
        lues = {numero for numero, _, _ in await lia.commandes_retenues_a_reprendre(c, etab, jusqu_a=maintenant - timedelta(hours=1))}
    finally:
        await c.close()
    assert vieil_accord in lues and accord_recent not in lues, (lues, vieil_accord, accord_recent)


async def test_ecriture_concurrente_entre_la_marque_et_son_retrait_n_est_pas_effacee(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    """Le client change la commande pendant l'alerte : le retrait de la marque ne remet pas ``maj_le`` en arrière (il ne l'a jamais noté)."""
    cas, etab, _ = await branche_de_la_caisse(db_session, seconde_base)
    n = await commande_en_base(cas.base_a, etab, statut="retenue")
    c = await schema.connecter(cas.base_a)
    try:
        await c.execute("UPDATE mark.resto_commande SET maj_le = now() - interval '3 hours' WHERE numero = $1", uuid.UUID(n))
        avant = await c.fetchval("SELECT maj_le FROM mark.resto_commande WHERE numero = $1", uuid.UUID(n))
    finally:
        await c.close()
    ecrivain, filet = await schema.connecter(cas.base_a), await schema.connecter(cas.base_a)
    try:
        async def alerte_qui_laisse_ecrire():
            await ecrivain.execute("UPDATE mark.resto_commande SET total = total + 100 WHERE numero = $1", uuid.UUID(n))
            return False

        r = await marquer_puis_alerter(filet, lambda: lia.marquer_l_alerte_du_filet(filet, etab, n), alerte_qui_laisse_ecrire,
                                       defaire=lambda: lia.defaire_l_alerte_de_la_commande(filet, etab, n), quoi="t")
        assert r == PERDU
        apres = await _valeur(cas.base_a, "SELECT maj_le FROM mark.resto_commande WHERE numero = $1", uuid.UUID(n))
        assert apres > avant + timedelta(hours=2), (avant, apres)
    finally:
        await ecrivain.close()
        await filet.close()


async def test_aucune_note_d_age_ne_vit_dans_le_processus(db_session, seconde_base, sans_preparation_des_organisations, application_configuree):
    assert not hasattr(lia, "_MAJ_LE_AVANT_LA_MARQUE") and not hasattr(lia, "_noter_maj_le_avant_la_marque") and not hasattr(lia, "_rendre_l_age_d_avant_la_marque")


async def test_le_oui_ecrit_l_accord_donne_le(essai_de):
    e, _ = await AC.jusqu_a_la_confirmation(essai_de)
    ligne = await e.monde.c.fetchrow("SELECT accord_donne_le, maj_le, statut FROM mark.resto_commande WHERE appel_id = $1", str(e.ctx.run_id))
    assert ligne["accord_donne_le"] is not None and ligne["accord_donne_le"] == ligne["maj_le"], dict(ligne)


async def test_la_migration_063_initialise_les_retenues_par_leur_maj_le(base_prete):
    from api.tests.mark.test_restauration_classeur_tables import DESCENTES

    c = await schema.connecter_proprietaire(base_prete)
    try:
        async with c.transaction():
            await c.execute((DESCENTES / "063-descente.sql").read_text(encoding="utf-8"))
        assert not await c.fetchval("SELECT 1 FROM information_schema.columns WHERE table_schema = 'mark' AND table_name = 'resto_commande' AND column_name = 'accord_donne_le'")
        entreprise = await c.fetchval("INSERT INTO mark.entreprise (raison_sociale) VALUES ('t') RETURNING id")
        site = await c.fetchval("INSERT INTO mark.site (entreprise_id, nom) VALUES ($1, 't') RETURNING id", entreprise)
        ancien = await c.fetchval("SELECT now() - interval '5 hours'")
        numero = uuid.uuid4()
        await c.execute("INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, telephone) VALUES ($1, 'M1', $2, 'emporter', 0, 'retenue', '+33600000009')", numero, site)
        await c.execute("UPDATE mark.resto_commande SET maj_le = $2 WHERE numero = $1", numero, ancien)
        assert await schema.appliquer_migrations(c) == [63]
        ligne = await c.fetchrow("SELECT accord_donne_le, maj_le FROM mark.resto_commande WHERE numero = $1", numero)
        assert ligne["accord_donne_le"] == ancien and ligne["maj_le"] == ancien, dict(ligne)  # la remontée n'a ni perdu ni avancé l'âge
    finally:
        await c.close()
