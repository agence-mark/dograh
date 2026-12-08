"""[.mark] Une seule voix, lot B : le souffle (V8, V9), l'allergie sans greffier et la fiche d'après l'appel (V10, V11) (U14 à U18).

Rouges sur ``ac84bf7f5`` (lot 0) : ``commande/souffle.py``, ``signalement_d_allergie`` et le mode ``fin_d_appel`` n'existent pas ; au clavier,
un appel que l'agent clôt n'écrit pas la fiche d'après l'appel.
Le montage (``_source_et_regles``) peut suivre la forme réelle de la source au lot B ; jamais une assertion.
"""

from __future__ import annotations

from pathlib import Path

from api.services.mots_dits import numero_en_lettres
from api.tests.mark.partie_1 import combinaisons as C
from api.tests.mark.test_clavier_porte_la_fiche import FICHE

SERVICES = Path(__file__).resolve().parents[3] / "services"


async def _partie_en_livraison(monkeypatch, faire_monde):
    partie = C.Partie(await faire_monde("casa-italia"), monkeypatch)
    monkeypatch.setitem(C.RECETTES, "B", ["mode:livraison"])
    monkeypatch.setitem(C.ATTEINT, "B", lambda p: True)
    assert await partie.recette("B")
    return partie


def _source_et_regles(partie):
    from api.services.commande.porte import regles_de_la_commande

    return partie.e.source, regles_de_la_commande(partie.e.ctx)


async def _souffle(partie, phrase: str, tour: int = 99, ville: str | None = None, numero: str | None = None) -> str | None:
    """Montage D-5 : la ville et le numéro viennent des traces du tour, que la lecture de l'appelant consigne ; ici elles sont posées comme elle les pose."""
    from api.services.commande.souffle import souffler

    source, regles = _source_et_regles(partie)
    fiche = dict(partie.e.p)
    if ville:
        fiche["communes_verifiees"] = [{"tour": tour, "statut": "sure", "commune_retenue": {"nom": ville}}]
    if numero:
        fiche["nombres_lus"] = [{"tour": tour, "type": "telephone", "ecrit": numero}]
    return await souffler(source, regles, phrase, fiche, tour)


# --------------------------------------------------------------------------- U14 : le code souffle sa supposition (V8 ; case C-EN_COURS × phrase du client)

async def test_u14_deux_regina_la_supposition_porte_plats_choix_du_et_ville(monkeypatch, faire_monde):
    partie = await _partie_en_livraison(monkeypatch, faire_monde)
    ligne = await _souffle(partie, "deux regina en livraison au 12 rue de la République à Senlis", ville="Senlis")
    assert ligne and "à vérifier" in ligne and "rien n'est noté" in ligne, ligne
    assert "2 × Regina" in ligne and "Senlis" in ligne, ligne
    assert "taille" in ligne.lower() or "petite" in ligne.lower(), ligne  # le choix dû de la carte
    assert not (partie.e.p.get("lignes") or []), "le souffle a noté dans le panier"


async def test_u14_sans_plat_connu_aucune_ligne(monkeypatch, faire_monde):
    partie = await _partie_en_livraison(monkeypatch, faire_monde)
    assert not await _souffle(partie, "bonsoir, vous êtes ouverts ce soir ?")


def _requete(derniers_messages, outils=None):
    """Une requête vue par ``_souffler_avant_la_requete`` : un moteur, son cerveau, la trame et un journal qui garde ce qu'on y écrit."""
    from types import SimpleNamespace

    from api.services.analyse_run.incidents_appel import ATTRIBUT_JOURNAL

    class Journal:
        def __init__(self):
            self.lignes = []

        async def append(self, ligne):
            self.lignes.append(ligne)

    llm = object()
    moteur = SimpleNamespace(active_agent=SimpleNamespace(llm=llm))
    journal = Journal()
    setattr(moteur, ATTRIBUT_JOURNAL, journal)
    contexte = SimpleNamespace(get_messages=lambda: list(derniers_messages), tools=outils)
    return moteur, llm, SimpleNamespace(context=contexte), journal


