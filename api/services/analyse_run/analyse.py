"""L'analyse d'un run pour sa fenêtre à l'écran (.mark, chantier langwatch-et-fenetre-du-run, lot 1).

Calculée à la LECTURE depuis les données du run (décision L2) : aucune migration, et les anciens
runs s'affichent aussi. La latence reprend la définition du labo (``mesures.py``, L1) ; ce module
ajoute ce que l'outil du labo ne lit pas (passe par passe, tours non mesurés, fiche, parcours).

⛔ Aucune défaillance silencieuse (R1) : chaque bloc se calcule à part ; un bloc qui échoue rend
``{"status": "unavailable"}`` et un avertissement dans les journaux, jamais un bloc vide. Une
donnée absente du run rend ``"not_captured"`` : l'écran dit « non capté », pas « zéro ».

Les noms des clés sont en anglais (lus par l'écran) ; aucune règle métier ici : les noms des
portes et des champs de la fiche viennent de la définition de l'agent, passés par la route.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from loguru import logger

from api.services.analyse_run.cout import cout_du_run
from api.services.analyse_run.mesures import (
    _ms,
    chronometre_du_run,
    controle_des_mesures,
    mediane_basse,
    mesurer_run,
)

VERSION = 1

# Le nom de l'outil de prise de notes (``fiche_au_fil_de_leau.NOM_OUTIL``), recopié pour ne pas
# importer le pipeline dans une lecture ; ``test_analyse_run.py`` vérifie qu'ils restent égaux.
OUTIL_DE_NOTE = "noter_information"

# Un tour plus lent que ce seuil est surligné (note de la fenêtre du run, bloc 2).
SEUIL_TOUR_LENT_S = 3.0
# L6 : silence après un résultat d'outil qui fait un incident. Défauts seulement : la valeur jouée
# est celle de l'organisation (réglages de la fenêtre du run, modifiables à l'écran, L18).
SEUIL_SILENCE_APRES_OUTIL_S = 5.0
SEUIL_TOUR_RAPIDE_S = 0.8

CANAUX = {
    "smallwebrtc": "browser",
    "textchat": "keyboard",
    "simulated": "simulated",
}

OK, NON_CAPTE, INDISPONIBLE = "ok", "not_captured", "unavailable"


def _evenements(run: dict) -> list[dict]:
    return list(((run.get("logs") or {}).get("realtime_feedback_events")) or [])


def _contexte(run: dict) -> dict:
    return run.get("gathered_context") or {}


def _estampille(run: dict) -> dict:
    return (run.get("initial_context") or {}).get("runtime_configuration") or {}


def _nombre_fini(valeur: Any) -> float | None:
    if isinstance(valeur, bool) or not isinstance(valeur, (int, float)):
        return None
    return None if math.isnan(valeur) else float(valeur)


def _tours(run: dict) -> list[tuple[int | None, list[dict]]]:
    """Les événements groupés par tour, tours entiers croissants d'abord."""
    groupes: dict[Any, list[dict]] = {}
    for evenement in _evenements(run):
        groupes.setdefault(evenement.get("turn"), []).append(evenement)
    entiers = sorted(
        t for t in groupes if isinstance(t, int) and not isinstance(t, bool)
    )
    autres = [t for t in groupes if t not in entiers]
    return [(t, groupes[t]) for t in entiers + autres]


def _nature_d_un_outil(nom: str | None, portes: set[str] | None) -> str:
    if nom == OUTIL_DE_NOTE:
        return "note"
    if portes is not None and nom in portes:
        return "transition"
    return "tool" if portes is not None else "tool_or_transition"


# --------------------------------------------------------------------------- blocs


