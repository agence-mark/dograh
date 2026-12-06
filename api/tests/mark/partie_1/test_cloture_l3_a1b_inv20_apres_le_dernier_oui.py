"""[.mark] Clôture du moteur, lot 3, A-1 (R-G 1 tranchée le 03/12 22 h 13, INV-20 et INV-23) : l'oracle INV-20 ne compte que les alertes posées après le dernier « oui ».

Depuis la décision du 03/12 21 h 33, un nouveau « oui » garde au portail l'alerte du filet déjà partie. Une commande ensuite annulée par le client sans jamais être reçue
garde donc cette alerte d'avant : ce n'est pas une alerte « pour une commande jamais reçue » (le restaurant a été prévenu de la version d'avant, aucune nouvelle alerte).

Exemple : Client « Oui. » (après l'alerte du filet), puis « Annulez finalement. » → Agent « C'est annulé. » ; l'alerte du filet reste au portail, aucune nouvelle alerte.
"""

from __future__ import annotations

from api.db.bases_clients.restauration_commun import maintenant
from api.services.actions_communes import conversation as CONV
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.invariants_moteur import inv20_jamais_alerte_pour_une_jamais_recue
from api.tests.mark.partie_1.test_p1f_lot8_a1_allergie_apres_le_oui import _enregistree, _greffier_qui_note_l_allergie, _lignes


async def _filet_puis_nouveau_oui(essai_de):
    """Le « oui », l'allergie dite après (accord retiré), l'alerte du filet partie et vue au portail (décor), puis le nouveau « oui » sur la même ligne."""
    e, numero = await _enregistree(essai_de)
    _greffier_qui_note_l_allergie(e)
    await e.tour("ah, et mon fils est allergique aux noix", note_generale="allergique aux noix")
    m = await maintenant(e.monde.c)
    await e.monde.c.execute("INSERT INTO mark.resto_alerte (site_id, numero, raison, appel_id, le, courriel, vu_le) SELECT site_id, numero, 'filet', appel_id, $2, 'parti', $2 "
                            "FROM mark.resto_commande WHERE numero = $1::uuid", numero, m)
    await AC.jusqu_a_l_enregistrement(e, prenom="Léa", telephone="0612345678")
    assert str(e.p["enregistree"]["numero"]) == numero
    return e, numero


async def test_filet_nouveau_oui_puis_annulation_par_le_client_aucune_faute_inv20(essai_de):
    """Le client annule la version réaccordée, jamais reçue : l'alerte du filet d'avant le « oui » reste au portail et l'oracle INV-20 ne la compte pas."""
    e, numero = await _filet_puis_nouveau_oui(essai_de)
    await e.tour("annulez finalement", annuler_une_commande_enregistree=True)
    q = CONV.question_de(e.p)
    await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    await e.finir_l_appel()
    assert await _lignes(e) == [(numero, "annulee")] and e.source.prise.recues == [], (await _lignes(e), e.source.prise.recues)
    assert await e.monde.c.fetchval("SELECT cause_annulation FROM mark.resto_commande WHERE numero = $1::uuid", numero) == "client"
    assert await e.monde.c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE numero = $1::uuid AND raison = 'filet' AND vu_le IS NOT NULL", numero) == 1
    assert await inv20_jamais_alerte_pour_une_jamais_recue(e.monde.c) == []


async def test_une_alerte_posee_apres_le_dernier_oui_est_toujours_comptee_par_inv20(essai_de):
    """Vérification de remplacement (attendu de l'oracle changé par la R-G 1 du 03/12 22 h 13) : une alerte posée APRÈS le nouveau « oui » sur une commande ensuite annulée
    par le client sans jamais être reçue est toujours une faute INV-20 ; celle d'avant le « oui » ne l'est pas."""
    e, numero = await _filet_puis_nouveau_oui(essai_de)
    await e.tour("annulez finalement", annuler_une_commande_enregistree=True)
    q = CONV.question_de(e.p)
    await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    await e.finir_l_appel()
    assert await inv20_jamais_alerte_pour_une_jamais_recue(e.monde.c) == []
    await e.monde.c.execute("INSERT INTO mark.resto_alerte (site_id, numero, raison, appel_id, le) SELECT site_id, numero, 'accord_retire', appel_id, $2 "
                            "FROM mark.resto_commande WHERE numero = $1::uuid", numero, await maintenant(e.monde.c))  # décor : une alerte posée après le « oui »
    fautes = await inv20_jamais_alerte_pour_une_jamais_recue(e.monde.c)
    assert len(fautes) == 1 and "accord_retire" in fautes[0], fautes
