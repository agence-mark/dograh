"""[.mark] Plan postscriptum-note-d-abord (S2) : les indices des modules de donnée.

Sur la dernière parole de l'appelant, avant le modèle, nos modules repèrent ce qui est
dit ; une ligne est ajoutée à l'état de la fiche montré au modèle :

    Reconnu par nos modules dans sa dernière réplique (PAS encore dans la fiche : …) : <champ> = <valeur de sa liste> ; <champ du lexique> = <nom reconnu>

🔑 Rien n'est écrit dans la fiche (Q3) : c'est le modèle qui note. L'indice l'aide à voir,
au tour même, ce que la personne vient de dire (cause du banc du 07/10 : redemandes).

⛔ Aucun mot de métier : les valeurs viennent des listes de la fiche, les noms du lexique
de l'organisation, les communes, nombres et épellations des traces que les modules de
lecture de l'appelant ont déjà écrites pour ce tour (``tour`` = tour de l'appelant).
⛔ Ne lève jamais : un indice manquant ne coûte pas l'appel.
"""

from __future__ import annotations

import re
from typing import Any

from loguru import logger

from api.schemas.lexique_metier import normaliser_terme
from api.services.nombres.lecture import telephone_par_paires

# Lot 1 (rejeu du 08/10) : « Repéré… (indices, rien n'est noté) », montré dans le bloc de
# la fiche, s'est lu comme déjà noté (25 champs perdus contre 17 sans indices).
ENTETE_INDICES = (
    "Reconnu par nos modules dans sa dernière réplique (PAS encore dans la fiche : "
    "mets-le dans ta note si c'est bien ce qu'elle a dit) : "
)
# 🆕 modules-et-cerveaux (M5, texte fixé par Evan le 18/10, nuancé au bilan du même jour pour
# un nombre à deux lectures) : en greffier, la fiche s'écrit sans le cerveau de conversation ;
# l'indice lui dit comment relire, pas quoi noter.
ENTETE_INDICES_GREFFIER = (
    "Lu par nos modules dans sa dernière réplique (forme exacte, à relire telle quelle, "
    "à ne pas redemander, sauf si deux lectures sont proposées : fais alors choisir "
    "l'appelant) : "
)
MODE_GREFFIER = "greffier"
# Une valeur de liste trop courte (« oui », « non ») se lit dans toute réponse : jamais un indice.
LONGUEUR_MIN_VALEUR = 4
# Les traces des modules de lecture de l'appelant (``lecture_appelant.py``).
CLE_COMMUNES, CLE_NOMBRES, CLE_EPELLATIONS = (
    "communes_verifiees",
    "nombres_lus",
    "epellations_lues",
)
# Les nombres dont la lecture est un indice (les autres restent dans la parole annotée).
TYPES_DE_NOMBRES = {"telephone": "téléphone", "code_postal": "code postal"}


def _trouve(forme: str, texte: str) -> list[tuple[int, int]]:
    """Où ``forme`` (normalisée) apparaît en mots entiers dans ``texte`` (normalisé)."""
    if not forme:
        return []
    return [
        (m.start(), m.end())
        for m in re.finditer(rf"(?<![a-z0-9]){re.escape(forme)}(?![a-z0-9])", texte)
    ]


def _plus_longues(candidats: list[tuple[int, int, str]]) -> list[str]:
    """Les valeurs trouvées, la plus longue d'abord, sans chevauchement (« poêle à
    granulés » l'emporte sur « poêle »), dans l'ordre de la phrase."""
    pris: list[tuple[int, int, str]] = []
    for debut, fin, valeur in sorted(candidats, key=lambda c: c[0] - c[1]):
        if all(fin <= d or debut >= f for d, f, _ in pris):
            pris.append((debut, fin, valeur))
    return list(dict.fromkeys(v for _, _, v in sorted(pris)))


def _valeurs_des_listes(reglages: Any, texte: str) -> list[str]:
    indices = []
    for champ in reglages.champs:
        candidats = [
            (d, f, valeur)
            for valeur in champ.valeurs or []
            if len(normaliser_terme(valeur)) >= LONGUEUR_MIN_VALEUR
            for d, f in _trouve(normaliser_terme(valeur), texte)
        ]
        valeurs = _plus_longues(candidats)
        if valeurs:
            indices.append(f"{champ.nom} = {' ou '.join(valeurs)}")
    return indices


def _termes_du_lexique(reglages: Any, texte: str) -> list[str]:
    """Les noms du lexique dits (type « nom », jamais un mot du métier), rangés au
    champ que le lexique lit (s'il n'y en a qu'un), hors valeurs de liste."""
    valeurs = {
        normaliser_terme(v) for champ in reglages.champs for v in champ.valeurs or []
    }
    candidats = [
        (d, f, officiel)
        for forme, officiel in (reglages.termes_du_lexique or {}).items()
        if forme not in valeurs
        and len(forme) >= LONGUEUR_MIN_VALEUR
        and officiel in (getattr(reglages, "noms_du_lexique", None) or ())
        for d, f in _trouve(forme, texte)
    ]
    termes = _plus_longues(candidats)
    if not termes:
        return []
    lecteurs = [c.nom for c in reglages.champs if c.lecteur_effectif == "lexique"]
    cle = lecteurs[0] if len(lecteurs) == 1 else "nom du lexique"
    return [f"{cle} = {' ou '.join(termes)}"]


