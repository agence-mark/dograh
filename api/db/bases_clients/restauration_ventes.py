"""[.mark] La meilleure vente de chaque catégorie (conseil au client qui hésite, D1 et D3 du 30/11 ; lue aussi par la vente additionnelle, D7) : UNE fonction,
jamais recalculée ailleurs (CO-7, piège 6).

- ``meilleures_ventes`` : les quantités vendues par code de caisse, en UNE requête filtrée par l'établissement dans la requête (P17, INV-53) ;
- ``gagnants_par_categorie`` : les produits gagnants d'une carte, fonction pure (aucune base, aucune heure).

Ce qui compte (CO-6, piège 24) : les statuts vivants hors ``retenue`` (comme la purge), jamais une ligne offerte, jamais une commande remplacée par une
autre qui compte elle-même (sinon un changement compte deux fois ; une neuve en échec laisse l'ancienne compter, décision du 04/12 12 h 28). La meilleure vente se calcule, elle ne se stocke pas.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import asyncpg

from api.db.bases_clients.instantane import stable
from api.db.bases_clients.restauration_purge import HORS_VENTE  # T29 : la seule liste de ce qui n'est pas une vente (piège 6), celle de la purge
from api.db.bases_clients.restauration_reglage import reglages_du_module

# L'ancienneté du site (CO-6) : sa première commande, encore en détail ou déjà purgée. La purge de nuit efface le détail après 30 jours et garde une
# ligne de ``resto_recap_jour`` par jour, par site et par mode (décision du coordinateur du 04/12 « purge à 30 jours », Q-N7) ; un jour du récapitulatif
# compte depuis son début, dans le fuseau du site ; le mode ``reservation`` n'est pas une commande.
PREMIERE_COMMANDE = (
    "least((SELECT min(p.cree_le) FROM mark.resto_commande p WHERE p.site_id = $1), "
    "(SELECT min(j.jour)::timestamp AT TIME ZONE (SELECT s.fuseau FROM mark.site s WHERE s.id = $1) "
    "FROM mark.resto_recap_jour j WHERE j.site_id = $1 AND j.mode <> 'reservation'))"
)
# Une seule requête, le site dans la requête ($2 : le début de la fenêtre) : aucune ligne tant que la première commande n'a pas PLUS de N semaines.
REQUETE_DES_VENTES = (
    "SELECT l.code_caisse, sum(l.quantite)::int AS n "
    "FROM mark.resto_commande_ligne l JOIN mark.resto_commande c ON c.site_id = l.site_id AND c.numero = l.numero "
    f"WHERE c.site_id = $1 AND c.cree_le >= $2 AND c.cree_le <= $3 AND c.statut NOT IN {HORS_VENTE} AND NOT l.offerte "
    f"AND {PREMIERE_COMMANDE} < $2 "  # CO-6 : PLUS de N semaines (borne stricte, 04/12 12 h 42)
    # Décision du coordinateur (04/12 12 h 28) : l'ancienne n'est écartée que si la neuve qui la remplace compte elle-même (neuve en échec : l'ancienne compte)
    f"AND NOT EXISTS (SELECT 1 FROM mark.resto_commande r WHERE r.site_id = c.site_id AND r.remplace = c.numero AND r.statut NOT IN {HORS_VENTE}) "
    "GROUP BY l.code_caisse"
)


async def meilleures_ventes(connexion: asyncpg.Connection, etablissement_id: int, moment: datetime) -> dict[str, int]:
    """``{code_caisse: quantité}`` vendue sur les N dernières semaines avant ``moment`` (réglage ``meilleure_vente_semaines``) ; ``{}`` tant que la première
    commande du site (détail ou récapitulatif de la purge) n'a pas PLUS de N semaines (pile N semaines : ``{}``). Lue une fois par appel et par ``moment``
    (``stable`` ; faible de L4-2 : la clé porte le moment, un autre moment n'est jamais servi avec le résultat d'un autre), à chaque lecture hors d'un appel."""

    async def lire() -> dict[str, int]:
        semaines = (await reglages_du_module(connexion, etablissement_id))["meilleure_vente_semaines"]
        debut = moment - timedelta(weeks=semaines)
        lignes = await connexion.fetch(REQUETE_DES_VENTES, etablissement_id, debut, moment)
        return {r["code_caisse"]: r["n"] for r in lignes}

    return await stable(connexion, ("meilleures_ventes", etablissement_id, moment), lire)


def gagnants_par_categorie(carte: dict, ventes: dict[str, int]) -> set:
    """Les ``id`` des produits gagnants : par ``categorie_id``, le produit dont les déclinaisons (``code_caisse``) totalisent la plus grosse quantité ;
    à égalité, le premier dans l'ordre de ``carte["produits"]`` ; un produit sans vente n'est jamais gagnant. Un code porté deux fois par les déclinaisons
    d'un même produit compte une fois (faible de L4-2) ; un code porté par deux produits compte pour le premier dans l'ordre de la carte, comme une égalité
    (D3 ; R-G appliquée en attendant Pierre, coordinateur 05/12 03 h)."""
    meilleur: dict = {}  # categorie_id -> (quantité, id du produit)
    deja_comptes: set = set()
    for produit in carte.get("produits") or []:
        codes = {d.get("code_caisse") for d in produit.get("declinaisons") or [] if d.get("code_caisse")} - deja_comptes
        deja_comptes |= codes
        total = sum(ventes.get(code, 0) for code in codes)
        categorie = produit.get("categorie_id")
        if total > 0 and total > meilleur.get(categorie, (0, None))[0]:
            meilleur[categorie] = (total, produit["id"])
    return {ident for _total, ident in meilleur.values()}
