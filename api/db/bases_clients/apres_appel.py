"""[.mark] SQL of the client's database for the after-call (chantier l-agent-travaille, L4, A2, A8).

Every write goes through a function of the client's schema (migration ``004``):
``mark.recevoir_appel`` (the call, its contact, its request, its record, its turns,
its transcript; a replay creates nothing), ``mark.ecrire_synthese``, ``mark.nuit``
(purge table by table, the day's counters, the proof kept in ``execution_tache``).
The ``action`` rows say what was sent for a request (mail, SMS, webhook…) and how it went.
"""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any

import asyncpg

from api.db.bases_clients.connexion import nom_de_la_base
from api.db.bases_clients.horloge import horloge


async def recevoir_appel(connexion: asyncpg.Connection, envoi: dict) -> dict:
    """``{appel_id, demande_id, contact_id, doublon, autre_demande_ouverte_id}``."""
    brut = await connexion.fetchval(
        "SELECT mark.recevoir_appel($1::jsonb)", json.dumps(envoi, default=str)
    )
    return json.loads(brut) if isinstance(brut, str) else dict(brut)


async def demande_de_rappel_ecriture_perdue(connexion: asyncpg.Connection, appel_id: int, resume: str) -> int | None:
    """[.mark] RA-A (R3): the call-back to make when a write put aside during the call could not be done after it.

    Idempotent: the text is added once to the request of the call (which becomes priority 1), or, when the call has
    none, a request « rappel » is created and attached to it. Returns the request id, ``None`` for an unknown call."""
    async with connexion.transaction():
        appel = await connexion.fetchrow(
            "SELECT demande_id, contact_id FROM mark.appel WHERE id = $1 FOR UPDATE", appel_id
        )
        if appel is None:
            return None
        if appel["demande_id"]:
            await connexion.execute(
                """
                UPDATE mark.demande
                SET priorite = 1, resume = left(coalesce(nullif(resume, '') || ' ', '') || $2, 2000)
                WHERE id = $1 AND position($2 in coalesce(resume, '')) = 0
                """,
                appel["demande_id"],
                resume,
            )
            return appel["demande_id"]
        demande_id = await connexion.fetchval(
            """
            INSERT INTO mark.demande (contact_id, type, priorite, resume, creee_le)
            VALUES ($1, 'rappel', 1, left($2, 2000), $3) RETURNING id
            """,
            appel["contact_id"],
            resume,
            horloge(nom_de_la_base(connexion)).maintenant(),  # la source d'heure, pas le now() du serveur
        )
        await connexion.execute("UPDATE mark.appel SET demande_id = $2 WHERE id = $1", appel_id, demande_id)
        return demande_id


async def demande_vide_de_l_appel(connexion: asyncpg.Connection, appel_id: int) -> int | None:
    """[.mark] Q-N3, 3e audit RE-10 : après-appel éteint, un rendez-vous posé tient à une demande (``rendez_vous.demande_id`` est
    exigé). La demande de l'appel si elle existe (panne) ; sinon une demande VIDE (type « autre », ni contact ni résumé), née
    CLOSE : ni « à rappeler » (``v_a_rappeler``), ni ouverte, et NON liée à ``appel.demande_id`` (``v_portail_kpi`` compterait
    « transmis »). Rattachée à l'appel par ``appel_demande`` seulement. Idempotente (le rejeu la retrouve)."""
    async with connexion.transaction():
        appel = await connexion.fetchrow("SELECT demande_id, site_id, debut FROM mark.appel WHERE id = $1 FOR UPDATE", appel_id)
        if appel is None:
            return None
        if appel["demande_id"]:
            return appel["demande_id"]
        deja = await connexion.fetchval("SELECT demande_id FROM mark.appel_demande WHERE appel_id = $1 ORDER BY ordre LIMIT 1", appel_id)
        if deja:
            return deja
        demande_id = await connexion.fetchval(
            "INSERT INTO mark.demande (site_id, type, statut, priorite, creee_le, close_le) VALUES ($1, 'autre', 'close', 2, $2, $3) RETURNING id",
            appel["site_id"],
            appel["debut"],
            max(appel["debut"], horloge(nom_de_la_base(connexion)).maintenant()),  # l'heure de la source d'heure, jamais avant la création
        )
        await connexion.execute("INSERT INTO mark.appel_demande (appel_id, ordre, demande_id) VALUES ($1, 1, $2)", appel_id, demande_id)
        return demande_id


async def ecrire_synthese(
    connexion: asyncpg.Connection, appel_id: int, texte: str
) -> None:
    await connexion.execute("SELECT mark.ecrire_synthese($1, $2)", appel_id, texte)


async def destinataires_de(
    connexion: asyncpg.Connection, sujet: str | None, etablissement: str | None
) -> list[dict]:
    """Who receives the mail of a request (A4): the people routed to its subject, in
    their order; if none (no subject, or no one routed), the default recipients of its
    establishment, then those of the whole company. Active people with a mail only."""
    if sujet:
        lignes = await connexion.fetch(
            """
            SELECT p.cle, p.prenom, p.nom, p.mail
            FROM mark.sujet s
            JOIN mark.personne_sujet ps ON ps.sujet_id = s.id
            JOIN mark.personne p ON p.id = ps.personne_id
            WHERE s.code = $1 AND s.actif AND p.actif AND coalesce(p.mail, '') <> ''
            ORDER BY ps.priorite, p.id
            """,
            sujet,
        )
        if lignes:
            return [dict(r) for r in lignes]
    # [.mark] Lot 8 (M5) : une personne sur plusieurs lieux reçoit le courriel de chacun de ses lieux.
    from api.db.bases_clients.equipe import au_lieu_de

    au_lieu, toute_l_entreprise = await au_lieu_de(connexion, "p", "$1")
    lignes = await connexion.fetch(
        f"""
        SELECT p.cle, p.prenom, p.nom, p.mail
        FROM mark.personne p
        WHERE p.actif AND p.destinataire_defaut AND coalesce(p.mail, '') <> ''
          AND {au_lieu}
        ORDER BY ({toute_l_entreprise}), p.id
        """,
        etablissement,
    )
    return [dict(r) for r in lignes]


