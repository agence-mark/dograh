"""[.mark] Module Restauration, lots 5 et 6 : les réglages de l'établissement lus pour les outils de l'agent (couche d'accès, lecture seule).

Hors des 17 fonctions du contrat (lecture de ce que le comptoir et le temps réclament) : réglages par type de commande, moyens de paiement
acceptés, prise de l'établissement. Toute requête porte l'établissement dans le ``WHERE`` ; rien n'est jamais lu d'un autre.
"""

from __future__ import annotations

import asyncpg

from api.db.bases_clients.instantane import stable, vivant
from api.db.bases_clients.restauration_commun import maintenant
from api.services.actions_communes.moyens_de_paiement import MOYENS_PAR_DEFAUT
from api.services.actions_communes.plafonds import PROPOSITIONS_MAX, QTE_MAX

PRISE_PAR_DEFAUT = "portail"  # sans liaison : le classeur est maître, il n'y a rien à envoyer


async def reglage_du_type(connexion: asyncpg.Connection, etablissement_id: int, type_: str) -> dict | None:
    """La ligne de réglage d'un type de commande (``emporter``, ``livraison``, ``sur_place``, ``reservation``), ou ``None``."""
    r = (await vivant(connexion, etablissement_id, await maintenant(connexion))).types.get(type_)  # lot 5 : l'état vivant (pause, délai)
    return dict(r) if r else None


async def types_de_commande_eteints(connexion: asyncpg.Connection, etablissement_id: int, possibles: tuple[str, ...]) -> set[str]:
    """Les types de commande que l'établissement a éteints (``ouvert`` faux sur sa ligne de réglage), parmi ``possibles`` : ce qu'il ne prend
    jamais (un restaurant sans salle). Un type sans ligne, ou en pause, n'en fait pas partie."""
    types = (await vivant(connexion, etablissement_id, await maintenant(connexion))).types
    return {t for t, r in types.items() if t in possibles and not r["ouvert"]}


async def reglages_de_l_enregistrement(connexion: asyncpg.Connection, etablissement_id: int, *, relire: bool = False) -> dict:
    """Tout ce que l'enregistrement d'une commande lit des réglages, en UNE lecture de la ligne : ``{moyens_paiement, plafond_titre, titre_alcool_exclu,
    titre_sans_rendu, notes_libres, prefixe_numero_court, module}`` (``module`` : les réglages du module en entier). ``relire`` : lue à la base maintenant,
    jamais celle gardée pour l'appel (l'enregistrement refuse selon ce que le restaurant a réglé pendant l'appel)."""
    r = await ligne_de_reglage(connexion, etablissement_id, relire=relire)
    module = _module_de_la_ligne(r)
    return {
        "moyens_paiement": list(r["moyens_paiement"]) if r else list(MOYENS_PAR_DEFAUT),
        "plafond_titre": r["plafond_titre_restaurant"] if r else None,
        "titre_alcool_exclu": module["titre_alcool_exclu"], "titre_sans_rendu": module["titre_sans_rendu"], "notes_libres": module["notes_libres"],
        "prefixe_numero_court": (r["prefixe_numero_court"] if r else "") or "", "module": module,
    }


async def reglages_de_paiement(connexion: asyncpg.Connection, etablissement_id: int) -> dict:
    """``{moyens_paiement, plafond_titre, titre_alcool_exclu, titre_sans_rendu, notes_libres}`` : ce que l'établissement accepte (carte et espèces tant que rien n'est réglé)."""
    tout = await reglages_de_l_enregistrement(connexion, etablissement_id)
    return {cle: tout[cle] for cle in ("moyens_paiement", "plafond_titre", "titre_alcool_exclu", "titre_sans_rendu", "notes_libres")}


async def prise_de_l_etablissement(connexion: asyncpg.Connection, etablissement_id: int) -> str:
    """Le nom de la prise attachée à l'établissement (la fiche de liaison), ``portail`` sans liaison."""
    async def lire() -> str | None:
        return await connexion.fetchval("SELECT prise FROM mark.resto_liaison WHERE site_id = $1", etablissement_id)

    return await stable(connexion, ("prise", etablissement_id), lire) or PRISE_PAR_DEFAUT


async def ligne_de_reglage(connexion: asyncpg.Connection, etablissement_id: int, *, relire: bool = False) -> asyncpg.Record | None:
    """La ligne de réglage de l'établissement (paiement, module) : lue une fois par appel (lot 5), à chaque lecture hors d'un appel ; ``relire`` : toujours à la base."""

    async def lire() -> asyncpg.Record | None:
        return await connexion.fetchrow("SELECT * FROM mark.resto_reglage WHERE site_id = $1", etablissement_id)

    return await lire() if relire else await stable(connexion, ("reglage", etablissement_id), lire)