def _latence(
    run: dict, portes: set[str] | None, tour_lent_s: float = SEUIL_TOUR_LENT_S
) -> dict:
    tours = []
    for numero, es in _tours(run):
        details = [
            e.get("payload") or {}
            for e in es
            if e.get("type") == "mark-latency-breakdown"
        ]
        detail = details[-1] if details else None
        ttfb = (detail or {}).get("ttfb") or []
        modele = [
            x for x in ttfb if "LLMService" in str(x.get("processor", "undefined"))
        ]
        voix = [
            _nombre_fini(x.get("duration_secs"))
            for x in ttfb
            if "TTSService" in str(x.get("processor", "undefined"))
        ]
        ecoute = [
            _nombre_fini(x.get("duration_secs"))
            for x in ttfb
            if "STTService" in str(x.get("processor", "undefined"))
        ]
        outils = [
            (e.get("payload") or {}).get("function_name")
            for e in es
            if e.get("type") == "rtf-function-call-start"
        ]
        passes = []
        for i, x in enumerate(modele):
            nature = (
                _nature_d_un_outil(outils[i], portes) if i < len(outils) else "reply"
            )
            passes.append(
                {"secs": _nombre_fini(x.get("duration_secs")), "after": nature}
            )
        fins = [
            e
            for e in es
            if e.get("type") == "rtf-user-transcription"
            and (e.get("payload") or {}).get("final")
        ]
        reponse = next((e for e in es if e.get("type") == "rtf-bot-text"), None)
        silence = None
        if fins and reponse:
            silence = _nombre_fini(
                (
                    _ms((reponse.get("payload") or {}).get("timestamp"))
                    - _ms((fins[-1].get("payload") or {}).get("end_timestamp"))
                )
                / 1000
            )
        if numero == 1:
            raison = "greeting"
        elif detail is None:
            raison = "no_latency_detail"
        elif not modele:
            raison = "no_model_call"
        elif not fins:
            raison = "no_final_transcript"
        elif reponse is None:
            raison = "no_reply"
        elif silence is None:
            raison = "unreadable_timestamps"
        else:
            raison = None
        tours.append(
            {
                "turn": numero,
                "step": (es[0].get("node_name") or "") if es else "",
                "measured": raison is None,
                "not_measured_reason": raison,
                "end_of_turn_wait_secs": _nombre_fini(
                    (detail or {}).get("user_turn_secs")
                ),
                "transcription_secs": max(
                    (v for v in ecoute if v is not None), default=None
                ),
                "passes": passes,
                "voice_secs": max((v for v in voix if v is not None), default=None),
                "silence_secs": silence,
                "slow": silence is not None and silence > tour_lent_s,
                "step_change": any(
                    e.get("type") == "rtf-node-transition"
                    and (e.get("payload") or {}).get("previous_node_id") is not None
                    for e in es
                ),
            }
        )
    # Lot 2 (L4) : le silence réellement entendu, calculé après l'appel sur les deux pistes.
    percu = _contexte(run).get("mark_silences")
    percu = percu if isinstance(percu, dict) else {"status": NON_CAPTE}
    if not tours:
        return {"status": NON_CAPTE, "turns": [], "perceived": percu}
    mesures = [t["silence_secs"] for t in tours if t["measured"]]
    pire = max(
        (t for t in tours if t["measured"]),
        key=lambda t: t["silence_secs"],
        default=None,
    )
    labo = mesurer_run(run)
    return {
        "status": OK,
        "turns": tours,
        "perceived": percu,
        "stats": {
            "measured_turns": len(mesures),
            "total_turns": len(tours),
            "median_silence_secs": mediane_basse(mesures),
            "worst_silence_secs": pire["silence_secs"] if pire else None,
            "worst_turn": pire["turn"] if pire else None,
            "share_under_threshold": (
                sum(1 for s in mesures if s <= SEUIL_TOUR_RAPIDE_S) / len(mesures)
                if mesures
                else None
            ),
            "threshold_secs": SEUIL_TOUR_RAPIDE_S,
            "median_passes": mediane_basse(labo["passes"]),
            # Les chiffres de l'outil du labo, à l'identique (L1) : médianes de la parole, de la
            # première réponse, des passes après un outil, et du tour complet.
            "lab": {
                "median_reply_model_secs": mediane_basse(labo["parle"]),
                "median_first_reply_model_secs": mediane_basse(labo["premierTour"]),
                "median_tool_pass_secs": mediane_basse(labo["porte"]),
                "median_turn_secs": mediane_basse(labo["tour"]),
                "median_voice_secs": mediane_basse(labo["voix"]),
            },
        },
    }


def _usage_par_brique(usage: dict, brique: str) -> list[dict]:
    """``"DeepgramFluxSTTService#4|||flux-general-multi": 155.4`` → service, modèle, valeur."""
    lignes = []
    for cle, valeur in (usage.get(brique) or {}).items():
        service, _, modele = str(cle).partition("|||")
        lignes.append(
            {"service": service.split("#")[0], "model": modele or None, "usage": valeur}
        )
    return lignes


TYPE_REQUETE_MODELE = "mark-model-request"
TYPE_CONNEXION = "mark-provider-connection"
TYPE_INTERRUPTION = "mark-caller-interrupted"
TYPE_RELANCE = "mark-user-idle"


