"""[.mark] Clôture du moteur, lot 3 : les faibles de la commande au téléphone (lot 1 des faibles, ``cloture/faibles-lot-3-lots.md`` § 1 et § 2 ; décisions § 3).

- F1 (CMD-7/8) : panier vidé en « à clore », puis reprise d'une commande d'un autre appel.
- F2 à F7 (CMD-11) : la question « c'est bon ? » d'un changement (non à l'annulation, changement refusé, heure seule, monnaie à rendre, numéro au « non », question reposée).
- F8 à F10 (E18) : le total d'avant, l'ordre de « reste comme avant », l'adresse après « non, et en livraison ».
- F13, F14, F15 (99-a-valider, Q-N6, appliquées en attendant Pierre) : l'heure redite au « non » si elle change ; un changement périme la question d'annulation ;
  un « oui » au numéro dicté ne vaut que pour sa relecture entendue après la dernière dictée.
"""

from __future__ import annotations

import json

import pytest

from api.services.actions_communes import conversation as CONV
from api.services.actions_communes import parole as PAROLE
from api.services.commande import contrat as K
from api.services.commande import etape as ETAPE
from api.services.commande import porte as PORTE
from api.services.commande import registre as RQ
from api.services.mots_dits import montant_en_lettres
from api.services.phrases.catalogue import MOTIFS, NUMERO_DE_COMMANDE_CHANGE, TOTAL_APRES_CORRECTION
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1 import combinaisons as C

RESTE_COMME_AVANT = "sa commande reste comme avant"  # le fait ``version_d_avant_reste`` (``porte.A_FAIRE_DES_FAITS``), écrit ici à la main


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


def _textes(e) -> dict:
    return e.fiche_de_l_appel.get(PORTE.CLE_TEXTES_DU_CODE) or {}


def _phrases_du_total(total: int) -> list[str]:
    dit = montant_en_lettres(int(total))
    return [v.replace("{total}", dit) for v in MOTIFS[TOTAL_APRES_CORRECTION].variantes_defaut]


async def _enregistree(essai_de, **reglement):
    e = await essai_de("casa-italia")
    await AC.a_emporter(e)
    await AC.premier_article(e)
    await AC.refuser_la_proposition(e)
    await AC.jusqu_a_l_enregistrement(e, **reglement)
    return e


async def _e18(faire_monde, monkeypatch):
    """E16 (une margherita enregistrée), puis « mettez-en deux » (G8) : « c'est bon ? » attend."""
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await partie.recette("E16")
    await partie.geste("G8")
    assert _question_du_changement(partie.p).get("id"), CONV.question_de(partie.p)
    return partie


# --------------------------------------------------------------------------- F1 (CMD-7/8)


# R-G F1 tranchée (coordinateur 04/12 02 h 00) : un panier vidé en « à clore » repart « en cours » ; le xfail strict est retiré
async def test_f1_panier_vide_a_clore_puis_gardez_la_commande_d_un_autre_appel(essai_de, monkeypatch):
    """F1 : commande d'un autre appel reprise puis annulée (« oui ») ; fermé, Client « Une regina, c'est tout. » (à clore : l'heure proposée attend) / « Non, on recommence. »
    (panier vidé, toujours à clore) / « Finalement, gardez ma commande de tout à l'heure. » / avant : la reprise lève une erreur que la porte ne rattrape pas (à clore +
    enregistrée est impossible, CMD-7) / après : la commande de l'autre appel redevient celle de cet appel."""
    from api.tests.mark.partie_1.test_l20_file_des_questions import _fermer
    from api.tests.mark.partie_1.test_p1f_lot10b_c_audit_fable import CASE_GARDER, _oui
    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import premiere_commande, retrouver, second_appel

    e1, ancienne, _ = await premiere_commande(essai_de)
    e2 = await second_appel(e1)
    await retrouver(e2)
    await e2.tour("annulez-la", annuler_une_commande_enregistree=True)
    await _oui(e2)
    assert e2.p.get(ETAPE.CLE_ANNULATION_DEMANDEE), e2.retours[-1]
    await _fermer(e2, monkeypatch)
    await e2.tour("une regina normale", ajouter=[{"article": "regina", "quantite": 1, "variante": "Normale"}])
    await AC.refuser_la_proposition(e2)
    await e2.tour("c'est tout", c_est_tout=True)
    if ETAPE.courante(e2.p) != ETAPE.A_CLORE and _question(e2.p).get("type") == "heure_proposee":
        await e2.tour("c'est tout", c_est_tout=True)
    assert ETAPE.courante(e2.p) == ETAPE.A_CLORE, (ETAPE.courante(e2.p), _question(e2.p), e2.retours[-1])
    r = await e2.tour("non, on recommence tout", vider_le_panier=True)
    if r.get("refus"):
        await e2.tour("oui, on recommence tout", vider_le_panier=True, confirme=True)
    assert ETAPE.courante(e2.p) == ETAPE.EN_COURS and not e2.p.get("lignes"), (ETAPE.courante(e2.p), e2.p.get("lignes"))  # R-G F1 tranchée
    r = await e2.tour("finalement, gardez ma commande de tout à l'heure", **{CASE_GARDER: True})
    assert str((e2.p.get("enregistree") or {}).get("numero")) == ancienne, (ETAPE.courante(e2.p), r)


