"""[.mark] Plan final Partie 1, tranche 10B-b : retrouver la commande d'un client d'un appel à l'autre (X1 à X5, X17).

Sans modèle, sur la vraie base (jeudi 12 h). Le moteur rend des FAITS fermés (``ou_en_est``, ``trouvee_par``, ``il_manque``, ``transfert``, ``candidats``,
``lecture_impossible``) ; le modèle dit les mots.

| N° | Exigence | Test |
|---|---|---|
| X1 | le numéro qui appelle retrouve la commande du jour (pas celle d'hier), avec ``ou_en_est`` et son contenu | ``test_retrouver_par_le_numero_qui_appelle`` |
| X2 | d'un autre téléphone, chaque paire permise retrouve ; le numéro seul : une donnée de plus | ``test_retrouver_d_un_autre_telephone`` |
| X2b | deux champs dont un propre à la personne ; chaque règle de concordance | ``test_concordance_champ_propre_a_la_personne`` |
| X2c | première absence : une donnée ; deuxième : rien + transfert ; troisième : refusée ; aucun fait avant | ``test_une_seule_donnee_de_plus_puis_transfert`` |
| X3 | plusieurs commandes du numéro qui appelle : candidats ; d'un autre téléphone : jamais | ``test_plusieurs_commandes_candidats_sans_effet`` |
| X4 | la case disparaît dès qu'une commande est commencée, enregistrée, visée ou qu'une question attend | ``test_cases_de_l_appel_a_l_autre_selon_l_etat`` |
| X5 | chaque statut de ``TRANSITIONS`` et du CHECK de la base a son ``ou_en_est`` ; une seule liste | ``test_ou_en_est_couvre_chaque_statut`` |
| X17 | la base qui tombe : ``lecture_impossible``, jamais « introuvable » ; rien de personnel au journal | ``test_panne_de_base_rien_de_faux`` |
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from loguru import logger

from api.db.bases_clients import horloge
from api.db.bases_clients import restauration_commande as RC
from api.services.commande import contrat as K
from api.services.commande import moteur, porte
from api.services.commande import panier as P
from api.services.commande.moteur import Appelant, Reglages
from api.services.restauration import source_commande as SC
from api.services.restauration.appel_et_memoire.appel import Lieu
from api.services.restauration.source_commande import SourceClasseur
from api.tests.mark import test_base_client as _base
from api.tests.mark import test_restauration_classeur_commande as _classeur

PARIS = ZoneInfo("Europe/Paris")
JEUDI_MIDI = datetime(2026, 11, 12, 12, 0, tzinfo=PARIS)
TEL = "+33612345678"
AUTRE_TEL = "+33699999999"
VOIE = "12 rue de la République"
RACINE_API = Path(__file__).resolve().parents[3]
base_essai, base_prete, commerce = _base.base_essai, _base.base_prete, _classeur.commerce  # les fixtures de la base du commerce, reprises telles quelles


@pytest.fixture
async def monde(commerce):
    """La base du commerce, l'horloge figée au jeudi 12 h (le jour de service court de jeudi 6 h à vendredi 6 h)."""
    with horloge.remplacer(commerce.base, JEUDI_MIDI):
        yield commerce


async def poser(m, court: str, *, site: int | None = None, statut: str = "envoyee", tel: str | None = TEL, prenom: str | None = "Karim", voie: str | None = VOIE,
                total: int = 1590, lignes=(("Pizza Regina", 2),), appel: str | None = "appel-passe", il_y_a: timedelta = timedelta(minutes=30)) -> str:
    """Une commande déjà passée, écrite telle que la caisse la garde (le test choisit chaque champ qu'il veut faire concorder)."""
    numero = uuid.uuid4()
    annoncee = JEUDI_MIDI - il_y_a + timedelta(minutes=50)
    adresse = json.dumps({"voie": voie, "commune": "Senlis"}) if voie else None
    await m.c.execute(
        "INSERT INTO mark.resto_commande (numero, numero_court, site_id, mode, telephone, prenom, adresse, total, statut, appel_id, cree_le, heure_annoncee, accord_donne_le, "
        "dernier_essai_le) VALUES ($1, $2, $3, 'emporter', $4, $5, $6::jsonb, $7, $8::text, $9, $10, $11, CASE WHEN $8::text = 'retenue' THEN now() END, CASE WHEN $8::text IN ('nouvelle', 'envoyee') THEN now() END)",  # décor (clôture lot 1) : l'horloge que le statut exige (063)
        numero, court, site or m.a, tel, prenom, adresse, total, statut, appel, JEUDI_MIDI - il_y_a, annoncee,
    )
    for rang, (nom, quantite) in enumerate(lignes, 1):
        await m.c.execute(
            "INSERT INTO mark.resto_commande_ligne (numero, site_id, rang, code_caisse, nom, prix_unitaire, quantite) VALUES ($1, $2, $3, $4, $5, 800, $6)",
            numero, site or m.a, rang, f"C-{rang}", nom, quantite,
        )
    return str(numero)


