"""[.mark] Clôture du moteur, lot 3, CMD-11 reprise 3 (troisième audit, décisions du coordinateur du 03/12 15 h 08 ; Q-N4 tranchée par Pierre le 03/12 14 h 56).

- Q-N4 : un « oui » ne vaut que s'il répond à une question ENTENDUE APRÈS le dernier changement ; chaque changement ouvre une question neuve (identifiant neuf) ;
  un « oui » à une question périmée est refusé et la question est posée. Le modèle pose la question avec ses mots (aucune phrase imposée en plus).
- Numéro : quand le « non » ramène un autre numéro, le code dit sa phrase de numéro (celle du catalogue).
- Famille : la question de l'annulation (un « oui » non entendu ne vaut pas), la question du changement reposée après un « non » à l'annulation, le changement refusé
  pendant la question.
"""

from __future__ import annotations

import json
import uuid

from api.services.actions_communes import conversation as CONV
from api.services.commande import contrat as K
from api.services.commande import porte as PORTE
from api.services.commande import registre as RQ
from api.tests.mark.partie_1 import aides_de_la_commande as AC


def _question(p: dict) -> dict:
    return CONV.question_de(p) or {}


def _question_du_changement(p: dict) -> dict:
    q = _question(p)
    return q if q.get("type") == RQ.TYPE_CHANGEMENT_A_RELIRE else {}


def _faits(retour: dict) -> dict:
    faits: dict = {}
    for x in (retour or {}).get("resultats") or []:
        faits.update(x.get("faits") or {})
    return faits


def _raisons(retour: dict) -> list[str]:
    return [str(x.get("raison")) for x in (retour or {}).get("refus") or []]


async def _enregistree(essai_de):
    e = await essai_de("casa-italia")
    await AC.a_emporter(e)
    await AC.premier_article(e)
    await AC.refuser_la_proposition(e)
    await AC.jusqu_a_l_enregistrement(e)
    return e


async def test_q_n4_heure_seule_un_oui_sans_question_entendue_ne_vaut_pas_puis_la_question_entendue_le_fait_valoir(essai_de):
    """Q-N4 (Pierre 03/12 14 h 56 ; coordinateur 15 h 08, moyen 1) : Client « Plutôt pour 19 h. » / (rien n'est parti à la voix : aucune question entendue) / Client « Oui. » / avant :
    accepté, la version écrite devient la référence / après : pas accepté, la question reste et elle est reposée dans ce tour ; le modèle la pose avec ses mots (« C'est noté pour
    dix-neuf heures, c'est bon ? »), le « oui » suivant vaut."""
    e = await _enregistree(essai_de)
    e.voix = False
    await e.tour("Plutôt pour dix-neuf heures.", heure="dix-neuf heures")
    q = _question_du_changement(e.p)
    assert q.get("id"), _question(e.p)
    r = await e.tour("Oui.", reponse={"question_id": q["id"], "sens": "accepte"})
    assert isinstance(e.p.get(K.CLE_VERSION_A_RELIRE), dict), "un « oui » sans question entendue a été accepté"
    reposee = _question_du_changement(e.p)
    assert reposee.get("id") == q["id"] and reposee.get("nee_au_tour") == e.fiche_de_l_appel.get(K.CLE_DU_TOUR), (reposee, r)
    dit = AC.dire_du_modele(e, r, "C'est noté pour dix-neuf heures, c'est bon ?")
    assert dit and str(dit).rstrip().endswith("?"), dit
    await e.tour("Oui.", reponse={"question_id": q["id"], "sens": "accepte"})
    assert K.CLE_VERSION_A_RELIRE not in e.p and not _question_du_changement(e.p), (_question(e.p), e.p.get(K.CLE_VERSION_A_RELIRE))


async def test_q_n4_heure_seule_relance_ratee_le_oui_ne_vaut_pas(essai_de):
    """Q-N4 : Client « Plutôt pour 19 h. » / le modèle dit « C'est noté. » sans question, sa relance tombe (429) : rien ne pose « c'est bon ? » / Client « Oui. » / pas accepté."""
    from api.tests.mark.partie_1.test_p1f_lot7c6_voix_apres_relance_ratee import _voix_apres_la_fiche

    e = await _enregistree(essai_de)
    e.voix = False  # décor : ce qui part à la voix est jugé par la vraie parole ci-dessous (la voix de l'essai, Q-N4, dirait la question comme un modèle obéissant)
    r = await e.tour("Plutôt pour dix-neuf heures.", heure="dix-neuf heures")
    dit, _ = await _voix_apres_la_fiche(e, r, "C'est noté.")
    # une seule voix : le code ne pose aucune question de lui-même ; ce qui sort est la phrase réglée de l'agent (P3), jamais « c'est bon ? »
    assert "c'est bon" not in str(dit).lower(), dit
    q = _question_du_changement(e.p)
    assert q.get("id"), _question(e.p)
    await e.tour("Oui.", reponse={"question_id": q["id"], "sens": "accepte"})
    assert isinstance(e.p.get(K.CLE_VERSION_A_RELIRE), dict), "un « oui » à une question jamais entendue a été accepté"
    assert _question_du_changement(e.p).get("id") == q["id"], _question(e.p)


