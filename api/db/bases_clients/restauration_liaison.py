"""[.mark] Module Restauration, lots 9 et 10 : la couche d'accès de la LIAISON à la caisse (hors des 17 fonctions du contrat du classeur).

Le seul endroit, avec les autres ``restauration*.py``, où l'on écrit dans ``resto_liaison``, ``resto_liaison_acces``, ``resto_etat_caisse`` (côté
caisse), ``resto_message_recu``, ``resto_imprimante`` et ``resto_ticket``. Toute requête porte l'établissement dans le ``WHERE`` ; rien n'est
jamais lu ni écrit pour un autre. Jamais un secret ici : ``resto_liaison_acces`` ne garde que la RÉFÉRENCE du jeton (rangé dans le coffre
d'identifiants de Dograh) et ``resto_imprimante`` que l'empreinte du jeton de l'imprimante. L'heure vient de ``horloge`` (D6).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, time, timedelta
from typing import Any

import asyncpg

from api.db.bases_clients import horaires_caisse
from api.db.bases_clients.restauration_reglage import reglages_du_module
from api.db.bases_clients.restauration_commun import (
    Resultat,
    maintenant,
    poser_session,
    prendre_le_numero_du_jour,
    remplacee_par_une_neuve_vivante,
)

ETATS_DE_LIAISON = ("aucune", "ok", "erreur", "rompue")
# Les codes d'erreur de la liaison : une liste fermée, jamais le texte d'un fournisseur (la colonne est bornée à 80).
CODES_D_ERREUR = frozenset(
    {"caisse_injoignable", "jeton_refuse", "limite_atteinte", "reponse_inattendue", "abonnement_echoue", "import_echoue", "papier", "capot", "imprimante_erreur"}
)
CODES_D_AVERTISSEMENT = frozenset({"horaires_differents", "carte_sans_code", "etat_inconnu"})


async def cle_du_site(connexion: asyncpg.Connection, etablissement_id: int) -> str | None:
    """La ``cle`` de l'établissement (celle que le lien point de vente de la base de Dograh désigne)."""
    return await connexion.fetchval("SELECT cle FROM mark.site WHERE id = $1", etablissement_id)


async def site_par_cle(connexion: asyncpg.Connection, cle: str) -> int | None:
    return await connexion.fetchval("SELECT id FROM mark.site WHERE cle = $1", cle)


# --------------------------------------------------------------------------- la liaison


def _liaison(r: asyncpg.Record | None) -> dict | None:
    if r is None:
        return None
    return {
        "prise": r["prise"], "point_de_vente": r["point_de_vente"], "etat": r["etat"], "derniere_erreur": r["derniere_erreur"],
        "derniere_synchro": r["derniere_synchro"], "mode_passif": r["mode_passif"], "derniere_releve": r["derniere_releve"],
        "avertissements": list(r["avertissements"] or []), "alerte_sans_reponse_min": r["alerte_sans_reponse_min"], "releve_messages_min": r["releve_messages_min"],
    }


async def liaison(connexion: asyncpg.Connection, etablissement_id: int) -> dict | None:
    return _liaison(await connexion.fetchrow("SELECT * FROM mark.resto_liaison WHERE site_id = $1", etablissement_id))


async def liaisons_de(connexion: asyncpg.Connection, prise: str) -> list[dict]:
    """Toutes les liaisons de cette prise de la base (la veille et le rattrapage parcourent les établissements)."""
    lignes = await connexion.fetch("SELECT site_id, * FROM mark.resto_liaison WHERE prise = $1 ORDER BY site_id", prise)
    return [{"etablissement_id": r["site_id"], **_liaison(r)} for r in lignes]


async def poser_liaison(
    connexion: asyncpg.Connection, etablissement_id: int, prise: str, point_de_vente: str | None, etat: str, *, erreur: str | None = None,
    source: str = "mark", auteur: str = "liaison"
) -> None:
    if etat not in ETATS_DE_LIAISON or (erreur is not None and erreur not in CODES_D_ERREUR):
        raise ValueError(f"Liaison hors liste : {etat!r} {erreur!r}")
    maintenant_ = await maintenant(connexion)
    async with connexion.transaction():
        await poser_session(connexion, source, auteur)
        await connexion.execute(
            "INSERT INTO mark.resto_liaison (site_id, prise, point_de_vente, etat, derniere_erreur, derniere_synchro, maj_le) VALUES ($1, $2, $3, $4, $5, $6, $7) "
            "ON CONFLICT (site_id) DO UPDATE SET prise = EXCLUDED.prise, point_de_vente = EXCLUDED.point_de_vente, etat = EXCLUDED.etat, "
            "derniere_erreur = EXCLUDED.derniere_erreur, derniere_synchro = COALESCE(EXCLUDED.derniere_synchro, resto_liaison.derniere_synchro), maj_le = EXCLUDED.maj_le",
            etablissement_id, prise, point_de_vente, etat, erreur, maintenant_ if etat == "ok" else None, maintenant_,
        )


async def marquer_la_liaison(
    connexion: asyncpg.Connection, etablissement_id: int, etat: str, erreur: str | None = None, *, synchro: bool = False
) -> bool:
    """Change l'état de la liaison (``ok``, ``erreur``, ``rompue``) ; ``True`` si l'état a CHANGÉ (le flux n'est émis qu'alors)."""
    if etat not in ETATS_DE_LIAISON or (erreur is not None and erreur not in CODES_D_ERREUR):
        raise ValueError(f"Liaison hors liste : {etat!r} {erreur!r}")
    maintenant_ = await maintenant(connexion)
    async with connexion.transaction():
        await poser_session(connexion, "mark", "liaison")
        avant = await connexion.fetchval("SELECT etat FROM mark.resto_liaison WHERE site_id = $1 FOR UPDATE", etablissement_id)
        if avant is None:
            return False
        await connexion.execute(
            "UPDATE mark.resto_liaison SET etat = $2, derniere_erreur = $3, derniere_synchro = CASE WHEN $4 THEN $5 ELSE derniere_synchro END, maj_le = $5 "
            "WHERE site_id = $1",
            etablissement_id, etat, erreur, synchro, maintenant_,
        )
    return avant != etat


async def poser_la_veille(connexion: asyncpg.Connection, etablissement_id: int, *, passif: bool | None = None, releve: bool = False, avertissements: list[str] | None = None) -> None:
    if avertissements is not None and not set(avertissements) <= CODES_D_AVERTISSEMENT:
        raise ValueError(f"Avertissement hors liste : {avertissements!r}")
    maintenant_ = await maintenant(connexion)
    async with connexion.transaction():
        await poser_session(connexion, "mark", "liaison")
        await connexion.execute(
            "UPDATE mark.resto_liaison SET mode_passif = COALESCE($2, mode_passif), derniere_releve = CASE WHEN $3 THEN $5 ELSE derniere_releve END, "
            "avertissements = COALESCE($4, avertissements), maj_le = $5 WHERE site_id = $1",
            etablissement_id, passif, releve, avertissements, maintenant_,
        )


async def supprimer_la_liaison(connexion: asyncpg.Connection, etablissement_id: int) -> None:
    async with connexion.transaction():
        await poser_session(connexion, "mark", "liaison")
        await connexion.execute("DELETE FROM mark.resto_liaison_acces WHERE site_id = $1", etablissement_id)
        await connexion.execute("DELETE FROM mark.resto_liaison WHERE site_id = $1", etablissement_id)


# --------------------------------------------------------------------------- l'accès (la référence du jeton, jamais sa valeur)


async def poser_acces(connexion: asyncpg.Connection, etablissement_id: int, credential_uuid: str) -> None:
    maintenant_ = await maintenant(connexion)
    await connexion.execute(
        "INSERT INTO mark.resto_liaison_acces (site_id, credential_uuid, maj_le) VALUES ($1, $2, $3) "
        "ON CONFLICT (site_id) DO UPDATE SET credential_uuid = EXCLUDED.credential_uuid, maj_le = EXCLUDED.maj_le",
        etablissement_id, credential_uuid, maintenant_,
    )


async def acces(connexion: asyncpg.Connection, etablissement_id: int) -> str | None:
    """La référence du jeton (``credential_uuid`` du coffre de Dograh) de CET établissement."""
    return await connexion.fetchval("SELECT credential_uuid FROM mark.resto_liaison_acces WHERE site_id = $1", etablissement_id)


# --------------------------------------------------------------------------- l'état que la caisse porte


def _heure_du_cutoff(brut: Any) -> time | None:
    """Le ``cutoff_time`` du point de vente (« HH:MM ») ; ``None`` quand la caisse ne le dit pas ou l'écrit mal (le code garde alors 06:00)."""
    try:
        return time.fromisoformat(str(brut).strip()) if brut else None
    except ValueError:
        return None


async def poser_etat_de_la_caisse(connexion: asyncpg.Connection, etablissement_id: int, etat: dict[str, Any], *, horaires: dict | None = None) -> bool:
    """Écrit ``resto_etat_caisse`` d'après ``etat_de_hubrise`` (mode, minutes en plus, reprise, temps de préparation). ``True`` si quelque chose a changé
    (alors ``caisse.etat`` est émis). La source est toujours la caisse : le portail l'affiche en lecture seule (E-49)."""
    if etat.get("mode") not in ("normal", "deborde", "pause"):
        raise ValueError(f"Mode de caisse hors liste : {etat.get('mode')!r}")
    maintenant_ = await maintenant(connexion)
    avant = await connexion.fetchrow("SELECT mode, minutes_en_plus, reprise, temps_preparation, horaires FROM mark.resto_etat_caisse WHERE site_id = $1", etablissement_id)
    horaires_json = None if horaires is None else json.dumps(horaires)
    async with connexion.transaction():
        await poser_session(connexion, "caisse", "caisse")
        await connexion.execute(
            "INSERT INTO mark.resto_etat_caisse (site_id, mode, minutes_en_plus, reprise, temps_preparation, horaires, cutoff_time, source, maj_le) "
            "VALUES ($1, $2, $3, $4, $5, $6::jsonb, $8, 'caisse', $7) "
            "ON CONFLICT (site_id) DO UPDATE SET mode = EXCLUDED.mode, minutes_en_plus = EXCLUDED.minutes_en_plus, reprise = EXCLUDED.reprise, "
            "temps_preparation = EXCLUDED.temps_preparation, horaires = COALESCE(EXCLUDED.horaires, resto_etat_caisse.horaires), "
            "cutoff_time = COALESCE(EXCLUDED.cutoff_time, resto_etat_caisse.cutoff_time), source = 'caisse', maj_le = EXCLUDED.maj_le",
            etablissement_id, etat["mode"], int(etat.get("minutes_en_plus") or 0), etat.get("reprise"), etat.get("temps_preparation"), horaires_json, maintenant_,
            _heure_du_cutoff(etat.get("cutoff")),
        )
    if avant is None:
        return True
    return (avant["mode"], avant["minutes_en_plus"], avant["reprise"], avant["temps_preparation"]) != (
        etat["mode"], int(etat.get("minutes_en_plus") or 0), etat.get("reprise"), etat.get("temps_preparation")
    )


async def retirer_l_etat_de_la_caisse(connexion: asyncpg.Connection, etablissement_id: int) -> None:
    """Plus de caisse : le portail et la fiche de l'établissement font de nouveau foi."""
    async with connexion.transaction():
        await poser_session(connexion, "mark", "liaison")
        await connexion.execute("DELETE FROM mark.resto_etat_caisse WHERE site_id = $1", etablissement_id)
        await horaires_caisse.notifier_le_referentiel(connexion, "caisse_retiree")  # M57 : les horaires de la fiche reprennent la main


JOURS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


