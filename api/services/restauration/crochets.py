"""[.mark] Lot 8a : ce que la restauration fait quand le moteur d'appel joue les crochets des modules (``services/modules/crochets.py``).

Le moteur (voix et clavier) ne nomme plus la restauration : il joue les crochets déclarés au registre (``modules/registre.RESTAURATION``).

- ``inscrire`` (au démarrage de l'API ET de l'ouvrier) : branche l'allergie et la lecture d'un article sur le moteur commun de la commande, et inscrit les sources
  du classeur (commande, réservation) ;
- ``au_decroche`` : ``CONTEXTE`` l'ouverture lue (horaires et état de la caisse) ; ``CANAL`` le direct des appels (lot 21) ; ``MONTAGE`` le chargement de l'appel
  (lot 5 : jamais attendu à la voix, la phrase d'accueil ne l'attend pas ; attendu, borné, au clavier qui n'a pas de phrase d'accueil) ;
- ``a_chaque_tour`` (T38) : une annulation que la panne de la base a laissée à refaire (``changement.CLE_ANNULATION_A_REFAIRE``, ou la demande d'annulation d'une
  commande d'un autre appel, ``CLE_ANNULATION_DEMANDEE_A_REFAIRE``, 10B-c) est retentée en tâche, en silence,
  une tentative à la fois, bornée à ``DELAI_DE_LA_RETENTE_S`` et à ``RETENTES_PAR_APPEL`` ; rien n'attend : aucune requête ;
- ``fin_du_tour`` (clavier) : l'appel gardé entre deux tours, fermé à la fin de la partie ;
- ``fin_de_l_appel`` : la retente coupée d'abord, puis la commande de l'appel envoyée en caisse si elle a été accordée (§ 17, ``caisse/envoi_a_la_fin``), le direct fermé
  (``appel.fini``), puis la connexion de l'appel à la base du client. Sans effet double si rejouée.
"""

from __future__ import annotations

import asyncio
from typing import Any

from loguru import logger

from api.db.bases_clients.connexion import BaseClientIndisponible
from api.db.bases_clients.restauration_commun import PANNES_DE_BASE
from api.services.commande import panier as P
from api.services.commande.moteur.changement import (
    CLE_ANNULATION_A_REFAIRE,
    CLE_ANNULATION_DEMANDEE_A_REFAIRE,
    refaire_l_annulation,
)
from api.services.modules.crochets import (
    CANAL,
    CONTEXTE,
    MONTAGE,
    Decroche,
    FinDeLAppel,
    FinDeTour,
    TourDeParole,
)
from api.services.restauration.appel_et_memoire import memoire_de_l_appel
from api.services.restauration.appel_et_memoire.direct_appel import (
    DirectDeLAppel,
    preparer_le_direct,
)
from api.services.restauration.appel_et_memoire.etiquettes import (
    injecter_l_ouverture_de_la_caisse,
)
from api.services.restauration.caisse.demande_non_reglee import alerter_la_demande_non_reglee
from api.services.restauration.caisse.envoi_a_la_fin import (
    envoyer_la_commande_de_l_appel,
)
from api.services.restauration.source_commande import SourceClasseur

# Le direct de chaque appel à la voix (clé : l'identifiant de l'exécution), de son décroché à sa fin ; vidé par ``fin_de_l_appel``.
_DIRECTS: dict[str, DirectDeLAppel] = {}


def inscrire() -> None:
    import importlib

    from api.services.commande.moteur.socle import enregistrer_metier
    from api.services.restauration.carte_et_allergenes import (
        allergie_de_la_commande as allergie,
    )
    from api.services.restauration.carte_et_allergenes import conseil, voir_un_article

    enregistrer_metier(
        prealable=allergie.allergie_sans_reponse,
        faits_a_donner=allergie.poser_les_faits_de_l_allergie,
        noter_les_faits_donnes=allergie.noter_les_faits_a_dire,
        voir_un_article=voir_un_article.voir_produit,
        conseiller=conseil.conseiller,
    )
    # R-EV5 : les consignes au modèle qui nomment le restaurant (transfert d'un grand groupe, échec du transfert) sont données au mécanisme commun ici.
    from api.services.actions_communes.consignes_du_metier import enregistrer_consignes
    from api.services.restauration.consignes_des_appels import TEXTES

    enregistrer_consignes(TEXTES)
    # Lot 8c-2 (106) : les sources du classeur (commande, réservation) s'inscrivent ici, au démarrage, et non plus à l'import d'un connecteur.
    for nom in ("source_commande", "source_reservation"):
        importlib.import_module(f"api.services.restauration.{nom}")