# --------------------------------------------------------------------------- F2 à F7 (CMD-11)


async def test_f2_temoin_non_a_l_annulation_pendant_la_question_du_changement_la_question_est_reposee_et_dite(essai_de):
    """F2 (témoin) : « Mettez-en deux. » (« c'est bon ? ») / « Annulez ma commande. » / « Non. » / la question du changement est reposée et le modèle reçoit de quoi la poser ;
    entendue, le « oui » suivant vaut."""
    e = await _enregistree(essai_de)
    await e.tour("Mettez-en deux.", changer_quantite=[{"ligne": e.p["lignes"][0]["n"], "quantite": 2}])
    await e.tour("Annulez ma commande.", annuler_une_commande_enregistree=True)
    q = _question(e.p)
    assert q.get("type") == RQ.TYPE_ANNULATION, q
    r = await e.tour("Non.", reponse={"question_id": q["id"], "sens": "refuse"})
    q = _question_du_changement(e.p)
    assert q.get("id"), _question(e.p)
    # posée par le modèle (sa consigne), ou par le code qui redit le nouveau total et « c'est bon ? » (F7 : la question reposée se dit avec ce qui l'a rendue entendue)
    textes = _textes(e)
    assert (PORTE.A_FAIRE_DE_LA_QUESTION_DU_CHANGEMENT in str(r.get("a_faire") or "")
            or (PAROLE.pose_une_question(str(textes.get("suffixe") or "")) and str(textes.get("suffixe")) in _phrases_du_total(e.p["enregistree"]["total"]))), (r.get("a_faire"), textes)
    await e.tour("Oui.", reponse={"question_id": q["id"], "sens": "accepte"})
    assert K.CLE_VERSION_A_RELIRE not in e.p and not _question_du_changement(e.p), _question(e.p)


async def test_f3_temoin_ecriture_refusee_pendant_la_question_ne_dit_pas_la_version_d_avant(essai_de, monkeypatch):
    """F3 (témoin) : « Mettez-en deux. » (« c'est bon ? » attend) / « Mettez-en trois. » et la base refuse d'écrire / jamais « la version d'avant reste » (la version à confirmer
    reste en base) ; la question attend toujours."""
    from api.services.commande.moteur import changement
    from api.services.commande.resultat import Resultat

    e = await _enregistree(essai_de)
    n = e.p["lignes"][0]["n"]
    await e.tour("Mettez-en deux.", changer_quantite=[{"ligne": n, "quantite": 2}])
    q = _question_du_changement(e.p)

    async def refuse(*_a, **_k):
        return Resultat("INTERDIT", {"raison": "rupture"}, "")

    monkeypatch.setattr(changement, "reecrire", refuse)
    r = await e.tour("Mettez-en trois.", changer_quantite=[{"ligne": n, "quantite": 3}])
    assert not _faits(r).get("version_d_avant_reste") and PORTE.A_FAIRE_DES_FAITS["version_d_avant_reste"] not in json.dumps(r, ensure_ascii=False), r
    assert _question_du_changement(e.p).get("id") == q.get("id"), _question(e.p)