async def _souffler_la_requete(monkeypatch, messages, lecture):
    """Joue ``_souffler_avant_la_requete`` avec une lecture de remplacement ; rend (ce qui est rangé sur le moteur, journal, nombre de lectures)."""
    from api.services.pipecat import avant_la_requete as AR
    from api.services.workflow import etat_des_connecteurs as E

    lectures = []

    async def lire(moteur, phrase):
        lectures.append(phrase)
        return await lecture(phrase)

    monkeypatch.setattr(AR, "_lire_pour_le_souffle", lire)
    monkeypatch.setattr(E, "connecteurs_de_la_requete", lambda moteur, outils: {"commande"})
    moteur, llm, trame, journal = _requete(messages)
    await AR._souffler_avant_la_requete(moteur, llm, trame)
    return getattr(moteur, E.ATTRIBUT_SOUFFLE, None), journal.lignes, lectures


async def test_u14_la_phrase_neuve_du_client_recoit_son_souffle_et_un_evenement(monkeypatch):
    async def lecture(phrase):
        return "D'après ce que le code a lu (à vérifier, rien n'est noté) : 2 × Regina ; Senlis."

    ligne, journal, lectures = await _souffler_la_requete(monkeypatch, [{"role": "user", "content": "deux regina à Senlis"}], lecture)
    assert ligne and "2 × Regina" in ligne and lectures == ["deux regina à Senlis"], (ligne, lectures)
    assert len(journal) == 1 and journal[0]["type"] == "mark-souffle", journal
    assert journal[0]["payload"]["coupe"] is False and journal[0]["payload"]["parties"] == 2, journal
    assert "Regina" not in str(journal), "l'événement porte une valeur lue"


async def test_u14_la_requete_qui_suit_un_outil_ne_recoit_aucune_ligne(monkeypatch):
    async def lecture(phrase):
        raise AssertionError("aucune lecture sur une requête qui suit un retour d'outil")

    messages = [{"role": "user", "content": "deux regina"}, {"role": "assistant", "content": None, "tool_calls": [{"id": "t1"}]}, {"role": "tool", "tool_call_id": "t1", "content": "ok"}]
    ligne, journal, lectures = await _souffler_la_requete(monkeypatch, messages, lecture)
    assert ligne is None and journal == [] and lectures == [], (ligne, journal, lectures)


async def test_u14_une_lecture_plus_lente_que_50_ms_laisse_partir_la_requete_sans_souffle(monkeypatch):
    import asyncio

    from api.services.pipecat import avant_la_requete as AR

    monkeypatch.setattr(AR, "DELAI_DU_SOUFFLE", 0.01)

    async def lente(phrase):
        await asyncio.sleep(1)
        return "D'après ce que le code a lu (à vérifier, rien n'est noté) : 2 × Regina."

    ligne, journal, _ = await _souffler_la_requete(monkeypatch, [{"role": "user", "content": "deux regina"}], lente)
    assert ligne is None, "le souffle tardif est quand même parti"
    assert len(journal) == 1 and journal[0]["payload"]["coupe"] is True and journal[0]["payload"]["parties"] == 0, journal


def test_u14_un_evenement_mark_souffle_sans_valeur():
    from api.services.commande import souffle as S

    ev = S.evenement_du_souffle(ms=7, coupe=False, parties=2)
    assert ev == {"type": "mark-souffle", "ms": 7, "coupe": False, "parties": 2}, ev
    assert S.parties_du_souffle(S.DEBUT + "2 × Regina ; Senlis ; numéro zéro six") == 3 and S.parties_du_souffle(None) == 0


# --------------------------------------------------------------------------- U15 : le numéro vient des chiffres lus (V9 ; case C-identité × numéro dicté)

async def test_u15_le_numero_dicte_lu_par_le_code(monkeypatch, faire_monde):
    partie = await _partie_en_livraison(monkeypatch, faire_monde)
    ligne = await _souffle(partie, "C'est le 06 00 00 04 17", numero="0600000417")
    assert ligne and numero_en_lettres("0600000417") in ligne, ligne
    assert "06000000417" not in ligne.replace(" ", ""), "11 chiffres"