def source_de(m, site: int | None = None) -> SourceClasseur:
    return SourceClasseur(m.c, Lieu(m.base, site or m.a, 1), nom_prise="test")


async def retrouver(m, demande: dict, *, affiche: str | None = AUTRE_TEL, appel: str = "appel-courant", essais: int = 0, transfert: bool = False):
    return await moteur.retrouver_commande(source_de(m), P.nouveau(), Reglages(), Appelant(affiche, appel), None, demande=demande, essais=essais, transfert_regle=transfert)


def sans_panier(r) -> dict:
    """Les faits de la recherche, sans le résumé du panier que tout retour du moteur porte."""
    return {k: v for k, v in r.faits.items() if k != "panier"}


def faits_du_modele(r) -> str:
    """Tout ce que le modèle voit du résultat, à plat (pour prouver ce qui n'y est PAS)."""
    return json.dumps(porte.faits_vus_par_le_modele(r), ensure_ascii=False)


# --------------------------------------------------------------------------- X1


async def test_retrouver_par_le_numero_qui_appelle(monde):
    await poser(monde, "L12")
    await poser(monde, "L9", il_y_a=timedelta(hours=30))  # hier : un autre jour de service
    await poser(monde, "L13", statut="retenue", appel="appel-courant")  # la retenue de CET appel n'est pas « retrouvée »
    r = await retrouver(monde, {}, affiche=TEL)
    assert r.statut == "OK", r
    assert r.faits["trouvee_par"] == "numero_qui_appelle" and r.faits["ou_en_est"] == "en_caisse", r.faits
    commande = r.faits["commande"]
    assert commande["numero_court"] == "L12" and commande["total"] == 1590, commande
    assert commande["contenu"] == [{"nom": "Pizza Regina", "quantite": 2}] and commande["quand_dit"], commande
    vu = faits_du_modele(r)
    assert "envoyee" not in vu and "statut_lu" not in vu  # l'étape brute reste au code (E-36)


async def test_une_retenue_d_un_autre_appel_est_retrouvee_pas_encore_partie(monde):
    await poser(monde, "L12", statut="retenue", appel="appel-plante")
    r = await retrouver(monde, {}, affiche=TEL)
    assert r.statut == "OK" and r.faits["ou_en_est"] == "pas_encore_partie", r


async def test_la_retenue_sans_appel_n_est_pas_cachee_par_l_exclusion(monde):
    """``appel_id`` vide (commande du portail ou de la caisse) : jamais écartée parce qu'un appel est exclu."""
    await poser(monde, "L12", appel=None)
    rows = await RC.commandes_du_jour_de_service(monde.c, monde.a, exclure_appel="appel-courant")
    assert [x["numero_court"] for x in rows] == ["L12"]


# --------------------------------------------------------------------------- X2


async def _une_regina(m, **plus) -> None:
    await poser(m, "L12", **plus)