async def test_f4_heure_seule_le_total_n_est_pas_dans_les_faits_du_modele(essai_de):
    """F4 (RC3) : Client « Plutôt pour 19 h. » / le total n'a pas changé : il n'est pas dans les faits que le modèle reçoit (il le redirait)."""
    e = await _enregistree(essai_de)
    r = await e.tour("plutôt pour dix-neuf heures", heure="dix-neuf heures")
    changement = next(x for x in r["resultats"] if x.get("operation") == "changer_la_commande_enregistree")
    assert "total" not in (changement.get("faits") or {}), changement


async def test_f5_heure_seule_avec_monnaie_a_rendre_la_question_est_posee_et_le_oui_vaut(essai_de):
    """F5 : payé en espèces sur un billet / Client « Plutôt pour 19 h. » / Agent « C'est noté pour dix-neuf heures, c'est bon ? » / Client « Oui. » / avant : la phrase du rendu
    suivait la question, la question n'était pas entendue et le « oui » refusé / après : le rendu (inchangé) n'est pas redit, le « oui » vaut."""
    e = await _enregistree(essai_de, moyen="especes", rendu_sur=50)
    r = await e.tour("plutôt pour dix-neuf heures", heure="dix-neuf heures")
    q = _question_du_changement(e.p)
    assert q.get("id"), _question(e.p)
    await e.tour("Oui.", reponse={"question_id": q["id"], "sens": "accepte"})
    assert K.CLE_VERSION_A_RELIRE not in e.p and not _question_du_changement(e.p), (_question(e.p), r)


async def test_f6_temoin_au_non_le_numero_qui_revient_sans_question_avant_lui(essai_de):
    """F6 (témoin, simplification E18 du 03/12 23 h 05 bis) : numéro préfixé par le type, reprise, « Finalement en livraison. » / « Non. » / le fait « reste comme avant » ne
    porte aucune question ; la phrase du numéro qui revient est dite par le code, seule suite, sans question."""
    import uuid

    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import premiere_commande, retrouver, second_appel

    e1, ancienne, court = await premiere_commande(essai_de)
    await e1.monde.c.execute("UPDATE mark.resto_reglage SET numero_mode = 'type' WHERE site_id = $1", e1.monde.a)
    await e1.monde.c.execute("UPDATE mark.resto_commande SET numero_court = 'E' || $2 WHERE numero = $1", uuid.UUID(ancienne), court)
    e2 = await second_appel(e1)
    await retrouver(e2)
    await e2.tour("Finalement en livraison au 12 rue de la République à Senlis.", mode_de_retrait="livraison", adresse="12 rue de la République", commune="Senlis")
    q = _question_du_changement(e2.p)
    r = await e2.tour("Non.", reponse={"question_id": q["id"], "sens": "refuse"})
    a_faire = str(r.get("a_faire") or "")
    assert RESTE_COMME_AVANT in a_faire and "demande-lui" not in a_faire, a_faire
    phrase = MOTIFS[NUMERO_DE_COMMANDE_CHANGE].variantes_defaut[0].replace("{numero}", f"E{court}")
    suffixe = str(_textes(e2).get("suffixe") or "")
    assert suffixe.strip() == phrase.strip() and not PAROLE.pose_une_question(suffixe), suffixe


async def test_f7_question_reposee_exige_l_heure(essai_de):
    """F7 : Client « Plutôt pour 19 h. » (rien n'est parti à la voix) / « Oui. » (pas entendue : reposée) / avant : le modèle pouvait reposer « C'est bon ? » sans l'heure / après :
    l'heure est exigée de sa phrase, comme au premier tour."""
    e = await _enregistree(essai_de)
    e.voix = False
    await e.tour("Plutôt pour dix-neuf heures.", heure="dix-neuf heures")
    quand = (_textes(e).get("chiffres_exiges") or {}).get("quand")
    assert quand, _textes(e)
    q = _question_du_changement(e.p)
    await e.tour("Oui.", reponse={"question_id": q["id"], "sens": "accepte"})
    assert _question_du_changement(e.p).get("id") == q["id"], _question(e.p)
    assert (_textes(e).get("chiffres_exiges") or {}).get("quand") == quand, _textes(e)