# --------------------------------------------------------------------------- U16 : l'allergie sans greffier (V10 ; case * × allergie dite)

def test_u16_signalement_d_allergie():
    from api.services.restauration.carte_et_allergenes.signalements import signalement_d_allergie as S

    assert S("une pizza au fromage") is None
    assert S("je ne supporte pas le lait") == ["lait"]
    noix = S("je suis allergique aux noix")
    assert noix and len(noix) == 1, noix  # le code des fruits à coque
    assert S("je suis allergique") == []
    assert S("non, pas d'allergie") is None


async def test_u16_le_souffle_dit_l_allergie_possible_sauf_case_remplie(monkeypatch, faire_monde):
    partie = await _partie_en_livraison(monkeypatch, faire_monde)
    ligne = await _souffle(partie, "je suis allergique aux noix")
    assert ligne and "allergie possible" in ligne and "à vérifier" in ligne, ligne
    partie.e.p["allergie"] = "noix"
    ligne = await _souffle(partie, "je suis allergique aux noix")
    assert not ligne or "allergie possible" not in ligne, ligne


def test_u16_la_case_allergie_est_dans_l_outil_fiche():
    from api.services.commande.contrat import parametres_de_la_fiche, schema_complet_de_la_fiche

    assert schema_complet_de_la_fiche()["allergie"]["type"] == "string"
    assert "allergie" in {p.nom for p in parametres_de_la_fiche()}, "la case allergie de l'outil fiche manque (1t.3)"


async def test_u16_la_case_allergie_posee_par_la_fiche_va_au_billet_et_retire_l_accord(essai_de):
    """Sans greffier ni note générale : seule la case ``allergie`` de la fiche dit l'allergie ; elle retire l'accord de la commande enregistrée comme avant."""
    from api.services.commande.moteur.socle import allergie_de_la_commande
    from api.tests.mark.partie_1.test_p1f_lot8_a1_allergie_apres_le_oui import _enregistree, _la_marque, _lignes

    e, numero = await _enregistree(essai_de)
    r = await e.tour("ah, et mon fils est allergique aux noix", allergie="allergique aux noix")
    assert not e.p.get("enregistree"), r  # l'accord est retiré
    assert "noix" in (allergie_de_la_commande(e.p) or "").casefold(), e.p.get("allergie")  # elle va sur le billet
    assert await _lignes(e) == [(numero, "retenue")] and await _la_marque(e, numero) is not None


# --------------------------------------------------------------------------- U17 : une seule requête par tour, aucun greffier (V10)

def test_u17_le_mode_fin_d_appel_n_a_pas_de_greffier():
    from api.services.pipecat.greffier import service_du_greffier
    from api.services.workflow import fiche_au_fil_de_leau as F

    assert "fin_d_appel" in F.MODES_JOUABLES, F.MODES_JOUABLES
    reglages = F.ReglagesFiche.depuis({**FICHE, F.CLE_MODE: "fin_d_appel"})
    assert reglages and reglages.mode == F.MODE_GREFFIER and reglages.sans_greffier is True, reglages
    assert service_du_greffier(reglages, {}, None) == (None, None)


def test_u17_le_gabarit_10_est_en_fin_d_appel():
    import json

    reglages = json.loads((SERVICES / "gabarits" / "restauration" / "reglages.json").read_text(encoding="utf-8"))
    modele = reglages.get("modele") or {}
    assert modele.get("fiche_mode_de_note") == "fin_d_appel", modele.get("fiche_mode_de_note")
    assert "greffier_llm" not in modele and "greffier_consigne" not in (reglages.get("agent") or {})


def test_u17_un_agent_greffier_garde_son_greffier():
    from api.services.workflow import fiche_au_fil_de_leau as F

    reglages = F.ReglagesFiche.depuis({**FICHE, F.CLE_MODE: F.MODE_GREFFIER})
    assert reglages and reglages.mode == F.MODE_GREFFIER and not getattr(reglages, "sans_greffier", False)