async def horaires_de_l_etablissement(connexion: asyncpg.Connection, etablissement_id: int) -> dict[str, list[dict[str, str]]]:
    """Les horaires de la fiche de l'établissement (jour 1 = lundi), au format de ceux de la caisse, pour les comparer : avertir, jamais écraser."""
    sortie: dict[str, list[dict[str, str]]] = {}
    for r in await connexion.fetch("SELECT jour, ouverture, fermeture FROM mark.horaire WHERE site_id = $1 ORDER BY jour, ouverture", etablissement_id):
        sortie.setdefault(JOURS[(r["jour"] - 1) % 7], []).append({"from": r["ouverture"].strftime("%H:%M"), "to": r["fermeture"].strftime("%H:%M")})
    return sortie


# --------------------------------------------------------------------------- messages reçus (anti-doublon)


async def noter_le_message(connexion: asyncpg.Connection, fournisseur: str, identifiant: str, etablissement_id: int | None, type_: str | None) -> bool:
    """``True`` si le message est NOUVEAU (à traiter) ; ``False`` s'il a déjà été vu (ignoré : rejeu sans effet double)."""
    maintenant_ = await maintenant(connexion)
    ligne = await connexion.fetchval(
        "INSERT INTO mark.resto_message_recu (fournisseur, identifiant, site_id, type, recu_le) VALUES ($1, $2, $3, $4, $5) "
        "ON CONFLICT (fournisseur, identifiant) DO NOTHING RETURNING 1",
        fournisseur, identifiant[:200], etablissement_id, (type_ or "")[:60] or None, maintenant_,
    )
    return bool(ligne)


async def marquer_le_message_traite(connexion: asyncpg.Connection, fournisseur: str, identifiant: str) -> None:
    maintenant_ = await maintenant(connexion)
    await connexion.execute(
        "UPDATE mark.resto_message_recu SET traite_le = $3 WHERE fournisseur = $1 AND identifiant = $2", fournisseur, identifiant[:200], maintenant_
    )


async def oublier_le_message(connexion: asyncpg.Connection, fournisseur: str, identifiant: str) -> None:
    """Un traitement qui a ÉCHOUÉ ne doit pas empêcher la nouvelle tentative de la caisse : le message est de nouveau « nouveau »."""
    await connexion.execute(
        "DELETE FROM mark.resto_message_recu WHERE fournisseur = $1 AND identifiant = $2 AND traite_le IS NULL", fournisseur, identifiant[:200]
    )


# --------------------------------------------------------------------------- commandes : ce que la prise dit après l'envoi


async def poser_ref_fournisseur(connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID, ref: str | None) -> bool:
    """Écrit l'identifiant que la caisse a donné à NOTRE commande (jamais d'écrasement par du vide)."""
    if not ref:
        return False
    return bool(
        await connexion.fetchval(
            "UPDATE mark.resto_commande SET ref_fournisseur = $3 WHERE numero = $1 AND site_id = $2 AND (ref_fournisseur IS DISTINCT FROM $3) RETURNING 1",
            uuid.UUID(str(numero)), etablissement_id, ref[:120],
        )
    )


async def commande_par_ref_fournisseur(connexion: asyncpg.Connection, etablissement_id: int, ref: str) -> str | None:
    """Le numéro de NOTRE commande que la caisse connaît sous cet identifiant ; ``None`` si ce n'est pas une commande de cet établissement."""
    numero = await connexion.fetchval("SELECT numero FROM mark.resto_commande WHERE site_id = $1 AND ref_fournisseur = $2", etablissement_id, ref)
    return None if numero is None else str(numero)


async def poser_l_heure_annoncee(connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID, heure: datetime, source: str = "caisse") -> bool:
    """L'heure changée par la caisse (temps de préparation allongé). ``True`` si l'heure a changé."""
    maintenant_ = await maintenant(connexion)
    async with connexion.transaction():
        await poser_session(connexion, source, f"heure:{source}")
        return bool(
            await connexion.fetchval(
                "UPDATE mark.resto_commande SET heure_annoncee = $3, maj_le = $4 WHERE numero = $1 AND site_id = $2 AND heure_annoncee IS DISTINCT FROM $3 RETURNING 1",
                uuid.UUID(str(numero)), etablissement_id, heure, maintenant_,
            )
        )


async def enregistrer_commande_de_la_caisse(
    connexion: asyncpg.Connection, etablissement_id: int, ref: str, commande: dict[str, Any], statut: str
) -> dict | None:
    """Lot 26, M10 : une commande CRÉÉE DANS LA CAISSE (jamais par nous) entre au classeur : source ``caisse``, sans appel, vue au Rush et dans Commandes.
    ``commande`` : le format commun lu chez la caisse (mode, lignes, total, heure, création). Rejouable : une seule commande par identifiant de caisse
    (``cle_doublon`` = ``caisse:<ref>``). Elle n'est JAMAIS renvoyée à la caisse (``cree_par = 'caisse'`` : l'envoi et la reprise l'écartent). Le montant est
    celui de la caisse : lignes (suppléments compris), puis ce qui reste est écrit en frais (total plus haut) ou en remise « de la caisse » (total plus bas),
    pour que ``total = sous-total + frais - remises`` tienne toujours. Pas de fiche de client (la caisse ne donne pas de numéro). ``None`` : déjà là."""
    maintenant_ = await maintenant(connexion)
    cree_le = commande.get("cree_le") if isinstance(commande.get("cree_le"), datetime) and commande["cree_le"] <= maintenant_ else maintenant_
    lignes = [dict(l, prix=int(l["prix_unitaire"]) + int(l.get("supplements") or 0)) for l in commande.get("lignes", [])]
    sous_total = sum(l["prix"] * l["quantite"] for l in lignes)
    total = commande["total"] if commande.get("total") is not None else sous_total
    frais = max(total - sous_total, 0)
    remises = [{"nom": "Remise de la caisse", "montant": sous_total - total, "ref_caisse": None}] if total < sous_total else []
    if await connexion.fetchval("SELECT 1 FROM mark.resto_commande WHERE site_id = $1 AND cle_doublon = $2", etablissement_id, f"caisse:{ref}"[:200]):
        return None
    numero = uuid.uuid4()
    async with connexion.transaction():
        await poser_session(connexion, "caisse", "commande:caisse")
        compteur = await prendre_le_numero_du_jour(connexion, etablissement_id, maintenant_)
        prefixe = await connexion.fetchval("SELECT prefixe_numero_court FROM mark.resto_reglage WHERE site_id = $1", etablissement_id) or ""
        cree = await connexion.fetchval(
            "INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, heure_annoncee, remises, sous_total, frais, total, paiement, statut, ref_fournisseur, "
            "cree_par, cle_doublon, cree_le, maj_le) VALUES ($1, $2, $3, $4, $5, $6::jsonb, $7, $8, $9, '{}'::jsonb, $10, $11, 'caisse', $12, $13, $14) "
            "ON CONFLICT (site_id, cle_doublon) WHERE cle_doublon IS NOT NULL AND statut <> 'annulee' DO NOTHING RETURNING numero",
            numero, f"{prefixe}{compteur}", etablissement_id, commande["mode"], commande.get("heure_annoncee"), json.dumps(remises), sous_total, frais, total, statut,
            ref[:120], f"caisse:{ref}"[:200], cree_le, maintenant_,
        )
        if cree is None:
            return None  # une course : l'autre message l'a enregistrée entre-temps
        for rang, l in enumerate(lignes, start=1):
            await connexion.execute(
                "INSERT INTO mark.resto_commande_ligne (numero, site_id, rang, code_caisse, nom, prix_unitaire, quantite, note, choix, retires) "
                "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9::jsonb, $10)",
                numero, etablissement_id, rang, l.get("code_caisse") or "?", l.get("nom") or l.get("code_caisse") or "?", l["prix"], l["quantite"], l.get("note"),
                json.dumps(l.get("choix") or []), list(l.get("retires") or []),
            )
    return {"numero": str(numero), "numero_court": f"{prefixe}{compteur}", "mode": commande["mode"], "heure_annoncee": commande.get("heure_annoncee") or cree_le, "total": total}


# A3 : à moins de dix minutes de l'heure promise à la personne, une caisse qui ne répond pas prévient le restaurant sans attendre le dernier essai.
# Définie ICI (couche basse) : le calendrier des reprises et l'envoi lisent la même marge.
MARGE_AVANT_L_HEURE = timedelta(minutes=10)


# 10B-c (audit de Pierre, point 9 et second audit, point 4) : le ticket d'une commande ANNULÉE ne s'imprime pas et ne donne pas d'alerte « non imprimé ». Une commande en échec ou
# refusée garde son ticket : le ticket de secours se crée juste après son passage à ``echec`` et doit sortir.
_COMMANDE_DU_TICKET_VIVANTE = (
    "NOT EXISTS (SELECT 1 FROM mark.resto_commande c WHERE c.numero = resto_ticket.numero AND c.site_id = resto_ticket.site_id "
    "AND c.statut = 'annulee')"
)

# 10B-c (audit, risque « l'ancienne repart avant la neuve après une panne ») : une commande qu'une neuve encore valable remplace ne repart jamais ; une neuve annulée,
# refusée ou en échec ne tient plus, l'ancienne redevient envoyable (jamais perdue). La condition commune (point 8), lue par la reprise et par l'état d'une commande.
REMPLACEE_PAR_UNE_NEUVE = remplacee_par_une_neuve_vivante("resto_commande")


async def commandes_a_reprendre(connexion: asyncpg.Connection, etablissement_id: int, *, limite: int = 50) -> list[str]:
    """Les commandes de CET établissement restées ``nouvelle`` ou ``envoyee`` dont l'envoi est à reprendre : la reprise est ESPACÉE (2, 4, 8 puis 15 minutes
    après le dernier essai, selon le nombre d'essais déjà faits) pour ne pas harceler une caisse qui se remet. Une commande qui a une heure promise est AUSSI réveillée
    quand l'heure promise moins ``MARGE_AVANT_L_HEURE`` est atteinte (au plus une fois par minute), pour que le restaurant soit prévenu à temps.
    Une commande déjà arrivée chez la caisse (``ref_fournisseur``) n'est jamais reprise : elle y est, l'alerte « restée nouvelle » veille sur elle ; une commande remplacée par
    une neuve qui tient non plus (``REMPLACEE_PAR_UNE_NEUVE``). Rejouable sans effet double : la prise cherche par notre numéro avant de renvoyer."""
    maintenant_ = await maintenant(connexion)
    lignes = await connexion.fetch(
        "SELECT numero FROM mark.resto_commande WHERE site_id = $1 AND statut IN ('nouvelle', 'envoyee') "
        "AND cree_par <> 'caisse' AND ref_fournisseur IS NULL AND (dernier_essai_le <= $2::timestamptz - (LEAST(power(2, tentatives), 15) * interval '1 minute') "
        "OR (heure_annoncee IS NOT NULL AND heure_annoncee - $4::interval <= $2::timestamptz AND dernier_essai_le <= $2::timestamptz - interval '1 minute')) "
        f"AND NOT EXISTS (SELECT 1 FROM mark.resto_ticket t WHERE t.numero = resto_commande.numero) AND NOT {REMPLACEE_PAR_UNE_NEUVE} ORDER BY dernier_essai_le LIMIT $3",
        etablissement_id, maintenant_, limite, MARGE_AVANT_L_HEURE,
    )
    return [str(r["numero"]) for r in lignes]


async def compter_un_essai_rate(connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID, *, ajouter: bool = True) -> int:
    """Un essai d'envoi qui n'a pas abouti : ``tentatives`` + 1 (et ``dernier_essai_le``, qui espace la reprise ; clôture lot 1). Le PREMIER envoi (``nouvelle`` -> ``envoyee``) compte
    déjà son essai par ``changer_statut`` : ``ajouter=False`` ne fait que relire. Rend le nombre d'essais."""
    maintenant_ = await maintenant(connexion)
    return int(
        await connexion.fetchval(
            "UPDATE mark.resto_commande SET tentatives = tentatives + CASE WHEN $4 THEN 1 ELSE 0 END, dernier_essai_le = $3 WHERE numero = $1 AND site_id = $2 RETURNING tentatives",
            uuid.UUID(str(numero)), etablissement_id, maintenant_, ajouter,
        )
        or 0
    )