async def test_f7_question_reposee_exige_le_nouveau_total(essai_de):
    """F7 : Client « Mettez-en deux. » (rien n'est parti à la voix) / « Oui. » (reposée) / le nouveau total est redit avec la question (le client accepte un montant entendu) :
    par le code, comme au tour du changement (C6 n° 6 : le code dit le total), ou exigé de la phrase du modèle."""
    e = await _enregistree(essai_de)
    e.voix = False
    await e.tour("Mettez-en deux.", changer_quantite=[{"ligne": e.p["lignes"][0]["n"], "quantite": 2}])
    q = _question_du_changement(e.p)
    await e.tour("Oui.", reponse={"question_id": q["id"], "sens": "accepte"})
    assert _question_du_changement(e.p).get("id") == q["id"], _question(e.p)
    total = int(e.p["enregistree"]["total"])
    assert (_textes(e).get("suffixe") in _phrases_du_total(total) or (_textes(e).get("chiffres_exiges") or {}).get("montant") == montant_en_lettres(total)), _textes(e)


# --------------------------------------------------------------------------- F8 à F10 (E18)


async def test_f8_non_et_le_meme_changement_le_total_est_dit(essai_de):
    """F8 : « Mettez-en deux. » (« c'est bon ? ») / « Non… enfin si, mettez-en deux. » (le « non » remet la margherita, puis deux) / avant : le total d'avant était celui de la version
    refusée (deux), égal : le nouveau total n'était pas dit / après : comparé à la version revenue, il est dit avec « c'est bon ? »."""
    e = await _enregistree(essai_de)
    n = e.p["lignes"][0]["n"]
    await e.tour("Mettez-en deux.", changer_quantite=[{"ligne": n, "quantite": 2}])
    q = _question_du_changement(e.p)
    await e.tour("Non, enfin si, mettez-en deux.", reponse={"question_id": q["id"], "sens": "refuse"}, changer_quantite=[{"ligne": n, "quantite": 2}])
    assert _question_du_changement(e.p).get("id"), _question(e.p)
    assert _textes(e).get("suffixe") in _phrases_du_total(e.p["enregistree"]["total"]), _textes(e)


async def _a_faire_de_la_fusion(faire_monde, monkeypatch, codes):
    partie = await _e18(faire_monde, monkeypatch)
    o = await partie.fusion(codes)
    assert o is not None, codes
    return str((o.retour or {}).get("a_faire") or ""), o


async def test_f9_non_et_enlevez_la_reste_comme_avant_avant_la_question_d_annulation(faire_monde, monkeypatch):
    """F9 (G7+G24) : Client « Non, enlevez-la. » / Agent « Je garde votre margherita. Vous voulez l'annuler, 10,90 € ? » / avant : la question d'annulation venait d'abord."""
    a_faire, _ = await _a_faire_de_la_fusion(faire_monde, monkeypatch, ("G7", "G24"))
    assert RESTE_COMME_AVANT in a_faire and PORTE.A_FAIRE_DE_L_ANNULATION in a_faire, a_faire
    assert a_faire.index(RESTE_COMME_AVANT) < a_faire.index(PORTE.A_FAIRE_DE_L_ANNULATION), a_faire


async def test_f9_non_et_on_recommence_reste_comme_avant_avant_la_question_du_vidage(faire_monde, monkeypatch):
    """F9 (G12+G24) : Client « Non, enlevez tout. » / Agent « Je garde votre margherita. Vous voulez l'annuler ou vider le panier ? »."""
    a_faire, _ = await _a_faire_de_la_fusion(faire_monde, monkeypatch, ("G12", "G24"))
    assert RESTE_COMME_AVANT in a_faire and PORTE.A_FAIRE_DE_L_ANNULATION_DU_PANIER in a_faire, a_faire
    assert a_faire.index(RESTE_COMME_AVANT) < a_faire.index(PORTE.A_FAIRE_DE_L_ANNULATION_DU_PANIER), a_faire