def _traces_du_tour(fiche: dict, tour: Any, par_paires: bool = False) -> list[str]:
    """Ce que les modules de lecture ont trouvé à ce tour de l'appelant. ``par_paires``
    (greffier, M1) : un téléphone de dix chiffres est rendu par paires."""
    if tour is None:
        return []
    indices = []
    for trace in fiche.get(CLE_COMMUNES) or []:
        retenue = trace.get("commune_retenue") if trace.get("tour") == tour else None
        if retenue:
            codes = "/".join(retenue.get("codes_postaux") or [])
            indices.append(
                f"commune = {retenue['nom']}" + (f" ({codes})" if codes else "")
            )
    for trace in fiche.get(CLE_NOMBRES) or []:
        nom = TYPES_DE_NOMBRES.get(trace.get("type"))
        if trace.get("tour") == tour and nom and trace.get("ecrit"):
            ecrit = trace["ecrit"]
            if par_paires and trace.get("type") == "telephone":
                ecrit = telephone_par_paires(ecrit) or ecrit
            indices.append(f"{nom} = {ecrit}")
    for trace in fiche.get(CLE_EPELLATIONS) or []:
        if trace.get("tour") == tour and trace.get("epele"):
            # 🆕 courriel-dicte (D3) : le domaine douteux est signalé, jamais corrigé.
            doute = (
                f" (domaine à faire confirmer, proche de {trace['domaine_proche']})"
                if trace.get("domaine_proche")
                else ""
            )
            if trace.get("doutes"):
                # Lot 1 bis : une lettre que son mot ne confirme pas.
                quoi = (
                    "à faire confirmer"
                    if trace.get("courriel")
                    else "lettre à faire confirmer"
                )
                doute += f" ({quoi} : {', '.join(trace['doutes'])})"
            indices.append(f"épelé = {trace['epele']}{doute}")
    return indices


def indices_des_modules(
    reglages: Any, parole: str | None, fiche: dict, tour: Any = None
) -> str | None:
    """La ligne d'indices pour la dernière parole de l'appelant, ou ``None``."""
    try:
        if not getattr(reglages, "indices_des_modules", False) or not parole:
            return None
        texte = normaliser_terme(parole)
        greffier = getattr(reglages, "mode", None) == MODE_GREFFIER
        indices = list(
            dict.fromkeys(
                [
                    *_valeurs_des_listes(reglages, texte),
                    *_termes_du_lexique(reglages, texte),
                    *_traces_du_tour(fiche, tour, par_paires=greffier),
                ]
            )
        )
        if not indices:
            return None
        return (ENTETE_INDICES_GREFFIER if greffier else ENTETE_INDICES) + " ; ".join(
            indices
        )
    except Exception as erreur:  # noqa: BLE001 -- un indice ne coûte jamais l'appel
        logger.warning(f"[fiche] indices des modules non calculés : {type(erreur).__name__}")
        return None


# ---------------------------------------------------------------------------------------------------------
# fiabilite-de-la-conversation, lot C (C4, point 6) : « il manque des chiffres », au tour même
# ---------------------------------------------------------------------------------------------------------


def consigne_chiffres_manquants(
    reglages: Any, fiche: dict, tour: Any, deja_dite: Any = None, champs_etape: Any = ()
) -> str | None:
    """La consigne « Pas noté : il manque des chiffres dans … » (``CONSIGNE_CHIFFRES_MANQUANTS``), calculée à la
    construction de la requête à partir des traces des nombres du tour, et non plus seulement au tour suivant, après la
    passe du greffier (``Notices``). Un champ dicté qui déclare un nombre de chiffres (``chiffres``), encore vide, dont
    le numéro lu à ce tour (et au tour d'avant : un numéro se dicte en deux fois) a moins de chiffres. ``deja_dite`` :
    les notices déjà montrées (même consigne : pas de redite). Même case que les indices. Revue du 26/10 (R-1) : seuls
    les champs de l'étape (``champs_etape``) sont candidats ; un numéro juste ne fait jamais redemander le champ d'une
    autre étape qui attend un autre nombre de chiffres. ⛔ Ne lève jamais."""
    try:
        if not getattr(reglages, "indices_des_modules", False) or tour is None or not isinstance(tour, int):
            return None
        chiffres_lus = "".join(
            re.sub(r"\D", "", str(trace.get("ecrit") or ""))
            for trace in fiche.get(CLE_NOMBRES) or []
            if isinstance(trace, dict) and trace.get("type") == "telephone" and trace.get("tour") in (tour - 1, tour)
        )
        # Rien lu à ce tour même : ce n'est pas lui qui est en cause.
        if not any(
            isinstance(t, dict) and t.get("type") == "telephone" and t.get("tour") == tour
            for t in fiche.get(CLE_NOMBRES) or []
        ):
            return None
        from api.services.fiche.traces import _correspond
        from api.services.workflow.fiche_au_fil_de_leau import CONSIGNE_CHIFFRES_MANQUANTS, OrigineChamp

        motifs = getattr(reglages, "motifs_des_types", None) or {}
        de_l_etape = set(champs_etape or ())
        champs = [
            c
            for c in reglages.champs
            if c.nom in de_l_etape
            and getattr(c, "chiffres", None)
            and c.origine == OrigineChamp.dicte
            and c.chiffres > len(chiffres_lus)
            and not str(fiche.get(c.nom) or "").strip()
            and (_correspond(c.nom, motifs.get("telephone", ())) or not motifs.get("telephone"))
        ]
        if not champs or not chiffres_lus:
            return None
        consigne = CONSIGNE_CHIFFRES_MANQUANTS.format(champs=", ".join(c.nom for c in champs))
        if consigne in str(deja_dite or ""):
            return None
        return consigne
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[fiche] chiffres manquants non calculés : {type(erreur).__name__}")
        return None
