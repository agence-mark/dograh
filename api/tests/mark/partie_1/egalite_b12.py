"""[.mark] Chantier Partie 1, lot 3, étape 12 (D67) : égalité banc et fork à la vraie porte, sans requête (le test : ``test_l03_porte.py``).

Les réponses du modèle enregistrées en B12 (version finale, commande, répétition 0 : ``reponses_b12/commande.json``, copiées de
``banc-b12/resultats/conv-leger-commande-entier-final.jsonl``) sont servies telles quelles à la vraie porte (``porte.executer``), sur la carte de
Casa Italia du banc A ; après chaque tour, le panier obtenu (lignes, mode, commande enregistrée) et le refus rendu (oui ou non) sont comparés à ceux
que le banc a enregistrés. Aucun appel à un fournisseur de modèle (garde du dossier). Les phrases dites sont comparées au lot 6.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from api.services.actions_communes import conversation as CONV
from api.services.commande import registre as RQ
from api.services.workflow.parole_de_la_fiche import noter_la_consigne_demandee

ICI = Path(__file__).parent
REPONSES = json.loads((ICI / "reponses_b12" / "commande.json").read_text(encoding="utf-8"))
CONVERSATIONS = [c["conversation"] for c in REPONSES["conversations"]]

# Les écarts au banc qui viennent de la cuisine (``moteur.py``), pas de la porte : chacun a sa ligne dans ``a-trancher.md`` et son lot.
ECARTS_DE_LA_CUISINE: dict[str, str] = {
    # Clôture B1 (registre des questions) : ces fiches de B12 ont été écrites par le modèle CONTRE l'ancien contrat ; elles citent une question close
    # (conv5 : la proposition du Coca, tombée quand le Coca est entré au panier, RC9) ou l'ancien numéro d'une relecture reposée (conv3 : Q-3, le
    # registre garde Q-2, RC9). La règle nouvelle n'écarte que la case ``reponse`` (jamais le reste) : le panier et la fin sont justes, le drapeau
    # « refus » diffère. À réécrire en tests de règle au lot B6 (audit des tests § 2, groupe des égalités B12).
    "conv3-taille": "B1 : fiche B12 qui cite l'ancien numéro de la relecture reposée (Q-3 ; le registre garde Q-2)",
    "conv5-consigne": "B1 : fiche B12 qui répond à la proposition déjà close (Coca entré au panier)",
    # DC3 (Evan, 22/11) : la proposition se ferme au premier tour sans « oui » ; ces fiches B12 y répondent un tour plus tard (« oui je prends le coca
    # offert », « pas de coca ») : la réponse à une question close n'écarte que sa case ; l'article se demande par son nom
    "conv2-hors-zone": "DC3 : fiche B12 qui répond à la proposition close au tour d'avant (changement de mode sans « oui »)",
    "conv4-allergie": "DC3 : fiche B12 qui répond à la proposition close au tour d'avant (question sur l'allergie sans « oui »)",
    "conv6-recommencer-annuler": "T80 : « annulez tout » devant un panier qui a des lignes est refusé tant que le client n'a pas confirmé (fiche B12 écrite avant la confirmation)",
}
# Lot 7b-C5 (décision d'Evan 25/11 8 h 45) : plus aucun écart n'est « le code complète ou remplace la phrase du modèle » : le code relance le modèle avec le fait (``repli.consigne_de_relance``), une fois par tour.
ECARTS_DE_LA_PAROLE: dict[str, str] = {
    "conv3-taille": ECARTS_DE_LA_CUISINE["conv3-taille"] + " ; lot 7b-C5 (décision d'Evan 25/11 8 h 45) : la relance retenue n'est plus remplacée par le code, le modèle est relancé avec le fait",
    "conv2-hors-zone": ECARTS_DE_LA_CUISINE["conv2-hors-zone"],
    # B2 (M3, règle 1) : une phrase dite seule qui ne demande pas ce qui manque est jetée ; le modèle repasse et le demande avec ses mots
    "conv4-allergie": "B2 : « Je vais vérifier pour votre allergie aux noix. » ne demande pas ce qui manque : le modèle repasse ; C6 (décision 25/11 9 h 30) n° 11 : le prix de la proposition est dit par le modèle dans sa question, plus par le code après elle",
    "conv6-recommencer-annuler": "B2 : « Pas de problème, je vous attends. » ne demande pas ce qui manque : le modèle repasse (C5 : relancé une fois avec le fait)",
    # B2 (TF2, H18) : une commande enregistrée puis changée dit son nouveau total par le code (avant : la phrase écrite avant le changement)
    "conv8-apres-enregistrement": "B2 (TF2) : le nouveau total d'une commande enregistrée changée est dit par le code ; C6 (décision 25/11 9 h 30) n° 11 : le prix de la proposition est dit par le modèle dans sa question, plus par le code après elle",
    # Lot 7b (Q1) : le minimum de la livraison n'est plus dit par le code avant la phrase du modèle ; le retour le donne au modèle, qui le dit avec ses mots (la phrase enregistrée du banc ne le dit pas)
    "conv5-consigne": "Lot 7b (Q1) : le minimum n'est plus dit par le code, il est un fait que le modèle dit ; C6 (décision 25/11 9 h 30) n° 11 : le prix de la proposition est dit par le modèle dans sa question, plus par le code après elle",
    # C6 n° 3b et 4 (décision d'Evan 25/11 9 h 30) : la relecture est dite par le modèle ; le code ne dit plus que la phrase réglée du total après la sienne ; C6 n° 11 : le prix de la
# proposition passe au modèle (conv1, conv4, conv5, conv8). Relu au n° 12 : les huit conversations restent des écarts, chacun pour la raison écrite ici.
    "conv1-livraison-refus": "C6 (décision 25/11 9 h 30) : la relecture passe au modèle, le code ne dit que la phrase du total ; n° 11 : le prix de la proposition est dit par le modèle",
    "conv7-heure": "C6 (décision 25/11 9 h 30) : la relecture après un changement passe au modèle, le code ne dit que la phrase du nouveau total",
}

# Les statuts du module que le banc range en refus (son ``REFUSE`` et son ``INTROUVABLE``).
REFUS_DU_MODULE = frozenset({"HORS_ZONE", "INTROUVABLE", "RUPTURE", "HORS_CARTE", "INTERDIT"})


def _sans_presentation(ligne: str) -> str:
    """Le banc écrit la déclinaison unique et l'offre dans le nom (« Coca-Cola 33 cl offerte ») ; le fork les porte à part (prix, offre)."""
    return re.sub(r"\s+(\d+\s*cl|offerte?)\b", "", ligne).strip()