async def garder_le_motif_du_refus(connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID, motif: str) -> bool:
    """Lot 19 bis (N6) : le motif que la caisse a écrit en refusant la commande (``seller_notes``), gardé sur la commande (500 signes au plus, jamais écrasé par du vide). ``True`` s'il a changé."""
    motif = motif.strip()[:500]
    if not motif:
        return False
    return bool(
        await connexion.fetchval(
            "UPDATE mark.resto_commande SET motif_refus_caisse = $3 WHERE numero = $1 AND site_id = $2 AND motif_refus_caisse IS DISTINCT FROM $3 RETURNING 1",
            uuid.UUID(str(numero)), etablissement_id, motif,
        )
    )


async def garder_l_annulation_a_dire(connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID) -> bool:
    """Lot 19 bis (K5) : la commande est annulée chez nous, il reste à le dire à la caisse. Posée une fois (rejouable), et seulement pour une commande que la caisse a pu recevoir
    (un envoi tenté : ``tentatives`` > 0, ou une référence de caisse) : une commande jamais envoyée n'a rien à annuler en caisse. ``True`` si elle est (ou reste) à dire."""
    return bool(
        await connexion.fetchval(
            "UPDATE mark.resto_commande SET annulation_a_dire_le = coalesce(annulation_a_dire_le, $3) WHERE numero = $1 AND site_id = $2 AND statut = 'annulee' "
            "AND (tentatives > 0 OR ref_fournisseur IS NOT NULL) RETURNING 1",
            uuid.UUID(str(numero)), etablissement_id, await maintenant(connexion),
        )
    )


async def annulation_en_attente(connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID) -> bool:
    """10B-e (C3) : l'annulation de CETTE commande est encore à dire à la caisse (``annulation_a_dire_le`` posé) : la caisse ne l'a pas reçue, le client n'est pas encore prévenu."""
    return bool(
        await connexion.fetchval(
            "SELECT annulation_a_dire_le IS NOT NULL FROM mark.resto_commande WHERE numero = $1 AND site_id = $2", uuid.UUID(str(numero)), etablissement_id
        )
    )


async def annulation_dite_a_la_caisse(connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID) -> None:
    """La caisse a reçu l'annulation : plus rien à dire."""
    await connexion.execute(
        "UPDATE mark.resto_commande SET annulation_a_dire_le = NULL, annulation_essais = 0, annulation_essai_le = NULL WHERE numero = $1 AND site_id = $2",
        uuid.UUID(str(numero)), etablissement_id,
    )


async def compter_un_essai_d_annulation(connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID) -> int:
    """Un essai de dire l'annulation qui n'a pas abouti : ``annulation_essais`` + 1 (et l'heure, qui espace la reprise). Rend le nombre d'essais."""
    return int(
        await connexion.fetchval(
            "UPDATE mark.resto_commande SET annulation_essais = annulation_essais + 1, annulation_essai_le = $3 WHERE numero = $1 AND site_id = $2 RETURNING annulation_essais",
            uuid.UUID(str(numero)), etablissement_id, await maintenant(connexion),
        )
        or 0
    )


async def annulations_a_reprendre(connexion: asyncpg.Connection, etablissement_id: int, *, limite: int = 50) -> list[str]:
    """Les commandes de CET établissement dont l'annulation reste à dire à la caisse (et qui n'ont pas encore alerté), la reprise espacée comme celle des envois (2, 4, 8 puis
    15 minutes après le dernier essai). Rejouable sans effet double : annuler deux fois ne change rien chez la caisse (prouvé en 04)."""
    lignes = await connexion.fetch(
        f"SELECT numero FROM mark.resto_commande WHERE site_id = $1 AND annulation_a_dire_le IS NOT NULL AND {_sans_l_alerte((ALERTE_ANNULATION_PERDUE,), '$2')} "
        "AND coalesce(annulation_essai_le, annulation_a_dire_le) <= $2::timestamptz - (LEAST(power(2, annulation_essais), 15) * interval '1 minute') ORDER BY annulation_a_dire_le LIMIT $3",
        etablissement_id, await maintenant(connexion), limite,
    )
    return [str(r["numero"]) for r in lignes]


# Clôture lot 1 (063, CMD-9) : une alerte posée = une ligne de ``resto_alerte`` (commande, raison, appel), au plus une par cause. Les raisons des marques :
ALERTE_DU_FILET = "filet"  # une ``retenue`` dont l'appel n'a jamais fini
ALERTE_ACCORD_RETIRE = "accord_retire"
ALERTE_ANNULATION_PERDUE = "annulation_perdue"
ALERTE_RESTEE_NOUVELLE = "restee_nouvelle"
ALERTE_ALLERGIE = "allergie_non_transmise"
# Lot 3, CMD-5 (INV-22b) : « accord retiré » ne s'écrit qu'une fois par appel : la marque n'est posée que si aucune autre ligne du même appel n'en porte déjà une (filet de sûreté de la
# base ; le choix de la ligne se fait dans ``envoi_a_la_fin.la_ligne_de_l_alerte_accord_retire``)
_SANS_AUTRE_ACCORD_RETIRE_DE_L_APPEL = (
    "NOT EXISTS (SELECT 1 FROM mark.resto_alerte al JOIN mark.resto_commande o ON o.numero = al.numero WHERE al.raison = 'accord_retire' "
    "AND o.appel_id = resto_commande.appel_id AND o.numero <> resto_commande.numero AND al.accord = coalesce(o.derniere_alerte_avant_le_oui, 0))"
)  # décision du 03/12 23 h 05 : une par appel ET par accord (une alerte d'avant le dernier « oui » de l'autre ligne ne compte plus)


# A-1 (068) : l'appel d'une marque : celui donné, sinon celui de sa commande ($1 l'établissement, $2 la commande, $3 la raison, $4 l'appel donné). Écrit ici, jamais reçu de dehors.
# Décision du coordinateur (03/12 21 h 11) : une alerte née d'une annulation (annulation perdue, ``prete_annulee``, « retirez le ticket » d'une annulation) est rattachée à l'appel
# qui a demandé l'annulation (``annulation_demandee_par``) quand il existe, sinon à l'appel de la commande. Une seule règle, lue par la pose, la reprise, la confirmation et le retrait.
RAISONS_D_UNE_ANNULATION = (ALERTE_ANNULATION_PERDUE, "prete_annulee", "annulee_retirer_le_ticket")
# R-G 2 du coordinateur (03/12 22 h 13, même règle) : l'alerte d'une ANCIENNE version remplacée par une neuve (son annulation perdue, « retirez l'ancien ticket ») est rattachée
# à l'appel qui a écrit la neuve (la plus récente qui la remplace, une neuve encore valable d'abord), après la demande d'annulation s'il y en a une, sinon l'appel de la commande.
RAISONS_D_UNE_ANCIENNE_VERSION = (ALERTE_ANNULATION_PERDUE, "retirer_l_ancien_ticket")


def _appel_par_defaut(k: str = "resto_commande.") -> str:
    """L'expression SQL de l'appel d'une alerte sur la commande ``k`` (préfixe de la table ou de son alias) quand l'appelant n'en donne pas : les règles ci-dessus."""
    demandee = ", ".join(repr(r) for r in RAISONS_D_UNE_ANNULATION)
    ancienne = ", ".join(repr(r) for r in RAISONS_D_UNE_ANCIENNE_VERSION)
    # F55 (faibles du lot 3) : toute la chaîne ``remplace`` sous l'ancienne (A remplacée par B, B par C : C la remplace aussi), pas seulement son premier maillon
    neuve = (f"(WITH RECURSIVE d(numero, site_id, appel_id, statut, cree_le) AS (SELECT n.numero, n.site_id, n.appel_id, n.statut, n.cree_le FROM mark.resto_commande n "
             f"WHERE n.site_id = {k}site_id AND n.remplace = {k}numero UNION SELECT n.numero, n.site_id, n.appel_id, n.statut, n.cree_le FROM mark.resto_commande n "
             "JOIN d ON n.remplace = d.numero AND n.site_id = d.site_id) "
             "SELECT d.appel_id FROM d WHERE d.appel_id IS NOT NULL ORDER BY d.statut IN ('annulee', 'refusee', 'echec'), d.cree_le DESC LIMIT 1)")
    return (f"coalesce($4::text, CASE WHEN $3::text IN ({demandee}) THEN {k}annulation_demandee_par END, CASE WHEN $3::text IN ({ancienne}) THEN {neuve} END, "
            f"{k}appel_id)")


_APPEL_DE_LA_MARQUE = f"coalesce($4::text, (SELECT {_appel_par_defaut('k.')} FROM mark.resto_commande k WHERE k.site_id = $1 AND k.numero = $2))"
# Décision du coordinateur (03/12 23 h 05, INV-23 + CMD-9) : une alerte par cause, par commande, par appel ET par accord. L'accord d'une alerte est la marque du dernier nouveau
# « oui » de sa commande (``derniere_alerte_avant_le_oui``, 0 avant tout nouveau « oui ») au moment de sa pose ; il est dans la clé ``resto_alerte_une_par_cause`` (068) : après
# un nouveau « oui », la même cause s'écrit en NOUVELLE ligne, l'ancienne garde son « vu ». La pose, la reprise, la confirmation et le retrait ne lisent que l'accord en cours.
_ACCORD_DE_LA_COMMANDE = "(SELECT coalesce(k.derniere_alerte_avant_le_oui, 0) FROM mark.resto_commande k WHERE k.site_id = $1 AND k.numero = $2)"
# F54 (faibles du lot 3) : la confirmation et le retrait d'une marque ne recalculent JAMAIS son appel (la commande a pu changer entre la pose et l'envoi : une neuve annulée,
# une demande d'annulation retirée) : l'appel donné, sinon la marque de cette cause posée sur la commande, quel que soit son appel.
_SA_MARQUE = "($4::text IS NULL OR appel_id IS NOT DISTINCT FROM $4::text)"


async def ecrire_l_alerte_au_portail(connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID | None, raison: str, *, appel_id: str | None = None,
                                     allergie: str | None = None, telephone: str | None = None, detail: str | None = None) -> int | None:
    """A-1 (068, INV-23, 03 § A) : écrit l'alerte au portail, AVANT tout autre canal : une ligne de ``resto_alerte`` de CET établissement, rattachée à l'appel qui l'a causée
    (``appel_id`` ; sans appel donné, celui de la commande), sinon à la commande, sinon au téléphone du client (alerte sans commande, ``numero`` vide). Une par cause : une
    ligne déjà là (la marque posée par ``marquer_puis_alerter``, ou la même alerte redite) est reprise telle quelle. Rend son identifiant ; ``None`` : rien d'écrit (commande
    absente de cet établissement). ``raison`` est un code (``envoi_caisse.code_au_portail``).
    DS-2 (INV-12, 069) : ``allergie`` est l'allergie de la commande, pour toute raison ; la marque reprise sans allergie la reçoit (jamais une allergie déjà écrite remplacée :
    celle d'``allergie_non_transmise`` est celle de sa marque, DS-3). F41 : une ligne qui a déjà une AUTRE allergie la garde ici ; la réunion des deux est faite par l'appelant
    (``envoi_caisse.au_portail`` : ``allergie_de_l_alerte_au_portail`` puis ``poser_l_allergie_de_l_alerte_au_portail``, dans la même transaction)."""
    maintenant_ = await maintenant(connexion)
    if numero is not None:
        return await connexion.fetchval(
            "INSERT INTO mark.resto_alerte (site_id, numero, raison, appel_id, le, allergie, detail, accord) SELECT site_id, numero, $3, " + _appel_par_defaut() + ", $5, $6, $7, "
            "coalesce(derniere_alerte_avant_le_oui, 0) "
            "FROM mark.resto_commande WHERE site_id = $1 AND numero = $2 ON CONFLICT ON CONSTRAINT resto_alerte_une_par_cause "
            "DO UPDATE SET detail = coalesce(EXCLUDED.detail, resto_alerte.detail), allergie = coalesce(resto_alerte.allergie, EXCLUDED.allergie) RETURNING id",
            etablissement_id, uuid.UUID(str(numero)), raison, appel_id, maintenant_, allergie, detail)
    return await connexion.fetchval(
        "INSERT INTO mark.resto_alerte (site_id, numero, raison, appel_id, le, telephone, detail) VALUES ($1, NULL, $2, $3, $4, $5, $6) "
        "ON CONFLICT ON CONSTRAINT resto_alerte_une_par_cause DO UPDATE SET detail = coalesce(EXCLUDED.detail, resto_alerte.detail) RETURNING id",
        etablissement_id, raison, appel_id, maintenant_, telephone, detail)