# --------------------------------------------------------------------------- U18 : la fiche d'après l'appel au clavier (V10 ; case CLOSE × fin par l'agent ou par la personne)

async def test_u18_l_appel_clos_par_l_agent_releve_la_fiche(monkeypatch):
    from datetime import UTC, datetime
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from api.services.workflow import text_chat_session_service as S

    tour = {"id": "t1", "status": "pending", "created_at": "2026-12-08T00:00:00+00:00", "user_message": {"text": "au revoir", "created_at": "2026-12-08T00:00:00+00:00"},
            "assistant_message": None, "events": [], "usage": {}}
    session = SimpleNamespace(
        revision=1, created_at=datetime.now(UTC), checkpoint={}, session_data={"status": "pending_assistant_turn", "turns": [tour]},
        workflow_run=SimpleNamespace(usage_info={}, is_completed=False, created_at=datetime.now(UTC), workflow=SimpleNamespace(organization_id=7)),
    )
    execution = SimpleNamespace(
        assistant_text="Au revoir !", assistant_created_at="2026-12-08T00:00:01+00:00", events=[], usage={}, checkpoint={"current_node_id": "fin"},
        initial_context={}, gathered_context={"call_disposition": "end_call_tool"}, state="completed", is_completed=True,
    )
    relue = AsyncMock(return_value={"allergie": "noix"})
    ecrite = AsyncMock()
    monkeypatch.setattr(S, "execute_text_chat_pending_turn", AsyncMock(return_value=execution))
    monkeypatch.setattr(S, "extract_text_chat_final_variables", relue)
    monkeypatch.setattr(S.db_client, "complete_workflow_run_text_session", ecrite)
    monkeypatch.setattr(S, "_enqueue_text_chat_completion", AsyncMock())
    monkeypatch.setattr(S, "_upload_text_chat_transcript", AsyncMock())
    monkeypatch.setattr(S, "_reload_text_chat_session", AsyncMock(return_value=SimpleNamespace()))

    await S.execute_pending_text_chat_turn(workflow_id=3, run_id=42, text_session=session)

    relue.assert_awaited_once()
    assert relue.await_args.kwargs["organization_id"] == 7 and relue.await_args.kwargs["workflow_run_id"] == 42
    ecrit = ecrite.await_args.kwargs["gathered_context"]
    assert ecrit["allergie"] == "noix" and ecrit["call_disposition"] == "end_call_tool", ecrit  # la fiche relue est écrite avec le reste


