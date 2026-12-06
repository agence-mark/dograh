"""[.mark] Clôture du moteur, lot 3, DS-2 (INV-12, P6) : toute alerte d'une commande qui porte une allergie porte cette allergie : le courriel, le SMS et la ligne du portail
(``resto_alerte.allergie``).

Client « Oui, c'est bon. » / Client « Ah, allergique au sésame. » / l'appel coupe → l'alerte dit « sésame ». Décision du coordinateur (03/12 0 h 47, DS-2) : au filet sans fiche,
l'allergie dite après le « oui » est écrite avec la ligne au moment du retrait (sa note), pour que le filet la relise.

| Test | Ce qu'il prouve |
|---|---|
| ``test_fin_d_appel_le_portail_porte_l_allergie`` | « accord retiré » à la fin de l'appel : la ligne du portail dit « sésame » |
| ``test_le_retrait_ecrit_l_allergie_dans_la_note`` | le retrait (allergie après le « oui ») écrit l'allergie en tête de la note de la ligne |
| ``test_filet_sans_fiche_l_alerte_dit_l_allergie`` | l'appel tombe sans fiche : l'alerte du filet (courriel et portail) dit « sésame » |
| ``test_toute_raison_porte_l_allergie_de_la_note`` | ``alerter``, chaque raison : courriel, SMS et portail portent l'allergie de la note |
| ``test_allergie_non_transmise_garde_l_allergie_de_sa_marque`` | témoin : l'alerte d'allergie garde au portail l'allergie de sa marque (DS-3) |
| ``test_les_alertes_au_texte_propre_portent_l_allergie`` | ticket non imprimé, annulation perdue, tenue par la caisse, total non relu, écart de total |
| ``test_la_069_une_alerte_par_cause_quelle_que_soit_l_allergie_et_sa_descente`` | 069 : l'allergie hors ``allergie_non_transmise`` n'entre pas dans la clé ; descente et remontée |
"""

from __future__ import annotations

from typing import Any

import pytest

from api.db.bases_clients import restauration_liaison as liaison_db
from api.services.commande.note import separer_l_allergie
from api.services.restauration.caisse import envoi_caisse as EC
from api.tests.mark.partie_1 import test_cloture_l1_structure as L1
from api.tests.mark.partie_1.test_cloture_l2_invariants import _greffier_qui_note
from api.tests.mark.partie_1.test_p1f_correctifs_audit_final_f1_version_remplacee import _alertes_recues
from api.tests.mark.partie_1.test_p1f_lot10b_d_alerte import _Connexion, _echelle, commande_d_essai
from api.tests.mark.partie_1.test_p1f_lot8_a1_allergie_apres_le_oui import _enregistree
from api.tests.mark.equipe_commun import sans_preparation_des_organisations  # noqa: F401
from api.tests.mark.test_base_client import base_essai, base_prete  # noqa: F401
from api.tests.mark.test_contacts_portail import seconde_base  # noqa: F401
from api.tests.mark.test_restauration_reservation import salle  # noqa: F401
from api.tests.mark.partie_1.aides_canaux_du_restaurant import sms_et_courriel_allumes  # noqa: F401  -- P14 : décor, voir pytestmark

# P14 (00-principes, décision du coordinateur du 04/12 04 h 04, migration 072) : SMS et courriel au restaurant sont éteints par défaut. Ces tests visent autre chose
# que ce réglage et lisent le courriel ou le SMS au restaurant : le site les a allumés (décor, règle 2). Le réglage est prouvé par
# ``test_cloture_l3_p14_sms_et_courriel_au_restaurant.py``.
pytestmark = pytest.mark.usefixtures("sms_et_courriel_allumes")

NOTE = "Allergie : noix ; sans oignon"


async def _allergies_au_portail(e, raison: str) -> list[str | None]:
    return [r["allergie"] for r in await e.monde.c.fetch(
        "SELECT a.allergie FROM mark.resto_alerte a JOIN mark.resto_commande k ON k.numero = a.numero WHERE k.appel_id = $1 AND a.raison = $2", str(e.ctx.run_id), raison)]


# ------------------------------------------------------------------------------------------------------------------- base réelle


async def test_fin_d_appel_le_portail_porte_l_allergie(essai_de, monkeypatch):
    """Client « Oui, c'est bon. » / « Ah, je suis allergique au sésame. » / l'appel coupe : la ligne « accord retiré » du portail dit « sésame » (pas seulement le courriel)."""
    _alertes_recues(monkeypatch)
    e, _ = await _enregistree(essai_de)
    _greffier_qui_note(e, "sésame")
    await e.tour("ah, et je suis allergique au sésame", note_generale="allergique au sésame")
    await e.finir_l_appel()
    allergies = await _allergies_au_portail(e, "accord_retire")
    assert allergies and all("sésame" in (a or "") for a in allergies), allergies