async def allergie_de_l_alerte_au_portail(connexion: asyncpg.Connection, etablissement_id: int, alerte_id: int) -> str | None:
    """F41 : l'allergie que la ligne ``alerte_id`` porte, la ligne tenue jusqu'à la fin de la transaction de l'appelant (deux écritures ne se perdent pas l'une l'autre)."""
    return await connexion.fetchval("SELECT allergie FROM mark.resto_alerte WHERE id = $1 AND site_id = $2 FOR UPDATE", alerte_id, etablissement_id)


async def poser_l_allergie_de_l_alerte_au_portail(connexion: asyncpg.Connection, etablissement_id: int, alerte_id: int, allergie: str) -> None:
    """F41 : l'allergie réunie de la ligne ``alerte_id`` ; jamais celle d'``allergie_non_transmise`` (elle est dans sa clé, DS-3)."""
    await connexion.execute("UPDATE mark.resto_alerte SET allergie = $2 WHERE id = $1 AND site_id = $4 AND raison <> $3", alerte_id, allergie, ALERTE_ALLERGIE, etablissement_id)


async def noter_le_courriel_de_l_alerte(connexion: asyncpg.Connection, etablissement_id: int, alerte_id: int, parti: bool) -> None:
    """A-1 (décision du coordinateur, 03/12) : ce que le courriel de l'alerte a donné, lisible au portail (``parti`` ou ``rate``) ; le dernier essai fait foi."""
    await connexion.execute("UPDATE mark.resto_alerte SET courriel = $2 WHERE id = $1 AND site_id = $3", alerte_id, "parti" if parti else "rate", etablissement_id)


async def _poser_l_alerte(connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID, raison: str, condition: str, appel_id: str | None = None,
                          allergie: str | None = None) -> bool | None:
    """Pose la marque ``raison`` sur la commande de CET établissement qui remplit ``condition`` (SQL sur ``resto_commande``, écrit ici, jamais reçu de dehors) : ``True`` pour la
    SEULE requête qui la pose (la contrainte ``resto_alerte_une_par_cause`` tranche entre deux processus). La marque ne touche plus la commande : son âge ne bouge pas.
    DS-3 (067) : ``allergie`` (l'allergie que l'alerte dit, texte entier, jamais coupé) fait partie de la clé par son empreinte : une marque par allergie ; ``None`` pour toutes les
    autres raisons ; pour ``allergie_non_transmise``, un texte vide ou ``None`` lève ``ValueError`` (une marque d'allergie sans allergie n'a rien à garder)."""
    if raison == ALERTE_ALLERGIE and not (allergie or "").strip():
        raise ValueError("allergie_non_transmise : la marque dit l'allergie, sans texte d'allergie elle n'est pas posée (INV-11)")
    # R2 (clôture lot 3) : la marque attend sa confirmation jusqu'à ``reprendre_le`` ; une marque jamais confirmée dont l'heure est passée (le processus s'est arrêté entre la
    # marque et l'envoi) est reprise par la seule requête qui la repose
    # A-1 (068, INV-23) : la marque EST la ligne de l'alerte au portail, rattachée à l'appel qui l'a causée : sans appel donné, celui de la commande
    maintenant_ = await maintenant(connexion)
    pose = bool(await connexion.fetchval(
        "INSERT INTO mark.resto_alerte (site_id, numero, raison, appel_id, le, reprendre_le, allergie, accord) SELECT site_id, numero, $3, " + _appel_par_defaut() + ", $5, $6, $7, "
        "coalesce(derniere_alerte_avant_le_oui, 0) FROM mark.resto_commande "
        f"WHERE site_id = $1 AND numero = $2 AND ({condition}) ON CONFLICT ON CONSTRAINT resto_alerte_une_par_cause DO UPDATE SET le = EXCLUDED.le, "
        "reprendre_le = EXCLUDED.reprendre_le WHERE resto_alerte.reprendre_le IS NOT NULL AND resto_alerte.reprendre_le <= EXCLUDED.le RETURNING 1",
        etablissement_id, uuid.UUID(str(numero)), raison, appel_id, maintenant_, await _heure_de_reprise(connexion, etablissement_id, maintenant_), allergie))
    if pose:
        return True
    en_cours = await connexion.fetchval(  # ``None`` : une marque jamais confirmée attend sa reprise (l'alerte n'est peut-être jamais partie) ; ``False`` : déjà partie
        f"SELECT 1 FROM mark.resto_alerte WHERE site_id = $1 AND numero = $2 AND raison = $3 AND appel_id IS NOT DISTINCT FROM {_APPEL_DE_LA_MARQUE} AND allergie_empreinte IS NOT DISTINCT FROM md5(lower(btrim($5::text))) AND reprendre_le IS NOT NULL "
        f"AND accord = {_ACCORD_DE_LA_COMMANDE}",
        etablissement_id, uuid.UUID(str(numero)), raison, appel_id, allergie)
    return None if en_cours else False


async def _heure_de_reprise(connexion: asyncpg.Connection, etablissement_id: int, maintenant_: datetime) -> datetime:
    """R2 (clôture lot 3) : l'heure à partir de laquelle une alerte marquée maintenant et jamais confirmée est reprise (réglage ``reprise_de_l_alerte_min``)."""
    return maintenant_ + timedelta(minutes=(await reglages_du_module(connexion, etablissement_id))["reprise_de_l_alerte_min"])


async def marquer_l_alerte(connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID, raison: str, appel_id: str | None = None,
                           allergie: str | None = None) -> bool | None:
    """Pose la marque d'une alerte ``raison`` sur la commande (une par cause et par appel ; sans appel, une seule ; DS-3 : une par allergie dite) : ``True`` pour la seule requête qui la pose."""
    return await _poser_l_alerte(connexion, etablissement_id, numero, raison, "true", appel_id, allergie)


async def confirmer_l_alerte(connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID, raison: str, appel_id: str | None = None, allergie: str | None = None) -> None:
    """R2 (clôture lot 3) : l'alerte est partie ; sa marque n'est plus jamais reprise. F54 : l'appel n'est jamais recalculé (``_SA_MARQUE``)."""
    await connexion.execute(f"UPDATE mark.resto_alerte SET reprendre_le = NULL WHERE site_id = $1 AND numero = $2 AND raison = $3 AND {_SA_MARQUE} "
                            f"AND allergie_empreinte IS NOT DISTINCT FROM md5(lower(btrim($5::text))) AND accord = {_ACCORD_DE_LA_COMMANDE}", etablissement_id, uuid.UUID(str(numero)), raison, appel_id, allergie)


async def defaire_l_alerte(connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID, raison: str, appel_id: str | None = None, allergie: str | None = None) -> None:
    """Audit final (F4) : défait une marque quand l'alerte posée n'est partie par aucun canal ; le passage suivant la repose. L'âge de la commande n'a jamais bougé. F54 : l'appel
    n'est jamais recalculé (``_SA_MARQUE``) et seule une marque encore en attente est retirée (jamais la ligne d'une alerte partie)."""
    await connexion.execute(f"DELETE FROM mark.resto_alerte WHERE site_id = $1 AND numero = $2 AND raison = $3 AND {_SA_MARQUE} AND reprendre_le IS NOT NULL "
                            "AND allergie_empreinte IS NOT DISTINCT FROM md5(lower(btrim($5::text))) "
                            f"AND accord = {_ACCORD_DE_LA_COMMANDE}", etablissement_id, uuid.UUID(str(numero)), raison, appel_id, allergie)


def _sans_l_alerte(raisons: tuple[str, ...], maintenant_: str, table: str = "resto_commande", *, depuis_le_dernier_oui: bool = False) -> str:
    """Le filtre SQL « aucune de ces marques sur la commande » (raisons écrites ici, jamais reçues de dehors). R2 (clôture lot 3) : une marque jamais confirmée dont l'heure
    de reprise est passée ne compte plus (``maintenant_`` : le paramètre de la requête qui porte l'heure). ``depuis_le_dernier_oui`` (décision du 03/12 21 h 33, 068) : une
    alerte posée avant le dernier nouveau « oui » (``derniere_alerte_avant_le_oui`` de la commande) reste au portail mais ne compte plus."""
    apres_le_oui = f"AND al.id > coalesce({table}.derniere_alerte_avant_le_oui, 0) " if depuis_le_dernier_oui else ""
    return (f"NOT EXISTS (SELECT 1 FROM mark.resto_alerte al WHERE al.numero = {table}.numero AND al.raison IN ({', '.join(repr(r) for r in raisons)}) "
            f"{apres_le_oui}AND (al.reprendre_le IS NULL OR al.reprendre_le > {maintenant_}::timestamptz))")


async def marquer_l_alerte_d_annulation(connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID) -> bool | None:
    """Pose l'heure de l'alerte « annulation jamais arrivée en caisse » : ``True`` pour le SEUL appel qui la pose (une alerte par commande)."""
    return await _poser_l_alerte(connexion, etablissement_id, numero, ALERTE_ANNULATION_PERDUE, "annulation_a_dire_le IS NOT NULL")


async def commandes_retenues_a_reprendre(
    connexion: asyncpg.Connection, etablissement_id: int, *, jusqu_a: datetime, apres: tuple[datetime, str] | None = None, limite: int = 50
) -> list[tuple[str, str, datetime]]:
    """Lot 8b-1a (E11) : une page des commandes ``retenue`` de CET établissement, avec un appel, accordées avant ``jusqu_a`` : ``(numero, appel_id, âge de l'accord)``
    (clôture lot 1 : ``accord_donne_le``, obligatoire sur une ``retenue``), dans l'ordre ``(âge, numero)``, après ``apres`` (la dernière ligne de la page d'avant). Le rattrapage lit toutes les pages et n'envoie que celles dont l'appel est
    fini : une page pleine d'appels encore en cours ne cache jamais la suivante (audit 8b-1a, R2). Sans appel : jamais relue (rien ne dit qu'il est fini). Déjà alertée par le
    filet (lot 8b-1b) : plus relue."""
    de_maj, de_numero = apres if apres is not None else (None, None)
    lignes = await connexion.fetch(
        "SELECT numero, appel_id, accord_donne_le AS age FROM mark.resto_commande WHERE site_id = $1 AND statut = 'retenue' AND appel_id IS NOT NULL "
        f"AND {_sans_l_alerte((ALERTE_DU_FILET, ALERTE_ACCORD_RETIRE), '$6', depuis_le_dernier_oui=True)} AND accord_donne_le <= $2 "
        "AND ($4::timestamptz IS NULL OR (accord_donne_le, numero) > ($4::timestamptz, $5::uuid)) ORDER BY 3, numero LIMIT $3",
        etablissement_id, jusqu_a, limite, de_maj, de_numero, await maintenant(connexion),
    )
    return [(str(r["numero"]), r["appel_id"], r["age"]) for r in lignes]


