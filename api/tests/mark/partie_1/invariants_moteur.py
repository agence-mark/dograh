"""[.mark] Clôture du moteur, lot 2 (R-F) : les invariants de ``labo-agent-vocal/plans/modele-des-traitements/98-invariants.md`` qui se lisent dans la base.

Chaque contrôle rend la liste de ses écarts (vide = l'invariant tient). Ils servent deux fois : un test par invariant (``test_cloture_l2_invariants.py``) et le test
d'enchaînements au hasard (``test_cloture_l2_enchainements.py``), qui les appelle tous après chaque pas. Les contrôles lisent ; ils n'écrivent jamais.
"""

from __future__ import annotations

from typing import Any

# Une commande que le restaurant n'a jamais reçue, annulée pour une de ces causes, ne le dérange jamais (P3, CMD-1 ; glossaire § C)
CAUSES_SANS_ALERTE = ("client", "remplacee", "changement_non_fait")
# Statuts où une commande n'est plus « vivante »
FINAUX = ("annulee", "refusee", "echec")


async def inv1_une_commande_vivante_par_appel(c: Any, appels: list[str]) -> list[str]:
    """INV-1 (P2, I1) : au plus une commande vivante par appel FINI (``appels`` : ceux dont la fin a été jouée)."""
    lignes = await c.fetch(
        "SELECT appel_id, count(*) AS n FROM mark.resto_commande WHERE appel_id = ANY($1::text[]) AND statut <> ALL($2::text[]) GROUP BY appel_id HAVING count(*) > 1",
        list(appels), list(FINAUX))
    return [f"INV-1 : l'appel {r['appel_id']} a {r['n']} commandes vivantes" for r in lignes]


def inv2_une_seule_fois_en_caisse(recues: list[Any]) -> list[str]:
    """INV-2 (P2, I2) : une commande part en caisse une seule fois. ``recues`` : les envois que la caisse d'essai a reçus (``PriseTest.recues``)."""
    numeros = [str(_numero_de(x)) for x in recues]
    doubles = sorted({n for n in numeros if numeros.count(n) > 1})
    return [f"INV-2 : la commande {n} est partie {numeros.count(n)} fois en caisse" for n in doubles]


def _numero_de(envoi: Any) -> Any:
    if isinstance(envoi, dict):
        return envoi.get("numero") or envoi.get("ref") or envoi
    if isinstance(envoi, (tuple, list)) and envoi:
        return envoi[0]
    return getattr(envoi, "numero", envoi)


async def inv4_une_annulee_ne_revit_jamais(c: Any) -> list[str]:
    """INV-4 (CMD-2, I4) : une commande ``annulee`` ne change plus jamais de statut (le journal ``resto_journal`` garde chaque écriture)."""
    lignes = await c.fetch(
        "SELECT ligne_id, apres ->> 'statut' AS vers FROM mark.resto_journal WHERE objet = 'resto_commande' AND operation = 'update' "
        "AND avant ->> 'statut' = 'annulee' AND apres ->> 'statut' <> 'annulee'")
    return [f"INV-4 : la commande {r['ligne_id']} est passée de « annulee » à « {r['vers']} »" for r in lignes]


async def inv20_jamais_alerte_pour_une_jamais_recue(c: Any) -> list[str]:
    """INV-20 (P3, I5) : aucune alerte posée (``resto_alerte``) sur une commande jamais envoyée que le client a annulée, qui a été remplacée, ou dont le changement
    ne s'est pas fait.
    Attendu changé par décision (R-G 1 du coordinateur, 03/12 22 h 13 ; INV-20, INV-23) : seules comptent les alertes posées après le dernier « oui » (``a.id`` au-dessus de
    ``derniere_alerte_avant_le_oui``, 068) ; une alerte d'avant, gardée au portail par le nouveau « oui », a été dite pour la version d'avant. Vérification de remplacement :
    ``test_cloture_l3_a1b_inv20_apres_le_dernier_oui`` (une alerte posée après le « oui » est toujours comptée)."""
    lignes = await c.fetch(
        "SELECT k.numero, k.cause_annulation, a.raison FROM mark.resto_alerte a JOIN mark.resto_commande k ON k.numero = a.numero "
        "WHERE k.statut = 'annulee' AND k.cause_annulation = ANY($1::text[]) AND k.envoyee_le IS NULL AND k.ref_fournisseur IS NULL "
        "AND a.id > coalesce(k.derniere_alerte_avant_le_oui, 0) "
        "AND NOT EXISTS (SELECT 1 FROM mark.resto_ticket t WHERE t.numero = k.numero)",
        list(CAUSES_SANS_ALERTE))
    return [f"INV-20 : alerte « {r['raison']} » sur la commande {r['numero']}, annulée ({r['cause_annulation']}) sans avoir jamais été reçue" for r in lignes]