async def test_f9_non_et_un_article_inconnu_reste_comme_avant_avant_le_refus(faire_monde, monkeypatch):
    """F9 (G3+G24) : Client « Non, et un bubble tea. » / Agent « Je garde votre margherita. Le bubble tea, on n'en a pas… »."""
    a_faire, _ = await _a_faire_de_la_fusion(faire_monde, monkeypatch, ("G3", "G24"))
    assert RESTE_COMME_AVANT in a_faire, a_faire
    autres = [x for x in a_faire.split(" ; ") if x and RESTE_COMME_AVANT not in x]
    assert autres and a_faire.index(RESTE_COMME_AVANT) < min(a_faire.index(x) for x in autres), a_faire


async def test_f10_non_et_en_livraison_sans_adresse_l_adresse_est_demandee(faire_monde, monkeypatch):
    """F10 (G15+G24) : Client « Non, et en livraison. » / Agent « Je garde votre commande comme avant. Pour la livraison, à quelle adresse ? » / avant : rien ne demandait l'adresse."""
    a_faire, o = await _a_faire_de_la_fusion(faire_monde, monkeypatch, ("G15", "G24"))
    assert RESTE_COMME_AVANT in a_faire and "adresse" in a_faire, a_faire


# --------------------------------------------------------------------------- F13, F14, F15 (Q-N6)


async def test_f13_au_non_l_heure_qui_revient_est_redite(faire_monde, monkeypatch):
    """F13 (Q-N6) : Client « Plutôt pour 19 h. » / Agent « C'est noté pour dix-neuf heures, c'est bon ? » / Client « Non. » / Agent « Je garde votre commande comme avant, pour
    vingt heures. » : l'heure qui revient est exigée de la phrase du modèle."""
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await partie.recette("E16")
    avant = str(partie.p["enregistree"].get("quand_dit"))
    await partie.geste("G18")
    assert _question_du_changement(partie.p).get("id"), CONV.question_de(partie.p)
    change = str(partie.p["enregistree"].get("quand_dit"))
    assert change != avant, (avant, change)
    o = await partie.geste("G24")
    textes = o.textes or {}
    assert str(partie.p["enregistree"].get("quand_dit")) == avant, partie.p["enregistree"]
    assert (textes.get("chiffres_exiges") or {}).get("quand") == avant, textes


async def test_f13_temoin_au_non_l_heure_qui_ne_change_pas_n_est_pas_redite(essai_de):
    """F13 (témoin, RC3) : « Mettez-en deux. » / « Non. » : l'heure n'a pas changé, rien n'est exigé."""
    e = await _enregistree(essai_de)
    await e.tour("Mettez-en deux.", changer_quantite=[{"ligne": e.p["lignes"][0]["n"], "quantite": 2}])
    q = _question_du_changement(e.p)
    await e.tour("Non.", reponse={"question_id": q["id"], "sens": "refuse"})
    assert not (_textes(e).get("chiffres_exiges") or {}).get("quand"), _textes(e)


async def test_f14_un_changement_perime_la_question_d_annulation(essai_de):
    """F14 (Q-N6, même règle que Q-N4) : Client « Annulez ma commande. » / Agent « Vous voulez l'annuler, 10,90 € ? » / Client « Attendez, mettez-en deux. » / Client « Oui. » /
    avant : le « oui » à la question d'annulation entendue avant le changement annulait / après : rien n'est annulé."""
    e = await _enregistree(essai_de)
    await e.tour("Annulez ma commande.", annuler_une_commande_enregistree=True)
    qa = _question(e.p)
    assert qa.get("type") == RQ.TYPE_ANNULATION, qa
    e.voix = False  # la question du changement n'est pas encore entendue : seule celle de l'annulation l'a été
    await e.tour("Attendez, mettez-en deux.", changer_quantite=[{"ligne": e.p["lignes"][0]["n"], "quantite": 2}])
    r = await e.tour("Oui.", reponse={"question_id": qa["id"], "sens": "accepte"})
    assert ETAPE.enregistree(e.p) and not e.p.get("annulee"), (ETAPE.courante(e.p), r)
    assert _question(e.p).get("type") != RQ.TYPE_ANNULATION, _question(e.p)