SOURCES_REGLABLES = ("carte", "ruptures", "etat", "horaires")  # les objets que le comptoir lit chez la caisse et qu'un restaurant peut tenir ici
PAR_DEFAUT_DU_MODULE: dict = {
    "pause_caisse_pause_telephone": True, "sources": {}, "numero_mode": "aucun", "prefixe_mixte": "MIX",
    "notes_libres": True, "titre_alcool_exclu": True, "titre_sans_rendu": True,
    "moities_prix": "plus_chere",  # lot 10 (RET6) : la règle de prix des moitiés de l'établissement
    # Lot 15 (INF4, INF6, D22) : le texte d'allergie du restaurant, le halal de l'établissement, et le choix « renvoyer vers le restaurant » (éteint par défaut)
    "consigne_allergie": None, "halal_restaurant": False, "allergies_renvoyees_au_restaurant": False,
    # Lot 8b-1a (E11) : le délai du filet du rattrapage pour une commande « retenue » d'un appel terminé sans fin jouée ; le même défaut que la migration 054
    "filet_retenue_min": 2,
    # Clôture lot 3 (R2 du réaudit, Pierre 02/12) : minutes après lesquelles une alerte marquée mais jamais confirmée (processus arrêté) est reprise ; le défaut de la 063
    "reprise_de_l_alerte_min": 5,
    # Clôture lot 3, écart 9 (DC-2, RE-9) : la quantité maximale d'un article et le nombre de propositions ; les valeurs d'avant (migration 066), écrites une seule fois dans ``plafonds``
    "quantite_max": QTE_MAX, "nombre_de_propositions": PROPOSITIONS_MAX,
    # Clôture lot 3, écart 9, deuxième tranche (DC-2) : la tolérance de l'heure voulue (minutes) et le nombre de communes livrées citées hors zone ; les valeurs d'avant
    # (migration 070), écrites ici seulement
    "tolerance_heure_voulue_min": 1, "communes_livrees_max": 8,
    # Clôture lot 3, P14 (migration 072) : SMS et courriel d'alerte au restaurant, éteints par défaut (le portail, le ticket des graves et les pannes à .mark n'en dépendent pas)
    "sms_au_restaurant": False, "courriel_au_restaurant": False,
    # Lot 4, L4-2 : les semaines de ventes de la meilleure vente calculée (``restauration_ventes``) ; D3 du conseil (30/11) ; le même défaut que la migration 073
    "meilleure_vente_semaines": 4,
    # Lot 4, L4-7 (vente additionnelle, C1 ; P11) : le seuil « il manque peu » de la livraison offerte, en centimes ; le même défaut que la migration 076 (jamais NULL)
    "vente_seuil_gratuite_centimes": 500,
    # Tranche 10B-c : les textes du ticket d'une commande modifiée (la marque en tête de la note, le mot du remplacement devant le numéro remplacé, le texte quand
    # aucun article ne change, le mot d'un ingrédient retiré), et le changement d'une commande d'un autre appel ; les mêmes défauts que la migration 058
    "marque_modification": "MODIFICATION COMMANDE EN COURS", "mot_du_remplacement": "remplace", "aucun_article_change": "aucun article changé", "mot_du_retrait": "sans",
    "changer_d_un_appel_a_l_autre": True,
}


def _module_de_la_ligne(r: asyncpg.Record | None) -> dict:
    """Les réglages du module d'une ligne de réglage déjà lue (``None`` : les valeurs par défaut)."""
    sortie = dict(PAR_DEFAUT_DU_MODULE)
    if r is not None:
        colonnes = set(r.keys())  # un Record asyncpg : ``in`` teste les valeurs, pas les colonnes
        for cle in sortie:
            if cle in colonnes and r[cle] is not None:
                sortie[cle] = r[cle]
    if isinstance(sortie["sources"], str):
        import json

        sortie["sources"] = json.loads(sortie["sources"])
    return sortie


async def reglages_du_module(connexion: asyncpg.Connection, etablissement_id: int) -> dict:
    """Les réglages du module que le comptoir lit : pause du téléphone avec la caisse (T-05), sources par objet (F4), numéro court, titre-restaurant,
    notes libres. Sans ligne de réglage (ou une base pas encore montée en 030) : les valeurs par défaut, toutes celles de la migration."""
    return _module_de_la_ligne(await ligne_de_reglage(connexion, etablissement_id))


async def canaux_d_alerte_du_site(connexion: asyncpg.Connection, etablissement_id: int) -> dict[str, bool]:
    """P14 (clôture lot 3, migration 072) : les deux canaux d'alerte au restaurant que le site a allumés, relus à la base à chaque alerte (un réglage changé vaut tout de
    suite) ; sans ligne de réglage : éteints (le défaut)."""
    module = _module_de_la_ligne(await ligne_de_reglage(connexion, etablissement_id, relire=True))
    return {"sms": bool(module["sms_au_restaurant"]), "courriel": bool(module["courriel_au_restaurant"])}


async def source_tenue_ici(connexion: asyncpg.Connection, etablissement_id: int, objet: str) -> bool:
    """Vrai si l'établissement a choisi de tenir cet objet ici : le comptoir ne le lit plus chez la caisse (un objet absent suit la caisse)."""
    return (await reglages_du_module(connexion, etablissement_id))["sources"].get(objet) == "ici"