async def marquer_l_alerte_du_filet(connexion: asyncpg.Connection, etablissement_id: int, numero: str, raison: str = ALERTE_DU_FILET) -> bool | None:
    """Lot 8b-1b (T24 (1)) : pose la marque d'une alerte sur une commande encore ``retenue`` (``raison`` : celle du filet, ou ``accord_retire``) ; ``True`` pour le SEUL appel
    qui la pose (une alerte par cause et par commande, clôture lot 1)."""
    return await _poser_l_alerte(connexion, etablissement_id, numero, raison, "statut = 'retenue'" + (f" AND {_SANS_AUTRE_ACCORD_RETIRE_DE_L_APPEL}" if raison == ALERTE_ACCORD_RETIRE else ""))


# 10B-c (audit de Pierre, point 2) : une neuve PARTIE (chez la caisse : relue, référencée ou imprimée), jamais une neuve tenue seulement en base
_NEUVE_PARTIE = (
    "n.statut NOT IN ('retenue', 'nouvelle', 'annulee', 'refusee', 'echec') "
    "AND (n.statut <> 'envoyee' OR n.ref_fournisseur IS NOT NULL OR EXISTS (SELECT 1 FROM mark.resto_ticket t WHERE t.numero = n.numero))"
)


async def anciennes_a_retirer(connexion: asyncpg.Connection, etablissement_id: int, *, limite: int = 50) -> list[str]:
    """10B-c (audit de Pierre, point 2) : les commandes de CET établissement encore vivantes (ni annulées, ni refusées, ni en échec, ni ``retenue``) dont une neuve qui les
    remplace (directement ou par la chaîne ``remplace``) est déjà partie : la fin de l'appel n'a pas pu les retirer (coupure entre l'envoi de la neuve et le retrait). Pas encore alertées (marque ``retirer_l_ancien_ticket``) : une
    ancienne que le filet n'a pas pu retirer n'est plus relue. Numéros longs, les plus anciennes d'abord."""
    lignes = await connexion.fetch(
        # lue depuis les neuves (index ``resto_commande_remplace_idx``), jamais en balayant toutes les commandes vivantes du site ; reprise 5 (m1) : toute la chaîne ``remplace``
        # au-dessus d'une neuve partie, pas seulement son parent (un maillon du milieu déjà annulé ne cache plus l'origine restée vivante)
        "WITH RECURSIVE chaine(numero, remplace) AS ("
        f"SELECT n.numero, n.remplace FROM mark.resto_commande n WHERE n.site_id = $1 AND n.remplace IS NOT NULL AND {_NEUVE_PARTIE} "
        "UNION SELECT p.numero, p.remplace FROM mark.resto_commande p JOIN chaine c ON p.numero = c.remplace AND p.site_id = $1 WHERE p.remplace IS NOT NULL) "
        "SELECT DISTINCT a.numero, a.maj_le FROM chaine ch JOIN mark.resto_commande a ON a.site_id = $1 AND a.numero = ch.remplace "
        f"WHERE a.statut NOT IN ('annulee', 'refusee', 'echec', 'retenue') AND {_sans_l_alerte(('retirer_l_ancien_ticket',), '$3', 'a')} "
        "ORDER BY a.maj_le, a.numero LIMIT $2",
        etablissement_id, limite, await maintenant(connexion),
    )
    return [str(r["numero"]) for r in lignes]


async def marquer_l_alerte_d_une_commande_partie(connexion: asyncpg.Connection, etablissement_id: int, numero: str, raison: str, appel_id: str | None = None) -> bool | None:
    """10B-c (audit de Pierre, points 2 et 5) : pose la marque de l'alerte ``raison`` sur une commande partie que le code ne peut plus retirer (ancienne déjà remise, annulation
    restée à poser sur une commande déjà remise) ; ``True`` pour le SEUL appel qui la pose (une alerte par cause et par commande, clôture lot 1). Jamais sur une ``retenue`` :
    elle a ses marques à elle (``marquer_l_alerte_du_filet``)."""
    return await _poser_l_alerte(connexion, etablissement_id, numero, raison, "statut <> 'retenue'" + (f" AND {_SANS_AUTRE_ACCORD_RETIRE_DE_L_APPEL}" if raison == ALERTE_ACCORD_RETIRE else ""), appel_id)


async def note_de_la_retenue(connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID) -> tuple[str | None, str | None] | None:
    """C1 (point 2 de Pierre) : ``(la note, l'appel)`` de la commande ``retenue`` de CET établissement ; ``None`` si elle n'est plus ``retenue`` (ou n'existe pas)."""
    r = await connexion.fetchrow("SELECT note, appel_id FROM mark.resto_commande WHERE site_id = $1 AND numero = $2 AND statut = 'retenue'", etablissement_id, uuid.UUID(str(numero)))
    return None if r is None else (r["note"], r["appel_id"])


async def completer_la_note_de_la_retenue(connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID, ancienne: str | None, neuve: str) -> bool:
    """C1 (point 2 de Pierre) : la note de la commande ``retenue`` passe de ``ancienne`` à ``neuve`` ; ``True`` pour la seule requête qui l'a changée (la note n'a pas bougé depuis sa lecture et la
    ligne est encore ``retenue`` : jamais une note qu'une autre fin a écrite, jamais une ligne déjà partie)."""
    pose = await connexion.fetchval(
        "UPDATE mark.resto_commande SET note = $4 WHERE site_id = $1 AND numero = $2 AND statut = 'retenue' AND note IS NOT DISTINCT FROM $3 RETURNING 1",
        etablissement_id, uuid.UUID(str(numero)), ancienne, neuve)
    return bool(pose)


async def allergies_deja_alertees(connexion: asyncpg.Connection, etablissement_id: int, numero: str, appel_id: str) -> list[str | None]:
    """DS-3 (INV-11) : les allergies que l'appel ``appel_id`` a DÉJÀ signalées au restaurant sur cette commande (marques confirmées : une marque jamais confirmée n'a peut-être rien dit,
    elle se reprend par sa propre clé), la plus ancienne d'abord. ``None`` : une marque d'avant la 067, dont l'allergie n'a jamais été écrite."""
    lignes = await connexion.fetch(
        "SELECT allergie FROM mark.resto_alerte WHERE site_id = $1 AND numero = $2 AND raison = $3 AND appel_id = $4 AND reprendre_le IS NULL ORDER BY le, id",
        etablissement_id, uuid.UUID(str(numero)), ALERTE_ALLERGIE, appel_id)
    return [r["allergie"] for r in lignes]


async def allergies_en_attente(connexion: asyncpg.Connection, etablissement_id: int, numero: str, appel_id: str) -> list[str | None]:
    """F29 (faibles du lot 3) : les allergies des marques de l'appel ``appel_id`` sur cette commande encore en attente de confirmation (``reprendre_le`` posé)."""
    lignes = await connexion.fetch(
        "SELECT allergie FROM mark.resto_alerte WHERE site_id = $1 AND numero = $2 AND raison = $3 AND appel_id = $4 AND reprendre_le IS NOT NULL ORDER BY le, id",
        etablissement_id, uuid.UUID(str(numero)), ALERTE_ALLERGIE, appel_id)
    return [r["allergie"] for r in lignes]


async def marquer_l_allergie_alertee(connexion: asyncpg.Connection, etablissement_id: int, numero: str, appel_id: str, allergie: str | None = None) -> bool | None:
    """Second audit de Pierre (point 2, reprise 5) : note que l'appel ``appel_id`` a alerté le restaurant d'une allergie dite au rappel sur cette commande ; ``True`` pour la SEULE
    requête qui la pose (une alerte par appel, par commande et par allergie dite, DS-3 : ``allergie`` est ce que l'alerte dit, que la fin de l'appel ou le filet la joue).
    Sans identifiant d'appel : ``False``, rien n'est noté."""
    if not appel_id:
        return False
    return await marquer_l_alerte(connexion, etablissement_id, numero, ALERTE_ALLERGIE, appel_id, allergie)


# 10B-c (C3) : les statuts où une annulation demandée n'a plus rien à régler (déjà finie, ou jamais passée)
_FINAUX_DE_L_ANNULATION = ("annulee", "refusee", "terminee", "echec")


async def demander_l_annulation(connexion: asyncpg.Connection, etablissement_id: int, numero: str, appel_id: str) -> bool:
    """10B-c (C3) : au « oui » d'une annulation d'une commande d'un AUTRE appel, la marque « annulation demandée par cet appel » ; rien n'est dit à la caisse pendant l'appel,
    la fin de l'appel (ou le filet) la règle. ``True`` si la commande de CET établissement porte la marque de cet appel (posée ici, ou déjà) ; une marque d'un autre appel est
    gardée (la première demande règle). ``annulation_demandee_le`` suit (clôture lot 1, 063) : le filet compte depuis la demande, comme depuis le dernier « oui » d'une retenue.
    Audit de Pierre (point 4) : la commande visée est une neuve qui en remplace une autre : la marque se pose AUSSI sur sa racine (jamais sur une commande déjà finale, la requête
    les écarte) ; second audit : même quand la neuve est partie, tant que l'appel qui l'a écrite n'a pas retiré son origine (coupure avant la fin) ; ``True`` dès qu'une des deux porte
    la marque de cet appel. Reprise 5 (relecteur 2, G1) : dans la MÊME requête, la neuve encore ``retenue`` que cet appel a écrite (``remplace`` = la commande visée ou sa racine) perd son accord
    (``annulee_par_le_client_le`` depuis la 063 : le client a annulé, aucune alerte) : un serveur mort avant la fiche finale ne la laisse plus partir en cuisine, le filet n'a qu'une porte de décision. Second audit de Pierre : sans identifiant d'appel (``""``), aucune marque n'est posée
    (une marque vide ne serait réglée par aucune fin d'appel ni aucun filet) : ``False``."""
    if not appel_id:
        return False
    poses = await connexion.fetch(
        "WITH visee AS (SELECT numero, remplace, statut, tentatives, ref_fournisseur FROM mark.resto_commande WHERE numero = $1 AND site_id = $2), "
        "cibles AS (SELECT numero FROM visee UNION SELECT remplace FROM visee WHERE remplace IS NOT NULL), "
        "neuves AS (UPDATE mark.resto_commande SET annulee_par_le_client_le = coalesce(annulee_par_le_client_le, $4) WHERE site_id = $2 AND statut = 'retenue' AND appel_id = $3 "
        "AND remplace IN (SELECT numero FROM cibles) RETURNING numero) "
        "UPDATE mark.resto_commande SET annulation_demandee_par = coalesce(annulation_demandee_par, $3), annulation_demandee_le = $4 WHERE site_id = $2 "
        "AND numero IN (SELECT numero FROM cibles) AND statut <> ALL($5::text[]) RETURNING annulation_demandee_par",
        uuid.UUID(str(numero)), etablissement_id, appel_id, await maintenant(connexion), list(_FINAUX_DE_L_ANNULATION),
    )
    return any(r["annulation_demandee_par"] == appel_id for r in poses)


async def retirer_la_demande_d_annulation(connexion: asyncpg.Connection, etablissement_id: int, numero: str, appel_id: str) -> bool:
    """10B-c (audit de Pierre, point 12) : « finalement, gardez-la » : la marque « annulation demandée par cet appel » retirée de la commande ``numero`` de CET établissement
    et de sa racine (``remplace``, marquée avec elle par ``demander_l_annulation``), en UNE requête ; une marque d'un autre appel n'est jamais touchée. ``True`` si une
    marque est retirée."""
    retirees = await connexion.fetch(
        "WITH neuves AS (UPDATE mark.resto_commande SET annulee_par_le_client_le = NULL WHERE site_id = $2 AND statut = 'retenue' AND appel_id = $3 "
        "AND annulee_par_le_client_le IS NOT NULL AND remplace IN (SELECT numero FROM mark.resto_commande WHERE numero = $1 AND site_id = $2 "
        "UNION SELECT remplace FROM mark.resto_commande WHERE numero = $1 AND site_id = $2 AND remplace IS NOT NULL) RETURNING numero) "
        "UPDATE mark.resto_commande SET annulation_demandee_par = NULL, annulation_demandee_le = NULL WHERE site_id = $2 AND annulation_demandee_par = $3 "
        "AND numero IN (SELECT numero FROM mark.resto_commande WHERE numero = $1 AND site_id = $2 "
        "UNION SELECT remplace FROM mark.resto_commande WHERE numero = $1 AND site_id = $2 AND remplace IS NOT NULL) RETURNING numero",
        uuid.UUID(str(numero)), etablissement_id, appel_id,
    )
    return bool(retirees)


