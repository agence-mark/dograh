"""[.mark] Clôture du moteur, lot 3, A-2 (03-envoi-et-alertes § A et § B, 99 A-2, INV-10) : les deux alertes graves impriment un ticket en cuisine dès qu'une
imprimante est liée.

- ``allergie_non_transmise`` (allergie dite au rappel, commande déjà en caisse) : un ticket d'ALERTE, court, qui dit l'allergie et la commande (DS-2) ; jamais le ticket
  de la commande une seconde fois (deux préparations). Une fois par alerte ; jamais sans imprimante liée ; par le mécanisme de ticket existant (l'échelle de secours,
  l'imprimante qui vient chercher son ticket, la surveillance qui remet en file).
- la commande à saisir à la main : son ticket de commande, comme aujourd'hui (témoin).

Exemple : la commande est déjà en caisse. Client « Ah, allergique aux noix. » → un ticket « ALLERGIE noix, commande L12 » sort en cuisine, en plus du portail.

| Test | Ce qu'il prouve |
|---|---|
| ``test_l_allergie_au_rappel_sort_un_ticket_en_cuisine`` | l'imprimante se voit offrir un ticket d'alerte, qui dit « ALLERGIE », « noix » et le numéro court ; la commande ne change pas de statut |
| ``test_le_ticket_sort_meme_quand_celui_de_la_commande_est_deja_imprime`` | imprimante seule : le ticket de la commande, déjà imprimé, n'empêche pas celui de l'alerte |
| ``test_un_seul_ticket_par_alerte`` | l'alerte redite (même cause) : un seul ticket ; imprimé, il ne revient plus |
| ``test_une_seconde_allergie_a_son_propre_ticket`` | « noix » puis « sésame » : deux alertes, deux tickets, chacun dit son allergie |
| ``test_sans_imprimante_aucun_ticket`` | sans imprimante liée, aucun ticket, même si une imprimante est liée ensuite |
| ``test_une_confirmation_perdue_remet_le_ticket_d_alerte_en_file`` | la surveillance remet en file un ticket d'alerte récupéré sans confirmation |
| ``test_le_ticket_d_un_autre_etablissement_n_est_jamais_servi`` | l'imprimante d'un autre établissement ne reçoit pas le ticket |
| ``test_la_commande_a_saisir_imprime_son_ticket`` | témoin : la caisse ne répond pas, la commande à saisir imprime son ticket de commande |
"""

from __future__ import annotations

from datetime import timedelta

from api.db.bases_clients import restauration_liaison as liaison_db
from api.db.bases_clients.restauration_commun import maintenant
from api.services.restauration.caisse import envoi_caisse as EC
from api.services.restauration.caisse import tickets as TK
from api.services.restauration.caisse.prises import imprimante_cloudprnt as CP
from api.tests.mark.partie_1.test_cloture_l2_invariants import _enregistree, _secours_qui_note
from api.tests.mark.equipe_commun import sans_preparation_des_organisations  # noqa: F401
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401
from api.tests.mark.test_contacts_portail import seconde_base  # noqa: F401
from api.tests.mark.test_restauration_reservation import salle  # noqa: F401

JETON = "jeton-de-l-imprimante-de-la-cuisine-a2"


async def _imprimante(e) -> dict:
    await liaison_db.poser_imprimante(e.monde.c, e.monde.a, JETON)
    return await liaison_db.imprimante_par_jeton(e.monde.c, JETON)


async def _allergie(e, numero: str, allergie: str = "noix") -> None:
    from api.services.restauration.caisse.envoi_a_la_fin import alerter_l_allergie_de_l_appel

    await alerter_l_allergie_de_l_appel(e.monde.c, None, str(e.ctx.run_id), numero, allergie, _secours_qui_note([]))


async def _offert(e, imprimante: dict) -> str | None:
    """Le jeton du ticket que l'imprimante se voit offrir (``None`` : rien)."""
    reponse = await CP.interroger(e.monde.c, None, imprimante, {"statusCode": "200 OK"})
    return reponse.get("jobToken") if reponse.get("jobReady") else None


async def _imprimer(e, imprimante: dict, jeton: str) -> str:
    """L'imprimante prend le ticket ``jeton`` (texte) et confirme l'impression : rend le texte imprimé."""
    rendu = await CP.donner_le_ticket(e.monde.c, None, imprimante, "text/plain", jeton)
    assert rendu is not None, jeton
    assert await CP.confirmer(e.monde.c, None, imprimante, "200 OK", jeton) == "imprime"
    return rendu[0].decode("utf-8")


async def _court(e, numero: str) -> str:
    return await e.monde.c.fetchval("SELECT numero_court FROM mark.resto_commande WHERE numero = $1::uuid", numero)


async def _statut(e, numero: str) -> str:
    return await e.monde.c.fetchval("SELECT statut FROM mark.resto_commande WHERE numero = $1::uuid", numero)


async def test_l_allergie_au_rappel_sort_un_ticket_en_cuisine(essai_de):
    """Commande déjà en caisse / Client « Ah, allergique aux noix. » : l'imprimante se voit offrir un ticket qui dit l'allergie et la commande."""
    e, numero = await _enregistree(essai_de)
    imprimante = await _imprimante(e)
    avant = await _statut(e, numero)
    await _allergie(e, numero)
    jeton = await _offert(e, imprimante)
    assert jeton is not None and jeton != numero, jeton  # un ticket d'ALERTE, pas celui de la commande (deux préparations)
    texte = await _imprimer(e, imprimante, jeton)
    assert "ALLERGIE" in texte and "noix" in texte and await _court(e, numero) in texte, texte
    assert await _statut(e, numero) == avant  # le ticket d'alerte ne fait pas avancer la commande