def _connexions(run: dict) -> dict | None:
    """Par brique : déconnexions en cours d'appel (la dernière, fin d'appel, est normale) et
    erreurs de connexion. ``None`` : aucun événement de connexion."""
    par_brique: dict[str, list[dict]] = {}
    for e in _evenements(run):
        if e.get("type") == TYPE_CONNEXION:
            charge = e.get("payload") or {}
            par_brique.setdefault(charge.get("component") or "?", []).append(
                {**charge, "turn": e.get("turn")}
            )
    if not par_brique:
        return None
    resume = {}
    for brique, evenements in par_brique.items():
        deconnexions = [e for e in evenements if e.get("event") == "disconnected"]
        en_cours = (
            deconnexions[:-1]
            if deconnexions and evenements[-1].get("event") == "disconnected"
            else deconnexions
        )
        resume[brique] = {
            "disconnections": en_cours,
            "errors": [e for e in evenements if e.get("event") == "error"],
        }
    return resume


def _requetes_du_modele(run: dict) -> dict | None:
    """Refus et nouvelles tentatives du modèle de conversation (lot 2). ``None`` : pas d'événement.
    Un refus = une réponse en erreur ; une nouvelle tentative = une tentative de rang > 0 ; le
    temps perdu = celui de chaque tentative qui a fini par réussir, depuis la première."""
    evenements = [
        e.get("payload") or {}
        for e in _evenements(run)
        if e.get("type") == TYPE_REQUETE_MODELE
    ]
    if not evenements:
        return None
    par_statut: dict[str, int] = {}
    for e in evenements:
        if (e.get("status") or 0) >= 400:
            cle = str(e.get("status"))
            par_statut[cle] = par_statut.get(cle, 0) + 1
    perdu = sum(
        _nombre_fini(e.get("lost_secs")) or 0.0
        for e in evenements
        if (e.get("status") or 0) < 400
    )
    return {
        "refused": sum(par_statut.values()),
        "retries": sum(1 for e in evenements if (e.get("attempt") or 0) > 0),
        "lost_secs": round(perdu, 3),
        "by_status": par_statut,
    }


def _fournisseurs(run: dict) -> dict:
    estampille = _estampille(run)
    usage = run.get("usage_info") or {}
    requetes = _requetes_du_modele(run)
    if not estampille and not usage and requetes is None and _connexions(run) is None:
        return {"status": NON_CAPTE}
    if requetes is None:
        # Aucun refus noté : zéro si la capture existait (estampille de version), sinon non capté.
        requetes = (
            {"refused": 0, "retries": 0, "lost_secs": 0.0, "by_status": {}}
            if "mark_version" in estampille
            else {"status": NON_CAPTE}
        )
    llm = []
    for ligne in _usage_par_brique(usage, "llm"):
        jetons = ligne["usage"] or {}
        llm.append(
            {
                "service": ligne["service"],
                "model": ligne["model"],
                "prompt_tokens": jetons.get("prompt_tokens"),
                "cached_tokens": jetons.get("cache_read_input_tokens"),
                "completion_tokens": jetons.get("completion_tokens"),
            }
        )
    return {
        "status": OK,
        "transcription": {
            "provider": estampille.get("stt_provider"),
            "model": estampille.get("stt_model"),
            "settings": estampille.get("stt_settings"),
            "usage": [
                {**ligne, "seconds": ligne.pop("usage")}
                for ligne in _usage_par_brique(usage, "stt")
            ],
        },
        "model": {
            "provider": estampille.get("llm_provider"),
            "model": estampille.get("llm_model"),
            "sampling": estampille.get("llm_sampling"),
            "note_taking_mode": estampille.get("fiche_mode_de_note"),
            "transitions_in_reply": estampille.get("portes_dans_la_reponse") is True,
            "usage": llm,
        },
        "voice": {
            "provider": estampille.get("tts_provider"),
            "model": estampille.get("tts_model"),
            "settings": estampille.get("tts_settings"),
            "usage": [
                {**ligne, "characters": ligne.pop("usage")}
                for ligne in _usage_par_brique(usage, "tts")
            ],
        },
        "model_requests": requetes,
        "connections": (
            {
                brique: {
                    "disconnections": len(v["disconnections"]),
                    "errors": len(v["errors"]),
                }
                for brique, v in connexions.items()
            }
            if (connexions := _connexions(run)) is not None
            else ({"status": NON_CAPTE} if "mark_version" not in estampille else {})
        ),
        "pipeline_settings": estampille.get("pipeline_settings"),
        "call_duration_secs": usage.get("call_duration_seconds"),
    }