@pytest.mark.parametrize("demande", [
    {"numero_de_commande": "L12", "prenom": "Karim"},
    {"numero_de_commande": "12", "telephone": "06 12 34 56 78"},
    {"telephone": "0612345678", "prenom": "Karim"},
    {"prenom": "Karim", "adresse": VOIE},
    {"prenom": "Karim", "articles": ["une regina"]},
    {"prenom": "Karim", "total": 15},
    {"telephone": "0612345678", "articles": ["une regina"]},
    {"adresse": VOIE, "total": 15},
])
async def test_retrouver_d_un_autre_telephone(monde, demande):
    await _une_regina(monde)
    r = await retrouver(monde, demande)
    assert r.statut == "OK" and r.faits["trouvee_par"] == "deux_donnees" and r.faits["ou_en_est"] == "en_caisse", (demande, r)
    assert r.faits["commande"]["numero_court"] == "L12"


async def test_le_numero_court_seul_ne_retrouve_rien_d_un_autre_telephone(monde):
    await _une_regina(monde)
    r = await retrouver(monde, {"numero_de_commande": "L12"})
    assert r.statut == "INTROUVABLE" and r.faits["il_manque"] == "une_donnee", r
    assert "commande" not in r.faits and "L12" not in faits_du_modele(r)


# --------------------------------------------------------------------------- X2b


async def test_concordance_champ_propre_a_la_personne(monde):
    await _une_regina(monde)
    # article + total sont à tout le monde : deux champs communs ne retrouvent rien
    commun = await retrouver(monde, {"articles": ["une regina"], "total": 15})
    assert commun.statut == "INTROUVABLE" and commun.faits["il_manque"] == "une_donnee", commun
    # le prénom se compare au son
    assert (await retrouver(monde, {"prenom": "Karime", "articles": ["une regina"]})).statut == "OK"
    assert (await retrouver(monde, {"prenom": "Samir", "articles": ["une regina"]})).statut == "INTROUVABLE"
    # l'adresse : le type de voie ne compte pas, le numéro de voie compte s'il est dit des deux côtés
    assert (await retrouver(monde, {"adresse": "12 republique", "prenom": "Karim"})).statut == "OK"
    assert (await retrouver(monde, {"adresse": "14 rue de la république", "prenom": "Karim"})).statut == "INTROUVABLE"  # mauvais numéro de voie : un seul champ concorde
    assert (await retrouver(monde, {"adresse": "14 rue de la république", "total": 15})).statut == "INTROUVABLE"
    # le total : sans les centimes, par troncature (15,90 : « quinze », jamais « seize »)
    assert (await retrouver(monde, {"total": "quinze", "prenom": "Karim"})).statut == "OK"
    assert (await retrouver(monde, {"total": 16, "prenom": "Karim"})).statut == "INTROUVABLE"
    # le numéro : mêmes chiffres, même lettre quand elle est dite
    assert (await retrouver(monde, {"numero_de_commande": "douze", "prenom": "Karim"})).statut == "OK"
    assert (await retrouver(monde, {"numero_de_commande": "L douze", "prenom": "Karim"})).statut == "OK"
    assert (await retrouver(monde, {"numero_de_commande": "E12", "prenom": "Karim"})).statut == "INTROUVABLE"
    # le téléphone : les neuf derniers chiffres
    assert (await retrouver(monde, {"telephone": "+33 6 12 34 56 78", "total": 15})).statut == "OK"


async def test_deux_articles_sont_un_seul_champ(monde):
    await poser(monde, "L12", lignes=(("Pizza Regina", 1), ("Tiramisu", 1)))
    r = await retrouver(monde, {"articles": ["une regina", "un tiramisu"], "total": 15})
    assert r.statut == "INTROUVABLE", r  # deux articles + total : jamais trois champs ni un champ propre


# --------------------------------------------------------------------------- X2c


async def test_une_seule_donnee_de_plus_puis_transfert(monde):
    await _une_regina(monde)
    rien = await retrouver(monde, {"prenom": "Zoe"})  # zéro champ concordant
    un = await retrouver(monde, {"prenom": "Karim"})  # un champ concordant
    assert (rien.statut, un.statut) == ("INTROUVABLE", "INTROUVABLE")
    assert sans_panier(rien) == sans_panier(un) == {"il_manque": "une_donnee"}, (sans_panier(rien), sans_panier(un))  # aucun oracle : « ce prénom a commandé » ne se lit pas
    second = await retrouver(monde, {"prenom": "Karim"}, essais=1, transfert=True)
    assert sans_panier(second) == {"il_manque": "rien", "transfert": "possible"}, second.faits
    sans_numero = await retrouver(monde, {"prenom": "Karim"}, essais=1, transfert=False)
    assert sans_panier(sans_numero) == {"il_manque": "rien", "transfert": "impossible"}, sans_numero.faits
    for r in (rien, un, second):
        assert "L12" not in faits_du_modele(r) and "Karim" not in faits_du_modele(r) and "regina" not in faits_du_modele(r).lower()