async def annulation_demandee_par_un_autre_appel(connexion: asyncpg.Connection, etablissement_id: int, numero: str, appel_id: str) -> bool:
    """10B-c (audit de Pierre, R3) : la commande ``numero`` de CET établissement, ou celle qu'elle remplace, porte déjà la marque « annulation demandée » d'un AUTRE appel
    (la première demande règle). En UNE requête ; ``False`` pour une commande inconnue."""
    return bool(await connexion.fetchval(
        "SELECT EXISTS (SELECT 1 FROM mark.resto_commande WHERE site_id = $2 AND annulation_demandee_par IS NOT NULL AND annulation_demandee_par <> $3 "
        "AND numero IN (SELECT numero FROM mark.resto_commande WHERE numero = $1 AND site_id = $2 "
        "UNION SELECT remplace FROM mark.resto_commande WHERE numero = $1 AND site_id = $2 AND remplace IS NOT NULL))",
        uuid.UUID(str(numero)), etablissement_id, appel_id,
    ))


async def annulations_demandees(connexion: asyncpg.Connection, etablissement_id: int, appels: list[str]) -> list[str]:
    """10B-c (C3) : les commandes de CET établissement dont l'annulation a été demandée par l'un de ces appels et reste à régler (numéros longs, les plus anciennes d'abord)."""
    lignes = await connexion.fetch(
        "SELECT numero FROM mark.resto_commande WHERE site_id = $1 AND annulation_demandee_par = ANY($2::text[]) AND statut <> ALL($3::text[]) ORDER BY annulation_demandee_le, numero",
        etablissement_id, list(appels), list(_FINAUX_DE_L_ANNULATION),
    )
    return [str(r["numero"]) for r in lignes]


async def annulations_demandees_sur_une_commande_remise(connexion: asyncpg.Connection, etablissement_id: int, appels: list[str]) -> list[str]:
    """Second audit de Pierre (petits lus) : les commandes de CET établissement dont l'annulation a été demandée par l'un de ces appels et qui ont été REMISES (``terminee``) entre-temps :
    il n'y a plus rien à retirer, mais le restaurant doit savoir que le client l'a annulée (numéros longs, les plus anciennes d'abord)."""
    lignes = await connexion.fetch(
        "SELECT numero FROM mark.resto_commande WHERE site_id = $1 AND annulation_demandee_par = ANY($2::text[]) AND statut = 'terminee' ORDER BY annulation_demandee_le, numero",
        etablissement_id, list(appels),
    )
    return [str(r["numero"]) for r in lignes]


async def annulations_demandees_a_reprendre(
    connexion: asyncpg.Connection, etablissement_id: int, *, apres: tuple[datetime, str] | None = None, limite: int = 50
) -> list[tuple[str, str, datetime]]:
    """10B-c (C3) : le filet, une page des annulations demandées encore à régler dans CET établissement : ``(numero, appel qui l'a demandée, heure de la demande)``, dans l'ordre
    ``(heure de la demande, numero)``, après ``apres`` (la dernière ligne de la page d'avant) ; le filet ne règle que celles dont l'appel est fini (même règle que les retenues)."""
    de_maj, de_numero = apres if apres is not None else (None, None)
    lignes = await connexion.fetch(
        "SELECT numero, annulation_demandee_par, annulation_demandee_le AS demandee_le FROM mark.resto_commande WHERE site_id = $1 AND annulation_demandee_par IS NOT NULL "
        "AND statut <> ALL($2::text[]) AND ($4::timestamptz IS NULL OR (annulation_demandee_le, numero) > ($4::timestamptz, $5::uuid)) ORDER BY 3, numero LIMIT $3",
        etablissement_id, list(_FINAUX_DE_L_ANNULATION), limite, de_maj, de_numero,
    )
    return [(str(r["numero"]), r["annulation_demandee_par"], r["demandee_le"]) for r in lignes]


async def marquer_l_accord_retire(connexion: asyncpg.Connection, etablissement_id: int, numero: str, *, par_le_client: bool = False) -> None:
    """Lot 8b-3 (T35) : pose la marque qui garde une commande encore ``retenue`` hors de la cuisine. Posée AVANT la tentative de l'annuler : si l'annulation échoue puis que
    l'appel plante, le filet lit la marque et n'envoie pas la ligne. Un nouveau « oui » l'efface (``reecrire_la_commande``). Clôture lot 1 (CMD-3, 063) : deux marques, un sens
    chacune : ``accord_retire_le`` = une allergie dite après le « oui » (le restaurant est alerté si l'appel finit ainsi) ; ``annulee_par_le_client_le`` (``par_le_client``) = une
    annulation confirmée (aucune alerte, P3)."""
    colonne = "annulee_par_le_client_le" if par_le_client else "accord_retire_le"
    await connexion.execute(
        f"UPDATE mark.resto_commande SET {colonne} = $3 WHERE site_id = $1 AND numero = $2 AND statut = 'retenue'", etablissement_id, uuid.UUID(str(numero)), await maintenant(connexion)
    )


async def accord_retire(connexion: asyncpg.Connection, etablissement_id: int, numero: str) -> bool:
    """Lot 8b-3 (T35) : la commande ``retenue`` porte-t-elle une marque qui la garde hors de la cuisine (allergie, ou annulation par le client) ? (le filet ne l'envoie alors pas)"""
    return bool(
        await connexion.fetchval(
            "SELECT 1 FROM mark.resto_commande WHERE site_id = $1 AND numero = $2 AND statut = 'retenue' AND (accord_retire_le IS NOT NULL OR annulee_par_le_client_le IS NOT NULL)",
            etablissement_id, uuid.UUID(str(numero)),
        )
    )


async def annulee_par_le_client(connexion: asyncpg.Connection, etablissement_id: int, numero: str) -> bool:
    """Clôture lot 1 (CMD-4) : la commande ``retenue`` porte-t-elle la marque d'une annulation confirmée par le client (et pas celle d'une allergie) ? Le filet l'annule alors sans alerte."""
    return bool(
        await connexion.fetchval(
            "SELECT 1 FROM mark.resto_commande WHERE site_id = $1 AND numero = $2 AND statut = 'retenue' AND annulee_par_le_client_le IS NOT NULL AND accord_retire_le IS NULL",
            etablissement_id, uuid.UUID(str(numero)),
        )
    )


async def remplacee_par_une_ligne_partie_de_l_appel(connexion: asyncpg.Connection, etablissement_id: int, numero: str) -> bool:
    """Audit final (F1) : la ligne ``retenue`` ``numero`` est-elle une VERSION D'AVANT, restée ``retenue`` alors qu'une autre ligne du MÊME appel est partie (``nouvelle`` ou au-delà) ?
    Sans marque d'accord retiré ni d'annulation par le client : ces marques disent seules que le client a retiré son accord, une version remplacée n'en porte jamais."""
    return bool(
        await connexion.fetchval(
            "SELECT 1 FROM mark.resto_commande v WHERE v.site_id = $1 AND v.numero = $2 AND v.statut = 'retenue' AND v.accord_retire_le IS NULL AND v.annulee_par_le_client_le IS NULL "
            "AND v.appel_id IS NOT NULL "
            "AND EXISTS (SELECT 1 FROM mark.resto_commande p WHERE p.site_id = v.site_id AND p.appel_id = v.appel_id AND p.numero <> v.numero "
            "AND p.statut NOT IN ('retenue', 'annulee', 'refusee', 'echec'))",
            etablissement_id, uuid.UUID(str(numero)),
        )
    )