# Les traces des modules de lecture : clé du contexte → (module, champ entendu, champ retenu).
MODULES = (
    ("nombres_lus", "numbers", "entendu", "ecrit"),
    ("epellations_lues", "spelling", "entendu", "epele"),
    ("communes_verifiees", "towns", "entendu", "commune_retenue"),
    ("voies_verifiees", "streets", "entendu", "voie_retenue"),
    ("lexique_reconnu", "vocabulary", "entendu", "terme"),
)


def _modules(run: dict) -> dict:
    contexte = _contexte(run)
    elements = []
    presents = []
    for cle, module, entendu, retenu in MODULES:
        traces = contexte.get(cle)
        if not isinstance(traces, list):
            continue
        presents.append(module)
        for trace in traces:
            if not isinstance(trace, dict):
                continue
            propositions = [
                p.get("nom") or p.get("terme")
                for p in (trace.get("propositions") or [])[:3]
                if isinstance(p, dict)
            ]
            elements.append(
                {
                    "module": module,
                    "caller_turn": trace.get("tour"),
                    "step": trace.get("etape"),
                    "heard": trace.get(entendu),
                    "result": trace.get(retenu),
                    "kind": trace.get("type") or trace.get("categorie"),
                    "status": trace.get("statut"),
                    "by_sound": trace.get("par_son"),
                    "proposals": propositions,
                }
            )
    if not presents:
        return {"status": NON_CAPTE, "items": [], "modules": []}
    return {"status": OK, "items": elements, "modules": presents}


def _fiche(run: dict, champs_declares: list[str] | None) -> dict:
    contexte = _contexte(run)
    etat = contexte.get("fiche_etat")
    journal = contexte.get("fiche_journal")
    valeurs = contexte.get("extracted_variables") or {}
    if not isinstance(etat, dict) and not isinstance(journal, list):
        return {"status": NON_CAPTE, "fields": []}
    etat = etat if isinstance(etat, dict) else {}
    journal = [j for j in (journal or []) if isinstance(j, dict)]
    noms = list(champs_declares or [])
    for nom in list(etat) + [j.get("champ") for j in journal]:
        if nom and nom not in noms:
            noms.append(nom)
    champs = []
    for nom in noms:
        historique = [
            {
                "caller_turn": j.get("tour"),
                "status": j.get("statut"),
                "reason": j.get("raison"),
                "source": j.get("source"),
                "sure": j.get("sure"),
                "value": j.get("valeur"),
            }
            for j in journal
            if j.get("champ") == nom
        ]
        ecrits = [h for h in historique if h["status"] == "ecrit"]
        valeur = valeurs.get(nom)
        champs.append(
            {
                "name": nom,
                "value": valeur,
                "empty": valeur in (None, "", [], {}),
                "declared": champs_declares is not None and nom in champs_declares,
                "sure": (etat.get(nom) or {}).get("sure"),
                "source": (etat.get(nom) or {}).get("source"),
                "written_at_caller_turn": ecrits[-1]["caller_turn"] if ecrits else None,
                "history": historique,
            }
        )
    refus = [
        {"field": j.get("champ"), "status": j.get("statut"), "reason": j.get("raison")}
        for j in journal
        if j.get("statut") not in ("ecrit", None)
    ]
    passes_de_notes = {
        "postscript": contexte.get("post_scriptums"),
        "clerk": contexte.get("greffier_passes"),
    }
    return {
        "status": OK,
        "fields": champs,
        "refusals": refus,
        "note_passes": {
            k: v for k, v in passes_de_notes.items() if isinstance(v, list)
        },
    }


