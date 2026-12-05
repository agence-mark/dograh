"""[.mark] Aides publiques des tests de la commande : les gestes d'un appel jusqu'à l'enregistrement (reprises par les tests des lots suivants)."""

from __future__ import annotations

from types import SimpleNamespace

from api.services.actions_communes import conversation as CONV
from api.services.actions_communes import parole as PAROLE
from api.services.phrases.catalogue import APRES_ENREGISTREMENT, MOTIFS
from api.services.workflow import parole_de_la_fiche as PF


def question_posee(e) -> dict:
    return CONV.question_de(e.p) or {}


async def a_emporter(e):
    return await e.tour("à emporter", mode_de_retrait="emporter")


async def premier_article(e, article: str = "margherita", variante: str = "Normale", parole: str | None = None):
    return await e.tour(parole or f"une {article} {variante.lower()}", ajouter=[{"article": article, "quantite": 1, "variante": variante}])


async def refuser_la_proposition(e):
    if question_posee(e).get("type") == "proposition":
        await e.tour("non merci", reponse={"question_id": question_posee(e)["id"], "sens": "refuse"})


async def oui_au_numero_dicte(e):
    """DC10 : le numéro dicté est relu par le code et attend son « oui »."""
    if question_posee(e).get("type") == "numero_dicte":
        await e.tour("oui", reponse={"question_id": question_posee(e)["id"], "sens": "accepte"})


async def jusqu_au_recapitulatif(e):
    for _ in range(3):
        q = question_posee(e)
        if q.get("type") == "relecture":
            return q
        cases = {"c_est_tout": True, **({"reponse": {"question_id": q["id"], "sens": "refuse"}} if q.get("type") == "proposition" else {})}
        await e.tour("non merci, c'est tout", **cases)
    assert question_posee(e).get("type") == "relecture", e.retours[-1]
    return question_posee(e)


async def jusqu_a_l_enregistrement(e, moyen: str = "carte_bancaire", **plus):
    q = await jusqu_au_recapitulatif(e)
    dit = ", ".join([str(v) for k, v in plus.items() if k != "rendu_sur"] + [f"et un billet de {v} euros" for k, v in plus.items() if k == "rendu_sur"])
    await e.tour(f"oui c'est bon, {dit}", reponse={"question_id": q["id"], "sens": "accepte"}, moyen_de_paiement=moyen, **plus)
    for _ in range(4):
        if e.p.get("enregistree"):
            return e.retours[-1]
        r = e.retours[-1]
        manque = [x.get("manque") for x in r.get("resultats") or []]
        if "confirmer_numero_dicte" in manque:  # DC10 : le numéro dicté relu par le code, son « oui » répond à la question
            await e.tour("oui", reponse={"question_id": question_posee(e)["id"], "sens": "accepte"})
        elif "telephone" in manque or "confirmer_numero" in manque:
            await e.tour("zéro six douze trente-quatre cinquante-six soixante-dix-huit", telephone="0612345678")
        elif "prenom" in manque:
            await e.tour("Léa", prenom="Léa")
        elif "consigne_livreur" in manque:
            await e.tour("aucune", consigne_livreur="aucune")
        else:
            break
    assert e.p.get("enregistree"), e.retours[-1]
    return e.retours[-1]


async def jusqu_a_la_proposition(e) -> dict:
    await e.tour("à emporter", mode_de_retrait="emporter")
    await e.tour("une margherita normale", ajouter=[{"article": "margherita", "quantite": 1, "variante": "Normale"}])
    q = CONV.question_de(e.p) or {}
    assert q.get("type") == "proposition", e.retours[-1]
    return q


async def jusqu_a_l_enregistrement_de_la_proposition(e) -> None:
    await jusqu_a_la_proposition(e)
    q = CONV.question_de(e.p)
    await e.tour("non c'est tout", c_est_tout=True, reponse={"question_id": q["id"], "sens": "refuse"})
    q = CONV.question_de(e.p)
    if q.get("type") == "proposition":  # décor, L4-7 (F13, V-1) : un « non merci » laisse la question de fin (deux desserts), refusée elle aussi
        await e.tour("non merci", reponse={"question_id": q["id"], "sens": "refuse"})
        q = CONV.question_de(e.p)
    assert q.get("type") == "relecture", e.retours[-1]
    await e.tour("oui par carte", reponse={"question_id": q["id"], "sens": "accepte"}, moyen_de_paiement="carte_bancaire")
    q = CONV.question_de(e.p)
    await e.tour("oui", reponse={"question_id": q["id"], "sens": "accepte"})
    await e.tour("Léa", prenom="Léa")
    assert e.p.get("enregistree"), e.retours[-1]