async def test_le_ticket_sort_meme_quand_celui_de_la_commande_est_deja_imprime(essai_de):
    """Imprimante seule : le ticket de la commande est déjà sorti ; l'allergie dite au rappel sort quand même son ticket."""
    e, numero = await _enregistree(essai_de)
    imprimante = await _imprimante(e)
    await liaison_db.creer_le_ticket(e.monde.c, e.monde.a, numero)
    await liaison_db.marquer_le_ticket(e.monde.c, e.monde.a, numero, "imprime", "200")
    await _allergie(e, numero)
    jeton = await _offert(e, imprimante)
    assert jeton is not None and jeton != numero, jeton
    assert "noix" in await _imprimer(e, imprimante, jeton)


async def test_un_seul_ticket_par_alerte(essai_de):
    """La même alerte redite (même commande, même appel, même allergie) : un seul ticket ; imprimé, il ne revient plus."""
    e, numero = await _enregistree(essai_de)
    imprimante = await _imprimante(e)
    for _ in range(2):
        await EC.alerter(e.monde.c, None, e.monde.a, numero, _secours_qui_note([]), EC.RAISON_ALLERGIE_NON_TRANSMISE, detail="noix", appel_id=str(e.ctx.run_id),
                         allergie_de_la_marque="noix")
    jeton = await _offert(e, imprimante)
    assert jeton is not None, "un ticket"
    await _imprimer(e, imprimante, jeton)
    assert await _offert(e, imprimante) is None, "un seul ticket par alerte"


async def test_une_seconde_allergie_a_son_propre_ticket(essai_de):
    """Client « allergique aux noix » (alerte), puis « et au sésame aussi » : deux alertes, deux tickets ; chacun dit son allergie (DS-2)."""
    e, numero = await _enregistree(essai_de)
    imprimante = await _imprimante(e)
    await _allergie(e, numero, "noix")
    premier = await _imprimer(e, imprimante, await _offert(e, imprimante))
    await _allergie(e, numero, "sésame")
    second = await _imprimer(e, imprimante, await _offert(e, imprimante))
    assert "noix" in premier and "sésame" in second, (premier, second)
    assert await _offert(e, imprimante) is None


async def test_sans_imprimante_aucun_ticket(essai_de):
    """Sans imprimante liée : aucun ticket ; une imprimante liée ensuite ne reçoit pas un ticket d'avant (jamais de ticket sans imprimante liée)."""
    e, numero = await _enregistree(essai_de)
    await _allergie(e, numero)
    assert await e.monde.c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE raison = 'allergie_non_transmise'") == 1  # témoin : l'alerte est au portail
    imprimante = await _imprimante(e)
    assert await _offert(e, imprimante) is None


async def test_une_confirmation_perdue_remet_le_ticket_d_alerte_en_file(essai_de):
    """L'imprimante prend le ticket d'alerte, la confirmation se perd : la surveillance le remet en file, l'imprimante le revoit."""
    e, numero = await _enregistree(essai_de)
    imprimante = await _imprimante(e)
    await _allergie(e, numero)
    jeton = await _offert(e, imprimante)
    assert jeton is not None
    assert await CP.donner_le_ticket(e.monde.c, None, imprimante, "text/plain", jeton) is not None
    assert await _offert(e, imprimante) is None  # récupéré : il n'est plus offert
    passe = await maintenant(e.monde.c) - timedelta(minutes=TK.MINUTES_SANS_CONFIRMATION + 2)
    await e.monde.c.execute("UPDATE mark.resto_ticket_alerte SET maj_le = $1", passe)
    assert await liaison_db.remettre_en_file_les_tickets_d_alerte(e.monde.c, e.monde.a, TK.MINUTES_SANS_CONFIRMATION, TK.TENTATIVES_MAX) == [jeton]
    assert await _offert(e, imprimante) == jeton


async def test_le_ticket_d_un_autre_etablissement_n_est_jamais_servi(essai_de):
    """Le jeton du ticket d'alerte de cet établissement, présenté par l'imprimante d'un autre : rien n'est servi ni confirmé."""
    e, numero = await _enregistree(essai_de)
    imprimante = await _imprimante(e)
    await _allergie(e, numero)
    jeton = await _offert(e, imprimante)
    assert jeton is not None
    autre = {**imprimante, "site_id": e.monde.a + 100000}
    assert await CP.donner_le_ticket(e.monde.c, None, autre, "text/plain", jeton) is None
    assert await CP.confirmer(e.monde.c, None, autre, "200 OK", jeton) == "inconnu"
    assert await _offert(e, imprimante) == jeton  # toujours là pour la bonne imprimante


async def test_la_commande_a_saisir_imprime_son_ticket(essai_de):
    """Témoin (A-2, « aussi le ticket de la commande à saisir, comme aujourd'hui ») : la caisse ne répond pas, la commande est à saisir ; son ticket de commande sort."""
    e, numero = await _enregistree(essai_de)
    imprimante = await _imprimante(e)
    await EC.alerter(e.monde.c, None, e.monde.a, numero, _secours_qui_note([]), "la caisse ne répond pas")
    assert await _offert(e, imprimante) == numero