def _parcours(run: dict, portes: set[str] | None) -> dict:
    evenements = _evenements(run)
    if not evenements:
        return {"status": NON_CAPTE}
    transitions = [
        {
            "turn": e.get("turn"),
            "from": (e.get("payload") or {}).get("previous_node_name"),
            "to": (e.get("payload") or {}).get("node_name"),
        }
        for e in evenements
        if e.get("type") == "rtf-node-transition"
    ]
    fins = {
        (e.get("payload") or {}).get("tool_call_id"): e
        for e in evenements
        if e.get("type") == "rtf-function-call-end"
    }
    outils = []
    for e in evenements:
        if e.get("type") != "rtf-function-call-start":
            continue
        charge = e.get("payload") or {}
        fin = fins.get(charge.get("tool_call_id"))
        duree = None
        if fin is not None:
            duree = _nombre_fini(
                (_ms(fin.get("timestamp")) - _ms(e.get("timestamp"))) / 1000
            )
        outils.append(
            {
                "turn": e.get("turn"),
                "step": e.get("node_name"),
                "name": charge.get("function_name"),
                "kind": _nature_d_un_outil(charge.get("function_name"), portes),
                "arguments": charge.get("arguments"),
                "result": (fin.get("payload") or {}).get("result") if fin else None,
                "finished": fin is not None,
                "duration_secs": duree,
            }
        )
    contexte = _contexte(run)
    return {
        "status": OK,
        "steps": contexte.get("nodes_visited") or [],
        "transitions": transitions,
        "tools": outils,
        "disposition": contexte.get("call_disposition"),
        "tags": contexte.get("call_tags") or [],
    }


def _conversation(run: dict) -> dict:
    evenements = _evenements(run)
    instants = [
        _ms(e.get("timestamp"))
        for e in evenements
        if not math.isnan(_ms(e.get("timestamp")))
    ]
    if not instants:
        return {"status": NON_CAPTE, "lines": []}
    origine = min(instants)
    lignes = []
    for e in evenements:
        charge = e.get("payload") or {}
        if e.get("type") == "rtf-user-transcription" and charge.get("final"):
            qui = "caller"
        elif e.get("type") == "rtf-bot-text":
            qui = "agent"
        else:
            continue
        debut = _ms(charge.get("timestamp") or e.get("timestamp"))
        fin = _ms(charge.get("end_timestamp"))
        lignes.append(
            {
                "turn": e.get("turn"),
                "speaker": qui,
                "text": charge.get("text"),
                "start_secs": _nombre_fini((debut - origine) / 1000),
                "end_secs": _nombre_fini((fin - origine) / 1000),
            }
        )
    lignes.sort(key=lambda l: (l["start_secs"] is None, l["start_secs"] or 0))
    marques = []
    for e in evenements:
        if e.get("type") not in (TYPE_INTERRUPTION, TYPE_RELANCE):
            continue
        charge = e.get("payload") or {}
        if e.get("type") == TYPE_INTERRUPTION:
            nature = "caller_interrupted"
        else:
            nature = "idle_hang_up" if charge.get("hang_up") else "idle_reminder"
        marques.append(
            {
                "turn": e.get("turn"),
                "kind": nature,
                "at_secs": _nombre_fini((_ms(e.get("timestamp")) - origine) / 1000),
            }
        )
    return {
        "status": OK,
        "lines": lignes,
        "marks": marques,
        # L'origine est le premier événement du run, pas le début de l'enregistrement :
        # l'écran le dit (« approximate »).
        "time_origin": "first_event",
    }


def silences_apres_outil(run: dict, seuil_s: float) -> list[dict]:
    """Décision L6 (défaut Pipecat #5960) : un résultat d'outil suivi de plus de ``seuil_s``
    sans que personne ne parle. ``broken_by`` dit qui a rompu le silence : « agent » (réponse
    lente) ou « caller » (l'appelant a dû reparler). ``model_pass_after_tool`` à faux = la
    signature du #5960 (la relance du modèle a été sautée).

    Chaque parole est un INTERVALLE (début → fin de la réplique ou de la transcription) : une
    réplique de l'agent commencée avant l'outil et qui dure après lui n'est pas un silence (faux
    positif du run 885 au premier essai). Un résultat d'outil suivi de rien du tout (fin d'appel)
    n'est pas compté.

    Le premier son de la voix compte comme une parole de l'agent, en plus de son texte (lot B du
    chantier direct-et-passe-muette, 06/10) : après une réplique interrompue, le journal de l'amont
    range le texte de l'agent dans un autre tour, et le tour qui a parlé n'a plus de texte. Les
    « passes muettes » des runs 909 t3 et 967 t9 étaient ce rangement, pas un silence : la voix
    avait démarré 1,2 à 1,6 s après l'outil."""
    evenements = _evenements(run)
    paroles = []
    for e in evenements:
        charge = e.get("payload") or {}
        if e.get("type") == "rtf-ttfb-metric" and "TTSService" in str(
            charge.get("processor", "")
        ):
            instant = _ms(e.get("timestamp"))
            if not math.isnan(instant):
                paroles.append((instant, instant, "agent"))
            continue
        if e.get("type") == "rtf-bot-text":
            qui = "agent"
        elif e.get("type") == "rtf-user-transcription" and charge.get("final"):
            qui = "caller"
        else:
            continue
        debut = _ms(charge.get("timestamp") or e.get("timestamp"))
        fin = _ms(charge.get("end_timestamp"))
        if math.isnan(debut):
            continue
        paroles.append((debut, debut if math.isnan(fin) else max(fin, debut), qui))
    trouves = []
    for e in evenements:
        if e.get("type") != "rtf-function-call-end":
            continue
        instant = _ms(e.get("timestamp"))
        if math.isnan(instant):
            continue
        # La prochaine parole active à partir de l'outil : en cours (elle le couvre) ou à venir.
        actives = [
            (max(debut, instant), qui) for debut, fin, qui in paroles if fin >= instant
        ]
        if not actives:
            continue
        reprise, qui = min(actives)
        ecart = (reprise - instant) / 1000
        if ecart > seuil_s:
            trouves.append(
                {
                    "turn": e.get("turn"),
                    "tool": (e.get("payload") or {}).get("function_name"),
                    "secs": round(ecart, 3),
                    "broken_by": qui,
                    "model_pass_after_tool": _passe_apres_les_outils(
                        evenements, e.get("turn")
                    ),
                }
            )
    return trouves


