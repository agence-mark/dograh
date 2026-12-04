"""[.mark] Clôture du moteur, lot 1 (R-E, 02/12) : qui prévenir. Deux règles, écrites UNE fois, appelées par tous les chemins.

- ``le_restaurant_l_a_recue`` (P3) : la caisse a-t-elle pu recevoir cette commande ? Non : l'annuler ou la changer ne dit rien à personne, aucune alerte.
- ``trier_les_retenues_de_l_appel`` (R3/R4, P3, CMD-1/3/4) : à la fin d'un appel (fin d'appel ou filet), ce que devient chaque ligne ``retenue`` de l'appel : elle part, elle est
  annulée sans rien dire, ou le restaurant est alerté « accord retiré » puis elle est annulée.

Ces règles décident ; elles n'écrivent rien et n'envoient rien : ``alerter`` (``envoi_caisse``) reste le seul envoyeur, ``marquer_puis_alerter`` la seule porte avant
un envoi. Table de référence : ``labo-agent-vocal/plans/modele-des-traitements/01-commande.md`` (§ B, E4, E8, E9) et ``03-envoi-et-alertes.md``.
- ``heure_a_confirmer`` (V-6 d'Evan, Q4-1 tranchée par Pierre le 03/12 15 h 05) : une commande prise sans heure (chiffre vide) est dite au PORTAIL seul (ni grave ni panne : ni
  ticket, ni SMS, ni courriel), une fois par commande, quand elle part (la fin de l'appel ou le filet).
Lot 3 (CMD-5, R3/R4 du 02/12 14 h 27 et décision du 03/12 0 h 47) : une alerte « accord retiré » par appel au plus (``ligne_de_l_alerte_unique``) : sur la ligne de la fiche,
sinon la plus récente ; les autres lignes sont annulées sans alerte.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

PARTIR = "partir"
ANNULER_SANS_ALERTE = "annuler_sans_alerte"
ALERTER_PUIS_ANNULER = "alerter_puis_annuler"


RAISON_HEURE_A_CONFIRMER = "heure_a_confirmer"  # Q4-1 : la raison au portail d'une commande prise sans heure


def heure_a_confirmer(commande: dict) -> bool:
    """V-6, Q4-1 : la commande n'a ni heure annoncée ni heure voulue (le chiffre était vide) : le restaurant confirmera l'heure au client ; le portail le dit. La même règle
    marque la ligne de l'appel (flux ``commande.creee``, écran de salle)."""
    return commande.get("heure_annoncee") is None and commande.get("heure_voulue") is None


def le_restaurant_l_a_recue(etat: dict) -> bool:
    """P3 : la caisse a pu recevoir cette commande (un envoi tenté, une référence de la caisse, ou un statut au-delà de ``nouvelle``). ``etat`` : au moins ``statut``,
    ``tentatives`` et ``ref_fournisseur`` (``liaison_db.etat_de_la_commande``)."""
    return not (etat["statut"] in ("retenue", "nouvelle") and not etat["tentatives"] and not etat["ref_fournisseur"])


@dataclass(frozen=True)
class RetenueLue:
    """Une ligne ``retenue`` d'un appel fini, telle que la base et la fiche la disent."""

    numero: str
    annulee_par_le_client: bool = False  # annulation confirmée (marque ``annulee_par_le_client_le``, ou clé de la fiche restée à refaire)
    accord_retire: bool = False  # allergie dite après le « oui » (marque ``accord_retire_le``)
    remplacee: bool = False  # version d'avant : une autre ligne du même appel est partie


@dataclass(frozen=True)
class Sort:
    numero: str
    geste: str  # PARTIR, ANNULER_SANS_ALERTE ou ALERTER_PUIS_ANNULER
    cause: str | None = None  # la cause d'annulation (glossaire § C) ; ``None`` : elle part, ou cause inconnue


def la_retenue_part(ligne: RetenueLue, accordee: str | None, *, fiche_lue: bool) -> bool:
    """Fiche finale lue : seule la ligne que la fiche finit accordée (``accordee``) part. Sans fiche (CMD-4, le filet) : une ligne sans marque part (§ 17 : appel coupé après
    le « oui », elle part) ; une ligne marquée (allergie ou annulation par le client) ne part jamais."""
    return ligne.numero == accordee if fiche_lue else not (ligne.annulee_par_le_client or ligne.accord_retire)


def sort_d_une_retenue_qui_ne_part_pas(ligne: RetenueLue) -> Sort:
    """Une ligne qui ne part pas : annulée sans rien dire si le client l'a annulée (P3, CMD-3) ou si c'est une version d'avant (F1) ; sinon le restaurant est alerté
    « accord retiré » (le client croit sa commande prise), puis elle est annulée. ``remplacee`` se lit APRÈS l'envoi de la ligne qui part (F1)."""
    if ligne.annulee_par_le_client and not ligne.accord_retire:
        return Sort(ligne.numero, ANNULER_SANS_ALERTE, "client")
    if ligne.remplacee and not ligne.accord_retire:
        return Sort(ligne.numero, ANNULER_SANS_ALERTE, "remplacee")
    return Sort(ligne.numero, ALERTER_PUIS_ANNULER, "allergie" if ligne.accord_retire else None)


def trier_les_retenues_de_l_appel(lignes: list[RetenueLue], accordee: str | None, *, fiche_lue: bool) -> list[Sort]:
    """Le sort de chaque ligne ``retenue`` d'un appel fini, la ligne qui part d'abord (F1 : les versions d'avant se lisent après elle). La fin d'appel et le filet
    appliquent ces deux règles dans cet ordre (``envoi_a_la_fin.envoyer_les_commandes_retenues``, ``rattrapage._une_retenue``)."""
    ordre = sorted(lignes, key=lambda x: x.numero != accordee)
    return [Sort(x.numero, PARTIR) if la_retenue_part(x, accordee, fiche_lue=fiche_lue) else sort_d_une_retenue_qui_ne_part_pas(x) for x in ordre]


def ligne_de_l_alerte_unique(candidates: list[tuple[str, datetime | None]], ligne_de_la_fiche: str | None) -> str | None:
    """CMD-5 (R3/R4) : une seule ligne de l'appel porte l'alerte « accord retiré ». ``candidates`` : ``(numéro, âge de l'accord)`` des lignes qui seraient alertées. La ligne de la
    fiche si elle en est ; sinon la plus récente (l'accord le plus tard donné, puis le numéro) ; ``None`` : aucune. Les autres sont annulées sans rien dire."""
    if ligne_de_la_fiche is not None and ligne_de_la_fiche in [n for n, _ in candidates]:
        return ligne_de_la_fiche
    if not candidates:
        return None
    return max(candidates, key=lambda c: (c[1] is not None, c[1] or datetime.min, c[0]))[0]
