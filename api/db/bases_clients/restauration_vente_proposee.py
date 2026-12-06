"""[.mark] Module Restauration, vente additionnelle (lot 4 du moteur, L4-6) : chaque question de vente posée par l'agent, sa réponse et le montant ajouté.

Pour la carte de mesure du portail (migration 076, ``resto_vente_proposee`` ; F13 « toute proposition enregistrée », INV-55 ; décision « Mesure » d'Evan, 30/11).

- ``noter_une_vente_proposee`` : l'agent vient de poser une question de vente. Une seule ligne par appel et par famille (quand l'appel est connu) : la rejouer
  ne change rien (l'index unique de la 076 le garantit en base).
- ``noter_la_reponse`` : la réponse à cette question (``oui``, ``non``, ``autre_article``) et le montant ajouté ; une réponse déjà notée ne change plus.
- ``lier_a_la_commande`` : la commande enregistrée de l'appel ; la question du minimum sans réponse prend celle que le panier dit (ajouté ou non).

Toute requête porte l'établissement (``site_id``) : un site ne lit ni ne change la vente d'un autre. L'heure vient de la source d'heure de l'organisation.
Qui l'appelle : la source de la commande (``services/restauration/source_commande.py``), pour le moteur commun (``moteur/proposition.py``), et
l'enregistrement de la commande (``restauration_commande.py``), chacun sous un ``try`` : une trace ne casse jamais un appel.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

import asyncpg

from api.db.bases_clients.restauration_commun import maintenant


def _appel(appel_id: str | None) -> str | None:
    """Un appel vide n'est pas un appel connu."""
    return appel_id if appel_id is not None and appel_id.strip() else None


async def noter_une_vente_proposee(connexion: asyncpg.Connection, etablissement_id: int, appel_id: str | None, famille: str, geste: str,
                                   proposee: list[dict[str, Any]], sous_total_avant: int) -> bool:
    """Note la question de vente que l'agent vient de poser. ``True`` si une ligne est née ; ``False`` si l'appel avait déjà posé une question de
    cette famille (rejouable sans effet double)."""
    quand = await maintenant(connexion)
    ligne = await connexion.fetchval(
        "INSERT INTO mark.resto_vente_proposee (site_id, appel_id, famille, geste, proposee, sous_total_avant, proposee_le) "
        "VALUES ($1, $2, $3, $4, $5::jsonb, $6, $7) "
        "ON CONFLICT (site_id, appel_id, famille) WHERE appel_id IS NOT NULL DO NOTHING RETURNING id",
        etablissement_id, _appel(appel_id), famille, geste, json.dumps(proposee, ensure_ascii=False), max(int(sous_total_avant), 0), quand,
    )
    return ligne is not None


async def noter_la_reponse(connexion: asyncpg.Connection, etablissement_id: int, appel_id: str | None, famille: str, reponse: str, montant: int) -> bool:
    """La réponse à la question de cette famille dans cet appel. ``True`` si elle est notée ; ``False`` sans appel connu, sans question de cette famille
    dans cet établissement, ou si une réponse est déjà notée."""
    appel = _appel(appel_id)
    if appel is None:
        return False
    quand = await maintenant(connexion)
    ligne = await connexion.fetchval(
        "UPDATE mark.resto_vente_proposee SET reponse = $4, repondue_le = $5, montant_ajoute = $6 "
        "WHERE site_id = $1 AND appel_id = $2 AND famille = $3 AND reponse IS NULL RETURNING id",
        etablissement_id, appel, famille, reponse, quand, max(int(montant), 0),
    )
    return ligne is not None


async def lier_a_la_commande(connexion: asyncpg.Connection, etablissement_id: int, appel_id: str | None, numero: UUID | str, sous_total: int) -> int:
    """Pose la commande enregistrée sur les questions de l'appel qui n'en ont pas encore ; la question du minimum sans réponse prend celle du panier :
    ``oui`` si le sous-total a monté depuis la question, sinon ``non``, avec ce qui a été ajouté. Rend le nombre de lignes liées."""
    appel = _appel(appel_id)
    if appel is None:
        return 0
    quand = await maintenant(connexion)
    lignes = await connexion.fetch(
        "UPDATE mark.resto_vente_proposee SET commande_numero = $3, "
        "reponse = CASE WHEN geste = 'minimum' AND reponse IS NULL THEN CASE WHEN $4 > sous_total_avant THEN 'oui' ELSE 'non' END ELSE reponse END, "
        "repondue_le = CASE WHEN geste = 'minimum' AND reponse IS NULL THEN $5 ELSE repondue_le END, "
        "montant_ajoute = CASE WHEN geste = 'minimum' AND reponse IS NULL THEN GREATEST($4 - sous_total_avant, 0) ELSE montant_ajoute END "
        "WHERE site_id = $1 AND appel_id = $2 AND commande_numero IS NULL RETURNING id",
        etablissement_id, appel, UUID(str(numero)), int(sous_total), quand,
    )
    return len(lignes)
