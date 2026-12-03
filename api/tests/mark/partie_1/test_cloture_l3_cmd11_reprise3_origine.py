"""[.mark] Clôture du moteur, lot 3, CMD-11 reprise 3, famille du moyen 2 (coordinateur 03/12 15 h 08 : quand le numéro revient, le code dit sa phrase de numéro).

Le retour à la commande d'origine (10B-c, « finalement comme avant » sans passer par « non ») ramène aussi un autre numéro quand le mode revient : même règle.
"""

from __future__ import annotations

import uuid

from api.services.commande import porte as PORTE
from api.services.phrases.catalogue import MOTIFS, NUMERO_DE_COMMANDE_CHANGE


def _faits(retour: dict) -> dict:
    faits: dict = {}
    for x in (retour or {}).get("resultats") or []:
        faits.update(x.get("faits") or {})
    return faits


async def test_retour_a_l_origine_par_le_mode_le_code_dit_le_numero_qui_revient(essai_de):
    """Famille du moyen 2 : réglage « numéro préfixé par le type », E… à emporter, reprise d'un autre appel / Client « Finalement en livraison. » (L…, « c'est bon ? ») / Client
    « Non, finalement à emporter. » (le panier redevient la commande d'origine : ``changement_annule``) / avant : le numéro revenait à E… sans être dit, et le fait disait L… /
    après : le fait dit E… et le code dit la phrase du numéro du catalogue."""
    from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import premiere_commande, retrouver, second_appel

    e1, ancienne, court = await premiere_commande(essai_de)
    c, site = e1.monde.c, e1.monde.a
    await c.execute("UPDATE mark.resto_reglage SET numero_mode = 'type' WHERE site_id = $1", site)
    await c.execute("UPDATE mark.resto_commande SET numero_court = 'E' || $2 WHERE numero = $1", uuid.UUID(ancienne), court)
    e2 = await second_appel(e1)
    await retrouver(e2)
    await e2.tour("Finalement en livraison au 12 rue de la République à Senlis.", mode_de_retrait="livraison", adresse="12 rue de la République", commune="Senlis")
    assert str((e2.p.get("enregistree") or {}).get("numero_court")) == f"L{court}", e2.p.get("enregistree")
    r = await e2.tour("Non, finalement à emporter.", mode_de_retrait="emporter")
    faits = _faits(r)
    assert faits.get("changement_annule") is True, r
    assert str((e2.p.get("enregistree") or {}).get("numero_court")) == f"E{court}", e2.p.get("enregistree")
    assert str(faits.get("numero_court")) == f"E{court}", faits
    phrase = MOTIFS[NUMERO_DE_COMMANDE_CHANGE].variantes_defaut[0].replace("{numero}", f"E{court}")
    textes = e2.fiche_de_l_appel.get(PORTE.CLE_TEXTES_DU_CODE) or {}
    assert phrase in str(textes.get("suffixe") or ""), textes
