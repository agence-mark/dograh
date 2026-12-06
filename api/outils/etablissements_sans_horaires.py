"""[.mark] Correctifs C2, point 27 (décision C2-c) : liste, par organisation, les établissements actifs SANS ligne dans ``mark.horaire``.

Pourquoi : l'écran Établissements n'écrit que ``horaires_texte`` (du texte) ; la commande lit ``mark.horaire`` et, sans lignes, la règle 10B-f2 la refuse (« horaires non renseignés »). On ne devine pas
d'heures dans le texte : on liste ce qui manque, à lancer AVANT tout déploiement (T84), pour que l'équipe saisisse les horaires.

LECTURE SEULE (un seul SELECT). Depuis la racine du dépôt, serveur des bases clients configuré (``MARK_BASES_CLIENTS_URL``) :

    python -m api.outils.etablissements_sans_horaires

Une ligne par établissement concerné : organisation, base, clé, nom, et si du texte d'horaires existe. Code de sortie 1 s'il y en a au moins un, 0 sinon. N'affiche jamais d'adresse de serveur ni de secret.
"""

from __future__ import annotations

import asyncio
import sys
from typing import Any

import asyncpg


async def etablissements_sans_horaires(connexion: asyncpg.Connection) -> list[dict[str, Any]]:
    """Les établissements actifs d'une base client sans aucune ligne d'horaires (``horaires_texte`` : un texte est-il posé ?)."""
    lignes = await connexion.fetch(
        "SELECT s.cle, s.nom, (coalesce(btrim(s.horaires_texte), '') <> '') AS horaires_texte "
        "FROM mark.site s WHERE s.actif AND s.cle IS NOT NULL AND NOT EXISTS (SELECT 1 FROM mark.horaire h WHERE h.site_id = s.id) ORDER BY s.ordre, s.cle"
    )
    return [dict(ligne) for ligne in lignes]


async def _toutes_les_bases() -> int:
    from api.db.bases_clients.connexion import BaseClientIndisponible, connecter
    from api.services.base_client.rattachement import organisations_rattachees

    manquants = 0
    for organisation, nom_base in await organisations_rattachees():
        try:
            connexion = await connecter(nom_base)
        except BaseClientIndisponible as erreur:
            print(f"org {organisation} base {nom_base} : ILLISIBLE ({erreur})")
            manquants += 1
            continue
        try:
            for e in await etablissements_sans_horaires(connexion):
                texte = "texte posé, lignes à saisir" if e["horaires_texte"] else "aucun horaire"
                print(f"org {organisation} base {nom_base} : {e['cle']} ({e['nom']}) sans horaires saisis ({texte})")
                manquants += 1
        finally:
            await connexion.close()
    return manquants


if __name__ == "__main__":
    sys.exit(1 if asyncio.run(_toutes_les_bases()) else 0)