async def test_le_retrait_ecrit_l_allergie_dans_la_note(essai_de):
    """Client « Oui, c'est bon. » / « Ah, je suis allergique au sésame. » : la ligne reste ``retenue`` (accord retiré) et sa note dit « sésame » en tête (DS-2, 03/12 0 h 47)."""
    e, numero = await _enregistree(essai_de)
    _greffier_qui_note(e, "sésame")
    await e.tour("ah, et je suis allergique au sésame", note_generale="allergique au sésame")
    note = await e.monde.c.fetchval("SELECT note FROM mark.resto_commande WHERE numero = $1::uuid", numero)
    assert "sésame" in (separer_l_allergie(note)[0] or ""), note


async def test_filet_sans_fiche_l_alerte_dit_l_allergie(essai_de):
    """Client « Oui. » / « Ah, allergique au sésame. » / le serveur tombe (aucune fin d'appel, fiche perdue) : le filet alerte « accord retiré » et l'alerte dit « sésame »,
    au courriel et au portail."""
    e, _ = await _enregistree(essai_de)
    _greffier_qui_note(e, "sésame")
    await e.tour("ah, et je suis allergique au sésame", note_generale="allergique au sésame")
    alertes: list = []
    await L1._le_filet_sans_fiche(e, alertes)
    assert alertes, "témoin : le filet a alerté"
    assert all("sésame" in texte for _, texte in alertes), alertes
    allergies = await _allergies_au_portail(e, "accord_retire")
    assert allergies and all("sésame" in (a or "") for a in allergies), allergies


# ------------------------------------------------------------------------------------------------------------------- sans base (enregistreurs)


_VRAI_AU_PORTAIL = EC.au_portail  # décor : ``_echelle`` (10B-d) remplace ``au_portail`` ; ici on lit ce qu'il écrit, donc le vrai est remis


def _portail(monkeypatch) -> list[dict[str, Any]]:
    """Ce que ``ecrire_l_alerte_au_portail`` reçoit (la raison et l'allergie), sans base. Décor (décision du coordinateur du 04/12 08 h 49) : la ligne est écrite (un
    identifiant, pas ``None`` qui serait un portail en échec, prouvé par ``test_cloture_l3_portail_en_echec.py``) avec l'allergie reçue, que la relecture rend telle quelle."""
    vus: list[dict[str, Any]] = []

    async def ecrire(_c, _etablissement, numero, raison, **plus):
        vus.append({"raison": raison, **plus})
        return len(vus)

    async def allergie_ecrite(_c, _etablissement, alerte_id):
        return vus[alerte_id - 1].get("allergie")

    monkeypatch.setattr(EC, "au_portail", _VRAI_AU_PORTAIL)
    monkeypatch.setattr(liaison_db, "ecrire_l_alerte_au_portail", ecrire)
    monkeypatch.setattr(liaison_db, "allergie_de_l_alerte_au_portail", allergie_ecrite)
    return vus


RAISONS = [
    ("accord_retire", {}), ("prete_annulee", {}), ("annulee_et_changee", {}), ("prete_changee", {}), ("changee_par_un_autre_appel", {}),
    ("retirer_l_ancien_ticket", {}), ("annulee_retirer_le_ticket", {}), ("la caisse ne répond pas", {}), ("erreur de .mark, pas de la caisse", {}),
    ("commande retenue d'un appel qui n'a jamais fini", {}), ("restée nouvelle depuis 20 minutes", {"nouvelle_depuis_min": 20, "delai_min": 15}),
]


