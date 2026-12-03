"""[.mark] Clôture du moteur, lot 3, A-1 (second audit, décision du coordinateur du 03/12 23 h 05, INV-23 + CMD-9) : une alerte par cause, par commande, par appel ET par accord.

Une alerte posée après le dernier « oui » s'écrit toujours, en NOUVELLE ligne au portail ; l'ancienne (d'avant ce « oui ») reste avec son « vu ».

Exemple : Client « Oui. » (après l'alerte du filet), puis l'appel reste bloqué plus de 3 h → le portail montre une seconde alerte filet.
"""

from __future__ import annotations

from api.db.bases_clients.restauration_commun import maintenant
from api.tests.mark.partie_1 import aides_de_la_commande as AC
from api.tests.mark.partie_1.test_p1f_correctifs_audit_final_f1_version_remplacee import _alertes_recues
from api.tests.mark.partie_1.test_p1f_lot8_a1_allergie_apres_le_oui import _enregistree, _lignes


def _greffier(e, allergie: str) -> None:
    async def rattraper(delai: float) -> bool:
        e.fiche_de_l_appel["allergie"] = allergie
        return True

    e.ctx.rattraper = rattraper


async def _alerte_partie_et_vue(e, numero: str, raison: str) -> None:
    """Décor : l'alerte ``raison`` de cette ligne est partie (confirmée) et le portail l'a vue."""
    m = await maintenant(e.monde.c)
    await e.monde.c.execute("INSERT INTO mark.resto_alerte (site_id, numero, raison, appel_id, le, courriel, vu_le) SELECT site_id, numero, $2, appel_id, $3, 'parti', $3 "
                            "FROM mark.resto_commande WHERE numero = $1::uuid", numero, raison, m)


async def _au_portail(e, numero: str, raison: str) -> list[bool]:
    """Les lignes ``raison`` de la commande, dans l'ordre : vue au portail ou non."""
    return [r["vu_le"] is not None for r in await e.monde.c.fetch(
        "SELECT vu_le FROM mark.resto_alerte WHERE numero = $1::uuid AND raison = $2 ORDER BY id", numero, raison)]


async def test_filet_puis_nouveau_oui_puis_l_appel_reste_bloque_une_seconde_alerte_filet(essai_de):
    """Le filet a alerté, le client redonne son « oui », l'appel reste bloqué bien au-delà de la limite : une seconde alerte filet part et s'écrit en nouvelle ligne."""
    e, numero = await _enregistree(essai_de)
    _greffier(e, "noix")
    await e.tour("ah, et mon fils est allergique aux noix", note_generale="allergique aux noix")
    await _alerte_partie_et_vue(e, numero, "filet")
    await AC.jusqu_a_l_enregistrement(e, prenom="Léa", telephone="0612345678")  # le nouveau « oui »
    assert await _lignes(e) == [(numero, "retenue")]

    from api.services.restauration.caisse import rattrapage
    from api.services.restauration.caisse.prises.prise import poser_prise_de_test

    run = str(e.ctx.run_id)
    await e.monde.c.execute("UPDATE mark.resto_commande SET maj_le = maj_le - interval '24 hours', accord_donne_le = accord_donne_le - interval '24 hours' WHERE appel_id = $1", run)
    await e.monde.c.execute("UPDATE mark.resto_alerte SET le = le - interval '24 hours', vu_le = vu_le - interval '24 hours' WHERE appel_id = $1", run)
    await e.monde.c.execute("INSERT INTO mark.resto_liaison (site_id, prise) VALUES ($1, 'test') ON CONFLICT (site_id) DO NOTHING", e.monde.a)
    alertes: list = []

    async def secours(_organisation, sujet, texte):
        alertes.append((sujet, texte))

    async def appel_inconnu(cles: list[str], organization_id: int) -> dict:
        return {}  # l'appel n'est pas noté fini : la ligne reste bloquée

    poser_prise_de_test(e.source.prise)
    try:
        for _ in range(2):  # rejoué : une seule seconde alerte
            await rattrapage.rattrapage_des_envois(bases=[(7, e.monde.base)], etats_des_appels=appel_inconnu, secours=secours)
    finally:
        poser_prise_de_test(None)
    assert len(alertes) == 1 and e.source.prise.recues == [], (alertes, e.source.prise.recues)
    assert await _au_portail(e, numero, "filet") == [True, False]  # l'ancienne garde son « vu », la nouvelle est à voir


async def test_accord_retire_puis_nouveau_oui_puis_nouvelle_allergie_une_seconde_alerte_accord_retire(essai_de, monkeypatch):
    """« Accord retiré » est déjà parti (la ligne est restée ``retenue``), le client redonne son « oui », puis dit une autre allergie et raccroche : la version bloquée est
    signalée (seconde alerte « accord retiré », nouvelle ligne), jamais annulée sans alerte."""
    vues = _alertes_recues(monkeypatch)
    e, numero = await _enregistree(essai_de)
    _greffier(e, "noix")
    await e.tour("ah, et mon fils est allergique aux noix", note_generale="allergique aux noix")
    await _alerte_partie_et_vue(e, numero, "accord_retire")
    await AC.jusqu_a_l_enregistrement(e, prenom="Léa", telephone="0612345678")  # le nouveau « oui »
    assert await _lignes(e) == [(numero, "retenue")]
    _greffier(e, "sésame")
    await e.tour("et au sésame aussi", note_generale="allergique aux noix et au sésame")
    await e.finir_l_appel()
    assert e.source.prise.recues == [] and await _lignes(e) == [(numero, "annulee")], (e.source.prise.recues, await _lignes(e))
    assert len([s for s, _ in vues if "accord" in s.lower()]) == 1, vues
    assert await _au_portail(e, numero, "accord_retire") == [True, False]