async def test_q_n4_chaque_changement_ouvre_une_question_neuve_et_un_oui_a_la_question_perimee_est_refuse(essai_de):
    """Q-N4 : Client « Mettez-en deux. » / code « …, c'est bon ? » (entendue) / Client « Et plutôt pour 19 h. » (un changement de plus, la question d'avant est périmée) / Client
    « Oui. » à la question d'avant / avant : même identifiant, le « oui » accepté sans que la nouvelle version soit entendue / après : un identifiant neuf, le « oui » périmé refusé
    (``question_inconnue``), la référence ne bouge pas, la question en attente est la neuve."""
    e = await _enregistree(essai_de)
    await e.tour("Mettez-en deux.", changer_quantite=[{"ligne": e.p["lignes"][0]["n"], "quantite": 2}])
    q1 = _question_du_changement(e.p)
    assert q1.get("id"), _question(e.p)
    await e.tour("Et plutôt pour dix-neuf heures.", heure="dix-neuf heures")
    q2 = _question_du_changement(e.p)
    assert q2.get("id") and q2["id"] != q1["id"], (q1, q2)
    r = await e.tour("Oui.", reponse={"question_id": q1["id"], "sens": "accepte"})
    assert "question_inconnue" in _raisons(r), r
    assert isinstance(e.p.get(K.CLE_VERSION_A_RELIRE), dict), "un « oui » à une question périmée a été accepté"
    assert _question_du_changement(e.p).get("id") == q2["id"], _question(e.p)


async def test_q_n4_deux_changements_de_quantite_deux_identifiants(essai_de):
    """Q-N4 (chaque changement ouvre une question neuve) : Client « Mettez-en deux. » / « Non, trois. » (sans répondre) : deux questions, deux identifiants."""
    e = await _enregistree(essai_de)
    n = e.p["lignes"][0]["n"]
    await e.tour("Mettez-en deux.", changer_quantite=[{"ligne": n, "quantite": 2}])
    q1 = _question_du_changement(e.p)
    await e.tour("Plutôt trois.", changer_quantite=[{"ligne": n, "quantite": 3}])
    q2 = _question_du_changement(e.p)
    assert q1.get("id") and q2.get("id") and q1["id"] != q2["id"], (q1, q2)


async def test_numero_au_non_le_modele_dit_le_numero_qui_revient(essai_de):
    """Coordinateur 03/12 15 h 08, moyen 2 : réglage « numéro préfixé par le type », E… à emporter, reprise d'un autre appel / Client « Finalement en livraison. » / code « Votre numéro
    de commande devient L…, …, c'est bon ? » / Client « Non. » / avant : le numéro revenait à E… sans être dit / après : le modèle dit le numéro E… (consigne du numéro), le code ne dit rien"""
    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import premiere_commande, retrouver, second_appel

    e1, ancienne, court = await premiere_commande(essai_de)
    c, site = e1.monde.c, e1.monde.a
    await c.execute("UPDATE mark.resto_reglage SET numero_mode = 'type' WHERE site_id = $1", site)
    await c.execute("UPDATE mark.resto_commande SET numero_court = 'E' || $2 WHERE numero = $1", uuid.UUID(ancienne), court)
    e2 = await second_appel(e1)
    await retrouver(e2)
    await e2.tour("Finalement en livraison au 12 rue de la République à Senlis.", mode_de_retrait="livraison", adresse="12 rue de la République", commune="Senlis")
    q = _question_du_changement(e2.p)
    assert q.get("id"), _question(e2.p)
    r = await e2.tour("Non.", reponse={"question_id": q["id"], "sens": "refuse"})
    assert _faits(r).get("version_d_avant_reste") is True, r
    assert str((e2.p.get("enregistree") or {}).get("numero_court")) == f"E{court}", e2.p.get("enregistree")
    textes = e2.fiche_de_l_appel.get(PORTE.CLE_TEXTES_DU_CODE) or {}
    assert not textes.get("suffixe"), textes  # une seule voix : le code ne dit plus la phrase du numéro, le modèle le dit (consigne du numéro)
    assert textes.get("a_faire_du_numero") == PORTE.A_DU_NUMERO_DE_COMMANDE_CHANGE, textes