async def test_u18_l_essai_quitte_releve_la_fiche(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from api.db import db_client
    from api.services.builder.tests_agent import jeu
    from api.services.workflow import text_chat_runner

    relue = AsyncMock(return_value={"allergie": "noix"})
    maj = AsyncMock()
    monkeypatch.setattr(text_chat_runner, "extract_text_chat_final_variables", relue)  # ``moteur_texte`` l'importe à l'appel
    monkeypatch.setattr(db_client, "update_workflow_run", maj)
    monkeypatch.setattr(jeu, "_contexte_du_run", AsyncMock(return_value={"nom": "Léa"}))
    texte = SimpleNamespace(checkpoint={}, session_data={"status": "idle", "turns": []}, workflow_run=SimpleNamespace(workflow=SimpleNamespace(organization_id=7)))
    session = jeu.Session(run_id=42, etat={"texte": texte, "workflow": SimpleNamespace(id=3)})

    await jeu.moteur_texte().clore(session)

    relue.assert_awaited_once()
    assert relue.await_args.kwargs["workflow_run_id"] == 42 and relue.await_args.kwargs["organization_id"] == 7
    ecrit = maj.await_args.kwargs["gathered_context"]
    assert ecrit == {"nom": "Léa", "allergie": "noix"} and maj.await_args.kwargs["is_completed"] is True, maj.await_args


# --------------------------------------------------------------------------- Gestes du lot B : lecture unique du souffle, connexion abandonnée sur annulation

def test_le_souffle_est_lu_une_seule_fois_par_l_etat(monkeypatch):
    from types import SimpleNamespace

    from api.services.workflow import etat_des_connecteurs as E

    moteur = SimpleNamespace(_gathered_context={}, _call_context_vars={})
    setattr(moteur, E.ATTRIBUT_SOUFFLE, "D'après ce que le code a lu (à vérifier, rien n'est noté) : 2 × Regina.")
    monkeypatch.setattr(E, "connecteurs_de_la_requete", lambda m, o: ["commande"])
    monkeypatch.setattr("api.services.integrations.connectors.catalogue.connecteur", lambda nom: None)
    premier = E.texte_de_l_etat(moteur, [])
    assert premier and "2 × Regina" in premier, premier
    assert getattr(moteur, E.ATTRIBUT_SOUFFLE) is None
    assert not E.texte_de_l_etat(moteur, []), "le souffle d'un tour ne se rejoue pas au tour suivant"


async def test_une_connexion_annulee_pendant_le_geste_est_coupee():
    import asyncio
    from types import SimpleNamespace

    from api.services.restauration.appel_et_memoire import memoire_de_l_appel as M

    arret = []
    connexion = SimpleNamespace(is_closed=lambda: False, terminate=lambda: arret.append(1))
    appel = SimpleNamespace(verrou=asyncio.Lock(), instantane=SimpleNamespace(nouveau_geste=lambda: None), lieu=None, dernier_geste=0, nom_base="b")
    ctx = SimpleNamespace(run_id=1, configurations=None)

    async def prete(_a):
        return connexion

    async def rien(*_a, **_k):
        return None

    from pytest import MonkeyPatch

    mp = MonkeyPatch()
    try:
        mp.setattr(M, "_cle", lambda r: "k")
        mp.setitem(M._APPELS, "k", appel)
        mp.setattr(M, "_attendre_le_chargement", rien)
        mp.setattr(M, "_connexion_prete", prete)
        mp.setattr(M, "_poser_le_lieu_et_l_instantane", rien)
        try:
            async with M.geste(ctx):
                raise asyncio.CancelledError()
        except asyncio.CancelledError:
            pass
        assert arret == [1], "la connexion d'un geste annulé doit être coupée"
    finally:
        mp.undo()


async def test_traces_du_tour_vides_aucune_ville_ni_numero_meme_si_la_phrase_en_contient(monkeypatch, faire_monde):
    """D-5 : la ville et le numéro viennent des seules traces du tour (``communes_verifiees``, ``nombres_lus``), jamais d'une relecture de la phrase ; le reste de la ligne part quand même."""
    from api.services.commande.souffle import souffler

    partie = await _partie_en_livraison(monkeypatch, faire_monde)
    source, regles = _source_et_regles(partie)
    ligne = await souffler(source, regles, "deux regina au 12 rue de la République à Senlis, le 06 00 00 04 17", {}, 7)
    assert ligne and "2 × Regina" in ligne, ligne
    assert "Senlis" not in ligne and "numéro" not in ligne, ligne


# --------------------------------------------------------------------------- appel d'essai 669 : le choix nommé et le choix à une seule option

async def test_u14_appel_669_la_taille_dite_est_lue_et_le_choix_a_une_option_saute(monkeypatch, faire_monde):
    """Appel 669 : « une margherita en mega et un tiramisu » soufflait « taille à choisir (Normale, Mega) » et « taille à choisir (Unique) ».
    La taille dite est lue (en supposition), la taille à une seule option est passée, le vrai choix dû (le parfum) est soufflé."""
    partie = await _partie_en_livraison(monkeypatch, faire_monde)
    ligne = await _souffle(partie, "une margherita en mega et un tiramisu")
    assert ligne and "Margherita Mega" in ligne, ligne
    assert "(Normale, Mega)" not in ligne and "(Unique)" not in ligne, ligne
    assert "Parfum à choisir" in ligne, ligne
    assert not (partie.e.p.get("lignes") or []), "le souffle a noté dans le panier"