async def test_la_troisieme_demande_est_refusee_pour_l_appel(essai_de):
    e = await essai_de()
    await poser(e.monde, "L12", tel="+33600000001")
    for dit, attendu in (("au nom de Zoe", "une_donnee"), ("au nom de Zoe encore", "rien")):
        r = await e.tour(dit, retrouver_une_commande_enregistree={"prenom": "Zoe"})
        assert attendu in json.dumps(r, ensure_ascii=False), r
    refuse = await e.tour("toujours Zoe", retrouver_une_commande_enregistree={"prenom": "Zoe"})
    assert "deja_demande" in json.dumps(refuse, ensure_ascii=False), refuse


# --------------------------------------------------------------------------- X3


async def test_plusieurs_commandes_candidats_sans_effet(monde):
    await poser(monde, "L12", prenom="Karim")
    await poser(monde, "L14", prenom="Karim", lignes=(("Tiramisu", 1),), il_y_a=timedelta(minutes=10))
    avant = await monde.c.fetch("SELECT numero, statut, maj_le FROM mark.resto_commande ORDER BY numero")
    r = await retrouver(monde, {}, affiche=TEL)
    assert (r.statut, r.manque) == ("AMBIGU", "reference"), r
    assert r.faits["trouvee_par"] == "numero_qui_appelle"
    assert sorted(c["numero_court"] for c in r.faits["candidats"]) == ["L12", "L14"], r.faits
    assert all(c["quand_dit"] and c["contenu"] for c in r.faits["candidats"])
    assert [tuple(x) for x in avant] == [tuple(x) for x in await monde.c.fetch("SELECT numero, statut, maj_le FROM mark.resto_commande ORDER BY numero")]
    # d'un autre téléphone : deux commandes aussi concordantes l'une que l'autre ne donnent jamais de candidats
    autre = await retrouver(monde, {"prenom": "Karim", "adresse": VOIE})
    # DS-9 (20-decisions-sensibles ; coordinateur 03/12) : avant, « introuvable » et un essai compté ; maintenant la donnée qui départage est demandée (AMBIGU, sans candidats, sans essai)
    assert autre.statut == "AMBIGU" and "candidats" not in autre.faits and sans_panier(autre) == {"trouvee_par": "deux_donnees", "il_manque": "une_donnee_qui_departage"}, autre
    assert "L12" not in faits_du_modele(autre) and "L14" not in faits_du_modele(autre)


async def test_le_numero_dit_depart_age_les_commandes_du_numero_qui_appelle(monde):
    """Même téléphone, L12 à midi et L14 le soir : « la L14 » est la L14 ; rien de dit, les deux candidates ; « la L14 » avec une seule commande au téléphone n'est pas la L12."""
    await poser(monde, "L12", prenom="Karim")
    await poser(monde, "L14", prenom="Karim", lignes=(("Tiramisu", 1),), il_y_a=timedelta(minutes=10))
    r = await retrouver(monde, {"numero_de_commande": "L14"}, affiche=TEL)
    assert r.statut == "OK" and r.faits["trouvee_par"] == "numero_qui_appelle" and r.faits["commande"]["numero_court"] == "L14", r
    seul = await retrouver(monde, {"telephone": TEL}, affiche=TEL)  # le téléphone dit est celui qui appelle : il ne désigne aucune des deux
    assert (seul.statut, seul.manque) == ("AMBIGU", "reference"), seul
    rien = await retrouver(monde, {}, affiche=TEL)
    assert sorted(c["numero_court"] for c in rien.faits["candidats"]) == ["L12", "L14"], rien.faits