async def jusqu_au_numero(e, appelant: bool = True, configurations: dict | None = None):
    """La relecture acceptée, payée par carte : la commande attend le numéro. ``appelant`` faux : aucun numéro ne s'affiche ; ``configurations`` : les réglages de l'agent (DC10 éteint…)."""
    if not appelant:
        e.ctx.appel = {}
    if configurations:
        e.ctx.configurations = configurations
    await a_emporter(e)
    await premier_article(e)
    await refuser_la_proposition(e)
    q = await jusqu_au_recapitulatif(e)
    await e.tour("oui c'est bon, par carte", reponse={"question_id": q["id"], "sens": "accepte"}, moyen_de_paiement="carte_bancaire")
    return e


async def trois_margherita_jusqu_a_la_relecture(essai_de):
    """Un appel neuf (« casa-italia ») : trois margherita à emporter, puis « c'est tout » jusqu'à la relecture posée ; ``voix`` éteinte (ce qui part à la voix est jugé par la parole).
    Rend (l'essai, le dernier retour)."""
    e = await essai_de("casa-italia")
    e.voix = False
    r = await e.dit("trois margherita à emporter").fiche(ajouter=[{"article": "margherita", "quantite": 3, "variante": "Normale"}], mode_de_retrait="emporter")
    for _ in range(3):
        q = CONV.question_de(e.p) or {}
        if q.get("type") == "relecture":
            break
        r = await e.dit("non merci, c'est tout").fiche(c_est_tout=True, **({"reponse": {"question_id": q["id"], "sens": "refuse"}} if q else {}))
    assert (CONV.question_de(e.p) or {}).get("type") == "relecture", (CONV.question_de(e.p), r["resultats"])
    return e, r


# La confirmation de l'enregistrement dite par le modèle (lots 7b-C6 et 8 PE-2) : reprise par les tests de la parole
QUESTION_M108 = MOTIFS[APRES_ENREGISTREMENT].variantes_defaut[0]


async def jusqu_a_la_confirmation(essai_de, **reglement):
    e = await essai_de("casa-italia")
    await a_emporter(e)
    await premier_article(e)
    await refuser_la_proposition(e)
    r = await jusqu_a_l_enregistrement(e, **reglement)
    return e, r


def quand_dit(e) -> str:
    return str(e.p["enregistree"]["quand_dit"])


def dire_du_modele(e, r, phrase: str, relance: str | None = None) -> str | None:
    """Ce qui part à la voix quand le modèle écrit ``phrase`` avec la fiche, puis ``relance`` au second passage (``None`` : la même phrase)."""
    d = PF.decider_apres_la_fiche(e.fiche_de_l_appel, r, {"a_dire": phrase})
    if d.mode == PAROLE.A_DIRE_SEUL:
        return d.a_dire
    verif = PF.VerificateurDeLaFiche(SimpleNamespace(_gathered_context=e.fiche_de_l_appel))
    retenue = verif.controler(relance if relance is not None else phrase)
    if retenue is None:
        return relance if relance is not None else phrase
    if retenue.a_dire is not None or not retenue.consigne:
        return retenue.a_dire
    suite = verif.controler_la_relance(relance if relance is not None else phrase)
    return suite.a_dire if suite is not None else (relance if relance is not None else phrase)


class ConnexionDeLEssai:
    """T38 : la connexion qu'ouvre l'appel de l'essai, celle du monde. La mémoire de l'appel peut la fermer ou l'abandonner (``close``, ``terminate``) : elle est
    seulement notée fermée, la connexion du monde sert encore au test. Le reste passe à la connexion du monde."""

    def __init__(self, connexion):
        self._connexion = connexion
        self._fermee = False

    def __getattr__(self, nom):
        return getattr(self._connexion, nom)

    def is_closed(self) -> bool:
        return self._fermee or self._connexion.is_closed()

    async def close(self) -> None:
        self._fermee = True

    def terminate(self) -> None:
        self._fermee = True