async def test_f15_un_oui_au_numero_dicte_ne_vaut_que_pour_sa_relecture_entendue(essai_de):
    """F15 (Q-N6, même règle que ``relecture_entendue``) : Client « C'est le 06 12 34 56 78. » / Agent « Je relis : … 78, c'est bien ça ? » / Client « Non, 06 12 34 56 79. » /
    (la relecture du 79 ne part pas à la voix) / Client « Oui. » / avant : le 79 gardé sans avoir été relu / après : pas gardé ; la relecture du 79 est redite."""
    e = await essai_de("casa-italia")
    await AC.jusqu_au_numero(e, appelant=False)
    await e.tour("zéro six douze trente-quatre cinquante-six soixante-dix-huit, c'est Léa", telephone="0612345678", prenom="Léa")
    q = _question(e.p)
    assert q.get("type") == RQ.TYPE_DU_NUMERO_DICTE, (q, e.retours[-1])
    e.voix = False
    await e.tour("non, zéro six douze trente-quatre cinquante-six soixante-dix-neuf", reponse={"question_id": q["id"], "sens": "refuse"}, telephone="0612345679")
    q = _question(e.p)
    assert q.get("type") == RQ.TYPE_DU_NUMERO_DICTE, (q, e.retours[-1])
    relecture = q["texte"]
    e.voix = True  # ce qui part à la voix à partir de ce tour (la relecture redite) : le « oui » suivant vaut ; celui de ce tour répond à une relecture jamais entendue
    r = await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    tel = (e.p.get("client") or {}).get("telephone")
    assert tel and e.p.get("numero_dicte_accepte") != tel and not e.p.get("enregistree"), (e.p.get("numero_dicte_accepte"), r)
    assert _question(e.p).get("type") == RQ.TYPE_DU_NUMERO_DICTE and _textes(e).get("suffixe") == relecture, (_question(e.p), _textes(e))
    await e.tour("oui", reponse={"question_id": _question(e.p)["id"], "sens": "accepte"})
    assert e.p.get("numero_dicte_accepte") == tel, e.retours[-1]


def test_f1_a_clore_panier_vide_repart_en_cours_avec_un_article_reste_a_clore():
    """R-G F1 tranchée (coordinateur 04/12 02 h 00) : à clore, le panier vidé repart « en cours » ; un article de plus garde « à clore » (01-commande, case 6)."""
    from api.services.commande import panier as P

    vide = P.nouveau()
    ETAPE.transition(vide, ETAPE.C_EST_TOUT_DIT)
    ETAPE.transition(vide, ETAPE.PANIER_TOUCHE)
    assert ETAPE.courante(vide) == ETAPE.EN_COURS
    plein = {**P.nouveau(), "lignes": [{"n": 1}]}
    ETAPE.transition(plein, ETAPE.C_EST_TOUT_DIT)
    ETAPE.transition(plein, ETAPE.PANIER_TOUCHE)
    assert ETAPE.courante(plein) == ETAPE.A_CLORE


async def test_f9_non_et_un_article_inconnu_jusqu_a_la_sortie_reste_comme_avant_est_dit(faire_monde, monkeypatch):
    """F9, audit du 04/12 02 h 14 : « Un bubble tea. » redit jusqu'à la sortie, puis « Mettez-en deux. » / « Non, et un bubble tea. » / avant : la sortie (« laisser un message
    à l'équipe ») effaçait « reste comme avant » / après : le client entend que sa commande reste comme avant, et la sortie lui est proposée."""
    from api.services.actions_communes import journal_du_dit as J

    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    assert await partie.recette("E16")
    for _ in range(4):
        await partie.geste("G3")
    await partie.geste("G8")
    assert _question_du_changement(partie.p).get("id"), CONV.question_de(partie.p)
    o = await partie.fusion(("G3", "G24"))
    a_faire = str((o.retour or {}).get("a_faire") or "")
    assert _faits(o.retour).get("version_d_avant_reste") is True, o.retour
    assert J.A_FAIRE_SORTIE in a_faire, f"décor : la sortie n'est pas atteinte : {a_faire}"
    assert RESTE_COMME_AVANT in a_faire, a_faire