async def test_deux_commandes_designees_restent_candidates(monde):
    await poser(monde, "L12", prenom="Karim")
    await poser(monde, "L14", prenom="Karim", il_y_a=timedelta(minutes=10))
    await poser(monde, "L15", prenom="Zoe", il_y_a=timedelta(minutes=5))
    r = await retrouver(monde, {"prenom": "Karim"}, affiche=TEL)
    assert (r.statut, r.manque) == ("AMBIGU", "reference"), r
    assert sorted(c["numero_court"] for c in r.faits["candidats"]) == ["L12", "L14"], r.faits


async def test_une_seule_commande_au_telephone_mais_une_autre_designee_n_est_pas_rendue(monde):
    await poser(monde, "L12")
    r = await retrouver(monde, {"numero_de_commande": "L14"}, affiche=TEL)
    assert r.statut == "INTROUVABLE" and sans_panier(r) == {"il_manque": "une_donnee"}, r
    assert "L12" not in faits_du_modele(r)
    deuxieme = await retrouver(monde, {"numero_de_commande": "L14"}, affiche=TEL, essais=1)
    assert deuxieme.statut == "INTROUVABLE" and sans_panier(deuxieme)["il_manque"] == "rien", deuxieme


# --------------------------------------------------------------------------- X4


async def test_le_numero_dit_et_le_prenom_designent_la_commande_dite_pas_les_deux(monde):
    """Même téléphone, L12 et L14 toutes deux au nom de Karim : « Karim, la L14 » est la L14 (le numéro dit décide seul), jamais deux candidates sans fin."""
    await poser(monde, "L12", prenom="Karim")
    await poser(monde, "L14", prenom="Karim", lignes=(("Tiramisu", 1),), il_y_a=timedelta(minutes=10))
    r = await retrouver(monde, {"numero_de_commande": "L14", "prenom": "Karim"}, affiche=TEL)
    assert r.statut == "OK" and r.faits["trouvee_par"] == "numero_qui_appelle" and r.faits["commande"]["numero_court"] == "L14", r


async def test_le_numero_dit_d_une_autre_commande_n_est_pas_remplace_par_le_prenom(monde):
    """Le téléphone n'a que la L12 (Karim) : « Karim, la L14 » ne rend pas la L12, on passe par la concordance ordinaire (même compteur d'essais)."""
    await poser(monde, "L12", prenom="Karim")
    r = await retrouver(monde, {"numero_de_commande": "L14", "prenom": "Karim"}, affiche=TEL)
    assert r.statut == "INTROUVABLE" and sans_panier(r) == {"il_manque": "une_donnee"}, r
    assert "L12" not in faits_du_modele(r)
    deuxieme = await retrouver(monde, {"numero_de_commande": "L14", "prenom": "Karim"}, affiche=TEL, essais=1)
    assert deuxieme.statut == "INTROUVABLE" and sans_panier(deuxieme)["il_manque"] == "rien", deuxieme


async def test_le_prenom_seul_sur_deux_commandes_au_meme_nom_reste_deux_candidates(monde):
    await poser(monde, "L12", prenom="Karim")
    await poser(monde, "L14", prenom="Karim", il_y_a=timedelta(minutes=10))
    r = await retrouver(monde, {"prenom": "Karim"}, affiche=TEL)
    assert (r.statut, r.manque) == ("AMBIGU", "reference"), r
    assert sorted(c["numero_court"] for c in r.faits["candidats"]) == ["L12", "L14"], r.faits


async def test_le_prenom_et_l_article_gardent_la_commande_qui_concorde_le_plus(monde):
    """« Karim, la margherita » : la L12 concorde par deux champs, la L14 par un seul : c'est la L12."""
    await poser(monde, "L12", prenom="Karim", lignes=(("Pizza Margherita", 1),))
    await poser(monde, "L14", prenom="Karim", lignes=(("Tiramisu", 1),), il_y_a=timedelta(minutes=10))
    r = await retrouver(monde, {"prenom": "Karim", "articles": ["une margherita"]}, affiche=TEL)
    assert r.statut == "OK" and r.faits["trouvee_par"] == "numero_qui_appelle" and r.faits["commande"]["numero_court"] == "L12", r