async def test_numero_au_non_temoin_meme_numero_rien_de_plus(essai_de):
    """Témoin : « Mettez-en deux. » / « Non. » : le numéro ne change pas, le code ne dit aucune phrase de numéro."""
    e = await _enregistree(essai_de)
    await e.tour("Mettez-en deux.", changer_quantite=[{"ligne": e.p["lignes"][0]["n"], "quantite": 2}])
    q = _question_du_changement(e.p)
    await e.tour("Non.", reponse={"question_id": q["id"], "sens": "refuse"})
    textes = e.fiche_de_l_appel.get(PORTE.CLE_TEXTES_DU_CODE) or {}
    assert "numéro" not in str(textes.get("suffixe") or "").lower(), textes


async def test_famille_annulation_un_oui_sans_question_entendue_n_annule_pas(essai_de):
    """Famille (même règle que la relecture et le changement) : Client « Annulez ma commande. » / (rien n'est parti à la voix) / Client « Oui. » / avant : annulée sans question
    entendue / après : rien n'est annulé, la question reste ; le modèle la pose avec le montant, le « oui » suivant annule."""
    e = await _enregistree(essai_de)
    e.voix = False
    r = await e.tour("Annulez ma commande.", annuler_une_commande_enregistree=True)
    q = _question(e.p)
    assert q.get("type") == RQ.TYPE_ANNULATION, q
    r = await e.tour("Oui.", reponse={"question_id": q["id"], "sens": "accepte"})
    assert not e.p.get("annulee") and _question(e.p).get("type") == RQ.TYPE_ANNULATION, (e.p.get("etape"), _question(e.p), r)
    dit = AC.dire_du_modele(e, r, f"Vous voulez vraiment annuler votre commande de {RQ.montant_enregistre_dit(e.p)} ?")
    assert dit and str(dit).rstrip().endswith("?"), dit
    await e.tour("Oui.", reponse={"question_id": _question(e.p)["id"], "sens": "accepte"})
    assert e.p.get("annulee") or not e.p.get("enregistree") or "annul" in json.dumps(e.retours[-1], ensure_ascii=False), e.retours[-1]


async def test_famille_non_a_l_annulation_pendant_la_question_du_changement_la_question_est_reposee(essai_de):
    """Faible de l'audit, même famille : « Mettez-en deux. » (« c'est bon ? ») / « Annulez ma commande. » / « Non. » / avant : la question du changement revenait en silence (aucune
    consigne) / après : elle est reposée, le modèle reçoit de quoi la poser."""
    e = await _enregistree(essai_de)
    await e.tour("Mettez-en deux.", changer_quantite=[{"ligne": e.p["lignes"][0]["n"], "quantite": 2}])
    await e.tour("Annulez ma commande.", annuler_une_commande_enregistree=True)
    q = _question(e.p)
    assert q.get("type") == RQ.TYPE_ANNULATION, q
    await e.tour("Non.", reponse={"question_id": q["id"], "sens": "refuse"})
    assert _question_du_changement(e.p).get("id"), _question(e.p)
    textes = e.fiche_de_l_appel.get(PORTE.CLE_TEXTES_DU_CODE) or {}
    assert textes.get("a_faire"), textes


async def test_famille_changement_refuse_pendant_la_question_ne_dit_pas_la_version_d_avant(essai_de, monkeypatch):
    """Faible de l'audit, même famille : « Mettez-en deux. » (« c'est bon ? » attend) / « Mettez-en trois. » refusé (rupture) / avant : le fait ``version_d_avant_reste`` disait
    que la version accordée restait, alors que la version à confirmer (deux) reste en base / après : pas ce fait ; la question attend toujours."""
    from api.services.commande.moteur import changement
    from api.services.commande.resultat import Resultat

    e = await _enregistree(essai_de)
    n = e.p["lignes"][0]["n"]
    await e.tour("Mettez-en deux.", changer_quantite=[{"ligne": n, "quantite": 2}])
    q = _question_du_changement(e.p)

    async def refuse(*_a, **_k):
        return Resultat("INTERDIT", {"raison": "rupture"}, "")

    monkeypatch.setattr(changement, "chiffrer_le_panier", refuse)
    r = await e.tour("Mettez-en trois.", changer_quantite=[{"ligne": n, "quantite": 3}])
    assert not _faits(r).get("version_d_avant_reste"), r
    assert _question_du_changement(e.p).get("id") == q.get("id"), _question(e.p)
