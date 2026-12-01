"""[.mark] Correctifs C1 (01/12), points 6 et 7 de l'audit complet de Pierre : ce que la commande d'un autre porte ne se dit pas à un inconnu.

Client (depuis un autre téléphone) « C'est Léa, mon numéro c'est le 06… » ; la commande retrouvée porte la note « Allergie : noix ; digicode 4512 » /
- point 6, avant : « digicode 4512 » est écrit au modèle (la note du panier n'a plus l'allergie, la comparaison par texte échoue) / après : « 4512 » n'est ni dans l'état ni dans le retour ;
  la note est masquée par son origine (la donnée gardée au code), jamais par égalité de texte.
- point 7 (décision d'Evan, 01/12), avant : le retour porte l'allergie du client (« noix ») et la consigne de lui répondre / après : aucun mot de l'allergie dans l'état ni le retour ; elle
  reste au code et ouvre toujours le ticket ; elle est donnée au modèle SEULEMENT si la personne la dit dans cet appel. Témoin : le titulaire (son propre numéro) la voit, comme avant.
"""

from __future__ import annotations

import uuid

from api.services.commande import contrat as K
from api.services.commande import etape as ETAPE
from api.services.commande import etat_pour_le_modele as ETAT
from api.tests.mark.partie_1.porte_essai import Essai
from api.tests.mark.partie_1.test_p1f_lot10b_c_changer import (
    REGINA,
    dans_le_retour,
    lignes_de_l_appel,
    ligne,
    premiere_commande,
    retrouver,
    second_appel,
)

NOTE = "Allergie : noix ; digicode 4512"


async def _inconnu(essai_de) -> tuple[Essai, Essai]:
    e1, ancienne, _ = await premiere_commande(essai_de)
    await e1.monde.c.execute("UPDATE mark.resto_commande SET note = $2 WHERE numero = $1", uuid.UUID(ancienne), NOTE)
    commande = await ligne(e1, ancienne)
    e2 = Essai(e1.monde, e1.monkeypatch, appelant="+33699999999")
    e2.source.prise = e1.source.prise
    demande = {"telephone": "0612345678", "prenom": commande["prenom"]}
    await e2.tour(f"c'est {commande['prenom']}, mon numéro c'est le zéro six douze trente-quatre cinquante-six soixante-dix-huit", **{K.CASE_RETROUVER: demande})
    assert e2.p.get(ETAPE.CLE_DONNEES_GARDEES_AU_CODE), e2.retours[-1]  # retrouvée par deux données : ses données personnelles sont gardées au code
    return e1, e2


async def test_point_6_la_note_et_le_digicode_restent_au_code(essai_de):
    _, e2 = await _inconnu(essai_de)
    vu = ETAT.texte(e2.fiche_de_l_appel, e2.ctx.appel) or ""
    assert "4512" not in vu and "4512" not in "".join(dans_le_retour(r) for r in e2.retours), vu


async def test_point_7_l_allergie_d_un_autre_n_est_pas_dite_a_un_inconnu_mais_reste_sur_le_ticket(essai_de):
    e1, e2 = await _inconnu(essai_de)
    avant = len(e1.source.prise.recues)
    vu = ETAT.texte(e2.fiche_de_l_appel, e2.ctx.appel) or ""
    r = await e2.tour("et une regina normale en plus", ajouter=[REGINA])
    tout = vu + "".join(dans_le_retour(x) for x in [*e2.retours, r])
    assert "noix" not in tout.lower() and "4512" not in tout, tout[-800:]
    await e2.finir_l_appel()
    neuve = [l for l in await lignes_de_l_appel(e2)]
    assert len(neuve) == 1 and str(neuve[0]["note"]).startswith("Allergie : noix"), neuve
    assert "4512" in str(neuve[0]["note"])  # la note libre suit : elle n'est pas perdue, seulement tue
    assert len(e2.source.prise.recues) > avant


async def test_temoin_le_titulaire_connait_l_allergie_de_sa_commande(essai_de):
    e1, ancienne, _ = await premiere_commande(essai_de)
    await e1.monde.c.execute("UPDATE mark.resto_commande SET note = $2 WHERE numero = $1", uuid.UUID(ancienne), NOTE)
    e2 = await second_appel(e1)
    await retrouver(e2)
    r = await e2.tour("et une regina normale en plus", ajouter=[REGINA])
    assert "noix" in dans_le_retour(r) and "a_confirmer_par_l_equipe" in dans_le_retour(r), r


async def test_point_7_l_inconnu_qui_dit_l_allergie_la_recoit_comme_un_fait(essai_de):
    """Client (inconnu) « Ma fille est allergique aux noix. » : dite dans CET appel, elle est donnée au modèle et la note la porte une fois."""
    _, e2 = await _inconnu(essai_de)
    e2.fiche_de_l_appel["allergie"] = "noix"  # le greffier la note
    r = await e2.tour("et une regina normale en plus, ma fille est allergique aux noix", ajouter=[REGINA])
    assert "noix" in dans_le_retour(r) and "a_confirmer_par_l_equipe" in dans_le_retour(r), r
