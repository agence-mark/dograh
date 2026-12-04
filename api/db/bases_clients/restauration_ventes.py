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
from api.db.bases_clients.restauration_commun import STATUTS_MORTS
from api.db.bases_clients.restauration_reglage import reglages_du_module

HORS_VENTE = [*STATUTS_MORTS, "retenue"]  # T29 : une ``retenue`` n'est jamais partie en caisse, ce n'est pas une vente

# L'historique ($2 : le début de la fenêtre) se lit dans la même requête : aucune ligne tant que la première commande du site est plus récente.
REQUETE_DES_VENTES = (
    "SELECT l.code_caisse, sum(l.quantite)::int AS n "
    "FROM mark.resto_commande_ligne l JOIN mark.resto_commande c ON c.site_id = l.site_id AND c.numero = l.numero "
    "WHERE c.site_id = $1 AND c.cree_le >= $2 AND c.cree_le <= $3 AND c.statut <> ALL($4::text[]) AND NOT l.offerte "
    "AND (SELECT min(p.cree_le) FROM mark.resto_commande p WHERE p.site_id = $1) < $2 "  # CO-6 : PLUS de N semaines (borne stricte, 04/12 12 h 42)
    # Décision du coordinateur (04/12 12 h 28) : l'ancienne n'est écartée que si la neuve qui la remplace compte elle-même (neuve en échec : l'ancienne compte)
    "AND NOT EXISTS (SELECT 1 FROM mark.resto_commande r WHERE r.site_id = c.site_id AND r.remplace = c.numero AND r.statut <> ALL($4::text[])) "
    "GROUP BY l.code_caisse"
)


async def meilleures_ventes(connexion: asyncpg.Connection, etablissement_id: int, moment: datetime) -> dict[str, int]:
    """``{code_caisse: quantité}`` vendue sur les N dernières semaines avant ``moment`` (réglage ``meilleure_vente_semaines``) ; ``{}`` tant que la première
    commande du site n'a pas PLUS de N semaines (pile N semaines : ``{}``). Lue une fois par appel (``stable``), à chaque lecture hors d'un appel."""

    async def lire() -> dict[str, int]:
        semaines = (await reglages_du_module(connexion, etablissement_id))["meilleure_vente_semaines"]
        debut = moment - timedelta(weeks=semaines)
        lignes = await connexion.fetch(REQUETE_DES_VENTES, etablissement_id, debut, moment, HORS_VENTE)
        return {r["code_caisse"]: r["n"] for r in lignes}

    return await stable(connexion, ("meilleures_ventes", etablissement_id), lire)


def gagnants_par_categorie(carte: dict, ventes: dict[str, int]) -> set:
    """Les ``id`` des produits gagnants : par ``categorie_id``, le produit dont les déclinaisons (``code_caisse``) totalisent la plus grosse quantité ;
    à égalité, le premier dans l'ordre de ``carte["produits"]`` ; un produit sans vente n'est jamais gagnant."""
    meilleur: dict = {}  # categorie_id -> (quantité, id du produit)
    for produit in carte.get("produits") or []:
        total = sum(ventes.get(d.get("code_caisse"), 0) for d in produit.get("declinaisons") or [] if d.get("code_caisse"))
        categorie = produit.get("categorie_id")
        if total > 0 and total > meilleur.get(categorie, (0, None))[0]:
            meilleur[categorie] = (total, produit["id"])
    return {ident for _total, ident in meilleur.values()}