@pytest.mark.parametrize(("raison", "plus"), RAISONS, ids=[r for r, _ in RAISONS])
async def test_toute_raison_porte_l_allergie_de_la_note(monkeypatch, raison, plus):
    """Une commande dont la note dit « Allergie : noix » : toute alerte dit « noix » au courriel, en tête du SMS (``LIGNE_ALLERGIE_DU_SMS``) et sur la ligne du portail."""
    vu = _echelle(monkeypatch, commande_d_essai(note=NOTE))
    portail = _portail(monkeypatch)

    async def secours(_organisation, sujet, texte):
        portee = EC._PORTEE_DU_SECOURS.get()  # P3 (note du 04/12 § 2a, décision d'Evan du 05/12) : l'allergie est dite au restaurant ; .mark reçoit un envoi court, sans l'allergie
        vu.setdefault("portees", []).append(portee)
        vu.setdefault("a_mark" if portee == "mark" else "courriels", []).append((sujet, texte))

    await EC.alerter(_Connexion(), 7, 3, commande_d_essai()["numero"], secours, raison, **plus)
    assert vu["courriels"] and all("noix" in sujet + texte for sujet, texte in vu["courriels"]), vu["courriels"]
    assert "tous" not in vu["portees"] and not any("noix" in sujet + texte for sujet, texte in vu.get("a_mark", [])), vu  # P3 : le texte du restaurant ne part jamais à .mark
    assert vu["sms"] and all(modele.startswith("ALLERGIE") and fiche.get("allergie_dite") == "noix" for modele, fiche, _ in vu["sms"]), vu["sms"]
    assert portail and all(p.get("allergie") == "noix" for p in portail), portail


async def test_allergie_non_transmise_garde_l_allergie_de_sa_marque(monkeypatch):
    """Témoin (DS-3) : l'alerte « allergie dite au rappel » sur une commande dont la note dit déjà « noix » porte au portail l'allergie de SA marque (« sésame »)."""
    _echelle(monkeypatch, commande_d_essai(note=NOTE))
    portail = _portail(monkeypatch)

    async def secours(_organisation, _sujet, _texte):
        return None

    await EC.alerter(_Connexion(), 7, 3, commande_d_essai()["numero"], secours, EC.RAISON_ALLERGIE_NON_TRANSMISE, detail="sésame (déjà signalé : noix)",
                     allergie_de_la_marque="sésame")
    assert [p.get("allergie") for p in portail] == ["sésame"], portail


@pytest.mark.parametrize("quoi", ["ticket_non_imprime", "annulation_perdue", "echouee_tenue_par_la_caisse", "total_non_relu", "ecart_de_total"])
async def test_les_alertes_au_texte_propre_portent_l_allergie(monkeypatch, quoi):
    """Les alertes qui écrivent leur propre texte (hors ``alerter``) : le courriel et la ligne du portail disent « noix » ; leur SMS aussi, quand elles en envoient un."""
    from api.services.restauration.caisse import annulation_caisse as AN
    from api.services.restauration.caisse import tickets as TK

    commande = commande_d_essai(note=NOTE)
    vu = _echelle(monkeypatch, commande)

    async def complete(_c, _etablissement, _numero):
        return dict(commande)

    monkeypatch.setattr(AN, "commande_complete", complete)
    monkeypatch.setattr(TK, "commande_complete", complete)
    portail = _portail(monkeypatch)

    async def secours(_organisation, sujet, texte):
        portee = EC._PORTEE_DU_SECOURS.get()  # P3 (note du 04/12 § 2a, décision d'Evan du 05/12) : l'allergie est dite au restaurant ; .mark reçoit un envoi court, sans l'allergie
        vu.setdefault("portees", []).append(portee)
        vu.setdefault("a_mark" if portee == "mark" else "courriels", []).append((sujet, texte))

    numero = commande["numero"]
    if quoi == "ticket_non_imprime":
        await TK._dire_le_ticket_non_imprime(_Connexion(), 7, 3, numero, secours)
    elif quoi == "annulation_perdue":
        await AN._alerter(_Connexion(), 7, 3, numero, 3, secours)
    elif quoi == "echouee_tenue_par_la_caisse":
        await AN._alerter(_Connexion(), 7, 3, numero, 0, secours, AN.RAISON_ECHOUEE_TENUE_PAR_LA_CAISSE)
    elif quoi == "total_non_relu":
        await EC._prevenir_d_un_total_non_relu(_Connexion(), 7, 3, numero, secours)
    else:
        await EC._prevenir_d_un_ecart_de_total(_Connexion(), 7, 3, numero, secours, 1250, 1300)
    assert vu["courriels"] and all("noix" in sujet + texte for sujet, texte in vu["courriels"]), vu["courriels"]
    assert "tous" not in vu["portees"] and not any("noix" in sujet + texte for sujet, texte in vu.get("a_mark", [])), vu  # P3 : le texte du restaurant ne part jamais à .mark
    assert all(modele.startswith("ALLERGIE") and fiche.get("allergie_dite") == "noix" for modele, fiche, _ in vu["sms"]), vu["sms"]
    assert portail and all(p.get("allergie") == "noix" for p in portail), portail



