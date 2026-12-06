"""[.mark] Lot 8b-3, reprise R1 de l'audit (décision d'Evan du 24/11 17 h 45, ``lot-8-fiche-machee.md`` § 11 : « une allergie dite après le oui rouvre la commande ») :
l'allergie dite au TOUR SUIVANT, quand la commande est déjà enregistrée (ligne ``retenue``), retire l'accord ; le modèle reçoit les faits ; sans nouveau « oui » rien ne part ;
avec lui, c'est le même numéro et un seul envoi.

| Test | Ce qu'il prouve |
|---|---|
| sans nouveau oui | l'allergie notée rouvre la commande, les faits sont rendus au modèle, à la fin le restaurant est alerté une fois puis la ligne passe ``annulee`` et rien n'est envoyé (E3, DS-1) |
| avec nouveau oui | le « oui » redonné réécrit la MÊME ligne (même numéro) : un seul envoi à la fin |

Clôture lot 3, CMD-2 (``99-a-valider``, décidé) : « ne pas annuler, suspendre ». Une allergie dite après le « oui » ne fait plus passer la ligne à ``annulee`` au tour même : elle pose seulement la
marque ``accord_retire_le`` ; la ligne reste ``retenue`` ; le nouveau « oui » efface la marque. Les attendus de ce fichier qui disaient « annulee au tour même » sont changés par cette décision, chacun avec sa vérification.
"""

from __future__ import annotations

from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.aides_briques import brique
from api.tests.mark.partie_1.test_p1f_correctifs_audit_final_f1_version_remplacee import _alertes_recues
import pytest
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")


def _greffier_qui_note_l_allergie(e) -> None:
    async def rattraper(delai: float) -> bool:
        e.fiche_de_l_appel["allergie"] = "noix"
        return True

    e.ctx.rattraper = rattraper


async def _enregistree(essai_de):
    e = await brique(essai_de, "INF6")
    await e.tour("un gâteau aux noix", ajouter=[{"article": "gâteau aux noix", "quantite": 1}])
    await AC.refuser_la_proposition(e)
    await AC.jusqu_a_l_enregistrement(e, prenom="Léa", telephone="0612345678")
    return e, str(e.p["enregistree"]["numero"])


async def _lignes(e) -> list[tuple[str, str]]:
    return [(r["numero"], r["statut"]) for r in await e.monde.c.fetch("SELECT numero::text AS numero, statut FROM mark.resto_commande WHERE appel_id = $1", str(e.ctx.run_id))]


async def _la_marque(e, numero: str):
    """La marque « accord retiré » de la ligne (``accord_retire_le``) : posée par l'allergie, effacée par le nouveau « oui » (CMD-2)."""
    return await e.monde.c.fetchval("SELECT accord_retire_le FROM mark.resto_commande WHERE numero = $1::uuid", numero)


async def test_une_allergie_au_tour_suivant_rouvre_la_commande_et_sans_nouveau_oui_rien_ne_part(essai_de, monkeypatch):
    """Modèle « C'est enregistré, numéro … » / Client « Ah, et mon fils est allergique aux noix. » / avant : la commande reste accordée, le gâteau aux noix part à la fin /
    après : l'accord est retiré, le modèle dit ce qui contient des noix ; sans nouveau « oui » le restaurant est alerté (DS-1) et la ligne est annulée à la fin, rien ne part.
    Attendu changé par CMD-2 : la ligne reste ``retenue`` (marquée) jusqu'à la fin de l'appel ; vérification ajoutée : la marque, puis l'alerte « accord retiré » une fois."""
    alertes = _alertes_recues(monkeypatch)
    e, numero = await _enregistree(essai_de)
    _greffier_qui_note_l_allergie(e)
    r = await e.tour("ah, et mon fils est allergique aux noix", note_generale="allergique aux noix")
    assert not e.p.get("enregistree"), r  # l'accord est retiré
    faits = [x["faits"] for x in r["resultats"] if x["operation"] == "allergie"]  # le blocage d'allergie du métier : ses faits (ce qui en contient) sont dans le retour, le modèle les dit
    assert faits and faits[0]["allergie"] == "noix" and faits[0]["articles"][0]["etat"] == "present", r["resultats"]
    assert await _lignes(e) == [(numero, "retenue")] and await _la_marque(e, numero) is not None  # CMD-2 : suspendue, jamais annulée au tour même
    await e.finir_l_appel()
    assert e.source.prise.recues == [] and await _lignes(e) == [(numero, "annulee")], (e.source.prise.recues, await _lignes(e))
    assert len(alertes) == 1 and "accord" in alertes[0][0].lower(), alertes  # DS-1 : l'alerte « accord retiré » reste


async def test_une_allergie_au_tour_suivant_puis_un_nouveau_oui_garde_le_meme_numero_et_un_seul_envoi(essai_de):
    e, numero = await _enregistree(essai_de)
    _greffier_qui_note_l_allergie(e)
    await e.tour("ah, et mon fils est allergique aux noix", note_generale="allergique aux noix")
    await AC.jusqu_a_l_enregistrement(e, prenom="Léa", telephone="0612345678")  # la relecture repart, le « oui » est redonné
    assert str(e.p["enregistree"]["numero"]) == numero, e.p.get("enregistree")
    await e.finir_l_appel()
    assert [str(x["numero"]) for x in e.source.prise.recues] == [numero] and await _lignes(e) == [(numero, "acceptee")], (e.source.prise.recues, await _lignes(e))


