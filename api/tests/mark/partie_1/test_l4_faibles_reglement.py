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
    PAROLE.noter_le_total_dit(a.p, PAROLE.EtatDuTour(tour=1, total_a_dire={"jeton": jeton, "texte": "Cela fait un total."}), "Cela fait un total.")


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