# ------------------------------------------------------------------------------------------------------------------- la 069, montée et descente


async def test_la_069_une_alerte_par_cause_quelle_que_soit_l_allergie_et_sa_descente(base_prete):
    """069 : l'allergie d'une alerte « accord retiré » ne compte pas dans la clé (une ligne par cause) ; deux allergies dites au rappel restent deux marques (DS-3). La descente
    efface l'allergie des autres raisons et se rejoue ; la montée la remet."""
    import asyncpg

    from api.db.bases_clients import connexion as schema
    from api.tests.mark.partie_1.aides_briques import descendre_jusqu_a

    c = await schema.connecter_proprietaire(base_prete)
    try:
        await c.execute("INSERT INTO mark.entreprise (raison_sociale) VALUES ('E')")
        site = await c.fetchval("INSERT INTO mark.site (entreprise_id, cle, nom) SELECT id, 'a', 'A' FROM mark.entreprise LIMIT 1 RETURNING id")
        numero = await c.fetchval("INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, total, statut, dernier_essai_le) "
                                  "VALUES (gen_random_uuid(), 'C1', $1, 'emporter', 1000, 'envoyee', now()) RETURNING numero", site)
        await c.execute("INSERT INTO mark.resto_alerte (site_id, numero, raison, appel_id, allergie) VALUES ($1, $2, 'accord_retire', 'appel-1', 'noix')", site, numero)
        with pytest.raises(asyncpg.UniqueViolationError):
            await c.execute("INSERT INTO mark.resto_alerte (site_id, numero, raison, appel_id, allergie) VALUES ($1, $2, 'accord_retire', 'appel-1', NULL)", site, numero)
        for allergie in ("noix", "sésame"):
            await c.execute("INSERT INTO mark.resto_alerte (site_id, numero, raison, appel_id, allergie) VALUES ($1, $2, 'allergie_non_transmise', 'appel-1', $3)", site, numero, allergie)
        for _ in range(2):  # la descente se rejoue
            await descendre_jusqu_a(c, 69)
        assert await c.fetchval("SELECT 1 FROM mark.schema_version WHERE version = 69") is None
        assert await c.fetchval("SELECT allergie FROM mark.resto_alerte WHERE raison = 'accord_retire'") is None
        assert await c.fetchval("SELECT count(*) FROM mark.resto_alerte WHERE numero = $1", numero) == 3
        assert 69 in await schema.appliquer_migrations(c)
        await c.execute("UPDATE mark.resto_alerte SET allergie = 'noix' WHERE raison = 'accord_retire'")
        with pytest.raises(asyncpg.UniqueViolationError):
            await c.execute("INSERT INTO mark.resto_alerte (site_id, numero, raison, appel_id, allergie) VALUES ($1, $2, 'accord_retire', 'appel-1', 'lait')", site, numero)
    finally:
        await c.close()


# ------------------------------------------------------------------------------------------------------------------- R-G tranchée : chaque allergie nouvelle après le retrait


async def test_filet_sans_fiche_une_seconde_allergie_apres_le_retrait_est_dans_l_alerte(essai_de):
    """Décision du coordinateur (bloc DS-2) : tant que la ligne reste retirée, chaque allergie nouvelle est écrite dans sa note. Client « Oui. » / « Allergique au sésame. » /
    « Et aux noix aussi. » / le serveur tombe (fiche perdue) : l'alerte du filet dit « sésame » ET « noix », au courriel et au portail."""
    e, numero = await _enregistree(essai_de)
    _greffier_qui_note(e, "sésame")
    await e.tour("ah, et je suis allergique au sésame", note_generale="allergique au sésame")
    e.fiche_de_l_appel["allergie"] = "sésame, noix"  # décor : le greffier écrit la fiche de l'appel à chaque tour (comme en production)
    await e.tour("et aux noix aussi", note_generale="allergique au sésame et aux noix")
    note = await e.monde.c.fetchval("SELECT note FROM mark.resto_commande WHERE numero = $1::uuid", numero)
    assert all(a in (separer_l_allergie(note)[0] or "") for a in ("sésame", "noix")), note
    alertes: list = []
    await L1._le_filet_sans_fiche(e, alertes)
    assert alertes, "témoin : le filet a alerté"
    assert all("sésame" in texte and "noix" in texte.split("Note :")[0] for _, texte in alertes), alertes
    allergies = await _allergies_au_portail(e, "accord_retire")
    assert allergies and all("sésame" in (a or "") and "noix" in (a or "") for a in allergies), allergies