def appel_de_l_essai(e):
    """T38 : l'appel ouvert de l'essai. L'essai n'en a pas (``porte_essai`` remplace ``registre_des_sources.ouvrir`` : aucun geste n'en crée) ; en vrai il existe dès le décroché
    ou le premier geste. Inscrit une fois par essai par ``monkeypatch.setitem`` (retiré à la fin du test), sans connexion : la première est ouverte au premier besoin et comptée
    (``ouvertures``)."""
    from api.services.restauration.appel_et_memoire import memoire_de_l_appel as MEMOIRE
    from api.services.restauration.appel_et_memoire.appel import Lieu

    appel = MEMOIRE.appel_ouvert(e.ctx.run_id)
    if appel is None:
        async def connecter(_nom_base):
            return ConnexionDeLEssai(e.monde.c)

        appel = MEMOIRE.AppelOuvert(e.monde.base, lieu=Lieu(e.monde.base, e.monde.a, 1), connecter=connecter)
        e.monkeypatch.setitem(MEMOIRE._APPELS, str(e.ctx.run_id), appel)
    return appel


async def tour_de_parole(e, parole: str = "vous fermez à quelle heure ?", *, llm=None, attendre: bool = True) -> None:
    """T38 : une parole nouvelle de la personne, sans fiche, comme la voix et le clavier la passent au cerveau : la requête traverse ``preparer_la_requete`` (le seul endroit
    où le crochet ``a_chaque_tour`` est joué) sur un moteur qui porte l'appel et la fiche de l'essai. Un essai n'a ni étape ni cerveau : les passages d'étape et la forme de
    la requête sont neutralisés le temps du tour. ``llm`` : le cerveau de l'agent qui parle (un autre : le collègue après une passation). ``attendre`` : la retente
    lancée est attendue (au plus 5 s)."""
    import asyncio
    from unittest.mock import AsyncMock

    import pytest

    from pipecat.frames.frames import LLMContextFrame
    from pipecat.processors.aggregators.llm_context import LLMContext

    from api.services.pipecat import avant_la_requete as AV
    from api.services.workflow import decideur_de_fin_de_tour as DECIDEUR
    from api.services.workflow import passage_sur_la_fiche as PASSAGE

    appel = appel_de_l_essai(e)
    moteur = SimpleNamespace(_workflow_run_id=e.ctx.run_id, _gathered_context=e.fiche_de_l_appel)
    trame = LLMContextFrame(context=LLMContext(messages=[{"role": "user", "content": parole}]))

    async def forme(_moteur, _llm, t):
        return t

    with pytest.MonkeyPatch.context() as mp:
        for cible, nom in ((PASSAGE, "avant_la_requete"), (PASSAGE, "fiche_deja_vraie_avant_la_requete"), (PASSAGE, "sinon_avant_la_requete"),
                           (DECIDEUR, "arbitre_avant_la_requete")):
            mp.setattr(cible, nom, AsyncMock(return_value=False))
        mp.setattr(AV, "preparer_la_forme", forme)
        await AV.preparer_la_requete(moteur, llm if llm is not None else object(), trame)
    tache = getattr(appel, "retente", None)  # aucune retente lancée : rien à attendre
    if attendre and tache is not None:
        await asyncio.wait({tache}, timeout=5.0)


async def annuler_en_confirmant(e, parole: str, **cases) -> dict:
    """T80 : « annulez » devant un panier qui a des lignes est refusé (``confirmation_necessaire``) ; le client confirme, la même fiche est redite avec ``confirme``. Rend le dernier retour."""
    r = await e.tour(parole, **cases)
    if "confirmation_necessaire" in {x.get("raison") for x in r.get("refus") or []}:
        r = await e.tour("oui, celle-là", **cases, confirme=True)
    return r


def casa_sans_dessert() -> dict:
    """Décor (L4-7, fiche de la vente, lot 2 ; F13 « fin de commande », C3) : Casa Italia dont la rubrique des desserts n'a pas de rôle : « c'est tout » ne pose aucune question
    de fin (C3 : carte sans dessert, silence), la relecture suit. Pour les tests dont le sujet est la relecture, la parole ou la fin de la prise, jamais la vente."""
    import copy

    from api.tests.mark.banc_a.commun import carte_de

    carte = copy.deepcopy(carte_de("casa-italia"))
    for c in carte["categories"]:
        if c.get("role") == "dessert":
            c["role"] = None
    return carte