def _lignes(e) -> list[str]:
    return sorted(f"{l['quantite']} x {l['nom']}" for l in e.p["lignes"])


async def ecarts_de_la_conversation(e, conversation: dict) -> list[str]:
    """Joue les fiches enregistrées d'une conversation à la vraie porte ; rend les écarts au banc, tour par tour."""
    ecarts = []
    for i, tour in enumerate(conversation["tours"]):
        e.dit(tour["dit"])
        refuse = False
        for appel in tour["appels"]:
            if appel["nom"] != "fiche":
                continue
            retour = await e.fiche(**appel["args"])
            # le banc compte un refus de la fiche ET un refus du module (``REFUSE``, ``INTROUVABLE`` : ``appel_b12._executer_commande``) ;
            # au fork, le refus du module est le statut métier d'un résultat (hors zone, rupture…), la fiche restant appliquée
            refuse = refuse or bool(retour.get("refus")) or any(r.get("statut_du_module") in REFUS_DU_MODULE for r in retour.get("resultats") or [])
        # K3 : l'agent du banc B12 demande la consigne du livreur une fois, puis passe à autre chose (réputée répondue) : le fork la note au journal quand la phrase du modèle sort du contrôle
        noter_la_consigne_demandee(e.p, sortie=True)
        # DC10 : au fork, le modèle relit le numéro dicté et attend le « oui » (ce n'est plus un réglage éteignable) ; l'agent du banc B12 n'a pas cette relecture : le « oui » est donné ici
        q = CONV.question_de(e.p) or {}
        if q.get("type") == RQ.TYPE_DU_NUMERO_DICTE:
            await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
        annulee = bool(e.p.get("annulee"))
        obtenu = {"lignes": [] if annulee else [_sans_presentation(x) for x in _lignes(e)], "refus": refuse, "mode": e.p.get("mode"),
                  "enregistree": bool(e.p.get("enregistree")), "annulee": annulee}
        attendu = {"lignes": [] if tour["annulee"] else sorted(_sans_presentation(x) for x in tour["lignes"]), "refus": tour["refus"] > 0, "mode": tour["mode"],
                   "enregistree": tour["enregistree"], "annulee": tour["annulee"]}
        if obtenu != attendu:
            ecarts.append(f"{conversation['conversation']} tour {i} « {tour['dit'][:50]} » : banc {attendu} / fork {obtenu}")
    return ecarts