async def inv22a_une_alerte_par_cause_et_par_commande(c: Any) -> list[str]:
    """INV-22, première moitié (CMD-9) : une marque par (commande, raison, appel, accord).
    Attendu changé par décision (coordinateur, 03/12 23 h 05, INV-23 + CMD-9) : une alerte par cause, par commande, par appel ET par accord (``resto_alerte.accord``, 068) ;
    vérification de remplacement : ``test_cloture_l3_a1b_une_alerte_par_accord`` (deux alertes du même accord restent une faute)."""
    lignes = await c.fetch(
        "SELECT numero, raison, appel_id, count(*) AS n FROM mark.resto_alerte GROUP BY numero, raison, appel_id, accord HAVING count(*) > 1")
    return [f"INV-22 : {r['n']} alertes « {r['raison']} » sur la commande {r['numero']}" for r in lignes]


async def inv22b_une_alerte_par_appel_pour_les_lignes_non_accordees(c: Any) -> list[str]:
    """INV-22, seconde moitié (CMD-5, R3/R4) : au plus une alerte « accord retiré » par appel pour ses lignes non accordées.
    Attendu changé par décision (coordinateur, 03/12 23 h 05) : par appel ET par accord : seules comptent les alertes de l'accord en cours de leur ligne (celles d'avant
    son dernier nouveau « oui » restent au portail) ; vérification de remplacement : ``test_cloture_l3_a1b_une_alerte_par_accord``."""
    lignes = await c.fetch(
        "SELECT k.appel_id, count(*) AS n FROM mark.resto_alerte a JOIN mark.resto_commande k ON k.numero = a.numero "
        "WHERE a.raison = 'accord_retire' AND k.appel_id IS NOT NULL AND a.accord = coalesce(k.derniere_alerte_avant_le_oui, 0) GROUP BY k.appel_id HAVING count(*) > 1")
    return [f"INV-22 : l'appel {r['appel_id']} a déclenché {r['n']} alertes « accord retiré »" for r in lignes]


async def inv31_une_reservation_vivante_par_appel(c: Any) -> list[str]:
    """INV-31 (R-2, RI2) : au plus une réservation vivante prise par l'agent par appel."""
    lignes = await c.fetch(
        "SELECT appel_id, count(*) AS n FROM mark.resto_reservation WHERE appel_id IS NOT NULL AND cree_par = 'agent' AND statut <> 'annulee' "
        "GROUP BY appel_id HAVING count(*) > 1")
    return [f"INV-31 : l'appel {r['appel_id']} a {r['n']} réservations vivantes" for r in lignes]


async def inv33_une_reservation_annulee_ne_revit_jamais(c: Any) -> list[str]:
    """INV-33 (RI5, RI6) : une réservation ``annulee`` ne change plus de statut."""
    lignes = await c.fetch(
        "SELECT ligne_id, apres ->> 'statut' AS vers FROM mark.resto_journal WHERE objet = 'resto_reservation' AND operation = 'update' "
        "AND avant ->> 'statut' = 'annulee' AND apres ->> 'statut' <> 'annulee'")
    return [f"INV-33 : la réservation {r['ligne_id']} est passée de « annulee » à « {r['vers']} »" for r in lignes]


async def tous_les_controles(c: Any, *, appels_finis: list[str], recues: list[Any], sauf: tuple[str, ...] = ()) -> list[str]:
    """Tous les contrôles lisibles dans la base, après un pas. ``sauf`` : les invariants que le lot 3 doit encore rendre tenus (``ECARTS_CONNUS``), écartés
    nommément pour que le test au hasard trouve les AUTRES croisements ; chacun a son test rouge dans ``test_cloture_l2_invariants.py``."""
    ecarts: list[str] = []
    for nom, controle in (
        ("INV-1", lambda: inv1_une_commande_vivante_par_appel(c, appels_finis)),
        ("INV-4", lambda: inv4_une_annulee_ne_revit_jamais(c)),
        ("INV-20", lambda: inv20_jamais_alerte_pour_une_jamais_recue(c)),
        ("INV-22a", lambda: inv22a_une_alerte_par_cause_et_par_commande(c)),
        ("INV-22b", lambda: inv22b_une_alerte_par_appel_pour_les_lignes_non_accordees(c)),
        ("INV-31", lambda: inv31_une_reservation_vivante_par_appel(c)),
        ("INV-33", lambda: inv33_une_reservation_annulee_ne_revit_jamais(c)),
    ):
        if nom not in sauf:
            ecarts += await controle()
    if "INV-2" not in sauf:
        ecarts += inv2_une_seule_fois_en_caisse(recues)
    return ecarts