def _passe_apres_les_outils(evenements: list[dict], tour: Any) -> bool | None:
    """Le modèle a-t-il été relancé après le dernier outil du tour ? Signature du défaut #5960 :
    NON (la relance est sautée). Oui avec un silence : l'agent a produit une passe que rien n'a
    dite (réponse vide, coupée…), un autre défaut. ``None`` : pas de détail de latence."""
    du_tour = [e for e in evenements if e.get("turn") == tour]
    details = [
        e.get("payload") or {}
        for e in du_tour
        if e.get("type") == "mark-latency-breakdown"
    ]
    if not details:
        return None
    passes = sum(
        1
        for x in (details[-1].get("ttfb") or [])
        if "LLMService" in str(x.get("processor", ""))
    )
    outils = sum(1 for e in du_tour if e.get("type") == "rtf-function-call-start")
    return passes > outils


def _incidents(run: dict, latence: dict, seuils: Any = None) -> dict:
    elements = []
    seuil = (
        getattr(seuils, "silence_apres_outil_s", None) or SEUIL_SILENCE_APRES_OUTIL_S
    )
    for s in silences_apres_outil(run, seuil):
        elements.append(
            {
                "turn": s["turn"],
                "kind": "silence_after_tool",
                "fatal": False,
                "processor": s["tool"],
                "detail": {
                    "secs": s["secs"],
                    "broken_by": s["broken_by"],
                    "model_pass_after_tool": s["model_pass_after_tool"],
                    "threshold_secs": seuil,
                },
            }
        )
    for e in _evenements(run):
        if e.get("type") != "rtf-pipeline-error":
            continue
        charge = e.get("payload") or {}
        limite = (
            str(charge.get("code")) == "1300"
            or "RateLimit" in str(charge.get("exception_type"))
            or "429" in str(charge.get("error"))
        )
        elements.append(
            {
                "turn": e.get("turn"),
                "kind": "model_rate_limited" if limite else "pipeline_error",
                "fatal": bool(charge.get("fatal")),
                "processor": charge.get("processor"),
                "detail": charge.get("exception_type"),
            }
        )
    for brique, v in (_connexions(run) or {}).items():
        for nature, cle in (
            ("provider_disconnected", "disconnections"),
            ("provider_error", "errors"),
        ):
            for e in v[cle]:
                elements.append(
                    {
                        "turn": e.get("turn"),
                        "kind": nature,
                        "fatal": False,
                        "processor": e.get("service"),
                        "detail": e.get("error") or brique,
                    }
                )
    for e in _evenements(run):
        charge = e.get("payload") or {}
        if (
            e.get("type") == TYPE_REQUETE_MODELE
            and (charge.get("attempt") or 0) > 0
            and (charge.get("status") or 0) < 400
        ):
            elements.append(
                {
                    "turn": e.get("turn"),
                    "kind": "model_retried",
                    "fatal": False,
                    "processor": charge.get("service"),
                    "detail": _nombre_fini(charge.get("lost_secs")),
                }
            )
    # [.mark] l-agent-travaille, L7 (PN8): the outage fallback and the model's timeouts.
    for e in _evenements(run):
        charge = e.get("payload") or {}
        if e.get("type") == "mark-panne":
            elements.append(
                {
                    "turn": e.get("turn"),
                    "kind": "outage_fallback",
                    "fatal": True,
                    "processor": charge.get("brique"),
                    "detail": f"{charge.get('raison')} → {charge.get('decision')}",
                }
            )
        elif e.get("type") == "mark-delai-modele-depasse":
            elements.append(
                {
                    "turn": e.get("turn"),
                    "kind": "model_timeout",
                    "fatal": False,
                    "processor": None,
                    "detail": f"{charge.get('moment')} > {charge.get('delay_secs')} s (attempt {charge.get('attempt')})",
                }
            )
    debuts = [e for e in _evenements(run) if e.get("type") == "rtf-function-call-start"]
    fins = {
        (e.get("payload") or {}).get("tool_call_id")
        for e in _evenements(run)
        if e.get("type") == "rtf-function-call-end"
    }
    for e in debuts:
        if (e.get("payload") or {}).get("tool_call_id") not in fins:
            elements.append(
                {
                    "turn": e.get("turn"),
                    "kind": "tool_never_finished",
                    "fatal": False,
                    "processor": None,
                    "detail": (e.get("payload") or {}).get("function_name"),
                }
            )
    for tour in latence.get("turns") or []:
        if tour.get("slow"):
            elements.append(
                {
                    "turn": tour["turn"],
                    "kind": "slow_turn",
                    "fatal": False,
                    "processor": None,
                    "detail": tour["silence_secs"],
                }
            )
    return {"status": OK, "items": elements}