async def sujets_actifs(connexion: asyncpg.Connection) -> list[dict]:
    """The active subjects and their trigger words: the routing of a request (A4)."""
    return [
        dict(r)
        for r in await connexion.fetch(
            "SELECT code, libelle, mots_declencheurs, urgent FROM mark.sujet WHERE actif ORDER BY id"
        )
    ]


async def noter_action(
    connexion: asyncpg.Connection,
    *,
    appel_id: int | None,
    demande_id: int | None,
    canal: str,
    destinataire: str | None,
    statut: str,
    erreur: str | None = None,
    reessais: int = 0,
) -> int:
    """One row per sending (A9): what was sent, to whom, and how it went."""
    envoyee = horloge(nom_de_la_base(connexion)).maintenant() if statut in ("envoyee", "delivree") else None
    return await connexion.fetchval(
        """
        INSERT INTO mark.action (appel_id, demande_id, canal, destinataire, statut, envoyee_le, reessais, erreur)
        VALUES ($1, $2, $3, $4, $5, $6, $7, $8) RETURNING id
        """,
        appel_id,
        demande_id,
        canal,
        destinataire,
        statut,
        envoyee,
        reessais,
        (erreur or None) and erreur[:2000],
    )


async def a_rappeler(
    connexion: asyncpg.Connection, etablissement: str | None = None
) -> list[dict]:
    """What still waits for a call-back (``v_a_rappeler``), for the recap mail (A4)."""
    lignes = await connexion.fetch(
        """
        SELECT v.id, v.creee_le, v.type, v.priorite, v.degre_urgence, v.resume, v.site,
               v.assignee, v.contact_nom, v.telephone, v.autre_demande_ouverte_id
        FROM mark.v_a_rappeler v
        LEFT JOIN mark.site s ON s.nom = v.site
        WHERE $1::text IS NULL OR s.cle = $1
        """,
        etablissement,
    )
    return [dict(r) for r in lignes]


async def nuit(connexion: asyncpg.Connection) -> dict[str, Any]:
    """The night task (A8): ``{execution_id, purge: {table: rows deleted}}``. The proof
    stays in ``mark.execution_tache``."""
    brut = await connexion.fetchval("SELECT mark.nuit()")
    return json.loads(brut) if isinstance(brut, str) else dict(brut)


async def derniere_nuit(connexion: asyncpg.Connection) -> dict | None:
    ligne = await connexion.fetchrow(
        "SELECT id, debut, fin, statut, resultat FROM mark.execution_tache "
        "WHERE tache = 'nuit' ORDER BY debut DESC LIMIT 1"
    )
    if ligne is None:
        return None
    sortie = dict(ligne)
    if isinstance(sortie.get("resultat"), str):
        sortie["resultat"] = json.loads(sortie["resultat"])
    return sortie


async def recevoir_appel_perdu(
    connexion: asyncpg.Connection,
    call_sid: str | None,
    numero_appelant: str | None,
    numero_appele: str | None,
    debut: datetime,
    statut: str | None,
) -> dict:
    """[.mark] L7 (PN5), migration ``005``: the request « to call back » of a call lost while
    our server was down, written ONCE per Twilio call (``doublon`` when already known)."""
    brut = await connexion.fetchval(
        "SELECT mark.recevoir_appel_perdu($1, $2, $3, $4, $5)",
        call_sid,
        numero_appelant,
        numero_appele,
        debut,
        statut,
    )
    return json.loads(brut) if isinstance(brut, str) else dict(brut or {})


async def a_le_journal_des_taches(connexion: asyncpg.Connection) -> bool:
    """A database before ``004`` has no ``execution_tache``."""
    return bool(
        await connexion.fetchval(
            "SELECT to_regclass('mark.execution_tache') IS NOT NULL"
        )
    )


async def noter_avis(connexion: asyncpg.Connection, run_id: int, avis: dict) -> dict:
    """[.mark] U10 / S3 : l'avis du visiteur du site. ``{ecrit, nouveau}`` : ``ecrit`` est faux tant que la
    conversation n'est pas dans la base (l'avis entre alors avec elle, par ``recevoir_appel``) ; un second avis
    pour la même conversation n'écrit rien."""
    brut = await connexion.fetchval(
        "SELECT mark.noter_avis($1::integer, $2::jsonb)", run_id, json.dumps(avis, default=str)
    )
    return json.loads(brut) if isinstance(brut, str) else dict(brut)


async def demander_rappel_site(connexion: asyncpg.Connection, demande: dict) -> dict:
    """[.mark] U10 / S3 : la demande « à rappeler » d'un visiteur du site dont l'agent a atteint son plafond du mois."""
    brut = await connexion.fetchval(
        "SELECT mark.demander_rappel_site($1::jsonb)", json.dumps(demande, default=str)
    )
    return json.loads(brut) if isinstance(brut, str) else dict(brut)

async def action_a_relancer(connexion: asyncpg.Connection, action_id: int) -> asyncpg.Record | None:
    """[.mark] S3 : canal, statut et run Dograh d'une action d'après-appel (pour « Relancer »), ou ``None``."""
    return await connexion.fetchrow(
        "SELECT a.canal, a.statut, ap.dograh_run_id FROM mark.action a "
        "LEFT JOIN mark.appel ap ON ap.id = a.appel_id WHERE a.id = $1",
        action_id,
    )
