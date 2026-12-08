"""[.mark] passages-fiables : ce que le code fait juste avant qu'une requête parte au cerveau de conversation.

Décision d'Evan (29/10) : chaque brique se remplace ; rien ici ne dépend d'une famille de fournisseurs. Le point d'accroche
est ce que TOUS les services de Pipecat partagent : la trame ``LLMContextFrame`` (c'est elle, et elle seule, qui lance
une inférence : ``LLMService.process_frame``) et le contexte partagé ``LLMContext`` qu'elle porte.

Une requête atteint le cerveau par deux côtés, d'où deux processeurs du même type :

- **avant le cerveau**, la trame DESCENDANTE : la parole de la personne (agrégateur de la personne, par le pont des agents
  au téléphone ; la file du tour au clavier) ;
- **juste après le cerveau**, la trame MONTANTE : une relance (``LLMRunFrame``, par exemple après une porte prise par le
  code) revient de l'agrégateur de l'assistant, en bout de circuit, et remonte vers le cerveau.

Pour chaque requête de conversation (jamais une requête spéculative), dans cet ordre :

0. **une parole nouvelle de la personne** (T38) : le crochet ``a_chaque_tour`` des modules (``modules/crochets``), avec l'appel et la fiche du
   moteur ; il rend tout de suite (ce qui est lent part en tâche, la requête ne l'attend jamais) ;
1. **l'option 2** (``passage_sur_la_fiche.avant_la_requete``) : étape réglée « attendre le dernier champ », un seul champ
   manque : attente bornée de la passe du greffier, puis passage d'étape AVANT que la requête parte. Le passage réécrit
   le prompt de l'étape (``LLMService._update_settings``, commun à tous) et les outils du contexte partagé : la requête
   qui part parle déjà dans l'étape d'arrivée ;
2. **une condition de la fiche déjà vraie** (``passage_sur_la_fiche.fiche_deja_vraie_avant_la_requete``, D7 du figeage
   v12) : passage AVANT la requête, sans relance, au lieu de « à la fin de la réplique » (qui faisait parler deux étapes
   dans un tour). Seule une porte déjà vraie attend le greffier ;
3. **l'arbitre** (``decideur_de_fin_de_tour.arbitre_avant_la_requete``, décision d'Evan du 29/10) : sur une étape où il
   est allumé, la requête attend sa décision sur la parole de la personne (au plus le délai de l'étape) ; sûre et ≠
   « rester » : même passage que l'option 2, l'étape d'arrivée répond directement. Au-delà du délai, la requête part
   sans lui. Seule attente ajoutée à la réponse par l'arbitre, mesurée (``attente``) ; puis, sous-lot 21, **la porte
   « sinon »** (``passage_sur_la_fiche.sinon_avant_la_requete``) quand rien n'a passé sur cette parole ;
4. **l'état de la fiche dans l'instruction système** (``fiche_dans_le_systeme``, D4 du figeage v12, case de l'agent,
   éteinte par défaut) : rangé en dernier dans l'instruction système du service, recalculé à chaque requête, après les
   passages ci-dessus ;
4 bis. **l'état des connecteurs** (``etat_des_connecteurs``, agent fiable du 17/11) : quand un outil de la requête appartient à un
   connecteur qui déclare un état, ce texte de faits est rangé après celui de la fiche ; sinon rien n'est touché ;
5. **la notice d'un tour** (``passage_sur_la_fiche.contexte_avec_la_notice``) : posée dans une COPIE du contexte, pour
   cette requête seulement ; l'historique n'est pas touché ;
6. **les cases selon l'état** (``cases_selon_l_etat``, Partie 1, lot 2) : chaque outil d'un connecteur qui les déclare ne garde que ses cases
   visibles, et les cases montrées sont gardées dans le tour (D52) ; une erreur retient la requête, jamais avalée.

⚠️ Requête anticipée (``speculation``) : jamais préparée ici, et si l'anticipation est CONFIRMÉE Pipecat ne relance pas de
requête (``run_llm=not confirms_speculation``) : l'option 2, l'arbitre et la notice d'un tour ne s'appliquent donc pas à ce
tour-là. La détection anticipée n'est pas activée aujourd'hui ; si elle l'était, ce tour partirait sans ces portes (une
requête anticipée ne change jamais d'étape, prouvé par ``test_passages_fiables_seconde_revue``).

Posés seulement sur un agent qui a au moins une étape qui réclame le code, l'une des cases « fiche dans le système » et « reconnaître un outil écrit en texte » allumée, ou qui
porte un module qui déclare ``a_chaque_tour`` (un de ses outils sur une étape, lus une fois par agent attaché : ``outils_de_l_agent``) : un agent tout éteint
a le circuit de la base, sans processeur de plus. ⛔ Ne lève jamais : dans le doute, la trame passe telle quelle.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from loguru import logger

from pipecat.frames.frames import Frame, LLMContextFrame, TTSSpeakFrame
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor


async def preparer_la_requete(moteur: Any, llm: Any, trame: LLMContextFrame) -> LLMContextFrame:
    """L'option 2, la fiche déjà vraie, puis l'arbitre, puis la notice d'un tour, sur la requête que porte ``trame``. Rend la trame à pousser
    (la même, ou une trame neuve sur une copie du contexte). ⛔ Ne lève jamais (l'annulation d'une interruption est
    propagée)."""
    from api.services.modules import crochets
    from api.services.workflow import decideur_de_fin_de_tour as decideur
    from api.services.workflow import passage_sur_la_fiche as passage

    if getattr(trame, "speculation", False):
        return trame
    depart = time.monotonic()  # l'attente cumulée (option 2 puis arbitre) ne dépasse jamais le délai de l'étape
    try:
        if passage.derniere_parole_de_la_personne(trame.context):
            passage.oublier_la_porte_prise_avant(moteur)
            # T38 : ne lève jamais (``_jouer``) ; chaque agent du groupe passe ici, le collègue après une passation aussi
            await crochets.a_chaque_tour(crochets.TourDeParole(getattr(moteur, "_workflow_run_id", None), getattr(moteur, "_gathered_context", None)))
        if (
            not await passage.avant_la_requete(moteur, llm, trame.context, depart=depart)
            and not await passage.fiche_deja_vraie_avant_la_requete(moteur, llm, trame.context, depart=depart)
            and not await decideur.arbitre_avant_la_requete(moteur, llm, trame.context, depart=depart)
        ):
            # Sous-lot 21 : rien n'a passé sur cette parole, la porte « sinon » de l'étape (s'il y en a une).
            await passage.sinon_avant_la_requete(moteur, llm, trame.context, depart=depart)
    except asyncio.CancelledError:
        raise
    except Exception as erreur:  # noqa: BLE001 -- jamais à la place du tour
        logger.warning(f"[passage] option 2 ou arbitre en échec : {type(erreur).__name__}")
    return await preparer_la_forme(moteur, llm, trame)


async def preparer_la_forme(moteur: Any, llm: Any, trame: LLMContextFrame) -> LLMContextFrame:
    """Chantier Partie 1, lot 6 : la FORME de la requête (l'état de la fiche et des connecteurs dans l'instruction système, les notices, les
    portes fermées, les cases selon l'état gardées dans le tour), sans les passages d'étape qui lisent la parole de la personne. Appelée par
    ``preparer_la_requete`` après ces passages, et par ``AgentRuntime.run_llm`` pour une requête lancée directement au cerveau (l'ouverture
    d'une étape sans phrase d'accueil, une relance) : celle-ci ne traverse pas les processeurs posés devant lui. Constat de l'appel 6 du
    chantier : l'agent de commande qui ouvre après une passation partait sans ses cases, et sa première fiche était refusée
    (« cases_pas_ouvertes »). Lève ``CasesIllisibles`` comme la requête ordinaire (D52)."""
    from api.services.workflow import passage_sur_la_fiche as passage

    # P3 (lot 19 bis) : le modèle part pour une requête : il reçoit tous les résultats rendus, aucune lecture n'attend plus la relance.
    try:
        from api.services.actions_communes.parole import la_lecture_est_vue

        la_lecture_est_vue(getattr(moteur, "_gathered_context", None))
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[parole] lecture vue non notée : {type(erreur).__name__}")
    # Une seule voix (V8, V9) : ce que le code a lu dans la phrase du client, soufflé en supposition à CE tour seulement.
    await _souffler_avant_la_requete(moteur, llm, trame)
    # figeage-v12 (D4) : l'état de la fiche, calculé APRÈS les passages ci-dessus (l'étape d'arrivée écrit pour la sienne), rangé
    # dans l'instruction système quand la case de l'agent est allumée.
    try:
        if getattr(moteur.active_agent, "llm", None) is llm:
            from api.services.workflow import fiche_dans_le_systeme

            fiche_dans_le_systeme.placer_la_fiche(moteur, llm, list(trame.context.get_messages()))
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[fiche] état non rangé dans le système : {type(erreur).__name__}")
    # Agent fiable (17/11) : l'état que tiennent les connecteurs des outils de CETTE requête (ce qui est pris, ce qui manque ensuite), rangé en
    # dernier dans l'instruction système ; aucun outil d'un connecteur à état : rien n'est touché.
    try:
        if getattr(moteur.active_agent, "llm", None) is llm:
            from api.services.workflow import etat_des_connecteurs

            etat_des_connecteurs.placer_l_etat(moteur, llm, trame.context.tools)
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[etat] état des connecteurs non rangé : {type(erreur).__name__}")
    # agent-facon-tala (C1) : la case « reconnaître un outil écrit en texte » de l'agent actif, posée sur son cerveau.
    try:
        if getattr(moteur.active_agent, "llm", None) is llm:
            from api.services.pipecat.texte_du_cerveau import poser_la_case_outil_ecrit

            poser_la_case_outil_ecrit(moteur, llm)
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[cerveau] case « outil écrit » non posée : {type(erreur).__name__}")
    copie = passage.contexte_avec_la_notice(moteur, trame.context)
    # [.mark] U3 quinquies, couche 3 : lit la parole de la personne en parallèle, pose le rappel du résultat d'avant (jamais attendu).
    from api.services.securite import ecoute as ecoute_securite

    rappel = ecoute_securite.contexte_avec_le_rappel(moteur, copie if copie is not None else trame.context)
    if rappel is not None:
        copie = rappel
    # [.mark] L3e : le garde-fou urgence (mots et tournures, aucun appel de modèle), sur la parole de la personne.
    from api.services.securite import urgence as garde_urgence

    notice_urgence = await garde_urgence.surveiller(moteur, trame.context)
    if notice_urgence:
        avec_la_notice = garde_urgence.contexte_avec_la_notice(copie if copie is not None else trame.context, notice_urgence)
        if avec_la_notice is not None:
            copie = avec_la_notice
    # [.mark] Agent fiable (17/11) : les portes fermées par l'état (une action ouverte), retirées de CETTE requête.
    from api.services.workflow import portes_fermees

    sans_portes = portes_fermees.contexte_sans_les_portes_fermees(moteur, copie if copie is not None else trame.context)
    if sans_portes is not None:
        copie = sans_portes
    # [.mark] Partie 1, lot 2 (E26, D52) : les cases selon l'état, sur la même copie ; les cases montrées sont gardées dans le tour. Une erreur
    # n'est jamais avalée : ``CasesIllisibles`` remonte et la requête ne part pas avec toutes les cases.
    from api.services.workflow import cases_selon_l_etat

    avec_les_cases = cases_selon_l_etat.contexte_avec_les_cases_de_l_etat(moteur, copie if copie is not None else trame.context)
    if avec_les_cases is not None:
        copie = avec_les_cases
    if copie is None:
        return trame
    return LLMContextFrame(context=copie, speculation=trame.speculation)


DELAI_DU_SOUFFLE = 0.05  # 50 ms : 2,5 fois la cible de 20 ms (revue d'ingénierie D2) ; au-delà, ce tour part sans souffle


def _phrase_de_la_personne(context: Any) -> str:
    """Le texte du dernier message de la personne (une chaîne, ou les parties texte d'un message en blocs)."""
    messages = list(context.get_messages()) if hasattr(context, "get_messages") else []
    contenu = messages[-1].get("content") if messages and isinstance(messages[-1], dict) else None
    if isinstance(contenu, list):
        contenu = " ".join(str(b.get("text") or "") for b in contenu if isinstance(b, dict))
    return contenu.strip() if isinstance(contenu, str) else ""


async def _lire_pour_le_souffle(moteur: Any, phrase: str) -> str | None:
    """Ouvre la source de la commande (comme un outil le ferait) et rend la ligne soufflée. Aucune valeur n'est écrite ailleurs que sur le moteur."""
    from api.services.commande.porte import ouvrir_la_source, regles_de_la_commande
    from api.services.commande.souffle import souffler
    from api.services.integrations.connectors.catalogue import trouver
    from api.services.integrations.connectors.execution import contexte_de
    from api.services.pipecat.verification_communes import CLE_TOUR
    from api.services.workflow import etat_des_connecteurs as etat

    config = (getattr(moteur, etat.ATTRIBUT_CONFIGS, None) or {}).get("commande") or {}
    trouve = trouver("commande", config.get("action") or "")
    if trouve is None:
        return None
    fiche = getattr(moteur, "_gathered_context", None)
    appel = getattr(moteur, "_call_context_vars", None) or {}
    ctx = contexte_de(
        trouve[1], config.get("reglages"), fiche, appel.get("caller_number"),
        organization_id=getattr(moteur, "_organization_id", None), appel=appel, run_id=getattr(moteur, "_workflow_run_id", None),
        configurations=getattr(moteur.active_agent, "reglages", None) or getattr(moteur, "configurations_des_modules", None),
    )
    regles = regles_de_la_commande(ctx)
    if regles is None:
        return None
    async with ouvrir_la_source(ctx) as source:
        return await souffler(source, regles, phrase, fiche, (fiche or {}).get(CLE_TOUR))


async def _souffler_avant_la_requete(moteur: Any, llm: Any, trame: LLMContextFrame) -> None:
    """1b.2 : seulement sur une phrase NEUVE du client et un agent qui offre l'outil de la commande ; sous 50 ms, sinon pas de souffle à ce tour (événement ``mark-souffle``
    sans valeur lue). Le résultat est rangé sur le moteur, lu une fois par ``texte_de_l_etat``. ⛔ Ne lève jamais (l'annulation d'une interruption est propagée)."""
    try:
        from api.services.workflow import etat_des_connecteurs as etat
        from api.services.workflow import passage_sur_la_fiche as passage

        setattr(moteur, etat.ATTRIBUT_SOUFFLE, None)
        if getattr(moteur.active_agent, "llm", None) is not llm or not passage.derniere_parole_de_la_personne(trame.context):
            return
        if "commande" not in etat.connecteurs_de_la_requete(moteur, trame.context.tools):
            return
        phrase = _phrase_de_la_personne(trame.context)
        if not phrase:
            return
        from api.services.commande.souffle import evenement_du_souffle, parties_du_souffle, souffle_permis
        from api.services.integrations.connectors.catalogue import version_du_gabarit

        if not souffle_permis(version_du_gabarit(moteur.active_agent)):
            return  # lot R, point 7 : un agent d'une version plus ancienne du gabarit n'explique pas la ligne soufflée dans son prompt, il ne la reçoit pas
        depart = time.monotonic()
        coupe = False
        ligne = None
        try:
            ligne = await asyncio.wait_for(_lire_pour_le_souffle(moteur, phrase), DELAI_DU_SOUFFLE)
        except asyncio.CancelledError:
            raise
        except Exception as erreur:  # noqa: BLE001 -- dépassement ou panne : pas de souffle à ce tour
            coupe = True
            logger.warning(f"[souffle] tour sans souffle : {type(erreur).__name__}")
        setattr(moteur, etat.ATTRIBUT_SOUFFLE, ligne)
        evenement = evenement_du_souffle(round((time.monotonic() - depart) * 1000), coupe, parties_du_souffle(ligne))
        from api.services.analyse_run.incidents_appel import ATTRIBUT_JOURNAL

        journal = getattr(moteur, ATTRIBUT_JOURNAL, None)
        if journal is not None:
            await journal.append({"type": evenement.pop("type"), "payload": evenement})
    except asyncio.CancelledError:
        raise
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[souffle] non préparé : {type(erreur).__name__}")


def phrase_si_les_cases_sont_illisibles(moteur: Any, llm: Any = None) -> str:
    """P8 (lot 19 bis) : ce que dit le code quand les cases du tour sont illisibles et que la requête ne part pas. C5 (décision d'Evan 25/11 8 h 45) : aucune requête n'est possible, donc
    le code ne compose ni refus ni question : la suite réglée déjà posée (reprise R1 de C6, le même chemin que la relance ratée : ``controler_le_silence(sans_relance=True)``), sinon la
    phrase réglée de l'agent (« pas compris », P3, lot 7b ligne 29) ; jamais le fait accompli, gardé au journal seulement.
    Avant : une ligne au journal et plus aucune réponse, à chaque tour, jusqu'au raccrochage. ⛔ Ne lève jamais."""
    from api.services.pipecat.reponse_avalee import phrase_de_repli_reglee

    try:
        from api.services.workflow import parole_de_la_fiche as PF

        suite = getattr(PF.VerificateurDeLaFiche(moteur).controler_le_silence(sans_relance=True), "a_dire", None)
        if isinstance(suite, str) and suite.strip():
            return suite.strip()
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[cases] suite réglée non lue : {type(erreur).__name__}")
    return phrase_de_repli_reglee(llm)


def requete_retenue(moteur: Any, erreur: Exception, llm: Any = None) -> str:
    """Lot 7a (ligne 124) : la requête d'un tour ou d'une ouverture n'est pas partie parce que les cases sont illisibles (D52) : UNE fonction pour les deux endroits (``AvantLaRequete`` au tour,
    ``AgentRuntime.run_llm`` à l'ouverture). Une ligne au journal, et rend la phrase du repli du code (P8). ⛔ Ne lève jamais (``phrase_si_les_cases_sont_illisibles``)."""
    logger.error(f"[cases] requête retenue : {type(erreur).__name__}")
    return phrase_si_les_cases_sont_illisibles(moteur, llm)


async def _forme_de_l_ouverture(moteur: Any, llm: Any, trame: LLMContextFrame) -> LLMContextFrame:
    """La forme de la requête d'ouverture (``AgentRuntime.run_llm``) : des cases illisibles écrivent le même journal qu'au tour (``requete_retenue``) avant de remonter ; la phrase du repli que rend ``requete_retenue`` est portée par
    l'erreur (``a_dire``), l'ouverture la dit (lot 7b, ligne 29 : plus de silence)."""
    from api.services.workflow.cases_selon_l_etat import CasesIllisibles

    try:
        return await preparer_la_forme(moteur, llm, trame)
    except CasesIllisibles as erreur:
        erreur.a_dire = requete_retenue(moteur, erreur, llm)
        raise


class AvantLaRequete(FrameProcessor):
    """Prépare les requêtes qui arrivent au cerveau dans le sens ``sens`` ; tout le reste passe tel quel."""

    def __init__(self, moteur: Any, llm: Any, sens: FrameDirection, **kwargs):
        super().__init__(**kwargs)
        self._moteur = moteur
        self._llm = llm
        self._sens = sens

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, LLMContextFrame) and direction == self._sens:
            from api.services.workflow.cases_selon_l_etat import CasesIllisibles

            try:
                frame = await preparer_la_requete(self._moteur, self._llm, frame)
            except asyncio.CancelledError:
                raise
            except CasesIllisibles as erreur:
                # D52 : la requête ne part pas avec toutes les cases ; le tour échoue, visible au journal ; P8 : la phrase du code est dite (jamais un tour muet).
                await self.push_frame(TTSSpeakFrame(text=requete_retenue(self._moteur, erreur, self._llm)), FrameDirection.DOWNSTREAM)
                return
            except Exception as erreur:  # noqa: BLE001
                logger.warning(f"[passage] requête non préparée : {type(erreur).__name__}")
        await self.push_frame(frame, direction)


DELAI_DE_LECTURE_DES_OUTILS_S = 2.0  # T38 : la lecture des outils de l'agent, à son attache ; au-delà, l'agent garde le circuit de la base pour ce motif


async def outils_de_l_agent(moteur: Any, agent: Any) -> list | None:
    """T38 : les outils posés sur les étapes de ``agent``, lus UNE fois à son attache par ``moteur.lire_outils`` (qui sert le préchauffage de l'appel quand il les a déjà lus).
    ``[]`` : aucun outil sur ses étapes, aucune lecture. ``None`` : non lus (moteur sans lecture, organisation inconnue, base en panne ou trop lente), journalisé sans
    donnée ; l'appel continue."""
    from sqlalchemy.exc import SQLAlchemyError

    noeuds = getattr(getattr(agent, "workflow", None), "nodes", None) or {}
    uuids = sorted({u for n in noeuds.values() for u in (getattr(n, "tool_uuids", None) or ()) if isinstance(u, str)})
    if not uuids:
        return []
    lire, organisation = getattr(moteur, "lire_outils", None), getattr(moteur, "_get_organization_id", None)
    if lire is None or organisation is None:
        return None
    try:
        async with asyncio.timeout(DELAI_DE_LECTURE_DES_OUTILS_S):
            organization_id = await organisation()
            return list(await lire(uuids, organization_id)) if organization_id else None
    except (TimeoutError, OSError, SQLAlchemyError) as erreur:
        logger.warning(f"[passage] The agent's tools were not read ({type(erreur).__name__}): no processor around the brain for its modules")
        return None


async def autour_du_cerveau_avec_ses_outils(moteur: Any, agent: Any) -> tuple[AvantLaRequete | None, AvantLaRequete | None]:
    """T38 : ``autour_du_cerveau`` d'un agent qu'on attache (téléphone : ``AgentRuntimeFactory.attach`` ; clavier : chaque passage), ses outils lus une fois avant.
    ⛔ Ne lève jamais (outils non lus : aucun module n'est tenu pour porté)."""
    outils = await outils_de_l_agent(moteur, agent) if moteur is not None else None
    return autour_du_cerveau(moteur, agent, outils)


def autour_du_cerveau(moteur: Any, agent: Any, outils: list | None = None) -> tuple[AvantLaRequete | None, AvantLaRequete | None]:
    """Les deux processeurs à poser autour du cerveau de ``agent`` : (avant, juste après). ``(None, None)`` pour un agent
    qui n'a ni étape qui réclame le code, ni case, ni porte fermable, ni module porté qui joue ``a_chaque_tour`` : son circuit est celui de la base.
    ``outils`` : ceux de ses étapes (``outils_de_l_agent``) ; ``None`` (non lus) : aucun module n'est tenu pour porté. ⛔ Ne lève jamais."""
    try:
        from api.services.workflow.passage_sur_la_fiche import agent_reclame_le_code

        llm = getattr(agent, "llm", None)
        from api.services.pipecat.texte_du_cerveau import case_outil_ecrit
        from api.services.workflow.fiche_dans_le_systeme import case_allumee

        from api.services.securite.ecoute import ecoute_allumee
        from api.services.securite.urgence import urgence_allumee
        from api.services.workflow.portes_fermees import agent_a_une_porte_fermable

        from api.services.groupe.reglages_effectifs import reglages_de_l_agent
        from api.services.modules.crochets import crochets_portes

        if moteur is None or llm is None or not (
            agent_reclame_le_code(agent) or case_allumee(agent, moteur) or case_outil_ecrit(agent, moteur) or ecoute_allumee(agent) or urgence_allumee(agent)
            or agent_a_une_porte_fermable(agent) or crochets_portes("a_chaque_tour", reglages_de_l_agent(moteur, agent), outils)
        ):
            return None, None
        nom = getattr(agent, "visit_id", None) or "agent"
        try:
            # lot 6 : la même forme pour une requête lancée directement au cerveau (``AgentRuntime.run_llm``)
            agent.preparer_la_forme = lambda trame: _forme_de_l_ouverture(moteur, llm, trame)
        except (AttributeError, TypeError) as erreur:  # un agent sans attribut libre garde l'ancien chemin
            logger.info(f"[passage] forme de l'ouverture non posée sur l'agent (ancien chemin gardé) : {type(erreur).__name__}")
        return (
            AvantLaRequete(moteur, llm, FrameDirection.DOWNSTREAM, name=f"{nom}::AvantLaRequete"),
            AvantLaRequete(moteur, llm, FrameDirection.UPSTREAM, name=f"{nom}::AvantLaRequeteMontante"),
        )
    except Exception as erreur:  # noqa: BLE001
        logger.warning(f"[passage] processeurs autour du cerveau non posés : {type(erreur).__name__}")
        return None, None