def fiche_de_l_appel(**panier) -> dict:
    fiche = {K.CLE_DES_OBJETS: {"choix": True}, K.CLE_DU_TOUR: 1}
    P.du_dossier(fiche).update(panier)
    return fiche


def test_cases_de_l_appel_a_l_autre_selon_l_etat():
    case = "retrouver_une_commande_enregistree"
    assert case in K.cases_visibles(fiche_de_l_appel(), 7) and case not in K.cases_visibles(fiche_de_l_appel(), 6)
    for commencee in (dict(mode="emporter"), dict(lignes=[{"n": 1, "nom": "Pizza", "quantite": 1}]), dict(enregistree=True)):
        assert case not in K.cases_visibles(fiche_de_l_appel(**commencee), 7), commencee
    visee = fiche_de_l_appel()
    visee[K.CLE_COMMANDE_VISEE] = {"numero_court": "L12"}
    assert case not in K.cases_visibles(visee, 7)
    en_attente = fiche_de_l_appel()
    from api.services.actions_communes import conversation as CONV
    CONV.poser_question(P.du_dossier(en_attente), {"id": "Q-1", "type": "etape", "texte": "x", "nee_au_tour": 0})
    assert case not in K.cases_visibles(en_attente, 7)
    # la case de l'étape service (même nom) n'est jamais cachée par cette règle
    assert not K.retrouver_cachee(K.VueDeLaCommande()) and K.retrouver_cachee(K.VueDeLaCommande(lignes=1))


# --------------------------------------------------------------------------- X5


def test_ou_en_est_couvre_chaque_statut():
    from api.services.restauration.caisse.prises import capacites
    from api.services.restauration.caisse.prises.hubrise_traduction import OU_EN_EST_DE_STATUT

    assert set(RC.OU_EN_EST) == set(RC.TRANSITIONS), set(RC.TRANSITIONS) ^ set(RC.OU_EN_EST)
    sql = (RACINE_API / "db/bases_clients/migrations/054-statut-retenue.sql").read_text(encoding="utf-8")
    du_check = set(re.findall(r"'([a-z_]+)'", sql[sql.index("CHECK (statut IN"):]))
    assert du_check and du_check <= set(RC.OU_EN_EST), du_check - set(RC.OU_EN_EST)
    assert set(RC.OU_EN_EST.values()) == set(RC.MOTS_OU_EN_EST) == {"pas_encore_partie", "en_caisse", "prete", "finie"}
    assert RC.OU_EN_EST["retenue"] == RC.OU_EN_EST["nouvelle"] == "pas_encore_partie"
    assert RC.OU_EN_EST["terminee"] == RC.OU_EN_EST["annulee"] == RC.OU_EN_EST["refusee"] == RC.OU_EN_EST["echec"] == "finie"
    assert capacites.OU_EN_EST_RELU is RC.MOTS_OU_EN_EST  # une seule liste, jamais deux (refus n° 14)
    assert set(OU_EN_EST_DE_STATUT.values()) <= set(RC.MOTS_OU_EN_EST)  # la traduction de la caisse parle la même langue


# --------------------------------------------------------------------------- X17


async def test_panne_de_base_rien_de_faux(monde, monkeypatch):
    await _une_regina(monde)
    import asyncpg

    async def tombee(*_a, **_k):
        raise asyncpg.InterfaceError("connexion perdue pour Karim 0612345678")

    monkeypatch.setattr(SC, "commandes_du_jour_de_service", tombee)
    journal: list[str] = []
    jeton = logger.add(lambda m: journal.append(str(m)), level="DEBUG")
    try:
        r = await retrouver(monde, {"prenom": "Karim", "telephone": "0612345678"}, essais=1, transfert=True)
    finally:
        logger.remove(jeton)
    assert r.statut != "INTROUVABLE" and r.faits.get("lecture_impossible") is True and r.faits.get("transfert") == "possible", r
    assert "il_manque" not in r.faits
    assert journal, "la panne est journalisée"
    assert not any("0612345678" in ligne or "Karim" in ligne for ligne in journal)  # ni le téléphone dit, ni le prénom, ni le message brut de la base