async def au_decroche(d: Decroche) -> None:
    if d.moment == CONTEXTE:
        d.contexte = await injecter_l_ouverture_de_la_caisse(d.contexte, d.run_configs, d.organization_id, d.workflow_id, d.reglages_annonce, d.direction)
    elif d.moment == CANAL:
        direct = await preparer_le_direct(
            organisation_id=d.organization_id,
            workflow_id=d.workflow_id,
            workflow_run_id=d.run_id,
            run_configs=d.run_configs,
            cle_etablissement=d.cle_de_l_etablissement,
            contexte=d.contexte,
        )
        if direct is not None:
            d.canal = direct.composer(d.canal)
            direct.commencer()
            _DIRECTS[str(d.run_id)] = direct
    elif d.moment == MONTAGE:
        if d.au_clavier:
            await memoire_de_l_appel.charger_au_clavier(d.organization_id, d.run_id, d.run_configs, d.contexte, d.fiche)
        else:
            memoire_de_l_appel.charger_au_decroche(d.organization_id, d.run_id, d.run_configs, d.contexte, d.fiche)
    else:
        logger.error(f"[.mark] Pick-up hook: unknown moment {d.moment!r}")


DELAI_DE_LA_RETENTE_S = 1.0  # T38 : une tentative plus longue est coupée (sa connexion abandonnée) ; elle sera rejouée au tour suivant
RETENTES_PAR_APPEL = 10  # T38 : au-delà, la ligne reste à la fin de l'appel et au filet du rattrapage, qui ne l'envoient jamais (l'accord est retiré)


def _a_refaire(fiche: dict | None) -> dict[str, Any] | None:
    """Le panier quand une annulation reste à refaire : une ligne de l'appel (T38), ou la demande d'annulation d'une commande d'un autre appel (10B-c, C3)."""
    p = (fiche or {}).get(P.CLE)
    return p if isinstance(p, dict) and (p.get(CLE_ANNULATION_A_REFAIRE) or p.get(CLE_ANNULATION_DEMANDEE_A_REFAIRE)) else None


async def a_chaque_tour(t: TourDeParole) -> None:
    """T38 : à chaque parole nouvelle, la retente de l'annulation restée à refaire démarre en tâche, sans rien attendre. Rien à refaire, appel inconnu ou fermé, une tentative
    déjà en vol, une action qui tient le verrou de l'appel ou le plafond atteint : rien ne démarre, aucune requête."""
    if _a_refaire(t.fiche) is None:
        return
    appel = memoire_de_l_appel.appel_ouvert(t.run_id)
    if appel is None or appel.lieu is None or appel.verrou.locked() or appel.retentes >= RETENTES_PAR_APPEL:
        return
    if appel.retente is not None and not appel.retente.done():
        return
    appel.retente = asyncio.create_task(_retenter(appel, t.fiche, str(t.run_id)))
    appel.retente.add_done_callback(_erreur_imprevue_de_la_retente)


def _erreur_imprevue_de_la_retente(tache: asyncio.Task) -> None:
    """Récupère l'erreur imprévue d'une retente (jamais « Task exception was never retrieved ») et la journalise par son type seul : son texte peut porter une donnée de l'appel."""
    if tache.cancelled() or (erreur := tache.exception()) is None:
        return
    logger.error(f"[.mark] Cancellation retry failed unexpectedly ({type(erreur).__name__}): retried at the next turn")


async def _une_tentative(appel: memoire_de_l_appel.AppelOuvert, fiche: dict | None, appel_id: str) -> None:
    async with memoire_de_l_appel.geste_sans_attendre(appel) as prise:
        p = _a_refaire(fiche)  # relue sous le verrou : l'action qui vient de le rendre a pu redonner l'accord ou finir l'annulation
        if prise is None or p is None:
            return
        connexion, lieu = prise
        appel.retentes += 1
        await refaire_l_annulation(SourceClasseur(connexion, lieu), p, appel_id)


async def _retenter(appel: memoire_de_l_appel.AppelOuvert, fiche: dict | None, appel_id: str) -> None:
    try:
        await asyncio.wait_for(_une_tentative(appel, fiche, appel_id), DELAI_DE_LA_RETENTE_S)
    except TimeoutError:
        logger.warning("[.mark] Cancellation retry timed out: retried at the next turn")
    except (BaseClientIndisponible, *PANNES_DE_BASE) as erreur:
        logger.error(f"[.mark] Cancellation retry: the database is unavailable, retried at the next turn ({type(erreur).__name__})")
    if appel.retentes >= RETENTES_PAR_APPEL and _a_refaire(fiche) is not None:
        logger.warning("[.mark] Cancellation retry: no more retries in this call, the end of the call and the catch-up never send the order")


async def fin_du_tour(f: FinDeTour) -> None:
    await memoire_de_l_appel.fin_du_tour_au_clavier(f.run_id, termine=f.termine)


async def fin_de_l_appel(f: FinDeLAppel) -> None:
    direct = _DIRECTS.pop(str(f.run_id), None)
    await memoire_de_l_appel.arreter_la_retente(f.run_id)  # T38 : avant l'envoi, jamais une annulation en vol pendant que la caisse reçoit
    try:
        await envoyer_la_commande_de_l_appel(f.organization_id, f.run_id, f.fiche)  # ne lève jamais
        await alerter_la_demande_non_reglee(f.organization_id, f.run_id, f.fiche)  # 10B-d : ce que le client a demandé sans réponse ; ne lève jamais
        if direct is not None:
            await direct.fermer(f.fiche)
    finally:
        await memoire_de_l_appel.fermer(f.run_id)