async def _le_filet_sur_un_appel_note_termine(e) -> None:
    """Le filet du rattrapage (E11) joué sur l'appel de la partie, noté terminé, dont la ligne a plus d'une heure : tout ce qui est encore ``retenue`` part."""
    from api.db.bases_clients.restauration_commun import maintenant
    from api.services.restauration.appel_et_memoire.memoire_de_l_appel import (
        EtatDeLAppel,
    )
    from api.services.restauration.caisse import rattrapage
    from api.services.restauration.caisse.prises.prise import poser_prise_de_test

    await e.monde.c.execute("UPDATE mark.resto_commande SET maj_le = $2::timestamptz - interval '60 minutes', accord_donne_le = $2::timestamptz - interval '60 minutes' WHERE appel_id = $1", str(e.ctx.run_id), await maintenant(e.monde.c))  # l'heure de la base d'essai, pas celle du serveur
    await e.monde.c.execute("INSERT INTO mark.resto_liaison (site_id, prise) VALUES ($1, 'test') ON CONFLICT (site_id) DO NOTHING", e.monde.a)

    async def etats_des_appels(cles: list[str], organization_id: int) -> dict[str, EtatDeLAppel]:
        return {c: EtatDeLAppel(termine=True, au_clavier=False) for c in cles if c == str(e.ctx.run_id)}

    poser_prise_de_test(e.source.prise)
    try:
        await rattrapage.rattrapage_des_envois(bases=[(7, e.monde.base)], etats_des_appels=etats_des_appels)
    finally:
        poser_prise_de_test(None)


async def test_r1_bis_une_allergie_au_tour_suivant_suspend_la_ligne_au_tour_meme_le_filet_n_envoie_rien(essai_de, monkeypatch):
    """Client « Oui, c'est bon. » / « Ah, et mon fils est allergique aux noix. » / le modèle dit que le gâteau contient des noix / l'appel plante (pas de fin d'appel) :
    avant, la ligne restait ``retenue`` et le filet envoyait le gâteau aux noix sans nouveau « oui » ; après, la ligne porte la marque d'accord retiré dès le tour de l'allergie (CMD-2 :
    elle reste ``retenue``, plus annulée au tour même), le filet l'alerte puis l'annule, rien ne part."""
    alertes = _alertes_recues(monkeypatch)
    e, numero = await _enregistree(essai_de)
    _greffier_qui_note_l_allergie(e)
    await e.tour("ah, et mon fils est allergique aux noix", note_generale="allergique aux noix")
    assert await _lignes(e) == [(numero, "retenue")] and await _la_marque(e, numero) is not None, await _lignes(e)  # au tour même : marquée, jamais annulée (CMD-2)
    await _le_filet_sur_un_appel_note_termine(e)
    assert len(alertes) == 1 and "accord" in alertes[0][0].lower(), alertes  # DS-1
    assert e.source.prise.recues == [] and await _lignes(e) == [(numero, "annulee")], (e.source.prise.recues, await _lignes(e))


async def test_r1_bis_puis_un_nouveau_oui_reaccorde_la_meme_ligne_et_un_seul_envoi_par_le_filet_ou_la_fin(essai_de):
    e, numero = await _enregistree(essai_de)
    _greffier_qui_note_l_allergie(e)
    await e.tour("ah, et mon fils est allergique aux noix", note_generale="allergique aux noix")
    assert await _lignes(e) == [(numero, "retenue")] and await _la_marque(e, numero) is not None  # CMD-2 : suspendue (attendu d'avant : « annulee »)
    await AC.jusqu_a_l_enregistrement(e, prenom="Léa", telephone="0612345678")  # le nouveau « oui »
    assert str(e.p["enregistree"]["numero"]) == numero and await _lignes(e) == [(numero, "retenue")], await _lignes(e)
    assert await _la_marque(e, numero) is None  # CMD-2 : au nouveau « oui », la marque est retirée
    await _le_filet_sur_un_appel_note_termine(e)  # l'appel plante après le nouveau « oui » : le filet envoie, une fois
    assert [str(x["numero"]) for x in e.source.prise.recues] == [numero] and await _lignes(e) == [(numero, "acceptee")], (e.source.prise.recues, await _lignes(e))


async def test_r1_bis_une_base_qui_leve_a_la_marque_l_accord_est_retire_quand_meme_et_rien_ne_part(essai_de):
    """Panne de base à la pose de la marque d'accord retiré (CMD-2 : l'allergie n'annule plus la ligne, ``retirer_l_accord`` remplace ``annuler_une_commande``) : l'exception est journalisée (jamais avalée), mais l'accord est retiré et le blocage d'allergie continue (le modèle reçoit les faits) ;
    à la fin de l'appel la commande n'est plus accordée : rien n'est envoyé."""
    e, numero = await _enregistree(essai_de)
    _greffier_qui_note_l_allergie(e)

    async def en_panne(numero_de_la_ligne, **options):
        raise ConnectionError("base indisponible")

    e.source.retirer_l_accord = en_panne
    r = await e.tour("ah, et mon fils est allergique aux noix", note_generale="allergique aux noix")
    assert not e.p.get("enregistree"), r
    faits = [x["faits"] for x in r["resultats"] if x["operation"] == "allergie"]
    assert faits and faits[0]["allergie"] == "noix", r["resultats"]
    await e.finir_l_appel()
    assert e.source.prise.recues == [], e.source.prise.recues
