"""[.mark] Faibles du lot 4, Q-N21 (06/12 02 h 00, coordinateur, appliquée en attendant Evan) : tant que la relecture précédente n'a pas été ENTENDUE,
la suivante est entière, pas seulement l'écart.
Client « Un tiramisu. » (relecture dite) « Et une eau. » (relecture de l'écart, coupée) « Et un café. » / Agent relit toute la commande, tiramisu compris."""

from __future__ import annotations

from api.services.actions_communes import parole as PAROLE
from api.services.commande import moteur as _moteur
from api.tests.mark.partie_1.test_cloture_l3_dc1_inconnu import _livraison_prete
from api.tests.mark.test_commande_kebab_sa52 import kebab  # noqa: F401


async def _relire(a):
    return _moteur.poser_la_relecture(a.source, a.p, await _moteur.chiffrer_le_panier(a.source, a.p, a.regles))


def _entendue(a) -> None:
    jeton = a.p["relecture"]["jeton"]
    PAROLE.noter_le_total_dit(a.p, PAROLE.EtatDuTour(tour=1, total_a_dire={"jeton": jeton, "texte": "", "exiges": {"total": "un total"}, "question": True}), "Cela fait un total ?")  # une seule voix : Gemma dit la valeur exigée et pose la question


async def test_q_n21_une_correction_pas_entendue_puis_une_autre_se_relit_en_entier(kebab):
    a, _ = await _livraison_prete(kebab, frais=300)
    await a.ajouter("tiramisu")
    await _relire(a)
    _entendue(a)
    await a.ajouter("tiramisu")
    r = await _relire(a)
    assert "ce_qui_a_change" in r.faits and "lignes" not in r.faits, r.faits  # témoin : la relecture d'avant était entendue, seul l'écart se redit
    await a.ajouter("tiramisu")  # la relecture de l'écart n'a pas été entendue (coupure de parole)
    r = await _relire(a)
    assert "lignes" in r.faits and "ce_qui_a_change" not in r.faits, r.faits


async def test_q_n21_temoin_une_correction_entendue_ne_redit_que_l_ecart(kebab):
    a, _ = await _livraison_prete(kebab, frais=300)
    await a.ajouter("tiramisu")
    await _relire(a)
    _entendue(a)
    await a.ajouter("tiramisu")
    await _relire(a)
    _entendue(a)
    await a.ajouter("tiramisu")
    r = await _relire(a)
    assert "ce_qui_a_change" in r.faits and "lignes" not in r.faits, r.faits




# --- Q-N22 (06/12 02 h 00, appliquée en attendant Evan) : « oui » seul à plusieurs idées = « à préciser », jamais « fait » avec les idées ---------------------------

from api.services.actions_communes import conversation as CONV  # noqa: E402
from api.tests.mark.partie_1.test_vente_l2_completer import MARGHERITA_MEGA, _avec_vente  # noqa: E402


async def test_q_n22_oui_seul_a_plusieurs_idees_est_a_preciser(essai_de):
    """Agent « Une boisson ou un dessert ? » / Client « Oui. » : rien n'est pris ; le code dit « à préciser » (jamais « fait » avec les idées), le modèle demande laquelle."""
    e = await _avec_vente(essai_de)
    await e.tour("une margherita mega", ajouter=[MARGHERITA_MEGA])
    q = CONV.question_de(e.p)
    assert q["type"] == "proposition" and len(q["idees"]) > 1, q
    r = await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    assert len(e.p["lignes"]) == 1 and CONV.question_de(e.p)["id"] == q["id"], e.p["lignes"]
    assert r["statut"] == "A_PRECISER", r
    assert not any("idees" in (x.get("faits") or {}) for x in r.get("resultats") or []), r


async def test_q_n22_temoin_oui_a_une_idee_nommee_prend_l_idee(essai_de):
    e = await _avec_vente(essai_de)
    await e.tour("une margherita mega", ajouter=[MARGHERITA_MEGA])
    q = CONV.question_de(e.p)
    r = await e.tour("oui, un orangina", reponse={"question_id": q["id"], "sens": "accepte", "valeurs": ["Orangina"]})
    assert r["statut"] != "A_PRECISER" and len(e.p["lignes"]) == 2, r