async def commandes_sans_reponse(connexion: asyncpg.Connection, etablissement_id: int, *, depuis_minutes: int) -> list[dict]:
    """Les commandes que la caisse a REÇUES (elle leur a donné un identifiant) mais qu'elle n'a pas encore prises en charge, à la plus courte de deux échéances : ``depuis_minutes``
    après l'envoi, ou (commande PRÉVUE pour plus tard, ``heure_voulue``) l'heure promise à la personne moins ``MARGE_AVANT_L_HEURE`` : une alerte, jamais un renvoi aveugle. (Un envoi qui n'a pas abouti n'a pas d'identifiant : il est à reprendre,
    pas « sans réponse ».) ``minutes`` : le temps réellement écoulé depuis l'envoi."""
    maintenant_ = await maintenant(connexion)
    # Lot 16 (note de Pierre du 19/11) : la montre part de l'ENVOI (``envoyee_le``, sinon la dernière touche), et une commande déjà alertée (marque ``restee_nouvelle``) n'est plus rendue.
    lignes = await connexion.fetch(
        "SELECT numero, numero_court, coalesce(envoyee_le, maj_le) AS depuis FROM mark.resto_commande WHERE site_id = $1 AND statut = 'envoyee' AND ref_fournisseur IS NOT NULL "
        f"AND {_sans_l_alerte((ALERTE_RESTEE_NOUVELLE,), '$4')} AND (coalesce(envoyee_le, maj_le) <= $2 OR (heure_voulue IS NOT NULL AND heure_annoncee IS NOT NULL AND heure_annoncee - $3::interval <= $4::timestamptz)) ORDER BY 3",
        etablissement_id, maintenant_ - timedelta(minutes=depuis_minutes), MARGE_AVANT_L_HEURE, maintenant_,
    )
    return [{"numero": str(r["numero"]), "numero_court": r["numero_court"], "depuis": r["depuis"], "minutes": max(0, int((maintenant_ - r["depuis"]).total_seconds() // 60))} for r in lignes]


async def marquer_l_alerte_nouvelle(connexion: asyncpg.Connection, etablissement_id: int, numero: str) -> bool | None:
    """Pose la marque de l'alerte « restée nouvelle » : ``True`` pour le SEUL appel qui la pose (une alerte par commande, rejouable sans effet double), ``False`` si elle l'a déjà
    été ou si la commande n'est plus ``envoyee``."""
    return await _poser_l_alerte(connexion, etablissement_id, numero, ALERTE_RESTEE_NOUVELLE, "statut = 'envoyee'")


async def marquer_la_cause_de_l_echec(connexion: asyncpg.Connection, etablissement_id: int, numero: str, cause: str) -> None:
    """Pourquoi la commande est en ``echec`` : ``caisse`` (elle ne répond pas) ou ``code`` (une erreur de NOTRE code, jamais prise pour une panne)."""
    if cause not in ("caisse", "code"):
        raise ValueError(f"Cause inconnue : {cause!r}")
    await connexion.execute("UPDATE mark.resto_commande SET cause_echec = $3 WHERE site_id = $1 AND numero = $2 AND statut = 'echec'", etablissement_id, uuid.UUID(str(numero)), cause)


async def ruptures_de_la_caisse(connexion: asyncpg.Connection, etablissement_id: int) -> dict[str, bool]:
    """``{code_caisse: disponible}`` : ce que le classeur sait des ruptures (pour ne pousser que ce qui change)."""
    return {r["code_caisse"]: r["disponible"] for r in await connexion.fetch("SELECT code_caisse, disponible FROM mark.resto_rupture WHERE site_id = $1", etablissement_id)}


async def genre_du_code(connexion: asyncpg.Connection, etablissement_id: int, code_caisse: str) -> str | None:
    """``declinaison`` ou ``option`` : ce qu'un code de caisse désigne dans la carte de CET établissement (la prise écrit ``sku_ref`` ou ``option_ref``)."""
    if await connexion.fetchval(
        "SELECT EXISTS (SELECT 1 FROM mark.resto_declinaison WHERE (site_id IS NULL OR site_id = $1) AND code_caisse = $2)", etablissement_id, code_caisse
    ):
        return "declinaison"
    if await connexion.fetchval("SELECT EXISTS (SELECT 1 FROM mark.resto_option WHERE (site_id IS NULL OR site_id = $1) AND code_caisse = $2)", etablissement_id, code_caisse):
        return "option"
    return None


# --------------------------------------------------------------------------- l'imprimante et les tickets (lot 10)


def empreinte(jeton: str) -> str:
    return hashlib.sha256(jeton.encode("utf-8")).hexdigest()


async def poser_imprimante(
    connexion: asyncpg.Connection, etablissement_id: int, jeton: str, *, nom: str | None = None, mode_planifiee: str = "differe", minutes_avant: int = 20
) -> None:
    """Branche l'imprimante de l'établissement ; le jeton n'est gardé qu'en empreinte (SHA-256). Rejouable : un nouveau jeton remplace l'ancien."""
    maintenant_ = await maintenant(connexion)
    await connexion.execute(
        "INSERT INTO mark.resto_imprimante (site_id, jeton_empreinte, nom, mode_planifiee, minutes_avant, maj_le) VALUES ($1, $2, $3, $4, $5, $6) "
        "ON CONFLICT (site_id) DO UPDATE SET jeton_empreinte = EXCLUDED.jeton_empreinte, nom = EXCLUDED.nom, "
        "mode_planifiee = EXCLUDED.mode_planifiee, minutes_avant = EXCLUDED.minutes_avant, maj_le = EXCLUDED.maj_le",
        etablissement_id, empreinte(jeton), nom, mode_planifiee, minutes_avant, maintenant_,
    )


async def imprimante_par_jeton(connexion: asyncpg.Connection, jeton: str) -> dict | None:
    """L'imprimante dont l'empreinte est celle du jeton (comparaison par la base, sur une empreinte à longueur fixe)."""
    r = await connexion.fetchrow("SELECT * FROM mark.resto_imprimante WHERE jeton_empreinte = $1", empreinte(jeton))
    return None if r is None else dict(r)


async def noter_l_interrogation(connexion: asyncpg.Connection, etablissement_id: int, etat: str) -> None:
    maintenant_ = await maintenant(connexion)
    await connexion.execute(
        "UPDATE mark.resto_imprimante SET derniere_interrogation = $2, etat = $3, maj_le = $2 WHERE site_id = $1", etablissement_id, maintenant_, etat
    )


async def creer_le_ticket(
    connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID, *, liberer_le: datetime | None = None, programmee: bool = False
) -> bool:
    """Un ticket par commande (``numero`` est la clé) : un second appel n'en crée pas un second (jamais deux tickets). ``True`` si créé."""
    maintenant_ = await maintenant(connexion)
    return bool(
        await connexion.fetchval(
            "INSERT INTO mark.resto_ticket (numero, site_id, liberer_le, programmee, cree_le, maj_le) "
            "SELECT $1, $2, $3, $4, $5, $5 WHERE EXISTS (SELECT 1 FROM mark.resto_commande WHERE numero = $1 AND site_id = $2) "
            "ON CONFLICT (numero) DO NOTHING RETURNING 1",
            uuid.UUID(str(numero)), etablissement_id, liberer_le, programmee, maintenant_,
        )
    )


async def ticket_a_imprimer(connexion: asyncpg.Connection, etablissement_id: int) -> str | None:
    """Le plus ancien ticket LIBÉRÉ de CET établissement qui attend (``en_file``), sa commande encore vivante (audit de Pierre, point 9 : jamais le ticket d'une
    commande annulée)."""
    maintenant_ = await maintenant(connexion)
    numero = await connexion.fetchval(
        "SELECT numero FROM mark.resto_ticket WHERE site_id = $1 AND statut = 'en_file' AND (liberer_le IS NULL OR liberer_le <= $2) "
        f"AND {_COMMANDE_DU_TICKET_VIVANTE} ORDER BY cree_le LIMIT 1",
        etablissement_id, maintenant_,
    )
    return None if numero is None else str(numero)


async def marquer_le_ticket(
    connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID, statut: str, code: str | None = None
) -> Resultat:
    """Fait avancer un ticket : ``recupere`` (l'imprimante l'a pris), ``imprime`` (elle confirme), ``erreur`` (papier, capot…). ``DEJA_FAIT`` si déjà là."""
    if statut not in ("en_file", "recupere", "imprime", "erreur"):
        return Resultat("ARGUMENT_INVALIDE", manque="statut")
    maintenant_ = await maintenant(connexion)
    n = uuid.UUID(str(numero))
    actuel = await connexion.fetchval("SELECT statut FROM mark.resto_ticket WHERE numero = $1 AND site_id = $2", n, etablissement_id)
    if actuel is None:
        return Resultat("INTROUVABLE", {"numero": str(n)})
    if actuel == statut or actuel == "imprime":
        return Resultat("DEJA_FAIT", {"statut_actuel": actuel})  # un ticket imprimé ne change plus : la confirmation rejouée ne fait rien
    await connexion.execute(
        "UPDATE mark.resto_ticket SET statut = $3, code = $4, "
        "tentatives = tentatives + CASE WHEN $3 = 'recupere' THEN 1 ELSE 0 END, "
        "recupere_le = CASE WHEN $3 = 'recupere' THEN $5 ELSE recupere_le END, "
        "imprime_le = CASE WHEN $3 = 'imprime' THEN $5 ELSE imprime_le END, maj_le = $5 WHERE numero = $1 AND site_id = $2",
        n, etablissement_id, statut, code, maintenant_,
    )
    return Resultat("OK", {"numero": str(n), "statut": statut})


async def remettre_en_file(connexion: asyncpg.Connection, etablissement_id: int, depuis_minutes: int, tentatives_max: int) -> list[str]:
    """Un ticket ``recupere`` ou en ``erreur`` depuis plus de ``depuis_minutes`` sans confirmation d'impression retourne en file (la confirmation peut
    se perdre : repli prévu), tant qu'il n'a pas épuisé ses tentatives."""
    maintenant_ = await maintenant(connexion)
    lignes = await connexion.fetch(
        "UPDATE mark.resto_ticket SET statut = 'en_file', maj_le = $2 WHERE site_id = $1 AND statut IN ('recupere', 'erreur') AND maj_le <= $3 AND tentatives < $4 RETURNING numero",
        etablissement_id, maintenant_, maintenant_ - timedelta(minutes=depuis_minutes), tentatives_max,
    )
    return [str(r["numero"]) for r in lignes]


async def tickets_non_imprimes(connexion: asyncpg.Connection, etablissement_id: int, depuis_minutes: int) -> list[dict]:
    """Les tickets libérés depuis plus de ``depuis_minutes`` qui ne sont pas imprimés et dont l'alerte n'a pas encore été dite, leur commande vivante (le ticket
    d'une commande annulée n'a rien à imprimer). D1-18 : ne marque RIEN (la marque se pose après le départ de l'alerte : ``marquer_l_alerte_du_ticket``, dans la porte)."""
    maintenant_ = await maintenant(connexion)
    lignes = await connexion.fetch(
        "SELECT numero, code FROM mark.resto_ticket WHERE site_id = $1 AND statut <> 'imprime' AND (alerte_le IS NULL OR alerte_reprendre_le <= $3) "
        f"AND COALESCE(liberer_le, cree_le) <= $2 AND {_COMMANDE_DU_TICKET_VIVANTE} ORDER BY cree_le",
        etablissement_id, maintenant_ - timedelta(minutes=depuis_minutes), maintenant_,
    )
    return [{"numero": str(r["numero"]), "code": r["code"] or "non_imprime"} for r in lignes]


async def marquer_l_alerte_du_ticket(connexion: asyncpg.Connection, etablissement_id: int, numero: str) -> bool | None:
    """D1-18 : pose l'heure de l'alerte « ticket non imprimé » ; ``True`` pour le SEUL appel qui la pose (une alerte par ticket), dans la porte ``marquer_puis_alerter``."""
    maintenant_ = await maintenant(connexion)
    if await connexion.fetchval(  # R2 (clôture lot 3) : une marque jamais confirmée dont l'heure de reprise est passée se repose
        "UPDATE mark.resto_ticket SET alerte_le = $3, alerte_reprendre_le = $4 WHERE site_id = $1 AND numero = $2 AND statut <> 'imprime' "
        "AND (alerte_le IS NULL OR alerte_reprendre_le <= $3) RETURNING 1",
        etablissement_id, uuid.UUID(str(numero)), maintenant_, await _heure_de_reprise(connexion, etablissement_id, maintenant_)):
        return True
    en_cours = await connexion.fetchval("SELECT 1 FROM mark.resto_ticket WHERE site_id = $1 AND numero = $2 AND alerte_reprendre_le IS NOT NULL",
                                        etablissement_id, uuid.UUID(str(numero)))
    return None if en_cours else False


async def defaire_l_alerte_d_annulation(connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID) -> None:
    """Audit final (F4) : défait ``marquer_l_alerte_d_annulation`` quand l'alerte posée avant d'être dite n'est partie par aucun canal."""
    await defaire_l_alerte(connexion, etablissement_id, numero, ALERTE_ANNULATION_PERDUE)


async def defaire_l_alerte_de_la_commande(connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID, raison: str = ALERTE_DU_FILET, appel_id: str | None = None) -> None:
    """Audit final (F4) : défait ``marquer_l_alerte_du_filet`` et ``marquer_l_alerte_d_une_commande_partie`` pour la même ``raison``."""
    await defaire_l_alerte(connexion, etablissement_id, numero, raison, appel_id)


async def defaire_l_allergie_alertee(connexion: asyncpg.Connection, etablissement_id: int, numero: str, appel_id: str, allergie: str | None = None) -> None:
    """Audit final (F4) : défait ``marquer_l_allergie_alertee``."""
    await defaire_l_alerte(connexion, etablissement_id, numero, ALERTE_ALLERGIE, appel_id, allergie)


async def defaire_l_alerte_nouvelle(connexion: asyncpg.Connection, etablissement_id: int, numero: str) -> None:
    """Audit final (F4) : défait ``marquer_l_alerte_nouvelle``."""
    await defaire_l_alerte(connexion, etablissement_id, numero, ALERTE_RESTEE_NOUVELLE)


async def defaire_l_alerte_du_ticket(connexion: asyncpg.Connection, etablissement_id: int, numero: str) -> None:
    """Audit final (F4) : défait ``marquer_l_alerte_du_ticket``."""
    await connexion.execute("UPDATE mark.resto_ticket SET alerte_le = NULL, alerte_reprendre_le = NULL WHERE site_id = $1 AND numero = $2", etablissement_id, uuid.UUID(str(numero)))


# R2 (clôture lot 3) : chaque ``defaire_*`` a son ``confirmer_*`` (mêmes paramètres), passé à la porte ``marquer_puis_alerter`` : l'alerte partie n'est jamais reprise.

async def confirmer_l_alerte_d_annulation(connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID) -> None:
    await confirmer_l_alerte(connexion, etablissement_id, numero, ALERTE_ANNULATION_PERDUE)


async def confirmer_l_alerte_de_la_commande(connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID, raison: str = ALERTE_DU_FILET, appel_id: str | None = None) -> None:
    await confirmer_l_alerte(connexion, etablissement_id, numero, raison, appel_id)


async def confirmer_l_allergie_alertee(connexion: asyncpg.Connection, etablissement_id: int, numero: str, appel_id: str, allergie: str | None = None) -> None:
    await confirmer_l_alerte(connexion, etablissement_id, numero, ALERTE_ALLERGIE, appel_id, allergie)


async def confirmer_l_alerte_nouvelle(connexion: asyncpg.Connection, etablissement_id: int, numero: str) -> None:
    await confirmer_l_alerte(connexion, etablissement_id, numero, ALERTE_RESTEE_NOUVELLE)


async def confirmer_l_alerte_du_ticket(connexion: asyncpg.Connection, etablissement_id: int, numero: str) -> None:
    await connexion.execute("UPDATE mark.resto_ticket SET alerte_reprendre_le = NULL WHERE site_id = $1 AND numero = $2", etablissement_id, uuid.UUID(str(numero)))


async def etat_de_la_commande(connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID) -> dict | None:
    """``{numero, statut, heure_annoncee, ref_fournisseur, tentatives, remplace, annulation_demandee_par, remplacee}`` de la commande de CET établissement ; ``None`` si ce
    n'en est pas une (ou numéro mal formé). 10B-c : ``remplace`` (la commande que celle-ci remplace), ``annulation_demandee_par`` (l'appel qui a demandé son annulation) et
    ``remplacee`` (une neuve qui tient la remplace : ``REMPLACEE_PAR_UNE_NEUVE``). Clôture lot 1 : ``cause_annulation`` (063, vide = inconnue)."""
    try:
        n = uuid.UUID(str(numero))
    except ValueError:
        return None
    r = await connexion.fetchrow(
        f"SELECT numero, statut, heure_annoncee, ref_fournisseur, tentatives, remplace, annulation_demandee_par, cause_annulation, {REMPLACEE_PAR_UNE_NEUVE} AS remplacee "
        "FROM mark.resto_commande WHERE numero = $1 AND site_id = $2",
        n, etablissement_id)
    return None if r is None else {
        "numero": str(r["numero"]), "statut": r["statut"], "heure_annoncee": r["heure_annoncee"], "ref_fournisseur": r["ref_fournisseur"], "tentatives": r["tentatives"],
        "remplace": str(r["remplace"]) if r["remplace"] else None, "annulation_demandee_par": r["annulation_demandee_par"], "remplacee": r["remplacee"],
        "cause_annulation": r["cause_annulation"]}


async def ref_de_la_commande_de_la_caisse(connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID) -> str | None:
    """L'identifiant que la caisse a donné à une commande NÉE DANS LA CAISSE (``cree_par = 'caisse'``) : elle n'a pas notre numéro, c'est la seule façon de la retrouver pour l'annuler. ``None`` sinon."""
    try:
        n = uuid.UUID(str(numero))
    except ValueError:
        return None
    return await connexion.fetchval("SELECT ref_fournisseur FROM mark.resto_commande WHERE numero = $1 AND site_id = $2 AND cree_par = 'caisse'", n, etablissement_id)


async def ids_des_sites(connexion: asyncpg.Connection) -> list[int]:
    """Les établissements de cette base (une base = une organisation) : le rattrapage les parcourt un à un."""
    return [r["id"] for r in await connexion.fetch("SELECT id FROM mark.site ORDER BY id")]


async def envoi_actif(connexion: asyncpg.Connection, etablissement_id: int, type_: str, declencheur: str) -> dict | None:
    """L'envoi (SMS, mail) ALLUMÉ de CET établissement pour ce déclencheur ; ``None`` : éteint (il l'est par défaut, E-18)."""
    r = await connexion.fetchrow(
        "SELECT id, type, declencheur, texte FROM mark.resto_envoi WHERE site_id = $1 AND type = $2 AND declencheur = $3 AND actif ORDER BY id LIMIT 1",
        etablissement_id, type_, declencheur,
    )
    return None if r is None else dict(r)


async def le_ticket(connexion: asyncpg.Connection, etablissement_id: int, numero: str | uuid.UUID, *, verrouiller: bool = False) -> dict | None:
    """Le ticket de CETTE commande de CET établissement ; ``None`` sinon. ``verrouiller`` (R-EV2) : ``FOR UPDATE``, à appeler dans une transaction : la ligne reste prise
    jusqu'à son ``marquer_le_ticket``. Un ``FOR UPDATE`` qui ATTEND, jamais ``SKIP LOCKED`` : sauter la ligne rendrait « introuvable » à une demande dont le ticket a
    été offert (``jobReady``) alors que la réponse de la première peut se perdre ; attendre donne le ticket, marqué « DOUBLE POSSIBLE » (la cuisine vérifie)."""
    try:
        n = uuid.UUID(str(numero))
    except ValueError:
        return None
    r = await connexion.fetchrow("SELECT numero, statut, liberer_le, programmee, tentatives FROM mark.resto_ticket WHERE numero = $1 AND site_id = $2" + (" FOR UPDATE" if verrouiller else ""), n, etablissement_id)
    return None if r is None else {**dict(r), "numero": str(r["numero"])}


async def imprimante(connexion: asyncpg.Connection, etablissement_id: int) -> dict | None:
    r = await connexion.fetchrow(
        "SELECT site_id, nom, mode_planifiee, minutes_avant, derniere_interrogation, etat FROM mark.resto_imprimante WHERE site_id = $1", etablissement_id
    )
    return None if r is None else dict(r)


# --------------------------------------------------------------------------- le ticket des alertes graves (clôture lot 3, A-2, migration 071)
# 03-envoi-et-alertes § A : l'allergie dite au rappel, la commande déjà en caisse, sort un ticket en cuisine dès qu'une imprimante est liée. Un ticket d'ALERTE (jamais la
# commande réimprimée : deux préparations), un par alerte (``resto_ticket_alerte.alerte_id``), offert à l'imprimante sous un jeton à lui (``alerte-<id>``) ; même cycle que
# ``resto_ticket``.
PREFIXE_DU_TICKET_D_ALERTE = "alerte-"


def _id_du_ticket_d_alerte(jeton: str | None) -> int | None:
    """L'identifiant de l'alerte d'un jeton ``alerte-<id>`` ; ``None`` pour tout autre jeton (celui d'une commande, ou un jeton mal formé)."""
    jeton = str(jeton or "")
    if not jeton.startswith(PREFIXE_DU_TICKET_D_ALERTE) or not jeton[len(PREFIXE_DU_TICKET_D_ALERTE):].isdigit():
        return None
    return int(jeton[len(PREFIXE_DU_TICKET_D_ALERTE):])


def est_un_ticket_d_alerte(jeton: str | None) -> bool:
    return str(jeton or "").startswith(PREFIXE_DU_TICKET_D_ALERTE)


async def creer_le_ticket_d_alerte(connexion: asyncpg.Connection, etablissement_id: int, alerte_id: int) -> bool:
    """A-2 : le ticket en cuisine de l'alerte ``alerte_id`` de CET établissement, seulement si une imprimante y est liée (jamais de ticket sans imprimante). Une fois par
    alerte : redite, elle n'en crée pas un second. ``True`` si créé."""
    maintenant_ = await maintenant(connexion)
    return bool(await connexion.fetchval(
        "INSERT INTO mark.resto_ticket_alerte (alerte_id, site_id, cree_le, maj_le) SELECT a.id, a.site_id, $3, $3 FROM mark.resto_alerte a "
        "WHERE a.id = $1 AND a.site_id = $2 AND EXISTS (SELECT 1 FROM mark.resto_imprimante i WHERE i.site_id = a.site_id) "
        "ON CONFLICT (alerte_id) DO NOTHING RETURNING 1",
        alerte_id, etablissement_id, maintenant_))


async def ticket_d_alerte_a_imprimer(connexion: asyncpg.Connection, etablissement_id: int) -> str | None:
    """Le jeton du plus ancien ticket d'alerte de CET établissement qui attend (``en_file``), sa commande pas annulée ; ``None`` : aucun."""
    alerte_id = await connexion.fetchval(
        "SELECT t.alerte_id FROM mark.resto_ticket_alerte t JOIN mark.resto_alerte a ON a.id = t.alerte_id "
        "LEFT JOIN mark.resto_commande c ON c.numero = a.numero AND c.site_id = a.site_id "
        "WHERE t.site_id = $1 AND t.statut = 'en_file' AND coalesce(c.statut, '') <> 'annulee' ORDER BY t.cree_le, t.alerte_id LIMIT 1",
        etablissement_id)
    return None if alerte_id is None else f"{PREFIXE_DU_TICKET_D_ALERTE}{alerte_id}"


async def le_ticket_d_alerte(connexion: asyncpg.Connection, etablissement_id: int, jeton: str | None) -> dict | None:
    """Le ticket d'alerte du jeton, de CET établissement, avec ce qu'il imprime (raison, allergie, détail, numéro court, téléphone) ; ``None`` sinon."""
    alerte_id = _id_du_ticket_d_alerte(jeton)
    if alerte_id is None:
        return None
    r = await connexion.fetchrow(
        "SELECT t.alerte_id, t.statut, t.tentatives, a.raison, a.allergie AS allergie_de_l_alerte, a.detail, a.numero::text AS numero, coalesce(a.telephone, c.telephone) AS telephone, "
        "c.numero_court, c.statut AS statut_commande FROM mark.resto_ticket_alerte t JOIN mark.resto_alerte a ON a.id = t.alerte_id "
        "LEFT JOIN mark.resto_commande c ON c.numero = a.numero AND c.site_id = a.site_id WHERE t.alerte_id = $1 AND t.site_id = $2",
        alerte_id, etablissement_id)
    return None if r is None else dict(r)


async def marquer_le_ticket_d_alerte(connexion: asyncpg.Connection, etablissement_id: int, jeton: str | None, statut: str, code: str | None = None) -> Resultat:
    """Fait avancer un ticket d'alerte, comme ``marquer_le_ticket`` : ``DEJA_FAIT`` si déjà là, un ticket imprimé ne change plus."""
    if statut not in ("en_file", "recupere", "imprime", "erreur"):
        return Resultat("ARGUMENT_INVALIDE", manque="statut")
    alerte_id = _id_du_ticket_d_alerte(jeton)
    actuel = None if alerte_id is None else await connexion.fetchval(
        "SELECT statut FROM mark.resto_ticket_alerte WHERE alerte_id = $1 AND site_id = $2", alerte_id, etablissement_id)
    if actuel is None:
        return Resultat("INTROUVABLE", {"jeton": str(jeton)})
    if actuel == statut or actuel == "imprime":
        return Resultat("DEJA_FAIT", {"statut_actuel": actuel})
    maintenant_ = await maintenant(connexion)
    await connexion.execute(
        "UPDATE mark.resto_ticket_alerte SET statut = $3, code = $4, tentatives = tentatives + CASE WHEN $3 = 'recupere' THEN 1 ELSE 0 END, "
        "recupere_le = CASE WHEN $3 = 'recupere' THEN $5 ELSE recupere_le END, imprime_le = CASE WHEN $3 = 'imprime' THEN $5 ELSE imprime_le END, maj_le = $5 "
        "WHERE alerte_id = $1 AND site_id = $2 AND statut <> 'imprime'",
        alerte_id, etablissement_id, statut, code, maintenant_)
    return Resultat("OK", {"jeton": str(jeton), "statut": statut})


async def remettre_en_file_les_tickets_d_alerte(connexion: asyncpg.Connection, etablissement_id: int, depuis_minutes: int, tentatives_max: int) -> list[str]:
    """Comme ``remettre_en_file`` : un ticket d'alerte ``recupere`` ou en ``erreur`` depuis plus de ``depuis_minutes`` retourne en file, ses tentatives non épuisées."""
    maintenant_ = await maintenant(connexion)
    lignes = await connexion.fetch(
        "UPDATE mark.resto_ticket_alerte SET statut = 'en_file', maj_le = $2 WHERE site_id = $1 AND statut IN ('recupere', 'erreur') AND maj_le <= $3 AND tentatives < $4 "
        "RETURNING alerte_id",
        etablissement_id, maintenant_, maintenant_ - timedelta(minutes=depuis_minutes), tentatives_max)
    return [f"{PREFIXE_DU_TICKET_D_ALERTE}{r['alerte_id']}" for r in lignes]