# fiabilite-orchestration, lot 9 (F8, F11) : le chronomètre par tour et la mesure M2.
CLE_CONNEXIONS_MODELE = "mark_connexions_modele"
CLE_RESEAU = "mark_reseau"


def _chrono(run: dict) -> dict:
    """Une ligne par tour (dernier mot de l'appelant selon Soniox → premier son sorti de la voix,
    étape par étape) et M1, M2 et l'oreille côte à côte. ``not_captured`` : aucun tour avec détail
    de latence."""
    chrono = chronometre_du_run(run)
    if not chrono["tours"]:
        return {"status": NON_CAPTE}
    percu = _contexte(run).get("mark_silences")
    entendu = percu.get("median_secs") if isinstance(percu, dict) else None
    return {
        "status": OK,
        "turns": [
            {
                "turn": t["tour"],
                "step": t["noeud"],
                "measured": t["mesure"],
                "not_measured_reason": t["raison"],
                "passes": t["passes"],
                "stages": {
                    "turn_closed": t["finDeTour"],
                    "request_sent": t["requete"],
                    "first_model_word": t["premierMot"],
                    "first_sentence": t["phrase"],
                    "sent_to_voice": t["voix"],
                    "first_sound": t["premierSon"],
                },
            }
            for t in chrono["tours"]
        ],
        "controls": controle_des_mesures(run, _nombre_fini(entendu)),
        "m2_count": len(chrono["m2"]),
    }


def _reseau(run: dict) -> dict:
    """Connexions aux fournisseurs (transcription, voix : connexions, coupures, délai de la première
    connexion depuis le branchement ; modèle : connexions ouvertes ou reprises, par agent) et
    qualité de la liaison audio WebRTC relevée pendant l'appel. ``not_captured`` : rien de relevé."""
    briques: dict[str, dict] = {}
    for e in _evenements(run):
        if e.get("type") != TYPE_CONNEXION:
            continue
        charge = e.get("payload") or {}
        b = briques.setdefault(
            charge.get("component") or "?",
            {"connected": 0, "disconnected": 0, "errors": 0, "first_connect_secs": None},
        )
        if charge.get("event") == "connected":
            b["connected"] += 1
            apres = _nombre_fini(charge.get("after_secs"))
            if b["first_connect_secs"] is None and apres is not None:
                b["first_connect_secs"] = apres
        elif charge.get("event") == "disconnected":
            b["disconnected"] += 1
        elif charge.get("event") == "error":
            b["errors"] += 1
    brut = _contexte(run).get(CLE_CONNEXIONS_MODELE)
    modele = None
    if isinstance(brut, list) and brut:
        modele = {
            "opened": sum(1 for x in brut if x.get("event") == "opened"),
            "reused": sum(1 for x in brut if x.get("event") == "reused"),
            "items": brut,
        }
    liaison = _contexte(run).get(CLE_RESEAU)
    if not briques and modele is None and not isinstance(liaison, dict):
        return {"status": NON_CAPTE}
    return {
        "status": OK,
        "providers": briques,
        "model": modele,
        "link": liaison if isinstance(liaison, dict) else {"status": NON_CAPTE},
    }



def _bloc(nom: str, calcul: Callable[[], dict], run_id: Any) -> dict:
    try:
        return calcul()
    except Exception as erreur:  # noqa: BLE001 — R1 : un bloc en échec se VOIT à l'écran
        logger.warning(
            f"[analyse du run {run_id}] bloc {nom} indisponible : {type(erreur).__name__}"
        )
        return {"status": INDISPONIBLE, "reason": type(erreur).__name__}


def _sans_nan(valeur: Any) -> Any:
    """JSON n'a pas de NaN (le serveur refuserait la réponse) : un NaN devient ``None``,
    comme ``JSON.stringify`` l'écrit côté labo."""
    if isinstance(valeur, float) and math.isnan(valeur):
        return None
    if isinstance(valeur, dict):
        return {k: _sans_nan(v) for k, v in valeur.items()}
    if isinstance(valeur, list):
        return [_sans_nan(v) for v in valeur]
    return valeur


def analyser_run(
    run: dict,
    *,
    portes: set[str] | None = None,
    champs_fiche: list[str] | None = None,
    reglages_fenetre: Any = None,
) -> dict:
    """L'analyse complète, bloc par bloc.

    ``portes`` : les noms d'outil des transitions de la définition jouée (``None`` si la
    définition n'a pas pu être lue : les outils autres que la prise de notes restent alors
    « tool_or_transition »). ``champs_fiche`` : les champs déclarés de la fiche, pour montrer
    ceux restés vides.
    """
    identifiant = run.get("id")
    latence = _bloc(
        "latency",
        lambda: _latence(
            run,
            portes,
            getattr(getattr(reglages_fenetre, "seuils", None), "tour_lent_s", None)
            or SEUIL_TOUR_LENT_S,
        ),
        identifiant,
    )
    seuils = getattr(reglages_fenetre, "seuils", None)
    incidents = _bloc(
        "incidents", lambda: _incidents(run, latence, seuils), identifiant
    )
    contexte = _contexte(run)
    resume = _bloc(
        "summary",
        lambda: {
            "status": OK,
            "agent_id": run.get("workflow_id"),
            "definition_id": run.get("definition_id"),
            "channel": CANAUX.get(run.get("mode"), "phone"),
            "mode": run.get("mode"),
            "duration_secs": (run.get("usage_info") or {}).get("call_duration_seconds"),
            "disposition": contexte.get("call_disposition"),
            # Lot 2 (L5) : consommation × table de prix de l'organisation, au tarif daté.
            "cost": cout_du_run(run, reglages_fenetre),
            # Lot 2 : quel code et quelle version de l'agent ont joué l'appel (absent des runs
            # d'avant le chantier : « not_captured »).
            "version": _estampille(run).get("mark_version") or {"status": NON_CAPTE},
            "incident_count": len(incidents.get("items") or []),
        },
        identifiant,
    )
    return _sans_nan(
        {
            "version": VERSION,
            "run_id": identifiant,
            "summary": resume,
            "latency": latence,
            "providers": _bloc("providers", lambda: _fournisseurs(run), identifiant),
            "reading_modules": _bloc(
                "reading_modules", lambda: _modules(run), identifiant
            ),
            "record": _bloc("record", lambda: _fiche(run, champs_fiche), identifiant),
            "path": _bloc("path", lambda: _parcours(run, portes), identifiant),
            "conversation": _bloc(
                "conversation", lambda: _conversation(run), identifiant
            ),
            "incidents": incidents,
            # fiabilite-orchestration, lot 9 : le chronomètre par tour (M2) et la santé des connexions.
            "chrono": _bloc("chrono", lambda: _chrono(run), identifiant),
            "network": _bloc("network", lambda: _reseau(run), identifiant),
            # La mesure du labo telle quelle (``mesures-run.mjs`` la lit ici, décision L1) : mêmes
            # clés, mêmes valeurs, nombre de post-scriptums au lieu de leur contenu.
            "lab_measures": _bloc(
                "lab_measures",
                lambda: {
                    "status": OK,
                    **{
                        **(m := mesurer_run(run)),
                        "postScriptums": len(m["postScriptums"]),
                    },
                },
                identifiant,
            ),
        }
    )
